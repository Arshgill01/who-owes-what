"""Real WhatsApp: a contact whose chat is filed under a hidden `@lid` id must still reach the desk."""
from __future__ import annotations

import sqlite3

from who_owes_what.agent.followup import BridgeTransport

SELLER, LID, STRANGER_LID = "919800000001", "155300000000001", "155300000000009"


def _store(tmp_path):
    m = sqlite3.connect(tmp_path / "messages.db")
    m.execute("CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, is_from_me BOOLEAN, media_type TEXT, filename TEXT)")
    rows = [
        ("a1", f"{LID}@lid", "Namaste", "2026-12-09 10:00:00+05:30", 0),
        ("a2", f"{SELLER}@s.whatsapp.net", "bill bhej raha hoon", "2026-12-09 10:01:00+05:30", 0),
        ("a3", f"{STRANGER_LID}@lid", "hello?", "2026-12-09 10:02:00+05:30", 0),
        ("a4", f"{LID}@lid", "my own message", "2026-12-09 10:03:00+05:30", 1),
        ("g1", "120363000000000000@g.us", "group chatter", "2026-12-09 10:04:00+05:30", 0),
    ]
    m.executemany("INSERT INTO messages VALUES (?,?,'x',?,?,?,'',NULL)", rows)
    m.commit(); m.close()
    w = sqlite3.connect(tmp_path / "whatsapp.db")
    w.execute("CREATE TABLE whatsmeow_lid_map (lid TEXT PRIMARY KEY, pn TEXT UNIQUE NOT NULL)")
    w.execute("INSERT INTO whatsmeow_lid_map VALUES (?, ?)", (LID, SELLER))
    w.commit(); w.close()
    return BridgeTransport("http://127.0.0.1:1/api", tmp_path / "messages.db")


def test_lid_chat_is_reported_as_the_phone_number(tmp_path):
    t = _store(tmp_path)
    assert t.senders(0) == [f"{SELLER}@s.whatsapp.net"]  # stranger with no known number and the group stay out


def test_poll_merges_the_lid_chat_and_the_phone_chat(tmp_path):
    t = _store(tmp_path)
    assert [m.text for m in t.poll(SELLER, 0)] == ["Namaste", "bill bhej raha hoon"]


def test_without_a_lid_map_nothing_breaks(tmp_path):
    t = _store(tmp_path)
    (tmp_path / "whatsapp.db").unlink()
    assert t.senders(0) == [f"{SELLER}@s.whatsapp.net"]
    assert [m.text for m in t.poll(SELLER, 0)] == ["bill bhej raha hoon"]
