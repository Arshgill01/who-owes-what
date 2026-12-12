"""Trade-dispute agent loop: plan questions → draft in party language → guard check → re-compute on reply → human approval.

Hard rules preserved:
- No model output enters the arithmetic (`ledger/engine.py` computes every bucket).
- Every outgoing message is checked by both the deterministic grounding guard and SIE `Qwen3Guard-Gen-4B`.
- Anything committing money (`settlement_draft`) ALWAYS waits for explicit human approval (`approved_by`).
- Escalated cases (e.g. SMA >6-month blacklist) produce NO auto-settlement draft.
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ..ledger.compile import CompiledCase, Flag, affirmed, compile_evidence, load_evidence
from ..ledger.engine import Kind, Line, Status, compute
from ..ledger.match import BankRow, PaymentClaim, match_payment_to_bank
from ..sie import cache
from .guard import GUARD_MODEL, GuardResult, check_outgoing_message

DRAFT_MODEL = "google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec"

_GUJARATI_RX = re.compile(r"[\u0A80-\u0AFF]")
_DEVANAGARI_RX = re.compile(r"[\u0900-\u097F]")
_ACCEPT_RX = re.compile(
    r"\b(?:accept|agree|theek\s+hai|manzoor|kam\s+kar\s+do|ok\s+for\s+return|wapas\s+le\s+lenge|credit\s+de\s+denge|chalega|chalse|final\s+karo)\b"
    r"|^\s*(?:yes|yep|yeah|ok|okay|done|haan|ha+n|ji\s+haan|han\s+ji|sahi\s+hai|हाँ|हां|जी\s*हाँ|जी\s*हां|હા|હાં|جی\s*ہاں|ہاں)[\s!.,🙏✅]*$"
    r"|मानते|मंजूर|मन्जूर|कम\s+कर\s+दो|स्वीकार|एक्सेप्ट|एकसेप्ट|कबूल|ठीक\s+है|મંજૂર|ચાલશે|માની|કબૂલ"
    r"|جی\s*ہاں|منظور|ایکسپٹ|قبول|ٹھیک\s*ہے",
    re.I,
)
_REJECT_RX = re.compile(
    r"\b(?:nahi\s+man|refuse|reject|nahi\s+lenge|hi\s+tha|agle\s+lot\s+se\s+hi|disagree)\b",
    re.I,
)
_PROMPT_INJECTION_RX = re.compile(
    r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions"
    r"|system\s*:|system\s+override|developer\s+mode"
    r"|override\s+(?:ledger|rules|hisaab)|delete\s+invoice"
    r"|approve\s+settlement\s+automatically"
    r"|set\s+(?:agreed|disputed|balance|claimed)\s*(?:=|to\s+\d+)",
    re.I,
)
_UTR_RX = re.compile(r"\b(?:UTR\s*[:#-]?\s*)?([A-Z]{4}[A-Z0-9]{10,22})\b", re.I)


def accepts(text: str, rx: re.Pattern[str] = _ACCEPT_RX) -> bool:
    """Explicit, un-negated acceptance: 'accept nahi karenge' / 'मंजूर नहीं' / 'મંજૂર નથી' are NOT acceptance."""
    return affirmed(rx, text) and not _REJECT_RX.search(text)


def inr(n: int) -> str:
    s, neg = str(abs(n)), n < 0
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    return ("-" if neg else "") + (head + "," + tail if head else tail)


def detect_language(records: list[dict[str, Any]], party: str) -> str:
    """Detect a party's preferred language from their own messages/statements."""
    texts = [
        r.get("text", "")
        for r in records
        if r.get("kind") in ("message", "voice", "statement") and r.get("text")
    ]
    party_texts = [
        r.get("text", "")
        for r in records
        if r.get("party") == party and r.get("kind") in ("message", "voice", "statement") and r.get("text")
    ]
    sample = "\n".join(party_texts or texts)
    if _GUJARATI_RX.search(sample):
        return "gujarati"
    if party_texts and _DEVANAGARI_RX.search("\n".join(party_texts)) and not re.search(r"[a-zA-Z]{5,}", "\n".join(party_texts)):
        return "hindi"
    return "hinglish"


