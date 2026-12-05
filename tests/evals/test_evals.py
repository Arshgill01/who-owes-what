"""Tests for the quantitative SIE & adversarial security benchmark suite and WhatsApp send guards."""
import pytest

from who_owes_what.agent import GuardResult, OutgoingAction, send_action_via_whatsapp
from who_owes_what.evals import run_offline_benchmarks


def test_offline_benchmarks_pass_completely():
    res = run_offline_benchmarks()
    assert res["cases_and_courts"]["passed"] == res["cases_and_courts"]["total"] == 15
    assert res["invoice_parser_ablation"]["accuracy"] == 1.0
    assert res["adversarial_security"]["passed"] == res["adversarial_security"]["total"] == 18


def test_whatsapp_send_enforces_guard_and_human_approval():
    blocked = OutgoingAction(
        id="ASK-1",
        kind="question",
        recipient="seller",
        language="hinglish",
        line_id=None,
        sources=[],
        allowed_numbers=[],
        fact_brief="",
        message="bad",
        guard=GuardResult(passed=False, reasons=["ungrounded"]),
    )
    with pytest.raises(ValueError, match="Blocked by guardrail"):
        send_action_via_whatsapp(blocked, "919999999999")

    unapproved_settlement = OutgoingAction(
        id="SETTLE-1",
        kind="settlement_draft",
        recipient="buyer",
        language="hindi",
        line_id=None,
        sources=[],
        allowed_numbers=[374112],
        fact_brief="",
        message="ok",
        guard=GuardResult(passed=True),
        requires_human_approval=True,
        approved_by=None,
    )
    with pytest.raises(ValueError, match="Human approval required"):
        send_action_via_whatsapp(unapproved_settlement, "919999999999")
