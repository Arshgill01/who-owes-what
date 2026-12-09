"""Offline tests for the long-judgment reader and the conservation check (no SIE calls)."""
from __future__ import annotations

import json
from pathlib import Path

from who_owes_what.ledger.court_extractor import reconcile_with_suit_amount, suit_amount
from who_owes_what.ledger.engine import Kind, Line, compute
from who_owes_what.ledger.judgment_reader import clean, condense

ROOT = Path(__file__).resolve().parents[2]


def test_suit_amount_read_by_regex():
    assert suit_amount("1. This suit is filed by plaintiff for recovery of Rs.4,84,752/- alongwith interest") == 484752
    assert suit_amount("seeking recovery of Rs. 32,40,000/- along with interest") == 3240000
    assert suit_amount("no amount here") is None


def test_conservation_nets_a_balance_that_already_contains_an_invoice():
    lines = [
        Line("BAL", Kind.OPENING_BALANCE, 484752, None),
        Line("DDH14002", Kind.INVOICE, 86514, None),
    ]
    log = reconcile_with_suit_amount(lines, 484752)
    assert lines[0].seller_amount == 398238 and log
    h = compute(lines, require_delivery_proof=True)
    assert h.claimed == 484752
    assert h.claimed - h.held_by_rule - h.in_dispute == 398238  # Samunder Saree decree


def test_conservation_leaves_consistent_lines_alone():
    lines = [Line("A", Kind.INVOICE, 100, 100), Line("B", Kind.INVOICE, 50, 50)]
    assert reconcile_with_suit_amount(lines, 150) == []
    assert lines[0].seller_amount == 100


def test_clean_drops_page_headers_and_signature_noise():
    text = "Title line repeated here\nPage 1 of 5\nReal finding Rs. 10,000.\nTitle line repeated here\nDigitally signed by X\nTitle line repeated here\n"
    out = clean(text)
    assert "Page 1 of 5" not in out and "Digitally" not in out and "Title line" not in out
    assert "Real finding" in out


def test_short_judgment_is_kept_whole_without_rerank():
    c = condense("Short judgment. Suit for recovery of Rs. 1,000. Decreed.", budget_chars=5000)
    assert c["kept"] == "all" and c["rerank_calls"] == 0


def test_blind_exam_answer_key_is_well_formed():
    key = json.loads((ROOT / "data/real/blind_exam/answer_key.json").read_text())
    assert len(key["cases"]) == 20
    for c in key["cases"]:
        assert (ROOT / "data/real/blind_exam/texts" / f"{c['id']}.txt").exists()
        assert 0 <= c["decree_principal"] <= c["claimed_principal"]