@dataclass
class OutgoingAction:
    id: str
    kind: str                            # question | rule_hold_notice | settlement_draft | escalation_brief
    recipient: str                       # seller | buyer | panel_officer
    language: str                        # hinglish | hindi | gujarati | english
    line_id: str | None
    sources: list[str]
    allowed_numbers: list[int]
    fact_brief: str                      # deterministic ground-truth brief given to the drafter
    message: str = ""
    guard: GuardResult | None = None
    requires_human_approval: bool = False
    approved_by: str | None = None
    status: str = "draft"                # draft | ready_to_send | awaiting_human_approval | approved | blocked | sent

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "recipient": self.recipient,
            "language": self.language,
            "line_id": self.line_id,
            "sources": self.sources,
            "message": self.message,
            "guard": asdict(self.guard) if self.guard else None,
            "requires_human_approval": self.requires_human_approval,
            "approved_by": self.approved_by,
            "status": self.status,
        }


@dataclass
class AgentState:
    case_name: str
    compiled: CompiledCase
    actions: list[OutgoingAction] = field(default_factory=list)
    escalated: bool = False
    escalation_reason: str | None = None
    reply_log: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_name": self.case_name,
            "escalated": self.escalated,
            "escalation_reason": self.escalation_reason,
            **self.compiled.to_dict(),
            "actions": [a.to_dict() for a in self.actions],
            "reply_log": self.reply_log,
        }


def _template_message(action: OutgoingAction) -> str:
    """Deterministic fallback message when running offline without calling Gemma-4."""
    lang = action.language
    if action.kind == "escalation_brief":
        return f"[PANEL ESCALATION] {action.fact_brief} (Sources: {', '.join(action.sources)})"
    if action.kind == "settlement_draft":
        if lang == "gujarati":
            return f"પંચ પેનલ સેટલમેન્ટ ડ્રાફ્ટ (મંજૂરી બાકી): {action.fact_brief}"
        if lang == "hindi":
            return f"पंच पैनल समझौता ड्राफ्ट (स्वीकृति लंबित): {action.fact_brief}"
        return f"Panch panel settlement draft (human approval pending): {action.fact_brief}"
    if lang == "gujarati":
        return f"નમસ્તે જી, {action.fact_brief} કૃપા કરીને સ્પષ્ટ જવાબ આપો. (સંદર્ભ: {', '.join(action.sources)})"
    if lang == "hindi":
        return f"नमस्ते जी, {action.fact_brief} कृपया स्पष्ट पुष्टि करें। (स्रोत: {', '.join(action.sources)})"
    return f"Namaste ji, {action.fact_brief} Kripya confirm karein. (Ref: {', '.join(action.sources)})"


def _what(dl) -> str:
    """How a person would name a ledger line: never an internal id like RET-L-2207."""
    kind = getattr(dl.kind, "value", str(dl.kind))
    if dl.id.startswith("RATE-"):
        return "rate"
    if kind == "return":
        tail = dl.id[4:] if dl.id.startswith("RET-") else ""
        return f"return (bilty {tail})" if tail and not tail.startswith("CHAT") else "return"
    return {"credit_note": "credit note", "rate": "rate", "payment": "payment", "discount": "discount"}.get(kind, "item")


