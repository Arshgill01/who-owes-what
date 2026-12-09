"""Follow-up agent: runs a case's open questions over WhatsApp until it settles, stalls or escalates.

What it does on each `tick()`:
  1. If a question is out, look for the party's reply (text or voice note). Voice is transcribed with
     SIE Whisper. A number heard in a voice note is never trusted alone (rule 5): the agent reads it back
     and asks the party to confirm it in text before it touches the ledger.
  2. A confirmed reply goes through the deterministic negotiation turn; the ledger is recomputed in plain
     Python and the next question is planned.
  3. No reply after `reminder_after_s`: send a short reminder in the party's language. After
     `max_reminders`, stop asking that party; the item stays "unanswered" and is flagged for the panel.
  4. When nothing is left to ask, the settlement draft is put in front of the case officer. Only after a
     person approves it (`approve_settlement`) is it sent to both parties.

Hard limits: only guard-passed messages are sent; only to the two numbers registered for the case;
nothing that commits money is sent without `approved_by`; an escalated case is never settled.

Transports: `BridgeTransport` (the local whatsapp-bridge: real WhatsApp) and `SimTransport` (in memory,
for tests and for people trying the demo without a phone).
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
import urllib.request
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from .loop import AgentState, OutgoingAction, inr

# ── messages the agent writes itself (deterministic, no model) ─────────────────────────────────────
INTRO = {
    "hinglish": "Namaste {name} ji 🙏 Main {desk} ka hisaab sahayak hoon (ek AI assistant). {other} ke saath bill ke hisaab mein "
    "kuch baatein khuli hain. Main ek-ek karke chhote sawaal poochunga — jawab ek line ya voice note mein de sakte hain. "
    "Paise ka koi bhi faisla panch officer ki manzoori ke bina final nahi hoga.",
    "hindi": "नमस्ते {name} जी 🙏 मैं {desk} का हिसाब सहायक हूँ (एक AI सहायक)। {other} के साथ बिल के हिसाब में कुछ बातें खुली हैं। "
    "मैं एक-एक करके छोटे सवाल पूछूँगा — जवाब एक लाइन या वॉइस नोट में दे सकते हैं। पैसे का कोई भी फ़ैसला पंच अधिकारी की मंज़ूरी के बिना अंतिम नहीं होगा।",
    "gujarati": "નમસ્તે {name} જી 🙏 હું {desk} નો હિસાબ સહાયક છું (એક AI સહાયક). {other} સાથેના બિલના હિસાબમાં થોડી વાતો ખુલ્લી છે. "
    "હું એક-એક કરીને નાના પ્રશ્નો પૂછીશ — જવાબ એક લાઇન અથવા વૉઇસ નોટમાં આપી શકો છો. પૈસાનો કોઈ પણ નિર્ણય પંચ અધિકારીની મંજૂરી વગર અંતિમ નહીં થાય.",
    "english": "Hello {name} 🙏 I am the accounts assistant (an AI) for {desk}. A few items in your account with {other} are open. "
    "I will ask short questions one at a time; reply in one line or a voice note. No money decision is final until the panel officer approves it.",
}
REMINDER = {
    "hinglish": "Namaste ji, ek yaad dilana tha — upar wala sawaal abhi khula hai. Jab time mile, ek line ya voice note mein jawab de dijiye.",
    "hindi": "नमस्ते जी, एक याद दिलाना था — ऊपर वाला सवाल अभी खुला है। समय मिले तो एक लाइन या वॉइस नोट में जवाब दे दीजिए।",
    "gujarati": "નમસ્તે જી, એક યાદ અપાવવાનું હતું — ઉપરનો પ્રશ્ન હજી ખુલ્લો છે. સમય મળે ત્યારે એક લાઇન અથવા વૉઇસ નોટમાં જવાબ આપશો.",
    "english": "Hello, a gentle reminder: the question above is still open. Please reply in one line or a voice note when you can.",
}
CONFIRM_NUMBER = {
    "hinglish": "Aapke voice note mein maine ye suna: “{heard}”. Isme {nums} hai — kya ye sahi hai? Kripya *Haan* ya *Na* likh kar bhejiye.",
    "hindi": "आपके वॉइस नोट में मैंने यह सुना: “{heard}”। इसमें {nums} है — क्या यह सही है? कृपया *हाँ* या *ना* लिखकर भेजिए।",
    "gujarati": "તમારી વૉઇસ નોટમાં મેં આ સાંભળ્યું: “{heard}”. એમાં {nums} છે — શું આ સાચું છે? કૃપા કરીને *હા* અથવા *ના* લખીને મોકલો.",
    "english": "In your voice note I heard: “{heard}”. It has {nums}. Is that right? Please type *Yes* or *No*.",
}
TYPE_IT = {
    "hinglish": "Theek hai. Kripya sahi jawab number ke saath likh kar bhejiye.",
    "hindi": "ठीक है। कृपया सही जवाब नंबर के साथ लिखकर भेजिए।",
    "gujarati": "બરાબર. કૃપા કરીને સાચો જવાબ નંબર સાથે લખીને મોકલો.",
    "english": "Understood. Please type the correct answer with the number.",
}
SETTLED = {
    "hinglish": "Panch officer ne hisaab manzoor kar diya hai ✅ Upar final hisaab hai. Dhanyavaad!",
    "hindi": "पंच अधिकारी ने हिसाब मंज़ूर कर दिया है ✅ ऊपर अंतिम हिसाब है। धन्यवाद!",
    "gujarati": "પંચ અધિકારીએ હિસાબ મંજૂર કર્યો છે ✅ ઉપર અંતિમ હિસાબ છે. આભાર!",
    "english": "The panel officer has approved the account ✅ The final settlement is above. Thank you!",
}
FINAL = {
    "hinglish": "✅ *Final hisaab* — panch officer {approver} ne manzoor kiya.\nDono taraf se maana hua hisaab: *{agreed}*.\n{extra}Isi hisaab se payment ya credit kar dijiye. Koi sawaal ho to isi number par likhiye.",
    "hindi": "✅ *अंतिम हिसाब* — पंच अधिकारी {approver} ने मंज़ूर किया।\nदोनों तरफ़ से माना हुआ हिसाब: *{agreed}*।\n{extra}इसी हिसाब से भुगतान या क्रेडिट कर दीजिए। कोई सवाल हो तो इसी नंबर पर लिखिए।",
    "gujarati": "✅ *અંતિમ હિસાબ* — પંચ અધિકારી {approver} એ મંજૂર કર્યો.\nબંને પક્ષે માનેલો હિસાબ: *{agreed}*.\n{extra}આ જ હિસાબ પ્રમાણે ચુકવણી અથવા ક્રેડિટ કરશો. કોઈ પ્રશ્ન હોય તો આ જ નંબર પર લખો.",
    "english": "✅ *Final account* — approved by panel officer {approver}.\nAmount agreed by both sides: *{agreed}*.\n{extra}Please pay or credit as per this account. Reply here with any question.",
}
FINAL_HELD = {
    "hinglish": "Rule ke tahat roka gaya: {held} (saboot aane par dobara dekha jayega).\n",
    "hindi": "नियम के तहत रोका गया: {held} (सबूत आने पर दोबारा देखा जाएगा)।\n",
    "gujarati": "નિયમ હેઠળ રોકાયેલ: {held} (પુરાવો આવે ત્યારે ફરી જોવાશે).\n",
    "english": "Held under a rule: {held} (will be reviewed when proof arrives).\n",
}
FINAL_OPEN = {
    "hinglish": "Bina jawab ya vivaad mein: {open} (panch panel dekhega).\n",
    "hindi": "बिना जवाब या विवाद में: {open} (पंच पैनल देखेगा)।\n",
    "gujarati": "જવાબ વગર અથવા વિવાદમાં: {open} (પંચ પેનલ જોશે).\n",
    "english": "Unanswered or still disputed: {open} (the panel will look at it).\n",
}


def final_settlement_text(ledger: dict[str, int], language: str, approver: str) -> str:
    """The message parties receive after approval: built from the ledger only, no model."""
    lang = language if language in FINAL else "hinglish"
    extra = ""
    if ledger.get("held_by_rule"):
        extra += FINAL_HELD[lang].format(held=rupees(ledger["held_by_rule"]))
    open_amt = (ledger.get("in_dispute") or 0) + (ledger.get("unanswered") or 0)
    if open_amt:
        extra += FINAL_OPEN[lang].format(open=rupees(open_amt))
    return FINAL[lang].format(approver=approver, agreed=rupees(ledger["agreed"]), extra=extra)


_YES = re.compile(r"^\s*(haan|ha+n?|han ji|yes|y|sahi|sahi hai|ji|ji haan|theek|ok|okay|हाँ|हां|जी|सही|હા|હાં|સાચું|બરાબર)\b", re.I)
_NO = re.compile(r"^\s*(na|nahi|nahin|no|n|galat|ना|नहीं|गलत|ના|નહીં|ખોટું)\b", re.I)
_NUM = re.compile(r"(?:₹\s*)?\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[str]:
    return [m.group(0) for m in _NUM.finditer(text) if len(re.sub(r"\D", "", m.group(0))) >= 2]


# ── transports ─────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Incoming:
    id: str
    ts: float
    text: str = ""
    audio_path: str | None = None
    from_voice: bool = False
    media_path: str | None = None      # a file the party sent (chat export zip, bill photo, PDF, CSV)
    filename: str | None = None


class Transport(Protocol):
    name: str

    def send_text(self, to: str, text: str) -> str: ...
    def send_voice(self, to: str, path: Path) -> str: ...
    def poll(self, frm: str, after_ts: float) -> list[Incoming]: ...


class SimTransport:
    """In-memory WhatsApp: the UI (or a test) plays the parties."""

    name = "sim"

    def __init__(self) -> None:
        self.outbox: list[dict[str, Any]] = []
        self.inbox: dict[str, list[Incoming]] = {}
        self._n = 0
        self._lock = threading.Lock()

    def send_text(self, to: str, text: str) -> str:
        with self._lock:
            self._n += 1
            self.outbox.append({"id": f"out{self._n}", "to": to, "text": text, "ts": time.time()})
            return f"out{self._n}"

    def send_voice(self, to: str, path: Path) -> str:
        with self._lock:
            self._n += 1
            self.outbox.append({"id": f"out{self._n}", "to": to, "voice": str(path), "ts": time.time()})
            return f"out{self._n}"

    def send_image(self, to: str, path: Path, caption: str = "") -> str:
        with self._lock:
            self._n += 1
            self.outbox.append({"id": f"out{self._n}", "to": to, "image": str(path), "text": caption, "ts": time.time()})
            return f"out{self._n}"

    def senders(self, after_ts: float) -> list[str]:
        with self._lock:
            return [a for a, msgs in self.inbox.items() if any(m.ts > after_ts for m in msgs)]

    def deliver(self, frm: str, text: str = "", *, audio_path: str | None = None, from_voice: bool = False,
                media_path: str | None = None, filename: str | None = None) -> Incoming:
        with self._lock:
            self._n += 1
            msg = Incoming(id=f"in{self._n}", ts=time.time(), text=text, audio_path=audio_path, from_voice=from_voice or bool(audio_path),
                           media_path=media_path, filename=filename)
            self.inbox.setdefault(frm, []).append(msg)
            return msg

    def poll(self, frm: str, after_ts: float) -> list[Incoming]:
        with self._lock:
            return [m for m in self.inbox.get(frm, []) if m.ts > after_ts]


class BridgeTransport:
    """Real WhatsApp through the local whatsapp-bridge (HTTP send + SQLite message store)."""

    name = "whatsapp"

    def __init__(self, api_url: str, db_path: Path) -> None:
        self.api_url = api_url.rstrip("/")
        self.db_path = db_path

    def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(f"{self.api_url}/{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())

    def send_text(self, to: str, text: str) -> str:
        r = self._post("send", {"recipient": to, "message": text})
        if not r.get("success"):
            raise RuntimeError(r.get("message") or "bridge send failed")
        return str(r.get("message", "sent"))

    def send_voice(self, to: str, path: Path) -> str:
        r = self._post("send", {"recipient": to, "media_path": str(path)})
        if not r.get("success"):
            raise RuntimeError(r.get("message") or "bridge voice send failed")
        return str(r.get("message", "sent"))

    def send_image(self, to: str, path: Path, caption: str = "") -> str:
        body: dict[str, Any] = {"recipient": to, "media_path": str(path)}
        if caption:
            body["message"] = caption
        r = self._post("send", body)
        if not r.get("success"):
            raise RuntimeError(r.get("message") or "bridge image send failed")
        return str(r.get("message", "sent"))

    def _rows(self, sql: str, args: tuple) -> list[sqlite3.Row]:
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(sql, args).fetchall()
        finally:
            conn.close()

    def _lid_map(self) -> dict[str, str]:
        """WhatsApp now often files a direct chat under a hidden id (`<lid>@lid`) instead of the phone number.
        whatsmeow keeps the lid -> phone map in whatsapp.db next to messages.db; without it the desk would
        ignore about half of real senders."""
        path = self.db_path.parent / "whatsapp.db"
        if not path.exists():
            return {}
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            try:
                return {str(lid): str(pn) for lid, pn in conn.execute("SELECT lid, pn FROM whatsmeow_lid_map")}
            finally:
                conn.close()
        except sqlite3.Error:
            return {}

    def senders(self, after_ts: float) -> list[str]:
        """Direct chats (not groups) with a message from the other side after `after_ts`, as phone-number jids."""
        rows = self._rows("SELECT chat_jid, MAX(timestamp) AS ts FROM messages WHERE is_from_me = 0 AND "
                          "(chat_jid LIKE '%@s.whatsapp.net' OR chat_jid LIKE '%@lid') GROUP BY chat_jid", ())
        lids = self._lid_map()
        out: list[str] = []
        for r in rows:
            if _parse_ts(r["ts"]) <= after_ts:
                continue
            jid = str(r["chat_jid"])
            if jid.endswith("@lid"):
                pn = lids.get(jid.split("@")[0])
                if not pn:
                    continue  # no phone number known: it can't be on the allow-list, so stay silent
                jid = pn + "@s.whatsapp.net"
            if jid not in out:
                out.append(jid)
        return out

    def poll(self, frm: str, after_ts: float) -> list[Incoming]:
        digits = re.sub(r"\D", "", frm.split("@")[0])
        jids = [digits + "@s.whatsapp.net"] + [lid + "@lid" for lid, pn in self._lid_map().items() if pn == digits]
        marks = ",".join("?" * len(jids))
        try:
            rows = self._rows(f"SELECT id, chat_jid, timestamp, content, media_type, filename FROM messages WHERE chat_jid IN ({marks}) AND is_from_me = 0 ORDER BY timestamp", tuple(jids))
        except sqlite3.OperationalError:  # older bridge schema without `filename`
            rows = self._rows(f"SELECT id, chat_jid, timestamp, content, media_type, NULL AS filename FROM messages WHERE chat_jid IN ({marks}) AND is_from_me = 0 ORDER BY timestamp", tuple(jids))
        out: list[Incoming] = []
        for r in rows:
            ts = _parse_ts(r["timestamp"])
            if ts <= after_ts:
                continue
            msg = Incoming(id=r["id"], ts=ts, text=(r["content"] or "").strip())
            mt = r["media_type"] or ""
            if mt in ("audio", "image", "document", "video"):
                try:
                    dl = self._post("download", {"message_id": r["id"], "chat_jid": r["chat_jid"]})
                except Exception:  # noqa: BLE001 - bridge answers 500 when media expired; keep the text
                    dl = {}
                if dl.get("success") and dl.get("path"):
                    if mt == "audio":
                        msg.audio_path, msg.from_voice = dl["path"], True
                    else:
                        msg.media_path, msg.filename = dl["path"], r["filename"] or Path(dl["path"]).name
            out.append(msg)
        return out


def _parse_ts(raw: Any) -> float:
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(raw)).timestamp()
    except ValueError:
        return 0.0


# ── the run ────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Contact:
    party: str          # seller | buyer
    name: str
    address: str        # phone number or WhatsApp JID
    language: str = "hinglish"


@dataclass
class FollowUpRun:
    case_id: str
    desk_name: str
    contacts: dict[str, Contact]
    transport: Any
    get_state: Callable[[], AgentState]
    apply_reply: Callable[[str, str, str], AgentState]      # (action_id, party, text) -> new state
    transcribe: Callable[[str], str] | None = None
    voice_out: Callable[[str, str], Path | None] | None = None  # (text, language) -> .opus path
    translate: Callable[[str], str | None] | None = None         # display-only English gloss
    reminder_after_s: float = 60.0
    max_reminders: int = 2
    events: list[dict[str, Any]] = field(default_factory=list)
    status: str = "running"   # running | awaiting_approval | settled | escalated | stalled | stopped
    _sent_keys: set[str] = field(default_factory=set)
    _intro_sent: set[str] = field(default_factory=set)
    _pending: dict[str, Any] | None = None        # {action_id, party, sent_at, reminders, line_id}
    _confirm: dict[str, Any] | None = None        # voice transcript awaiting text confirmation
    _last_seen: dict[str, float] = field(default_factory=dict)
    _silent: set[str] = field(default_factory=set)
    _settlement_sent: bool = False
    _approver: str | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- helpers --------------------------------------------------------------------------------
    def _ledger(self) -> dict[str, int]:
        h = self.get_state().compiled.hisaab
        return {"claimed": h.claimed, "agreed": h.agreed, "in_dispute": h.in_dispute, "held_by_rule": h.held_by_rule, "unanswered": h.unanswered}

    def _log(self, kind: str, *, party: str | None = None, direction: str = "system", text: str = "", **extra: Any) -> None:
        self.events.append({"ts": time.time(), "kind": kind, "party": party, "direction": direction, "text": text, "ledger": self._ledger(), **extra})

    def _send(self, party: str, text: str, *, kind: str, action: OutgoingAction | None = None, voice: bool = False, gloss: str | None = None) -> None:
        c = self.contacts[party]
        self.transport.send_text(c.address, text)
        if gloss is None and c.language != "english" and self.translate:
            gloss = self._safe_translate(text)
        self._log(kind, party=party, direction="out", text=text, action_id=action.id if action else None,
                  gloss=gloss if c.language != "english" else None, language=c.language)
        if voice and self.voice_out:
            try:
                path = self.voice_out(text, c.language)
                if path:
                    self.transport.send_voice(c.address, path)
                    self._log("voice_note_sent", party=party, direction="out", text="🎤 voice note of the message above", audio=str(path))
            except Exception as exc:  # a voice failure never blocks the text
                self._log("voice_note_failed", party=party, text=str(exc)[:200])

    def _safe_translate(self, text: str) -> str | None:
        try:
            return self.translate(text) if self.translate else None
        except Exception:
            return None

    def _intro(self, party: str) -> None:
        if party in self._intro_sent:
            return
        c = self.contacts[party]
        other = self.contacts["buyer" if party == "seller" else "seller"].name
        tmpl = INTRO.get(c.language, INTRO["hinglish"])
        self._send(party, tmpl.format(name=c.name, desk=self.desk_name, other=other), kind="intro",
                   gloss=INTRO["english"].format(name=c.name, desk=self.desk_name, other=other))
        self._intro_sent.add(party)

    def _turn(self) -> int:
        return len(self.get_state().reply_log)

    # -- main loop ------------------------------------------------------------------------------
    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            if self.status in ("settled", "stopped", "escalated"):
                return
            state = self.get_state()
            if state.escalated:
                self._escalate(state)
                return
            if self._pending:
                self._check_reply(now)
                return
            if self.status == "awaiting_approval":
                self._maybe_send_settlement()
                return
            self._send_next(state, now)

    def _escalate(self, state: AgentState) -> None:
        self.status = "escalated"
        self._log("escalated", text=f"Sent to the panch panel, no automatic settlement: {state.escalation_reason}")

    def _send_next(self, state: AgentState, now: float) -> None:
        turn = self._turn()
        # rule-hold notices are information: send once, don't wait
        for a in state.actions:
            if a.kind == "rule_hold_notice" and a.recipient in self.contacts and a.status == "ready_to_send":
                key = f"hold:{a.line_id}:{a.recipient}"
                if key not in self._sent_keys and a.recipient not in self._silent:
                    self._intro(a.recipient)
                    self._send(a.recipient, a.message, kind="rule_hold_notice", action=a)
                    self._sent_keys.add(key)
        for a in state.actions:
            if a.kind != "question" or a.recipient not in self.contacts or a.recipient in self._silent:
                continue
            if a.status == "blocked" or not (a.guard and a.guard.passed):
                key = f"blocked:{a.line_id}:{turn}"
                if key not in self._sent_keys:
                    self._sent_keys.add(key)
                    self._log("blocked_by_guard", party=a.recipient, text=a.message, reasons=(a.guard.reasons if a.guard else []))
                continue
            key = f"q:{a.line_id}:{a.recipient}:{turn}"
            if key in self._sent_keys:
                continue
            self._intro(a.recipient)
            self._send(a.recipient, a.message, kind="question", action=a, voice=True)
            self._sent_keys.add(key)
            self._pending = {"action_id": a.id, "party": a.recipient, "line_id": a.line_id, "sent_at": now, "reminders": 0}
            self._last_seen.setdefault(a.recipient, now - 1e-6)
            return
        # nothing left to ask
        settle = next((a for a in state.actions if a.kind == "settlement_draft"), None)
        if settle is None:
            led = self._ledger()
            self.status = "stalled" if (led["in_dispute"] or led["unanswered"]) else "settled"
            self._log("no_settlement_draft", text="Nothing left to ask and no settlement draft; case goes to the officer as is.")
            return
        self.status = "awaiting_approval"
        self._log("approval_requested", text=settle.message, action_id=settle.id)

    def _check_reply(self, now: float) -> None:
        p = self._pending
        assert p is not None
        party = p["party"]
        msgs = self.transport.poll(self.contacts[party].address, self._last_seen.get(party, p["sent_at"]))
        for m in msgs:
            self._last_seen[party] = max(self._last_seen.get(party, 0), m.ts)
            text = m.text
            if m.audio_path and self.transcribe:
                text = self.transcribe(m.audio_path)
            gloss = self._safe_translate(text) if text and self.contacts[party].language != "english" else None
            self._log("reply", party=party, direction="in", text=text or "(empty)", from_voice=m.from_voice, audio=m.audio_path, gloss=gloss)
            if not text:
                continue
            if self._confirm:
                self._handle_confirmation(party, text)
                if self._pending is None:
                    return
                continue
            if m.from_voice and _numbers(text):
                lang = self.contacts[party].language
                nums = ", ".join(_numbers(text))
                self._confirm = {"text": text}
                self._send(party, CONFIRM_NUMBER.get(lang, CONFIRM_NUMBER["hinglish"]).format(heard=text[:160], nums=nums), kind="confirm_voice_number",
                           gloss=CONFIRM_NUMBER["english"].format(heard=text[:160], nums=nums))
                continue
            self._apply(party, text)
            return
        if not msgs and now - p["sent_at"] >= self.reminder_after_s * (p["reminders"] + 1):
            if p["reminders"] < self.max_reminders:
                p["reminders"] += 1
                lang = self.contacts[party].language
                self._send(party, REMINDER.get(lang, REMINDER["hinglish"]), kind="reminder", gloss=REMINDER["english"])
            else:
                self._silent.add(party)
                self._log("no_reply", party=party, text=f"No reply after {self.max_reminders} reminders. Item {p['line_id']} stays unanswered and goes to the panel.")
                self._pending = None

    def _handle_confirmation(self, party: str, text: str) -> None:
        conf = self._confirm
        assert conf is not None
        lang = self.contacts[party].language
        if _YES.search(text):
            self._confirm = None
            self._log("voice_number_confirmed", party=party, text=conf["text"])
            self._apply(party, conf["text"])
        elif _NO.search(text):
            self._confirm = {"text": "", "typed": True}
            self._send(party, TYPE_IT.get(lang, TYPE_IT["hinglish"]), kind="ask_to_type", gloss=TYPE_IT["english"])
        elif conf.get("typed"):
            self._confirm = None
            self._apply(party, text)
        else:  # a fresh typed answer replaces the voice one
            self._confirm = None
            self._apply(party, text)

    def _apply(self, party: str, text: str) -> None:
        p = self._pending
        assert p is not None
        before = self._ledger()
        self.apply_reply(p["action_id"], party, text)
        after = self._ledger()
        state = self.get_state()
        effect = state.reply_log[-1].get("effect") if state.reply_log else ""
        self._log("recomputed", party=party, text=str(effect or "no ledger change"), before=before)
        self._pending = None

    def approve_settlement(self, approver: str, approve: Callable[[str, str], Any]) -> None:
        with self._lock:
            if self.status != "awaiting_approval":
                raise ValueError(f"Nothing awaiting approval (status={self.status})")
            state = self.get_state()
            settle = next((a for a in state.actions if a.kind == "settlement_draft"), None)
            if settle is None:
                raise ValueError("No settlement draft")
            approve(settle.id, approver)
            self._approver = approver
            self._log("approved", text=f"Approved by {approver}", action_id=settle.id)
            self._maybe_send_settlement()

    def _maybe_send_settlement(self) -> None:
        state = self.get_state()
        settle = next((a for a in state.actions if a.kind == "settlement_draft"), None)
        if not settle or not settle.approved_by or self._settlement_sent:
            return
        if not (settle.guard and settle.guard.passed):
            self._log("blocked_by_guard", text=settle.message)
            return
        from .guard import check_outgoing_message

        led = self._ledger()
        nums = {v for v in led.values() if v}
        nums.add(sum(v for k, v in led.items() if k in ("in_dispute", "unanswered")))
        for party, c in self.contacts.items():
            text = final_settlement_text(led, c.language, self._approver or settle.approved_by or "")
            g = check_outgoing_message(text, kind="settlement_draft", allowed_numbers=nums, use_sie_guard=False)
            if not g.passed:
                self._log("blocked_by_guard", party=party, text=text, reasons=g.reasons)
                continue
            self._send(party, text, kind="settlement", action=settle,
                       gloss=final_settlement_text(led, "english", self._approver or settle.approved_by or ""))
        self._settlement_sent = True
        self.status = "settled"

    def stop(self) -> None:
        with self._lock:
            self.status = "stopped"
            self._log("stopped", text="Stopped by the case officer.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "status": self.status,
            "transport": self.transport.name,
            "contacts": {k: {"name": v.name, "language": v.language, "address": _mask(v.address)} for k, v in self.contacts.items()},
            "pending": ({k: v for k, v in self._pending.items() if not k.startswith("_")} if self._pending else None),
            "awaiting_voice_confirmation": bool(self._confirm),
            "silent": sorted(self._silent),
            "events": self.events,
            "ledger": self._ledger(),
            "reminder_after_s": self.reminder_after_s,
        }


def _mask(addr: str) -> str:
    digits = re.sub(r"\D", "", addr.split("@")[0])
    return f"…{digits[-4:]}" if len(digits) >= 4 else "sim"


def rupees(n: int) -> str:
    return f"₹{inr(n)}"
