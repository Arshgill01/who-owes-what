"""Case folder → typed, cited evidence (evidence.jsonl).

    chat text   → GLiNER2 facts (only trade-relevant messages, to save credits)
    voice note  → Whisper → text → GLiNER2 facts      (numbers flagged `from_voice`)
    photo/scan  → GLM-OCR → doc type → typed fields  (LightOnOCR-3 fallback)
    bank CSV    → rows as-is (deterministic)

Every record carries its source id (message id, file, CSV row) so every ledger line can cite it.
Run: uv run python -m who_owes_what.ingest.pipeline data/cases/c1_seasonal_return
"""
from __future__ import annotations

import csv
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..sie import cache
from .documents import labelled_amount, parse_line_items
from .normalize import amount, count
from .whatsapp import load_export

OCR, OCR_FALLBACK = "zai-org/GLM-OCR", "lightonai/LightOnOCR-3-4B"
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")
ASR, EXTRACT = "openai/whisper-large-v3-turbo", "fastino/gliner2-large-v1"

TRADE_WORDS = re.compile(
    r"\d|bill|payment|paisa|rtgs|neft|upi|utr|wapas|return|rate|taka|than|piece|pcs|maal|bilty|lr\b|dhara|"
    r"baaki|bheja|bhej|mila|aa gaya|माल|पेमेंट|वापस|रेट|बिल|ભાવ|માલ|પેમેન્ટ",
    re.IGNORECASE,
)

MESSAGE_SCHEMA = {"type": "object", "properties": {
    "invoice_number": {"type": "string"}, "amount": {"type": "string"}, "quantity": {"type": "string"},
    "rate": {"type": "string"}, "date": {"type": "string"}, "utr": {"type": "string"},
    "goods": {"type": "string"}, "lr_number": {"type": "string"},
}}

DOC_SCHEMAS = {
    # Invoice tables/totals are parsed deterministically by documents.py (GLiNER2 mislabels HSN/GST%).
    "invoice": {"invoice_number": "string", "invoice_date": "string", "seller": "string", "buyer": "string"},
    "credit_note": {"credit_note_number": "string", "invoice_reference": "string", "date": "string", "total_amount": "string"},
    "bilty": {"lr_number": "string", "date": "string", "consignor": "string", "consignee": "string",
              "packages": "string", "invoice_reference": "string", "freight": "string"},
    "eway_bill": {"eway_bill_number": "string", "document_number": "string", "value": "string",
                  "generated_on": "string"},
    "payment": {"amount": "string", "utr": "string", "date": "string", "payer": "string", "payee": "string"},
}
DOC_MARKERS = [  # (doc type, regex on OCR text): deterministic, checked in order
    ("eway_bill", r"e-?way bill"),
    ("credit_note", r"\bcredit\s+note\b"),
    ("bilty", r"lorry receipt|consignment note|\bbilty\b|\bLR No"),
    ("invoice", r"tax invoice|invoice no"),
    ("payment", r"transaction successful|\bUTR\b|paid successfully"),
]


@dataclass
class Evidence:
    id: str                      # m0012 | m0012/doc | bank:5 | file:statement_to_panel.txt
    party: str                   # seller | buyer (whose submission it came from)
    kind: str                    # message | voice | document | bank_row | statement
    timestamp: str | None
    sender: str | None
    text: str
    doc_type: str | None = None
    fields: dict = field(default_factory=dict)       # raw spans from the model
    values: dict = field(default_factory=dict)       # normalised ints where possible
    flags: list[str] = field(default_factory=list)   # from_voice, ocr_unreadable, check_this:<field>
    model: list[str] = field(default_factory=list)


def _schema(props: dict) -> dict:
    return {"type": "object", "properties": {k: {"type": v} for k, v in props.items()}}


def _facts(text: str, schema: dict) -> dict | None:
    """Typed fields from GLiNER2, or None if the call failed (caller flags it; we never guess)."""
    try:
        data = cache.extract(EXTRACT, {"text": text}, output_schema=schema).get("data") or {}
    except RuntimeError:
        # Serverless GLiNER2 sometimes errors when no field matches (e.g. "maal mil gaya, bilty pe sign
        # karke de diya"). Logged in docs/sie_findings.md.
        return None
    return {k: v for k, v in data.items() if v not in (None, "", [])}


