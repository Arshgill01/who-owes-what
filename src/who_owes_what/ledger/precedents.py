"""SIE Legal Precedent Retrieval (10 Real Commercial Court Decrees) & Association Memory Graph.

1. `rank_court_precedents`: Uses SIE `Qwen/Qwen3-Reranker-0.6B` (with deterministic legal-rule
   fallback when offline) to match any active dispute against our 10 real published 2025–2026
   Delhi Commercial Court judgments (`data/real/cases/*.json`), returning Indian Kanoon citations
   and exact applicable rules for both the Workbench Inspector and the printable s.65B packet.
2. `build_association_memory`: Deterministic cross-case entity graph linking firms, brokers,
   transporters, GSTINs, bank-statement alias firms, and SMA >6-month blacklist exposures across
   the trade association's docket.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ..sie import cache as sie_cache
from .engine import Proof, Status

ROOT = Path(__file__).resolve().parents[3]
REAL_CASES_DIR = ROOT / "data" / "real" / "cases"
RERANK_MODEL = "Qwen/Qwen3-Reranker-0.6B"

_GSTIN_RX = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
_TRANSPORT_RX = re.compile(
    r"(?:Transport|Roadlines|Carriers|Logistics)\s*[:\-]?\s*([A-Za-z0-9 &.\-]{4,48})",
    re.I,
)


def _load_real_judgments() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not REAL_CASES_DIR.exists():
        return out
    for p in sorted(REAL_CASES_DIR.glob("*.json")):
        raw = json.loads(p.read_text(encoding="utf-8"))
        out.append({
            "id": p.stem,
            "case": raw.get("case") or p.stem,
            "court": raw.get("court") or "",
            "source_url": raw.get("source_url") or "",
            "summary": raw.get("summary") or "",
            "decree_principal": int((raw.get("expected") or {}).get("court_decree_principal", 0)),
            "lines": raw.get("lines") or [],
        })
    return out


def _detect_case_issues(state: Any) -> tuple[str, set[str]]:
    """Summarize a case's legal issues & rule tags for precedent retrieval."""
    h = state.compiled.hisaab
    tags: set[str] = set()
    parts: list[str] = []

    for it in h.items:
        head = it.lines[0]
        if it.status is Status.HELD_BY_RULE:
            tags.add("E1_delivery_hold")
            parts.append("invoice held back for lacking delivery proof or unsigned bilty")
        if Proof.BILTY_UNSIGNED in head.proof:
            tags.add("E2_unsigned_bilty")
            parts.append("unsigned bilty lorry receipt without consignee acknowledgement")
        if Proof.EWAY_BILL_UNREJECTED in head.proof:
            tags.add("E3_eway_bill")
            parts.append("unrejected e-way bill CGST rule 138(12) deemed acceptance")
        if Proof.BUYER_GST_RETURN in head.proof:
            tags.add("E4_gstr2a")
            parts.append("buyer GSTR-2A GSTR-2B input tax credit")
        for sl in it.lines[1:]:
            if sl.kind.value == "return":
                tags.add("return_dispute")
                parts.append("returned goods or defective cloth return credit dispute")
            elif sl.kind.value == "credit_note":
                tags.add("rate_or_credit_note")
                parts.append("rate difference credit note adjustment on textile invoice")
            elif sl.kind.value == "payment":
                tags.add("partial_payment")
                parts.append("part payment RTGS bank ledger reconciliation")

    for fl in state.compiled.flags:
        if "e11" in fl.code.lower() or "interest" in fl.code.lower():
            tags.add("E11_unilateral_interest")
            parts.append("unilateral 18% or 24% pre-suit interest clause rejected under s.34 CPC")
        if fl.code.startswith("escalate"):
            tags.add("overdue_default")
            parts.append("overdue buyer default broker guarantee unpaid running account")
        if "bank" in fl.code.lower() or "utr" in fl.code.lower():
            tags.add("bank_reconciliation")
            parts.append("unmatched bank transfer RTGS UTR verification")

    if h.unanswered > 0:
        tags.add("ex_parte_silence")
        parts.append("silent buyer ex parte non-response on unpaid invoices")

    if not parts:
        parts.append("textile wholesale unpaid invoices delivery proof and ledger reconciliation")

    query = "Indian commercial court textile supply dispute: " + "; ".join(dict.fromkeys(parts)) + "."
    return query, tags


