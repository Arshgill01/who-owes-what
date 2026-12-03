"""Optional live two-way WhatsApp bridge integration (local `whatsapp-bridge` + SIE Whisper).

Strictly enforces safety and human-approval invariants:
- Refuses to dispatch any action whose dual guard (`agent/guard.py` + `Qwen3Guard-Gen-4B`) did not pass.
- Refuses to dispatch any money-committing action (`requires_human_approval=True`) without `approved_by`.
- Real incoming WhatsApp voice notes (`.opus`) are downloaded from the local bridge and transcribed via
  SIE `openai/whisper-large-v3-turbo` (`sie.cache.extract`), flagged `from_voice=True`.
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from ..ingest.pipeline import ASR
from ..sie import cache
from .loop import OutgoingAction

DEFAULT_API = os.getenv("WHATSAPP_BRIDGE_URL", "http://127.0.0.1:8080/api")
DEFAULT_DB = Path(
    os.getenv(
        "WHATSAPP_DB_PATH",
        str(Path.home() / "Developer" / "whatsapp-mcp" / "whatsapp-bridge" / "store" / "messages.db"),
    )
)


def bridge_status(*, api_url: str = DEFAULT_API, db_path: Path = DEFAULT_DB) -> dict[str, Any]:
    """Check whether the local whatsapp-bridge HTTP daemon and SQLite store are available."""
    parsed = urlparse(api_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8080
    reachable = False
    try:
        with socket.create_connection((host, port), timeout=0.6):
            reachable = True
    except OSError:
        reachable = False
    return {
        "reachable": reachable,
        "db_exists": db_path.exists(),
        "api_url": api_url,
    }


def list_recent_chats(*, limit: int = 12, db_path: Path = DEFAULT_DB) -> list[dict[str, Any]]:
    """Return recent chats from the local WhatsApp store for picking a live test recipient."""
    if not db_path.exists():
        return []
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT jid, name, last_message_time FROM chats ORDER BY last_message_time DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [{"jid": r["jid"], "name": r["name"] or r["jid"], "last_active": r["last_message_time"]} for r in rows]
    finally:
        conn.close()


def send_action_via_whatsapp(
    action: OutgoingAction,
    recipient: str,
    *,
    api_url: str = DEFAULT_API,
) -> dict[str, Any]:
    """Dispatch a guard-passed (and, if required, human-approved) action over the local WhatsApp bridge."""
    if not recipient.strip():
        raise ValueError("WhatsApp recipient JID or phone number is required")
    if not action.guard or not action.guard.passed:
        raise ValueError(f"Blocked by guardrail: cannot send {action.id} via WhatsApp")
    if action.requires_human_approval and not action.approved_by:
        raise ValueError(f"Human approval required before sending {action.id} via WhatsApp")

    req = urllib.request.Request(
        f"{api_url.rstrip('/')}/send",
        data=json.dumps({"recipient": recipient.strip(), "message": action.message}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("success"):
        raise RuntimeError(data.get("message") or "WhatsApp bridge send failed")
    action.status = "sent"
    return {"sent": True, "recipient": recipient.strip(), "bridge_message": data.get("message", "ok")}


def _download_media(message_id: str, chat_jid: str, *, api_url: str = DEFAULT_API) -> Path | None:
    req = urllib.request.Request(
        f"{api_url.rstrip('/')}/download",
        data=json.dumps({"message_id": message_id, "chat_jid": chat_jid}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("success") and data.get("path"):
        p = Path(data["path"])
        return p if p.exists() else None
    return None


def fetch_latest_reply(
    chat_jid: str,
    *,
    after_timestamp: str | None = None,
    transcribe_voice: bool = True,
    api_url: str = DEFAULT_API,
    db_path: Path = DEFAULT_DB,
) -> dict[str, Any] | None:
    """Fetch the newest text or voice-note reply from `chat_jid` (transcribing audio via SIE Whisper)."""
    if not db_path.exists():
        raise FileNotFoundError(f"WhatsApp store not found at {db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        if after_timestamp:
            row = conn.execute(
                "SELECT id, timestamp, sender, content, media_type, is_from_me FROM messages "
                "WHERE chat_jid = ? AND timestamp > ? ORDER BY timestamp DESC LIMIT 1",
                (chat_jid, after_timestamp),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id, timestamp, sender, content, media_type, is_from_me FROM messages "
                "WHERE chat_jid = ? ORDER BY timestamp DESC LIMIT 1",
                (chat_jid,),
            ).fetchone()
    finally:
        conn.close()

    if not row:
        return None

    text = (row["content"] or "").strip()
    media_type = row["media_type"] or ""
    from_voice = False

    if media_type == "audio" and transcribe_voice:
        audio_path = _download_media(row["id"], chat_jid, api_url=api_url)
        if audio_path:
            res = cache.extract(ASR, {"audio": audio_path})
            text = (res.get("data") or {}).get("text", "").strip()
            from_voice = True

    return {
        "id": row["id"],
        "timestamp": row["timestamp"],
        "sender": row["sender"],
        "text": text,
        "media_type": media_type,
        "from_voice": from_voice,
    }
