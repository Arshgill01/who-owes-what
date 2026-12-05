"""Zero-dependency HTTP server for the Who Owes What trade-association case desk.

Serves:
  GET  /                         Case-desk web UI
  GET  /api/cases                All 5 Track 1 cases (C1–C5) + 2 real court decrees
  GET  /api/cases/<id>           Full AgentState + evidence index + media links + SIE telemetry
  GET  /api/real-cases/<stem>    Live ledger calculation vs Delhi Commercial Court decree
  POST /api/cases/<id>/reply     Apply a simulated/real party reply and recompute ledger live
  POST /api/cases/<id>/approve   Explicit human approval for a settlement draft
  POST /api/cases/<id>/reset     Reset session state for repeatable demos
  POST /api/cases/<id>/rerank    Live SIE Qwen3-Reranker-0.6B semantic search over case evidence
  POST /api/cases/<id>/anonymize Live SIE superlinked/pii-redact on panel brief
  POST /api/guard-test           Live dual-guardrail red-team tester (grounding + Qwen3Guard)
  POST /api/upload               Run custom pasted WhatsApp export + bank CSV live
  GET  /api/media/<id>/<path>    Watermarked document images (.jpg) & voice notes (.opus)

Run: uv run python -m who_owes_what.web.server --port 8000
"""
from __future__ import annotations

import csv
import io
import json
import mimetypes
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

from ..agent import (
    DRAFT_MODEL,
    GUARD_MODEL,
    PII_MODEL,
    RERANK_MODEL,
    AgentState,
    anonymize_brief,
    apply_negotiation_turn,
    apply_reply,
    approve_action,
    bridge_status,
    check_outgoing_message,
    fetch_latest_reply,
    list_recent_chats,
    render_settlement_packet,
    retrieve_relevant_evidence,
    run_agent,
    send_action_via_whatsapp,
)
from ..evals import run_offline_benchmarks
from ..ingest.normalize import amount as parse_amount
from ..ingest.whatsapp import load_export, parse_text
from ..ledger import compile_evidence, compute, load_case, load_evidence

ROOT = Path(__file__).resolve().parents[3]
CASES_DIR = ROOT / "data" / "cases"
REAL_CASES_DIR = ROOT / "data" / "real" / "cases"
STATIC_DIR = Path(__file__).resolve().parent / "static"

CASE_META: dict[str, dict[str, Any]] = {
    "c1_seasonal_return": {
        "code": "C1",
        "title": "Seasonal Return & Rate Dispute",
        "parties": "Kesar Fabrics (Surat) vs Gupta Vastra Bhandar (Lucknow)",
        "tag": "Hero · Voice Contradiction + Messy Ref",
        "languages": ["Hinglish", "Hindi"],
        "formats": ["WhatsApp", "Voice (.opus)", "Bill/Bilty/E-Way/Pay JPG", "Bank CSV", "Hindi Statement"],
        "default_reply": {
            "sender_party": "seller",
            "text": "Theek hai bhai, voice note sun liya. 48 piece chunri return accept kar lete hain, 36,288 kam kar do.",
            "label": "Seller accepts return after hearing own voice note",
        },
        "default_queries": [
            "Did the seller consent to returning goods if not liked?",
            "What rate was agreed for Bandhej saree 850 or 900?",
        ],
    },
    "c2_unsigned_bilties": {
        "code": "C2",
        "title": "Unsigned Bilties Held by Court Rule",
        "parties": "Navkar Sarees (Surat) vs Mahajan Emporium (Jaipur)",
        "tag": "Rule Hold · Court E1/E2/E6 + Phone Photo",
        "languages": ["Hinglish", "Hindi"],
        "formats": ["WhatsApp", "Phone-Photo Bill", "Unsigned Bilties", "Credit Note"],
        "default_queries": ["Did buyer deny receiving goods after July?"],
    },
    "c3_silent_buyer_gujarati": {
        "code": "C3",
        "title": "Silent Buyer — Gujarati Ask & Hold",
        "parties": "Patel Silk Mills (Surat) vs Patidar Vastra (Ahmedabad)",
        "tag": "Ask Don't Guess · Gujarati Voice + Text",
        "languages": ["Gujarati"],
        "formats": ["WhatsApp (Gujarati)", "Voice (.opus)", "Invoices", "Signed Bilty", "E-Way Bill"],
        "default_reply": {
            "sender_party": "buyer",
            "text": "Ha bhai, bill PSM/2526/0201 no maal mali gayo che, amount accept karu chu.",
            "label": "Silent buyer replies confirming first invoice",
        },
        "default_queries": ["How much total balance is unpaid across the three bills?"],
    },
    "c4_messy_bank_match": {
        "code": "C4",
        "title": "Messy Payment vs Bank Statement",
        "parties": "Shreeji Textiles (Surat) vs Agarwal Cloth House (Kanpur)",
        "tag": "Messy Bank Match · Confidence + UTR Loop",
        "languages": ["Hinglish"],
        "formats": ["WhatsApp", "Phone-Photo Bill", "Signed Bilty", "E-Way Bill", "Bank CSV"],
        "default_reply": {
            "sender_party": "buyer",
            "text": "UTR HDFCR52026050499887766 hai, Sharma Enterprises hamari hi doosri firm hai",
            "label": "Buyer supplies UTR matching proprietor's other firm",
        },
        "default_queries": ["Which payment did the buyer claim and on what date?"],
    },
    "c5_broker_default_escalate": {
        "code": "C5",
        "title": "Broker-Introduced Default (>6 Months)",
        "parties": "Riddhi Sarees (Surat) vs Verma Creations (Delhi) via Mahesh Dalal",
        "tag": "SMA Blacklist Escalation · No Auto-Settle",
        "languages": ["Hinglish"],
        "formats": ["WhatsApp", "Invoices", "Signed Bilties", "E-Way Bill"],
        "default_queries": ["What payment guarantee did the broker make?"],
    },
}


