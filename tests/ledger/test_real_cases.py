"""The ledger must reproduce real court arithmetic to the rupee."""
from pathlib import Path

import pytest

from who_owes_what.ledger import load_case
from who_owes_what.ledger import compute

CASES = sorted((Path(__file__).parents[2] / "data/real/cases").glob("*.json"))


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_matches_court(path):
    case = load_case(path)
    h = compute(case["lines"])
    exp = case["expected"]
    got = {k: getattr(h, k) for k in ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")}
    assert got == {k: exp[k] for k in got}
    # what a court would decree = everything not held back by a rule
    assert h.claimed - h.held_by_rule - h.in_dispute == exp["court_decree_principal"]