def _judgment_rule_tags(j: dict[str, Any]) -> set[str]:
    txt = (j["summary"] + " " + json.dumps(j["lines"])).lower()
    tags: set[str] = set()
    if any(w in txt for w in ("unsigned", "no delivery", "held", "dismissed", "without delivery", "bilty")):
        tags.add("E1_delivery_hold")
        tags.add("E2_unsigned_bilty")
    if "e-way" in txt or "eway" in txt:
        tags.add("E3_eway_bill")
    if "gstr" in txt or "gst" in txt:
        tags.add("E4_gstr2a")
    if "interest" in txt or "e11" in txt or "24%" in txt or "18%" in txt:
        tags.add("E11_unilateral_interest")
    if "defect" in txt or "return" in txt or "s.42" in txt:
        tags.add("return_dispute")
        tags.add("rate_or_credit_note")
    if "ex parte" in txt or "ex-parte" in txt or "unanswered" in txt:
        tags.add("ex_parte_silence")
    if "bank" in txt or "cheque" in txt or "rtgs" in txt or "payment" in txt:
        tags.add("partial_payment")
        tags.add("bank_reconciliation")
    if "limitation" in txt or "overdue" in txt or "default" in txt:
        tags.add("overdue_default")
    return tags


def rank_court_precedents(
    state: Any,
    *,
    top_k: int = 3,
    use_sie: bool = True,
) -> dict[str, Any]:
    """Rank our 10 real Delhi Commercial Court judgments for an active dispute."""
    judgments = _load_real_judgments()
    query, case_tags = _detect_case_issues(state)
    docs = [f"{j['case']} ({j['court']}): {j['summary']}" for j in judgments]

    scored: list[tuple[dict[str, Any], float]] = []
    method = "deterministic_rule_match"

    if use_sie and docs:
        try:
            scores = sie_cache.rerank(
                query,
                docs,
                model=RERANK_MODEL,
                instruction=(
                    "Rank published Indian Commercial Court judgments most legally relevant "
                    "to this textile wholesale trade dispute (matching delivery proof rules, "
                    "unsigned bilties, returns, unilateral interest, or running-account recovery)."
                ),
            )
            for idx, j in enumerate(judgments):
                scored.append((j, float(scores[idx]) if idx < len(scores) else 0.0))
            method = RERANK_MODEL
        except Exception:
            scored = []

    if not scored:
        for j in judgments:
            j_tags = _judgment_rule_tags(j)
            overlap = len(case_tags & j_tags)
            # Small deterministic tiebreaker preferring non-zero or exact match relevance
            sc = round(overlap / max(len(case_tags), 1), 3)
            scored.append((j, sc))

    scored.sort(key=lambda x: x[1], reverse=True)
    results = []
    for j, sc in scored[:top_k]:
        overlap = sorted(case_tags & _judgment_rule_tags(j))
        results.append({
            "id": j["id"],
            "case": j["case"],
            "court": j["court"],
            "source_url": j["source_url"],
            "summary": j["summary"],
            "decree_principal": j["decree_principal"],
            "score": round(sc, 3),
            "matched_rules": overlap,
        })

    return {
        "query": query,
        "method": method,
        "case_tags": sorted(case_tags),
        "precedents": results,
    }


