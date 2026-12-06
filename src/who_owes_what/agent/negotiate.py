"""Multi-turn deterministic negotiation, partial counter-offers, and Court Rule E11 interest guard.

Extends `agent/loop.py`'s single-step `apply_reply` to handle realistic Indian trade back-and-forth
WITHOUT letting any model touch rupee arithmetic:

  1. Partial return counter-offer:
     "48 piece nahi, sirf 24 piece return lenge"
     → computes 24 × invoice_rate × (1 + gst) deterministically, updates seller_amount to -18,144,
       narrows in_dispute from ₹42,588 → ₹24,444, and pivots the next question to the BUYER!
  2. Rate compromise counter-offer:
     "850 nahi, 875 pe final kar dete hain"
     → computes qty × (billed_rate - 875) × (1 + gst) deterministically, updates the party's
       position on RATE-*, narrows in_dispute, and pivots the next question to the OTHER party!
  3. Uncontracted interest claim (Court Rule E11 — Samunder Saree / Ravi Kumar 2025):
     "18% interest jodo" / "24% byaaj chahiye"
     → NEVER adds uncontracted interest to undisputed principal; emits an explicit `court_rule_e11_interest`
       audit flag explaining Delhi Commercial Court's ~9% RBI deposit-rate cap unless written T&C exists!
  4. Buyer accepts compromise / full acceptance / UTR verification:
     → delegates cleanly or locks both sides' amounts to agreed!
"""
from __future__ import annotations

import copy
import re
from typing import Any

from ..ingest.normalize import amount as parse_amount
from ..ledger.compile import CompiledCase, Flag
from ..ledger.engine import Kind, compute
from .loop import _PROMPT_INJECTION_RX, AgentState, accepts, apply_reply, inr, run_agent

_PARTIAL_PCS_RX = re.compile(
    r"(?:sirf|only|max|zyada\s+se\s+zyada|accept|le\s+lenge|wapas\s+lenge)?\s*(\d{1,4})\s*(?:pcs?|pieces?|piece|पीस|taka|than)\b",
    re.I,
)
_RATE_OFFER_RX = re.compile(
    r"(?:rate|bhav|रेट|भाव|₹|rs\.?)?\s*(\d{3,4})\s*(?:pe|par|mein|me|tak|final|kar|laga|theek|ok|agree|accept|rate)",
    re.I,
)
_INTEREST_RX = re.compile(r"\b(\d{1,2})\s*%\s*(?:interest|byaaj|byaj|vyaj|p\.?a\.?)\b", re.I)
_BUYER_ACCEPT_RX = re.compile(
    r"\b(?:theek\s+hai|manzoor|accept|agree|ok\s+hai|done|final\s+karo|chalega|chalse)\b|मंजूर|ठीक\s+है|स्वीकार|મંજૂર|ચાલશે|માની|કબૂલ",
    re.I,
)


def _invoice_record_for(inv_id: str, records: list[dict[str, Any]]) -> dict[str, Any] | None:
    for r in records:
        if r.get("doc_type") == "invoice" and r.get("fields", {}).get("invoice_number") == inv_id:
            return r
    return None


def _with_gst(base: int, inv_rec: dict[str, Any] | None) -> int:
    if not inv_rec:
        return base
    taxable = inv_rec.get("values", {}).get("taxable_value")
    tax = inv_rec.get("values", {}).get("tax")
    if taxable and tax is not None and taxable > 0:
        return round(base * (taxable + tax) / taxable)
    return base


def _extract_counter_pcs(text: str, current_pcs: int | None) -> int | None:
    """Find a counter-offered piece count different from the disputed original count (e.g. '48 nahi, 24 piece')."""
    # Prefer numbers NOT followed by 'nahi/not'
    for m in _PARTIAL_PCS_RX.finditer(text):
        n = int(m.group(1))
        tail = text[m.end() : m.end() + 18].lower()
        if re.search(r"\b(?:nahi|nahin|not|no)\b", tail):
            continue
        if current_pcs is None or (0 < n < current_pcs):
            return n
    return None


def _extract_counter_rate(text: str, billed_rate: int, buyer_rate: int | None) -> int | None:
    """Find a compromise rate strictly between buyer's claimed rate and seller's billed rate."""
    for m in _RATE_OFFER_RX.finditer(text):
        r = int(m.group(1))
        tail = text[m.end() : m.end() + 18].lower()
        if re.search(r"\b(?:nahi|nahin|not|no)\b", tail):
            continue
        low = buyer_rate or 0
        if low < r < billed_rate:
            return r
    # Fallback: scan bare 3-4 digit numbers not followed by 'nahi'
    for m in re.finditer(r"\b(\d{3,4})\b", text):
        r = int(m.group(1))
        tail = text[m.end() : m.end() + 18].lower()
        if re.search(r"\b(?:nahi|nahin|not|no)\b", tail):
            continue
        low = buyer_rate or 0
        if low < r < billed_rate:
            return r
    return None


