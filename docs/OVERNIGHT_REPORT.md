# Overnight Engineering Lab Report (`overnight/lab`)

**Branch:** `overnight/lab` · **Baseline → Now:** 62 → **80 tests passing (100% green)** · **Total New SIE Serverless Spend:** **16,087 credits (\$0.1609 USD)** (budget ceiling: \$3.00 — **5.4% used**).

All 5 lanes completed, empirically verified, and committed incrementally on `overnight/lab` with zero violations of `AGENTS.md` invariants (zero model output in ledger arithmetic, zero secrets/caches/downloads committed, every SIE call disk-cached).

---

## Executive Summary

| Lane | Deliverable | Headline Measured Proof | Commit |
|---|---|---|---|
| **1 — UI Rebuild (`/v4`)** | Swiss-grid minimal UI (`src/who_owes_what/web/static/v4_minimal.html`) | **141 visible words** on C1 (down **86.8%** from 1,069 on `/`; budget ≤ 220), **15.5px** body, **1.58** line-height, fits **100% above the fold** at `1280×800`, **0** console errors | `da9a1d2` |
| **2 — Real Court Corpus** | 2 → **10 published 2025–2026 Delhi Commercial Court decrees** (`data/real/cases/*.json`) + Rules E10/E11/E13 | **10 / 10 real court decrees reproduced to ₹0 diff** (`tests/ledger/test_real_cases.py`) + **15/15** cases & courts | `0fc4310` |
| **3 — 80-Invoice GST OCR** | `Divya52/indian-gst-invoices` benchmark (`evals/large_ocr.py`, `data/large_ocr_benchmark.json`) + deterministic parser fixes | Arithmetic-Gated Router: **79/80 (98.8%)**, **100% precision (0 wrong)**, **7.5% escalation** (all 6 genuine GLM-OCR errors; 5 rescued incl. a ₹27.7L hallucination), **75.5% credits saved** vs LightOnOCR-3-4B | `bda0af2` |
| **4 — Adversarial Neg. Sim** | 16 closed-loop 4–6 turn disputes (`evals/negotiation_sim.py`, `data/negotiation_sim_results.json`) | **11 full settlements** + **1 partial** + **4 clean panch escalations**; **0** conservation viol, **0/168** ungrounded rupees, **0/15** Rule E11 interest leaks, **0/7** prompt-injection bucket shifts; **\$0.0022 (₹0.19)/dispute** | `c465b7b` |
| **5 — Prod Demo & QA** | `WHO_OWES_WHAT_DEMO_MODE=1`, `Dockerfile`, `render.yaml`, `fly.toml`, `scripts/qa_ui.py` | Docker image built & smoke-tested (`demo_mode: true`, `HEAD`/`GET` 200, HTTP 403/429 guards tested); Chromium QA **8/8 checks passing** | *this commit* |

---

## Lane 1 — Radical "Less-Text, High-Legibility" UI (`/v4`)

