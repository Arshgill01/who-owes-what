"""Starting a follow-up on a case that already has one must not hang the server (it once deadlocked every request)."""
from __future__ import annotations

import threading

from who_owes_what.web.server import CaseStore


def _finishes(fn, timeout: float = 30.0) -> bool:
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    t.join(timeout)
    return not t.is_alive()


def test_restarting_a_followup_then_listing_cases_does_not_hang():
    store = CaseStore(use_sie=False)
    body = {"transport": "sim", "reminder_after_s": 999}
    assert _finishes(lambda: store.start_followup("c1_seasonal_return", body))
    assert _finishes(lambda: store.start_followup("c1_seasonal_return", body)), "second start deadlocked"
    assert _finishes(store.list_cases), "the store lock was left held"
    assert store.get_followup("c1_seasonal_return")["status"] in ("running", "awaiting_approval")
