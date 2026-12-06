"""Real TallyPrime XML Import Voucher exporter for approved (or draft) trade-dispute settlements.

Generates standard TallyPrime XML (`ENVELOPE → BODY → IMPORTDATA → REQUESTDATA → TALLYMESSAGE → VOUCHER`)
so Indian CAs & MSME accountants can import reconciled settlements / credit notes directly into
TallyPrime (`Alt+O → Import → Vouchers`) without retyping a single rupee.
"""
from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Any

from .loop import AgentState, inr
from .packet import evidence_sha256


def _xe(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def render_tally_xml(
    state: AgentState,
    records: list[dict[str, Any]],
    *,
    meta: dict[str, Any] | None = None,
) -> str:
    """Export the reconciled ledger adjustments & settlement voucher as TallyPrime XML."""
    meta = meta or {}
    h = state.compiled.hisaab
    digest = evidence_sha256(records)
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")

    parties = meta.get("parties") or state.case_name
    if " vs " in parties:
        seller_ledger, rest = parties.split(" vs ", 1)
        buyer_ledger = rest.split(" via ", 1)[0].strip()
        seller_ledger = seller_ledger.strip()
    else:
        seller_ledger = "Seller Sundry Creditor"
        buyer_ledger = "Buyer Sundry Debtor"

    settle = next((a for a in state.actions if a.kind == "settlement_draft"), None)
    approved_by = settle.approved_by if settle and settle.approved_by else None
    approval_tag = f"APPROVED BY {approved_by}" if approved_by else "DRAFT - PENDING HUMAN APPROVAL"

    vouchers: list[str] = []

    # 1. Settlement Journal / Receipt Confirmation Voucher for the agreed principal
    if h.agreed > 0 and not state.escalated:
        bill_allocs = []
        for it in h.items:
            if it.agreed > 0:
                bill_allocs.append(
                    f"""              <BILLALLOCATIONS.LIST>
                <NAME>{_xe(it.id)}</NAME>
                <BILLTYPE>Agst Ref</BILLTYPE>
                <AMOUNT>{it.agreed:.2f}</AMOUNT>
              </BILLALLOCATIONS.LIST>"""
                )
        narration = (
            f"Who Owes What Settlement ({approval_tag}) · Case {state.case_name} · "
            f"Agreed ₹{inr(h.agreed)} of Claimed ₹{inr(h.claimed)} "
            f"(Disputed ₹{inr(h.in_dispute)}, Held ₹{inr(h.held_by_rule)}) · "
            f"Evidence SHA-256: {digest[:16]}"
        )
        vouchers.append(
            f"""      <TALLYMESSAGE xmlns:UDF="TallyUDF">
        <VOUCHER VCHTYPE="Journal" ACTION="Create" OBJVIEW="Accounting Voucher View">
          <DATE>{date_str}</DATE>
          <VOUCHERTYPENAME>Journal</VOUCHERTYPENAME>
          <VOUCHERNUMBER>WOW-{_xe(state.case_name[:12].upper())}-SETTLE</VOUCHERNUMBER>
          <PARTYLEDGERNAME>{_xe(buyer_ledger)}</PARTYLEDGERNAME>
          <NARRATION>{_xe(narration)}</NARRATION>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>{_xe(buyer_ledger)}</LEDGERNAME>
            <ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>
            <AMOUNT>-{h.agreed:.2f}</AMOUNT>
{chr(10).join(bill_allocs)}
          </ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>Panch Settlement Receivable — {_xe(seller_ledger)}</LEDGERNAME>
            <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
            <AMOUNT>{h.agreed:.2f}</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>"""
        )

    # 2. Individual agreed Return / Credit Note vouchers
    for it in h.items:
        for sl in it.lines[1:]:
            if sl.kind.value in ("return", "credit_note") and sl.seller_amount and sl.seller_amount < 0 and sl.seller_amount == sl.buyer_amount:
                amt = abs(sl.seller_amount)
                cn_narration = (
                    f"Agreed {sl.kind.value} {sl.id} against {it.id} ({approval_tag}) · "
                    f"{sl.note} · Sources: {', '.join(sl.sources)}"
                )
                vouchers.append(
                    f"""      <TALLYMESSAGE xmlns:UDF="TallyUDF">
        <VOUCHER VCHTYPE="Credit Note" ACTION="Create" OBJVIEW="Accounting Voucher View">
          <DATE>{date_str}</DATE>
          <VOUCHERTYPENAME>Credit Note</VOUCHERTYPENAME>
          <VOUCHERNUMBER>{_xe(sl.id)}</VOUCHERNUMBER>
          <PARTYLEDGERNAME>{_xe(buyer_ledger)}</PARTYLEDGERNAME>
          <NARRATION>{_xe(cn_narration)}</NARRATION>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>Sales Return / Rate Credit</LEDGERNAME>
            <ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>
            <AMOUNT>-{amt:.2f}</AMOUNT>
          </ALLLEDGERENTRIES.LIST>
          <ALLLEDGERENTRIES.LIST>
            <LEDGERNAME>{_xe(buyer_ledger)}</LEDGERNAME>
            <ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>
            <AMOUNT>{amt:.2f}</AMOUNT>
            <BILLALLOCATIONS.LIST>
              <NAME>{_xe(it.id)}</NAME>
              <BILLTYPE>Agst Ref</BILLTYPE>
              <AMOUNT>{amt:.2f}</AMOUNT>
            </BILLALLOCATIONS.LIST>
          </ALLLEDGERENTRIES.LIST>
        </VOUCHER>
      </TALLYMESSAGE>"""
                )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- Generated by Who Owes What · Deterministic Ledger (0 LLM Arithmetic) · SHA-256 {digest[:24]} -->
<ENVELOPE>
  <HEADER>
    <TALLYREQUEST>Import Data</TALLYREQUEST>
  </HEADER>
  <BODY>
    <IMPORTDATA>
      <REQUESTDESC>
        <REPORTNAME>Vouchers</REPORTNAME>
        <STATICVARIABLES>
          <SVCURRENTCOMPANY>{_xe(seller_ledger)}</SVCURRENTCOMPANY>
        </STATICVARIABLES>
      </REQUESTDESC>
      <REQUESTDATA>
{chr(10).join(vouchers)}
      </REQUESTDATA>
    </IMPORTDATA>
  </BODY>
</ENVELOPE>
"""
