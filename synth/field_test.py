"""Field test: disputes whose WhatsApp talk was written by a different author (an SIE model), not by us.

Why: C1–C5 were written by the same people who wrote the compiler, so it could be tuned to our own
phrasing. Here the *facts* of each dispute are drawn at random and the true ledger is fixed from them
before anything runs; the *talk* is written beat by beat by Gemma-4 on SIE in the buyer's language
(Hinglish, Hindi or Gujarati), with only the numbers and bill ids pinned. Bills and bilties are rendered
as watermarked phone photos. The case then goes through the same path as a chat forwarded to the desk:
OCR → extraction → compile → ledger. We score the buckets against the truth.

Truth semantics (the same accounting the demo cases use; see docs/synthetic_spec.md):
  invoice total = qty × rate × 1.05 (IGST 5%); seller_net = total − payment against it
  buyer accepts            → agreed
  buyer claims rate r'     → disputed by qty × (rate − r') × 1.05
  buyer returned k pieces, seller refuses → disputed by k × rate × 1.05
  buyer silent, bilty signed   → no answer yet
  buyer silent, bilty unsigned → held by a rule (no proof of delivery)

Splits: dev seeds 1–8 (allowed to look at failures and fix the compiler in general ways), test seeds
101–108 (run once, after fixes are frozen). Every document is SYNTHETIC-watermarked.

Run:  uv run python -m synth.field_test --split dev [--build-only]
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path

from synth.cases.build_c2_to_c5 import _inv_html
from synth.cases.c1_seasonal_return import bilty_html, inr
from synth.degrade import phone_photo
from synth.render import render_png
from who_owes_what.sie import cache as sie_cache

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "cases" / "field_test"
RESULTS = ROOT / "data"
AUTHOR = "google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec"
SPLITS = {"dev": list(range(1, 9)), "test": list(range(101, 109))}

SELLERS = [("Mahavir Prints", "Ramesh"), ("Ambika Synthetics", "Dinesh"), ("Rajhans Creation", "Paresh"),
           ("Om Sai Textiles", "Sanjay"), ("Vrundavan Silk", "Kishor"), ("Gokul Weaves", "Hitesh"),
           ("Jai Ambe Fab", "Bharat"), ("Laxmipati Fab", "Mukesh")]
BUYERS = [("Jain Saree Kendra", "Indore", "Madhya Pradesh", "hindi", "Jain ji"),
          ("Verma Creations", "Delhi", "Delhi", "hinglish", "Verma ji"),
          ("Sharma Cloth Store", "Kanpur", "Uttar Pradesh", "hindi", "Sharma ji"),
          ("Bansal Textiles", "Ludhiana", "Punjab", "hinglish", "Bansal ji"),
          ("Shah Fashion", "Rajkot", "Gujarat", "gujarati", "Shah bhai"),
          ("Desai Vastra", "Vadodara", "Gujarat", "gujarati", "Desai bhai"),
          ("Agrawal Saree Centre", "Raipur", "Chhattisgarh", "hindi", "Agrawal ji"),
          ("Khanna Garments", "Amritsar", "Punjab", "hinglish", "Khanna ji")]
GOODS = ["Georgette Saree", "Chiffon Dupatta", "Crepe Saree", "Rayon Kurti Fabric", "Banarasi Silk Saree", "Printed Lehenga Fabric"]
TRANSPORT = ["Shree Balaji Roadlines", "Jai Mata Di Cargo", "VRL Logistics", "Gati Surface"]
LANG_NOTE = {
    "hinglish": "romanised Hindi mixed with English (Hinglish), as Indian traders type on WhatsApp",
    "hindi": "Hindi in Devanagari script (numbers and bill ids may stay in English digits)",
    "gujarati": "Gujarati in Gujarati script, or romanised Gujarati mixed with Hindi, as Surat/Saurashtra traders type",
}


def gst(x: int) -> int:
    return x * 105 // 100


def make_scenario(seed: int) -> dict:
    r = random.Random(seed)
    seller, owner = r.choice(SELLERS)
    buyer, city, state, lang, addr = r.choice(BUYERS)
    n = r.choice([2, 2, 3])
    prefix = "".join(w[0] for w in seller.split()[:2]).upper()
    start = date(2026, 4, 1) + timedelta(days=r.randint(0, 60))
    stances = ["accepts", "rate", "return", "silent"]
    invoices = []
    for i in range(n):
        qty, rate = r.choice([60, 80, 100, 120, 140, 160, 200]), r.choice(range(450, 1250, 50))
        stance = r.choice(stances)
        signed = r.random() < (0.35 if stance == "silent" else 0.6)
        inv = {"no": f"{prefix}/2627/{r.randint(100, 899):04d}", "date": (start + timedelta(days=12 * i)).isoformat(),
               "goods": r.choice(GOODS), "qty": qty, "rate": rate, "total": gst(qty * rate), "signed": signed,
               "lr": str(r.randint(4000, 9999)), "transport": r.choice(TRANSPORT), "stance": stance}
        if stance == "rate":
            inv["claimed_rate"] = rate - r.choice([25, 50, 100])
        if stance == "return":
            inv["return_qty"] = r.choice([12, 20, 24, 30, 36, 40])
            inv["return_lr"] = f"L-{r.randint(1000, 9999)}"
        if stance in ("accepts", "rate") and r.random() < 0.5:
            inv["payment"] = max(10000, (inv["total"] * r.choice([30, 40, 50]) // 100) // 5000 * 5000)
            inv["utr"] = f"{r.choice(['SBIN', 'HDFC', 'PUNB', 'BARB'])}R5{r.randint(10**15, 10**16 - 1)}"
        invoices.append(inv)
    return {"id": f"ft{seed:03d}", "seed": seed, "seller": seller, "owner": owner, "buyer": buyer, "city": city,
            "state": state, "language": lang, "addr": addr, "invoices": invoices}


def truth(s: dict) -> dict:
    out = {"claimed": 0, "agreed": 0, "in_dispute": 0, "held_by_rule": 0, "unanswered": 0, "items": {}}
    for inv in s["invoices"]:
        net = inv["total"] - inv.get("payment", 0)
        st = inv["stance"]
        if st == "accepts":
            status, agreed, gap = "agreed", net, 0
        elif st == "rate":
            gap = gst(inv["qty"] * (inv["rate"] - inv["claimed_rate"]))
            status, agreed = "disputed", net - gap
        elif st == "return":
            gap = gst(inv["return_qty"] * inv["rate"])
            status, agreed = "disputed", net - gap
        elif inv["signed"]:
            status, agreed, gap = "unanswered", 0, net
        else:
            status, agreed, gap = "held_by_rule", 0, net
        out["claimed"] += net
        out["agreed"] += agreed
        bucket = {"disputed": "in_dispute", "unanswered": "unanswered", "held_by_rule": "held_by_rule"}.get(status)
        if bucket:
            out[bucket] += gap
        out["items"][inv["no"]] = {"status": status, "seller_net": net, "agreed": agreed, "open": gap}
    return out


# ── the talk, beat by beat ───────────────────────────────────────────────────────────────────────────
def beats(s: dict) -> list[dict]:
    """Ordered beats: who speaks, what they must say, which tokens must appear verbatim, photos to attach."""
    out: list[dict] = []
    for inv in s["invoices"]:
        d0 = date.fromisoformat(inv["date"])
        out.append({"day": d0, "who": "seller", "imgs": [f"inv_{inv['no']}", f"lr_{inv['no']}"],
                    "say": f"Tell {s['addr']} the goods for bill {inv['no']} ({inv['qty']} pcs {inv['goods']}) are dispatched by {inv['transport']}, LR {inv['lr']}; bill and bilty photos attached.",
                    "must": [inv["no"]]})
        st = inv["stance"]
        if st == "accepts":
            out.append({"day": d0 + timedelta(days=6), "who": "buyer", "say": f"Confirm that the goods of bill {inv['no']} were received and the bill amount is fine.", "must": [inv["no"]]})
        elif st == "rate":
            out.append({"day": d0 + timedelta(days=6), "who": "buyer",
                        "say": f"Goods of bill {inv['no']} received, but the rate agreed was ₹{inv['claimed_rate']} per piece, not ₹{inv['rate']} as billed. Ask for the bill to be corrected.",
                        "must": [inv["no"], str(inv["claimed_rate"]), str(inv["rate"])]})
            out.append({"day": d0 + timedelta(days=7), "who": "seller", "say": f"Insist the rate for bill {inv['no']} was ₹{inv['rate']}, as billed.", "must": [str(inv["rate"])]})
        elif st == "return":
            out.append({"day": d0 + timedelta(days=20), "who": "buyer",
                        "say": f"Say {inv['return_qty']} pieces from bill {inv['no']} had a defect (colour bleeding / damaged), so you returned those {inv['return_qty']} pieces by transport, LR {inv['return_lr']}; ask for a credit.",
                        "must": [inv["no"], str(inv["return_qty"])]})
            out.append({"day": d0 + timedelta(days=21), "who": "seller", "say": f"Refuse: the return of bill {inv['no']} is not accepted, it came back too late and without asking.", "must": []})
        if inv.get("payment"):
            out.append({"day": d0 + timedelta(days=25), "who": "buyer",
                        "say": f"Say you sent ₹{inr(inv['payment'])} by RTGS against bill {inv['no']}, UTR {inv['utr']}.",
                        "must": [str(inv["payment"]), inv["utr"], inv["no"]]})
    last = max(b["day"] for b in out) + timedelta(days=15)
    out.append({"day": last, "who": "seller", "say": f"Polite but firm reminder to {s['addr']} that payment is pending on the bills and dhara (credit period) is over. Do not mention any amount.", "must": []})
    out.sort(key=lambda b: b["day"])
    return out


SYSTEM = ("You write realistic WhatsApp messages between Indian textile traders for a test dataset. "
          "Output ONLY a JSON array of strings, each string one WhatsApp message (1 to 3 messages). "
          "Keep every bill number, rupee amount, piece count, LR number and UTR exactly as given (you may format amounts as 60,000 or 60000 or ₹60,000). "
          "Do not add any other rupee amounts or numbers that are not given. Short, informal, natural; no emojis overload; no headings.")


def _digits(x: str) -> str:
    return re.sub(r"[^\dA-Za-z/]", "", x)


def author(s: dict, bt: dict, history: list[str], variant: int) -> list[str] | None:
    who = s["seller"] + f" ({s['owner']}, seller in Surat)" if bt["who"] == "seller" else s["buyer"] + f" ({s['addr']}, buyer in {s['city']})"
    lang = "hinglish" if bt["who"] == "seller" else s["language"]
    user = (f"Previous messages (latest last):\n" + "\n".join(history[-6:]) + "\n\n" if history else "") + (
        f"Now write the next message(s) from {who}, in {LANG_NOTE[lang]}.\nWhat they say: {bt['say']}\n"
        f"Must contain verbatim: {', '.join(bt['must']) or '(nothing specific)'}\nStyle variant #{variant}.")
    try:
        raw = sie_cache.chat(AUTHOR, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], max_tokens=400, temperature=0.8)
    except RuntimeError:
        return None
    m = re.search(r"\[.*\]", raw, re.S)
    try:
        msgs = [str(x).strip() for x in json.loads(m.group(0))] if m else []
    except json.JSONDecodeError:
        return None
    msgs = [x for x in msgs if x][:3]
    blob = _digits(" ".join(msgs))
    if not msgs or any(_digits(tok) not in blob for tok in bt["must"]):
        return None
    return msgs


# ── files ────────────────────────────────────────────────────────────────────────────────────────────
def build(s: dict) -> dict:
    out = OUT / s["id"]
    chat_dir = out / "seller" / f"WhatsApp Chat with {s['addr']} {s['city']}"
    meta_path = out / "scenario.json"
    if meta_path.exists() and (chat_dir / f"WhatsApp Chat with {s['addr']} {s['city']}.txt").exists():
        return json.loads(meta_path.read_text())
    chat_dir.mkdir(parents=True, exist_ok=True)
    sel = (s["seller"], "Shop 21, Millennium Textile Market, Ring Road, Surat 395002", "24AAXFM0000F1Z2")
    buy = (s["buyer"], f"Main Market, {s['city']}", "09AAXFB0000C1Z3")
    docs = {}
    for inv in s["invoices"]:
        d = date.fromisoformat(inv["date"]).strftime("%d-%m-%Y")
        docs[f"inv_{inv['no']}"] = _inv_html(inv["no"], d, sel, buy, inv["transport"], inv["goods"], inv["qty"], inv["rate"], s["state"])
        docs[f"lr_{inv['no']}"] = bilty_html(inv["lr"], d, sel[:2], buy[:2], f"{max(1, inv['qty'] // 40)} bales", "Cloth", inv["no"],
                                             "₹ 1,800", inv["signed"], inv["transport"], signed_by=f"Recd. {d[:5].replace('-', '/')}")
    seller_name, buyer_name = f"{s['owner']} {s['seller'].split()[0]}", f"{s['addr']} {s['city']}"
    lines = ["01/01/26, 9:00 am - Messages and calls are end-to-end encrypted."]
    history: list[str] = []
    dropped: list[str] = []
    seq: dict[str, int] = {}
    r = random.Random(s["seed"] * 7)
    for bt in beats(s):
        msgs = None
        for variant in range(3):
            msgs = author(s, bt, history, variant)
            if msgs:
                break
        if not msgs:
            dropped.append(bt["say"][:80])
            continue
        sender = seller_name if bt["who"] == "seller" else buyer_name
        minute = 9 * 60 + r.randint(0, 9 * 60)
        for img in bt.get("imgs", []):
            day = bt["day"].strftime("%Y%m%d")
            seq[day] = seq.get(day, 0) + 1
            name = f"IMG-{day}-WA{seq[day]:04d}.jpg"
            png = render_png(docs[img], chat_dir / f"{img.replace('/', '_')}.png")
            if r.random() < 0.5:
                phone_photo(png, chat_dir / name, seed=s["seed"] + seq[day], strength=0.5)
            else:
                subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "72", str(png), "--out", str(chat_dir / name)], check=True, capture_output=True)
            png.unlink()
            lines.append(_stamp(bt["day"], minute) + f" - {sender}: {name} (file attached)")
            minute += 1
        for m in msgs:
            lines.append(_stamp(bt["day"], minute) + f" - {sender}: {m}")
            history.append(f"{sender}: {m}")
            minute += r.randint(1, 4)
    (chat_dir / f"WhatsApp Chat with {s['addr']} {s['city']}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    rows = []
    bal = 350000
    for inv in s["invoices"]:
        if inv.get("payment"):
            d = date.fromisoformat(inv["date"]) + timedelta(days=25)
            bal += inv["payment"]
            rows.append({"Date": d.strftime("%d/%m/%y"), "Narration": f"RTGS CR-{inv['utr'][:4]}0001234-{s['buyer'].upper()}", "Chq./Ref.No.": inv["utr"],
                         "Value Dt": d.strftime("%d/%m/%y"), "Withdrawal Amt.": "", "Deposit Amt.": f"{inv['payment']}.00", "Closing Balance": f"{bal}.00"})
    if rows:
        with open(out / "seller" / "bank_statement.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    meta = {**s, "truth": truth(s), "dropped_beats": dropped, "author_model": AUTHOR}
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return meta


def _stamp(d: date, minute: int) -> str:
    h, m = divmod(min(minute, 23 * 60 + 59), 60)
    h12 = h % 12 or 12
    return d.strftime("%d/%m/%y, ") + f"{h12}:{m:02d} " + ("pm" if h >= 12 else "am")


# ── run + score ──────────────────────────────────────────────────────────────────────────────────────
def score(meta: dict, compiled) -> dict:
    t = meta["truth"]
    h = compiled.hisaab
    got = {k: getattr(h, k) for k in ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")}
    items = {it.id: {"status": it.status.value, "seller_net": it.seller_net, "agreed": it.agreed, "open": it.open} for it in h.items}
    per = {}
    for no, tv in t["items"].items():
        g = items.get(no)
        per[no] = {"truth": tv, "got": g, "exact": bool(g) and g["status"] == tv["status"] and g["agreed"] == tv["agreed"] and g["open"] == tv["open"]}
    exact = all(got[k] == t[k] for k in got) and all(p["exact"] for p in per.values()) and len(items) == len(t["items"])
    return {"id": meta["id"], "language": meta["language"], "stances": [i["stance"] + ("" if i["signed"] else "/unsigned") for i in meta["invoices"]],
            "dropped_beats": len(meta["dropped_beats"]), "truth": {k: t[k] for k in got}, "got": got, "exact": exact,
            "overstated_agreed": got["agreed"] > t["agreed"], "items": per, "extra_items": sorted(set(items) - set(t["items"]))}


def run(split: str, build_only: bool = False) -> dict:
    from who_owes_what.ingest.pipeline import ingest
    from who_owes_what.ledger.compile import compile_evidence

    rows = []
    t0 = time.time()
    for seed in SPLITS[split]:
        s = make_scenario(seed)
        meta = build(s)
        if build_only:
            print(meta["id"], meta["language"], [i["stance"] for i in meta["invoices"]], "dropped:", len(meta["dropped_beats"]))
            continue
        case_dir = OUT / s["id"]
        records = [asdict(e) for e in ingest(case_dir)]
        (case_dir / "evidence.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
        res = score(meta, compile_evidence(records))
        rows.append(res)
        print(f"{res['id']} {res['language']:8} exact={res['exact']!s:5} truth={res['truth']} got={res['got']}")
    if build_only:
        return {}
    usable = [r for r in rows if not r["dropped_beats"]]
    summary = {"split": split, "n_cases": len(rows), "n_usable": len(usable), "exact": sum(r["exact"] for r in usable),
               "invoices": sum(len(r["items"]) for r in usable), "invoices_exact": sum(p["exact"] for r in usable for p in r["items"].values()),
               "overstated_agreed": sum(r["overstated_agreed"] for r in usable), "seconds": round(time.time() - t0, 1),
               "author_model": AUTHOR, "generated_at": time.strftime("%Y-%m-%d %H:%M")}
    out = {"summary": summary, "rows": rows}
    (RESULTS / f"field_test_{split}.json").write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=list(SPLITS), default="dev")
    ap.add_argument("--build-only", action="store_true")
    a = ap.parse_args()
    run(a.split, a.build_only)
    sys.exit(0)
