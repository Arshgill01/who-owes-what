"""General fixes found by the field test (synth/field_test.py, dev split). Each is phrased as a rule, not a sentence."""
from __future__ import annotations

from who_owes_what.ingest.documents import parse_line_items
from who_owes_what.ledger.compile import _extract_claimed_rate, compile_evidence


def _inv(no: str, qty: int, rate: int, ts: str) -> dict:
    taxable = qty * rate
    return {"id": f"{no}/doc", "party": "seller", "kind": "document", "timestamp": ts, "sender": "Seller S",
            "text": f"TAX INVOICE {no}", "doc_type": "invoice",
            "fields": {"invoice_number": no, "seller": "Om Sai Textiles", "buyer": "Shah Fashion"},
            "values": {"quantity": qty, "rate": rate, "taxable_value": taxable, "tax": taxable * 5 // 100,
                       "total_amount": taxable * 105 // 100}, "flags": [], "model": []}


def _msg(i: int, sender: str, text: str, ts: str) -> dict:
    return {"id": f"m{i:04d}", "party": "seller", "kind": "message", "timestamp": ts, "sender": sender, "text": text,
            "doc_type": None, "fields": {}, "values": {}, "flags": [], "model": []}


def _bank(ref: str, credit: int) -> dict:
    return {"id": "bank:s:1", "party": "seller", "kind": "bank_row", "timestamp": "11/06/26", "sender": None,
            "text": "RTGS CR-PUNB0001234-SHAH FASHION", "doc_type": None, "fields": {"ref": ref},
            "values": {"credit": credit, "debit": 0}, "flags": [], "model": []}


def _item(c, no):
    return next(i for i in c.hisaab.items if i.id == no)


def test_rate_claim_skips_the_billed_rate_and_needs_one_candidate():
    assert _extract_claimed_rate("isme rate 1200 laga diya hai, humari baat 1175 ki hui thi", 1200) == 1175
    assert _extract_claimed_rate("rate 1175 fix thaya hata, tame bill ma 1200 lagavya che", 1200) == 1175
    assert _extract_claimed_rate("रेट ₹850 तय हुआ था, बिल ₹900 का बना", 900) == 850
    assert _extract_claimed_rate("rate 1100 ya 1150 tha, yaad nahi", 1200) is None       # two candidates → ask


def test_utr_in_chat_equal_to_bank_ref_is_a_payment_in_any_wording():
    recs = [_inv("OS/2627/0120", 120, 1200, "2026-05-17T10:55:00"),
            _msg(2, "Shah bhai", "OS/2627/0120 na 75000 RTGS kari didha che.", "2026-06-11T12:26:00"),
            _msg(3, "Shah bhai", "UTR PUNBR58023320689323130 check kari lo.", "2026-06-11T12:28:00"),
            _bank("PUNBR58023320689323130", 75000)]
    c = compile_evidence(recs)
    assert _item(c, "OS/2627/0120").seller_net == 151200 - 75000


def test_chat_return_without_bilty_is_disputed_never_accepted():
    recs = [_inv("OS/2627/0126", 80, 600, "2026-05-29T11:27:00"),
            _msg(2, "Shah bhai", "OS/2627/0126 ma 20 piece defect niklya che. Maal pacho mokli didho che.", "2026-06-18T15:56:00"),
            _msg(3, "Seller S", "OS/2627/0126 ka return nahi ho payega.", "2026-06-19T10:37:00")]
    it = _item(compile_evidence(recs), "OS/2627/0126")
    assert it.status.value == "disputed" and it.open == 20 * 600 * 105 // 100


def test_rate_dispute_in_next_message_uses_the_bill_named_just_before():
    recs = [_inv("AS/2627/0523", 100, 1200, "2026-04-15T10:44:00"),
            _msg(2, "Khanna ji", "Dinesh ji, AS/2627/0523 ka maal mil gaya.", "2026-04-21T09:32:00"),
            _msg(3, "Khanna ji", "Par isme rate 1200 laga diya hai, humari baat 1175 ki hui thi.", "2026-04-21T09:33:00")]
    it = _item(compile_evidence(recs), "AS/2627/0523")
    assert it.status.value == "disputed" and it.open == 100 * 25 * 105 // 100


def test_flat_ocr_row_is_read_only_when_qty_times_rate_equals_amount():
    assert parse_line_items("1 Printed Lehenga Fabric 5407 80 600.00 48,000.00")[0].rate == 600
    assert parse_line_items("1 Printed Lehenga Fabric 5407 80 600.00 47,000.00") == []
