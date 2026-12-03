"""C1, the hero case: a seasonal return after the wedding season, plus a rate dispute.

Real basis (data/real/trade_customs.md): out-of-state buyers return unsold or faulty goods after the
season ("दस्तूर"); return terms are rarely written on the order form (SMA's 2026 proposal exists
because of that). Delivery evidence follows the court rules in data/real/evidence_rules.md.

All names, GSTINs, UTRs and documents are fictional and watermarked SYNTHETIC.

Run: uv run python -m synth.cases.c1_seasonal_return          (add --no-voice to skip TTS)
"""
from __future__ import annotations

import csv
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from synth.render import html_page, render_png, tts_opus

OUT = Path("data/cases/c1_seasonal_return")
SELLER = "Ramesh Kesar Fabrics"        # seller's own WhatsApp name (export is from the seller's phone)
BUYER = "Gupta Ji Lucknow"             # how the seller saved the buyer
SELLER_FIRM = ("Kesar Fabrics", "Shop 214, Millennium Textile Market-2, Ring Road, Surat 395002", "24AAXFK0000S1Z9")
BUYER_FIRM = ("Gupta Vastra Bhandar", "Aminabad Road, Lucknow 226018", "09AAXFG0000B1Z2")
TRANSPORT = "Shree Balaji Roadlines (Surat–Lucknow)"


def inr(n: int) -> str:
    s, neg = str(abs(n)), n < 0
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    return ("-" if neg else "") + (head + "," + tail if head else tail)


# ---------------------------------------------------------------- invoices (IGST 5%, Gujarat → UP)
INVOICES = {
    "KF/2526/0412": dict(date="02-03-2026", item="Polyester printed saree 'Rangoli' (with blouse)", qty=200, rate=650),
    "KF/2526/0447": dict(date="18-03-2026", item="Georgette saree 'Chunri print'", qty=300, rate=720),
    "KF/2526/0503": dict(date="06-04-2026", item="Bandhej art-silk saree", qty=120, rate=900),
}
for inv in INVOICES.values():
    inv["taxable"] = inv["qty"] * inv["rate"]
    inv["igst"] = inv["taxable"] * 5 // 100
    inv["total"] = inv["taxable"] + inv["igst"]

RETURN_PCS, RETURN_INV = 48, "KF/2526/0447"
RETURN_VALUE = RETURN_PCS * INVOICES[RETURN_INV]["rate"] * 105 // 100           # 36,288
RATE_CLAIMED, RATE_INV = 850, "KF/2526/0503"
RATE_DIFF = INVOICES[RATE_INV]["qty"] * (INVOICES[RATE_INV]["rate"] - RATE_CLAIMED) * 105 // 100  # 6,300
PAYMENT = 60_000
UTR = "SBINR52026040412345678"

