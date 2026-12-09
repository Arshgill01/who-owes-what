"""Hisaab card: the ledger as one image a trader can read on a phone, in their own language.

The card is drawn from the deterministic ledger only (no model text on it), rendered HTML → PNG with
headless Chrome and cached by content under `.cache/cards/`. If Chrome is missing, `render_card` returns
None and the caller sends the same numbers as text instead.
"""
from __future__ import annotations

import hashlib
import html
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CACHE = ROOT / ".cache" / "cards"
CHROME_CANDIDATES = (
    os.environ.get("CHROME_BIN", ""),
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome", "chromium", "chromium-browser",
)

T = {  # label → language → text
    "title": {"hinglish": "Hisaab card", "hindi": "हिसाब कार्ड", "gujarati": "હિસાબ કાર્ડ", "english": "Account card"},
    "claimed": {"hinglish": "Kul daava", "hindi": "कुल दावा", "gujarati": "કુલ દાવો", "english": "Claimed"},
    "agreed": {"hinglish": "Dono maante hain", "hindi": "दोनों मानते हैं", "gujarati": "બંને માને છે", "english": "Agreed by both"},
    "in_dispute": {"hinglish": "Vivaad mein", "hindi": "विवाद में", "gujarati": "વિવાદમાં", "english": "In dispute"},
    "held_by_rule": {"hinglish": "Niyam se roka", "hindi": "नियम से रोका", "gujarati": "નિયમથી રોકાયેલ", "english": "Held by a rule"},
    "unanswered": {"hinglish": "Jawab baaki", "hindi": "जवाब बाकी", "gujarati": "જવાબ બાકી", "english": "No answer yet"},
    "bill": {"hinglish": "Bill", "hindi": "बिल", "gujarati": "બિલ", "english": "Bill"},
    "basis": {
        "hinglish": "Aapke bheje saboot ke hisaab se", "hindi": "आपके भेजे सबूत के हिसाब से",
        "gujarati": "તમે મોકલેલા પુરાવા પ્રમાણે", "english": "Based on the evidence received",
    },
    "both": {
        "hinglish": "Dono taraf ke saboot ke hisaab se", "hindi": "दोनों तरफ़ के सबूत के हिसाब से",
        "gujarati": "બંને પક્ષના પુરાવા પ્રમાણે", "english": "Based on both sides' evidence",
    },
    "foot": {
        "hinglish": "Har rakam ke peeche saboot hai (chat, bill, bank). Ye AI sahayak ka banaya hisaab hai — panch officer ki manzoori ke bina final nahi.",
        "hindi": "हर रकम के पीछे सबूत है (चैट, बिल, बैंक)। यह AI सहायक का बनाया हिसाब है — पंच अधिकारी की मंज़ूरी के बिना अंतिम नहीं।",
        "gujarati": "દરેક રકમ પાછળ પુરાવો છે (ચેટ, બિલ, બેંક). આ AI સહાયકે બનાવેલો હિસાબ છે — પંચ અધિકારીની મંજૂરી વગર અંતિમ નથી.",
        "english": "Every amount is backed by evidence (chat, bill, bank). Prepared by an AI assistant — not final until the panel officer approves.",
    },
    "status": {
        "agreed": {"hinglish": "Maana hua", "hindi": "माना हुआ", "gujarati": "માન્ય", "english": "Agreed"},
        "disputed": {"hinglish": "Vivaad", "hindi": "विवाद", "gujarati": "વિવાદ", "english": "Disputed"},
        "held_by_rule": {"hinglish": "Niyam se roka", "hindi": "नियम से रोका", "gujarati": "નિયમથી રોકાયેલ", "english": "Held by a rule"},
        "unanswered": {"hinglish": "Jawab baaki", "hindi": "जवाब बाकी", "gujarati": "જવાબ બાકી", "english": "No answer yet"},
    },
}


def label(key: str, language: str) -> str:
    d = T[key]
    return d.get(language) or d["hinglish"]


def inr(n: int | None) -> str:
    if n is None:
        return "—"
    s = str(abs(int(n)))
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        s = ",".join(parts) + "," + tail
    return ("−" if n < 0 else "") + "₹" + s


