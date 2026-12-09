"""Sunday docket: triage is deterministic, conserves rupees, and labels synthetic data."""
from who_owes_what.agent.docket import build_docket, docket_payload, simulate_week
from who_owes_what.web.server import CaseStore


def test_docket_lanes_and_conservation():
    store = CaseStore(use_sie=False)
    apps = build_docket(store)
    d = docket_payload(apps)
    assert d["n"] == 36 and d["n_synthetic"] == 31
    assert sum(l["count"] for l in d["lanes"].values()) == d["n"]
    for lane in d["lanes"].values():
        for r in lane["items"]:
            L = r["ledger"]
            assert L["claimed"] == L["agreed"] + L["in_dispute"] + L["held_by_rule"] + L["unanswered"]
    by_id = {r["id"]: r for lane in d["lanes"].values() for r in lane["items"]}
    assert by_id["C5"]["lane"] == "panel"          # >6 months: never auto-settled
    assert by_id["C2"]["lane"] == "proof"          # unsigned bilties held by rule
    assert by_id["C1"]["lane"] == "ask"
    assert docket_payload(build_docket(store))["lanes"]["ask"]["count"] == d["lanes"]["ask"]["count"]  # deterministic


def test_simulated_week_is_labelled_and_never_touches_demo_cases():
    store = CaseStore(use_sie=False)
    apps = build_docket(store)
    sim = docket_payload(simulate_week(apps), simulated=True)
    assert sim["simulated_week"] and sim["assumptions"]
    before = {a.id: a.triage()["ledger"] for a in apps if not a.synthetic}
    after = {a.id: a.triage()["ledger"] for a in simulate_week(apps) if not a.synthetic}
    assert before == after
