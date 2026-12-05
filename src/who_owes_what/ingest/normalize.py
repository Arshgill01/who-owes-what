"""Turn the ways people write money and counts into integers. Deterministic, tested.

Handles: "1,13,400.00", "₹ 60,000", "60k", "60 k", "1.2 lakh", "2.5L", "36 hazaar", "36 हज़ार",
"3,74,112", Devanagari digits. Returns None when unsure (the caller asks; never guesses).
"""
from __future__ import annotations

import re

_DEVANAGARI = str.maketrans("०१२३४५६७८९", "0123456789")
_GUJARATI = str.maketrans("૦૧૨૩૪૫૬૭૮૯", "0123456789")
_KANNADA = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")
_MULT = {
    "k": 1_000, "hazaar": 1_000, "hazar": 1_000, "hajar": 1_000, "हज़ार": 1_000, "हजार": 1_000, "હજાર": 1_000,
    "l": 1_00_000, "lakh": 1_00_000, "lac": 1_00_000, "lakhs": 1_00_000, "लाख": 1_00_000, "લાખ": 1_00_000,
    "cr": 1_00_00_000, "crore": 1_00_00_000, "करोड़": 1_00_00_000,
}
_NUM = re.compile(
    r"(?<![\w/.-])(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?P<mult>k|hazaa?r|hajar|हज़ार|हजार|હજાર|lakhs?|lac|l|cr|crore|लाख|લાખ|करोड़)?(?![\w])",
    re.IGNORECASE,
)


def amount(text: str | None) -> int | None:
    """The single rupee amount in `text`, or None if there isn't exactly one."""
    if not text:
        return None
    t = text.translate(_DEVANAGARI).translate(_GUJARATI).translate(_KANNADA).replace("₹", " ").replace("Rs.", " ").replace("Rs", " ")
    found = []
    for m in _NUM.finditer(t):
        raw = m["num"].replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        mult = _MULT.get((m["mult"] or "").lower(), 1)
        found.append(round(value * mult))
    return found[0] if len(found) == 1 else None


def count(text: str | None) -> int | None:
    """A piece/taka count like '48 piece', '120 pcs', '40 taka'."""
    if not text:
        return None
    t = text.translate(_DEVANAGARI).translate(_GUJARATI)
    m = re.search(r"(\d+)\s*(?:pcs?|pieces?|piece|पीस|taka|than|थान|bales?)?", t, re.IGNORECASE)
    return int(m.group(1)) if m else None
