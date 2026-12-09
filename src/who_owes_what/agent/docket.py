"""Sunday docket: the association's whole week of applications, triaged before the meeting.

SMA's weekly problem-solving meeting sees 9–45 applications (data/real/trade_customs.md). Each one here
is run through the same deterministic engine and question planner as a single case, then sorted into:

  ready   — nothing open: the officer only has to sign
  ask     — the agent has questions out to one or both sides (in their language)
  proof   — money held by a court rule until delivery proof arrives (signed bilty, e-way bill, GSTR-2B)
  panel   — goes to the panch panel: unpaid > 6 months (SMA blacklist rule, verified) or the case escalated

The 5 demo cases (C1–C5) are included as they are. The rest are SYNTHETIC applications built by the chaos
generator (random invoices, proof, returns, payments). `simulate_week` plays scripted replies with stated
assumptions to show how the lanes move; it is a simulation, not a measurement.
"""
from __future__ import annotations

import copy
import random
from dataclasses import dataclass, field
from typing import Any

from ..evals.chaos import _synth_dispute
from ..ledger.compile import CompiledCase
from ..ledger.engine import Kind, Line, compute
from .loop import plan_actions

SELLERS = [
    "Kesar Fabrics", "Navkar Sarees", "Patel Silk Mills", "Shreeji Textiles", "Riddhi Sarees", "Mahavir Prints",
    "Ambika Synthetics", "Shubh Laxmi Fashion", "Rajhans Creation", "Om Sai Textiles", "Vrundavan Silk",
    "Gokul Weaves", "Jai Ambe Fab", "Sanskruti Sarees", "Laxmipati Fab", "Siddhi Vinayak Tex",
]
BUYERS = [
    ("Gupta Vastra Bhandar", "Lucknow", "hindi"), ("Mahajan Emporium", "Jaipur", "hindi"),
    ("Patidar Vastra", "Ahmedabad", "gujarati"), ("Agarwal Cloth House", "Kanpur", "hinglish"),
    ("Verma Creations", "Delhi", "hinglish"), ("Jain Saree Kendra", "Indore", "hindi"),
    ("Bansal Textiles", "Ludhiana", "hinglish"), ("Shah Fashion", "Rajkot", "gujarati"),
    ("Khandelwal Cloth Store", "Kota", "hindi"), ("New Bombay Saree", "Hyderabad", "hinglish"),
    ("Rathi Vastralaya", "Nagpur", "hindi"), ("Desai Silk Palace", "Vadodara", "gujarati"),
    ("Chawla Garments", "Amritsar", "hinglish"), ("Sharma Dupatta House", "Varanasi", "hindi"),
    ("Mittal Suits", "Patna", "hindi"), ("Kothari Textiles", "Bhopal", "hindi"),
]
PANEL_DAYS = 180  # SMA: parties with payment pending > 6 months are blacklisted after due process (verified)

LANES = {
    "ready": "Ready to sign",
    "ask": "Agent is asking",
    "proof": "Waiting for proof",
    "panel": "Goes to the panel",
}


@dataclass
class Application:
    id: str
    seller: str
    buyer: str
    city: str
    language: str
    days_overdue: int
    lines: list[Line]
    synthetic: bool = True
    case_id: str | None = None          # set for the 5 demo cases (opens the workbench / follow-up)
    escalated_reason: str | None = None
    log: list[str] = field(default_factory=list)
    actions: list[Any] | None = None    # demo cases: the real planned actions (with records)

    def triage(self) -> dict[str, Any]:
        h = compute(self.lines)
        if self.actions is not None:
            actions = self.actions
        else:
            comp = CompiledCase(lines=self.lines, hisaab=h, matches=[], flags=[])
            actions, _, _ = plan_actions(comp, [], seller_lang="hinglish", buyer_lang=self.language)
        questions = [a for a in actions if a.kind == "question"]
        holds = [a for a in actions if a.kind == "rule_hold_notice"]
        if self.escalated_reason or self.days_overdue > PANEL_DAYS:
            lane = "panel"
            why = self.escalated_reason or f"Unpaid {self.days_overdue} days (> 6 months): SMA blacklist route"
        elif h.in_dispute or h.unanswered:
            lane = "ask"
            parties = sorted({a.recipient for a in questions})
            why = f"{len(questions)} question{'s' if len(questions) != 1 else ''} out to {' & '.join(parties) or 'the parties'}"
        elif h.held_by_rule:
            lane = "proof"
            why = f"{len(holds)} bill{'s' if len(holds) != 1 else ''} held until delivery proof arrives"
        else:
            lane = "ready"
            why = "Both sides agree on every line"
        return {
            "id": self.id,
            "seller": self.seller,
            "buyer": self.buyer,
            "city": self.city,
            "language": self.language,
            "days_overdue": self.days_overdue,
            "synthetic": self.synthetic,
            "case_id": self.case_id,
            "lane": lane,
            "why": why,
            "questions": len(questions),
            "holds": len(holds),
            "ledger": {"claimed": h.claimed, "agreed": h.agreed, "in_dispute": h.in_dispute,
                       "held_by_rule": h.held_by_rule, "unanswered": h.unanswered},
            "log": self.log,
        }


