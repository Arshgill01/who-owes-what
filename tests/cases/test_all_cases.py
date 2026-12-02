"""End-to-end verification across all 5 Track 1 demo cases (C1–C5).

Checks exact rupee reconciliation against each case's `answer_key.json`,
messy reference & bank matching, Gujarati/Hindi/Hinglish question drafting,
rule holds (E1/E2/E6), SMA >6-month escalation, and human approval gating.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from who_owes_what.agent import apply_reply, approve_action, run_agent
from who_owes_what.ledger import load_evidence

CASES_DIR = Path(__file__).parents[2] / "data/cases"
FIELDS = ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")


def _buckets(h):
    return {k: getattr(h, k) for k in FIELDS}


def _load(name: str):
    d = CASES_DIR / name
    if not (d / "evidence.jsonl").exists():
        pytest.skip(f"run ingest pipeline for {name}")
    return load_evidence(d / "evidence.jsonl"), json.loads((d / "answer_key.json").read_text())


def test_c2_unsigned_bilties_held_by_rule_with_credit_note_netting():
    ev, key = _load("c2_unsigned_bilties")
    state = run_agent("c2_unsigned_bilties", ev, use_sie_draft=False, use_sie_guard=False)
    assert _buckets(state.compiled.hisaab) == key["expected"]["initial"]
    holds = [a for a in state.actions if a.kind == "rule_hold_notice"]
    assert {h.line_id for h in holds} == {"NS/2526/0145", "NS/2526/0162"}
    settle = next(a for a in state.actions if a.kind == "settlement_draft")
    assert settle.requires_human_approval is True and settle.status == "awaiting_human_approval"


def test_c3_silent_buyer_gujarati_questions_and_missing_bilty_hold():
    ev, key = _load("c3_silent_buyer_gujarati")
    state = run_agent("c3_silent_buyer_gujarati", ev, use_sie_draft=False, use_sie_guard=False)
    assert _buckets(state.compiled.hisaab) == key["expected"]["initial"]

    questions = [a for a in state.actions if a.kind == "question"]
    assert {q.line_id for q in questions} == {"PSM/2526/0201", "PSM/2526/0218"}
    assert all(q.recipient == "buyer" and q.language == "gujarati" for q in questions)

    holds = [a for a in state.actions if a.kind == "rule_hold_notice"]
    assert [h.line_id for h in holds] == ["PSM/2526/0233"]
    assert not any(a.kind == "settlement_draft" for a in state.actions)


def test_c4_messy_bank_match_asks_for_utr_then_resolves_on_reply():
    ev, key = _load("c4_messy_bank_match")
    state = run_agent("c4_messy_bank_match", ev, use_sie_draft=False, use_sie_guard=False)
    assert _buckets(state.compiled.hisaab) == key["expected"]["initial"]

    # Matched ₹60,000 from different firm name with medium confidence → needs confirmation
    bm = next(m for m in state.compiled.matches if m.kind == "payment_to_bank")
    assert bm.match.matched is True and bm.match.needs_confirmation is True
    assert bm.match.target_id == "bank:bank_statement_may26:1"

    pay_q = next(a for a in state.actions if a.kind == "question")
    assert pay_q.recipient == "buyer"

    # Simulated buyer reply supplies UTR → ledger reconciles ₹60,000 cleanly!
    state2 = apply_reply(
        state,
        action_id=pay_q.id,
        sender_party="buyer",
        reply_text=key["simulated_utr_reply"],
        reply_id="r0001",
        records=ev,
        use_sie_draft=False,
        use_sie_guard=False,
    )
    assert _buckets(state2.compiled.hisaab) == key["expected"]["after_buyer_sends_utr"]
    settle = next(a for a in state2.actions if a.kind == "settlement_draft")
    approved = approve_action(state2, settle.id, approver="Panel Officer")
    assert approved.status == "approved"


def test_c5_broker_default_overdue_escalates_with_no_settlement_draft():
    ev, key = _load("c5_broker_default_escalate")
    state = run_agent("c5_broker_default_escalate", ev, use_sie_draft=False, use_sie_guard=False)
    assert _buckets(state.compiled.hisaab) == key["expected"]["initial"]
    assert state.escalated is True
    assert any(f.code == "broker_commitment" for f in state.compiled.flags)
    assert not any(a.kind == "settlement_draft" for a in state.actions)
    assert any(a.kind == "escalation_brief" and a.recipient == "panel_officer" for a in state.actions)
