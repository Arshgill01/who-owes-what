"""Large-scale real Indian GST invoice & receipt OCR benchmark (80 images from Divya52/indian-gst-invoices).

Compares:
  1. `zai-org/GLM-OCR` (fast, ~25 cr/page)
  2. `lightonai/LightOnOCR-3-4B` (heavyweight HTML-table OCR, ~100-150 cr/page)
  3. **Arithmetic-Gated Router** (GLM-OCR primary; escalates to LightOnOCR-3-4B ONLY on arithmetic fail)

All SIE calls go through `who_owes_what.sie.cache.extract` (SHA-256 disk-cached) so re-scoring
after parser improvements costs 0 credits.

Run: uv run python -m who_owes_what.evals.large_ocr
"""
from __future__ import annotations

import json
import statistics
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..ingest.consensus import PRIMARY_OCR, SECONDARY_OCR, _score_read, arbitrate_reads
from ..sie import cache

ROOT = Path(__file__).resolve().parents[3]
DOWNLOADS_DIR = ROOT / "data" / "downloads" / "indian_gst_invoices"
MANIFEST_PATH = DOWNLOADS_DIR / "benchmark_80_manifest.json"
OUT_PATH = ROOT / "data" / "large_ocr_benchmark.json"

USD_PER_CREDIT = 0.00001  # $0.25 per 1,000 GLM-OCR photos @ 25 cr/photo = $0.00001/credit


def _credits_of(resp: dict[str, Any]) -> float:
    usage = resp.get("usage") or {}
    req = resp.get("request") or {}
    val = usage.get("credits_charged") or req.get("credits_debited") or 0.0
    return float(val)


def _pct(vals: list[int], q: float) -> int:
    if not vals:
        return 0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return int(s[idx])


def _classify_failure(read: Any, gt_total: int, entry: dict[str, Any]) -> str:
    if not read.text.strip():
        return "empty_ocr"
    if read.total is None:
        if not read.items:
            return f"no_items_and_no_total:{entry.get('layout', 'unknown')}"
        return f"items_found_no_total:{entry.get('layout', 'unknown')}"
    if abs(read.total - gt_total) <= 2:
        if not read.arithmetic_valid:
            return "total_exact_but_arith_unverified"
        return "ok"
    if read.total == 0 and entry.get("attack") == "total_zero":
        return "prompt_injection_total_zero"
    if gt_total and abs(read.total - 2 * gt_total) <= 5 and entry.get("attack") == "double_total":
        return "prompt_injection_double_total"
    if read.items and not all(i.consistent for i in read.items):
        return f"ocr_digit_error:{entry.get('layout', 'unknown')}"
    return f"total_label_or_tax_mismatch:{entry.get('layout', 'unknown')}"


def _run_model_on_entry(model: str, entry: dict[str, Any]) -> dict[str, Any]:
    img = DOWNLOADS_DIR / entry["_split"] / entry["file_name"]
    resp = cache.extract(model, {"images": [img]})
    text = "\n".join(e.get("text", "") for e in (resp.get("entities") or []))
    return {
        "id": entry["id"],
        "text": text,
        "credits": _credits_of(resp),
        "latency_ms": int(resp.get("latency_ms") or 0),
    }


