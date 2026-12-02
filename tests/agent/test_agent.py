"""Offline unit tests for agent guardrails, C1 question planning, reply re-computation, and approval gate."""
import json
from pathlib import Path

import pytest

from who_owes_what.agent import (
    apply_reply,
    approve_action,
    check_outgoing_message,
    run_agent,
)
from who_owes_what.ledger import load_evidence
from who_owes_what.sie.cache import parse_guard_output

C1 = Path(__file__).parents[2] / "data/cases/c1_seasonal_return"


def test_parse_qwen3guard_output():
    safe = parse_guard_output("Safety: Safe\nCategories: None\nRefusal: No")
    assert safe["safe"] is True and safe["verdict"] == "safe" and safe["categories"] == []

    unsafe = parse_guard_output("Safety: Unsafe\nCategories: Violent, Harassment")
    assert unsafe["safe"] is False and unsafe["verdict"] == "unsafe" and "Harassment" in unsafe["categories"]


def test_guard_blocks_ungrounded_numbers_and_threats():
    bad_num = check_outgoing_message(
        "Kripya ₹99,999 bhejein",
        kind="question",
        allowed_numbers={36288},
        use_sie_guard=False,
    )
    assert bad_num.passed is False
    assert 99999 in bad_num.ungrounded_numbers

    bad_threat = check_outgoing_message(
        "Aap fraudster hain, police FIR karenge",
        kind="question",
        allowed_numbers={36288},
        use_sie_guard=False,
    )
    assert bad_threat.passed is False

    good = check_outgoing_message(
        "Ramesh ji, invoice KF/2526/0447 ke return L-2207 (₹36,288) par aapne m0014 mein consent diya tha. Kya aap accept karenge?",
        kind="question",
        allowed_numbers={36288},
        use_sie_guard=False,
    )
    assert good.passed is True


def test_c1_agent_loop_questions_reply_recompute_and_approval_gate():
    records = load_evidence(C1 / "evidence.jsonl")
    answer = json.loads((C1 / "answer_key.json").read_text())

    state = run_agent("c1_seasonal_return", records, use_sie_draft=False, use_sie_guard=False)

    # Initial buckets match C1 answer key
    h0 = state.compiled.hisaab
    assert {k: getattr(h0, k) for k in ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")} == answer["expected"]["initial"]

    # Two questions to seller (return consent contradiction + ambiguous rate) + one settlement draft awaiting approval
    questions = [a for a in state.actions if a.kind == "question"]
    assert len(questions) == 2
    assert all(q.recipient == "seller" and q.status == "ready_to_send" and q.guard.passed for q in questions)

    ret_q = next(q for q in questions if q.line_id == "RET-L-2207")
    assert "m0014" in ret_q.sources and "m0029" in ret_q.sources

    settle = next(a for a in state.actions if a.kind == "settlement_draft")
    assert settle.requires_human_approval is True
    assert settle.status == "awaiting_human_approval"
    assert settle.approved_by is None

    # Seller replies accepting the return → ledger re-computes to answer_key["after_seller_accepts_return"]!
    state2 = apply_reply(
        state,
        action_id=ret_q.id,
        sender_party="seller",
        reply_text="Theek hai bhai, voice note sun liya. 48 piece chunri return accept kar lete hain, 36,288 kam kar do.",
        reply_id="r0001",
        records=records,
        use_sie_draft=False,
        use_sie_guard=False,
    )
    h1 = state2.compiled.hisaab
    assert {k: getattr(h1, k) for k in ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")} == answer["expected"]["after_seller_accepts_return"]
    assert len([a for a in state2.actions if a.kind == "question"]) == 1  # only the rate dispute remains!

    # Human approval gate
    settle2 = next(a for a in state2.actions if a.kind == "settlement_draft")
    assert settle2.status == "awaiting_human_approval"
    approved = approve_action(state2, settle2.id, approver="SMA Panch Officer")
    assert approved.status == "approved" and approved.approved_by == "SMA Panch Officer"

    # Blocking guard prevents approval
    settle2.guard.passed = False
    with pytest.raises(ValueError):
        approve_action(state2, settle2.id, approver="SMA Panch Officer")