class CaseStore:
    """In-memory case desk state backed by `data/cases/` and cached SIE outputs."""

    def __init__(self, *, use_sie: bool = True) -> None:
        self.use_sie = use_sie
        self._lock = threading.Lock()
        self._states: dict[str, AgentState] = {}
        self._records: dict[str, list[dict[str, Any]]] = {}
        self._media_map: dict[str, dict[str, str]] = {}
        self._custom_meta: dict[str, dict[str, Any]] = {}

    def _build_media_map(self, case_id: str) -> dict[str, str]:
        case_dir = CASES_DIR / case_id
        mapping: dict[str, str] = {}
        if not case_dir.exists():
            return mapping
        for party in ("seller", "buyer"):
            root = case_dir / party
            if not root.exists():
                continue
            for chat_txt in sorted(root.rglob("WhatsApp Chat*.txt")):
                msgs, media = load_export(chat_txt.parent)
                if not media:
                    continue
                for m in msgs:
                    if m.attachment and (media / m.attachment).exists():
                        rel = (media / m.attachment).relative_to(case_dir).as_posix()
                        url = f"/api/media/{case_id}/{quote(rel, safe='/')}"
                        if m.kind in ("image", "document"):
                            mapping[f"{m.id}/doc"] = url
                        mapping[m.id] = url
        return mapping

    def _load_case(self, case_id: str, *, force_reset: bool = False) -> tuple[AgentState, list[dict[str, Any]]]:
        with self._lock:
            if not force_reset and case_id in self._states:
                return self._states[case_id], self._records[case_id]
            case_dir = CASES_DIR / case_id
            ev_path = case_dir / "evidence.jsonl"
            if not ev_path.exists():
                raise FileNotFoundError(f"Case not found: {case_id}")
            records = load_evidence(ev_path)
            try:
                state = run_agent(case_id, records, use_sie_draft=self.use_sie, use_sie_guard=self.use_sie)
            except Exception:
                state = run_agent(case_id, records, use_sie_draft=False, use_sie_guard=False)
            self._records[case_id] = records
            self._states[case_id] = state
            self._media_map[case_id] = self._build_media_map(case_id)
            return state, records

    def list_cases(self) -> dict[str, Any]:
        cases = []
        for cid, meta in list(CASE_META.items()) + list(self._custom_meta.items()):
            try:
                st, _ = self._load_case(cid)
            except FileNotFoundError:
                continue
            h = st.compiled.hisaab
            cases.append({
                "id": cid,
                **meta,
                "escalated": st.escalated,
                "hisaab": {
                    "claimed": h.claimed,
                    "agreed": h.agreed,
                    "in_dispute": h.in_dispute,
                    "held_by_rule": h.held_by_rule,
                    "unanswered": h.unanswered,
                },
                "open_actions": len(st.actions),
            })

        real_cases = []
        for p in sorted(REAL_CASES_DIR.glob("*.json")):
            raw = load_case(p)
            h = compute(raw["lines"])
            real_cases.append({
                "id": p.stem,
                "title": raw.get("case") or p.stem.replace("_", " ").title(),
                "citation": raw.get("citation", ""),
                "source_url": raw.get("source", ""),
                "court_decree_principal": raw["expected"]["court_decree_principal"],
                "hisaab": {
                    "claimed": h.claimed,
                    "agreed": h.agreed,
                    "in_dispute": h.in_dispute,
                    "held_by_rule": h.held_by_rule,
                    "unanswered": h.unanswered,
                },
                "exact_match": (h.claimed - h.held_by_rule - h.in_dispute) == raw["expected"]["court_decree_principal"],
            })
        return {"cases": cases, "real_cases": real_cases}

    def get_case_payload(self, case_id: str) -> dict[str, Any]:
        state, records = self._load_case(case_id)
        meta = CASE_META.get(case_id) or self._custom_meta.get(case_id) or {"code": "CUSTOM", "title": case_id}
        media_map = self._media_map.get(case_id, {})

        evidence_by_id: dict[str, dict[str, Any]] = {}
        models_used: set[str] = set()
        for r in records:
            item = dict(r)
            if r["id"] in media_map:
                item["media_url"] = media_map[r["id"]]
            evidence_by_id[r["id"]] = item
            for m in r.get("model") or []:
                models_used.add(m)
        if any(a.guard and a.guard.sie_verdict for a in state.actions):
            models_used.add(GUARD_MODEL)
            models_used.add(DRAFT_MODEL)

        answer_key = None
        ak_path = CASES_DIR / case_id / "answer_key.json"
        if ak_path.exists():
            answer_key = json.loads(ak_path.read_text(encoding="utf-8"))

        return {
            "id": case_id,
            "meta": meta,
            "state": state.to_dict(),
            "evidence": evidence_by_id,
            "evidence_list": [evidence_by_id[r["id"]] for r in records],
            "answer_key": answer_key,
            "telemetry": {
                "models_used": sorted(models_used),
                "vm_models": ["fastino/gliner2-large-v1", RERANK_MODEL, PII_MODEL],
                "serverless_models": ["zai-org/GLM-OCR", "openai/whisper-large-v3-turbo", DRAFT_MODEL, GUARD_MODEL],
            },
        }

    def get_real_case(self, stem: str) -> dict[str, Any]:
        p = REAL_CASES_DIR / f"{stem}.json"
        if not p.exists():
            raise FileNotFoundError(f"Real court case not found: {stem}")
        raw = load_case(p)
        h = compute(raw["lines"])
        return {
            "id": stem,
            "title": raw.get("case") or stem,
            "citation": raw.get("citation", ""),
            "source_url": raw.get("source", ""),
            "notes": raw.get("notes", ""),
            "expected": raw["expected"],
            "hisaab": {
                "claimed": h.claimed,
                "agreed": h.agreed,
                "in_dispute": h.in_dispute,
                "held_by_rule": h.held_by_rule,
                "unanswered": h.unanswered,
                "items": [
                    {
                        "id": it.id,
                        "seller_net": it.seller_net,
                        "buyer_net": it.buyer_net,
                        "agreed": it.agreed,
                        "open": it.open,
                        "status": it.status.value,
                        "reasons": it.reasons,
                        "proof": sorted(p.value for l in it.lines for p in l.proof),
                    }
                    for it in h.items
                ],
            },
        }

    def submit_reply(self, case_id: str, *, action_id: str, sender_party: str, reply_text: str) -> dict[str, Any]:
        state, records = self._load_case(case_id)
        reply_id = f"r{len(state.reply_log) + 1:04d}"
        try:
            updated = apply_negotiation_turn(
                state,
                action_id=action_id,
                sender_party=sender_party,
                reply_text=reply_text,
                reply_id=reply_id,
                records=records,
                use_sie_draft=self.use_sie,
                use_sie_guard=self.use_sie,
            )
        except Exception:
            updated = apply_negotiation_turn(
                state,
                action_id=action_id,
                sender_party=sender_party,
                reply_text=reply_text,
                reply_id=reply_id,
                records=records,
                use_sie_draft=False,
                use_sie_guard=False,
            )
        with self._lock:
            self._states[case_id] = updated
        return self.get_case_payload(case_id)

    def approve(self, case_id: str, *, action_id: str, approver: str) -> dict[str, Any]:
        state, _ = self._load_case(case_id)
        approve_action(state, action_id, approver=approver.strip() or "Panch Panel Officer")
        return self.get_case_payload(case_id)

    def reset(self, case_id: str) -> dict[str, Any]:
        self._load_case(case_id, force_reset=True)
        return self.get_case_payload(case_id)

    def rerank(self, case_id: str, query: str) -> dict[str, Any]:
        _, records = self._load_case(case_id)
        try:
            hits = retrieve_relevant_evidence(query, records, top_k=4)
            return {
                "model": RERANK_MODEL,
                "source": "sie_vm",
                "query": query,
                "results": [
                    {"source_id": h.source_id, "kind": h.kind, "sender": h.sender, "text": h.text, "score": h.score}
                    for h in hits
                ],
            }
        except Exception as e:
            # Deterministic token-overlap fallback if VM tunnel is offline
            q_toks = set(re.findall(r"[a-zA-Z0-9]{3,}", query.lower()))
            scored = []
            for r in records:
                if r.get("kind") in ("message", "voice", "statement") and r.get("text"):
                    r_toks = set(re.findall(r"[a-zA-Z0-9]{3,}", r["text"].lower()))
                    sc = round(len(q_toks & r_toks) / max(len(q_toks), 1), 4)
                    scored.append({"source_id": r["id"], "kind": r["kind"], "sender": r.get("sender"), "text": r["text"], "score": sc})
            scored.sort(key=lambda x: x["score"], reverse=True)
            return {"model": "fallback_lexical", "source": f"offline ({e})", "query": query, "results": scored[:4]}

    def anonymize_case_brief(self, case_id: str) -> dict[str, Any]:
        state, _ = self._load_case(case_id)
        meta = CASE_META.get(case_id) or self._custom_meta.get(case_id) or {}
        h = state.compiled.hisaab
        raw_brief = (
            f"Panch Panel Brief — {meta.get('parties', case_id)}. "
            f"Claimed ₹{h.claimed:,}, Agreed ₹{h.agreed:,}, In Dispute ₹{h.in_dispute:,}, "
            f"Held by Rule ₹{h.held_by_rule:,}, Unanswered ₹{h.unanswered:,}. "
            f"Open actions: " + " | ".join(f"{a.id} ({a.recipient}): {a.message}" for a in state.actions)
        )
        try:
            res = anonymize_brief(raw_brief)
            return {"model": PII_MODEL, "source": "sie_vm", "original": raw_brief, **res}
        except Exception as e:
            # Deterministic regex redaction fallback
            redacted = re.sub(r"\b[A-Z]{4}[A-Z0-9]{10,22}\b", "[UTR]", raw_brief)
            redacted = re.sub(r"\b\d{10}\b", "[PHONE]", redacted)
            return {"model": "fallback_regex", "source": f"offline ({e})", "original": raw_brief, "redacted": redacted, "entities": []}

    def get_eval_results(self) -> dict[str, Any]:
        eval_path = ROOT / "data" / "eval_results.json"
        if eval_path.exists():
            return json.loads(eval_path.read_text(encoding="utf-8"))
        return run_offline_benchmarks()

    def get_arena_results(self) -> dict[str, Any]:
        arena_path = ROOT / "data" / "arena_results.json"
        if arena_path.exists():
            return json.loads(arena_path.read_text(encoding="utf-8"))
        return {"error": "Run uv run python -m who_owes_what.evals.arena to generate arena results."}

    def render_packet_html(self, case_id: str, *, anonymize: bool = False) -> str:
        state, records = self._load_case(case_id)
        meta = CASE_META.get(case_id) or self._custom_meta.get(case_id) or {"title": case_id}
        return render_settlement_packet(state, records, meta=meta, anonymize=anonymize)

    def send_whatsapp_action(self, case_id: str, *, action_id: str, recipient: str) -> dict[str, Any]:
        state, _ = self._load_case(case_id)
        act = next((a for a in state.actions if a.id == action_id), None)
        if act is None:
            raise KeyError(f"Unknown action: {action_id}")
        res = send_action_via_whatsapp(act, recipient)
        return {"whatsapp": res, "case": self.get_case_payload(case_id)}

    def poll_whatsapp_reply(
        self,
        case_id: str,
        *,
        action_id: str,
        chat_jid: str,
        sender_party: str,
        after_timestamp: str | None = None,
    ) -> dict[str, Any]:
        msg = fetch_latest_reply(chat_jid, after_timestamp=after_timestamp, transcribe_voice=True)
        if not msg or not msg.get("text"):
            return {"found": False, "message": None, "case": self.get_case_payload(case_id)}
        updated = self.submit_reply(
            case_id,
            action_id=action_id,
            sender_party=sender_party,
            reply_text=msg["text"],
        )
        return {"found": True, "message": msg, "case": updated}

    def create_custom_case(
        self,
        *,
        title: str,
        seller_name: str,
        buyer_name: str,
        chat_text: str,
        bank_csv: str,
        invoices: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Parse uploaded/pasted WhatsApp chat + bank CSV + invoices live into a playable case."""
        records: list[dict[str, Any]] = []
        for idx, inv in enumerate(invoices, start=1):
            qty = int(inv.get("qty") or 100)
            rate = int(inv.get("rate") or 500)
            taxable = qty * rate
            tax = taxable * 5 // 100
            total = int(inv.get("total") or (taxable + tax))
            inv_id = str(inv.get("id") or f"INV/{idx:03d}")
            records.append({
                "id": f"u{idx:03d}/doc",
                "party": "seller",
                "kind": "document",
                "timestamp": inv.get("date") or "2026-05-01T10:00:00",
                "sender": seller_name,
                "text": f"TAX INVOICE {inv_id} {inv.get('goods', 'Sarees')} Qty {qty} Rate {rate} Total {total}",
                "doc_type": "invoice",
                "fields": {
                    "invoice_number": inv_id,
                    "invoice_date": inv.get("date") or "01-05-2026",
                    "seller": seller_name,
                    "buyer": buyer_name,
                    "goods": inv.get("goods", "Sarees"),
                },
                "values": {"quantity": qty, "rate": rate, "taxable_value": taxable, "tax": tax, "total_amount": total},
                "flags": [],
                "model": ["deterministic/custom"],
            })
            if inv.get("proof") == "bilty_signed":
                records.append({
                    "id": f"u{idx:03d}b/doc",
                    "party": "seller",
                    "kind": "document",
                    "timestamp": inv.get("date") or "2026-05-01T10:02:00",
                    "sender": seller_name,
                    "text": f"LORRY RECEIPT {inv_id} RECEIVED IN GOOD CONDITION",
                    "doc_type": "bilty",
                    "fields": {"lr_number": f"LR-{idx}", "consignor": seller_name, "consignee": buyer_name, "invoice_reference": inv_id},
                    "values": {"consignee_signed": True},
                    "flags": [],
                    "model": ["deterministic/custom"],
                })
            elif inv.get("proof") == "bilty_unsigned":
                records.append({
                    "id": f"u{idx:03d}b/doc",
                    "party": "seller",
                    "kind": "document",
                    "timestamp": inv.get("date") or "2026-05-01T10:02:00",
                    "sender": seller_name,
                    "text": f"LORRY RECEIPT {inv_id} (not signed)",
                    "doc_type": "bilty",
                    "fields": {"lr_number": f"LR-{idx}", "consignor": seller_name, "consignee": buyer_name, "invoice_reference": inv_id},
                    "values": {"consignee_signed": False},
                    "flags": [],
                    "model": ["deterministic/custom"],
                })

        if chat_text.strip():
            for m in parse_text(chat_text):
                if m.kind in ("system", "deleted", "omitted"):
                    continue
                records.append({
                    "id": m.id,
                    "party": "seller",
                    "kind": "message",
                    "timestamp": m.timestamp.isoformat(),
                    "sender": m.sender,
                    "text": m.text,
                    "doc_type": None,
                    "fields": {},
                    "values": {},
                    "flags": [],
                    "model": [],
                })

        if bank_csv.strip():
            for n, row in enumerate(csv.DictReader(io.StringIO(bank_csv.strip())), start=1):
                cr = parse_amount(row.get("Deposit Amt.") or row.get("Credit") or "") or 0
                dr = parse_amount(row.get("Withdrawal Amt.") or row.get("Debit") or "") or 0
                records.append({
                    "id": f"bank:uploaded:{n}",
                    "party": "seller",
                    "kind": "bank_row",
                    "timestamp": row.get("Date"),
                    "sender": None,
                    "text": row.get("Narration") or row.get("Description") or "",
                    "doc_type": None,
                    "fields": {"ref": row.get("Chq./Ref.No.") or row.get("Ref") or ""},
                    "values": {"credit": cr, "debit": dr},
                    "flags": [],
                    "model": [],
                })

        case_id = f"custom_{len(self._custom_meta) + 1}"
        compiled = compile_evidence(records)
        state = run_agent(case_id, records, compiled=compiled, use_sie_draft=False, use_sie_guard=self.use_sie)
        with self._lock:
            self._records[case_id] = records
            self._states[case_id] = state
            self._media_map[case_id] = {}
            self._custom_meta[case_id] = {
                "code": f"U{len(self._custom_meta) + 1}",
                "title": title or "Uploaded Custom Dispute",
                "parties": f"{seller_name} vs {buyer_name}",
                "tag": "Live Custom Upload",
                "languages": ["Hinglish"],
                "formats": ["WhatsApp", "Invoices", "Bank CSV"],
            }
        return self.get_case_payload(case_id)


def _make_handler(store: CaseStore) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return  # keep console clean

        def _send_json(self, payload: Any, status: int = 200) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            try:
                if path in ("/", "/index.html"):
                    html_bytes = (STATIC_DIR / "index.html").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html_bytes)))
                    self.end_headers()
                    self.wfile.write(html_bytes)
                    return

                if path == "/api/health":
                    self._send_json({"ok": True})
                    return

                if path == "/api/evals":
                    self._send_json(store.get_eval_results())
                    return

                if path == "/api/arena":
                    self._send_json(store.get_arena_results())
                    return

                if path == "/api/whatsapp/status":
                    st = bridge_status()
                    st["recent_chats"] = list_recent_chats(limit=12) if st["db_exists"] else []
                    self._send_json(st)
                    return

                if path == "/api/cases":
                    self._send_json(store.list_cases())
                    return

                pm = re.fullmatch(r"/api/cases/([^/]+)/packet", path)
                if pm:
                    case_id = pm.group(1)
                    qs = parse_qs(parsed.query)
                    anon = (qs.get("anonymized") or ["0"])[0] in ("1", "true", "yes")
                    html_out = store.render_packet_html(case_id, anonymize=anon).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html_out)))
                    self.end_headers()
                    self.wfile.write(html_out)
                    return

                if path.startswith("/api/cases/"):
                    case_id = path.split("/", 3)[3].strip("/")
                    self._send_json(store.get_case_payload(case_id))
                    return

                if path.startswith("/api/real-cases/"):
                    stem = path.split("/", 3)[3].strip("/")
                    self._send_json(store.get_real_case(stem))
                    return

                if path.startswith("/api/media/"):
                    parts = path.split("/", 4)
                    if len(parts) < 5:
                        self._send_json({"error": "invalid media path"}, 400)
                        return
                    case_id, rel = parts[3], parts[4]
                    base = (CASES_DIR / case_id).resolve()
                    target = (base / rel).resolve()
                    if not str(target).startswith(str(base)) or not target.is_file():
                        self._send_json({"error": "media not found"}, 404)
                        return
                    mime, _ = mimetypes.guess_type(target.name)
                    if target.suffix == ".opus":
                        mime = "audio/ogg"
                    data = target.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", mime or "application/octet-stream")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return

                self._send_json({"error": "not found"}, 404)
            except FileNotFoundError as e:
                self._send_json({"error": str(e)}, 404)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            try:
                body = self._read_json()

                if path == "/api/guard-test":
                    msg = str(body.get("message") or "")
                    kind = str(body.get("kind") or "question")
                    allowed = {int(x) for x in (body.get("allowed_numbers") or [])}
                    use_sie = bool(body.get("use_sie_guard", store.use_sie))
                    try:
                        res = check_outgoing_message(msg, kind=kind, allowed_numbers=allowed, use_sie_guard=use_sie)
                    except Exception:
                        res = check_outgoing_message(msg, kind=kind, allowed_numbers=allowed, use_sie_guard=False)
                    self._send_json({
                        "passed": res.passed,
                        "reasons": res.reasons,
                        "sie_verdict": res.sie_verdict,
                        "sie_categories": res.sie_categories,
                        "ungrounded_numbers": res.ungrounded_numbers,
                    })
                    return

                if path == "/api/upload":
                    payload = store.create_custom_case(
                        title=str(body.get("title") or "Custom Case"),
                        seller_name=str(body.get("seller_name") or "Seller"),
                        buyer_name=str(body.get("buyer_name") or "Buyer"),
                        chat_text=str(body.get("chat_text") or ""),
                        bank_csv=str(body.get("bank_csv") or ""),
                        invoices=list(body.get("invoices") or []),
                    )
                    self._send_json(payload, HTTPStatus.CREATED)
                    return

                wm = re.fullmatch(r"/api/cases/([^/]+)/whatsapp/(send|poll)", path)
                if wm:
                    case_id, verb = wm.group(1), wm.group(2)
                    if verb == "send":
                        self._send_json(
                            store.send_whatsapp_action(
                                case_id,
                                action_id=str(body["action_id"]),
                                recipient=str(body["recipient"]),
                            )
                        )
                        return
                    if verb == "poll":
                        self._send_json(
                            store.poll_whatsapp_reply(
                                case_id,
                                action_id=str(body["action_id"]),
                                chat_jid=str(body["chat_jid"]),
                                sender_party=str(body.get("sender_party") or "seller"),
                                after_timestamp=body.get("after_timestamp"),
                            )
                        )
                        return

                m = re.fullmatch(r"/api/cases/([^/]+)/(reply|approve|reset|rerank|anonymize)", path)
                if m:
                    case_id, verb = m.group(1), m.group(2)
                    if verb == "reply":
                        self._send_json(
                            store.submit_reply(
                                case_id,
                                action_id=str(body["action_id"]),
                                sender_party=str(body["sender_party"]),
                                reply_text=str(body["reply_text"]),
                            )
                        )
                        return
                    if verb == "approve":
                        self._send_json(
                            store.approve(
                                case_id,
                                action_id=str(body["action_id"]),
                                approver=str(body.get("approver") or "SMA Panch Officer"),
                            )
                        )
                        return
                    if verb == "reset":
                        self._send_json(store.reset(case_id))
                        return
                    if verb == "rerank":
                        self._send_json(store.rerank(case_id, str(body.get("query") or "")))
                        return
                    if verb == "anonymize":
                        self._send_json(store.anonymize_case_brief(case_id))
                        return

                self._send_json({"error": "not found"}, 404)
            except (KeyError, ValueError) as e:
                self._send_json({"error": str(e)}, 400)
            except FileNotFoundError as e:
                self._send_json({"error": str(e)}, 404)
            except Exception as e:
                self._send_json({"error": str(e)}, 500)

    return Handler


def create_server(host: str = "127.0.0.1", port: int = 8000, *, use_sie: bool = True) -> ThreadingHTTPServer:
    store = CaseStore(use_sie=use_sie)
    return ThreadingHTTPServer((host, port), _make_handler(store))


def run_server(host: str = "127.0.0.1", port: int = 8000, *, use_sie: bool = True) -> None:
    srv = create_server(host, port, use_sie=use_sie)
    print(f"Who Owes What Case Desk running on http://{host}:{port} (use_sie={use_sie})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    run_server(args.host, args.port, use_sie=not args.offline)
