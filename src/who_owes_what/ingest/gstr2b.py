"""Real Indian GST Portal GSTR-2B / GSTR-2A JSON parser (Court Rule E4: ITC = delivery proof).

Parses the official GSTN GSTR-2B JSON schema (`data.docdata.b2b[].inv[]`, or simplified
`b2b[].inv[]`) and emits normalized evidence records. When an invoice appears in the buyer's
GSTR-2A/2B with ITC available (`itcavl == "Y"`), Indian commercial courts treat claiming
Input Tax Credit as strong statutory proof of goods delivery (Rule E4, `Proof.BUYER_GST_RETURN`).
"""
from __future__ import annotations

import json
from typing import Any


def parse_gstr2b_json(
    raw_text: str,
    *,
    filename: str = "gstr2b.json",
    start_idx: int = 1,
    party: str = "buyer",
) -> list[dict[str, Any]]:
    """Parse a GSTN GSTR-2B/2A JSON string into `evidence.jsonl`-compatible records.

    `party` is whoever uploaded the file; compile.py refuses Rule E4 credit for seller-supplied copies.
    Missing `itcavl` defaults to "N" so an incomplete file can never manufacture delivery proof.
    """
    obj = json.loads(raw_text)
    if not isinstance(obj, dict):
        return []

    docdata = (obj.get("data") or {}).get("docdata") if isinstance(obj.get("data"), dict) else obj
    b2b = (docdata or {}).get("b2b") or obj.get("b2b") or []
    if not isinstance(b2b, list):
        return []

    rtnprd = (obj.get("data") or {}).get("rtnprd") or obj.get("rtnprd") or ""
    buyer_gstin = (obj.get("data") or {}).get("gstin") or obj.get("gstin") or ""

    records: list[dict[str, Any]] = []
    idx = start_idx
    for supplier in b2b:
        if not isinstance(supplier, dict):
            continue
        ctin = str(supplier.get("ctin") or "")
        trdnm = str(supplier.get("trdnm") or supplier.get("cname") or "Supplier")
        for inv in supplier.get("inv") or []:
            if not isinstance(inv, dict):
                continue
            inum = str(inv.get("inum") or "").strip()
            if not inum:
                continue
            dt = str(inv.get("dt") or "")
            val = round(float(inv.get("val") or 0))
            txval = round(float(inv.get("txval") or 0))
            tax = round(float(inv.get("igst") or 0) + float(inv.get("cgst") or 0) + float(inv.get("sgst") or 0))
            itcavl = str(inv.get("itcavl") or "N").upper()
            ims_action = str(inv.get("ims_action") or "").upper()
            itc_claimed = str(inv.get("itc_claimed_gstr3b") or "").upper()
            rec_id = f"gstr2b:{idx}"
            idx += 1
            records.append({
                "id": rec_id,
                "party": party if party in ("seller", "buyer") else "buyer",
                "kind": "document",
                "timestamp": dt or rtnprd or None,
                "sender": trdnm,
                "text": (
                    f"GST Portal GSTR-2B ({rtnprd}) · Supplier {trdnm} ({ctin}) · "
                    f"Invoice {inum} dt {dt} · Total ₹{val:,} (Taxable ₹{txval:,} + Tax ₹{tax:,}) · "
                    f"Buyer GSTIN {buyer_gstin} · ITC Available: {itcavl}"
                ),
                "doc_type": "gstr2b",
                "fields": {
                    "invoice_number": inum,
                    "invoice_date": dt,
                    "supplier_gstin": ctin,
                    "supplier_name": trdnm,
                    "buyer_gstin": buyer_gstin,
                    "return_period": rtnprd,
                    "ims_action": ims_action,
                    "itc_claimed_gstr3b": itc_claimed,
                    "filename": filename,
                },
                "values": {
                    "total_amount": val,
                    "taxable_value": txval,
                    "tax": tax,
                    "itc_available": itcavl == "Y",
                },
                "flags": ["gstr2b_itc_verified"] if itcavl == "Y" else ["gstr2b_itc_ineligible"],
                "model": ["deterministic/gstr2b_json"],
            })
    return records
