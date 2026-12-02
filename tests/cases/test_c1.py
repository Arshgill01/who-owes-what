"""Synthetic cases must be internally consistent: cited ids exist and the answer key reconciles."""
import copy
import json
from pathlib import Path

import pytest

from who_owes_what.ledger import load_case
from who_owes_what.ledger import compute
from who_owes_what.ingest.whatsapp import load_export

C1 = Path(__file__).parents[2] / "data/cases/c1_seasonal_return"
pytestmark = pytest.mark.skipif(not C1.exists(), reason="run: uv run python -m synth.cases.c1_seasonal_return")

FIELDS = ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")


def _buckets(h):
    return {k: getattr(h, k) for k in FIELDS}


def test_c1_cited_messages_say_what_the_key_claims():
    msgs, media = load_export(C1 / "seller" / "WhatsApp Chat with Gupta Ji Lucknow")
    by_id = {m.id: m for m in msgs}
    ids = json.loads((C1 / "answer_key.json").read_text())["message_ids"]
    assert "850 laga denge agle lot se" in by_id[ids["rate_reply"]].text
    assert by_id[ids["voice_consent"]].kind == "audio"
    assert by_id[ids["return_bilty"]].kind == "image" and (media / by_id[ids["return_bilty"]].attachment).exists()
    assert "UTR SBINR52026040412345678" in by_id[ids["pay_text"]].text


def test_c1_ledger_matches_answer_key_before_and_after_reply():
    case = load_case(C1 / "answer_key.json")
    exp = case["expected"]
    assert _buckets(compute(case["lines"])) == exp["initial"]

    after = copy.deepcopy(case["lines"])
    ret = next(l for l in after if l.id == "RET-L2207")
    ret.seller_amount = ret.buyer_amount          # seller accepts the return
    assert _buckets(compute(after)) == exp["after_seller_accepts_return"]
