"""Match messy trade references to invoices and payment claims to bank rows.

Every match returns an explicit confidence score and reasons. When candidates are too
close or below threshold, we return `matched=False` (`target_id=None`) rather than
guessing — the agent asks instead.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from ..ingest.normalize import amount as parse_amount

_STOP_PARTY = {
    "m/s", "ms", "pvt", "ltd", "llp", "co", "and", "the", "of", "for", "from", "to",
    "shri", "shree", "ji", "bhai", "mr", "mrs", "rtgs", "neft", "imps", "upi", "chq",
    "cr", "dr", "paid", "transfer", "bank", "ref", "utr",
}
_STOP_GOODS = {
    "saree", "sarees", "sadi", "cloth", "fabric", "fabrics", "textile", "textiles",
    "bill", "bills", "invoice", "maal", "mal", "piece", "pieces", "pcs", "taka", "than",
    "lot", "wala", "wale", "wali", "ka", "ki", "ke", "ko", "se", "mein", "me", "hai",
    "tha", "the", "thi", "print", "art", "silk", "rate", "payment", "return", "wapas",
    "bhej", "bheja", "bhejo", "diya", "kar", "gaya", "aaya", "aa", "utr", "rtgs", "neft",
    "upi", "imps", "chahiye", "lagan", "season", "shaadi", "dhara", "din", "rupee", "rs",
}
_MODES = ("RTGS", "NEFT", "IMPS", "UPI", "CHQ", "CHEQUE")

# Lightweight Devanagari + Gujarati → Latin transliteration for cross-script keyword matching
# (e.g. चुनरी → chunri, बांधेज → bandhej, रंगोली → rangoli). Zero external dependencies.
_DEV_VOWELS = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ए": "e", "ऐ": "ai",
    "ओ": "o", "औ": "au", "ऋ": "ri",
}
_DEV_MATRAS = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "े": "e", "ै": "ai",
    "ो": "o", "ौ": "au", "ृ": "ri", "्": "",
}
_DEV_CONS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
    "ळ": "l", "ड़": "r", "ढ़": "rh", "क़": "k", "ख़": "kh", "ग़": "g", "ज़": "z", "फ़": "f",
}
_DEV_SIGNS = {"ं": "n", "ँ": "n", "ः": "h", "़": ""}

# Gujarati Unicode block is offset by +0x0180 from Devanagari for standard letters/matras.
_GUJ_TO_DEV = {chr(c): chr(c - 0x0180) for c in range(0x0A80, 0x0AFF)}


def transliterate_indic(text: str) -> str:
    """Best-effort Devanagari/Gujarati → ASCII phonetic form for token matching."""
    mapped = "".join(_GUJ_TO_DEV.get(ch, ch) for ch in text)
    out: list[str] = []
    n = len(mapped)
    i = 0
    while i < n:
        ch = mapped[i]
        # Handle nukta consonant pairs (e.g. ड + ़)
        if i + 1 < n and mapped[i + 1] == "़" and (ch + "़") in _DEV_CONS:
            ch = ch + "़"
            i += 1
        if ch in _DEV_CONS:
            out.append(_DEV_CONS[ch])
            nxt = mapped[i + 1] if i + 1 < n else ""
            if nxt in _DEV_MATRAS:
                out.append(_DEV_MATRAS[nxt])
                i += 2
                continue
            # Implicit schwa 'a' when followed by another Indic letter/sign inside a word
            if nxt in _DEV_CONS or nxt in _DEV_SIGNS:
                out.append("a")
            i += 1
        elif ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
            i += 1
        elif ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
            i += 1
        elif ch in _DEV_SIGNS:
            out.append(_DEV_SIGNS[ch])
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _phonetic(token: str) -> str:
    """Fold Hindi/Gujarati medial schwa and doubled vowels (chunari == chunri, kapada == kapda)."""
    t = re.sub(r"ee+", "i", re.sub(r"oo+", "u", re.sub(r"aa+", "a", token)))
    return t[0] + t[1:].replace("a", "") if len(t) >= 5 else t


def _norm_tokens(text: str, stop: set[str]) -> set[str]:
    ascii_text = transliterate_indic(text).lower()
    raw = re.findall(r"[a-z]{3,}", ascii_text)
    return {_phonetic(t) for t in raw if t not in stop}


def _norm_utr(utr: str | None) -> str | None:
    if not utr:
        return None
    cleaned = re.sub(r"[^A-Za-z0-9]", "", utr).upper()
    return cleaned if len(cleaned) >= 8 else None


def parse_date(raw: str | None) -> date | None:
    """Parse common Indian/ISO date formats into a `date`, or None."""
    if not raw:
        return None
    s = raw.strip()
    # ISO timestamp or date: 2026-04-04 or 2026-04-04T16:20:00
    if m := re.match(r"(\d{4})-(\d{2})-(\d{2})", s):
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    # DD/MM/YYYY, DD-MM-YYYY, DD/MM/YY
    if m := re.search(r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})\b", s):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if y < 100:
            y += 2000
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    # "04 Apr 2026" or "4 April 2026"
    for fmt in ("%d %b %Y", "%d %B %Y", "%d %b %y"):
        if m := re.search(r"\b(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4})\b", s):
            try:
                return datetime.strptime(m.group(1), fmt).date()
            except ValueError:
                continue
    return None


def _extract_mode(text: str | None) -> str | None:
    if not text:
        return None
    up = text.upper()
    for mode in _MODES:
        if re.search(rf"\b{mode}\b", up):
            return "CHQ" if mode == "CHEQUE" else mode
    return None


@dataclass
class Candidate:
    target_id: str
    score: float
    reasons: list[str]


@dataclass
class Match:
    target_id: str | None
    confidence: float
    matched: bool
    needs_confirmation: bool
    reasons: list[str]
    candidates: list[Candidate] = field(default_factory=list)


@dataclass
class BankRow:
    id: str
    date: str | None
    narration: str
    ref: str
    credit: int
    debit: int = 0


@dataclass
class PaymentClaim:
    amount: int | None
    utr: str | None = None
    date: str | None = None
    payer: str | None = None
    mode: str | None = None
    text: str = ""


@dataclass
class InvoiceRef:
    id: str
    goods: str = ""
    aliases: set[str] = field(default_factory=set)  # keywords learned from nearby order messages
    qty: int | None = None
    rate: int | None = None
    taxable_value: int | None = None
    total_amount: int | None = None
    date: str | None = None


def match_payment_to_bank(
    claim: PaymentClaim,
    rows: list[BankRow],
    *,
    min_score: float = 0.55,
    min_margin: float = 0.12,
    high_confidence: float = 0.85,
) -> Match:
    """Match a claimed payment to a seller bank statement credit row.

    Returns `matched=False` rather than guessing if no row clears `min_score` or if
    two rows are within `min_margin` of each other.
    """
    claim_utr = _norm_utr(claim.utr)
    claim_date = parse_date(claim.date)
    claim_mode = _extract_mode(claim.mode or claim.text)
    payer_tokens = _norm_tokens(claim.payer or "", _STOP_PARTY)

    scored: list[Candidate] = []
    for row in rows:
        if row.credit <= 0:
            continue
        score = 0.0
        reasons: list[str] = []

        row_ref = _norm_utr(row.ref)
        row_narr_norm = re.sub(r"[^A-Za-z0-9]", "", row.narration).upper()
        utr_hit = bool(claim_utr and (claim_utr == row_ref or claim_utr in row_narr_norm))

        if claim.amount is not None and row.credit != claim.amount and not utr_hit:
            continue  # never match a different rupee amount without an exact UTR

        if utr_hit:
            score += 0.65
            reasons.append("utr_exact")
        elif claim_utr and row_ref and claim_utr != row_ref:
            score -= 0.25
            reasons.append("utr_mismatch")

        if claim.amount is not None:
            if row.credit == claim.amount:
                score += 0.45
                reasons.append("amount_exact")
            else:
                score -= 0.30
                reasons.append("amount_mismatch")

        row_date = parse_date(row.date)
        if claim_date and row_date:
            diff = abs((claim_date - row_date).days)
            if diff == 0:
                score += 0.25
                reasons.append("date_exact")
            elif diff <= 2:
                score += 0.18
                reasons.append(f"date_near:{diff}d")
            elif diff <= 5:
                score += 0.08
                reasons.append(f"date_within:{diff}d")
            elif diff > 14 and not utr_hit:
                score -= 0.15
                reasons.append(f"date_far:{diff}d")

        if payer_tokens:
            row_tokens = _norm_tokens(row.narration, _STOP_PARTY)
            overlap = payer_tokens & row_tokens
            ratio = len(overlap) / max(len(payer_tokens), 1)
            if len(overlap) >= 2 or ratio >= 0.6:
                score += 0.20
                reasons.append(f"party_match:{','.join(sorted(overlap))}")
            elif overlap:
                score += 0.05
                reasons.append(f"party_partial:{','.join(sorted(overlap))}")

        row_mode = _extract_mode(row.narration)
        if claim_mode and row_mode and claim_mode == row_mode:
            score += 0.08
            reasons.append(f"mode_match:{claim_mode}")

        score = round(max(0.0, min(1.0, score)), 2)
        if score > 0:
            scored.append(Candidate(row.id, score, reasons))

    scored.sort(key=lambda c: c.score, reverse=True)
    if not scored or scored[0].score < min_score:
        return Match(
            target_id=None,
            confidence=scored[0].score if scored else 0.0,
            matched=False,
            needs_confirmation=False,
            reasons=["no bank row met confidence threshold"],
            candidates=scored[:3],
        )
    if len(scored) > 1 and (scored[0].score - scored[1].score) < min_margin:
        return Match(
            target_id=None,
            confidence=scored[0].score,
            matched=False,
            needs_confirmation=True,
            reasons=[f"ambiguous: {scored[0].target_id} ({scored[0].score}) vs {scored[1].target_id} ({scored[1].score})"],
            candidates=scored[:3],
        )

    best = scored[0]
    needs_confirm = best.score < high_confidence and "utr_exact" not in best.reasons
    return Match(
        target_id=best.target_id,
        confidence=best.score,
        matched=True,
        needs_confirmation=needs_confirm,
        reasons=best.reasons,
        candidates=scored[:3],
    )


def match_invoice_ref(
    text: str,
    invoices: list[InvoiceRef],
    *,
    qty: int | None = None,
    rate: int | None = None,
    amount: int | None = None,
    min_score: float = 0.45,
    min_margin: float = 0.15,
    high_confidence: float = 0.70,
) -> Match:
    """Match a messy message/document reference (Hinglish/Hindi/Gujarati) to an invoice.

    Checks exact invoice numbers, transliterated goods keywords, context aliases,
    quantity, rate, and rupee amount. Returns `matched=False` on ambiguity.
    """
    text_up = text.upper()
    ref_tokens = _norm_tokens(text, _STOP_GOODS)
    qty_mentions = {
        int(m.group(1))
        for m in re.finditer(r"\b(\d+)\s*(?:pcs?|pieces?|piece|पीस|taka|than|थान)\b", transliterate_indic(text), re.I)
    }
    if qty is not None:
        qty_mentions.add(qty)

    # Also catch bare rupee amount in text if caller didn't pass one
    inferred_amt = amount if amount is not None else parse_amount(text)

    scored: list[Candidate] = []
    for inv in invoices:
        score = 0.0
        reasons: list[str] = []
        inv_up = inv.id.upper()

        # 1. Exact invoice id or trailing numeric code (e.g. "0447" after bill/inv/#)
        tail = re.split(r"[/\-]", inv_up)[-1]
        if inv_up in text_up:
            score += 0.95
            reasons.append("invoice_number_exact")
        elif len(tail) >= 3 and tail.isdigit() and re.search(rf"(?:bill|inv(?:oice)?|no\.?|#|/)\s*0*{int(tail)}\b", text_up, re.I):
            score += 0.85
            reasons.append(f"invoice_suffix:{tail}")

        # 2. Direct goods description token overlap
        goods_tokens = _norm_tokens(inv.goods, _STOP_GOODS)
        direct_hit = ref_tokens & goods_tokens
        if direct_hit:
            score += min(0.75, 0.55 + 0.15 * (len(direct_hit) - 1))
            reasons.append(f"goods_match:{','.join(sorted(direct_hit))}")
        else:
            # 3. Context alias overlap (e.g. "rangoli" from order message when OCR dropped description)
            alias_tokens = {_phonetic(t.lower()) for t in inv.aliases if t.lower() not in _STOP_GOODS}
            alias_hit = ref_tokens & alias_tokens
            if alias_hit:
                score += min(0.65, 0.50 + 0.10 * (len(alias_hit) - 1))
                reasons.append(f"alias_match:{','.join(sorted(alias_hit))}")

        # 4. Quantity / rate / amount corroboration
        if inv.qty is not None and inv.qty in qty_mentions:
            score += 0.25
            reasons.append(f"qty_match:{inv.qty}")
        if inv.rate is not None and (rate == inv.rate or re.search(rf"\b{inv.rate}\b", text)):
            score += 0.20
            reasons.append(f"rate_match:{inv.rate}")
        if inferred_amt is not None and inferred_amt in (inv.total_amount, inv.taxable_value):
            score += 0.35
            reasons.append(f"amount_match:{inferred_amt}")

        score = round(min(1.0, score), 2)
        if score > 0:
            scored.append(Candidate(inv.id, score, reasons))

    scored.sort(key=lambda c: c.score, reverse=True)
    if not scored or scored[0].score < min_score:
        return Match(
            target_id=None,
            confidence=scored[0].score if scored else 0.0,
            matched=False,
            needs_confirmation=False,
            reasons=["no invoice met confidence threshold"],
            candidates=scored[:3],
        )
    if len(scored) > 1 and (scored[0].score - scored[1].score) < min_margin:
        return Match(
            target_id=None,
            confidence=scored[0].score,
            matched=False,
            needs_confirmation=True,
            reasons=[f"ambiguous: {scored[0].target_id} ({scored[0].score}) vs {scored[1].target_id} ({scored[1].score})"],
            candidates=scored[:3],
        )

    best = scored[0]
    return Match(
        target_id=best.target_id,
        confidence=best.score,
        matched=True,
        needs_confirmation=best.score < high_confidence,
        reasons=best.reasons,
        candidates=scored[:3],
    )
