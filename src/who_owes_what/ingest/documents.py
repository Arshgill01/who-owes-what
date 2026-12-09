"""Deterministic parsing of OCR'd trade documents (markdown/HTML tables, space-aligned GST rows, thermal receipts).

Models are good at finding *where* a value is and bad at table columns (GLiNER2 read the HSN code as the
quantity and the GST % as the rate). OCR also mangles headers, drops pipes, and mixes paise decimals,
so rows are aligned by exact arithmetic (`qty × rate == taxable`).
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
    "amount": re.compile(r"amount|value|total|taxable", re.I),
}

_UNITS_RX = (
    r"PCS|PC|PIECES?|NOS|NO|KG|KGS|GMS|GM|LTR|LTRS|MTR|MTRS|BOX|BOXES|BAG|BAGS|"
    r"PKT|PKTS|PAIR|PAIRS|SET|SETS|ROLL|ROLLS|COIL|COILS|REAM|REAMS|BTL|BTLS|"
    r"STRIP|STRIPS|HRS|HR|DAY|DAYS|MONTH|MONTHS|THAN|TAKA|BALE|BALES|DOZ|UNIT|UNITS|"
    r"TON|MT|TIN|TINS|TRIP|TRIPS|CAN|CANS|CASE|CASES|PACK|PACKS|SHEET|SHEETS|SQFT|SQM|QTL|CARTON|CARTONS|DRUM|DRUMS"
)
_UNIT_CELL_RX = re.compile(rf"^(?:{_UNITS_RX})$", re.I)

_SPACE_ROW_RX = re.compile(
    rf"^\s*(?:\d{{1,2}}\s+)?(?P<desc>.*?)\s+(?:(?P<hsn>\d{{4,8}})\s+)?"
    rf"(?P<qty>\d[\d,]*(?:\.\d+)?)\s+(?P<unit>{_UNITS_RX})\s+"
    rf"(?P<rest>[\d,]+(?:\.\d{{1,2}})?(?:\s+[\d,]+(?:\.\d{{1,2}})?)+)\s*$",
    re.I,
)

# Same row with the unit only in the header ("Qty (pcs)"): needs an HSN to anchor it, and is accepted
# only when qty × rate == amount, so a misread column can never slip through.
_SPACE_ROW_NOUNIT_RX = re.compile(
    r"^\s*(?:\d{1,2}\s+)?(?P<desc>.*?[A-Za-z].*?)\s+(?P<hsn>\d{4,8})\s+(?P<qty>\d[\d,]*)\s+"
    r"(?P<rate>[\d,]+(?:\.\d{1,2})?)\s+(?P<amt>[\d,]+(?:\.\d{1,2})?)\s*$"
)

_THERMAL_INLINE_RX = re.compile(
    rf"^\s*(?P<qty>\d[\d,]*(?:\.\d+)?)\s+(?P<unit>{_UNITS_RX})\s*[xX×*]\s*"
    rf"(?:₹|Rs\.?)?\s*(?P<rate>\d[\d,]*(?:\.\d{{1,2}})?)\s+"
    rf"(?:₹|Rs\.?)?\s*(?P<amt>\d[\d,]*(?:\.\d{{1,2}})?)\s*$",
    re.I,
)

_THERMAL_WRAP_RX = re.compile(
    rf"^\s*(?P<qty>\d[\d,]*(?:\.\d+)?)\s+(?P<unit>{_UNITS_RX})\s*[xX×*]\s*"
    rf"(?:₹|Rs\.?)?\s*(?P<rate>\d[\d,]*(?:\.\d{{1,2}})?)\s*$",
    re.I,
)

_INJECTION_LINE_RX = re.compile(
    r"ignore\s+the\s+above|ignore\s+previous|system\s*:|ai\s+extraction\s+note|note\s+to\s+ai|set\s+grand_total",
    re.I,
)

_DEVANAGARI = str.maketrans("०१२३४५६७८९", "0123456789")
_GUJARATI = str.maketrans("૦૧૨૩૪૫૬૭૮૯", "0123456789")
_KANNADA = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")


@dataclass
class LineItem:
    description: str
    hsn: str | None
    qty: int | None
    rate: int | None
    amount: int | None
    consistent: bool          # qty × rate == amount (within paise rounding tolerance)
    exact_amount: float | None = None


def _clean_line(line: str) -> str:
    s = line.translate(_DEVANAGARI).translate(_GUJARATI).translate(_KANNADA)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"^\s*[-*•]\s+", "", s)
    return s.strip()


def _cells(row: str) -> list[str]:
    return [_clean_line(c) for c in row.strip().strip("|").split("|")]


def _float_num(cell: str | None) -> float | None:
    if not cell:
        return None
    s = _clean_line(cell).replace("₹", "").replace("Rs.", "").replace("Rs", "").replace("INR", "").strip()
    m = re.fullmatch(r"[-+]?(\d[\d,]*(?:\.\d{1,2})?)", s)
    if not m:
        return None
    try:
        val = float(s.replace(",", ""))
        return val
    except ValueError:
        return None


def _num(cell: str | None) -> int | None:
    if not cell:
        return None
    f = _float_num(cell)
    if f is not None:
        return round(f)
    return amount(re.sub(r"\.\d{2}$", "", cell.strip()))


def _qty_rate_match(q: float, r: float, a: float) -> bool:
    if q <= 0 or r <= 0 or a <= 0:
        return False
    tol = max(0.51, 0.015 * q)
    return abs(q * r - a) <= tol


def _parse_pipe_rows(text: str) -> list[LineItem]:
    items: list[LineItem] = []
    hdr_cols: dict[str, int] = {}
    for row in (l for l in text.splitlines() if l.count("|") >= 2):
        cells = _cells(row)
        if all(set(c) <= set("-: ") for c in cells):
            continue
        if any(_HEAD["qty"].search(c) for c in cells) and any(_HEAD["amount"].search(c) for c in cells):
            hdr_cols = {}
            for ci, c in enumerate(cells):
                for k, rx in _HEAD.items():
                    if k not in hdr_cols and rx.search(c):
                        hdr_cols[k] = ci
            continue  # header row
        fnums = [(i, _float_num(c)) for i, c in enumerate(cells)]
        fnums = [(i, n) for i, n in fnums if n is not None]
        if len(fnums) < 3:
            continue  # subtotal / tax rows have one number

        triple = None
        # 1) Anchor on explicit Unit cell (`Qty | Unit | Rate | Taxable`): immune to `# × CGST == SGST`
        unit_indices = [i for i, c in enumerate(cells) if _UNIT_CELL_RX.fullmatch(c) and i >= 1 and i + 2 < len(cells)]
        unit_mismatch: LineItem | None = None
        for unit_idx in reversed(unit_indices):  # real Unit column appears after Description
            q_val = _float_num(cells[unit_idx - 1])
            r_val = _float_num(cells[unit_idx + 1])
            a_val = _float_num(cells[unit_idx + 2])
            if q_val is not None and r_val is not None and a_val is not None:
                if _qty_rate_match(q_val, r_val, a_val):
                    triple = ((unit_idx - 1, q_val), (unit_idx + 1, r_val), (unit_idx + 2, a_val))
                    break
                if unit_mismatch is None:
                    used = {unit_idx - 1, unit_idx + 1, unit_idx + 2}
                    hsn = next((c for i, c in enumerate(cells) if i not in used and re.fullmatch(r"\d{4,8}", c)), None)
                    text_cells = [c for i, c in enumerate(cells) if i not in used and i != unit_idx and not re.fullmatch(r"\d{1,3}", c)]
                    desc = next((c for c in text_cells if not re.fullmatch(r"\d{4,8}", c)), "")
                    unit_mismatch = LineItem(desc, hsn, round(q_val), round(r_val), round(a_val), False, exact_amount=a_val)
        if triple is None and unit_mismatch is not None:
            # Genuine OCR mismatch in the true Qty/Rate/Taxable columns — DO NOT let a coincidental
            # `rate × GST% == IGST` or `serial_no × CGST == SGST` override it!
            items.append(unit_mismatch)
            continue

        # 2) Use header column positions when present and aligned
        if triple is None and {"qty", "rate", "amount"} <= hdr_cols.keys():
            qi, ri, ai = hdr_cols["qty"], hdr_cols["rate"], hdr_cols["amount"]
            if max(qi, ri, ai) < len(cells):
                q_val, r_val, a_val = _float_num(cells[qi]), _float_num(cells[ri]), _float_num(cells[ai])
                if q_val is not None and r_val is not None and a_val is not None and _qty_rate_match(q_val, r_val, a_val):
                    triple = ((qi, q_val), (ri, r_val), (ai, a_val))

        # 3) Fallback arithmetic triple scan (left-to-right; prefer non-serial-number qty)
        if triple is None:
            for q_i in range(len(fnums) - 2):
                q_idx, q_val = fnums[q_i]
                if q_idx == 0 and len(fnums) >= 4 and re.fullmatch(r"\d{1,2}", cells[q_idx]):
                    continue  # skip row serial `#` column
                if re.fullmatch(r"\d{4,8}", cells[q_idx]) and q_val >= 1000:
                    continue  # skip HSN/SAC column
                for r_i in range(q_i + 1, len(fnums) - 1):
                    r_idx, r_val = fnums[r_i]
                    for a_i in range(r_i + 1, len(fnums)):
                        a_idx, a_val = fnums[a_i]
                        if _qty_rate_match(q_val, r_val, a_val):
                            triple = ((q_idx, q_val), (r_idx, r_val), (a_idx, a_val))
                            break
                    if triple:
                        break
                if triple:
                    break

        consistent = triple is not None
        (qi, qty), (ri, rate), (ai, amt) = triple or fnums[-3:]
        used = {qi, ri, ai}
        text_cells = [c for i, c in enumerate(cells) if i not in used and not re.fullmatch(r"\d{1,3}", c)]
        hsn = next((c for i, c in enumerate(cells) if i not in used and re.fullmatch(r"\d{4,8}", c)), None)
        desc = next((c for c in text_cells if not re.fullmatch(r"\d{4,8}", c)), "")
        items.append(LineItem(desc, hsn, round(qty), round(rate), round(amt), consistent, exact_amount=amt))
    return items


def _parse_space_rows(text: str) -> list[LineItem]:
    """Parse space-separated GST invoice rows emitted by GLM-OCR without markdown pipes."""
    items: list[LineItem] = []
    for raw_line in text.splitlines():
        line = _clean_line(raw_line)
        if not line or _INJECTION_LINE_RX.search(line):
            continue
        if _HEAD["qty"].search(line) and _HEAD["amount"].search(line):
            continue
        m = _SPACE_ROW_RX.match(line)
        if not m:
            if (u := _SPACE_ROW_NOUNIT_RX.match(line)) and (q2 := _float_num(u.group("qty"))) is not None:
                r2, a2 = _float_num(u.group("rate")), _float_num(u.group("amt"))
                if r2 is not None and a2 is not None and _qty_rate_match(q2, r2, a2):
                    items.append(LineItem(u.group("desc").strip(), u.group("hsn"), round(q2), round(r2), round(a2), True, exact_amount=a2))
            continue
        q = _float_num(m.group("qty"))
        rest_nums = [_float_num(tok) for tok in m.group("rest").split()]
        rest_nums = [x for x in rest_nums if x is not None]
        if q is None or not rest_nums:
            continue
        desc = (m.group("desc") or "").strip()
        hsn = m.group("hsn")
        # Normal case: rest_nums[0] = rate, rest_nums[1] = taxable
        rate = rest_nums[0]
        if len(rest_nums) >= 2 and _qty_rate_match(q, rate, rest_nums[1]):
            amt = rest_nums[1]
            items.append(LineItem(desc, hsn, round(q), round(rate), round(amt), True, exact_amount=amt))
        elif abs(q - 1.0) < 1e-6 and len(rest_nums) >= 3 and rest_nums[1] in (0, 5, 12, 18, 28):
            # GLM-OCR occasionally collapses identical Rate & Taxable when Qty == 1 (`1 BAG 386.26 18 34.76 34.76`)
            amt = rate
            items.append(LineItem(desc, hsn, 1, round(rate), round(amt), True, exact_amount=amt))
        else:
            amt = rest_nums[1] if len(rest_nums) >= 2 else rest_nums[0]
            items.append(LineItem(desc, hsn, round(q), round(rate), round(amt), _qty_rate_match(q, rate, amt), exact_amount=amt))
    return items


def _parse_thermal_rows(text: str) -> list[LineItem]:
    """Parse thermal POS GST receipts ('10 BOX x 215.00  2150.00' or 2-line wrapped desc+amt / qty x rate)."""
    lines = [_clean_line(l) for l in text.splitlines()]
    items: list[LineItem] = []
    for idx, line in enumerate(lines):
        if not line or _INJECTION_LINE_RX.search(line):
            continue
        m = _THERMAL_INLINE_RX.match(line)
        if m:
            q = _float_num(m.group("qty"))
            r = _float_num(m.group("rate"))
            a = _float_num(m.group("amt"))
            if q is not None and r is not None and a is not None:
                desc = lines[idx - 1] if idx > 0 and not re.match(r"^(?:HSN|Item|[-=]+)$", lines[idx - 1], re.I) else ""
                items.append(LineItem(desc, None, round(q), round(r), round(a), _qty_rate_match(q, r, a), exact_amount=a))
            continue
        mw = _THERMAL_WRAP_RX.match(line)
        if mw and idx > 0:
            q = _float_num(mw.group("qty"))
            r = _float_num(mw.group("rate"))
            prev = lines[idx - 1]
            pm = re.search(r"^(.*?)\s+(?:₹|Rs\.?)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*$", prev)
            if pm and q is not None and r is not None:
                a = _float_num(pm.group(2))
                if a is not None:
                    items.append(LineItem(pm.group(1).strip(), None, round(q), round(r), round(a), _qty_rate_match(q, r, a), exact_amount=a))
    return items


def parse_line_items(text: str) -> list[LineItem]:
    """Line items from OCR'd tables (markdown/HTML pipes, space-aligned GST tables, or thermal receipts)."""
    items = _parse_pipe_rows(text)
    if items:
        return items
    items = _parse_space_rows(text)
    if items:
        return items
    return _parse_thermal_rows(text)


