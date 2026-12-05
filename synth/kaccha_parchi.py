"""Generate realistic handwritten *kaccha parchi* (estimate chits) and phone-photo degradation ladder.

Used by the Dual-OCR Consensus Forensics suite (`ingest/consensus.py`) and SIE Arena (`evals/arena.py`)
to measure the exact degradation cliff where GLM-OCR vs LightOnOCR-3-4B agree, rescue each other via
arithmetic, or abstain rather than guessing.

Run: uv run python -m synth.kaccha_parchi
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from synth.degrade import phone_photo
from synth.render import html_page, render_png

OUT = Path("data/cases/forensics_kaccha_parchi")


def kaccha_parchi_html(*, tampered: bool = False) -> str:
    """Lined-notebook handwritten textile estimate chit (*kaccha parchi*), watermarked SYNTHETIC."""
    row2_amt = "49,000" if tampered else "34,560"
    total = "1,57,000" if tampered else "1,42,560"
    return html_page(f"""
<div class="notebook">
  <div class="top-row">
    <div class="hand-title">Kaccha Parchi — Estimate Memo</div>
    <div class="hand-date">Dt: 22/05/2026</div>
  </div>
  <div class="hand-sub">Party: Gupta Vastra Bhandar, Lucknow · Ref: Kesar Fabrics Surat</div>
  <div class="rule-line">1. Bandhej Art-Silk Saree — 120 pcs x 900 = Rs 1,08,000</div>
  <div class="rule-line">2. Georgette Chunri Print — 48 pcs x 720 = Rs {row2_amt}</div>
  <div class="rule-line total-line">Total Estimate: Rs {total}</div>
  <div class="hand-note">Note: 60 din dhara · Transport: Shree Balaji Roadlines</div>
</div>
""", css="""
body { background: #f3ecd9; padding: 34px; }
.notebook {
  background: repeating-linear-gradient(#fffdf5 0px, #fffdf5 38px, #c8d7e8 39px, #c8d7e8 40px);
  border: 1px solid #c9bfa9; border-left: 4px solid #d97a7a; padding: 26px 28px 36px;
  font-family: "Bradley Hand", "Noteworthy", cursive; color: #193178;
}
.top-row { display: flex; justify-content: space-between; align-items: baseline; margin-bottom: 14px; }
.hand-title { font-size: 28px; font-weight: 700; text-decoration: underline; }
.hand-date { font-size: 22px; }
.hand-sub { font-size: 21px; margin-bottom: 20px; }
.rule-line { font-size: 23px; line-height: 40px; letter-spacing: 0.3px; }
.total-line { font-size: 26px; font-weight: 700; margin-top: 12px; border-top: 2px solid #193178; padding-top: 6px; }
.hand-note { font-size: 19px; margin-top: 22px; color: #314b8c; }
""")


def build() -> list[dict]:
    OUT.mkdir(parents=True, exist_ok=True)
    # 1. Clean + degraded ladder of C1's invoice KF/2526/0447 + handwritten kaccha parchi (honest & tampered)
    c1_inv = Path("data/cases/c1_seasonal_return/seller/WhatsApp Chat with Gupta Ji Lucknow/IMG-20260318-WA0001.jpg")

    specs = []

    # Clean invoice (baseline)
    clean_dst = OUT / "01_invoice_clean.jpg"
    subprocess.run(["cp", str(c1_inv), str(clean_dst)], check=True)
    specs.append({
        "id": "invoice_clean",
        "label": "Typed GST Invoice (Clean)",
        "file": clean_dst.name,
        "ground_truth_total": 226800,
        "tampered": False,
        "degradation": 0.0,
    })

    # Mild phone photo of typed invoice
    mild_dst = OUT / "02_invoice_phone_mild.jpg"
    phone_photo(c1_inv, mild_dst, seed=11, strength=0.8)
    specs.append({
        "id": "invoice_phone_mild",
        "label": "Typed GST Invoice (Phone Photo · 0.8x)",
        "file": mild_dst.name,
        "ground_truth_total": 226800,
        "tampered": False,
        "degradation": 0.8,
    })

    # Heavy blur / bad lighting phone photo of typed invoice
    heavy_dst = OUT / "03_invoice_phone_heavy.jpg"
    phone_photo(c1_inv, heavy_dst, seed=29, strength=1.55)
    specs.append({
        "id": "invoice_phone_heavy",
        "label": "Typed GST Invoice (Heavy Blur · 1.55x)",
        "file": heavy_dst.name,
        "ground_truth_total": 226800,
        "tampered": False,
        "degradation": 1.55,
    })

    # Handwritten kaccha parchi (phone photo, honest math: 1,08,000 + 34,560 = 1,42,560)
    kp_raw = render_png(kaccha_parchi_html(tampered=False), OUT / "_kp_clean.png", size=(960, 620))
    kp_dst = OUT / "04_kaccha_parchi_handwritten.jpg"
    phone_photo(kp_raw, kp_dst, seed=7, strength=0.6)
    kp_raw.unlink()
    specs.append({
        "id": "kaccha_parchi_handwritten",
        "label": "Handwritten Kaccha Parchi (Phone Photo · Valid Math)",
        "file": kp_dst.name,
        "ground_truth_total": 142560,
        "tampered": False,
        "degradation": 0.6,
    })

    # Tampered handwritten kaccha parchi (48 x 720 altered to 49,000 instead of 34,560!)
    kp_bad_raw = render_png(kaccha_parchi_html(tampered=True), OUT / "_kp_bad.png", size=(960, 620))
    kp_bad_dst = OUT / "05_kaccha_parchi_tampered.jpg"
    phone_photo(kp_bad_raw, kp_bad_dst, seed=13, strength=0.5)
    kp_bad_raw.unlink()
    specs.append({
        "id": "kaccha_parchi_tampered",
        "label": "Handwritten Kaccha Parchi (Tampered Math: 48×720≠49,000)",
        "file": kp_bad_dst.name,
        "ground_truth_total": None,  # tampered: arithmetic MUST fail & abstain!
        "tampered": True,
        "degradation": 0.5,
    })

    (OUT / "manifest.json").write_text(json.dumps(specs, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(specs)} forensics stress images to {OUT}")
    return specs


if __name__ == "__main__":
    build()