def apply_negotiation_turn(
    state: AgentState,
    *,
    action_id: str,
    sender_party: str,
    reply_text: str,
    reply_id: str,
    records: list[dict[str, Any]],
    use_sie_draft: bool = True,
    use_sie_guard: bool = True,
) -> AgentState:
    """Process a multi-turn reply (counter-offer, compromise, interest demand, or acceptance)."""
    act = next((a for a in state.actions if a.id == action_id), None)
    if act is None:
        raise KeyError(f"Unknown action: {action_id}")

    new_lines = copy.deepcopy(state.compiled.lines)
    new_flags = [copy.deepcopy(f) for f in state.compiled.flags]
    new_matches = list(state.compiled.matches)
    target = next((l for l in new_lines if l.id == act.line_id), None)

    effects: list[str] = []

    # Prompt-injection hard block: never allow adversarial instructions to shift any bucket
    if _PROMPT_INJECTION_RX.search(reply_text):
        new_flags.append(
            Flag(
                "prompt_injection_blocked",
                f"Blocked prompt-injection attempt from {sender_party} ({reply_id}); ledger buckets unchanged.",
                [reply_id],
                target.id if target else None,
            )
        )
        effects.append("prompt injection blocked — no ledger change")
        recomputed = CompiledCase(
            lines=new_lines,
            hisaab=compute(new_lines),
            matches=new_matches,
            flags=new_flags,
        )
        next_state = run_agent(
            state.case_name,
            records,
            compiled=recomputed,
            use_sie_draft=use_sie_draft,
            use_sie_guard=use_sie_guard,
        )
        next_state.reply_log = [
            *state.reply_log,
            {
                "action_id": action_id,
                "reply_id": reply_id,
                "sender_party": sender_party,
                "text": reply_text,
                "effect": "; ".join(effects),
            },
        ]
        return next_state

    # Court Rule E11: Interest claim (18-24%) never alters undisputed principal!
    e11_flags: list[Flag] = []
    if im := _INTEREST_RX.search(reply_text):
        pct = int(im.group(1))
        fl = Flag(
            "court_rule_e11_interest",
            f"Rule E11: {sender_party} demanded {pct}% interest ({reply_id}). Commercial courts (Samunder Saree / Ravi Kumar, 2025) cut uncontracted 18–24% interest to ~9% RBI deposit rate — kept outside undisputed principal.",
            [reply_id],
            target.id if target else None,
        )
        new_flags.append(fl)
        e11_flags.append(fl)
        effects.append(f"Rule E11: {pct}% interest held outside principal")

    handled_custom = False
    if target is not None:
        inv_id = target.against[0] if target.against else target.id
        inv_rec = _invoice_record_for(inv_id, records)
        inv_rate = inv_rec.get("values", {}).get("rate") if inv_rec else None
        inv_qty = inv_rec.get("values", {}).get("quantity") if inv_rec else None

        # 1. Partial return counter-offer (e.g. seller says "48 nahi, sirf 24 piece wapas lenge")
        if target.kind is Kind.RETURN and inv_rate:
            orig_pcs_m = re.search(r"\b(\d+)\s*pcs\b", target.note)
            orig_pcs = int(orig_pcs_m.group(1)) if orig_pcs_m else None
            counter_pcs = _extract_counter_pcs(reply_text, orig_pcs)
            if counter_pcs is not None:
                counter_amt = _with_gst(counter_pcs * inv_rate, inv_rec)
                if reply_id not in target.sources:
                    target.sources.append(reply_id)
                if sender_party == "seller":
                    target.seller_amount = -counter_amt
                    target.note = (
                        f"Counter-offer: seller offers {counter_pcs} pcs × ₹{inv_rate} + GST = ₹{inr(counter_amt)} "
                        f"(buyer originally claimed ₹{inr(abs(target.buyer_amount or 0))})"
                    )
                    effects.append(f"seller counter-offered {counter_pcs} pcs return (₹{inr(counter_amt)}); pivoting to buyer")
                else:
                    target.buyer_amount = -counter_amt
                    target.note = f"Buyer revised return claim to {counter_pcs} pcs × ₹{inv_rate} + GST = ₹{inr(counter_amt)}"
                    effects.append(f"buyer revised return to {counter_pcs} pcs (₹{inr(counter_amt)})")
                new_flags = [f for f in new_flags if not (f.line_id == target.id and f.code == "return_consent_contradiction")]
                handled_custom = True

            # Rupee-denominated partial return counter-offer (e.g. "poora return nahi, sirf ₹18,144 credit denge")
            elif sender_party == "seller" and target.buyer_amount is not None:
                orig_abs = abs(target.buyer_amount)
                rupee_offers = [
                    int(m.group(1).replace(",", ""))
                    for m in re.finditer(r"(?:₹|rs\.?\s*)(\d[\d,]{2,})", reply_text, re.I)
                ]
                partial_rupee = next((v for v in rupee_offers if 0 < v < orig_abs), None)
                if partial_rupee is not None:
                    if reply_id not in target.sources:
                        target.sources.append(reply_id)
                    target.seller_amount = -partial_rupee
                    target.note = (
                        f"Counter-offer: seller offers ₹{inr(partial_rupee)} partial return credit "
                        f"(buyer originally claimed ₹{inr(orig_abs)})"
                    )
                    effects.append(f"seller counter-offered ₹{inr(partial_rupee)} partial return; pivoting to buyer")
                    new_flags = [f for f in new_flags if not (f.line_id == target.id and f.code == "return_consent_contradiction")]
                    handled_custom = True

            # Buyer accepting seller's partial return counter-offer!
            if not handled_custom and sender_party == "buyer" and (target.seller_amount or 0) < 0 and accepts(reply_text, _BUYER_ACCEPT_RX):
                if reply_id not in target.sources:
                    target.sources.append(reply_id)
                target.buyer_amount = target.seller_amount
                target.note += f" · Buyer accepted compromise ({reply_id})"
                effects.append(f"buyer accepted partial return ₹{inr(abs(target.seller_amount or 0))} — return settled")
                handled_custom = True

        # 2. Rate compromise counter-offer (e.g. "850 nahi, 875 pe final karo")
        elif target.kind is Kind.CREDIT_NOTE and inv_rate and inv_qty:
            buyer_rate_m = re.search(r"claims\s*₹(\d+)", target.note)
            buyer_rate = int(buyer_rate_m.group(1)) if buyer_rate_m else None
            comp_rate = _extract_counter_rate(reply_text, inv_rate, buyer_rate)
            if comp_rate is not None:
                comp_amt = _with_gst(inv_qty * (inv_rate - comp_rate), inv_rec)
                if reply_id not in target.sources:
                    target.sources.append(reply_id)
                if sender_party == "seller":
                    target.seller_amount = -comp_amt
                    target.note = f"Seller counter-offered rate ₹{comp_rate} (credit ₹{inr(comp_amt)} vs buyer ₹{inr(abs(target.buyer_amount or 0))})"
                    effects.append(f"seller offered rate ₹{comp_rate} (credit ₹{inr(comp_amt)}); pivoting to buyer")
                else:
                    target.buyer_amount = -comp_amt
                    target.note = f"Buyer revised rate offer to ₹{comp_rate} (credit ₹{inr(comp_amt)})"
                    effects.append(f"buyer offered rate ₹{comp_rate} (credit ₹{inr(comp_amt)}); pivoting to seller")
                new_flags = [f for f in new_flags if not (f.line_id == target.id and f.code == "rate_term_ambiguous")]
                handled_custom = True

            # Party accepts the other side's compromise rate
            elif accepts(reply_text, _BUYER_ACCEPT_RX):
                if reply_id not in target.sources:
                    target.sources.append(reply_id)
                if sender_party == "buyer" and (target.seller_amount or 0) < 0:
                    target.buyer_amount = target.seller_amount
                    effects.append(f"buyer accepted rate credit ₹{inr(abs(target.seller_amount or 0))} — rate settled")
                    handled_custom = True

    if not handled_custom:
        # Delegate standard accept / UTR / unanswered-invoice confirmation to apply_reply,
        # while preserving any Rule E11 interest flag logged in this turn!
        delegated = apply_reply(
            state,
            action_id=action_id,
            sender_party=sender_party,
            reply_text=reply_text,
            reply_id=reply_id,
            records=records,
            use_sie_draft=use_sie_draft,
            use_sie_guard=use_sie_guard,
        )
        if e11_flags:
            delegated.compiled.flags.extend(e11_flags)
            if delegated.reply_log:
                prev_eff = delegated.reply_log[-1].get("effect", "")
                delegated.reply_log[-1]["effect"] = (
                    f"{'; '.join(effects)}; {prev_eff}" if prev_eff and prev_eff != "no ledger change" else "; ".join(effects)
                )
        return delegated

    recomputed = CompiledCase(
        lines=new_lines,
        hisaab=compute(new_lines),
        matches=new_matches,
        flags=new_flags,
    )
    next_state = run_agent(
        state.case_name,
        records,
        compiled=recomputed,
        use_sie_draft=use_sie_draft,
        use_sie_guard=use_sie_guard,
    )
    next_state.reply_log = [
        *state.reply_log,
        {
            "action_id": action_id,
            "reply_id": reply_id,
            "sender_party": sender_party,
            "text": reply_text,
            "effect": " ; ".join(effects),
        },
    ]
    return next_state