def _values(fields: dict) -> dict:
    out = {}
    for k, v in fields.items():
        if k in ("amount", "rate", "taxable_value", "total_amount", "value", "freight"):
            if (n := amount(str(v))) is not None:
                out[k] = n
        elif k in ("quantity", "packages"):
            if (n := count(str(v))) is not None:
                out[k] = n
    return out


def _ocr(path: Path) -> tuple[str, str]:
    for model in (OCR, OCR_FALLBACK):
        r = cache.extract(model, {"images": [path]})
        text = "\n".join(e.get("text", "") for e in r.get("entities", []))
        if len(text.strip()) > 40:
            return text, model
    return "", OCR


def _parse_invoice(e: Evidence, text: str) -> None:
    """Populate invoice line items and totals deterministically; flag arithmetic mismatches."""
    items = parse_line_items(text)
    e.values["line_items"] = [asdict(i) for i in items]
    if not items or not all(i.consistent for i in items):
        e.flags.append("check_this:line_items")
    else:
        if len(items) == 1:
            e.values["quantity"] = items[0].qty
            e.values["rate"] = items[0].rate
        else:
            e.values["quantity"] = sum(i.qty for i in items if i.qty is not None)
        descs = [i.description for i in items if i.description]
        if descs:
            e.fields["goods"] = "; ".join(descs)
        else:
            e.flags.append("check_this:goods")

    taxable = labelled_amount(text, r"taxable\s+value")
    total = labelled_amount(text, r"(?:invoice|grand|net)\s+total")
    taxes = [v for lbl in (r"\bIGST\b", r"\bCGST\b", r"\bSGST\b") if (v := labelled_amount(text, lbl)) is not None]
    tax = sum(taxes) if taxes else None

    if taxable is not None:
        e.values["taxable_value"] = taxable
        if items and all(i.consistent for i in items) and sum(i.amount or 0 for i in items) != taxable:
            e.flags.append("check_this:taxable_value")
    else:
        e.flags.append("check_this:taxable_value")

    if tax is not None:
        e.values["tax"] = tax

    if total is not None:
        e.values["total_amount"] = total
        if taxable is not None and tax is not None and taxable + tax != total:
            e.flags.append("check_this:total_amount")
    else:
        e.flags.append("check_this:total_amount")

    if "invoice_number" not in e.fields:
        if m := re.search(r"invoice\s+no\.?:?\s*([A-Z0-9][A-Z0-9/_-]{2,})", text, re.I):
            e.fields["invoice_number"] = m.group(1)


def _doc(e: Evidence, path: Path) -> Evidence:
    text, model = _ocr(path)
    e.model.append(model)
    e.text = text
    if not text:
        e.flags.append("ocr_unreadable")
        return e
    e.doc_type = next((t for t, rx in DOC_MARKERS if re.search(rx, text, re.IGNORECASE)), "other")
    if e.doc_type in DOC_SCHEMAS:
        facts = _facts(text, _schema(DOC_SCHEMAS[e.doc_type]))
        e.fields = facts or {}
        e.model.append(EXTRACT)
        if facts is None:
            e.flags.append("extract_failed")
        e.values = _values(e.fields)
    # facts that are decided by plain rules, not a model
    if e.doc_type == "invoice":
        _parse_invoice(e, text)
    if e.doc_type == "credit_note":
        if (tot := labelled_amount(text, r"(?:credit\s+note\s+)?total|credit\s+amount")) is not None:
            e.values["total_amount"] = tot
        if "credit_note_number" not in e.fields:
            if cm := re.search(r"credit\s+note\s+no\.?:?\s*([A-Z0-9][A-Z0-9/_-]{2,})", text, re.I):
                e.fields["credit_note_number"] = cm.group(1)
        if "invoice_reference" not in e.fields:
            if im := re.search(r"against\s+invoice:?\s*([A-Z0-9][A-Z0-9/_-]{2,})", text, re.I):
                e.fields["invoice_reference"] = im.group(1)
    if e.doc_type == "bilty":
        signed = bool(re.search(r"received in good condition", text, re.I)) and "not signed" not in text.lower()
        e.values["consignee_signed"] = signed
    if e.doc_type == "eway_bill":
        m = re.search(r"rejected by recipient:?\s*(yes|no)", text, re.I)
        e.values["rejected_by_recipient"] = None if not m else m.group(1).lower() == "yes"
        if dm := re.search(r"document:\s*(?:tax\s+)?invoice\s+([A-Z0-9][A-Z0-9/_-]{2,})", text, re.I):
            e.fields["document_number"] = dm.group(1)
        if "generated_on" not in e.fields:
            if gm := re.search(r"generated:\s*([^\n]+)", text, re.I):
                e.fields["generated_on"] = gm.group(1).strip()
    for k in DOC_SCHEMAS.get(e.doc_type, {}):
        if k not in e.fields:
            e.flags.append(f"check_this:{k}")
    return e


