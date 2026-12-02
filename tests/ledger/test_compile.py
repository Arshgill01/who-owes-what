"""End-to-end compilation tests: evidence.jsonl → deterministic Hisaab."""
import json
from pathlib import Path

from who_owes_what.ledger import Proof, compile_evidence, load_evidence

C1 = Path(__file__).parents[2] / "data/cases/c1_seasonal_return"


def test_compile_c1_evidence_reproduces_answer_key_to_the_rupee():
    records = load_evidence(C1 / "evidence.jsonl")
    answer = json.loads((C1 / "answer_key.json").read_text())
    compiled = compile_evidence(records)

    h = compiled.hisaab
    got = {k: getattr(h, k) for k in ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")}
    assert got == answer["expected"]["initial"]

    by_id = {l.id: l for l in compiled.lines}
    # KF/2526/0503 has an unsigned bilty, but buyer's message m0023 proves delivery
    assert Proof.BILTY_UNSIGNED in by_id["KF/2526/0503"].proof
    assert Proof.BUYER_ADMISSION in by_id["KF/2526/0503"].proof
    assert "m0023" in by_id["KF/2526/0503"].sources

    # Payment matched to the exact HDFC bank row with high confidence (not the ₹6,000 distractor)
    bank_matches = [m for m in compiled.matches if m.kind == "payment_to_bank"]
    assert len(bank_matches) == 1
    assert bank_matches[0].match.matched is True
    assert bank_matches[0].match.target_id == "bank:bank_statement_hdfc_mar-jun26:5"
    assert bank_matches[0].match.confidence >= 0.95

    # Seller's prior voice-note consent contradiction and ambiguous rate quote are both surfaced
    flag_codes = {f.code for f in compiled.flags}
    assert "return_consent_contradiction" in flag_codes
    assert "rate_term_ambiguous" in flag_codes

    # Structured JSON export works cleanly
    payload = compiled.to_dict()
    assert payload["hisaab"]["agreed"] == 374112
    assert len(payload["hisaab"]["items"]) == 3


def test_compile_flags_uncorroborated_voice_number():
    records = [
        {
            "id": "m0001/doc",
            "party": "seller",
            "kind": "document",
            "timestamp": "2026-03-01T10:00:00",
            "sender": "Seller",
            "doc_type": "invoice",
            "text": "TAX INVOICE",
            "fields": {"invoice_number": "INV-1", "seller": "Seller", "buyer": "Buyer"},
            "values": {"quantity": 100, "rate": 500, "taxable_value": 50000, "tax": 2500, "total_amount": 52500},
            "flags": [],
        },
        {
            "id": "m0002",
            "party": "buyer",
            "kind": "voice",
            "timestamp": "2026-03-05T10:00:00",
            "sender": "Buyer",
            "doc_type": None,
            "text": "40,000 piece wapas bhej diya",
            "fields": {},
            "values": {},
            "flags": ["from_voice"],
        },
    ]
    compiled = compile_evidence(records)
    assert any(f.code == "check_this:voice_number:40000" for f in compiled.flags)
    # No delivery proof → held by rule (E1)
    assert compiled.hisaab.held_by_rule == 52500
    assert compiled.hisaab.agreed == 0