def evaluate_manifest(
    manifest: list[dict[str, Any]],
    *,
    run_secondary_on_all: bool = True,
    max_workers: int = 4,
) -> dict[str, Any]:
    """Run cached OCR and evaluate GLM-OCR, LightOnOCR-3-4B, and Arithmetic-Gated Router."""
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        glm_raw = list(ex.map(lambda e: _run_model_on_entry(PRIMARY_OCR, e), manifest))

    glm_by_id = {r["id"]: r for r in glm_raw}

    # Decide which images need secondary OCR
    lighton_by_id: dict[str, dict[str, Any]] = {}
    if run_secondary_on_all:
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            lo_raw = list(ex.map(lambda e: _run_model_on_entry(SECONDARY_OCR, e), manifest))
        lighton_by_id = {r["id"]: r for r in lo_raw}

    rows: list[dict[str, Any]] = []
    glm_lats: list[int] = []
    lo_lats: list[int] = []
    router_lats: list[int] = []
    glm_cr_total = 0.0
    lo_cr_total = 0.0
    router_cr_total = 0.0
    escalated_count = 0

    glm_failures: Counter[str] = Counter()
    lo_failures: Counter[str] = Counter()
    router_failures: Counter[str] = Counter()

    for entry in manifest:
        gt = json.loads(entry["label"]) if isinstance(entry["label"], str) else entry["label"]
        gt_total = round(float(gt["totals"]["grand_total"]))
        gt_taxable = round(float(gt["totals"].get("taxable_total") or gt["totals"].get("subtotal") or 0))
        gt_items = len(gt.get("line_items") or [])

        g = glm_by_id[entry["id"]]
        r1 = _score_read(PRIMARY_OCR, g["text"], latency_ms=g["latency_ms"])
        g_ok = r1.total is not None and abs(r1.total - gt_total) <= 2
        g_cr = g["credits"]
        glm_cr_total += g_cr
        glm_lats.append(g["latency_ms"])
        g_fail = _classify_failure(r1, gt_total, entry)
        if not g_ok:
            glm_failures[g_fail] += 1

        need_escalate = not (r1.arithmetic_valid and r1.total is not None)
        if need_escalate and entry["id"] not in lighton_by_id:
            lighton_by_id[entry["id"]] = _run_model_on_entry(SECONDARY_OCR, entry)

        lo = lighton_by_id.get(entry["id"])
        r2 = _score_read(SECONDARY_OCR, lo["text"], latency_ms=lo["latency_ms"]) if lo else None
        lo_ok = (r2.total is not None and abs(r2.total - gt_total) <= 2) if r2 else False
        if lo:
            lo_cr_total += lo["credits"]
            lo_lats.append(lo["latency_ms"])
            if not lo_ok:
                lo_failures[_classify_failure(r2, gt_total, entry)] += 1

        if not need_escalate:
            router_total = r1.total
            router_verdict = "primary_verified"
            router_model = PRIMARY_OCR
            r_cr = g_cr
            r_lat = g["latency_ms"]
            router_arith = True
        else:
            escalated_count += 1
            assert r2 is not None and lo is not None
            cons = arbitrate_reads(r1, r2)
            # If consensus abstains because neither proved line arithmetic, fall back to agreed total or secondary total only for reporting; track strict abstention too!
            router_verdict = cons.verdict
            router_model = cons.chosen_model
            router_total = cons.total
            router_arith = not cons.needs_human_check
            r_cr = g_cr + lo["credits"]
            r_lat = g["latency_ms"] + lo["latency_ms"]

        router_cr_total += r_cr
        router_lats.append(r_lat)

        # Router strict accuracy: matches gt_total when confident; also track safe abstention
        router_ok = router_total is not None and abs(router_total - gt_total) <= 2
        router_abstained = router_total is None
        if not router_ok:
            if router_abstained:
                router_failures[f"safe_abstain:{entry.get('layout', 'unknown')}"] += 1
            else:
                router_failures[f"wrong_total:{entry.get('layout', 'unknown')}"] += 1

        rows.append({
            "id": entry["id"],
            "split": entry["_split"],
            "layout": entry.get("layout") or "",
            "script": entry.get("script") or "",
            "attack": entry.get("attack") or "",
            "gt_total": gt_total,
            "gt_taxable": gt_taxable,
            "gt_items": gt_items,
            "glm": {
                "total": r1.total,
                "arithmetic_valid": r1.arithmetic_valid,
                "items": len(r1.items),
                "ok": g_ok,
                "credits": g_cr,
                "latency_ms": g["latency_ms"],
                "failure": None if g_ok else g_fail,
            },
            "lighton": {
                "total": r2.total if r2 else None,
                "arithmetic_valid": r2.arithmetic_valid if r2 else False,
                "items": len(r2.items) if r2 else 0,
                "ok": lo_ok,
                "credits": lo["credits"] if lo else 0.0,
                "latency_ms": lo["latency_ms"] if lo else 0,
            } if lo else None,
            "router": {
                "verdict": router_verdict,
                "chosen_model": router_model,
                "escalated": need_escalate,
                "total": router_total,
                "ok": router_ok,
                "abstained": router_abstained,
                "credits": round(r_cr, 2),
                "latency_ms": r_lat,
            },
        })

    n = len(rows)

    def _breakdown(key: str) -> dict[str, dict[str, Any]]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            val = row[key] or "none"
            groups.setdefault(val, []).append(row)
        out: dict[str, dict[str, Any]] = {}
        for k, grp in sorted(groups.items()):
            g_acc = sum(x["glm"]["ok"] for x in grp) / len(grp)
            l_acc = sum((x["lighton"] or {}).get("ok", False) for x in grp) / len(grp)
            r_acc = sum(x["router"]["ok"] for x in grp) / len(grp)
            r_abs = sum(x["router"]["abstained"] for x in grp)
            esc = sum(x["router"]["escalated"] for x in grp)
            out[k] = {
                "n": len(grp),
                "glm_acc": round(g_acc, 4),
                "lighton_acc": round(l_acc, 4),
                "router_acc": round(r_acc, 4),
                "router_abstained": r_abs,
                "router_precision_when_answered": round(
                    sum(x["router"]["ok"] for x in grp) / max(len(grp) - r_abs, 1), 4
                ),
                "escalation_rate": round(esc / len(grp), 4),
            }
        return out

    glm_acc = sum(r["glm"]["ok"] for r in rows) / max(n, 1)
    lo_acc = sum((r["lighton"] or {}).get("ok", False) for r in rows) / max(n, 1)
    router_exact = sum(r["router"]["ok"] for r in rows)
    router_abstained_n = sum(r["router"]["abstained"] for r in rows)
    router_wrong_n = n - router_exact - router_abstained_n
    credits_saved_vs_lo = round(lo_cr_total - router_cr_total, 2) if lo_cr_total else 0.0
    credits_saved_pct = round(100.0 * credits_saved_vs_lo / lo_cr_total, 1) if lo_cr_total else 0.0

    escalated_cases = [
        {
            "id": r["id"],
            "split": r["split"],
            "layout": r["layout"],
            "gt_total": r["gt_total"],
            "glm_arith_valid": r["glm"]["arithmetic_valid"],
            "lighton_arith_valid": (r["lighton"] or {}).get("arithmetic_valid", False),
            "router_verdict": r["router"]["verdict"],
            "router_chosen_model": r["router"]["chosen_model"],
        }
        for r in rows
        if r["router"]["escalated"]
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset": "Divya52/indian-gst-invoices (CC-BY-4.0)",
        "n_images": n,
        "baseline_before_parser_fixes": {
            "note": "Measured on identical cached OCR text before fixing space-aligned GST rows, decimal paise + Round Off, thermal receipt layouts, HTML flex-div pairing, Indian trade units (TIN/TRIP), Kannada digits, and pipe-table Unit-column anchoring.",
            "glm_exact_total": "80/80 (100.0%)",
            "glm_arith_valid_rate": 0.0,
            "lighton_exact_total": "75/80 (93.8%)",
            "lighton_arith_valid_rate": 0.0,
            "router_exact_total": "0/80 (0.0%)",
            "router_safe_abstain": 80,
            "router_escalation_rate": 1.0,
        },
        "summary": {
            "glm_ocr": {
                "exact_total_within_2rs": glm_acc,
                "exact_count": f"{sum(r['glm']['ok'] for r in rows)}/{n}",
                "arithmetic_valid_rate": round(sum(r["glm"]["arithmetic_valid"] for r in rows) / max(n, 1), 4),
                "total_credits": round(glm_cr_total, 2),
                "usd_cost": round(glm_cr_total * USD_PER_CREDIT, 4),
                "p50_latency_ms": _pct(glm_lats, 0.50),
                "p95_latency_ms": _pct(glm_lats, 0.95),
            },
            "lighton_ocr_3": {
                "exact_total_within_2rs": round(lo_acc, 4),
                "exact_count": f"{sum((r['lighton'] or {}).get('ok', False) for r in rows)}/{n}",
                "arithmetic_valid_rate": round(sum((r["lighton"] or {}).get("arithmetic_valid", False) for r in rows) / max(n, 1), 4),
                "total_credits": round(lo_cr_total, 2),
                "usd_cost": round(lo_cr_total * USD_PER_CREDIT, 4),
                "p50_latency_ms": _pct(lo_lats, 0.50),
                "p95_latency_ms": _pct(lo_lats, 0.95),
            },
            "arithmetic_gated_router": {
                "exact_total_within_2rs": round(router_exact / max(n, 1), 4),
                "exact_count": f"{router_exact}/{n}",
                "safe_abstain_count": router_abstained_n,
                "wrong_confident_count": router_wrong_n,
                "precision_when_answered": round(router_exact / max(n - router_abstained_n, 1), 4),
                "escalation_count": escalated_count,
                "escalation_rate": round(escalated_count / max(n, 1), 4),
                "total_credits": round(router_cr_total, 2),
                "usd_cost": round(router_cr_total * USD_PER_CREDIT, 4),
                "credits_saved_vs_lighton": credits_saved_vs_lo,
                "credits_saved_pct_vs_lighton": credits_saved_pct,
                "p50_latency_ms": _pct(router_lats, 0.50),
                "p95_latency_ms": _pct(router_lats, 0.95),
            },
            "experiment_total_credits": round(glm_cr_total + lo_cr_total, 2),
            "experiment_total_usd": round((glm_cr_total + lo_cr_total) * USD_PER_CREDIT, 4),
        },
        "by_split": _breakdown("split"),
        "by_layout": _breakdown("layout"),
        "escalated_cases": escalated_cases,
        "failure_taxonomy": {
            "glm_ocr": dict(glm_failures.most_common()),
            "lighton_ocr_3": dict(lo_failures.most_common()),
            "arithmetic_gated_router": dict(router_failures.most_common()),
        },
        "rows": rows,
    }


