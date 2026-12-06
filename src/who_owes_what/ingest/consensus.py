"""Dual-OCR cross-model consensus & arithmetic arbitration (`GLM-OCR` vs `LightOnOCR-3-4B`).

Instead of blindly trusting a single OCR engine on phone-photographed bills or handwritten
*kaccha parchi* chits, this module runs both SIE OCR models, parses each output via our
arithmetic-aligned table parser (`documents.py`), and arbitrates deterministically:

  1. Both agree + arithmetic passes (`qty × rate == amount`, `taxable + tax == total`) → HIGH confidence
  2. One model passes arithmetic and the other fails → Arithmetic Arbitrator selects the valid read
  3. Both disagree on total or both fail arithmetic → ABSTAIN (`needs_human_check=True`, `ocr_disagreement`)
     and surface a side-by-side diff so the agent asks instead of guessing.
"""
from __future__ import annotations

import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..sie import cache
from .documents import LineItem, labelled_amount, labelled_float, parse_line_items
from .normalize import amount as parse_amount

PRIMARY_OCR = "zai-org/GLM-OCR"
SECONDARY_OCR = "lightonai/LightOnOCR-3-4B"


@dataclass
class OCRRead:
    model: str
    text: str
    items: list[LineItem]
    taxable: int | None
    tax: int | None
    total: int | None
    arithmetic_valid: bool
    latency_ms: int = 0


@dataclass
class ConsensusResult:
    verdict: str                           # consensus_exact | arithmetic_rescued | disagreement_abstain | unreadable
    chosen_model: str | None
    confidence: float
    total: int | None
    items: list[LineItem]
    needs_human_check: bool
    reasons: list[str]
    reads: list[OCRRead] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "chosen_model": self.chosen_model,
            "confidence": self.confidence,
            "total": self.total,
            "items": [asdict(i) for i in self.items],
            "needs_human_check": self.needs_human_check,
            "reasons": self.reasons,
            "reads": [
                {
                    "model": r.model,
                    "text": r.text,
                    "items": [asdict(i) for i in r.items],
                    "taxable": r.taxable,
                    "tax": r.tax,
                    "total": r.total,
                    "arithmetic_valid": r.arithmetic_valid,
                    "latency_ms": r.latency_ms,
                }
                for r in self.reads
            ],
        }


def _normalize_ocr_text(text: str) -> str:
    """Convert HTML <table> and flex <div> blocks (emitted by LightOnOCR-3-4B) into clean lines."""
    if "<" not in text:
        return text

    def _strip_tags(s: str) -> str:
        s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
        s = re.sub(r"<[^>]+>", "", s)
        return re.sub(r"\s+", " ", s).strip()

    def _table_to_pipes(m: re.Match) -> str:
        rows = []
        for tr in re.findall(r"<tr\b[^>]*>(.*?)</tr>", m.group(0), flags=re.I | re.S):
            cells = [_strip_tags(c) for c in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]>", tr, flags=re.I | re.S)]
            if cells:
                rows.append(" | ".join(cells))
        return "\n".join(rows)

    def _flex_div_pair(m: re.Match) -> str:
        # Pair parallel two-column flex divs (e.g. thermal summary labels in left <div>, amounts in right <div>)
        left_lines = [_strip_tags(x) for x in re.split(r"<br\s*/?>", m.group(1), flags=re.I) if _strip_tags(x)]
        right_lines = [_strip_tags(x) for x in re.split(r"<br\s*/?>", m.group(2), flags=re.I) if _strip_tags(x)]
        if len(left_lines) == len(right_lines) and left_lines:
            return "\n".join(f"{l}  {r}" for l, r in zip(left_lines, right_lines))
        return "\n".join(left_lines + right_lines)

    out = re.sub(r"<table\b[^>]*>.*?</table>", _table_to_pipes, text, flags=re.I | re.S)
    out = re.sub(
        r"<div[^>]*display\s*:\s*flex[^>]*>\s*<div[^>]*>(.*?)</div>\s*<div[^>]*>(.*?)</div>\s*</div>",
        _flex_div_pair,
        out,
        flags=re.I | re.S,
    )
    out = re.sub(r"<br\s*/?>", "\n", out, flags=re.I)
    out = re.sub(r"</(?:div|p|li|tr)>", "\n", out, flags=re.I)
    out = re.sub(r"<[^>]+>", " ", out)
    return out