def card_html(hisaab: Any, *, language: str, desk: str, seller: str, buyer: str, ref: str,
              two_sided: bool, demo: bool) -> str:
    e = html.escape
    tiles = "".join(
        f'<div class="tile {k}"><span>{e(label(k, language))}</span><b>{inr(getattr(hisaab, k))}</b></div>'
        for k in ("agreed", "in_dispute", "held_by_rule", "unanswered") if getattr(hisaab, k) or k in ("agreed", "in_dispute")
    )
    rows = "".join(
        f'<tr class="{it.status.value}"><td class="id">{e(it.id)}</td><td class="r">{inr(it.seller_net)}</td>'
        f'<td class="r">{inr(it.buyer_net)}</td><td class="st"><i>{e(T["status"][it.status.value].get(language) or it.status.value)}</i></td></tr>'
        for it in hisaab.items[:7]
    )
    more = f'<tr><td colspan="4" class="more">+ {len(hisaab.items) - 7}</td></tr>' if len(hisaab.items) > 7 else ""
    total = hisaab.claimed or 1
    bar = "".join(f'<span class="{k}" style="flex-grow:{getattr(hisaab, k) / total:.4f}"></span>'
                  for k in ("agreed", "in_dispute", "held_by_rule", "unanswered"))
    stamp = '<div class="demo">DEMO DATA</div>' if demo else ""
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Newsreader:opsz,wght@6..72,500&family=Noto+Sans+Devanagari:wght@400;600&family=Noto+Sans+Gujarati:wght@400;600&family=Inter:wght@400;600&display=block" rel="stylesheet">
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:540px;height:675px;background:#2a1414;font-family:Inter,'Noto Sans Devanagari','Noto Sans Gujarati','Kohinoor Devanagari','Gujarati Sangam MN',sans-serif;color:#2b2118}}
.page{{position:absolute;inset:14px;background:#f6efdf;border-radius:6px;overflow:hidden;
  background-image:repeating-linear-gradient(#f6efdf 0 31px,#e7dcc4 31px 32px);}}
.page:before{{content:"";position:absolute;top:0;bottom:0;left:40px;border-left:2px solid #c9483a;box-shadow:4px 0 0 -2px #c9483a}}
.head{{position:relative;background:#7a1f1a;color:#f6efdf;padding:16px 22px 14px 56px}}
.head small{{font-size:11px;letter-spacing:.14em;text-transform:uppercase;opacity:.75}}
.head h1{{font-family:Newsreader,'Noto Sans Devanagari','Noto Sans Gujarati',serif;font-weight:500;font-size:28px;line-height:1.15;margin-top:2px}}
.head p{{font-size:13px;opacity:.9;margin-top:4px}}
.body{{position:relative;padding:14px 22px 0 56px}}
.basis{{font-size:12px;color:#7d6a55}}
.claim{{display:flex;align-items:baseline;gap:10px;margin-top:2px}}
.claim span{{font-size:13px;color:#7d6a55}} .claim b{{font-family:Newsreader,serif;font-size:34px;font-weight:500}}
.bar{{display:flex;height:8px;border-radius:4px;overflow:hidden;margin:8px 0 12px;background:#e2d6bd}}
.bar .agreed{{background:#3f8a5c}} .bar .in_dispute{{background:#c9483a}} .bar .held_by_rule{{background:#c98a2e}} .bar .unanswered{{background:#7b8794}}
.tiles{{display:grid;grid-template-columns:1fr 1fr;gap:8px}}
.tile{{background:rgba(255,255,255,.55);border:1px solid #e0d3b8;border-radius:6px;padding:7px 10px}}
.tile span{{display:block;font-size:12px;color:#6b5a47}} .tile b{{font-size:21px;font-weight:600}}
.tile.agreed b{{color:#2f7a4c}} .tile.in_dispute b{{color:#b23b2f}} .tile.held_by_rule b{{color:#a86c17}} .tile.unanswered b{{color:#5b6672}}
table{{width:100%;border-collapse:collapse;margin-top:12px;font-size:13px}}
th{{text-align:left;font-weight:600;font-size:11px;color:#7d6a55;padding:4px 0;border-bottom:1px solid #cdbd9c}}
td{{padding:5px 0;border-bottom:1px dashed #d8caaa}} .r{{text-align:right;font-variant-numeric:tabular-nums}} th.r{{text-align:right}}
td.id{{font-family:ui-monospace,Menlo,monospace;font-size:12px}}
td.st{{text-align:right}} td.st i{{font-style:normal;font-size:11px;padding:2px 7px;border-radius:9px;white-space:nowrap}}
tr.agreed i{{background:#dcefe2;color:#2f7a4c}} tr.disputed i{{background:#f6d9d4;color:#a3352a}}
tr.held_by_rule i{{background:#f5e3c4;color:#8f5a10}} tr.unanswered i{{background:#e3e7ec;color:#4d5864}}
.more{{font-size:12px;color:#7d6a55}}
.foot{{position:absolute;left:56px;right:22px;bottom:14px;font-size:11px;line-height:1.45;color:#6b5a47}}
.foot b{{color:#7a1f1a;font-family:ui-monospace,Menlo,monospace;font-weight:500}}
.demo{{position:absolute;right:-34px;top:96px;transform:rotate(35deg);background:#c9483a;color:#fff;font-size:10px;letter-spacing:.16em;padding:3px 40px;opacity:.85}}
</style></head><body><div class="page">
<div class="head"><small>{e(desk)}</small><h1>{e(label("title", language))}</h1><p>{e(seller)} → {e(buyer)}</p></div>
<div class="body">
<div class="basis">{e(label("both" if two_sided else "basis", language))}</div>
<div class="claim"><span>{e(label("claimed", language))}</span><b>{inr(hisaab.claimed)}</b></div>
<div class="bar">{bar}</div>
<div class="tiles">{tiles}</div>
<table><tr><th>{e(label("bill", language))}</th><th class="r">{e(seller.split()[0])}</th><th class="r">{e(buyer.split()[0])}</th><th></th></tr>{rows}{more}</table>
</div>
<div class="foot">{e(label("foot", language))}<br><b>{e(ref)}</b></div>{stamp}
</div></body></html>"""


def _chrome() -> str | None:
    for c in CHROME_CANDIDATES:
        if c and (Path(c).exists() or shutil.which(c)):
            return c if Path(c).exists() else shutil.which(c)
    return None


def render_card(hisaab: Any, *, language: str, desk: str, seller: str, buyer: str, ref: str,
                two_sided: bool = False, demo: bool = False) -> Path | None:
    """PNG path of the card (1080×1350), or None if it can't be rendered here."""
    doc = card_html(hisaab, language=language, desk=desk, seller=seller, buyer=buyer, ref=ref, two_sided=two_sided, demo=demo)
    out = CACHE / f"{hashlib.sha256(doc.encode()).hexdigest()[:20]}.png"
    if out.exists():
        return out
    chrome = _chrome()
    if not chrome:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "card.html"
        src.write_text(doc, encoding="utf-8")
        try:
            subprocess.run([chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
                            "--window-size=540,675", "--virtual-time-budget=4000", f"--screenshot={out}", src.as_uri()],
                           check=True, capture_output=True, timeout=60)
        except (subprocess.SubprocessError, OSError):
            return None
    return out if out.exists() else None