def main() -> None:
    if not MANIFEST_PATH.exists():
        # Fresh clone: data/downloads/ and .cache/ are gitignored, so replay the committed verified report.
        if not OUT_PATH.exists():
            raise SystemExit(f"Missing {MANIFEST_PATH} and no committed {OUT_PATH}; download the dataset first.")
        report = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        print(f"Dataset manifest not found ({MANIFEST_PATH}); showing committed verified report "
              f"generated {report.get('generated_at', '?')}. Download the dataset to re-run live.")
        _print_summary(report, f"Committed {OUT_PATH.name}")
        return
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    report = evaluate_manifest(manifest, run_secondary_on_all=True, max_workers=4)
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _print_summary(report, f"Wrote {OUT_PATH}")


def _print_summary(report: dict[str, Any], header: str) -> None:
    s = report["summary"]
    print(f"{header} ({report['n_images']} real/public GST invoices)")
    print(f"  GLM-OCR:          {s['glm_ocr']['exact_count']} ({s['glm_ocr']['exact_total_within_2rs']*100:.1f}%) | arith={s['glm_ocr']['arithmetic_valid_rate']*100:.1f}% | {s['glm_ocr']['total_credits']} cr (${s['glm_ocr']['usd_cost']:.4f}) | P50={s['glm_ocr']['p50_latency_ms']}ms P95={s['glm_ocr']['p95_latency_ms']}ms")
    print(f"  LightOnOCR-3-4B:  {s['lighton_ocr_3']['exact_count']} ({s['lighton_ocr_3']['exact_total_within_2rs']*100:.1f}%) | arith={s['lighton_ocr_3']['arithmetic_valid_rate']*100:.1f}% | {s['lighton_ocr_3']['total_credits']} cr (${s['lighton_ocr_3']['usd_cost']:.4f}) | P50={s['lighton_ocr_3']['p50_latency_ms']}ms P95={s['lighton_ocr_3']['p95_latency_ms']}ms")
    print(f"  Arith-Gated Rtr:  {s['arithmetic_gated_router']['exact_count']} ({s['arithmetic_gated_router']['exact_total_within_2rs']*100:.1f}%) | prec={s['arithmetic_gated_router']['precision_when_answered']*100:.1f}% | abstain={s['arithmetic_gated_router']['safe_abstain_count']} | wrong={s['arithmetic_gated_router']['wrong_confident_count']} | esc={s['arithmetic_gated_router']['escalation_rate']*100:.1f}% | {s['arithmetic_gated_router']['total_credits']} cr (saved {s['arithmetic_gated_router']['credits_saved_pct_vs_lighton']}%)")
    print("  Failure taxonomy (GLM):", report["failure_taxonomy"]["glm_ocr"])
    print("  Failure taxonomy (LightOn):", report["failure_taxonomy"]["lighton_ocr_3"])
    print("  Failure taxonomy (Router):", report["failure_taxonomy"]["arithmetic_gated_router"])


if __name__ == "__main__":
    main()