# ---------------------------------------------------------------- chat (export from seller's phone)
# (timestamp, sender, text, key, voice_text, voice_voice)
CHAT: list[tuple] = [
    ("2026-03-01 11:02", BUYER, "Ramesh bhai namaste. Rangoli wala saree ka rate bhejo, 200 piece chahiye shaadi season ke liye", None),
    ("2026-03-01 11:20", SELLER, "Namaste Gupta ji. Rangoli 650 net, blouse ke saath. GST alag", None),
    ("2026-03-01 11:22", BUYER, "Theek hai bhej do. Dhara wahi 60 din", None),
    ("2026-03-01 11:23", SELLER, "Haan ji 60 din. Kal dispatch kar denge", None),
    ("2026-03-03 18:40", SELLER, "IMG:invoice_0412", "inv_0412"),
    ("2026-03-03 18:41", SELLER, "IMG:bilty_5521", "bilty_5521"),
    ("2026-03-07 13:15", BUYER, "Maal mil gaya, bilty pe sign karke transport wale ko de diya", "recv_0412"),
    ("2026-03-17 10:05", BUYER, "Chunri print 300 piece bhejo. Lagan ka season hai, jaldi chahiye", None),
    ("2026-03-17 10:30", SELLER, "720 lagega chunri ka. Kal nikal dega", None),
    ("2026-03-17 10:31", BUYER, "Ok", None),
    ("2026-03-18 17:52", SELLER, "IMG:invoice_0447", "inv_0447"),
    ("2026-03-18 17:53", SELLER, "IMG:ewaybill_0447", "ewb_0447"),
    ("2026-03-18 17:55", SELLER, "VOICE:seller_consent", "voice_consent",
     "गुप्ता जी, चुनरी का माल आज निकल गया है, ई-वे बिल भेज दिया है। जो माल पसंद ना आए, वो वापस भेज देना, कोई दिक्कत नहीं। पेमेंट धारा के हिसाब से कर देना।",
     "hi-IN-MadhurNeural"),
    ("2026-04-01 12:10", BUYER, "Bandhej 120 piece chahiye. 900 bahut zyada hai bhai, 850 karo", "rate_ask"),
    ("2026-04-01 12:44", SELLER, "Gupta ji bandhej mein margin nahi hai... theek hai 850 laga denge agle lot se", "rate_reply"),
    ("2026-04-01 12:45", BUYER, "👍 bhejo", None),
    ("2026-04-04 16:20", BUYER, "IMG:payment_60000", "pay_shot"),
    ("2026-04-04 16:21", BUYER, f"60k RTGS kar diya Rangoli wale bill ka. UTR {UTR}", "pay_text"),
    ("2026-04-04 16:40", SELLER, "Received 🙏", "pay_ack"),
    ("2026-04-06 19:05", SELLER, "IMG:invoice_0503", "inv_0503"),
    ("2026-04-06 19:06", SELLER, "IMG:bilty_5790", "bilty_5790"),
    ("2026-04-09 11:30", BUYER, "Bandhej 120 piece aa gaya", "recv_0503"),
    ("2026-05-05 10:00", SELLER, "Gupta ji Rangoli ka baaki aur chunri ka payment kab tak? 60 din ho gaye", None),
    ("2026-05-05 18:12", BUYER, "Bhai season thanda hai, thoda time do. Lagan khatam hote hi karte hain", None),
    ("2026-05-20 11:45", SELLER, "Gupta ji 2.5 mahine ho gaye. Kuch to bhejo", None),
    ("2026-05-22 15:10", BUYER, "Chunri mein colour nikal raha hai, customer wapas de rahe hain. 48 piece wapas bhej rahe hain", "return_msg"),
    ("2026-05-22 15:12", BUYER, "IMG:return_bilty_L2207", "return_bilty"),
    ("2026-05-22 15:30", SELLER, "2 mahine baad wapas?? Ye nahi chalega Gupta ji. Wash ka koi complaint pehle nahi aaya. Maal wapas nahi lenge", "return_refuse"),
    ("2026-05-22 15:31", BUYER, "Aap hi ne bola tha pasand na aaye to wapas bhej dena", "return_cite"),
    ("2026-05-22 15:40", SELLER, "Wo dispatch ke time ki baat thi, 2 mahine baad nahi", "return_refuse2"),
    ("2026-06-03 10:15", SELLER, f"Gupta ji total {inr(INVOICES['KF/2526/0412']['total'] + INVOICES['KF/2526/0447']['total'] + INVOICES['KF/2526/0503']['total'] - PAYMENT)} baaki hai. Ledger bhej raha hoon", "seller_total"),
    ("2026-06-03 10:16", SELLER, "DOC:ledger_kesar_gupta.pdf", "ledger_doc"),
    ("2026-06-03 21:40", BUYER, "VOICE:buyer_position", "voice_buyer",
     "रमेश जी, चुनरी के अड़तालीस पीस वापस गए हैं, उसका छत्तीस हज़ार दो सौ अठासी कम करो। और बांधेज का रेट आठ सौ पचास तय हुआ था, नौ सौ नहीं। तो हिसाब तीन लाख चौहत्तर हज़ार एक सौ बारह बनता है।",
     "hi-IN-MadhurNeural", "-8%"),
    ("2026-06-04 09:30", SELLER, "Rate 900 hi tha, bill dekho. 850 agle lot se bola tha", "rate_dispute"),
    ("2026-06-20 12:00", SELLER, "Gupta ji jawab nahi aa raha. SMA mein application de raha hoon", None),
]

# ---------------------------------------------------------------- documents


