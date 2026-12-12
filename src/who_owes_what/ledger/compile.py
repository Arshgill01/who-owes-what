"""Compile `evidence.jsonl` records into deterministic ledger `Line`s and a `Hisaab`.

No model output enters the arithmetic:
- Invoice totals and line-item rates come from `ingest/documents.py`
- Return and rate-dispute amounts are calculated deterministically from invoice rate + GST
- Messy references and bank rows are linked via `ledger/match.py` with explicit confidence scores
- Delivery proof follows Indian commercial-court rules (E1–E5)
- Voice-note numbers are verified against documents or flagged `check_this:voice_number`
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..ingest.normalize import amount as parse_amount, count as parse_count
from .engine import Hisaab, Kind, Line, Proof, compute
from .match import (
    BankRow,
    InvoiceRef,
    Match,
    PaymentClaim,
    _STOP_GOODS,
    match_invoice_ref,
    match_payment_to_bank,
    parse_date,
    transliterate_indic,
)

_RECEIPT_RX = re.compile(
    r"\b(?:maal\s+mil\s+gaya|mil\s+gaya|mil\s+gay[ae]|aa\s+gaya|received|pahunch\s+gaya|pohch\s+gaya|pahonch\s+gaya"
    r"|mali\s+gay[oa]|mali\s+gai|malyo|maly[ua]|aavi\s+gay[oa]|avi\s+gay[oa]|pahonchi\s+gay[oa])\b"
    r"|माल\s+(?:लिया|मिल\s+गया|आ\s+गया)|मिल\s+गया|मिल\s+गए|पहुँच\s+गया|पहुंच\s+गया|प्राप्त\s+हो"
    r"|મળી\s+ગય[ોા]|મળ્ય[ોુા]|આવી\s+ગય[ોા]|પહોંચી\s+ગય[ોા]",
    re.I,
)
_NEGATION_TOKENS = frozenset({
    "nahi", "nahin", "nahee", "nhi", "nai", "mat", "nathi", "not", "never", "dont", "didnt", "wont",
    "cant", "cannot", "havent", "hasnt", "isnt", "wasnt", "nor", "no",
    "नहीं", "नही", "ना", "न", "मत", "નથી", "ના", "નહીં", "નહિ", "નહી",
    "نہیں", "نہ", "نا", "مت",
})
_TOKEN_SPLIT_RX = re.compile(r"[\s,.;:!?।|\"()\[\]{}…/\-]+")


def _tokens(text: str) -> list[str]:
    return [t for t in _TOKEN_SPLIT_RX.split(text.lower().replace("'", "").replace("’", "")) if t]


def negated_near(text: str, start: int, end: int, *, before: int = 3, after: int = 4) -> bool:
    """True if a negation word sits within a few tokens of text[start:end] (e.g. 'accept nahi', 'not received')."""
    window = _tokens(text[:start])[-before:] + _tokens(text[start:end]) + _tokens(text[end:])[:after]
    return any(t in _NEGATION_TOKENS for t in window)


def affirmed(rx: re.Pattern[str], text: str) -> bool:
    """`rx` matches at least once and no match is negated nearby. Ambiguous → False (ask again)."""
    hits = list(rx.finditer(text))
    return bool(hits) and not any(negated_near(text, m.start(), m.end()) for m in hits)


_RETURN_RX = re.compile(r"\b(?:wapas|wapis|vapas|return(?:ed)?|ret\.?|lauta(?:ya|ye|i)?|pach[h]?o|pach[h]?u|pach[h]?a|parat)\b"
                        r"|वापस|वापिस|लौटा|रिटर्न|પાછો|પાછું|પાછા|પરત", re.I)
_REFUSE_RETURN_RX = re.compile(
    r"\b(?:wapas\s+nahi|nahi\s+lenge|nahi\s+chalega|cannot\s+accept|refuse|reject)\b|वापस\s+नहीं",
    re.I,
)
_CONSENT_RETURN_RX = re.compile(
    r"(?:pasand\s+na\s+aaye.*wapas|wapas\s+bhej\s+dena)|(?:पसंद\s+ना\s+आए.*वापस|वापस\s+भेज\s+देना)",
    re.I,
)
_GENERIC_FIRM_WORDS = {
    "textile", "textiles", "cloth", "house", "saree", "sarees", "fabric", "fabrics", "enterprises",
    "traders", "trading", "mills", "bhandar", "vastra", "emporium", "creations", "kendra", "fashion",
    "fashions", "silk", "store", "stores", "company", "private", "limited",
}
_PAY_ACK_RX = re.compile(r"\b(?:received|mil\s+gaya|aa\s+gaya|credited|confirmed)\b", re.I)
_PAY_CLAIM_RX = re.compile(r"\b(?:rtgs|neft|upi|imps)\b.*(?:kiya|bhej|diya|sent|paid|transfer)", re.I)
_RATE_DISPUTE_RX = re.compile(r"\b(?:rate|bhav|रेट|भाव|ભાવ)\b", re.I)
_ALL_BILLS_RX = re.compile(r"(?:तीन|दो|चार|सभी|sabhi|all|\d+)\s*(?:बिल|bill)", re.I)
_BROKER_COMMIT_RX = re.compile(r"\b(?:dhara\s+pe\s+payment|payment\s+pakka|guarantee|zimmedari|jimedari|dalal)\b", re.I)
_NON_ITEM_WORDS = _STOP_GOODS | {
    "namaste", "hello", "ram", "ramesh", "gupta", "lucknow", "surat", "net", "gst", "alag",
    "blouse", "saath", "theek", "haan", "kal", "dispatch", "denge", "jaldi", "margin",
    "nahi", "zyada", "bahut", "karo", "laga", "agle", "sir", "madam", "please",
}


@dataclass
class MatchRecord:
    source_id: str
    kind: str                 # payment_to_bank | ref_to_invoice
    query: str
    match: Match


@dataclass
class Flag:
    code: str                 # e.g. return_consent_contradiction, rate_term_ambiguous, check_this:voice_number
    message: str
    sources: list[str] = field(default_factory=list)
    line_id: str | None = None


@dataclass
class CompiledCase:
    lines: list[Line]
    hisaab: Hisaab
    matches: list[MatchRecord] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "hisaab": {
                "claimed": self.hisaab.claimed,
                "agreed": self.hisaab.agreed,
                "in_dispute": self.hisaab.in_dispute,
                "held_by_rule": self.hisaab.held_by_rule,
                "unanswered": self.hisaab.unanswered,
                "items": [
                    {
                        "id": it.id,
                        "seller_net": it.seller_net,
                        "buyer_net": it.buyer_net,
                        "agreed": it.agreed,
                        "open": it.open,
                        "status": it.status.value,
                        "reasons": it.reasons,
                        "lines": [
                            {
                                "id": l.id,
                                "kind": l.kind.value,
                                "seller_amount": l.seller_amount,
                                "buyer_amount": l.buyer_amount,
                                "against": l.against,
                                "proof": sorted(p.value for p in l.proof),
                                "sources": l.sources,
                                "note": l.note,
                            }
                            for l in it.lines
                        ],
                    }
                    for it in self.hisaab.items
                ],
            },
            "matches": [
                {
                    "source_id": mr.source_id,
                    "kind": mr.kind,
                    "query": mr.query,
                    "target_id": mr.match.target_id,
                    "confidence": mr.match.confidence,
                    "matched": mr.match.matched,
                    "needs_confirmation": mr.match.needs_confirmation,
                    "reasons": mr.match.reasons,
                }
                for mr in self.matches
            ],
            "flags": [asdict(f) for f in self.flags],
        }


def load_evidence(path: str | Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts)
    except ValueError:
        return None


def _identify_roles(records: list[dict[str, Any]]) -> tuple[set[str], set[str], str, str]:
    """Infer seller and buyer WhatsApp sender names and firm names from invoice documents."""
    seller_senders: set[str] = set()
    buyer_senders: set[str] = set()
    seller_firm = ""
    buyer_firm = ""
    for r in records:
        if r.get("doc_type") == "invoice":
            if r.get("sender"):
                seller_senders.add(r["sender"])
            if not seller_firm and r.get("fields", {}).get("seller"):
                seller_firm = r["fields"]["seller"].splitlines()[0].strip()
            if not buyer_firm and r.get("fields", {}).get("buyer"):
                buyer_firm = r["fields"]["buyer"].splitlines()[0].strip()
    for r in records:
        sender = r.get("sender")
        if sender and sender not in seller_senders and not re.search(r"\b(?:dalal|broker)\b", sender, re.I):
            buyer_senders.add(sender)
    return seller_senders, buyer_senders, seller_firm, buyer_firm


def _is_buyer(r: dict[str, Any], seller_senders: set[str], buyer_senders: set[str]) -> bool:
    if r.get("party") == "buyer":
        return True
    return bool(r.get("sender") and r["sender"] in buyer_senders and r["sender"] not in seller_senders)


def _is_seller(r: dict[str, Any], seller_senders: set[str]) -> bool:
    if r.get("sender"):
        return r["sender"] in seller_senders
    return r.get("party") == "seller"


_GSTIN_RX = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]Z[0-9A-Z]\b")


def _gstr2b_problem(g: dict[str, Any], inv_rec: dict[str, Any]) -> str | None:
    """Why a GSTR-2B row must NOT count as buyer delivery proof (Rule E4), or None if it may."""
    v, f = g.get("values", {}), g.get("fields", {})
    if g.get("party") == "seller":
        return "GSTR-2B is the buyer's statement; a seller-supplied copy cannot prove the buyer's ITC claim"
    if v.get("itc_available") is not True:
        return "ITC not available (itcavl != Y)"
    if str(f.get("ims_action") or "").upper() in ("R", "P"):
        return f"buyer IMS action is {f['ims_action']} (rejected/pending)"
    if str(f.get("itc_claimed_gstr3b") or "").upper() == "N":
        return "ITC not claimed in buyer's GSTR-3B"
    inv_gstins = set(_GSTIN_RX.findall(inv_rec.get("text", "")))
    if inv_gstins:
        for label, gstin in (("supplier", f.get("supplier_gstin")), ("buyer", f.get("buyer_gstin"))):
            if gstin and gstin not in inv_gstins:
                return f"{label} GSTIN {gstin} does not appear on the invoice"
    return None


def _add_source(line: Line, source_id: str) -> None:
    if source_id not in line.sources:
        line.sources.append(source_id)


def _admit_receipt(line: Line | None, source_id: str) -> None:
    """Disputing a bill's rate or returning part of it presupposes the goods arrived: the buyer has addressed
    this bill, so its buyer figure starts from the bill (the rate/return line then carries the difference)."""
    if line is None:
        return
    if line.buyer_amount is None:
        line.buyer_amount = line.seller_amount
    line.proof.add(Proof.BUYER_ADMISSION)
    _add_source(line, source_id)


def _with_gst(base_amount: int, inv_rec: dict[str, Any]) -> int:
    """Apply the invoice's exact tax ratio (e.g. 5% IGST) to a taxable adjustment."""
    taxable = inv_rec.get("values", {}).get("taxable_value")
    tax = inv_rec.get("values", {}).get("tax")
    if taxable and tax is not None and taxable > 0:
        return round(base_amount * (taxable + tax) / taxable)
    return base_amount