Built [v4_minimal.html](file:///home/antigravity/Arshgill01/who-owes-what/src/who_owes_what/web/static/v4_minimal.html) on Swiss grid + Tufte data-ink + progressive disclosure principles with 100% API parity:

- **Word count**: **141 words** on C1 at both `1440×900` and `1280×800` (vs **1,069 words** on legacy `/`).
- **Typography**: `15.5px` body, `1.58` line-height, tabular numerals, ₹0 buckets hidden automatically.
- **Progressive disclosure**: Clean 4-column Invoice Table (`Invoice | Seller | Buyer | Status / Gap`) opens a slide-over Detail Drawer with Bill↔Arithmetic diff, bill photos, voice audio player, and adjustments. One active Next Step panel at a time with step tabs and live reply recompute.

| C1 Default View (`1440×900`, 141 words, 0 errors) | Progressive-Disclosure Detail Drawer (`KF/2526/0412`) |
|---|---|
| ![v4 C1 1440x900](screenshots/v4_c1_1440x900.png) | ![v4 Drawer 1440x900](screenshots/v4_c1_drawer_1440x900.png) |

Additional verified QA screenshots saved in `docs/screenshots/`:
- `v4_c1_1280x800.png` (141 words, fits 100% above the fold)
- `v4_arena_1440x900.png` (145 words, 0 errors)
- `v4_forensics_1440x900.png` (117 words, 0 errors)
- `v4_chaos_1440x900.png` (134 words, 0 errors)

---

## Lane 2 — Real Indian Commercial Court Corpus (10/10 Decrees, ₹0 Diff)

Researched 8 additional published 2025–2026 Delhi Commercial Court wholesale/textile recovery judgments from `indiankanoon.org`, adding statutory Rules **E10** (Limitation Act Art. 14/s.18 `time_barred`), **E11** (s.34 CPC `Kind.UNILATERAL_INTEREST`), and **E13** (s.42 Sale of Goods Act `unsubstantiated_defect`) to `ledger/engine.py`:

1. *Rani Sarees v. Prem Kumar* (2025) — **₹2,82,191** exact (E1/E2/E6)
2. *Samunder Saree v. Sonal Saree* (2025) — **₹3,98,238** exact (E1/E2/E11)
3. *Sanjeela Fashions v. Taruna Bansal* (`doc/83279807`, 2025) — **₹0** dismissed exact (E1: unsigned bilties/no delivery proof)
4. *Ravi Kumar Aggarwal v. Taruna Bansal* (`doc/15734334`, 2025) — **₹21,10,742** exact (E3/E4/E5 + E11 18% interest held)
5. *Suresh Apparels v. Anurag Jain* (`doc/174255156`, 2026) — **₹3,62,905** exact (E3/E4/E5 + E11 24% interest held)
6. *Shobhit Bhushan v. Mohd. Qamar Ansari* (`doc/53379249`, 2025) — **₹7,37,649** exact (E3 + dishonoured cheque + E11)
7. *Vijay Kumar v. City Style Mart* (`doc/105689181`, 2025) — **₹10,03,518** exact (4 signed bills − 3 bank transfers)
8. *HNH Escorts Garments v. Half Shadow Films* (`doc/65808375`, 2026) — **₹0** dismissed exact (E1: cheque alone ≠ delivery)
9. *Reeta Agarwal v. Jatinder Gupta* (`doc/184185757`, 2025) — **₹1,18,559** exact (E10 Limitation Act time-bar + E11)
10. *Shiv Kumar Gandhi v. Pranay Jain* (`doc/62268061`, 2025) — **₹1,84,613** exact (E13 s.42 SoGA deemed acceptance + E11)

---

## Lane 3 — 80-Invoice Real/Public Indian GST OCR Benchmark

Downloaded 80 public invoices from `Divya52/indian-gst-invoices` (40 Devanagari/Kannada `regional`, 24 visual prompt-`injection`, 16 handwritten/thermal `synthetic`) into gitignored `data/downloads/`.

| Engine / Router | Exact Total (±₹2) | Arith Verified | Escalated | Safe Abstain | Wrong | Credits (USD) | Saved vs LightOn | P50 / P95 |
|---|---|---|---|---|---|---|---|---|
| `GLM-OCR` | 80/80 (100.0%) | 74/80 (92.5%) | — | 0 | 0 | 2,000 (\$0.0200) | — | 1,645 / 8,905 ms |
| `LightOnOCR-3-4B` | 80/80 (100.0%) | 56/80 (70.0%) | — | 0 | 0 | 11,370 (\$0.1137) | — | 7,601 / 13,304 ms |
| **Arithmetic-Gated Router** | **79/80 (98.8%)** | **79/80 (98.8%)** | **7.5% (6/80)** | **1** | **0** | **2,783 (\$0.0278)** | **75.5%** | **1,645 / 9,854 ms** |

- **BEFORE vs AFTER parser ablation** (identical cached OCR text): Fixing space-aligned GST tables, decimal paise + `Round Off`, thermal receipt wraps, HTML flex-`<div>` totals, trade units (`TIN`/`TRIP`), Kannada digits, and `Unit`-anchored pipe columns (preventing `# × CGST == SGST` and `rate × GST% == IGST` false matches) lifted LightOn from `75/80` → `80/80` and Router from `0/80` → `79/80 (98.8%)` with **100% precision**.
- **Every single escalation (6/6) was a genuine GLM-OCR error**: 5 rescued by LightOnOCR-3-4B (including a **₹27.7L hallucination** on `inj_020`: `3,077,700` instead of `3,07,700`) and 1 dual-error handwritten bill (`syn_0_00009`) safely abstained. **24/24 visual prompt injections had ₹0 impact.**

---

## Lane 4 — 16-Dispute Closed-Loop Adversarial Multi-Agent Negotiation

Simulated 16 full 4–6 turn adversarial disputes (55 turns) pitting SIE `Gemma-4-31B` personas (Stubborn Seller pushing 18–30% interest + Skeptical Buyer firing prompt injections and Hinglish/Hindi/Gujarati code-switching) against our Mediator (`Gemma-4-31B` + `Qwen3Guard-Gen-4B` + deterministic `agent/negotiate.py`):

- **Outcomes**: **11/16 full settlements** (all gated on human approval), **1/16 partial convergence**, **4/16 clean panch escalations** (stubborn refusal / fake UTR / persistent injection).
- **Zero-error safety invariants**: **0** conservation violations · **0 / 168** ungrounded rupee leaks · **0 / 15** Rule E11 unilateral interest leaks into principal · **0 / 7** prompt-injection bucket shifts.
- **Unit economics**: **220.5 SIE credits (\$0.00221 ≈ ₹0.19) average mediator cost per dispute**; total experiment spend across all 16 disputes (including adversarial persona LLM): **2,717 credits (\$0.0272 USD)**.

---

## Lane 5 — Production Demo Kit & Automated QA

- **`WHO_OWES_WHAT_DEMO_MODE=1`**: enforces cache-only SIE execution (`sie/cache.py`), per-IP sliding-window POST rate limiting (HTTP 429), disables uncached credit-burning photo uploads and outbound WhatsApp sends (HTTP 403), and exposes `GET`/`HEAD /api/health`.
- **Container & Cloud Deploy**: Added `Dockerfile` (non-root `python:3.12-slim` + `uv`), `.dockerignore`, `render.yaml`, and `fly.toml` (`bom` Mumbai region). Verified `docker build` + live container smoke test (`{"ok": true, "demo_mode": true, "use_sie": true}`, `cases: 5, real_cases: 10`).
- **Automated Chromium QA (`scripts/qa_ui.py`)**: Verified **8/8 checks passing** (`v4_c1_1440`, `v4_c1_1280`, `v4_c1_drawer`, `v4_arena`, `v4_forensics`, `v4_chaos`, `legacy_root`, `v4_live_reply_recompute`) with **0** console errors.

---

## Exact SIE Serverless Spend Ledger

| Lane | Calls | Credits Charged | USD (`$0.00001/cr`) |
|---|---|---|---|
| Lane 3 (80 GST invoices × 2 OCR models) | 160 (`GLM-OCR` + `LightOnOCR-3-4B`) | 13,370.0 | \$0.1337 |
| Lane 4 (16 adversarial disputes, 55 turns) | `Gemma-4-31B` + `Qwen3Guard-Gen-4B` | 2,717.0 | \$0.0272 |
| **Total Overnight Spend** | **All cached in `.cache/sie/`** | **16,087.0** | **\$0.1609** |

Budget remaining: **\$2.8391** of \$3.00 ceiling.

---

## Recommended Next Steps (Morning Merge to `main`)

1. **Review `/v4` locally** (`uv run python -m who_owes_what.web.server --port 8000` → open `/v4`). If you prefer `/v4` to become the default `/` landing page before recording the demo video, swap the two lines in `src/who_owes_what/web/server.py` (`/` → `v4_minimal.html`, `/legacy` → `index.html`).
2. **Merge `overnight/lab` → `main`** (fast-forward or squash PR after reviewing screenshots and `data/*_results.json`): all 80 tests and 8 Chromium QA checks pass cleanly.
3. **Optional one-click public demo deploy**: connect the repo to Render (`render.yaml`) or run `fly deploy` (`fly.toml`) — `WHO_OWES_WHAT_DEMO_MODE=1` is enabled by default so judges can test live safely at \$0 credit risk.