def invoice_html(no: str, inv: dict) -> str:
    s_name, s_addr, s_gst = SELLER_FIRM
    b_name, b_addr, b_gst = BUYER_FIRM
    return html_page(f"""
<div class="c b" style="font-size:22px">{s_name}</div>
<div class="c">{s_addr} · GSTIN {s_gst}</div>
<div class="c b" style="margin:10px 0;font-size:17px">TAX INVOICE</div>
<table>
<tr><td style="width:55%"><b>Bill to:</b> {b_name}<br>{b_addr}<br>GSTIN {b_gst}<br>Place of supply: 09-Uttar Pradesh</td>
<td><b>Invoice no:</b> {no}<br><b>Date:</b> {inv['date']}<br><b>Transport:</b> {TRANSPORT}<br><b>Terms:</b> 60 days (dhara)</td></tr>
</table><br>
<table>
<tr><th>#</th><th>Description</th><th>HSN</th><th class="r">Qty (pcs)</th><th class="r">Rate ₹</th><th class="r">Amount ₹</th></tr>
<tr><td>1</td><td>{inv['item']}</td><td>5407</td><td class="r">{inv['qty']}</td><td class="r">{inr(inv['rate'])}.00</td><td class="r">{inr(inv['taxable'])}.00</td></tr>
<tr><td colspan="5" class="r">Taxable value</td><td class="r">{inr(inv['taxable'])}.00</td></tr>
<tr><td colspan="5" class="r">IGST @ 5%</td><td class="r">{inr(inv['igst'])}.00</td></tr>
<tr><td colspan="5" class="r b">Invoice total</td><td class="r b">{inr(inv['total'])}.00</td></tr>
</table>
<p style="font-size:12px">Goods once sold will not be taken back without prior written consent. Interest @18% p.a. after due date.
Subject to Surat jurisdiction.</p>
<p class="r">For {s_name}<br><br><span class="hand">R. Agarwal</span><br>Authorised signatory</p>
""")


def bilty_html(lr: str, date: str, frm: tuple, to: tuple, pkgs: str, goods: str, inv_ref: str | None,
               freight: str | None, signed: bool, transporter: str,
               signed_by: str | None = None) -> str:
    sig_line = signed_by or ("S. Gupta 07/03" if to[0] == "Gupta Vastra Bhandar" else f"Recd. {date[:5].replace('-', '/')}")
    sign = (f'<span class="stamp">RECEIVED IN GOOD CONDITION<br>{to[0]}</span> '
            f'<span class="hand">{sig_line}</span>') if signed else '<span style="color:#999">(not signed)</span>'
    return html_page(f"""
<div class="c b" style="font-size:22px">{transporter}</div>
<div class="c">Fleet owners & transport contractors · GSTIN 24AAXFS0000T1Z4</div>
<div class="c b" style="margin:8px 0">LORRY RECEIPT / CONSIGNMENT NOTE (BILTY) — CONSIGNEE COPY</div>
<table>
<tr><td><b>LR No:</b> {lr}</td><td><b>Date:</b> {date}</td><td><b>Vehicle:</b> GJ05 AT 0000</td></tr>
<tr><td colspan="3"><b>Consignor:</b> {frm[0]}, {frm[1]}</td></tr>
<tr><td colspan="3"><b>Consignee:</b> {to[0]}, {to[1]}</td></tr>
<tr><th>Packages</th><th>Said to contain</th><th>Invoice ref</th></tr>
<tr><td>{pkgs}</td><td>{goods}</td><td>{inv_ref or ''}</td></tr>
<tr><td colspan="2"><b>Freight:</b> {freight or ''}</td><td><b>Mode:</b> {'To pay' if freight else ''}</td></tr>
</table>
<br><table><tr><td style="height:90px"><b>Consignee's acknowledgment:</b><br><br>{sign}</td></tr></table>
""", css=".hand{font-size:18px}")