def _enrich_invoice_aliases(
    inv_ref: InvoiceRef,
    inv_rec: dict[str, Any],
    records: list[dict[str, Any]],
) -> None:
    """When OCR drops the goods description column, learn keywords from preceding order messages."""
    if inv_ref.goods.strip():
        return
    inv_ts = _parse_ts(inv_rec.get("timestamp"))
    for r in records:
        if r.get("kind") != "message":
            continue
        ts = _parse_ts(r.get("timestamp"))
        if inv_ts and ts:
            delta_days = (inv_ts - ts).total_seconds() / 86400
            if not (0 <= delta_days <= 7):
                continue
        text = r.get("text", "")
        hits_qty = inv_ref.qty is not None and bool(re.search(rf"\b{inv_ref.qty}\b", text))
        hits_rate = inv_ref.rate is not None and bool(re.search(rf"\b{inv_ref.rate}\b", text))
        if hits_qty or hits_rate:
            tokens = re.findall(r"[a-zA-Z]{4,}", transliterate_indic(text))
            for tok in tokens:
                low = tok.lower()
                if low not in _NON_ITEM_WORDS:
                    inv_ref.aliases.add(low)


def _extract_return_qty(text: str, fields: dict[str, Any], values: dict[str, Any]) -> int | None:
    if isinstance(values.get("packages"), int) and re.search(r"pcs?|pieces?|taka|than|पीस", str(fields.get("packages", "")), re.I):
        return values["packages"]
    if m := re.search(r"(\d+)\s*(?:pcs?|pieces?|piece|पीस|taka|than|थान)", transliterate_indic(text), re.I):
        return int(m.group(1))
    return parse_count(fields.get("packages"))