def ingest(case_dir: str | Path) -> list[Evidence]:
    case_dir = Path(case_dir)
    out: list[Evidence] = []
    for party in ("seller", "buyer"):
        root = case_dir / party
        if not root.exists():
            continue
        for chat_dir in sorted(p.parent for p in root.rglob("WhatsApp Chat*.txt")):
            msgs, media = load_export(chat_dir)
            for m in msgs:
                if m.kind in ("system", "deleted", "omitted"):
                    continue
                e = Evidence(m.id, party, "message", m.timestamp.isoformat(), m.sender, m.text)
                if m.kind == "audio" and media and (media / m.attachment).exists():
                    r = cache.extract(ASR, {"audio": media / m.attachment})
                    e.kind, e.text = "voice", (r.get("data") or {}).get("text", "").strip()
                    e.model.append(ASR)
                    e.flags.append("from_voice")
                elif m.kind in ("image", "document") and media and (media / m.attachment).exists():
                    if m.attachment.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                        e = _doc(Evidence(f"{m.id}/doc", party, "document", e.timestamp, m.sender, ""),
                                 media / m.attachment)
                        if m.text:
                            e.fields["caption"] = m.text
                        out.append(e)
                        continue
                elif m.kind != "text":
                    e.flags.append(f"attachment_missing:{m.attachment}")
                if e.text and TRADE_WORDS.search(e.text):
                    facts = _facts(e.text, MESSAGE_SCHEMA)
                    e.fields = facts or {}
                    e.model.append(EXTRACT)
                    if facts is None:
                        e.flags.append("extract_failed")
                    e.values = _values(e.fields)
                out.append(e)
        # bills/bilties/receipts sent on their own (not inside a chat export), e.g. forwarded to the desk number
        for path in sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT):
            out.append(_doc(Evidence(f"file:{party}/{path.name}", party, "document", None, None, ""), path))
        # voice notes sent straight to the desk (rule 5: numbers in them still need a document)
        for path in sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() in (".opus", ".ogg", ".m4a", ".mp3", ".aac", ".wav")):
            r = cache.extract(ASR, {"audio": path})
            out.append(Evidence(f"file:{party}/{path.name}", party, "voice", None, None,
                                (r.get("data") or {}).get("text", "").strip(), flags=["from_voice"], model=[ASR]))
        for path in sorted(root.glob("*.pdf")):
            from .pdf import render_pdf_pages

            try:
                pages = render_pdf_pages(path, root / ".pdf_pages")
            except Exception:  # noqa: BLE001 - an unreadable PDF is flagged, never guessed
                pages = []
            if not pages:
                out.append(Evidence(f"file:{party}/{path.name}", party, "document", None, None, "", flags=["ocr_unreadable"]))
            for n, page in enumerate(pages, start=1):
                out.append(_doc(Evidence(f"file:{party}/{path.name}#p{n}", party, "document", None, None, ""), page))
        for i, path in enumerate(sorted(root.glob("*.csv"))):
            with open(path, newline="") as f:
                for n, row in enumerate(csv.DictReader(f), start=1):
                    cr = amount(row.get("Deposit Amt.") or "") or 0
                    dr = amount(row.get("Withdrawal Amt.") or "") or 0
                    out.append(Evidence(f"bank:{path.stem}:{n}", party, "bank_row", row.get("Date"), None,
                                        row.get("Narration", ""), values={"credit": cr, "debit": dr},
                                        fields={"ref": row.get("Chq./Ref.No.", "")}))
        for path in sorted(root.glob("*.txt")):
            text = path.read_text(encoding="utf-8")
            out.append(Evidence(f"file:{party}/{path.name}", party, "statement", None, None, text))
    return out


def main(case_dir: str) -> None:
    ev = ingest(case_dir)
    path = Path(case_dir) / "evidence.jsonl"
    path.write_text("".join(json.dumps(asdict(e), ensure_ascii=False) + "\n" for e in ev), encoding="utf-8")
    kinds: dict[str, int] = {}
    for e in ev:
        kinds[e.kind] = kinds.get(e.kind, 0) + 1
    print(f"{len(ev)} evidence records → {path}  {kinds}")


if __name__ == "__main__":
    main(sys.argv[1])