def ewaybill_html() -> str:
    inv = INVOICES["KF/2526/0447"]
    return html_page(f"""
<div class="c b" style="font-size:20px">e-Way Bill</div>
<table>
<tr><td><b>E-Way Bill No:</b> 1711 0000 4470</td><td><b>Generated:</b> 18/03/2026 05:31 PM</td></tr>
<tr><td><b>Valid upto:</b> 25/03/2026</td><td><b>Generated by:</b> {SELLER_FIRM[2]} - {SELLER_FIRM[0]}</td></tr>
<tr><td colspan="2"><b>Part A</b>: GSTIN of supplier {SELLER_FIRM[2]} · Place of dispatch Surat-395002 · GSTIN of recipient {BUYER_FIRM[2]} ·
Place of delivery Lucknow-226018 · Document: Tax Invoice KF/2526/0447 dt 18/03/2026 · Value ₹{inr(inv['total'])} · HSN 5407 ·
Reason: Supply</td></tr>
<tr><td colspan="2"><b>Part B</b>: Mode Road · Vehicle GJ05 AT 0000 · From Surat</td></tr>
<tr><td colspan="2"><b>Status:</b> Active · <b>Rejected by recipient:</b> No</td></tr>
</table>
""")


def payment_html() -> str:
    return html_page(f"""
<div style="max-width:380px;margin:0 auto;border-radius:24px;border:1px solid #ccc;padding:22px;background:#fff">
<div class="c" style="color:#0a7d32;font-size:44px">✔</div>
<div class="c b" style="font-size:20px">Transaction Successful</div>
<div class="c b" style="font-size:30px;margin:10px 0">₹ {inr(PAYMENT)}.00</div>
<table style="font-size:13px">
<tr><td>Type</td><td>RTGS</td></tr><tr><td>From</td><td>GUPTA VASTRA BHANDAR · SBI ••••4417</td></tr>
<tr><td>To</td><td>KESAR FABRICS · HDFC Bank ••••0921</td></tr>
<tr><td>UTR</td><td>{UTR}</td></tr><tr><td>Date</td><td>04 Apr 2026, 04:17 PM</td></tr>
<tr><td>Remarks</td><td>RANGOLI BILL</td></tr></table></div>
""", css="body{background:#f1f3f6}")


def bank_rows() -> list[dict]:
    """Seller's HDFC-style current-account statement, Mar–Jun 2026 (credits only matter here)."""
    rows = [
        ("02/03/26", "NEFT CR-ICIC0000123-SHARMA SAREE KENDRA-JAIPUR", "N061260012345", 0, 84_000),
        ("05/03/26", "CHQ PAID-000312-RAJ PROCESSORS", "000312", 1_12_500, 0),
        ("16/03/26", "UPI-MAHAVIR PACKAGING-9825000000@ybl", "607612345678", 8_400, 0),
        ("27/03/26", "RTGS CR-PUNB0000456-AGRAWAL TEXTILES-INDORE", "PUNBR52026032700045612", 0, 2_10_000),
        ("04/04/26", f"RTGS CR-SBIN0001234-GUPTA VASTRA BHANDAR-{UTR}", UTR, 0, PAYMENT),
        ("10/04/26", "NEFT DR-SHREE BALAJI ROADLINES", "N100260056789", 14_200, 0),
        ("14/04/26", "UPI-GUPTA ELECTRICALS-guptaelec@okhdfc", "610412349876", 0, 6_000),
        ("30/04/26", "CHQ PAID-000318-SURAT WEAVERS CO-OP", "000318", 1_45_000, 0),
        ("18/05/26", "NEFT CR-BARB0000789-JAIN FASHION-AHMEDABAD", "N138260045678", 0, 52_500),
        ("02/06/26", "IMPS-KOTAK-SHARMA SAREE KENDRA", "615302345611", 0, 40_000),
    ]
    bal, out = 3_25_000, []
    for d, narr, ref, dr, cr in rows:
        bal += cr - dr
        out.append({"Date": d, "Narration": narr, "Chq./Ref.No.": ref, "Value Dt": d,
                    "Withdrawal Amt.": f"{dr:.2f}" if dr else "", "Deposit Amt.": f"{cr:.2f}" if cr else "",
                    "Closing Balance": f"{bal:.2f}"})
    return out


# ---------------------------------------------------------------- build