def _extract_claimed_rate(text: str, invoice_rate: int | None) -> int | None:
    """Extract a buyer's claimed lower rate from a rate-dispute sentence."""
    if not _RATE_DISPUTE_RX.search(text):
        return None
    # e.g. "रेट 850 तय हुआ था, 900 नहीं", "rate 1200 laga diya, baat 1175 ki hui thi", "rate 1175 fix thaya hata, bill ma 1200"
    # Every number in the sentence is a candidate except the billed rate and ids; exactly one lower rate or None (ask).
    clean = re.sub(r"\b[A-Z]{1,6}[/-]\d{2,4}[/-]\d{2,6}\b|\b[A-Z]{4}R?\d{10,}\b|\bL[R]?[- ]?\d{3,}\b", " ", text)
    nums = {int(n.replace(",", "")) for n in re.findall(r"(?<![\d/])(\d{2,5})(?![\d/])", clean)}
    if invoice_rate is None:
        return next(iter(nums)) if len(nums) == 1 else None
    cands = {n for n in nums if n != invoice_rate and invoice_rate * 0.5 <= n < invoice_rate}
    return cands.pop() if len(cands) == 1 else None


def _recent_invoice(r: dict[str, Any], records: list[dict[str, Any]], inv_refs: list, minutes: int = 30) -> str | None:
    """The one invoice number the same sender wrote in the `minutes` before (or in) message `r`, else None."""
    ts = _parse_ts(r.get("timestamp"))
    if not ts or not r.get("sender"):
        return None
    hits: list[str] = []
    for x in records:
        if x.get("sender") != r.get("sender") or x.get("kind") not in ("message", "voice"):
            continue
        xts = _parse_ts(x.get("timestamp"))
        if xts and 0 <= (ts - xts).total_seconds() <= minutes * 60:
            m = match_invoice_ref(x.get("text", ""), inv_refs)
            if m.matched and "invoice_number_exact" in m.reasons and m.target_id:
                hits.append(m.target_id)
    return hits[0] if len(set(hits)) == 1 else None