def build_association_memory(
    cases_bundle: list[tuple[str, dict[str, Any], Any, list[dict[str, Any]]]],
) -> dict[str, Any]:
    """Build cross-case Association Memory graph across all active cases in the desk.

    Each tuple in `cases_bundle` is `(case_id, meta, AgentState, records)`.
    """
    entities: dict[str, dict[str, Any]] = {}
    aliases: list[dict[str, Any]] = []
    watchlist: list[dict[str, Any]] = []
    totals = {"claimed": 0, "agreed": 0, "in_dispute": 0, "held_by_rule": 0, "unanswered": 0}

    def touch(kind: str, name: str, case_id: str, code: str, exposure: int = 0) -> None:
        clean = re.sub(r"\s+", " ", name).strip(" ·-,")
        if len(clean) < 3:
            return
        key = f"{kind}:{clean.lower()}"
        slot = entities.setdefault(
            key,
            {"kind": kind, "name": clean, "cases": [], "exposure": 0},
        )
        if code not in slot["cases"]:
            slot["cases"].append(code)
        slot["exposure"] += max(0, exposure)

    for cid, meta, state, records in cases_bundle:
        code = meta.get("code") or cid
        h = state.compiled.hisaab
        totals["claimed"] += h.claimed
        totals["agreed"] += h.agreed
        totals["in_dispute"] += h.in_dispute
        totals["held_by_rule"] += h.held_by_rule
        totals["unanswered"] += h.unanswered

        parties_str = meta.get("parties") or ""
        if " vs " in parties_str:
            seller_s, rest = parties_str.split(" vs ", 1)
            buyer_s = rest.split(" via ", 1)[0]
            touch("seller", seller_s, cid, code, h.claimed)
            touch("buyer", buyer_s, cid, code, h.in_dispute + h.unanswered + h.held_by_rule)
            if " via " in rest:
                broker_s = rest.split(" via ", 1)[1]
                touch("broker", broker_s, cid, code, h.claimed)

        # Scan records for GSTINs & transport carriers
        seen_gstins: set[str] = set()
        seen_transports: set[str] = set()
        for r in records:
            txt = r.get("text") or ""
            for g in _GSTIN_RX.findall(txt):
                seen_gstins.add(g)
            for tm in _TRANSPORT_RX.findall(txt):
                cand = tm.split("(")[0].split("\n")[0].strip(" ·:-")
                if len(cand) >= 5 and any(w in cand.lower() for w in ("roadlines", "transport", "carriers", "logistics", "express")):
                    seen_transports.add(cand)
        for g in sorted(seen_gstins):
            touch("gstin", g, cid, code, 0)
        for tr in sorted(seen_transports):
            touch("transporter", tr, cid, code, 0)

        # Capture firm-name alias matches from fuzzy bank matching (e.g. C4 Sharma Enterprises)
        for m in state.compiled.matches:
            if m.kind == "payment_to_bank" and m.match.needs_confirmation and m.match.target_id:
                aliases.append({
                    "case_code": code,
                    "case_id": cid,
                    "source_id": m.source_id,
                    "target_id": m.match.target_id,
                    "confidence": round(m.match.confidence, 2),
                    "note": ", ".join(m.match.reasons),
                })

        # Flag SMA >6-month blacklist / escalation or heavy delivery-rule holds
        if state.escalated:
            watchlist.append({
                "case_code": code,
                "case_id": cid,
                "severity": "critical",
                "title": meta.get("title") or cid,
                "parties": parties_str,
                "exposure": h.claimed,
                "reason": state.escalation_reason or "Escalated to Panch Panel",
            })
        elif h.held_by_rule > 0:
            watchlist.append({
                "case_code": code,
                "case_id": cid,
                "severity": "warning",
                "title": meta.get("title") or cid,
                "parties": parties_str,
                "exposure": h.held_by_rule,
                "reason": f"₹{h.held_by_rule:,} held back for missing/unsigned delivery proof (Court Rules E1/E2)",
            })

    shared_entities = [e for e in entities.values() if len(e["cases"]) >= 2]
    all_entities = sorted(entities.values(), key=lambda x: (-len(x["cases"]), -x["exposure"], x["name"]))
    return {
        "cases_indexed": len(cases_bundle),
        "totals": totals,
        "shared_entities": shared_entities,
        "entities": all_entities[:24],
        "bank_aliases": aliases,
        "watchlist": watchlist,
    }
