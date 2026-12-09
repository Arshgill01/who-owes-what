"""Blind court exam: full, verbatim judgments the system never saw during development.

The answer key (`data/real/blind_exam/answer_key.json`) was labelled by hand from each judgment's
pleadings and operative order *before* any model run. This script runs the existing, unchanged
raw-judgment pipeline (`ledger.court_extractor.extract_and_verify_judgment`) on each full text and
scores the decree principal (exact, within Rs 1 for paise rounding).

Nothing here tunes prompts or rules to the exam. Failures are recorded, not hidden.

Run: uv run python -m who_owes_what.evals.blind_court_exam [--workers 4]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..ledger.court_extractor import extract_and_verify_judgment
from ..ledger.judgment_reader import read_full_judgment

ROOT = Path(__file__).resolve().parents[3]
EXAM_DIR = ROOT / "data" / "real" / "blind_exam"
KEY_PATH = EXAM_DIR / "answer_key.json"
OUT_DIR = ROOT / "data"
DEV_CASES = ROOT / "data" / "real" / "cases"
DEV_TEXTS = ROOT / "data" / "real" / "judgment_full_texts"
TOLERANCE = 1  # rupees, for paise rounding only


def _dev_key() -> dict[str, Any]:
    """The 10 development judgments, full verbatim text (the original excerpts were hand-condensed)."""
    cases = []
    for p in sorted(DEV_CASES.glob("*.json")):
        d = json.loads(p.read_text())
        cases.append({"id": p.stem, "case": d["case"], "source_url": d["source_url"], "outcome": "dev",
                      "claimed_principal": d["expected"]["claimed"], "decree_principal": d["expected"]["court_decree_principal"],
                      "_text": DEV_TEXTS / f"{p.stem}.txt"})
    return {"labelled_at": "dev set (labels from data/real/cases)", "cases": cases}


def _run_one(case: dict[str, Any], reader: str = "condensed") -> dict[str, Any]:
    text = Path(case.get("_text") or EXAM_DIR / "texts" / f"{case['id']}.txt").read_text(encoding="utf-8")
    row: dict[str, Any] = {
        "id": case["id"],
        "case": case["case"],
        "source_url": case["source_url"],
        "outcome": case["outcome"],
        "text_chars": len(text),
        "expected_claimed": case["claimed_principal"],
        "expected_decree": case["decree_principal"],
    }
    t0 = time.perf_counter()
    try:
        if reader == "condensed":
            res = read_full_judgment(text, case_name=case["case"])
        else:
            res = extract_and_verify_judgment(text, case_name=case["case"])
    except Exception as exc:  # recorded as a failure, never retried with a tweaked prompt
        row.update(status="error", error=f"{type(exc).__name__}: {str(exc)[:300]}")
        row["latency_ms"] = round((time.perf_counter() - t0) * 1000)
        return row
    got = int(res["computed_decree_principal"])
    row.update(
        status="ok",
        got_claimed=int(res["claimed"]),
        got_decree=got,
        held_by_rule=int(res["held_by_rule"]),
        in_dispute=int(res["in_dispute"]),
        diff=got - case["decree_principal"],
        decree_exact=abs(got - case["decree_principal"]) <= TOLERANCE,
        claimed_exact=abs(int(res["claimed"]) - case["claimed_principal"]) <= TOLERANCE,
        fallback_from_benchmark=bool(res.get("fallback_from_benchmark")),
        credits=res.get("credits", {}).get("total_credits"),
        usd=res.get("credits", {}).get("total_usd"),
        latency_ms=res.get("latency_ms", {}).get("total"),
        verdicts={k: v["answer"] for k, v in res.get("system_one_verdicts", {}).items()},
        lines=res.get("extracted_lines"),
        reader=res.get("reader"),
    )
    return row


def run(workers: int = 4, *, split: str = "blind", reader: str = "condensed") -> dict[str, Any]:
    if split == "blind":
        key_bytes = KEY_PATH.read_bytes()
        key = json.loads(key_bytes)
    else:
        key = _dev_key()
        key_bytes = json.dumps([{k: v for k, v in c.items() if k != "_text"} for c in key["cases"]]).encode()
    with ThreadPoolExecutor(max_workers=workers) as ex:
        rows = list(ex.map(lambda c: _run_one(c, reader), key["cases"]))
    ok = [r for r in rows if r["status"] == "ok"]
    exact = [r for r in ok if r["decree_exact"]]
    by_outcome: dict[str, dict[str, int]] = {}
    for r in rows:
        b = by_outcome.setdefault(r["outcome"], {"n": 0, "exact": 0})
        b["n"] += 1
        b["exact"] += int(bool(r.get("decree_exact")))
    report = {
        "split": split,
        "reader": reader,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "answer_key_sha256": hashlib.sha256(key_bytes).hexdigest(),
        "answer_key_labelled_at": key["labelled_at"],
        "n_cases": len(rows),
        "n_errors": len(rows) - len(ok),
        "decree_exact": len(exact),
        "claimed_exact": sum(1 for r in ok if r["claimed_exact"]),
        "by_outcome": by_outcome,
        "total_usd": round(sum(r.get("usd") or 0 for r in ok), 4),
        "rows": rows,
    }
    out_path = OUT_DIR / f"court_exam_{split}_{reader}.json"
    out_path.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--split", choices=["blind", "dev"], default="blind")
    ap.add_argument("--reader", choices=["condensed", "whole"], default="condensed")
    a = ap.parse_args()
    rep = run(a.workers, split=a.split, reader=a.reader)
    print(f"decree exact {rep['decree_exact']}/{rep['n_cases']} · claimed exact {rep['claimed_exact']}"
          f" · errors {rep['n_errors']} · ${rep['total_usd']}")
    for r in rep["rows"]:
        mark = "✓" if r.get("decree_exact") else ("!" if r["status"] == "error" else "✗")
        got = r.get("got_decree", r.get("error", ""))
        print(f" {mark} {r['case'][:58]:58} want {r['expected_decree']:>9,} got {got}")


if __name__ == "__main__":
    main()
