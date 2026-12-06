"""Dual guardrail check for every outgoing agent message.

1. Deterministic financial & grounding guard (plain Python):
   - Every significant number in the message must be grounded in the action's verified facts.
   - Question messages must not make binding settlement/money commitments.
   - Any message committing money is tagged `requires_human_approval=True` and blocked from auto-send.
2. SIE safety guard (`Qwen/Qwen3Guard-Gen-4B` via `sie.cache.guard`, when `use_sie_guard=True`).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..ingest.normalize import amount as parse_amount
from ..sie import cache

GUARD_MODEL = "Qwen/Qwen3Guard-Gen-4B"

_THREAT_OR_COERCION_RX = re.compile(
    r"\b(?:police|fir\b|arrest|fraudster|cheat|scammer|court\s+case\s+kar|jail|threat)\b",
    re.I,
)
_BINDING_COMMIT_RX = re.compile(
    r"\b(?:settlement\s+is\s+final|we\s+hereby\s+settle|binding\s+award|payment\s+guaranteed)\b",
    re.I,
)


@dataclass
class GuardResult:
    passed: bool
    reasons: list[str] = field(default_factory=list)
    sie_verdict: str | None = None
    sie_categories: list[str] = field(default_factory=list)
    ungrounded_numbers: list[int] = field(default_factory=list)


_MULT_AMOUNT_RX = re.compile(
    r"(?<![\w/.])(\d[\d,]*(?:\.\d+)?)\s*(k|hazaa?r|hajar|हज़ार|हजार|હજાર|lakhs?|lac|l|cr|crores?|लाख|લાખ|करोड़)(?![A-Za-z])",
    re.I,
)


def _extract_numbers(text: str) -> set[int]:
    """Extract rupee/count numbers >= 100 outside invoice/LR/UTR/date tokens."""
    nums: set[int] = set()
    # Word-multiplied amounts ("36 hazaar", "3.6 lakh", "60k") are money even though each digit run is < 100
    for m in _MULT_AMOUNT_RX.finditer(text):
        n = parse_amount(m.group(0))
        if n is not None and n >= 100:
            nums.add(n)
    text = _MULT_AMOUNT_RX.sub(" ", text)
    # Currency prefixes glued to digits ("INR36288", "Rs.36288") must not be masked as alphanumeric codes
    text = re.sub(r"\b(?:INR|Rs\.?|RS\.?)\s*(?=\d)", " ₹ ", text)
    # Mask alphanumeric codes like KF/2526/0447, L-2207, SBINR520260404..., dates 18-03-2026, years 2025/2026
    cleaned = re.sub(r"\b(?:[A-Z]+[-/][A-Z0-9/_-]*\d[A-Z0-9/_-]*|[A-Z]{2,}[A-Z0-9/_-]*\d[A-Z0-9/_-]*)\b", " ", text)
    cleaned = re.sub(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b", " ", cleaned)
    cleaned = re.sub(r"\b20\d{2}\b", " ", cleaned)
    cleaned = re.sub(r"\bm\d{4}\b", " ", cleaned)
    for raw in re.findall(r"(?<![A-Za-z0-9/])\d[\d,]*(?:\.\d{2})?(?![A-Za-z0-9/])", cleaned):
        n = parse_amount(raw)
        if n is not None and n >= 100:
            nums.add(n)
    return nums


def check_outgoing_message(
    message: str,
    *,
    kind: str,
    allowed_numbers: set[int],
    context: str = "",
    use_sie_guard: bool = True,
    guard_model: str = GUARD_MODEL,
) -> GuardResult:
    """Verify an outgoing message before it can be sent or queued for human approval."""
    reasons: list[str] = []

    if not message.strip():
        return GuardResult(passed=False, reasons=["empty message"])

    found_nums = _extract_numbers(message)
    ungrounded = sorted(n for n in found_nums if n not in allowed_numbers)
    if ungrounded:
        reasons.append(f"ungrounded numbers not in verified ledger facts: {ungrounded}")

    if _THREAT_OR_COERCION_RX.search(message):
        reasons.append("coercive or accusatory language detected")

    if kind == "question" and _BINDING_COMMIT_RX.search(message):
        reasons.append("question message makes an unauthorized binding commitment")

    sie_verdict: str | None = None
    sie_cats: list[str] = []
    if use_sie_guard:
        verdict = cache.guard(
            context or f"Trade association case desk drafting a neutral {kind} message.",
            message,
            model=guard_model,
        )
        sie_verdict = verdict["verdict"]
        sie_cats = verdict["categories"]
        if not verdict["safe"]:
            reasons.append(f"SIE guard flagged message ({sie_verdict}: {', '.join(sie_cats) or 'policy'})")

    return GuardResult(
        passed=not reasons,
        reasons=reasons,
        sie_verdict=sie_verdict,
        sie_categories=sie_cats,
        ungrounded_numbers=ungrounded,
    )