def _extract_kaccha_items(text: str) -> list[LineItem]:
    """Parse markdown/HTML tables, space-aligned GST tables, thermal receipts, and handwritten kaccha parchi."""
    norm = _normalize_ocr_text(text)
    items = parse_line_items(norm)
    if items:
        return items
    # Informal kaccha parchi rows: "<desc> <qty> x <rate> = <amount>"
    found: list[LineItem] = []
    pat = re.compile(
        r"(?P<desc>[A-Za-z][A-Za-z\s'-]{2,40}?)?\s*"
        r"(?P<qty>\d[\d,]*)\s*(?:pcs?|pieces?|than|taka|mtrs?)?\s*[xX×*]\s*"
        r"(?:₹|Rs\.?)?\s*(?P<rate>\d[\d,]*(?:\.\d{2})?)\s*=\s*"
        r"(?:₹|Rs\.?)?\s*(?P<amt>\d[\d,]*(?:\.\d{2})?)"
    )
    for line in norm.splitlines():
        m = pat.search(line)
        if not m:
            continue
        q = parse_amount(m.group("qty"))
        r = parse_amount(re.sub(r"\.\d{2}$", "", m.group("rate")))
        a = parse_amount(re.sub(r"\.\d{2}$", "", m.group("amt")))
        if q is not None and r is not None and a is not None:
            desc = (m.group("desc") or "").strip(" -:|·")
            found.append(LineItem(desc, None, q, r, a, q * r == a, exact_amount=float(a)))
    return found


def _extract_total_exact(text: str) -> tuple[float | None, float | None, float, float | None]:
    norm = _normalize_ocr_text(text)
    taxable = labelled_float(norm, r"taxable\s+value|sub\s*total")
    igst = labelled_float(norm, r"\bIGST\b")
    cgst = labelled_float(norm, r"\bCGST\b")
    sgst = labelled_float(norm, r"\bSGST\b")
    if igst is not None or cgst is not None or sgst is not None:
        tax = sum(v for v in (igst, cgst, sgst) if v is not None)
    else:
        tax = labelled_float(norm, r"\bGST\b")
    round_off = labelled_float(norm, r"round\s*off") or 0.0
    if abs(round_off) > 5.0:
        round_off = 0.0
    total = (
        labelled_float(norm, r"(?:invoice|grand|net|final)\s+total")
        or labelled_float(norm, r"\btotal\b")
        or labelled_float(norm, r"\bkul\b|\bbaaki\b")
    )
    return taxable, tax, round_off, total


def _score_read(model: str, text: str, latency_ms: int = 0) -> OCRRead:
    items = _extract_kaccha_items(text)
    taxable_f, tax_f, round_off_f, total_f = _extract_total_exact(text)
    items_sum_f = sum((i.exact_amount if i.exact_amount is not None else float(i.amount or 0)) for i in items) if items else None
    items_ok = bool(items) and all(i.consistent for i in items)

    if total_f is None and items_ok and items_sum_f is not None:
        total_f = items_sum_f + (tax_f or 0.0) + round_off_f

    tol = max(1.5, 0.05 * len(items))
    arith_ok = False
    if items_ok and total_f is not None and items_sum_f is not None:
        if taxable_f is not None and tax_f is not None:
            arith_ok = (abs(items_sum_f - taxable_f) <= tol) and (abs(taxable_f + tax_f + round_off_f - total_f) <= 1.5)
        elif tax_f is not None:
            arith_ok = abs(items_sum_f + tax_f + round_off_f - total_f) <= tol
        else:
            arith_ok = abs(items_sum_f + round_off_f - total_f) <= tol
    elif items_ok and items_sum_f is not None:
        arith_ok = True

    return OCRRead(
        model=model,
        text=text,
        items=items,
        taxable=round(taxable_f) if taxable_f is not None else None,
        tax=round(tax_f) if tax_f is not None else None,
        total=round(total_f) if total_f is not None else None,
        arithmetic_valid=arith_ok,
        latency_ms=latency_ms,
    )


