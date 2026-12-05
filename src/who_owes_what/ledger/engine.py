"""Deterministic two-sided ledger ("hisaab") for a trade dispute.

No model output enters the arithmetic. Models extract facts into `Line`s; this
module decides what both sides agree on, what is in dispute, and what a rule
holds back, and it can always show why.

Sign convention: a positive amount means the buyer owes the seller (an invoice);
a negative amount reduces what the buyer owes (a payment, credit note, return).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Kind(str, Enum):
    INVOICE = "invoice"
    PAYMENT = "payment"
    CREDIT_NOTE = "credit_note"
    RETURN = "return"
    OPENING_BALANCE = "opening_balance"
    UNILATERAL_INTEREST = "unilateral_interest"  # Rule E11: held separate from principal


class Proof(str, Enum):
    """Evidence that goods were actually delivered against an invoice.

    Drawn from how Indian commercial courts decide recovery suits (see
    data/real/evidence_rules.md): an invoice alone does not prove delivery.
    """

    BUYER_SIGNED_RECEIPT = "buyer_signed_receipt"   # stamp/signature on invoice or challan
    BILTY_SIGNED = "bilty_signed"                    # lorry receipt acknowledged by consignee
    EWAY_BILL_UNREJECTED = "eway_bill_unrejected"    # CGST Rule 138(12): deemed accepted after 72h
    BUYER_GST_RETURN = "buyer_gst_return"            # appears in buyer's GSTR-2A/2B
    BUYER_ADMISSION = "buyer_admission"              # buyer's own message/voice note admits receipt
    BILTY_UNSIGNED = "bilty_unsigned"                # weak: no consignee signature, no invoice no.


STRONG_DELIVERY_PROOF = {
    Proof.BUYER_SIGNED_RECEIPT,
    Proof.BILTY_SIGNED,
    Proof.EWAY_BILL_UNREJECTED,
    Proof.BUYER_GST_RETURN,
    Proof.BUYER_ADMISSION,
}


@dataclass
class Line:
    id: str
    kind: Kind
    seller_amount: int | None          # what the seller says this line is (rupees, signed)
    buyer_amount: int | None           # what the buyer says; None = buyer hasn't addressed it
    date: str | None = None
    against: list[str] = field(default_factory=list)   # invoice ids a credit/payment applies to
    proof: set[Proof] = field(default_factory=set)
    sources: list[str] = field(default_factory=list)   # exhibit / message ids
    note: str = ""
    time_barred: bool = False          # Rule E10: past 3-year limitation (Art. 14 / s.18 Limitation Act)
    unsubstantiated_defect: bool = False  # Rule E13: s.42 Sale of Goods Act deemed acceptance


class Status(str, Enum):
    AGREED = "agreed"
    DISPUTED = "disputed"
    UNANSWERED = "unanswered"           # buyer silent: ask, don't assume
    HELD_BY_RULE = "held_by_rule"       # a rule stops it counting, whatever is claimed


@dataclass
class Item:
    """An invoice plus every credit/payment the parties applied against it."""

    id: str
    lines: list[Line]
    seller_net: int
    buyer_net: int | None
    agreed: int
    open: int
    status: Status
    reasons: list[str]


@dataclass
class Hisaab:
    claimed: int
    agreed: int
    in_dispute: int
    held_by_rule: int
    unanswered: int
    items: list[Item]

    def check(self) -> None:
        """Totals must reconcile: every rupee claimed is in exactly one bucket."""
        assert self.claimed == self.agreed + self.in_dispute + self.held_by_rule + self.unanswered, (
            f"ledger does not reconcile: {self}"
        )


def _net(lines: list[Line], side: str) -> int | None:
    values = [getattr(line, f"{side}_amount") for line in lines]
    if side == "buyer" and all(v is None for v in values):
        return None
    return sum(v for v in values if v is not None)


def compute(lines: list[Line], *, require_delivery_proof: bool = True) -> Hisaab:
    by_id = {line.id: line for line in lines}
    groups: dict[str, list[Line]] = {}
    for line in lines:
        anchor = line.against[0] if line.against and line.against[0] in by_id else line.id
        groups.setdefault(anchor, []).append(line)

    items: list[Item] = []
    for anchor, group in groups.items():
        head = by_id[anchor]
        seller = _net(group, "seller") or 0
        buyer_lines = [
            l for l in group
            if not (l.unsubstantiated_defect and (l.seller_amount or 0) == 0)
        ]
        buyer = _net(buyer_lines, "buyer")
        reasons: list[str] = []
        for l in group:
            if l.unsubstantiated_defect and (l.seller_amount or 0) == 0:
                reasons.append(
                    f"unsubstantiated defect claim on {l.id} disallowed under Rule E13 (s.42 Sale of Goods Act)"
                )

        # Rule E11: unilateral pre-suit interest is held back from principal (s.34 CPC)
        if head.kind == Kind.UNILATERAL_INTEREST and head.buyer_amount in (None, 0):
            reasons.append(
                f"unilateral interest {head.id} held back under Rule E11 (s.34 CPC); principal isolated"
            )
            items.append(Item(anchor, group, seller, buyer, 0, seller, Status.HELD_BY_RULE, reasons))
            continue

        # Rule E10: time-barred claims beyond 3-year limitation (Limitation Act Art. 14 / s.18)
        if head.time_barred:
            reasons.append(
                f"{head.id} is barred by limitation under Rule E10 (Limitation Act Art. 14 / s.18)"
            )
            items.append(Item(anchor, group, seller, buyer, 0, seller, Status.HELD_BY_RULE, reasons))
            continue

        if (
            require_delivery_proof
            and head.kind == Kind.INVOICE
            and head.buyer_amount in (None, 0)
            and not (head.proof & STRONG_DELIVERY_PROOF)
        ):
            weak = " (only an unsigned bilty)" if Proof.BILTY_UNSIGNED in head.proof else ""
            reasons.append(f"delivery of {head.id} not evidenced{weak}; buyer has not accepted it")
            items.append(Item(anchor, group, seller, buyer, 0, seller, Status.HELD_BY_RULE, reasons))
            continue

        if buyer is None:
            reasons.append("buyer has not responded on this item")
            items.append(Item(anchor, group, seller, None, 0, seller, Status.UNANSWERED, reasons))
            continue

        agreed = min(seller, buyer) if seller >= 0 else max(seller, buyer)
        open_amount = seller - agreed
        status = Status.AGREED if open_amount == 0 else Status.DISPUTED
        if status is Status.DISPUTED:
            reasons.append(f"seller says {seller:,}, buyer says {buyer:,}")
        items.append(Item(anchor, group, seller, buyer, agreed, open_amount, status, reasons))

    def total(status: Status | None = None, field_name: str = "open") -> int:
        return sum(getattr(i, field_name) for i in items if status is None or i.status is status)

    hisaab = Hisaab(
        claimed=sum(i.seller_net for i in items),
        agreed=total(field_name="agreed"),
        in_dispute=total(Status.DISPUTED),
        held_by_rule=total(Status.HELD_BY_RULE),
        unanswered=total(Status.UNANSWERED),
        items=items,
    )
    hisaab.check()
    return hisaab