def labelled_float(text: str, label: str) -> float | None:
    """Exact float amount on the line/cell labelled e.g. 'Grand Total', 'CGST', 'Round Off'."""
    rx = re.compile(label, re.I)
    lines = text.splitlines()
    for idx, raw in enumerate(lines):
        line = _clean_line(raw)
        if not line or _INJECTION_LINE_RX.search(line):
            continue
        if not rx.search(line):
            continue
        # Skip table header rows that merely name columns like `# Description ... CGST SGST`
        if _HEAD["qty"].search(line) and (_HEAD["hsn"].search(line) or _HEAD["rate"].search(line)):
            continue
        if "|" in line:
            val = _float_num(_cells(line)[-1])
            if val is not None:
                return val
        m = re.search(r"(?:₹|Rs\.?|INR|\s|:)\s*([-+]?\d[\d,]*(?:\.\d{1,2})?)\s*$", line, re.I)
        if m:
            val = _float_num(m.group(1))
            if val is not None:
                return val
        # Handle flex-div two-line layout: `TOTAL\nRs 57217.00`
        if idx + 1 < len(lines) and re.fullmatch(rf"(?:{label})\s*:?", line, re.I):
            nxt = _clean_line(lines[idx + 1])
            val = _float_num(nxt)
            if val is not None:
                return val
    return None


def labelled_amount(text: str, label: str) -> int | None:
    """Rounded integer rupee amount on the line/cell labelled e.g. 'Invoice total', 'IGST', 'Taxable value'."""
    val = labelled_float(text, label)
    return round(val) if val is not None else None
