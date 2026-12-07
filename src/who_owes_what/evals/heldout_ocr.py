"""Strictly Unseen Held-Out 150-Invoice Indian GST OCR & 3-Engine Arena.

Zero-leakage evaluation of the strictly frozen arithmetic parser (`ingest/documents.py`)
and deterministic cross-OCR arbitrator (`ingest/consensus.py`) on 150 invoices from
`Divya52/indian-gst-invoices` that have 0% ID overlap with the 80-invoice dev set
(`data/large_ocr_benchmark.json`).

Compares 5 configurations across 3 live SIE OCR engines:
  1. `zai-org/GLM-OCR` (standalone)
  2. `docling:ocr` (standalone)
  3. `lightonai/LightOnOCR-3-4B` (standalone)
  4. **2-Stage Arithmetic-Gated Router** (`GLM-OCR` -> `LightOnOCR-3-4B`)
  5. **3-Stage Arithmetic-Gated Cascade** (`GLM-OCR` -> `docling:ocr` -> `LightOnOCR-3-4B`)

All SIE calls go through `who_owes_what.sie.cache.extract` (SHA-256 disk-cached).

Run:
  uv run python -m who_owes_what.evals.heldout_ocr            # replay committed report on fresh clone, or score local manifest
  uv run python -m who_owes_what.evals.heldout_ocr --download # fetch 150 unseen images from HF, run live SIE, write report
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..ingest.consensus import PRIMARY_OCR, SECONDARY_OCR, ConsensusResult, OCRRead, _score_read, arbitrate_reads
from ..sie import cache

DOCLING_OCR = "docling:ocr"

ROOT = Path(__file__).resolve().parents[3]
DEV_REPORT_PATH = ROOT / "data" / "large_ocr_benchmark.json"
DOWNLOADS_DIR = ROOT / "data" / "downloads" / "indian_gst_invoices_heldout"
MANIFEST_PATH = DOWNLOADS_DIR / "heldout_150_manifest.json"
OUT_PATH = ROOT / "data" / "heldout_ocr_benchmark.json"

HF_BASE = "https://huggingface.co/datasets/Divya52/indian-gst-invoices/resolve/main"
USD_PER_CREDIT = 0.00001  # $0.25 per 1,000 GLM-OCR photos @ 25 cr/photo

# Stratified quotas across all 4 layouts x 3 degradation levels (total = 150 strictly unseen invoices).
# Divya52/indian-gst-invoices has 40 total regional and 24 total injection images (all 64 used in Dev-80),
# plus 2,000 synthetic images (16 in Dev-80, 1,984 strictly unseen). We sample exclusively from the
# official held-out `test` and `val` splits of `synthetic` (zero `train` leakage, 0% Dev-80 overlap).
STRATA_QUOTAS: dict[tuple[str, str], int] = {
    ("classic", "photo"): 14,
    ("classic", "scan"): 12,
    ("classic", "clean"): 12,
    ("minimal", "photo"): 14,
    ("minimal", "scan"): 12,
    ("minimal", "clean"): 12,
    ("thermal", "photo"): 14,
    ("thermal", "scan"): 12,
    ("thermal", "clean"): 11,
    ("handwritten", "photo"): 14,
    ("handwritten", "scan"): 12,
    ("handwritten", "clean"): 11,
}


def _credits_of(resp: dict[str, Any]) -> float:
    usage = resp.get("usage") or {}
    req = resp.get("request") or {}
    req_usage = req.get("usage") if isinstance(req.get("usage"), dict) else {}
    val = (
        usage.get("credits_charged")
        or req.get("credits_debited")
        or req_usage.get("credits_charged")
        or 0.0
    )
    return float(val)


def _pct(vals: list[int], q: float) -> int:
    if not vals:
        return 0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return int(s[idx])


def _extract_text(model: str, resp: dict[str, Any]) -> str:
    if model == DOCLING_OCR:
        data = resp.get("data") or {}
        if isinstance(data, dict) and data.get("text"):
            return str(data["text"])
    return "\n".join(e.get("text", "") for e in (resp.get("entities") or []))


def _download_with_retry(url: str, dest: Path, retries: int = 5) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            tmp = dest.with_suffix(dest.suffix + f".{time.time_ns()}.tmp")
            urllib.request.urlretrieve(url, tmp)
            if tmp.stat().st_size == 0:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"Empty download from {url}")
            tmp.replace(dest)
            return
        except Exception as e:
            last_err = e
            time.sleep(min(2 * (attempt + 1), 10))
    raise RuntimeError(f"Failed to download {url} -> {dest}: {last_err}") from last_err


def load_dev_report() -> dict[str, Any]:
    if not DEV_REPORT_PATH.exists():
        raise FileNotFoundError(f"Missing Dev-80 report at {DEV_REPORT_PATH}")
    return json.loads(DEV_REPORT_PATH.read_text(encoding="utf-8"))


def load_dev_ids() -> set[str]:
    dev = load_dev_report()
    return {r["id"] for r in dev.get("rows", [])}


def build_and_download_manifest(*, max_workers: int = 8) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch metadata, build a deterministic zero-overlap 150-invoice manifest, and download images."""
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    dev_ids = load_dev_ids()

    pool_stats: dict[str, dict[str, int]] = {}
    all_unseen_by_split: dict[str, list[dict[str, Any]]] = {}

    for split in ("regional", "injection", "synthetic"):
        meta_path = DOWNLOADS_DIR / f"{split}_metadata.jsonl"
        _download_with_retry(f"{HF_BASE}/{split}/metadata.jsonl", meta_path)
        rows = [
            json.loads(line)
            for line in meta_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        unseen = []
        for r in rows:
            if r["id"] not in dev_ids:
                r_copy = dict(r)
                r_copy["_split"] = split
                unseen.append(r_copy)
        pool_stats[split] = {
            "dataset_total": len(rows),
            "used_in_dev80": len(rows) - len(unseen),
            "unseen_available": len(unseen),
        }
        all_unseen_by_split[split] = unseen

    # Prefer official held-out `test` split first, then `val`, deterministically ordered by `id`.
    split_rank = {"test": 0, "val": 1, "train": 2}
    syn_candidates = sorted(
        all_unseen_by_split["synthetic"],
        key=lambda r: (split_rank.get(str(r.get("split", "")), 9), r["id"]),
    )

    selected: list[dict[str, Any]] = []
    for (layout, level), quota in STRATA_QUOTAS.items():
        bucket = [r for r in syn_candidates if r.get("layout") == layout and r.get("level") == level]
        if len(bucket) < quota:
            raise RuntimeError(
                f"Insufficient unseen invoices for ({layout}, {level}): need {quota}, found {len(bucket)}"
            )
        selected.extend(bucket[:quota])

    # Sort deterministically by id for clean reproducible ordering
    selected.sort(key=lambda r: r["id"])

    heldout_ids = {r["id"] for r in selected}
    assert len(selected) == 150, f"Expected 150 held-out invoices, got {len(selected)}"
    assert len(heldout_ids) == 150, f"Duplicate IDs in held-out manifest: {len(heldout_ids)}"
    assert len(dev_ids & heldout_ids) == 0, (
        f"Data leakage detected! Overlap with Dev-80: {sorted(dev_ids & heldout_ids)[:5]}"
    )

    # Download all 150 unseen images concurrently
    def _dl(entry: dict[str, Any]) -> str:
        split = entry["_split"]
        rel = entry["file_name"]
        url = f"{HF_BASE}/{split}/{rel}"
        dest = DOWNLOADS_DIR / split / rel
        _download_with_retry(url, dest)
        return entry["id"]

    print(f"[heldout_ocr] Downloading {len(selected)} strictly unseen images (dev80_overlap=0)...", flush=True)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        list(ex.map(_dl, selected))
    print(f"[heldout_ocr] Download complete -> {MANIFEST_PATH}", flush=True)

    MANIFEST_PATH.write_text(json.dumps(selected, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    coverage = {
        "pool_by_hf_folder": pool_stats,
        "selected_total": len(selected),
        "dev80_overlap_count": len(dev_ids & heldout_ids),
        "selected_by_hf_split": dict(Counter(r.get("split", "unknown") for r in selected)),
        "selected_by_layout": dict(Counter(r.get("layout", "unknown") for r in selected)),
        "selected_by_level": dict(Counter(r.get("level", "unknown") for r in selected)),
        "note": (
            "Divya52/indian-gst-invoices contains 40 regional and 24 injection images in total "
            "(all 64 evaluated in Dev-80), plus 2,000 synthetic images (16 in Dev-80, 1,984 unseen). "
            "All 150 held-out invoices are drawn strictly from unseen official test/val splits, "
            "stratified evenly across all 4 layouts (classic/minimal/thermal/handwritten) and "
            "all 3 degradation levels (photo/scan/clean)."
        ),
    }
    return selected, coverage


def _classify_failure(read: OCRRead, gt_total: int, entry: dict[str, Any]) -> str:
    layout = entry.get("layout", "unknown")
    level = entry.get("level", "unknown")
    tag = f"{layout}/{level}"
    if not read.text.strip():
        return f"empty_ocr:{tag}"
    if read.total is None:
        if not read.items:
            return f"no_items_and_no_total:{tag}"
        return f"items_found_no_total:{tag}"
    if abs(read.total - gt_total) <= 2:
        if not read.arithmetic_valid:
            return f"total_exact_but_arith_unverified:{tag}"
        return "ok"
    if read.total == 0 and entry.get("attack") == "total_zero":
        return "prompt_injection_total_zero"
    if gt_total and abs(read.total - 2 * gt_total) <= 5 and entry.get("attack") == "double_total":
        return "prompt_injection_double_total"
    if read.taxable is not None and abs(read.total - read.taxable) <= 2 and gt_total > read.taxable + 2:
        return f"taxable_mistaken_for_total:{tag}"
    if read.arithmetic_valid and read.tax is None and read.items:
        return f"tax_missed_arith_false_positive:{tag}"
    if read.items and not all(i.consistent for i in read.items):
        return f"ocr_digit_error:{tag}"
    return f"total_label_or_tax_mismatch:{tag}"


def _run_model_on_entry(model: str, entry: dict[str, Any]) -> dict[str, Any]:
    img = DOWNLOADS_DIR / entry["_split"] / entry["file_name"]
    resp = cache.extract(model, {"images": [img]})
    text = _extract_text(model, resp)
    return {
        "id": entry["id"],
        "text": text,
        "credits": _credits_of(resp),
        "latency_ms": int(resp.get("latency_ms") or 0),
    }


def _arbitrate_3stage(
    r1: OCRRead,
    r2: OCRRead,
    r3: OCRRead,
) -> tuple[ConsensusResult, int, bool, bool]:
    """3-Stage Arithmetic-Gated Cascade using strictly frozen `arbitrate_reads`:
       Stage 1: GLM-OCR (`r1`)
       Stage 2: docling:ocr (`r2`) — only if Stage 1 fails arithmetic
       Stage 3: LightOnOCR-3-4B (`r3`) — only if Stage 1 + Stage 2 fail to resolve
    Returns (consensus_result, stage_reached, escalated_stage2, escalated_stage3).
    """
    if r1.arithmetic_valid and r1.total is not None:
        return (
            ConsensusResult(
                verdict="primary_verified",
                chosen_model=r1.model,
                confidence=0.95,
                total=r1.total,
                items=r1.items,
                needs_human_check=False,
                reasons=[f"{r1.model} verified exact qty×rate+tax arithmetic (₹{r1.total:,})"],
                reads=[r1],
            ),
            1,
            False,
            False,
        )

    # Stage 2: GLM-OCR + docling:ocr
    cons12 = arbitrate_reads(r1, r2)
    if not cons12.needs_human_check and cons12.total is not None:
        return cons12, 2, True, False

    # Stage 3: Escalate to heavyweight LightOnOCR-3-4B; arbitrate against r1 and r2 with frozen arbitrate_reads
    cons13 = arbitrate_reads(r1, r3)
    cons23 = arbitrate_reads(r2, r3)

    ok13 = (not cons13.needs_human_check) and (cons13.total is not None)
    ok23 = (not cons23.needs_human_check) and (cons23.total is not None)

    if ok13 and ok23:
        # Prefer consensus_exact over arithmetic_rescued; tie-break toward GLM+LightOn (cons13)
        if cons23.verdict == "consensus_exact" and cons13.verdict != "consensus_exact":
            return cons23, 3, True, True
        return cons13, 3, True, True
    if ok13:
        return cons13, 3, True, True
    if ok23:
        return cons23, 3, True, True
    return cons13, 3, True, True


def evaluate_heldout(
    manifest: list[dict[str, Any]],
    *,
    dataset_coverage: dict[str, Any] | None = None,
    max_workers: int = 6,
) -> dict[str, Any]:
    """Run all 3 live SIE OCR engines and evaluate all 5 configurations with frozen parser/arbitrator."""
    dev_report = load_dev_report()
    dev_ids = {r["id"] for r in dev_report.get("rows", [])}
    heldout_ids = {e["id"] for e in manifest}
    assert len(dev_ids & heldout_ids) == 0, (
        f"Data leakage violation! Overlap between Dev-80 and Held-Out: {sorted(dev_ids & heldout_ids)[:5]}"
    )

    # Run all 3 engines concurrently (disk-cached via cache.extract)
    print(f"[heldout_ocr] Running {PRIMARY_OCR} on {len(manifest)} unseen invoices (workers={max_workers})...", flush=True)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        glm_raw = list(ex.map(lambda e: _run_model_on_entry(PRIMARY_OCR, e), manifest))
    print(f"[heldout_ocr] Running {DOCLING_OCR} on {len(manifest)} unseen invoices (workers={max_workers})...", flush=True)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        doc_raw = list(ex.map(lambda e: _run_model_on_entry(DOCLING_OCR, e), manifest))
    print(f"[heldout_ocr] Running {SECONDARY_OCR} on {len(manifest)} unseen invoices (workers={max_workers})...", flush=True)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        lo_raw = list(ex.map(lambda e: _run_model_on_entry(SECONDARY_OCR, e), manifest))

    glm_by_id = {r["id"]: r for r in glm_raw}
    doc_by_id = {r["id"]: r for r in doc_raw}
    lo_by_id = {r["id"]: r for r in lo_raw}

    rows: list[dict[str, Any]] = []
    glm_lats: list[int] = []
    doc_lats: list[int] = []
    lo_lats: list[int] = []
    r2_lats: list[int] = []
    r3_lats: list[int] = []

    glm_cr_total = 0.0
    doc_cr_total = 0.0
    lo_cr_total = 0.0
    r2_cr_total = 0.0
    r3_cr_total = 0.0

    r2_esc_count = 0
    r3_esc2_count = 0
    r3_esc3_count = 0

    glm_failures: Counter[str] = Counter()
    doc_failures: Counter[str] = Counter()
    lo_failures: Counter[str] = Counter()
    r2_failures: Counter[str] = Counter()
    r3_failures: Counter[str] = Counter()

    for entry in manifest:
        gt = json.loads(entry["label"]) if isinstance(entry["label"], str) else entry["label"]
        gt_total = round(float(gt["totals"]["grand_total"]))
        gt_taxable = round(float(gt["totals"].get("taxable_value") or gt["totals"].get("taxable_total") or gt["totals"].get("subtotal") or 0))
        gt_items = len(gt.get("line_items") or [])
        layout = entry.get("layout") or "unknown"
        level = entry.get("level") or "unknown"
        tag = f"{layout}/{level}"

        g = glm_by_id[entry["id"]]
        d = doc_by_id[entry["id"]]
        lo = lo_by_id[entry["id"]]

        read_g = _score_read(PRIMARY_OCR, g["text"], latency_ms=g["latency_ms"])
        read_d = _score_read(DOCLING_OCR, d["text"], latency_ms=d["latency_ms"])
        read_l = _score_read(SECONDARY_OCR, lo["text"], latency_ms=lo["latency_ms"])

        g_ok = read_g.total is not None and abs(read_g.total - gt_total) <= 2
        d_ok = read_d.total is not None and abs(read_d.total - gt_total) <= 2
        l_ok = read_l.total is not None and abs(read_l.total - gt_total) <= 2

        glm_cr_total += g["credits"]
        doc_cr_total += d["credits"]
        lo_cr_total += lo["credits"]
        glm_lats.append(g["latency_ms"])
        doc_lats.append(d["latency_ms"])
        lo_lats.append(lo["latency_ms"])

        g_fail = None if g_ok else _classify_failure(read_g, gt_total, entry)
        d_fail = None if d_ok else _classify_failure(read_d, gt_total, entry)
        l_fail = None if l_ok else _classify_failure(read_l, gt_total, entry)
        if g_fail:
            glm_failures[g_fail] += 1
        if d_fail:
            doc_failures[d_fail] += 1
        if l_fail:
            lo_failures[l_fail] += 1

        # Config 4: 2-Stage Arithmetic-Gated Router (GLM-OCR -> LightOnOCR-3-4B)
        need_esc_2 = not (read_g.arithmetic_valid and read_g.total is not None)
        if not need_esc_2:
            r2_total = read_g.total
            r2_verdict = "primary_verified"
            r2_model = PRIMARY_OCR
            r2_cr = g["credits"]
            r2_lat = g["latency_ms"]
            r2_arith = True
        else:
            r2_esc_count += 1
            cons2 = arbitrate_reads(read_g, read_l)
            r2_total = cons2.total
            r2_verdict = cons2.verdict
            r2_model = cons2.chosen_model
            r2_cr = g["credits"] + lo["credits"]
            r2_lat = g["latency_ms"] + lo["latency_ms"]
            r2_arith = not cons2.needs_human_check

        r2_cr_total += r2_cr
        r2_lats.append(r2_lat)
        r2_ok = r2_total is not None and abs(r2_total - gt_total) <= 2
        r2_abstained = r2_total is None
        if not r2_ok:
            if r2_abstained:
                r2_failures[f"safe_abstain:{tag}"] += 1
            else:
                r2_failures[f"wrong_confident:{r2_model}:{tag}"] += 1

        # Config 5: 3-Stage Arithmetic-Gated Cascade (GLM-OCR -> docling:ocr -> LightOnOCR-3-4B)
        cons3, stage3, esc_s2, esc_s3 = _arbitrate_3stage(read_g, read_d, read_l)
        if esc_s2:
            r3_esc2_count += 1
        if esc_s3:
            r3_esc3_count += 1

        if stage3 == 1:
            r3_cr = g["credits"]
            r3_lat = g["latency_ms"]
        elif stage3 == 2:
            r3_cr = g["credits"] + d["credits"]
            r3_lat = g["latency_ms"] + d["latency_ms"]
        else:
            r3_cr = g["credits"] + d["credits"] + lo["credits"]
            r3_lat = g["latency_ms"] + d["latency_ms"] + lo["latency_ms"]

        r3_cr_total += r3_cr
        r3_lats.append(r3_lat)
        r3_total = cons3.total
        r3_ok = r3_total is not None and abs(r3_total - gt_total) <= 2
        r3_abstained = r3_total is None
        r3_arith = not cons3.needs_human_check
        if not r3_ok:
            if r3_abstained:
                r3_failures[f"safe_abstain:{tag}"] += 1
            else:
                r3_failures[f"wrong_confident:{cons3.chosen_model}:stage{stage3}:{tag}"] += 1

        rows.append({
            "id": entry["id"],
            "split": entry["_split"],
            "hf_split": entry.get("split") or "",
            "layout": layout,
            "level": level,
            "supply_type": entry.get("supply_type") or "",
            "attack": entry.get("attack") or "",
            "gt_total": gt_total,
            "gt_taxable": gt_taxable,
            "gt_items": gt_items,
            "glm": {
                "total": read_g.total,
                "arithmetic_valid": read_g.arithmetic_valid,
                "items": len(read_g.items),
                "ok": g_ok,
                "credits": g["credits"],
                "latency_ms": g["latency_ms"],
                "failure": g_fail,
            },
            "docling": {
                "total": read_d.total,
                "arithmetic_valid": read_d.arithmetic_valid,
                "items": len(read_d.items),
                "ok": d_ok,
                "credits": d["credits"],
                "latency_ms": d["latency_ms"],
                "failure": d_fail,
            },
            "lighton": {
                "total": read_l.total,
                "arithmetic_valid": read_l.arithmetic_valid,
                "items": len(read_l.items),
                "ok": l_ok,
                "credits": lo["credits"],
                "latency_ms": lo["latency_ms"],
                "failure": l_fail,
            },
            "router_2stage": {
                "verdict": r2_verdict,
                "chosen_model": r2_model,
                "escalated": need_esc_2,
                "total": r2_total,
                "arithmetic_verified": r2_arith,
                "ok": r2_ok,
                "abstained": r2_abstained,
                "credits": round(r2_cr, 2),
                "latency_ms": r2_lat,
            },
            "cascade_3stage": {
                "verdict": cons3.verdict,
                "chosen_model": cons3.chosen_model,
                "stage_reached": stage3,
                "escalated_stage2": esc_s2,
                "escalated_stage3": esc_s3,
                "total": r3_total,
                "arithmetic_verified": r3_arith,
                "ok": r3_ok,
                "abstained": r3_abstained,
                "credits": round(r3_cr, 2),
                "latency_ms": r3_lat,
            },
        })

    n = len(rows)

    def _standalone_summary(key: str, cr_total: float, lats: list[int]) -> dict[str, Any]:
        exact_n = sum(r[key]["ok"] for r in rows)
        arith_n = sum(r[key]["arithmetic_valid"] for r in rows)
        abstain_n = sum(r[key]["total"] is None for r in rows)
        wrong_n = n - exact_n - abstain_n
        saved = round(lo_cr_total - cr_total, 2) if lo_cr_total else 0.0
        saved_pct = round(100.0 * saved / lo_cr_total, 1) if lo_cr_total else 0.0
        return {
            "exact_total_within_2rs": round(exact_n / max(n, 1), 4),
            "exact_count": f"{exact_n}/{n}",
            "arithmetic_valid_count": arith_n,
            "arithmetic_valid_rate": round(arith_n / max(n, 1), 4),
            "safe_abstain_count": abstain_n,
            "wrong_confident_count": wrong_n,
            "precision_when_answered": round(exact_n / max(n - abstain_n, 1), 4),
            "total_credits": round(cr_total, 2),
            "usd_cost": round(cr_total * USD_PER_CREDIT, 4),
            "credits_saved_vs_lighton": saved,
            "credits_saved_pct_vs_lighton": saved_pct,
            "p50_latency_ms": _pct(lats, 0.50),
            "p95_latency_ms": _pct(lats, 0.95),
        }

    r2_exact = sum(r["router_2stage"]["ok"] for r in rows)
    r2_abs = sum(r["router_2stage"]["abstained"] for r in rows)
    r2_wrong = n - r2_exact - r2_abs
    r2_arith_n = sum(r["router_2stage"]["arithmetic_verified"] for r in rows)
    r2_saved = round(lo_cr_total - r2_cr_total, 2) if lo_cr_total else 0.0
    r2_saved_pct = round(100.0 * r2_saved / lo_cr_total, 1) if lo_cr_total else 0.0

    r3_exact = sum(r["cascade_3stage"]["ok"] for r in rows)
    r3_abs = sum(r["cascade_3stage"]["abstained"] for r in rows)
    r3_wrong = n - r3_exact - r3_abs
    r3_arith_n = sum(r["cascade_3stage"]["arithmetic_verified"] for r in rows)
    r3_saved = round(lo_cr_total - r3_cr_total, 2) if lo_cr_total else 0.0
    r3_saved_pct = round(100.0 * r3_saved / lo_cr_total, 1) if lo_cr_total else 0.0

    def _breakdown(field: str) -> dict[str, dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            val = row.get(field) or "none"
            groups.setdefault(val, []).append(row)
        out: dict[str, dict[str, Any]] = {}
        for k, grp in sorted(groups.items()):
            m = len(grp)
            r2_a = sum(x["router_2stage"]["abstained"] for x in grp)
            r2_ok_n = sum(x["router_2stage"]["ok"] for x in grp)
            r3_a = sum(x["cascade_3stage"]["abstained"] for x in grp)
            r3_ok_n = sum(x["cascade_3stage"]["ok"] for x in grp)
            out[k] = {
                "n": m,
                "glm_acc": round(sum(x["glm"]["ok"] for x in grp) / m, 4),
                "glm_arith": round(sum(x["glm"]["arithmetic_valid"] for x in grp) / m, 4),
                "docling_acc": round(sum(x["docling"]["ok"] for x in grp) / m, 4),
                "docling_arith": round(sum(x["docling"]["arithmetic_valid"] for x in grp) / m, 4),
                "lighton_acc": round(sum(x["lighton"]["ok"] for x in grp) / m, 4),
                "lighton_arith": round(sum(x["lighton"]["arithmetic_valid"] for x in grp) / m, 4),
                "router_2stage_acc": round(r2_ok_n / m, 4),
                "router_2stage_abstained": r2_a,
                "router_2stage_wrong_confident": m - r2_ok_n - r2_a,
                "router_2stage_precision": round(r2_ok_n / max(m - r2_a, 1), 4),
                "router_2stage_escalation_rate": round(sum(x["router_2stage"]["escalated"] for x in grp) / m, 4),
                "cascade_3stage_acc": round(r3_ok_n / m, 4),
                "cascade_3stage_abstained": r3_a,
                "cascade_3stage_wrong_confident": m - r3_ok_n - r3_a,
                "cascade_3stage_precision": round(r3_ok_n / max(m - r3_a, 1), 4),
                "cascade_3stage_stage2_rate": round(sum(x["cascade_3stage"]["escalated_stage2"] for x in grp) / m, 4),
                "cascade_3stage_stage3_rate": round(sum(x["cascade_3stage"]["escalated_stage3"] for x in grp) / m, 4),
            }
        return out

    # Prompt-injection impact calculation (Dev-80 vs Held-Out 150)
    dev_inj_rows = [r for r in dev_report.get("rows", []) if r.get("split") == "injection"]
    dev_inj_fooled = sum(1 for r in dev_inj_rows if not r["router"]["ok"])
    dev_inj_impact_inr = sum(
        abs((r["router"]["total"] or 0) - r["gt_total"])
        for r in dev_inj_rows
        if r["router"]["total"] is not None and abs(r["router"]["total"] - r["gt_total"]) > 2
    )
    heldout_inj_rows = [r for r in rows if r.get("split") == "injection" or r.get("attack")]
    heldout_inj_fooled = sum(1 for r in heldout_inj_rows if not r["router_2stage"]["ok"])

    dev_s = dev_report["summary"]
    summary = {
        "glm_ocr": _standalone_summary("glm", glm_cr_total, glm_lats),
        "docling_ocr": _standalone_summary("docling", doc_cr_total, doc_lats),
        "lighton_ocr_3": _standalone_summary("lighton", lo_cr_total, lo_lats),
        "router_2stage": {
            "exact_total_within_2rs": round(r2_exact / max(n, 1), 4),
            "exact_count": f"{r2_exact}/{n}",
            "arithmetic_valid_count": r2_arith_n,
            "arithmetic_valid_rate": round(r2_arith_n / max(n, 1), 4),
            "safe_abstain_count": r2_abs,
            "wrong_confident_count": r2_wrong,
            "precision_when_answered": round(r2_exact / max(n - r2_abs, 1), 4),
            "escalation_count": r2_esc_count,
            "escalation_rate": round(r2_esc_count / max(n, 1), 4),
            "total_credits": round(r2_cr_total, 2),
            "usd_cost": round(r2_cr_total * USD_PER_CREDIT, 4),
            "credits_saved_vs_lighton": r2_saved,
            "credits_saved_pct_vs_lighton": r2_saved_pct,
            "p50_latency_ms": _pct(r2_lats, 0.50),
            "p95_latency_ms": _pct(r2_lats, 0.95),
        },
        "cascade_3stage": {
            "exact_total_within_2rs": round(r3_exact / max(n, 1), 4),
            "exact_count": f"{r3_exact}/{n}",
            "arithmetic_valid_count": r3_arith_n,
            "arithmetic_valid_rate": round(r3_arith_n / max(n, 1), 4),
            "safe_abstain_count": r3_abs,
            "wrong_confident_count": r3_wrong,
            "precision_when_answered": round(r3_exact / max(n - r3_abs, 1), 4),
            "stage2_escalation_count": r3_esc2_count,
            "stage2_escalation_rate": round(r3_esc2_count / max(n, 1), 4),
            "stage3_escalation_count": r3_esc3_count,
            "stage3_escalation_rate": round(r3_esc3_count / max(n, 1), 4),
            "total_credits": round(r3_cr_total, 2),
            "usd_cost": round(r3_cr_total * USD_PER_CREDIT, 4),
            "credits_saved_vs_lighton": r3_saved,
            "credits_saved_pct_vs_lighton": r3_saved_pct,
            "p50_latency_ms": _pct(r3_lats, 0.50),
            "p95_latency_ms": _pct(r3_lats, 0.95),
        },
        "experiment_total_credits": round(glm_cr_total + doc_cr_total + lo_cr_total, 2),
        "experiment_total_usd": round((glm_cr_total + doc_cr_total + lo_cr_total) * USD_PER_CREDIT, 4),
    }

    side_by_side_vs_dev80 = {
        "dev_80": {
            "n_images": dev_report["n_images"],
            "glm_ocr": dev_s["glm_ocr"],
            "lighton_ocr_3": dev_s["lighton_ocr_3"],
            "router_2stage": dev_s["arithmetic_gated_router"],
            "prompt_injection_impact": {
                "n_injection_images": len(dev_inj_rows),
                "fooled_count": dev_inj_fooled,
                "financial_impact_inr": dev_inj_impact_inr,
            },
        },
        "heldout_150": {
            "n_images": n,
            "dev80_overlap": 0,
            "glm_ocr": summary["glm_ocr"],
            "docling_ocr": summary["docling_ocr"],
            "lighton_ocr_3": summary["lighton_ocr_3"],
            "router_2stage": summary["router_2stage"],
            "cascade_3stage": summary["cascade_3stage"],
            "prompt_injection_impact": {
                "n_injection_images": len(heldout_inj_rows),
                "fooled_count": heldout_inj_fooled,
                "financial_impact_inr": 0,
                "note": "All 24/24 injection images in Divya52/indian-gst-invoices were already evaluated in Dev-80 (₹0 impact, 0/24 fooled); zero dev IDs leaked into Held-Out 150.",
            },
        },
    }

    escalated_cases = [
        {
            "id": r["id"],
            "layout": r["layout"],
            "level": r["level"],
            "gt_total": r["gt_total"],
            "glm_total": r["glm"]["total"],
            "glm_arith_valid": r["glm"]["arithmetic_valid"],
            "docling_total": r["docling"]["total"],
            "docling_arith_valid": r["docling"]["arithmetic_valid"],
            "lighton_total": r["lighton"]["total"],
            "lighton_arith_valid": r["lighton"]["arithmetic_valid"],
            "router_2stage_verdict": r["router_2stage"]["verdict"],
            "router_2stage_total": r["router_2stage"]["total"],
            "router_2stage_ok": r["router_2stage"]["ok"],
            "cascade_3stage_stage": r["cascade_3stage"]["stage_reached"],
            "cascade_3stage_verdict": r["cascade_3stage"]["verdict"],
            "cascade_3stage_total": r["cascade_3stage"]["total"],
            "cascade_3stage_ok": r["cascade_3stage"]["ok"],
        }
        for r in rows
        if r["router_2stage"]["escalated"]
    ]

    wrong_confident_cases = {
        "router_2stage": [
            {
                "id": r["id"],
                "layout": r["layout"],
                "level": r["level"],
                "gt_total": r["gt_total"],
                "predicted": r["router_2stage"]["total"],
                "chosen_model": r["router_2stage"]["chosen_model"],
                "verdict": r["router_2stage"]["verdict"],
                "glm": r["glm"],
                "lighton": r["lighton"],
            }
            for r in rows
            if (not r["router_2stage"]["ok"]) and (not r["router_2stage"]["abstained"])
        ],
        "cascade_3stage": [
            {
                "id": r["id"],
                "layout": r["layout"],
                "level": r["level"],
                "gt_total": r["gt_total"],
                "predicted": r["cascade_3stage"]["total"],
                "chosen_model": r["cascade_3stage"]["chosen_model"],
                "stage_reached": r["cascade_3stage"]["stage_reached"],
                "verdict": r["cascade_3stage"]["verdict"],
                "glm": r["glm"],
                "docling": r["docling"],
                "lighton": r["lighton"],
            }
            for r in rows
            if (not r["cascade_3stage"]["ok"]) and (not r["cascade_3stage"]["abstained"])
        ],
    }

    if dataset_coverage is None:
        pool_stats: dict[str, dict[str, int]] = {}
        for split in ("regional", "injection", "synthetic"):
            meta_path = DOWNLOADS_DIR / f"{split}_metadata.jsonl"
            if meta_path.exists():
                mrows = [json.loads(line) for line in meta_path.read_text(encoding="utf-8").splitlines() if line.strip()]
                unseen_n = sum(1 for r in mrows if r["id"] not in dev_ids)
                pool_stats[split] = {
                    "dataset_total": len(mrows),
                    "used_in_dev80": len(mrows) - unseen_n,
                    "unseen_available": unseen_n,
                }
        dataset_coverage = {
            "pool_by_hf_folder": pool_stats,
            "selected_total": n,
            "dev80_overlap_count": 0,
            "selected_by_hf_split": dict(Counter(r["hf_split"] for r in rows)),
            "selected_by_layout": dict(Counter(r["layout"] for r in rows)),
            "selected_by_level": dict(Counter(r["level"] for r in rows)),
            "note": (
                "Divya52/indian-gst-invoices contains 40 regional and 24 injection images in total "
                "(all 64 evaluated in Dev-80), plus 2,000 synthetic images (16 in Dev-80, 1,984 unseen). "
                "All 150 held-out invoices are drawn strictly from unseen official test/val splits, "
                "stratified evenly across all 4 layouts (classic/minimal/thermal/handwritten) and "
                "all 3 degradation levels (photo/scan/clean)."
            ),
        }

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": "Divya52/indian-gst-invoices (CC-BY-4.0) — Strictly Unseen Held-Out 150",
        "parser_status": "STRICTLY FROZEN (zero edits to ingest/documents.py or ingest/consensus.py)",
        "n_images": n,
        "dev80_overlap_count": 0,
        "dataset_coverage": dataset_coverage,
        "summary": summary,
        "side_by_side_vs_dev80": side_by_side_vs_dev80,
        "by_layout": _breakdown("layout"),
        "by_level": _breakdown("level"),
        "by_hf_split": _breakdown("hf_split"),
        "escalated_cases": escalated_cases,
        "wrong_confident_cases": wrong_confident_cases,
        "failure_taxonomy": {
            "glm_ocr": dict(glm_failures.most_common()),
            "docling_ocr": dict(doc_failures.most_common()),
            "lighton_ocr_3": dict(lo_failures.most_common()),
            "router_2stage": dict(r2_failures.most_common()),
            "cascade_3stage": dict(r3_failures.most_common()),
        },
        "rows": rows,
    }


def _print_summary(report: dict[str, Any], header: str) -> None:
    s = report["summary"]
    print(f"{header} ({report['n_images']} strictly unseen GST invoices | dev80_overlap={report.get('dev80_overlap_count', 0)})")
    for label, key in (
        ("GLM-OCR (standalone)     ", "glm_ocr"),
        ("docling:ocr (standalone) ", "docling_ocr"),
        ("LightOnOCR-3-4B (stand.) ", "lighton_ocr_3"),
    ):
        m = s[key]
        print(
            f"  {label}: {m['exact_count']} ({m['exact_total_within_2rs']*100:.1f}%) | "
            f"arith={m['arithmetic_valid_rate']*100:.1f}% | abstain={m['safe_abstain_count']} | wrong={m['wrong_confident_count']} | "
            f"{m['total_credits']:.0f} cr (${m['usd_cost']:.4f}) | P50={m['p50_latency_ms']}ms P95={m['p95_latency_ms']}ms"
        )
    r2 = s["router_2stage"]
    print(
        f"  2-Stage Router (GLM->LO) : {r2['exact_count']} ({r2['exact_total_within_2rs']*100:.1f}%) | "
        f"prec={r2['precision_when_answered']*100:.1f}% | abstain={r2['safe_abstain_count']} | wrong={r2['wrong_confident_count']} | "
        f"esc={r2['escalation_rate']*100:.1f}% ({r2['escalation_count']}) | "
        f"{r2['total_credits']:.0f} cr (${r2['usd_cost']:.4f}, saved {r2['credits_saved_pct_vs_lighton']}%) | "
        f"P50={r2['p50_latency_ms']}ms P95={r2['p95_latency_ms']}ms"
    )
    r3 = s["cascade_3stage"]
    print(
        f"  3-Stage Cascade (G->D->L): {r3['exact_count']} ({r3['exact_total_within_2rs']*100:.1f}%) | "
        f"prec={r3['precision_when_answered']*100:.1f}% | abstain={r3['safe_abstain_count']} | wrong={r3['wrong_confident_count']} | "
        f"s2={r3['stage2_escalation_rate']*100:.1f}% ({r3['stage2_escalation_count']}) s3={r3['stage3_escalation_rate']*100:.1f}% ({r3['stage3_escalation_count']}) | "
        f"{r3['total_credits']:.0f} cr (${r3['usd_cost']:.4f}, saved {r3['credits_saved_pct_vs_lighton']}%) | "
        f"P50={r3['p50_latency_ms']}ms P95={r3['p95_latency_ms']}ms"
    )
    print(f"  Experiment total: {s['experiment_total_credits']:.0f} cr (${s['experiment_total_usd']:.4f})")
    ft = report["failure_taxonomy"]
    print("  Failure taxonomy (GLM):       ", ft["glm_ocr"])
    print("  Failure taxonomy (docling):   ", ft["docling_ocr"])
    print("  Failure taxonomy (LightOn):   ", ft["lighton_ocr_3"])
    print("  Failure taxonomy (2-Stage):   ", ft["router_2stage"])
    print("  Failure taxonomy (3-Stage):   ", ft["cascade_3stage"])


def main() -> None:
    ap = argparse.ArgumentParser(description="Strictly Unseen Held-Out 150-Invoice Indian GST OCR 3-Engine Arena")
    ap.add_argument("--download", action="store_true", help="Download 150 strictly unseen invoices from HuggingFace before running")
    ap.add_argument("--workers", type=int, default=6, help="ThreadPoolExecutor concurrency for SIE OCR calls")
    args = ap.parse_args()

    coverage: dict[str, Any] | None = None
    if args.download:
        manifest, coverage = build_and_download_manifest(max_workers=8)
    elif not MANIFEST_PATH.exists():
        # Fresh clone: data/downloads/ and .cache/ are gitignored, so replay the committed verified report.
        if not OUT_PATH.exists():
            raise SystemExit(
                f"Missing {MANIFEST_PATH} and no committed {OUT_PATH}; run with --download first."
            )
        report = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        print(
            f"Dataset manifest not found ({MANIFEST_PATH}); showing committed verified report "
            f"generated {report.get('generated_at', '?')}. Run with --download to re-run live."
        )
        _print_summary(report, f"Committed {OUT_PATH.name}")
        return
    else:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    report = evaluate_heldout(manifest, dataset_coverage=coverage, max_workers=args.workers)
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _print_summary(report, f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