def compile_evidence(records: list[dict[str, Any]]) -> CompiledCase:
    """Turn ingested evidence records into deterministic `Line`s + `Hisaab` + match/flag audit."""
    seller_senders, buyer_senders, seller_firm, buyer_firm = _identify_roles(records)
    matches: list[MatchRecord] = []
    flags: list[Flag] = []

    # 1. Invoices
    lines: list[Line] = []
    inv_lines: dict[str, Line] = {}
    inv_recs: dict[str, dict[str, Any]] = {}
    inv_refs: list[InvoiceRef] = []

    for r in records:
        if r.get("doc_type") != "invoice":
            continue
        inv_id = r.get("fields", {}).get("invoice_number") or r["id"]
        total = r.get("values", {}).get("total_amount")
        if total is None:
            flags.append(Flag("check_this:invoice_total", f"Invoice {inv_id} has no readable total", [r["id"]], inv_id))
            continue
        line = Line(
            id=inv_id,
            kind=Kind.INVOICE,
            seller_amount=total,
            buyer_amount=None,
            date=r.get("fields", {}).get("invoice_date") or r.get("timestamp"),
            sources=[r["id"]],
        )
        lines.append(line)
        inv_lines[inv_id] = line
        inv_recs[inv_id] = r
        ref = InvoiceRef(
            id=inv_id,
            goods=r.get("fields", {}).get("goods", ""),
            qty=r.get("values", {}).get("quantity"),
            rate=r.get("values", {}).get("rate"),
            taxable_value=r.get("values", {}).get("taxable_value"),
            total_amount=total,
            date=line.date,
        )
        _enrich_invoice_aliases(ref, r, records)
        inv_refs.append(ref)
        for fl in r.get("flags", []):
            if fl.startswith("check_this:"):
                flags.append(Flag(fl, f"Invoice {inv_id}: {fl}", [r["id"]], inv_id))

    # 2. Delivery proofs (e-way bills, outbound bilties, buyer receipt admissions)
    return_bilties: list[dict[str, Any]] = []
    for r in records:
        doc_type = r.get("doc_type")
        if doc_type == "eway_bill":
            q = f"{r.get('fields', {}).get('document_number', '')} {r.get('text', '')}".strip()
            m = match_invoice_ref(q, inv_refs, amount=r.get("values", {}).get("value"))
            matches.append(MatchRecord(r["id"], "ref_to_invoice", q[:80], m))
            if m.matched and m.target_id in inv_lines:
                line = inv_lines[m.target_id]
                _add_source(line, r["id"])
                if r.get("values", {}).get("rejected_by_recipient") is False:
                    line.proof.add(Proof.EWAY_BILL_UNREJECTED)

        elif doc_type == "gstr2b":
            q = f"{r.get('fields', {}).get('invoice_number', '')} {r.get('text', '')}".strip()
            m = match_invoice_ref(q, inv_refs, amount=r.get("values", {}).get("total_amount"))
            matches.append(MatchRecord(r["id"], "ref_to_invoice", q[:80], m))
            if m.matched and m.target_id in inv_lines:
                line = inv_lines[m.target_id]
                _add_source(line, r["id"])
                if problem := _gstr2b_problem(r, inv_recs[m.target_id]):
                    flags.append(Flag("check_this:gstr2b_unverified", f"GSTR-2B {r['id']} not accepted as Rule E4 proof for {m.target_id}: {problem}", [r["id"]], m.target_id))
                else:
                    line.proof.add(Proof.BUYER_GST_RETURN)

        elif doc_type == "bilty":
            consignor = (r.get("fields", {}).get("consignor") or "").lower()
            is_return = (
                bool(_RETURN_RX.search(r.get("text", "")))
                or (buyer_firm and buyer_firm.split()[0].lower() in consignor)
                or _is_buyer(r, seller_senders, buyer_senders)
            )
            if is_return:
                return_bilties.append(r)
                continue
            q = r.get("fields", {}).get("invoice_reference") or ""
            m = match_invoice_ref(f"{q} {r.get('text', '')}", inv_refs)
            target_id = m.target_id if m.matched else None
            # Fallback: outbound bilty sent within 30 minutes of a seller invoice (e.g. unsigned bilty missing invoice ref)
            if target_id is None:
                bts = _parse_ts(r.get("timestamp"))
                if bts:
                    for inv_id, irec in inv_recs.items():
                        its = _parse_ts(irec.get("timestamp"))
                        if its and 0 <= (bts - its).total_seconds() <= 1800:
                            target_id = inv_id
                            m = Match(inv_id, 0.72, True, False, ["sent_with_invoice:<=30m"])
                            break
            matches.append(MatchRecord(r["id"], "ref_to_invoice", q or r["id"], m))
            if target_id and target_id in inv_lines:
                line = inv_lines[target_id]
                _add_source(line, r["id"])
                if r.get("values", {}).get("consignee_signed") is True:
                    line.proof.add(Proof.BILTY_SIGNED)
                else:
                    line.proof.add(Proof.BILTY_UNSIGNED)

    # Buyer receipt admissions from messages & panel statements
    for r in records:
        if r.get("kind") not in ("message", "voice", "statement"):
            continue
        if not _is_buyer(r, seller_senders, buyer_senders):
            continue
        text = r.get("text", "")
        if not affirmed(_RECEIPT_RX, text):  # "not received" / "received nahi hua" is a denial, not an admission
            continue
        # Statement admitting all bills (e.g. "हमने केसर फैब्रिक्स से तीन बिल का माल लिया")
        if r.get("kind") == "statement" and _ALL_BILLS_RX.search(text):
            for line in inv_lines.values():
                if line.buyer_amount is None:
                    line.buyer_amount = line.seller_amount
                _add_source(line, r["id"])
            continue
        m = match_invoice_ref(text, inv_refs)
        target_id = m.target_id if m.matched else None
        if target_id is None:
            mts = _parse_ts(r.get("timestamp"))
            if mts:
                preceding = [
                    (inv_id, (mts - its).total_seconds() / 86400)
                    for inv_id, irec in inv_recs.items()
                    if (its := _parse_ts(irec.get("timestamp"))) and 0 <= (mts - its).total_seconds() / 86400 <= 10
                ]
                if len(preceding) == 1:
                    target_id = preceding[0][0]
                    m = Match(target_id, 0.75, True, False, ["sole_recent_invoice:<=10d"])
        if target_id and target_id in inv_lines:
            matches.append(MatchRecord(r["id"], "ref_to_invoice", text[:80], m))
            line = inv_lines[target_id]
            line.proof.add(Proof.BUYER_ADMISSION)
            line.buyer_amount = line.seller_amount
            _add_source(line, r["id"])

    # 3. Payments ↔ Bank CSV rows
    bank_rows = [
        BankRow(
            id=r["id"],
            date=r.get("timestamp"),
            narration=r.get("text", ""),
            ref=r.get("fields", {}).get("ref", ""),
            credit=r.get("values", {}).get("credit", 0),
            debit=r.get("values", {}).get("debit", 0),
        )
        for r in records
        if r.get("kind") == "bank_row"
    ]

    pay_docs = [r for r in records if r.get("doc_type") == "payment"]
    for idx, pdoc in enumerate(pay_docs, start=1):
        amt = pdoc.get("values", {}).get("amount") or parse_amount(pdoc.get("fields", {}).get("amount"))
        if amt is None:
            flags.append(Flag("check_this:payment_amount", f"Payment doc {pdoc['id']} has no readable amount", [pdoc["id"]]))
            continue
        utr = pdoc.get("fields", {}).get("utr")
        pdate = pdoc.get("fields", {}).get("date") or pdoc.get("timestamp")
        payer = pdoc.get("fields", {}).get("payer") or buyer_firm

        # Find nearby buyer message mentioning this payment and seller's ack
        pts = _parse_ts(pdoc.get("timestamp"))
        sources = [pdoc["id"]]
        extra_text = pdoc.get("text", "")
        seller_acked = False
        for r in records:
            if r.get("kind") != "message":
                continue
            ts = _parse_ts(r.get("timestamp"))
            if pts and ts and 0 <= (ts - pts).total_seconds() <= 3600:
                if _is_buyer(r, seller_senders, buyer_senders) and (
                    (utr and utr in r.get("text", "")) or str(amt // 1000) in r.get("text", "")
                ):
                    sources.append(r["id"])
                    extra_text += " " + r.get("text", "")
                elif _is_seller(r, seller_senders) and _PAY_ACK_RX.search(r.get("text", "")):
                    sources.append(r["id"])
                    seller_acked = True

        bank_match = match_payment_to_bank(
            PaymentClaim(amount=amt, utr=utr, date=pdate, payer=payer, text=extra_text),
            bank_rows,
        )
        matches.append(MatchRecord(pdoc["id"], "payment_to_bank", f"₹{amt:,} UTR={utr or 'none'}", bank_match))
        if bank_match.matched and bank_match.target_id:
            sources.append(bank_match.target_id)

        inv_match = match_invoice_ref(extra_text, inv_refs)
        matches.append(MatchRecord(pdoc["id"], "ref_to_invoice", extra_text[:80], inv_match))
        against = [inv_match.target_id] if inv_match.matched and inv_match.target_id else []

        confirmed = seller_acked or (bank_match.matched and not bank_match.needs_confirmation)
        if not confirmed:
            flags.append(
                Flag(
                    "check_this:payment_confirmation",
                    f"Payment ₹{amt:,} needs confirmation (bank match conf={bank_match.confidence})",
                    sources,
                    f"PAY-{utr or idx}",
                )
            )
        lines.append(
            Line(
                id=f"PAY-{utr or idx}",
                kind=Kind.PAYMENT,
                seller_amount=-amt if confirmed else 0,
                buyer_amount=-amt,
                date=pdate,
                against=against,
                sources=sources,
                note=f"bank_match={bank_match.target_id} (conf={bank_match.confidence})",
            )
        )

    # 3b. Seller credit notes (e.g. C2 Rani Sarees rule E6: credit against a held invoice nets off with it)
    for r in records:
        if r.get("doc_type") != "credit_note":
            continue
        cn_id = r.get("fields", {}).get("credit_note_number") or r["id"]
        amt = r.get("values", {}).get("total_amount") or parse_amount(r.get("fields", {}).get("total_amount"))
        if amt is None:
            flags.append(Flag("check_this:credit_note_amount", f"Credit note {cn_id} has no readable amount", [r["id"]]))
            continue
        q = f"{r.get('fields', {}).get('invoice_reference', '')} {r.get('text', '')}"
        inv_match = match_invoice_ref(q, inv_refs)
        matches.append(MatchRecord(r["id"], "ref_to_invoice", q[:80], inv_match))
        against = [inv_match.target_id] if inv_match.matched and inv_match.target_id else []
        target_buyer_amt = inv_lines[against[0]].buyer_amount if against and against[0] in inv_lines else None
        lines.append(
            Line(
                id=cn_id,
                kind=Kind.CREDIT_NOTE,
                seller_amount=-amt,
                buyer_amount=-amt if target_buyer_amt not in (None, 0) else None,
                date=r.get("fields", {}).get("date") or r.get("timestamp"),
                against=against,
                sources=[r["id"]],
            )
        )

    # 3c. Chat-only payment claims (no payment screenshot, e.g. C4 "60k RTGS kiya tha 4 tareekh ko")
    covered_pay_ids = {s for l in lines if l.kind is Kind.PAYMENT for s in l.sources}
    for idx, r in enumerate(records, start=len(pay_docs) + 1):
        if r.get("kind") != "message" or r["id"] in covered_pay_ids:
            continue
        if not _is_buyer(r, seller_senders, buyer_senders):
            continue
        text = r.get("text", "")
        if not _PAY_CLAIM_RX.search(text):
            continue
        amt = r.get("values", {}).get("amount") or parse_amount(r.get("fields", {}).get("amount"))
        if amt is None:
            # Handle "60k RTGS ..." when GLiNER2 tags "60k" under quantity or omits it
            if m_amt := re.search(r"\b(\d[\d,]*(?:\.\d+)?\s*(?:k|lakh|lac|hazaar|hazar))\b", text, re.I):
                amt = parse_amount(m_amt.group(1))
        if amt is None or amt < 1000:
            continue
        utr = r.get("fields", {}).get("utr")
        pdate = r.get("timestamp")
        # If text says "4 tareekh" / "4th", anchor day within message's month/year
        if (dm := re.search(r"\b(\d{1,2})\s*(?:tareekh|tarikh|tarik|th|st|nd|rd)\b", text, re.I)) and (ts := _parse_ts(pdate)):
            try:
                pdate = ts.replace(day=int(dm.group(1))).date().isoformat()
            except ValueError:
                pass
        bank_match = match_payment_to_bank(
            PaymentClaim(amount=amt, utr=utr, date=pdate, payer=buyer_firm, text=text),
            bank_rows,
        )
        matches.append(MatchRecord(r["id"], "payment_to_bank", f"₹{amt:,} UTR={utr or 'none'}", bank_match))
        sources = [r["id"]]
        if bank_match.matched and bank_match.target_id:
            sources.append(bank_match.target_id)
        inv_match = match_invoice_ref(text, inv_refs)
        against = [inv_match.target_id] if inv_match.matched and inv_match.target_id else ([inv_refs[0].id] if inv_refs else [])
        confirmed = bank_match.matched and not bank_match.needs_confirmation
        pay_id = f"PAY-CHAT-{idx}"
        if not confirmed:
            flags.append(
                Flag(
                    "check_this:payment_confirmation",
                    f"Payment ₹{amt:,} claimed in {r['id']} matched {bank_match.target_id or 'no row'} (conf={bank_match.confidence}, needs UTR confirmation)",
                    sources,
                    pay_id,
                )
            )
        lines.append(
            Line(
                id=pay_id,
                kind=Kind.PAYMENT,
                seller_amount=-amt if confirmed else 0,
                buyer_amount=-amt,
                date=pdate,
                against=against,
                sources=sources,
                note=f"bank_match={bank_match.target_id} (conf={bank_match.confidence})",
            )
        )

    # 3c-bis. UTR-anchored payments: a bank credit whose reference is a UTR the buyer wrote in the chat is a
    # payment by the buyer, in any language or wording. Amount comes from the bank row; it is set against a
    # bill only if exactly one bill number is named in that message or by the same sender just before.
    claimed_rows = {mr.match.target_id for mr in matches if mr.kind == "payment_to_bank" and mr.match.target_id}
    for row in bank_rows:
        ref = re.sub(r"\W", "", row.ref or "")
        if row.credit <= 0 or row.id in claimed_rows or len(ref) < 12:
            continue
        said = next((r for r in records if r.get("kind") in ("message", "voice", "statement", "document")
                     and ref in re.sub(r"\W", "", r.get("text", "")) and (r.get("kind") == "document" or _is_buyer(r, seller_senders, buyer_senders))), None)
        if said is None:
            continue
        mi = match_invoice_ref(said.get("text", ""), inv_refs)
        inv_id = mi.target_id if mi.matched and "invoice_number_exact" in mi.reasons else _recent_invoice(said, records, inv_refs)
        match = Match(row.id, 0.99, True, False, ["utr_exact_in_chat"])
        matches.append(MatchRecord(said["id"], "payment_to_bank", f"₹{row.credit:,} UTR={row.ref}", match))
        claimed_rows.add(row.id)
        if inv_id is None:
            flags.append(Flag("check_this:payment_allocation", f"Payment ₹{row.credit:,} (UTR {row.ref}) is confirmed but names no single bill", [said["id"], row.id], f"PAY-{row.ref}"))
        lines.append(Line(id=f"PAY-{row.ref}", kind=Kind.PAYMENT, seller_amount=-row.credit, buyer_amount=-row.credit,
                          date=row.date, against=[inv_id] if inv_id else [], sources=[said["id"], row.id],
                          note=f"UTR {row.ref} in {said['id']} = bank row {row.id}"))

    # 3d. Track 1 "say no match rather than pick one": credit rows that look like the buyer (shared name
    # token) but that no payment claim or invoice accounts for are surfaced explicitly as unmatched.
    claimed_rows = {mr.match.target_id for mr in matches if mr.kind == "payment_to_bank" and mr.match.target_id}
    buyer_tokens = {t for t in re.findall(r"[a-z]{4,}", buyer_firm.lower()) if t not in _GENERIC_FIRM_WORDS}
    for row in bank_rows:
        if row.credit <= 0 or row.id in claimed_rows:
            continue
        overlap = sorted(buyer_tokens & set(re.findall(r"[a-z]{4,}", row.narration.lower())))
        if overlap:
            matches.append(
                MatchRecord(
                    row.id,
                    "bank_to_claim",
                    f"₹{row.credit:,} {row.narration[:28]}",
                    Match(None, 0.0, False, False, [f"name_overlap_only:{','.join(overlap)}", "amount_mismatch:no_matching_claim_or_invoice"]),
                )
            )

    # 4. Returns (from return bilties + chat consent/refusal)
    consent_msgs = [
        r for r in records
        if _is_seller(r, seller_senders) and r.get("kind") in ("message", "voice")
        and _CONSENT_RETURN_RX.search(r.get("text", ""))
    ]
    refuse_msgs = [
        r for r in records
        if _is_seller(r, seller_senders) and r.get("kind") in ("message", "voice")
        and _REFUSE_RETURN_RX.search(r.get("text", ""))
    ]

    for rbilty in return_bilties:
        lr = rbilty.get("fields", {}).get("lr_number") or rbilty["id"]
        q = f"{rbilty.get('fields', {}).get('invoice_reference', '')} {rbilty.get('text', '')}"
        inv_match = match_invoice_ref(q, inv_refs)
        matches.append(MatchRecord(rbilty["id"], "ref_to_invoice", q[:80], inv_match))
        if not inv_match.matched or inv_match.target_id not in inv_recs:
            flags.append(Flag("check_this:return_invoice", f"Return bilty {lr} could not be matched to an invoice", [rbilty["id"]]))
            continue
        inv_id = inv_match.target_id
        inv_rec = inv_recs[inv_id]
        inv_rate = inv_rec.get("values", {}).get("rate")
        ret_qty = _extract_return_qty(rbilty.get("text", ""), rbilty.get("fields", {}), rbilty.get("values", {}))
        if inv_rate is None or ret_qty is None:
            flags.append(Flag("check_this:return_amount", f"Return bilty {lr}: missing qty or invoice rate", [rbilty["id"]]))
            continue
        ret_amt = _with_gst(ret_qty * inv_rate, inv_rec)

        sources = [rbilty["id"]]
        rts = _parse_ts(rbilty.get("timestamp"))
        for r in records:
            if r.get("kind") in ("message", "voice") and _is_buyer(r, seller_senders, buyer_senders):
                ts = _parse_ts(r.get("timestamp"))
                if rts and ts and abs((ts - rts).total_seconds()) <= 3600 and _RETURN_RX.search(r.get("text", "")):
                    sources.append(r["id"])
        for r in refuse_msgs:
            sources.append(r["id"])
        for r in consent_msgs:
            sources.append(r["id"])

        seller_accepted = (rbilty.get("values", {}).get("consignee_signed") is True) and not refuse_msgs
        line_id = f"RET-{lr}"
        lines.append(
            Line(
                id=line_id,
                kind=Kind.RETURN,
                seller_amount=-ret_amt if seller_accepted else 0,
                buyer_amount=-ret_amt,
                date=rbilty.get("fields", {}).get("date") or rbilty.get("timestamp"),
                against=[inv_id],
                sources=list(dict.fromkeys(sources)),
                note=f"{ret_qty} pcs × ₹{inv_rate} + GST = ₹{ret_amt:,}",
            )
        )
        if refuse_msgs and consent_msgs:
            flags.append(
                Flag(
                    "return_consent_contradiction",
                    f"Seller refused return {line_id} ({refuse_msgs[0]['id']}) despite earlier consent ({consent_msgs[0]['id']})",
                    [consent_msgs[0]["id"], refuse_msgs[0]["id"], rbilty["id"]],
                    line_id,
                )
            )

    # 4b. Returns claimed in chat with no return bilty ("20 pieces of OS/0126 sent back, LR L-3700").
    # The buyer's word sets the buyer's figure; the seller's figure moves only if the seller agrees, so an
    # unanswered or refused claim is "in dispute", never accepted silently.
    returned_invs = {a for l in lines if l.kind is Kind.RETURN for a in l.against}
    for r in records:
        if r.get("kind") not in ("message", "voice", "statement") or not _is_buyer(r, seller_senders, buyer_senders):
            continue
        text = r.get("text", "")
        if not affirmed(_RETURN_RX, text):
            continue
        m = match_invoice_ref(text, inv_refs)
        inv_id = m.target_id if m.matched and "invoice_number_exact" in m.reasons else _recent_invoice(r, records, inv_refs)
        if not inv_id or inv_id not in inv_recs or inv_id in returned_invs:
            continue
        inv_rec = inv_recs[inv_id]
        inv_rate = inv_rec.get("values", {}).get("rate")
        qty = _extract_return_qty(text, {}, {})
        inv_qty = inv_rec.get("values", {}).get("quantity")
        if inv_rate is None or qty is None or (inv_qty and qty > inv_qty):
            flags.append(Flag("check_this:return_amount", f"{r['id']} mentions a return on {inv_id} but no clear piece count", [r["id"]], inv_id))
            continue
        ret_amt = _with_gst(qty * inv_rate, inv_rec)
        returned_invs.add(inv_id)
        _admit_receipt(inv_lines.get(inv_id), r["id"])
        sources = [r["id"]] + [x["id"] for x in refuse_msgs]
        lines.append(Line(id=f"RET-CHAT-{inv_id}", kind=Kind.RETURN, seller_amount=0, buyer_amount=-ret_amt,
                          date=r.get("timestamp"), against=[inv_id], sources=list(dict.fromkeys(sources)),
                          note=f"claimed in chat: {qty} pcs × ₹{inv_rate} + GST = ₹{ret_amt:,}; no return bilty, seller has not accepted"))
        flags.append(Flag("check_this:return_no_bilty", f"Return of {qty} pcs on {inv_id} is claimed in chat only (no return bilty)", [r["id"]], f"RET-CHAT-{inv_id}"))

    # 5. Rate disputes (buyer claims a lower rate than billed on an invoice)
    rate_disputed_invs: set[str] = set()
    for r in records:
        if r.get("kind") not in ("message", "voice", "statement"):
            continue
        if not _is_buyer(r, seller_senders, buyer_senders):
            continue
        text = r.get("text", "")
        if not _RATE_DISPUTE_RX.search(text):
            continue
        # Split multi-sentence texts (voice notes / panel statements) to isolate the rate sentence
        for sent in re.split(r"[।.\n]+", text):
            if not _RATE_DISPUTE_RX.search(sent):
                continue
            inv_match = match_invoice_ref(sent, inv_refs)
            if not inv_match.matched or inv_match.target_id not in inv_recs:
                recent = _recent_invoice(r, records, inv_refs)
                if recent not in inv_recs:
                    continue
                inv_match = Match(recent, 0.8, True, False, ["same_sender_named_it:<=30m"])
            inv_id = inv_match.target_id
            if inv_id in rate_disputed_invs:
                continue
            inv_rec = inv_recs[inv_id]
            inv_rate = inv_rec.get("values", {}).get("rate")
            inv_qty = inv_rec.get("values", {}).get("quantity")
            claimed_rate = _extract_claimed_rate(sent, inv_rate)
            if inv_rate is None or inv_qty is None or claimed_rate is None or claimed_rate >= inv_rate:
                continue
            diff_amt = _with_gst(inv_qty * (inv_rate - claimed_rate), inv_rec)
            # Gather related rate discussion messages citing either rate
            sources = [r["id"]]
            for msg in records:
                if msg.get("kind") == "message" and (
                    re.search(rf"\b{claimed_rate}\b", msg.get("text", ""))
                    or re.search(rf"\b{inv_rate}\b", msg.get("text", ""))
                ):
                    sources.append(msg["id"])
            line_id = f"RATE-{inv_id}"
            rate_disputed_invs.add(inv_id)
            _admit_receipt(inv_lines.get(inv_id), r["id"])
            matches.append(MatchRecord(r["id"], "ref_to_invoice", sent.strip()[:80], inv_match))
            lines.append(
                Line(
                    id=line_id,
                    kind=Kind.CREDIT_NOTE,
                    seller_amount=0,
                    buyer_amount=-diff_amt,
                    against=[inv_id],
                    sources=list(dict.fromkeys(sources)),
                    note=f"Rate dispute on {inv_id}: billed ₹{inv_rate}, buyer claims ₹{claimed_rate} × {inv_qty} pcs + GST = ₹{diff_amt:,}",
                )
            )
            flags.append(
                Flag(
                    "rate_term_ambiguous",
                    f"Rate on {inv_id} disputed (₹{inv_rate} billed vs ₹{claimed_rate} claimed); ask seller to clarify prior quote.",
                    list(dict.fromkeys(sources)),
                    line_id,
                )
            )

    hisaab = compute(lines)

    # 5b. SMA >6-month blacklist & broker-commitment escalation (data/real/trade_customs.md)
    all_dates = [d for r in records if (d := parse_date(r.get("timestamp"))) is not None]
    inv_dates = [d for l in inv_lines.values() if (d := parse_date(l.date)) is not None]
    has_payments = any(l.kind is Kind.PAYMENT and (l.seller_amount or 0) < 0 for l in lines)
    if all_dates and inv_dates and not has_payments:
        latest_date = max(all_dates)
        oldest_inv = min(inv_dates)
        overdue_days = (latest_date - oldest_inv).days
        if overdue_days > 180 and (hisaab.unanswered > 0 or hisaab.in_dispute > 0):
            broker_msgs = [
                r["id"] for r in records
                if r.get("kind") in ("message", "voice") and _BROKER_COMMIT_RX.search(r.get("text", ""))
            ]
            flags.append(
                Flag(
                    "escalate:sma_blacklist_overdue",
                    f"Unpaid for {overdue_days} days (>6 months SMA blacklist threshold; ₹0 paid); escalate to panch panel",
                    list(dict.fromkeys([l.sources[0] for l in inv_lines.values() if l.sources] + broker_msgs)),
                )
            )
            for mid in broker_msgs:
                rec = next(r for r in records if r["id"] == mid)
                flags.append(
                    Flag(
                        "broker_commitment",
                        f"Broker commitment extracted from {mid}: {rec.get('text', '')[:120]}",
                        [mid],
                    )
                )

    # 6. Hard rule #5: verify numbers heard in voice notes against document-derived figures
    backed_numbers: set[int] = {hisaab.claimed, hisaab.agreed, hisaab.in_dispute}
    for l in lines:
        for v in (l.seller_amount, l.buyer_amount):
            if v is not None:
                backed_numbers.add(abs(v))
    for irec in inv_recs.values():
        for k in ("quantity", "rate", "taxable_value", "tax", "total_amount"):
            if isinstance(irec.get("values", {}).get(k), int):
                backed_numbers.add(irec["values"][k])
    for r in records:
        if "from_voice" not in r.get("flags", []):
            continue
        for raw_num in re.findall(r"\b\d[\d,]*\b", r.get("text", "")):
            val = parse_amount(raw_num)
            if val is not None and val >= 100 and val not in backed_numbers:
                # Check if corroborated by any chat message (e.g., quoted rate 850)
                in_chat = any(
                    m.get("kind") == "message" and re.search(rf"\b{val}\b", m.get("text", ""))
                    for m in records
                )
                if not in_chat:
                    flags.append(
                        Flag(
                            f"check_this:voice_number:{val}",
                            f"Number {val:,} heard in voice note {r['id']} has no backing document",
                            [r["id"]],
                        )
                    )

    return CompiledCase(lines=lines, hisaab=hisaab, matches=matches, flags=flags)


if __name__ == "__main__":
    import sys

    case_path = Path(sys.argv[1])
    ev_path = case_path / "evidence.jsonl" if case_path.is_dir() else case_path
    print(json.dumps(compile_evidence(load_evidence(ev_path)).to_dict(), indent=2, ensure_ascii=False))