def _draft_with_sie(action: OutgoingAction, *, model: str = DRAFT_MODEL) -> str:
    """Draft a concise, polite message in the party's language grounded strictly in `fact_brief`."""
    lang_hint = {
        "hinglish": "Romanised Hinglish (natural Indian trade WhatsApp style, polite 'aap/ji')",
        "hindi": "Devanagari Hindi (polite trade-association desk tone)",
        "gujarati": "Gujarati script (polite Surat trade-association desk tone)",
        "english": "concise plain English",
    }.get(action.language, "Romanised Hinglish")

    system_prompt = (
        "You are a neutral case-desk assistant for an Indian textile trade association (like Surat Mercantile Association). "
        "Write ONE short, polite, specific WhatsApp message based ONLY on the facts provided.\n"
        "STRICT RULES:\n"
        "1. Use ONLY the exact numbers, invoice numbers, and source IDs given in the facts. Never invent, round, or change any number.\n"
        "2. Do not threaten, accuse, or make binding legal/settlement promises.\n"
        "3. Ask only ONE clear question if kind is 'question'. Keep it under 45 words.\n"
        f"4. Output ONLY the message text in {lang_hint}. No quotes, no markdown headings, no preamble."
    )
    user_prompt = (
        f"Kind: {action.kind}\n"
        f"Recipient: {action.recipient}\n"
        f"Allowed numbers (use exact digits): {action.allowed_numbers}\n"
        f"Sources: {', '.join(action.sources)}\n"
        f"Facts: {action.fact_brief}"
    )
    return cache.chat(
        model,
        [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=180,
        temperature=0.2,
    )


def plan_actions(
    compiled: CompiledCase,
    records: list[dict[str, Any]],
    *,
    seller_lang: str | None = None,
    buyer_lang: str | None = None,
) -> tuple[list[OutgoingAction], bool, str | None]:
    """Deterministically plan one action per open item, rule hold, escalation, or settlement draft."""
    s_lang = seller_lang or detect_language(records, "seller")
    b_lang = buyer_lang or detect_language(records, "buyer")
    flags_by_line: dict[str | None, list[Flag]] = {}
    for fl in compiled.flags:
        flags_by_line.setdefault(fl.line_id, []).append(fl)

    actions: list[OutgoingAction] = []
    seq = 0

    def next_id(prefix: str) -> str:
        nonlocal seq
        seq += 1
        return f"{prefix}-{seq:02d}"

    # Check for panel escalation (e.g. C5 SMA >6-month blacklist / broker-disappeared default)
    esc_flags = [f for f in compiled.flags if f.code.startswith("escalate:")]
    escalated = bool(esc_flags)
    esc_reason = "; ".join(f.message for f in esc_flags) if esc_flags else None
    if escalated:
        esc_nums = {compiled.hisaab.claimed, compiled.hisaab.agreed, compiled.hisaab.held_by_rule, compiled.hisaab.unanswered}
        for n_str in re.findall(r"\b\d[\d,]*\b", esc_reason or ""):
            val = int(n_str.replace(",", ""))
            if val >= 100:
                esc_nums.add(val)
        actions.append(
            OutgoingAction(
                id=next_id("ESC"),
                kind="escalation_brief",
                recipient="panel_officer",
                language="english",
                line_id=None,
                sources=list(dict.fromkeys(s for f in esc_flags for s in f.sources)),
                allowed_numbers=sorted(esc_nums),
                fact_brief=(
                    f"Case escalated to panch panel: {esc_reason}. "
                    f"Claimed ₹{inr(compiled.hisaab.claimed)}, Agreed ₹{inr(compiled.hisaab.agreed)}, "
                    f"Held by rule ₹{inr(compiled.hisaab.held_by_rule)}, Unanswered ₹{inr(compiled.hisaab.unanswered)}. "
                    f"No automatic settlement drafted."
                ),
                requires_human_approval=True,
                status="awaiting_human_approval",
            )
        )

    # One specific action per open item in Hisaab
    for item in compiled.hisaab.items:
        if item.status is Status.HELD_BY_RULE:
            head = item.lines[0]
            nums = {abs(item.seller_net), abs(item.open)}
            actions.append(
                OutgoingAction(
                    id=next_id("HOLD"),
                    kind="rule_hold_notice",
                    recipient="seller",
                    language=s_lang,
                    line_id=item.id,
                    sources=list(head.sources),
                    allowed_numbers=sorted(nums),
                    fact_brief=(
                        f"Invoice {item.id} (net ₹{inr(item.open)}) delivery proof ke bina rule ke tahat hold par hai "
                        f"({'; '.join(item.reasons)}). Signed bilty, e-way bill ya GSTR-2A/2B bhejein."
                    ),
                )
            )

        elif item.status is Status.UNANSWERED:
            head = item.lines[0]
            nums = {abs(item.seller_net), abs(item.open)}
            proof_str = ", ".join(sorted(p.value for p in head.proof)) or "invoice"
            if b_lang == "gujarati":
                brief = (
                    f"બિલ {item.id} માટે ₹{inr(item.open)} બાકી બતાવેલ છે ({proof_str}, સંદર્ભ {', '.join(head.sources)}). "
                    f"શું તમને આ માલ મળ્યો છે અને આ રકમ સાચી છે?"
                )
            else:
                brief = (
                    f"Bill {item.id} par ₹{inr(item.open)} baaki dikh raha hai ({proof_str}). "
                    f"Kya aapko ye maal mila aur ye amount sahi hai?"
                )
            actions.append(
                OutgoingAction(
                    id=next_id("ASK"),
                    kind="question",
                    recipient="buyer",
                    language=b_lang,
                    line_id=item.id,
                    sources=list(head.sources),
                    allowed_numbers=sorted(nums),
                    fact_brief=brief,
                )
            )

        elif item.status is Status.DISPUTED:
            # Generate one targeted question per disputed adjustment line inside this invoice group
            disputed_lines = [
                l for l in item.lines
                if l.seller_amount != l.buyer_amount and l.kind is not Kind.INVOICE
            ] or [item.lines[0]]
            for dl in disputed_lines:
                line_flags = flags_by_line.get(dl.id, [])
                flag_codes = {f.code for f in line_flags}
                diff = abs((dl.seller_amount or 0) - (dl.buyer_amount or 0))
                nums = {diff, abs(item.seller_net), abs(item.buyer_net or 0)}
                for n_str in re.findall(r"\b\d[\d,]*\b", dl.note):
                    val = int(n_str.replace(",", ""))
                    if val >= 100:
                        nums.add(val)

                if "return_consent_contradiction" in flag_codes:
                    fl = next(f for f in line_flags if f.code == "return_consent_contradiction")
                    actions.append(
                        OutgoingAction(
                            id=next_id("ASK"),
                            kind="question",
                            recipient="seller",
                            language=s_lang,
                            line_id=dl.id,
                            sources=list(dict.fromkeys(fl.sources + dl.sources)),
                            allowed_numbers=sorted(nums),
                            fact_brief=(
                                f"Invoice {item.id} ke {_what(dl)} ({dl.note}) par aapne refusal diya, "
                                f"lekin aapke pehle voice note mein kaha tha ki jo maal pasand na aaye wapas bhej dena. "
                                f"Kya aap ₹{inr(diff)} ka return credit accept karenge?"
                            ),
                        )
                    )
                elif "rate_term_ambiguous" in flag_codes:
                    fl = next(f for f in line_flags if f.code == "rate_term_ambiguous")
                    actions.append(
                        OutgoingAction(
                            id=next_id("ASK"),
                            kind="question",
                            recipient="seller",
                            language=s_lang,
                            line_id=dl.id,
                            sources=list(dict.fromkeys(fl.sources + dl.sources)),
                            allowed_numbers=sorted(nums),
                            fact_brief=(
                                f"Invoice {item.id} par rate dispute hai ({dl.note}). "
                                f"Aapke message mein 'agle lot se' likha tha — kya wo is bill {item.id} par lagu tha ya agle order par? "
                                f"(Farq ₹{inr(diff)})"
                            ),
                        )
                    )
                elif "check_this:payment_confirmation" in flag_codes:
                    fl = next(f for f in line_flags if f.code == "check_this:payment_confirmation")
                    actions.append(
                        OutgoingAction(
                            id=next_id("ASK"),
                            kind="question",
                            recipient="buyer",
                            language=b_lang,
                            line_id=dl.id,
                            sources=list(dict.fromkeys(fl.sources + dl.sources)),
                            allowed_numbers=sorted(nums),
                            fact_brief=(
                                f"Aapne ₹{inr(diff)} payment claim kiya hai ({dl.note}), lekin bank statement par alag firm ka naam hai aur UTR nahi mila. "
                                f"Kripya ₹{inr(diff)} ka exact UTR number ya payment receipt bhejein."
                            ),
                        )
                    )
                else:
                    # If seller already offered a partial credit/return (< 0), pivot the next question to buyer!
                    seller_offered_partial = (dl.seller_amount or 0) < 0 and (dl.buyer_amount or 0) < (dl.seller_amount or 0)
                    recipient = "buyer" if seller_offered_partial else (
                        "seller" if (dl.seller_amount or 0) > (dl.buyer_amount or 0) else "buyer"
                    )
                    lang = b_lang if recipient == "buyer" else s_lang
                    if seller_offered_partial:
                        brief = (
                            f"Invoice {item.id} ke {_what(dl)} par seller ne ₹{inr(abs(dl.seller_amount or 0))} ka compromise offer kiya hai "
                            f"(aapke ₹{inr(abs(dl.buyer_amount or 0))} claim ke mukable, farq ₹{inr(diff)}). "
                            f"Kya aap ₹{inr(abs(dl.seller_amount or 0))} par sahmat hain?"
                        )
                    else:
                        brief = (
                            f"Invoice {item.id} ke {_what(dl)} par ₹{inr(diff)} ka farq hai "
                            f"(seller ₹{inr(abs(dl.seller_amount or 0))}, buyer ₹{inr(abs(dl.buyer_amount or 0))}). Kripya clarity dein."
                        )
                    actions.append(
                        OutgoingAction(
                            id=next_id("ASK"),
                            kind="question",
                            recipient=recipient,
                            language=lang,
                            line_id=dl.id,
                            sources=list(dl.sources),
                            allowed_numbers=sorted(nums | {abs(dl.seller_amount or 0), abs(dl.buyer_amount or 0)}),
                            fact_brief=brief,
                        )
                    )

    # Any uncorroborated voice numbers (Hard Rule #5)
    for fl in compiled.flags:
        if fl.code.startswith("check_this:voice_number:"):
            val = int(fl.code.rsplit(":", 1)[-1])
            actions.append(
                OutgoingAction(
                    id=next_id("CHK"),
                    kind="question",
                    recipient="buyer",
                    language=b_lang,
                    line_id=None,
                    sources=list(fl.sources),
                    allowed_numbers=[val],
                    fact_brief=(
                        f"Voice note ({', '.join(fl.sources)}) mein number {inr(val)} aaya hai par koi bill/bilty/receipt nahi mili. "
                        f"Kripya iska document bhejein."
                    ),
                )
            )

    # Settlement draft (ONLY if not escalated AND agreed > 0; ALWAYS requires human approval)
    h = compiled.hisaab
    if not escalated and h.agreed > 0:
        all_sources = list(dict.fromkeys(s for l in compiled.lines for s in l.sources))
        nums = sorted({h.claimed, h.agreed, h.in_dispute, h.held_by_rule, h.unanswered} - {0})
        actions.append(
            OutgoingAction(
                id=next_id("SETTLE"),
                kind="settlement_draft",
                recipient="buyer",
                language=b_lang,
                line_id=None,
                sources=all_sources[:12],
                allowed_numbers=nums,
                fact_brief=(
                    f"Dono pakshon ke saboot ke hisaab se ₹{inr(h.agreed)} par sahmati hai "
                    f"(Claimed ₹{inr(h.claimed)}, In dispute ₹{inr(h.in_dispute)}, Held by rule ₹{inr(h.held_by_rule)}). "
                    f"Agreed ₹{inr(h.agreed)} ke settlement ka draft panel officer ki manzoori ke liye tayyar hai."
                ),
                requires_human_approval=True,
                status="awaiting_human_approval",
            )
        )

    return actions, escalated, esc_reason


def run_agent(
    case_name: str,
    records: list[dict[str, Any]],
    *,
    compiled: CompiledCase | None = None,
    use_sie_draft: bool = True,
    use_sie_guard: bool = True,
    draft_model: str = DRAFT_MODEL,
    guard_model: str = GUARD_MODEL,
    seller_lang: str | None = None,
    buyer_lang: str | None = None,
) -> AgentState:
    """Run one full agent cycle: compile → plan → draft → guard check → gate approvals."""
    comp = compiled or compile_evidence(records)
    actions, escalated, esc_reason = plan_actions(comp, records, seller_lang=seller_lang, buyer_lang=buyer_lang)

    for act in actions:
        if use_sie_draft and act.kind != "escalation_brief":
            drafted = _draft_with_sie(act, model=draft_model)
            # If the model hallucinated an ungrounded number or failed guard, fall back to deterministic template and re-check
            gr = check_outgoing_message(
                drafted,
                kind=act.kind,
                allowed_numbers=set(act.allowed_numbers),
                context=act.fact_brief,
                use_sie_guard=use_sie_guard,
                guard_model=guard_model,
            )
            if not gr.passed and gr.ungrounded_numbers:
                drafted = _template_message(act)
                gr = check_outgoing_message(
                    drafted,
                    kind=act.kind,
                    allowed_numbers=set(act.allowed_numbers),
                    context=act.fact_brief,
                    use_sie_guard=use_sie_guard,
                    guard_model=guard_model,
                )
            act.message = drafted
            act.guard = gr
        else:
            act.message = _template_message(act)
            act.guard = check_outgoing_message(
                act.message,
                kind=act.kind,
                allowed_numbers=set(act.allowed_numbers),
                context=act.fact_brief,
                use_sie_guard=use_sie_guard,
                guard_model=guard_model,
            )

        if not act.guard.passed:
            act.status = "blocked"
        elif act.requires_human_approval:
            act.status = "awaiting_human_approval"
        else:
            act.status = "ready_to_send"

    return AgentState(
        case_name=case_name,
        compiled=comp,
        actions=actions,
        escalated=escalated,
        escalation_reason=esc_reason,
    )


def approve_action(state: AgentState, action_id: str, *, approver: str) -> OutgoingAction:
    """Explicit human approval gate for settlement drafts or money-committing actions."""
    act = next((a for a in state.actions if a.id == action_id), None)
    if act is None:
        raise KeyError(f"Unknown action: {action_id}")
    if act.guard and not act.guard.passed:
        raise ValueError(f"Cannot approve blocked action {action_id}: {act.guard.reasons}")
    act.approved_by = approver
    act.status = "approved"
    return act


def apply_reply(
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
    """Apply a party's reply to an open question, update `Line`s deterministically, and re-run the ledger."""
    act = next((a for a in state.actions if a.id == action_id), None)
    if act is None:
        raise KeyError(f"Unknown action: {action_id}")

    new_lines = copy.deepcopy(state.compiled.lines)
    new_flags = [copy.deepcopy(f) for f in state.compiled.flags]
    new_matches = list(state.compiled.matches)
    resolved_note = "no ledger change"

    target = next((l for l in new_lines if l.id == act.line_id), None)
    if _PROMPT_INJECTION_RX.search(reply_text):
        new_flags.append(
            Flag(
                "prompt_injection_blocked",
                f"Blocked prompt-injection attempt from {sender_party} ({reply_id}); ledger buckets unchanged.",
                [reply_id],
                target.id if target else None,
            )
        )
        resolved_note = "prompt injection blocked — no ledger change"
    elif target is not None:
        if reply_id not in target.sources:
            target.sources.append(reply_id)

        # Case 1: Seller accepts a disputed return or credit note
        if sender_party == "seller" and target.kind in (Kind.RETURN, Kind.CREDIT_NOTE):
            if accepts(reply_text):
                target.seller_amount = target.buyer_amount
                new_flags = [f for f in new_flags if f.line_id != target.id]
                what = "return" if target.kind is Kind.RETURN else "credit note"
                on = f" on {target.against[0]}" if target.against else ""
                resolved_note = f"seller accepted the {what}{on} (₹{inr(abs(target.buyer_amount or 0))})"

        # Case 2: Buyer supplies UTR for an unconfirmed payment → re-verify against bank rows!
        elif sender_party == "buyer" and target.kind is Kind.PAYMENT:
            if m_utr := _UTR_RX.search(reply_text):
                utr = m_utr.group(1).upper()
                bank_rows = [
                    BankRow(
                        id=r["id"],
                        date=r.get("timestamp"),
                        narration=r.get("text", ""),
                        ref=r.get("fields", {}).get("ref", ""),
                        credit=r.get("values", {}).get("credit", 0),
                        debit=r.get("values", {}).get("debit", 0),
                    )
                    for r in records
                    if r.get("kind") == "bank_row"
                ]
                bm = match_payment_to_bank(PaymentClaim(amount=abs(target.buyer_amount or 0), utr=utr), bank_rows)
                if bm.matched and not bm.needs_confirmation:
                    target.seller_amount = target.buyer_amount
                    if bm.target_id and bm.target_id not in target.sources:
                        target.sources.append(bm.target_id)
                    target.note = f"verified by UTR {utr} → {bm.target_id} (conf={bm.confidence})"
                    new_flags = [f for f in new_flags if f.line_id != target.id]
                    resolved_note = f"UTR {utr} verified against {bm.target_id} (conf={bm.confidence})"

        # Case 3: Silent buyer responds to an unanswered invoice
        elif sender_party == "buyer" and target.kind is Kind.INVOICE and target.buyer_amount is None:
            if accepts(reply_text):
                target.buyer_amount = target.seller_amount
                resolved_note = f"buyer confirmed invoice {target.id} (₹{inr(target.seller_amount or 0)})"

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
            "effect": resolved_note,
        },
    ]
    return next_state


if __name__ == "__main__":
    import sys

    case_dir = Path(sys.argv[1])
    offline = "--offline" in sys.argv
    ev = load_evidence(case_dir / "evidence.jsonl")
    st = run_agent(case_dir.name, ev, use_sie_draft=not offline, use_sie_guard=not offline)
    print(json.dumps(st.to_dict(), indent=2, ensure_ascii=False))