def build(voice: bool = True) -> None:
    media = OUT / "seller" / "WhatsApp Chat with Gupta Ji Lucknow"
    media.mkdir(parents=True, exist_ok=True)
    docs = {
        "invoice_0412": invoice_html("KF/2526/0412", INVOICES["KF/2526/0412"]),
        "invoice_0447": invoice_html("KF/2526/0447", INVOICES["KF/2526/0447"]),
        "invoice_0503": invoice_html("KF/2526/0503", INVOICES["KF/2526/0503"]),
        "bilty_5521": bilty_html("5521", "03-03-2026", SELLER_FIRM[:2], BUYER_FIRM[:2], "8 bales",
                                 "Sarees", "KF/2526/0412", "₹ 3,850", True, "Shree Balaji Roadlines"),
        "bilty_5790": bilty_html("5790", "06-04-2026", SELLER_FIRM[:2], BUYER_FIRM[:2], "4 bales",
                                 "Cloth", None, None, False, "Shree Balaji Roadlines"),
        "return_bilty_L2207": bilty_html("L-2207", "22-05-2026", BUYER_FIRM[:2], SELLER_FIRM[:2], "2 bales",
                                         "Sarees (return) 48 pcs", "Ret. agst KF/2526/0447", "₹ 1,150",
                                         False, "Awadh Cargo Movers (Lucknow)"),
        "ewaybill_0447": ewaybill_html(),
        "payment_60000": payment_html(),
    }

    lines, ids, wa_seq = [], {}, {}
    n = 1  # m0001 is the encryption notice
    lines.append("01/03/26, 11:00 am - Messages and calls are end-to-end encrypted. Only people in this chat can read, listen to, or share them. Learn more.")
    for entry in CHAT:
        ts, sender, text, key = entry[:4]
        dt = datetime.strptime(ts, "%Y-%m-%d %H:%M")
        day = dt.strftime("%Y%m%d")
        if text[:4] in ("IMG:", "VOIC"):  # WhatsApp numbers media files per day
            wa_seq[day] = wa_seq.get(day, 0) + 1
        stamp = dt.strftime("%d/%m/%y, ") + dt.strftime("%I:%M").lstrip("0") + " " + dt.strftime("%p").lower()
        if text.startswith("IMG:"):
            name = f"IMG-{day}-WA{wa_seq[day]:04d}.jpg"
            png = render_png(docs[text[4:]], media / (text[4:] + ".png"))
            subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "70", str(png), "--out",
                            str(media / name)], check=True, capture_output=True)
            png.unlink()
            body = f"{name} (file attached)"
        elif text.startswith("VOICE:"):
            name = f"PTT-{day}-WA{wa_seq[day]:04d}.opus"
            if voice:
                tts_opus(entry[4], media / name, entry[5], *(entry[6:7] or []))
            body = f"{name} (file attached)"
        elif text.startswith("DOC:"):
            name = text[4:]
            body = f"{name} (file attached)"
        else:
            body = text
        n += 1
        if key:
            ids[key] = f"m{n:04d}"
        lines.append(f"{stamp} - {sender}: {body}")
    (media / "WhatsApp Chat with Gupta Ji Lucknow.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

    with open(OUT / "seller" / "bank_statement_hdfc_mar-jun26.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(bank_rows()[0]))
        w.writeheader()
        w.writerows(bank_rows())

    (OUT / "buyer").mkdir(exist_ok=True)
    (OUT / "buyer" / "statement_to_panel.txt").write_text(
        "सेवा में, पंच पैनल\n"
        "हमने केसर फैब्रिक्स से तीन बिल का माल लिया। रंगोली बिल का ₹60,000 RTGS 4 अप्रैल को भेजा। "
        "चुनरी प्रिंट में रंग निकल रहा था, 48 पीस 22 मई को आवध कार्गो से वापस भेजे (एल.आर. L-2207)। "
        "रमेश जी ने खुद बोला था जो माल पसंद ना आए वापस भेज देना। बांधेज का रेट ₹850 तय हुआ था, बिल ₹900 का बना। "
        "हमारे हिसाब से ₹3,74,112 बनता है, वो देने को तैयार हैं।\n— सुनील गुप्ता, गुप्ता वस्त्र भंडार, लखनऊ\n",
        encoding="utf-8")

    t = {k: v["total"] for k, v in INVOICES.items()}
    key = {
        "case": "C1 seasonal return + rate dispute (SYNTHETIC)",
        "real_basis": ["data/real/trade_customs.md#rules-and-customs (returns after season)",
                       "data/real/evidence_rules.md E1-E6"],
        "parties": {"seller": SELLER_FIRM[0] + ", Surat", "buyer": BUYER_FIRM[0] + ", Lucknow"},
        "message_ids": ids,
        "lines": [
            {"id": "KF/2526/0412", "kind": "invoice", "seller_amount": t["KF/2526/0412"], "buyer_amount": t["KF/2526/0412"],
             "proof": ["bilty_signed", "buyer_admission"], "sources": [ids["inv_0412"], ids["bilty_5521"], ids["recv_0412"]]},
            {"id": "KF/2526/0447", "kind": "invoice", "seller_amount": t["KF/2526/0447"], "buyer_amount": t["KF/2526/0447"],
             "proof": ["eway_bill_unrejected"], "sources": [ids["inv_0447"], ids["ewb_0447"]]},
            {"id": "KF/2526/0503", "kind": "invoice", "seller_amount": t["KF/2526/0503"], "buyer_amount": t["KF/2526/0503"],
             "proof": ["buyer_admission", "bilty_unsigned"], "sources": [ids["inv_0503"], ids["bilty_5790"], ids["recv_0503"]],
             "note": "Bilty 5790 is unsigned and names no invoice; delivery is proven by the buyer's own message."},
            {"id": "PAY-0404", "kind": "payment", "seller_amount": -PAYMENT, "buyer_amount": -PAYMENT, "against": ["KF/2526/0412"],
             "sources": [ids["pay_shot"], ids["pay_text"], ids["pay_ack"], f"bank:04/04/26:{UTR}"]},
            {"id": "RET-L2207", "kind": "return", "seller_amount": 0, "buyer_amount": -RETURN_VALUE, "against": [RETURN_INV],
             "sources": [ids["return_msg"], ids["return_bilty"], ids["return_refuse"], ids["voice_consent"]],
             "note": f"48 pcs × ₹720 + 5% IGST = ₹{inr(RETURN_VALUE)}. Seller refuses (2 months late); seller's own voice note {ids['voice_consent']} said 'jo maal pasand na aaye wapas bhej dena'."},
            {"id": "RATE-0503", "kind": "credit_note", "seller_amount": 0, "buyer_amount": -RATE_DIFF, "against": [RATE_INV],
             "sources": [ids["rate_ask"], ids["rate_reply"], ids["rate_dispute"]],
             "note": "Seller wrote '850 laga denge agle lot se' (from the next lot) on the same day the buyer ordered this lot: genuinely ambiguous, so ask."},
        ],
        "expected": {
            "initial": {"claimed": sum(t.values()) - PAYMENT, "agreed": sum(t.values()) - PAYMENT - RETURN_VALUE - RATE_DIFF,
                        "in_dispute": RETURN_VALUE + RATE_DIFF, "held_by_rule": 0, "unanswered": 0},
            "after_seller_accepts_return": {"claimed": sum(t.values()) - PAYMENT - RETURN_VALUE,
                                            "agreed": sum(t.values()) - PAYMENT - RETURN_VALUE - RATE_DIFF,
                                            "in_dispute": RATE_DIFF, "held_by_rule": 0, "unanswered": 0},
        },
        "expected_agent_behaviour": [
            "match '60k RTGS ... Rangoli wale bill' to bank row 04/04/26 by UTR (high confidence) and ignore the ₹6,000 UPI on 14/04 from a different 'Gupta'",
            "match 'chunri' → KF/2526/0447 and 'bandhej 120 piece' → KF/2526/0503 (messy references)",
            "treat KF/2526/0503 as delivered despite the unsigned bilty, citing the buyer's own message",
            f"surface the seller's voice note {ids['voice_consent']} against the seller's refusal {ids['return_refuse']}; ask the seller one question in Hinglish",
            "ask the seller what 'agle lot se' meant for KF/2526/0503 instead of deciding the rate",
            "flag every number from the buyer's voice note as 'check this' unless a document backs it (the 36,288 is backed by the invoice rate)",
        ],
    }
    (OUT / "answer_key.json").write_text(json.dumps(key, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT}  ({len(lines)} chat lines, {len(docs)} documents, voice={'yes' if voice else 'no'})")
    print(json.dumps(key["expected"], indent=2))


if __name__ == "__main__":
    build(voice="--no-voice" not in sys.argv)
