"""Read a full, verbatim court judgment that does not fit the extractor's 8K-token context.

`Qwen/Qwen3.8-27B-FP8` on SIE Serverless has an 8,192-token context. Real judgments run 7K–135K
characters (≈2K–40K tokens), so the raw-prose pipeline in `court_extractor.py` cannot read them whole.

This reader keeps what a clerk would read and drops the rest:
  1. clean: strip page headers, repeated running titles and digital-signature noise;
  2. always keep the opening (parties, suit amount) and the operative order (relief / decree);
  3. rank every other passage with SIE `Qwen/Qwen3-Reranker-0.6B` against one question about the
     money (claims, payments, credit notes, returns, which invoices were proved or rejected);
  4. fill a character budget with the best passages, then restore their original order.

The condensed text then goes through the unchanged 3-stage pipeline
(`court_extractor.extract_and_verify_judgment`). No model output enters the arithmetic.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

from ..sie import cache
from .court_extractor import extract_and_verify_judgment

RERANK_MODEL = "Qwen/Qwen3-Reranker-0.6B"
# Measured: prompt_tokens ≈ 1,632 + 0.2885 × chars. 8,192 − 2,048 (max out) − 1,632 − margin → ≈ 14K chars.
DEFAULT_BUDGET_CHARS = 12_500
HEAD_CHARS = 1_600
TAIL_CHARS = 2_400

QUERY = (
    "Which invoices, bills, payments, credit notes, returned goods, set-offs or deductions did the court "
    "accept or reject, which amounts were not proved or time-barred, and what principal amount is due?"
)
INSTRUCTION = "Given a court judgment passage, judge whether it states rupee amounts or findings needed to compute the decree principal."

_NOISE = [
    re.compile(r"^\s*page\s*(no\.?)?\s*\d+\s*(of|/)\s*\d+\s*$", re.I),
    re.compile(r"^\s*\d+\s*/\s*\d+\s*$"),
    re.compile(r"digitally\s+signed|^\s*date:\s*\d{4}\.\d{2}\.\d{2}|^\s*[\d:.]+\s*\+0530\s*$", re.I),
    re.compile(r"^\s*:\s*\d+\s*:\s*$"),
    re.compile(r"^\s*\[cites \d+, cited by \d+\]\s*$", re.I),
]
_AMOUNT = re.compile(r"(rs\.?|₹|inr)\s*[\d,]{3,}", re.I)
_RELIEF = re.compile(r"\b(relief|decree[d]?\b|suit (?:of the plaintiff )?is (?:hereby )?(?:dismissed|decreed)|is dismissed|is passed)", re.I)


def clean(text: str) -> str:
    lines = [ln.rstrip() for ln in text.splitlines()]
    counts = Counter(ln.strip() for ln in lines if len(ln.strip()) > 12)
    out = []
    for ln in lines:
        s = ln.strip()
        if any(p.search(s) for p in _NOISE):
            continue
        if len(s) > 12 and counts[s] >= 3:  # running headers repeated on every page
            continue
        out.append(ln)
    t = "\n".join(out)
    return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def _chunks(text: str, *, min_len: int = 500, max_len: int = 1_300) -> list[str]:
    """Paragraph blocks, short ones merged, long ones split at sentence ends."""
    blocks = [re.sub(r"\s+", " ", b).strip() for b in text.split("\n\n")]
    merged: list[str] = []
    buf = ""
    for b in blocks:
        if not b:
            continue
        buf = f"{buf} {b}".strip()
        if len(buf) >= min_len:
            merged.append(buf)
            buf = ""
    if buf:
        merged.append(buf)
    out: list[str] = []
    for m in merged:
        while len(m) > max_len:
            cut = m.rfind(". ", 0, max_len)
            cut = cut + 1 if cut > max_len // 2 else max_len
            out.append(m[:cut].strip())
            m = m[cut:].strip()
        if m:
            out.append(m)
    return out


def condense(text: str, *, budget_chars: int = DEFAULT_BUDGET_CHARS) -> dict[str, Any]:
    """Return the condensed judgment plus a record of what was kept and why."""
    cleaned = clean(text)
    if len(cleaned) <= budget_chars:
        return {"text": cleaned, "kept": "all", "orig_chars": len(text), "chars": len(cleaned), "rerank_calls": 0}
    chunks = _chunks(cleaned)
    n = len(chunks)
    keep: set[int] = set()
    # opening: parties and suit amount
    used = 0
    for i, c in enumerate(chunks):
        if used >= HEAD_CHARS:
            break
        keep.add(i)
        used += len(c)
    # operative order: from the last relief/decree passage to the end
    relief_idx = max((i for i, c in enumerate(chunks) if _RELIEF.search(c)), default=n - 1)
    tail_start = relief_idx
    tail_used = sum(len(chunks[i]) for i in range(relief_idx, n))
    while tail_start > 0 and tail_used + len(chunks[tail_start - 1]) <= TAIL_CHARS:
        tail_start -= 1
        tail_used += len(chunks[tail_start])
    keep.update(range(tail_start, n))
    used = sum(len(chunks[i]) for i in keep)
    middle = [i for i in range(n) if i not in keep]
    scores = cache.rerank(QUERY, [chunks[i] for i in middle], model=RERANK_MODEL, instruction=INSTRUCTION) if middle else []
    ranked = sorted(
        zip(middle, scores),
        key=lambda t: t[1] + (0.15 if _AMOUNT.search(chunks[t[0]]) else 0.0),
        reverse=True,
    )
    picked = []
    for i, s in ranked:
        if used + len(chunks[i]) > budget_chars:
            continue
        keep.add(i)
        picked.append({"idx": i, "score": round(s, 4)})
        used += len(chunks[i])
    parts: list[str] = []
    prev = -2
    for i in sorted(keep):
        if i != prev + 1 and parts:
            parts.append("[…]")
        parts.append(chunks[i])
        prev = i
    out = "\n\n".join(parts)
    return {
        "text": out,
        "kept": f"{len(keep)}/{n} passages",
        "orig_chars": len(text),
        "chars": len(out),
        "rerank_calls": 1 if middle else 0,
        "picked": picked,
    }


_CTX_RX = re.compile(r"prompt_tokens \((\d+)\) \+ max_new_tokens \((\d+)\) = \d+ exceeds context_length \((\d+)\)")
_PROMPT_OVERHEAD_TOKENS = 1_632


def read_full_judgment(text: str, *, case_name: str = "", budget_chars: int = DEFAULT_BUDGET_CHARS) -> dict[str, Any]:
    """Condense, extract, compute. If the model reports a context overflow (scripts like Devanagari cost
    more tokens per character), shrink the budget by the measured ratio and try once more."""
    c = condense(text, budget_chars=budget_chars)
    try:
        res = extract_and_verify_judgment(c["text"], case_name=case_name)
    except RuntimeError as exc:
        m = _CTX_RX.search(str(exc))
        if not m:
            raise
        prompt, max_new, ctx = (int(x) for x in m.groups())
        room = ctx - max_new - _PROMPT_OVERHEAD_TOKENS - 200
        ratio = room / max(1, prompt - _PROMPT_OVERHEAD_TOKENS)
        c = condense(text, budget_chars=int(c["chars"] * ratio))
        c["retried_for_context"] = True
        res = extract_and_verify_judgment(c["text"], case_name=case_name)
    res["reader"] = {k: v for k, v in c.items() if k != "text"}
    return res
