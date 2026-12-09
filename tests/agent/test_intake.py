"""The desk number, end to end on the simulator: forward a chat export → card → buyer's side → hand-over.

Runs offline from the warm SIE cache (the forwarded files are byte-identical to case C1's, and the cache is
keyed by file content). If the cache is cold, the ingest raises instead of spending credits.
"""
from __future__ import annotations

import os
import shutil
import zipfile
from dataclasses import asdict
from pathlib import Path

import pytest

from who_owes_what.agent.followup import SimTransport
from who_owes_what.agent.intake import IntakeDesk, lang_of, phone
from who_owes_what.ingest.pipeline import ingest
from who_owes_what.ledger.compile import compile_evidence, load_evidence

ROOT = Path(__file__).resolve().parents[2]
C1 = ROOT / "data" / "cases" / "c1_seasonal_return"


def _zip_chat(folder: Path, out: Path) -> Path:
    with zipfile.ZipFile(out, "w") as z:
        for f in folder.iterdir():
            z.write(f, f.name)
    return out


def _desk(tmp_path: Path, handed: list) -> tuple[IntakeDesk, SimTransport]:
    sim = SimTransport()

    def on_ready(filing, records, compiled):
        handed.append((filing, records, compiled))
        return "intake_case"

    desk = IntakeDesk(sim, desk_name="Test Desk", workdir=tmp_path / "intake",
                      ingest=lambda d: [asdict(e) for e in ingest(d)], compile_records=compile_evidence,
                      on_ready=on_ready, render=lambda *a, **k: None, background=False, idle_s=999, buyer_wait_s=999)
    desk.started -= 1
    return desk, sim


@pytest.fixture(autouse=True)
def _cache_only(monkeypatch):
    monkeypatch.setenv("WHO_OWES_WHAT_DEMO_MODE", "1")


def test_forwarded_c1_rebuilds_the_case_and_hands_over(tmp_path):
    handed: list = []
    desk, sim = _desk(tmp_path, handed)
    seller, chat = "sim-seller", C1 / "seller" / "WhatsApp Chat with Gupta Ji Lucknow"

    sim.deliver(seller, "Namaste")
    desk.tick()
    assert "AI" in sim.outbox[-1]["text"] and "Export chat" in sim.outbox[-1]["text"]

    z = _zip_chat(chat, tmp_path / "WhatsApp Chat with Gupta Ji Lucknow.zip")
    sim.deliver(seller, media_path=str(z), filename=z.name)
    csv = C1 / "seller" / "bank_statement_hdfc_mar-jun26.csv"
    sim.deliver(seller, media_path=str(csv), filename=csv.name)
    desk.tick()
    assert "Gupta Ji Lucknow" in sim.outbox[-2]["text"]          # ✓ chat received, with counts
    sim.deliver(seller, "ho gaya")
    desk.tick()
    f = next(iter(desk.filings.values()))
    assert f.stage == "awaiting_number"
    assert f.hisaab["claimed"] == 416700
    assert "WhatsApp number" in sim.outbox[-1]["text"]

    sim.deliver(seller, "abc")
    desk.tick()
    assert "10" in sim.outbox[-1]["text"]                         # asks again, never guesses a number
    sim.deliver(seller, "98250 12345")
    desk.tick()
    assert f.stage == "buyer_collecting" and f.buyer and f.buyer.address == "919825012345"
    invite = [o for o in sim.outbox if o["to"] == "919825012345"][-1]["text"]
    assert "AI" in invite and "₹4,16,700" in invite

    statement = (C1 / "buyer" / "statement_to_panel.txt").read_text(encoding="utf-8")
    sim.deliver("919825012345", statement)
    sim.deliver("919825012345", "हो गया")
    desk.tick()
    assert f.stage == "handed_over" and f.case_id == "intake_case"
    h = handed[0][2].hisaab
    ref = compile_evidence(load_evidence(C1 / "evidence.jsonl")).hisaab
    assert (h.claimed, h.agreed, h.in_dispute, h.held_by_rule, h.unanswered) == \
           (ref.claimed, ref.agreed, ref.in_dispute, ref.held_by_rule, ref.unanswered)


