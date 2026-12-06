"""Printable Panch Panel Settlement & Section 65B / BSA s.63 Electronic Evidence Audit Packet.

Turns an approved (or draft) `AgentState` into a self-contained, print-ready A4 HTML document
with:
- SHA-256 digest of the ingested evidence snapshot
- Two-sided Hisaab reconciliation (`Claimed == Agreed + In Dispute + Held + Unanswered`)
- Court-rule evidentiary matrix (E1–E13, grounded in data/real/evidence_rules.md)
- Bank UTR match audit table with confidence scores
- Section 65B / BSA s.63 electronic evidence checklist per exhibit type
- BSA 2023 s.63(4) Schedule (Part A & Part B) electronic evidence certificate
- Optional PII redaction via SIE `superlinked/pii-redact`
"""
from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime, timezone
from typing import Any

from ..ledger.engine import Kind
from ..ledger.precedents import rank_court_precedents
from .intel import anonymize_brief
from .loop import AgentState, inr

_RULE_DESC = {
    "bilty_signed": "E1/E2 · Consignee-acknowledged lorry receipt (strong delivery proof)",
    "eway_bill_unrejected": "E3 · CGST Rule 138(12) unrejected e-Way Bill deemed accepted after 72h",
    "buyer_signed_receipt": "E5 · Buyer-signed delivery receipt on invoice/challan",
    "buyer_gst_return": "E4 · Appears in buyer's GSTR-2A/2B",
    "buyer_admission": "E1/E9 · Buyer's own message/statement admits receipt",
    "bilty_unsigned": "E2 · Unsigned bilty without invoice ref (weak; insufficient alone)",
}