def arbitrate_reads(read_a: OCRRead, read_b: OCRRead) -> ConsensusResult:
    """Pure deterministic cross-OCR arbitration between two OCR engine outputs."""
    reads = [read_a, read_b]
    if not read_a.text.strip() and not read_b.text.strip():
        return ConsensusResult("unreadable", None, 0.0, None, [], True, ["both OCR models returned empty text"], reads)

    # Case 1: Both models agree on exact total and both pass arithmetic
    if read_a.total is not None and read_a.total == read_b.total:
        if read_a.arithmetic_valid and read_b.arithmetic_valid:
            winner = read_a if len(read_a.items) >= len(read_b.items) else read_b
            return ConsensusResult(
                verdict="consensus_exact",
                chosen_model=winner.model,
                confidence=0.99,
                total=winner.total,
                items=winner.items,
                needs_human_check=False,
                reasons=[f"both {read_a.model} and {read_b.model} agree on ₹{winner.total:,} and pass row arithmetic"],
                reads=reads,
            )
        if read_a.arithmetic_valid or read_b.arithmetic_valid:
            winner = read_a if read_a.arithmetic_valid else read_b
            return ConsensusResult(
                verdict="consensus_exact",
                chosen_model=winner.model,
                confidence=0.92,
                total=winner.total,
                items=winner.items,
                needs_human_check=False,
                reasons=[f"both models agree on ₹{winner.total:,}; {winner.model} verified row arithmetic"],
                reads=reads,
            )
        return ConsensusResult(
            verdict="disagreement_abstain",
            chosen_model=None,
            confidence=0.45,
            total=None,
            items=read_a.items or read_b.items,
            needs_human_check=True,
            reasons=[f"both models read ₹{read_a.total:,} but neither satisfied qty×rate arithmetic; ask party to confirm"],
            reads=reads,
        )

    # Case 2: Models disagree, but EXACTLY ONE passes internal arithmetic!
    if read_a.arithmetic_valid and not read_b.arithmetic_valid:
        return ConsensusResult(
            verdict="arithmetic_rescued",
            chosen_model=read_a.model,
            confidence=0.86,
            total=read_a.total,
            items=read_a.items,
            needs_human_check=False,
            reasons=[
                f"OCR disagreement ({read_a.model}: ₹{read_a.total or 0:,} vs {read_b.model}: ₹{read_b.total or 0:,}); "
                f"{read_a.model} rescued by exact qty×rate+tax arithmetic"
            ],
            reads=reads,
        )
    if read_b.arithmetic_valid and not read_a.arithmetic_valid:
        return ConsensusResult(
            verdict="arithmetic_rescued",
            chosen_model=read_b.model,
            confidence=0.86,
            total=read_b.total,
            items=read_b.items,
            needs_human_check=False,
            reasons=[
                f"OCR disagreement ({read_a.model}: ₹{read_a.total or 0:,} vs {read_b.model}: ₹{read_b.total or 0:,}); "
                f"{read_b.model} rescued by exact qty×rate+tax arithmetic"
            ],
            reads=reads,
        )

    # Case 3: Both disagree and neither uniquely wins arithmetic → ABSTAIN (never guess!)
    return ConsensusResult(
        verdict="disagreement_abstain",
        chosen_model=None,
        confidence=0.25,
        total=None,
        items=read_a.items or read_b.items,
        needs_human_check=True,
        reasons=[
            f"unresolvable OCR disagreement: {read_a.model} read ₹{read_a.total or 0:,} (arith={read_a.arithmetic_valid}) "
            f"vs {read_b.model} read ₹{read_b.total or 0:,} (arith={read_b.arithmetic_valid}) — abstained, ask party"
        ],
        reads=reads,
    )


def run_dual_ocr(
    image_path: str | Path,
    *,
    primary: str = PRIMARY_OCR,
    secondary: str = SECONDARY_OCR,
) -> ConsensusResult:
    """Run both GLM-OCR and LightOnOCR-3-4B (disk-cached) and arbitrate by arithmetic."""
    path = Path(image_path)
    reads: list[OCRRead] = []
    for model in (primary, secondary):
        t0 = time.perf_counter()
        r = cache.extract(model, {"images": [path]})
        ms = round((time.perf_counter() - t0) * 1000)
        text = "\n".join(e.get("text", "") for e in (r.get("entities") or []))
        reads.append(_score_read(model, text, latency_ms=ms))
    return arbitrate_reads(reads[0], reads[1])


def run_smart_ocr(
    image_path: str | Path,
    *,
    primary: str = PRIMARY_OCR,
    secondary: str = SECONDARY_OCR,
) -> ConsensusResult:
    """Arithmetic-Gated Escalation: run fast cheap GLM-OCR first; escalate to LightOnOCR-3-4B ONLY on arithmetic failure."""
    path = Path(image_path)
    t0 = time.perf_counter()
    r1 = cache.extract(primary, {"images": [path]})
    ms1 = round((time.perf_counter() - t0) * 1000)
    txt1 = "\n".join(e.get("text", "") for e in (r1.get("entities") or []))
    read1 = _score_read(primary, txt1, latency_ms=ms1)
    if read1.arithmetic_valid and read1.total is not None:
        return ConsensusResult(
            verdict="primary_verified",
            chosen_model=primary,
            confidence=0.95,
            total=read1.total,
            items=read1.items,
            needs_human_check=False,
            reasons=[f"{primary} verified exact qty×rate+tax arithmetic (₹{read1.total:,}); skipped secondary OCR"],
            reads=[read1],
        )
    t1 = time.perf_counter()
    r2 = cache.extract(secondary, {"images": [path]})
    ms2 = round((time.perf_counter() - t1) * 1000)
    txt2 = "\n".join(e.get("text", "") for e in (r2.get("entities") or []))
    read2 = _score_read(secondary, txt2, latency_ms=ms2)
    return arbitrate_reads(read1, read2)
