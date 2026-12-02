"""Deterministic parsing of OCR'd trade documents (markdown tables from GLM-OCR / LightOnOCR).

Models are good at finding *where* a value is and bad at table columns (GLiNER2 read the HSN code as the
quantity and the GST % as the rate). OCR also mangles headers, so rows are aligned by arithmetic.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import amount

_HEAD = {
    "description": re.compile(r"desc|particular|item|goods", re.I),
    "hsn": re.compile(r"hsn|sac", re.I),
    "qty": re.compile(r"qty|quantity|pcs|than|taka|meters?\b|mtrs?", re.I),
    "rate": re.compile(r"rate|price", re.I),
    "amount": re.compile(r"amount|value|total", re.I),
}


@dataclass
class LineItem:
    description: str
    hsn: str | None
    qty: int | None
    rate: int | None
    amount: int | None
    consistent: bool          # qty × rate == amount (to the rupee)


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def _num(cell: str | None) -> int | None:
    if not cell:
        return None
    return amount(re.sub(r"\.\d{2}$", "", cell.strip()))


def parse_line_items(text: str) -> list[LineItem]:
    """Line items from OCR'd tables.

    OCR often drops or merges header cells (GLM-OCR returned a 4-cell header over 5-cell rows), so
    columns are aligned by arithmetic, not by position: in each row we look for numbers q, r, a (in
    that order) with q × r == a. If no triple multiplies out, we fall back to the last three numbers
    and mark the item inconsistent, so it gets flagged and asked about instead of trusted.
    """
    items: list[LineItem] = []
    for row in (l for l in text.splitlines() if l.count("|") >= 2):
        cells = _cells(row)
        if all(set(c) <= set("-: ") for c in cells):
            continue
        if any(_HEAD["qty"].search(c) for c in cells) and any(_HEAD["amount"].search(c) for c in cells):
            continue  # header row
        nums = [(i, _num(c)) for i, c in enumerate(cells)]
        nums = [(i, n) for i, n in nums if n is not None]
        if len(nums) < 3:
            continue  # subtotal / tax rows have one number
        triple = None
        for a_i in range(len(nums) - 1, 1, -1):
            for r_i in range(a_i - 1, 0, -1):
                for q_i in range(r_i - 1, -1, -1):
                    if nums[q_i][1] * nums[r_i][1] == nums[a_i][1]:
                        triple = (nums[q_i], nums[r_i], nums[a_i])
                        break
                if triple:
                    break
            if triple:
                break
        consistent = triple is not None
        (qi, qty), (ri, rate), (ai, amt) = triple or nums[-3:]
        used = {qi, ri, ai}
        text_cells = [c for i, c in enumerate(cells) if i not in used and not re.fullmatch(r"\d{1,3}", c)]
        hsn = next((c for i, c in enumerate(cells) if i not in used and re.fullmatch(r"\d{4,8}", c)), None)
        desc = next((c for c in text_cells if not re.fullmatch(r"\d{4,8}", c)), "")
        items.append(LineItem(desc, hsn, qty, rate, amt, consistent))
    return items


def labelled_amount(text: str, label: str) -> int | None:
    """Amount on the line/cell labelled e.g. 'Invoice total', 'IGST', 'Taxable value'."""
    rx = re.compile(label, re.I)
    for line in text.splitlines():
        if not rx.search(line):
            continue
        if "|" in line:
            val = _num(_cells(line)[-1])
            if val is not None:
                return val
        m = re.search(r"(?:₹|Rs\.?|\s|:)\s*([\d,]+(?:\.\d{2})?)\s*$", line, re.I)
        if m:
            val = _num(m.group(1))
            if val is not None:
                return val
    return None