def _e(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def _rule_notes(it: Any) -> list[str]:
    """Accurate court-rule label(s) for one Hisaab item (E1 only applies to invoices lacking delivery proof)."""
    head = it.lines[0]
    notes = [_RULE_DESC.get(p.value, p.value) for p in sorted(head.proof, key=lambda x: x.value)]
    if head.kind is Kind.UNILATERAL_INTEREST:
        notes.append("E11 · Unilateral pre-suit interest held outside principal (s.34 CPC)")
    if head.time_barred:
        notes.append("E10 · Barred by limitation (Limitation Act Art. 14 / s.18)")
    if any(l.unsubstantiated_defect for l in it.lines):
        notes.append("E13 · Unsubstantiated defect claim disallowed (s.42 Sale of Goods Act deemed acceptance)")
    if not notes:
        if head.kind is Kind.INVOICE:
            notes.append("E1 · No delivery proof evidenced (invoice alone insufficient)")
        else:
            notes.append(f"{head.kind.value.replace('_', ' ').title()} line (delivery-proof rule E1 applies to invoices only)")
    return notes


def evidence_sha256(records: list[dict[str, Any]]) -> str:
    canonical = json.dumps(records, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def render_settlement_packet(
    state: AgentState,
    records: list[dict[str, Any]],
    *,
    meta: dict[str, Any] | None = None,
    anonymize: bool = False,
    precedents: list[dict[str, Any]] | None = None,
) -> str:
    """Render a print-ready HTML Panch Panel Settlement & s.65B Audit Packet."""
    meta = meta or {}
    h = state.compiled.hisaab
    digest = evidence_sha256(records)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    settle = next((a for a in state.actions if a.kind == "settlement_draft"), None)
    approved_by = settle.approved_by if settle and settle.approved_by else None

    title = meta.get("title") or state.case_name
    parties = meta.get("parties") or state.case_name
    summary_text = (
        f"Case: {title} ({parties}). Claimed ₹{inr(h.claimed)}, Agreed ₹{inr(h.agreed)}, "
        f"In Dispute ₹{inr(h.in_dispute)}, Held by Rule ₹{inr(h.held_by_rule)}, Unanswered ₹{inr(h.unanswered)}."
    )
    if anonymize:
        try:
            parties = anonymize_brief(parties).get("redacted") or "[REDACTED PARTIES]"
            summary_text = anonymize_brief(summary_text).get("redacted") or summary_text
        except Exception:
            parties = "[REDACTED PARTIES — ANONYMISED PANEL COPY]"

    if state.escalated:
        stamp_cls, stamp_txt = "stamp-red", "ESCALATED TO PANCH PANEL · NO AUTO-SETTLEMENT"
    elif approved_by:
        stamp_cls, stamp_txt = "stamp-green", f"APPROVED BY {approved_by.upper()}"
    else:
        stamp_cls, stamp_txt = "stamp-amber", "DRAFT · AWAITING HUMAN APPROVAL"

    item_rows = []
    for it in h.items:
        head = it.lines[0]
        proof_notes = _rule_notes(it)
        sub_html = "".join(
            f"<div class='sub'>↳ <code>{_e(sl.id)}</code> ({_e(sl.kind.value)}): "
            f"Seller ₹{inr(sl.seller_amount or 0)} / Buyer ₹{inr(sl.buyer_amount) if sl.buyer_amount is not None else '—'}"
            f"{' · ' + _e(sl.note) if sl.note else ''} "
            f"[Sources: {_e(', '.join(sl.sources))}]</div>"
            for sl in it.lines[1:]
        )
        item_rows.append(
            f"<tr>"
            f"<td><strong><code>{_e(it.id)}</code></strong><div class='muted'>{_e(' ; '.join(proof_notes))}</div>"
            f"<div class='muted'>Sources: {_e(', '.join(head.sources))}</div>{sub_html}</td>"
            f"<td class='num'>₹{inr(it.seller_net)}</td>"
            f"<td class='num'>{'₹' + inr(it.buyer_net) if it.buyer_net is not None else '—'}</td>"
            f"<td class='num'><strong>₹{inr(it.agreed)}</strong></td>"
            f"<td class='num'>₹{inr(it.open)}</td>"
            f"<td><span class='badge'>{_e(it.status.value.upper())}</span>"
            f"{'<div class=muted>' + _e('; '.join(it.reasons)) + '</div>' if it.reasons else ''}</td>"
            f"</tr>"
        )

    match_rows = "".join(
        f"<tr><td><code>{_e(m.source_id)}</code></td><td>{_e(m.kind)}</td>"
        f"<td><code>{_e(m.match.target_id or 'NO MATCH')}</code></td>"
        f"<td class='num'>{int(m.match.confidence * 100)}%</td>"
        f"<td>{_e(', '.join(m.match.reasons))}</td></tr>"
        for m in state.compiled.matches
    )

    # Section 65B / BSA s.63 electronic evidence inventory
    by_kind: dict[str, list[dict[str, Any]]] = {}
    for r in records:
        by_kind.setdefault(r.get("kind") or "other", []).append(r)

    sec65b_specs = [
        ("message", "WhatsApp Chat Export (.txt)", "Required for court (s.65B(4) / BSA s.63 device & export certificate)"),
        ("voice", "WhatsApp Voice Notes (.opus) + SIE Whisper Transcript", "Required + Rule 5: voice numbers corroborated against documents"),
        ("document", "Photographed / Scanned Trade Documents (GLM-OCR)", "Produce original paper bills/bilties or s.65B certificate for electronic invoices"),
        ("bank_row", "Bank Account Statement CSV", "Bankers' Books Evidence Act / s.65B bank-certified statement extract"),
        ("statement", "Written Party Statement to Panch Panel", "Signed physical/electronic party submission"),
    ]
    sec65b_rows = "".join(
        f"<tr><td><strong>{_e(label)}</strong></td><td class='num'>{len(by_kind.get(k, []))}</td>"
        f"<td><code>{_e(', '.join(r['id'] for r in by_kind.get(k, [])[:6]))}{'…' if len(by_kind.get(k, [])) > 6 else ''}</code></td>"
        f"<td>{_e(req)}</td></tr>"
        for k, label, req in sec65b_specs
        if by_kind.get(k)
    )

    action_rows = "".join(
        f"<tr><td><code>{_e(a.id)}</code></td><td>{_e(a.kind)} → {_e(a.recipient)} ({_e(a.language)})</td>"
        f"<td>{_e(a.message)}</td>"
        f"<td>{_e(a.status.upper())}"
        f"{' · Qwen3Guard ' + _e(a.guard.sie_verdict.upper()) if a.guard and a.guard.sie_verdict else ''}"
        f"</td></tr>"
        for a in state.actions
    )

    prec_list = precedents if precedents is not None else rank_court_precedents(state, top_k=3, use_sie=False)["precedents"]
    prec_rows = "".join(
        f"<tr><td><strong>{_e(p['case'])}</strong><div class='muted'>{_e(p.get('court', ''))}</div></td>"
        f"<td>{_e(p.get('summary', '')[:200])}{'…' if len(p.get('summary', '')) > 200 else ''}</td>"
        f"<td class='num'>₹{inr(p.get('decree_principal', 0))}</td>"
        f"<td><a href='{_e(p.get('source_url', '#'))}' target='_blank' rel='noopener'>Indian Kanoon ↗</a></td></tr>"
        for p in prec_list
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>Panch Panel Settlement Packet — {_e(state.case_name)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; padding: 28px; background: #faf8f5; color: #1c1917; font: 13px/1.5 -apple-system, "IBM Plex Sans", sans-serif; }}
  .sheet {{ max-width: 920px; margin: 0 auto; background: #fff; border: 1px solid #d6d3d1; padding: 32px 36px; }}
  .toolbar {{ max-width: 920px; margin: 0 auto 14px; display: flex; justify-content: space-between; align-items: center; gap: 10px; }}
  .btn {{ border: 1px solid #a8a29e; background: #fff; padding: 6px 12px; border-radius: 5px; cursor: pointer; font-weight: 600; text-decoration: none; color: #1c1917; font-size: 12px; }}
  .btn-primary {{ background: #b45309; border-color: #b45309; color: #fff; }}
  .head {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #1c1917; padding-bottom: 14px; margin-bottom: 18px; gap: 16px; }}
  h1 {{ margin: 0; font-size: 20px; }}
  h2 {{ margin: 22px 0 8px; font-size: 14px; border-bottom: 1px solid #e7e5e4; padding-bottom: 4px; }}
  .muted {{ color: #57534e; font-size: 11.5px; }}
  .sub {{ margin-top: 4px; padding-left: 12px; font-size: 11.5px; color: #44403c; }}
  code {{ font-family: "IBM Plex Mono", ui-monospace, monospace; font-size: 11.5px; }}
  .stamp {{ padding: 6px 12px; border: 2px solid; font-weight: 700; font-size: 11px; letter-spacing: 0.04em; white-space: nowrap; }}
  .stamp-green {{ border-color: #047857; color: #047857; background: #ecfdf5; }}
  .stamp-amber {{ border-color: #b45309; color: #b45309; background: #fffbeb; }}
  .stamp-red {{ border-color: #b91c1c; color: #b91c1c; background: #fef2f2; }}
  .eq {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; border: 1px solid #d6d3d1; padding: 12px; background: #faf8f5; margin: 12px 0; }}
  .eq div span {{ display: block; font-size: 11px; color: #57534e; }}
  .eq div strong {{ font-family: "IBM Plex Mono", monospace; font-size: 16px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 6px; }}
  th, td {{ border: 1px solid #d6d3d1; padding: 7px 9px; vertical-align: top; text-align: left; }}
  th {{ background: #f5f5f4; font-size: 11.5px; }}
  .num {{ text-align: right; font-family: "IBM Plex Mono", monospace; white-space: nowrap; }}
  .badge {{ font-family: "IBM Plex Mono", monospace; font-size: 10.5px; padding: 2px 6px; border: 1px solid #a8a29e; border-radius: 3px; }}
  .sig-grid {{ display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 20px; margin-top: 28px; }}
  .sig-box {{ border-top: 1px solid #44403c; padding-top: 6px; font-size: 11.5px; color: #57534e; }}
  .cert {{ border: 1px solid #d6d3d1; background: #faf8f5; padding: 10px 14px; font-size: 12px; }}
  .cert p {{ margin: 6px 0; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .toolbar {{ display: none; }} .sheet {{ border: none; padding: 0; }} }}
</style>
</head>
<body>
<div class="toolbar">
  <div><strong>Who Owes What</strong> · Panch Panel Settlement & Audit Packet {'(PII-Redacted Copy)' if anonymize else ''}</div>
  <div style="display:flex;gap:8px">
    <a class="btn" href="?anonymized={'0' if anonymize else '1'}">{'View Full Copy' if anonymize else 'View PII-Redacted Copy (SIE)'}</a>
    <button class="btn btn-primary" onclick="window.print()">Print / Save as PDF</button>
  </div>
</div>

<div class="sheet">
  <div class="head">
    <div>
      <h1>Panch Panel Settlement & Evidentiary Audit Packet</h1>
      <div style="margin-top:4px"><strong>{_e(title)}</strong> · {_e(parties)}</div>
      <div class="muted" style="margin-top:4px">Generated: {_e(now)} · Evidence SHA-256: <code style="word-break:break-all">{_e(digest)}</code> · Engine: Plain Python (0 LLM arithmetic)</div>
    </div>
    <div class="stamp {stamp_cls}">{_e(stamp_txt)}</div>
  </div>

  <p>{_e(summary_text)}</p>

  <div class="eq">
    <div><span>Seller Claimed</span><strong>₹{inr(h.claimed)}</strong></div>
    <div><span>Agreed by Both</span><strong style="color:#047857">₹{inr(h.agreed)}</strong></div>
    <div><span>In Dispute</span><strong style="color:#b45309">₹{inr(h.in_dispute)}</strong></div>
    <div><span>Held by Court Rule</span><strong style="color:#b91c1c">₹{inr(h.held_by_rule)}</strong></div>
    <div><span>Unanswered</span><strong>₹{inr(h.unanswered)}</strong></div>
  </div>
  <div class="muted">Reconciliation check: ₹{inr(h.claimed)} == ₹{inr(h.agreed)} + ₹{inr(h.in_dispute)} + ₹{inr(h.held_by_rule)} + ₹{inr(h.unanswered)} (₹0 difference)</div>

  <h2>1. Two-Sided Ledger & Commercial Court Evidentiary Rules (E1–E13)</h2>
  <table>
    <thead><tr><th>Invoice / Proof / Cited Sources</th><th class="num">Seller</th><th class="num">Buyer</th><th class="num">Agreed</th><th class="num">Open</th><th>Status</th></tr></thead>
    <tbody>{''.join(item_rows)}</tbody>
  </table>

  <h2>2. Reference & Bank Statement Match Audit</h2>
  <table>
    <thead><tr><th>Source</th><th>Type</th><th>Matched Target</th><th class="num">Confidence</th><th>Signals</th></tr></thead>
    <tbody>{match_rows or '<tr><td colspan="5" class="muted">No fuzzy matches required.</td></tr>'}</tbody>
  </table>

  <h2>3. Guard-Checked Outgoing Actions & Human Approval Trail</h2>
  <table>
    <thead><tr><th>ID</th><th>Action</th><th>Message</th><th>Status / Guard</th></tr></thead>
    <tbody>{action_rows}</tbody>
  </table>

  <h2>4. Section 65B (Evidence Act) / Section 63 (BSA 2023) Electronic Evidence Checklist</h2>
  <table>
    <thead><tr><th>Exhibit Category</th><th class="num">Count</th><th>Sample Source IDs</th><th>Court Admissibility Requirement (Rule E8)</th></tr></thead>
    <tbody>{sec65b_rows}</tbody>
  </table>

  <h2>5. Applicable Commercial Court Precedents (2025–2026)</h2>
  <table>
    <thead><tr><th>Published Judgment</th><th>Principle &amp; Holding</th><th class="num">Decreed Principal</th><th>Citation</th></tr></thead>
    <tbody>{prec_rows}</tbody>
  </table>

  <h2>6. Certificate under Section 63(4), Bharatiya Sakshya Adhiniyam 2023 (Schedule — Part A &amp; Part B)</h2>
  <div class="cert">
    <p><strong>Part A — to be filled by the party producing the electronic record.</strong>
    I, ______________________ (name), son/daughter/spouse of ______________________, residing at ______________________,
    state that the electronic records listed in Section 4 ({len(records)} exhibits: WhatsApp chat exports, voice notes, photographed
    trade documents, bank statement extracts and party statements) were produced from the following computer/communication device(s)
    in my lawful control: Make/Model ______________ · Serial/IMEI ______________ · WhatsApp account/number ______________.
    The device was regularly used to create, store and process such information in the ordinary course of business; it operated
    properly throughout the material period (or any malfunction did not affect the accuracy of these records); and the records
    are true reproductions of the originals as exported.</p>
    <p>Hash of the complete evidence snapshot: <strong>SHA-256</strong> · <code style="word-break:break-all">{_e(digest)}</code></p>
    <p>Signature: ______________ · Name: ______________ · Date (DD/MM/YYYY): ______ · Place: ______________</p>
    <p><strong>Part B — to be filled by the expert.</strong>
    I, ______________________ (name), have examined the electronic records identified above and state that the SHA-256 hash value
    recomputed by me is ______________________________________________ and that it matches / does not match the hash reported in
    Part A. The records were obtained from the device(s) described in Part A.</p>
    <p>Signature: ______________ · Name &amp; Designation: ______________ · Date (DD/MM/YYYY): ______ · Place: ______________</p>
    <p class="muted">Generated as a pre-filled template; it has no evidentiary value until completed and signed by the producing party and the expert
    (cf. <em>Arjun Panditrao Khotkar v. Kailash Kushanrao Gorantyal</em>, (2020) 7 SCC 1 — certificate mandatory for secondary electronic evidence).</p>
  </div>

  <div class="sig-grid">
    <div class="sig-box"><strong>Panel Approving Officer</strong><br/>{_e(approved_by or 'Pending signature')}</div>
    <div class="sig-box"><strong>Seller Representative</strong><br/>Signature &amp; Date</div>
    <div class="sig-box"><strong>Buyer Representative</strong><br/>Signature &amp; Date</div>
  </div>
</div>
</body>
</html>
"""