def _demo_cases(store: Any) -> list[Application]:
    names = {
        "c1_seasonal_return": ("Kesar Fabrics", "Gupta Vastra Bhandar", "Lucknow", "hindi", 74),
        "c2_unsigned_bilties": ("Navkar Sarees", "Mahajan Emporium", "Jaipur", "hindi", 96),
        "c3_silent_buyer_gujarati": ("Patel Silk Mills", "Patidar Vastra", "Ahmedabad", "gujarati", 61),
        "c4_messy_bank_match": ("Shreeji Textiles", "Agarwal Cloth House", "Kanpur", "hinglish", 45),
        "c5_broker_default_escalate": ("Riddhi Sarees", "Verma Creations", "Delhi", "hinglish", 278),
    }
    out = []
    for cid, (s, b, city, lang, days) in names.items():
        state, _ = store._load_case(cid)
        out.append(Application(
            id=cid.split("_")[0].upper(), seller=s, buyer=b, city=city, language=lang, days_overdue=days,
            lines=copy.deepcopy(state.compiled.lines), synthetic=False, case_id=cid,
            escalated_reason=state.escalation_reason if state.escalated else None,
            actions=list(state.actions),
        ))
    return out


def build_docket(store: Any | None = None, *, n_synthetic: int = 31, seed: int = 2026) -> list[Application]:
    rng = random.Random(seed)
    apps: list[Application] = _demo_cases(store) if store is not None else []
    for i in range(n_synthetic):
        lines, _records, _meta = _synth_dispute(rng, 100 + i)
        buyer, city, lang = rng.choice(BUYERS)
        days = int(rng.triangular(15, 240, 50))
        apps.append(Application(
            id=f"A-{101 + i}", seller=rng.choice(SELLERS), buyer=buyer, city=city, language=lang,
            days_overdue=days, lines=lines,
        ))
    return apps


ASSUMPTIONS = {
    "agree": 0.55,     # party confirms the bill / accepts the return
    "counter": 0.20,   # party offers a middle figure; the other side accepts it the next day
    "silent": 0.25,    # no reply after two reminders → item stays unanswered → panel
    "proof_arrives": 0.40,  # seller uploads a signed bilty / GSTR-2B for a held bill during the week
}


def simulate_week(apps: list[Application], *, seed: int = 7, assumptions: dict[str, float] | None = None) -> list[Application]:
    """Scripted replies with stated odds. Ledger changes still go through the engine, line by line."""
    a = {**ASSUMPTIONS, **(assumptions or {})}
    rng = random.Random(seed)
    out = []
    for app in apps:
        app = copy.deepcopy(app)
        lane = app.triage()["lane"]
        if lane == "panel" or not app.synthetic:  # demo cases are played live, not simulated
            out.append(app)
            continue
        for line in app.lines:
            if line.kind is Kind.INVOICE and line.buyer_amount is None and not line.time_barred:
                strong = any(p.name != "BILTY_UNSIGNED" for p in line.proof)
                if not strong:
                    if rng.random() < a["proof_arrives"]:
                        from ..ledger.engine import Proof
                        line.proof = {Proof.BILTY_SIGNED}
                        line.buyer_amount = line.seller_amount
                        app.log.append(f"Seller sent a signed bilty for {line.id}; buyer confirmed")
                    continue
                r = rng.random()
                if r < a["agree"]:
                    line.buyer_amount = line.seller_amount
                    app.log.append(f"Buyer confirmed {line.id} on WhatsApp")
                elif r < a["agree"] + a["silent"]:
                    app.log.append(f"No reply on {line.id} after 2 reminders")
                    app.escalated_reason = app.escalated_reason or "A party stopped replying after two reminders"
                else:
                    line.buyer_amount = line.seller_amount
                    app.log.append(f"Buyer confirmed {line.id} after a call-back")
            elif line.kind in (Kind.RETURN, Kind.CREDIT_NOTE) and line.seller_amount != line.buyer_amount:
                r = rng.random()
                if r < a["agree"]:
                    line.seller_amount = line.buyer_amount
                    app.log.append(f"Seller accepted return {line.id}")
                elif r < a["agree"] + a["counter"]:
                    mid = -((abs(line.buyer_amount or 0) // 2) // 10 * 10)
                    line.seller_amount = line.buyer_amount = mid
                    app.log.append(f"Both sides met halfway on {line.id} (₹{abs(mid):,})")
                else:
                    app.log.append(f"No reply on {line.id} after 2 reminders")
                    app.escalated_reason = app.escalated_reason or "A party stopped replying after two reminders"
        out.append(app)
    return out


def docket_payload(apps: list[Application], *, simulated: bool = False) -> dict[str, Any]:
    rows = [a.triage() for a in apps]
    lanes = {k: [r for r in rows if r["lane"] == k] for k in LANES}
    tot = {k: sum(r["ledger"][k] for r in rows) for k in ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")}
    return {
        "simulated_week": simulated,
        "assumptions": ASSUMPTIONS if simulated else None,
        "n": len(rows),
        "n_synthetic": sum(1 for r in rows if r["synthetic"]),
        "lanes": {k: {"label": LANES[k], "count": len(v), "claimed": sum(r["ledger"]["claimed"] for r in v), "items": v} for k, v in lanes.items()},
        "totals": tot,
        "questions_out": sum(r["questions"] for r in rows if r["lane"] == "ask"),
        "languages": sorted({r["language"] for r in rows}),
    }