def test_desk_ignores_strangers_on_a_real_number(tmp_path):
    handed: list = []
    desk, sim = _desk(tmp_path, handed)
    desk.allow = {"919800000001"}
    sim.deliver("919811111111", "hello")          # not on the list: no reply, no filing
    desk.tick()
    assert not sim.outbox and not desk.filings


def test_phone_and_language_helpers():
    assert phone("98250 12345") == "919825012345"
    assert phone("+91 98250-12345") == "919825012345"
    assert phone("12345") is None and phone("₹4,16,700") is None
    assert lang_of("હા, માલ મળી ગયો") == "gujarati"
    assert lang_of("नमस्ते जी") == "hindi"
    assert lang_of("Namaste bhai, bill ka hisaab") == "hinglish"


@pytest.mark.parametrize("case,files,lang", [
    ("c2_unsigned_bilties", ["seller/WhatsApp Chat with Mahajan Ji Jaipur"], "hindi"),
    ("c3_silent_buyer_gujarati", ["seller/WhatsApp Chat with Patidar Vastra"], "gujarati"),
    ("c4_messy_bank_match", ["seller/WhatsApp Chat with Agarwal Ji Kanpur", "seller/bank_statement_may26.csv"], None),
    ("c5_broker_default_escalate", ["seller/WhatsApp Chat with Mahesh Dalal"], None),
])
def test_every_demo_case_forwarded_rebuilds_its_ledger_even_if_the_buyer_stays_silent(tmp_path, case, files, lang):
    handed: list = []
    desk, sim = _desk(tmp_path, handed)
    desk.buyer_wait_s = 0
    root = ROOT / "data" / "cases" / case
    sim.deliver("sim-seller", "Namaste")
    for rel in files:
        src = root / rel
        if src.is_dir():
            src = _zip_chat(src, tmp_path / f"{src.name}.zip")
        sim.deliver("sim-seller", media_path=str(src), filename=src.name)
    sim.deliver("sim-seller", "ho gaya")
    desk.tick()
    f = next(iter(desk.filings.values()))
    assert f.stage == "awaiting_number", f.events[-1]
    sim.deliver("sim-seller", "98250 12345")
    desk.tick()
    if lang:
        assert f.buyer.language == lang
    desk.tick()                                      # buyer silent past the wait → goes ahead one-sided
    assert f.stage == "handed_over"
    h = handed[0][2].hisaab
    ref = compile_evidence(load_evidence(root / "evidence.jsonl")).hisaab
    assert (h.claimed, h.agreed, h.in_dispute, h.held_by_rule, h.unanswered) == \
           (ref.claimed, ref.agreed, ref.in_dispute, ref.held_by_rule, ref.unanswered)


def test_the_same_file_forwarded_twice_counts_once(tmp_path):
    handed: list = []
    desk, sim = _desk(tmp_path, handed)
    src = _zip_chat(ROOT / "data" / "cases" / "c1_seasonal_return" / "seller" / "WhatsApp Chat with Gupta Ji Lucknow", tmp_path / "c.zip")
    sim.deliver("sim-seller", "Namaste")
    sim.deliver("sim-seller", media_path=str(src), filename=src.name)
    sim.deliver("sim-seller", media_path=str(src), filename=src.name)
    desk.tick()
    f = next(iter(desk.filings.values()))
    assert f.seller.received.count("chat") == 1
    assert any("pehle hi mil chuki" in (e.get("text") or "") for e in f.events)


def test_real_whatsapp_addresses_match_the_number_the_seller_typed():
    """WhatsApp reports '9198…@s.whatsapp.net'; the seller types '98… …' and the officer may list '98…' without 91.
    All three must be one person, or the invited buyer opens a new filing and the allow-list ignores test phones."""
    from who_owes_what.agent.intake import IntakeDesk

    desk = IntakeDesk.__new__(IntakeDesk)
    desk.allow = {"9800000002", "919800000001"}
    desk.allow = {IntakeDesk._key(a) for a in desk.allow}
    for a in ("919800000002@s.whatsapp.net", "+91 98000 00002", "98000 00002", "919800000002"):
        assert IntakeDesk._key(a) == "919800000002"
        assert desk._allowed(a)
    assert not desk._allowed("919800000077@s.whatsapp.net")
    assert IntakeDesk._key("sim-buyer") == "sim-buyer"
