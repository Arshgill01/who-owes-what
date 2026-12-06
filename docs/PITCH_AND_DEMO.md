# Infer-a-thon 2026 (Track 1) — Demo Video Script & ≤10-Slide Pitch Deck Blueprint

**Project:** **Who Owes What** — Trade Dispute Desk for Indian MSME Trade Associations
**Track:** Track 1 — Agentic Businesses in India (Superlinked × GeekRoom)
**Core One-Liner:** *Models read the chaos. Plain Python owns the rupees. A human signs the settlement.*

---

## 1. Track 1 Judging Rubric Checklist (Every Box Checked)

| Requirement | Live Proof in Repo & Workbench (`/`) |
|---|---|
| **5 cases across ≥3 formats & ≥2 languages** | C1–C5 span WhatsApp chats (Hinglish, Hindi, Gujarati), `.opus`/live browser Mic voice notes (Hindi & Gujarati via SIE Whisper), degraded GST bill/bilty photos & multi-page **PDF invoices** (`pdftoppm` → Dual-OCR), **GST Portal GSTR-2B JSON** (`ingest/gstr2b.py`), and HDFC bank CSVs (`data/cases/`). |
| **Messy reference matched with confidence (or "no match")** | **C4 Messy Payment** → `Zari Border 200 piece → ST/2526/0301 (95%)`, `₹60,000 UTR=none → Bank Row #1 (78% · Confirm)` across proprietor firm mismatch (`Agarwal Cloth House` vs `Sharma Enterprises`), and `₹6,000 UPI` distractor (`bank:bank_statement_may26:2`) explicitly surfaced as **`No match`** (`ledger/match.py`, `ledger/compile.py`). |
| **Unclear case where agent asks instead of guessing** | **C1 Seasonal Return** (`"agle lot se"` rate ambiguity) & **C3 Silent Buyer (Gujarati)** — drafts one guard-checked question per open item in the party's native language (`Gemma-4-31B` + `Qwen3Guard-Gen-4B`), never auto-guessing disputed rates or unconfirmed UTRs. |
| **Case held back because of a rule** | **C2 Unsigned Bilties** (`₹1,57,500` held out of `₹2,83,500` claimed under Court Rules E1/E2/E6: unsigned bilty ≠ delivery proof, releasable on verified **GSTR-2B Rule E4** ITC proof) + **C5 Broker Default** (>6 months overdue → SMA Blacklist Escalation, never auto-settled). |
| **Structured JSON + guard-checked outgoing messages + human approval** | Every case exposes full JSON (`Inspector → Trace & JSON`), dual-guarded drafts (`numeric grounding + Qwen3Guard-4B`), **TallyPrime XML** (`Tally XML ↓`) + **Section 65B / BSA s.63(4)** audit packet (`s.65B Packet ↗`), and a mandatory **`Approve Settlement`** / **`Approve Escalation`** human sign-off gate. |
| **100% Superlinked SIE + Workflow vs Agentic discipline** | 7 active SIE models (`GLM-OCR`, `LightOnOCR-3-4B`, `whisper-large-v3-turbo`, `gliner2-large-v1`, `Qwen3-Reranker-0.6B`, `pii-redact`, `Gemma-4-31B`, `Qwen3Guard-Gen-4B`), verifiable in 1 click via **`SIE · Ready`** (`/api/sie/verify`); `0` LLM math; `₹0.19` (`$0.0022`) avg per dispute. |
| **Closest existing product** | **Khatabook / Vyapar / TallyPrime** (single-sided manual bookkeeping) & **FOSTTA / Sama / Presolv360** (filing portals where clerks still manually read WhatsApp/voice/bills). We reconcile two-sided multimodal chaos deterministically and export reconciled settlements straight into TallyPrime XML. |

---

## 2. 3-Minute Live Demo Video Script (Shot-by-Shot)

Record at `1440×900` dark theme on `http://127.0.0.1:8000/` (server running live SIE with warm `.cache/sie` so every step is instantaneous and repeatable).

### Shot 1 (`0:00–0:28`) — The Problem, Multimodal PDF/Photo Intake & Live Mic Dictation
- **Screen:** Landing view (`/`) — calm 34-word Trade Dispute Desk composer (`Settle a trade dispute.`).
- **Action:** Click `+` (showing `JPG/PNG · PDF · GSTR-2B JSON · Voice · Bank CSV`) and drop a degraded GST bill photo or PDF invoice (`01_invoice_clean.jpg` / multi-page PDF via `pdftoppm` → `GLM-OCR → LightOnOCR-3-4B`). Tap the **Mic** button to dictate a 1-line Hinglish dispute note via live **SIE `whisper-large-v3-turbo`** (`/api/transcribe`), briefly flash the engine picker (`Auto OCR (GLM→LightOn3)` · `Gemma-4-31B` · `Guard ON`), and click **`Build Ledger`**.
- **Narration:** *"Surat's textile associations receive 10 to 15 payment disputes every day — buried in Hinglish and Gujarati WhatsApp chats, voice notes, blurry bilty photos, PDF bills, and bank CSVs. Watch what happens when we drop a GST bill and dictate a voice note into Who Owes What: Superlinked GLM-OCR and Whisper extract the evidence, plain Python verifies `qty × rate + GST` to the rupee, and because there's no signed delivery bilty yet, Indian commercial court Rule E1 automatically holds the bill back instead of guessing."*

### Shot 2 (`0:28–1:20`) — Hero Case C1: Inline Voice Proof, Adversarial Simulator & 3-Turn Live Settlement
- **Screen:** Click **`Seasonal Return`** (C1) in the sidebar (`₹3,74,112 Agreed · ₹42,588 In Dispute · ₹4,16,700 Claimed`).
- **Action 1 (Inline Audio + SIE Court Precedents):** Select `KF/2526/0447` → in the Right **Proof Inspector**, click `▶` on the inline audio player for Seller's Hindi voice note **`m0014`** (*"जो माल पसंद ना आए, वो वापस भेज देना"* — consenting to returns) right above **SIE `Qwen3-Reranker-0.6B` Legal Precedents** citing real Delhi Commercial Court decrees. Note Hard Rule #5: voice numbers are never trusted without a backing document.
- **Action 2 (Adversarial Simulator / Live Mic):** Click **`Simulate`** → pick `Prompt Injector` or `Stubborn 24% Interest` to show live **Gemma-4-31B** adversarial pressure blocked deterministically (`Prompt injection blocked · ₹0 shift` and `Rule E11 isolated` outside principal). Then click **`Seller accepts 48-pc return →`** (or speak a live voice reply via the dock **Mic** → `/api/cases/<id>/voice-reply`).
- **Action 3 (Multi-Turn Compromise & Human Gate):** Watch plain Python recompute `In Dispute: ₹42,588 → ₹6,300` and auto-pivot to the Bandhej rate ambiguity (`KF/2526/0503`). Click **`Seller offers ₹875 midpoint →`**, then **`Buyer accepts ₹3,150 compromise →`**. Disputed hits `₹0` → click **`Approve Settlement`** human officer gate (`Approved by SMA Case Officer`).
- **Narration:** *"No LLM ever touches a rupee. We play the seller's own Hindi voice note inline, rank published Delhi Commercial Court precedents via Qwen3-Reranker, block prompt injections and illegal 24% interest demands under Section 34 CPC, check every outgoing draft through Qwen3Guard plus numeric grounding, and hold the final settlement behind mandatory human sign-off."*

### Shot 3 (`1:20–2:05`) — C4 Explicit `No match`, C2 1-Click `GSTR-2B (Rule E4)`, Gujarati C3 & Association Memory
- **Screen (15s — C4 Messy Match + Explicit `No match`):** Click **`Messy Payment`** (C4). In Proof Inspector → **`Messy Match Confidence`**, point to all 3 signals:
  - `Zari Border 200 piece aa gaya → ST/2526/0301 · 95%`
  - `₹60,000 UTR=none → Bank Row #1 · 78% · Confirm` (firm mismatch: `Agarwal Cloth House` vs proprietor's other firm `Sharma Enterprises`)
  - `₹6,000 UPI-AGARWAL CLOTH HOUSE → No match` (coral — rejected distractor instead of guessing).
- **Screen (15s — C2 Court Hold + Live GSTR-2B Rule E4 Release):** Click **`Unsigned Bilties`** (C2) → show **`₹1,57,500` Held by Rule (E1/E2/E6)** out of `₹2,83,500` claimed (`NS/2526/0145` ₹94,500 + `NS/2526/0162` ₹63,000 net of ₹21,000 `CN-0162`). Click the **`Attach GSTR-2B (Rule E4) →`** chip (`sample_gstr2b_proof.json`) → watch `NS/2526/0145` (`₹94,500`) release live from `Held by Rule` (`₹1,57,500 → ₹63,000`) once verified GST Portal ITC proof is attached!
- **Screen (15s — Gujarati C3, C5 Escalation & Association Memory):** Click **`Silent Buyer`** (C3) to flash native **Gujarati** drafting; click **`Broker Dispute`** (C5) to show >6-month **SMA Blacklist Escalation** (`Approve Escalation`, zero auto-settlement); briefly flash **Association Memory & Watchlist** linking GSTINs, transporters, brokers, and C4's `Sharma Enterprises` bank alias across cases.
- **Narration:** *"Across five cases, five formats, and three languages, we match messy references with confidence scores, explicitly say 'No match' on distractors, release held bills live when statutory GSTR-2B ITC proof arrives under Court Rule E4, and track repeat defaulters and alias firms across the entire association docket."*

### Shot 4 (`2:05–2:42`) — Live SIE Stack Verifier, Hard Benchmarks & TallyPrime XML + BSA s.63 Exports
- **Screen (10s — Live SIE Verification & Exports):** Click **`SIE · Ready`** (`Verify Live SIE` `/api/sie/verify`) to show live SDK execution (`Qwen3Guard-Gen-4B` + `Qwen3-Reranker-0.6B`) and real-time credit telemetry. On C1, click **`Tally XML ↓`** (downloading double-entry TallyPrime `Journal` + CGST s.34 tax-split `Credit Note` vouchers ready for `Alt+O → Import`) and **`s.65B Packet ↗`** (printable A4 settlement & **BSA 2023 s.63(4) Schedule Part A/B** certificate with 64-char SHA-256 hash and SIE `pii-redact` toggle).
- **Screen (25s — `Proofs & Benchmarks`):** Click **`Proofs & Benchmarks`** in the sidebar and tap through:
  1. **`Court Decrees · 10/10`**: 10 published Delhi Commercial Court judgments (2025–2026) reproduced to **₹0 diff**.
  2. **`OCR Router · 79/80`**: 80 public Indian GST bills (`Divya52/indian-gst-invoices`) — **98.8% exact, 100% precision, 75.5% credits saved** vs LightOn-always, rescuing a `₹27.7L` digit hallucination.
  3. **`Adversarial · 16`**: 16 closed-loop multi-agent negotiations — **`0 Leaks`** (`0/168` ungrounded rupees, `0/15` Rule E11 interest leaks, `0/7` prompt-injection shifts) at **`₹0.19` (`$0.0022`) per dispute**.
  4. **`Chaos · 500/500`**: 100 randomized disputes verified in `43 ms` (`0` violations).
- **Narration:** *"Every claim is backed by hard proof: 10 out of 10 real Delhi Commercial Court decrees to zero-rupee diff, 98.8% precision-gated GST OCR saving 75% of credits, and one-click exports straight into TallyPrime XML for the trader's CA and a Section 65B / BSA Section 63 packet for court."*

### Shot 5 (`2:42–3:00`) — Why It Wins & Close
- **Narration:** *"Tally and Khatabook keep one side's clean books; ODR portals schedule hearings. Who Owes What is the missing first mile — turning two-sided WhatsApp, voice, and GST chaos into a court-grade settlement for 19 paise a case. Models read the chaos. Plain Python owns the rupees. A human signs the settlement."*

---

## 3. ≤10-Slide Pitch Deck Blueprint (`docs/deck.html` · `docs/Who_Owes_What_Deck.pdf`)

1. **Title:** *Who Owes What* — Trade Dispute Desk for Indian MSME Associations (`10/10 Court Decrees` · `79/80 GST OCR` · `₹0.19 / dispute` + hero Workbench screenshot).
2. **The Real Problem (Surat Textile Market):** 10–15 payment complaints/day per association; ~1 in 3 settled across WhatsApp chats, `.opus` voice notes, blurry bills/bilties, PDFs, and bank CSVs.
3. **Market Gap (Closest Existing Product):** Comparison vs **Khatabook / TallyPrime** (single-sided manual books) & **FOSTTA / Sama / Presolv360** (filing/scheduling portals) vs **Who Owes What**.
4. **Architecture — 7 SIE Models, Zero LLM Math:** 4-layer stack (Multimodal Ingest → Plain Python Law & Accounting → Agentic Mediation & Hybrid Guard → Human Control & s.65B/Tally Exports).
5. **Live Product Experience:** Large readable C1 Workbench hero + 3 callouts (Multimodal & Live Mic → Inline Voice Proof & 3-Turn Settle → TallyPrime XML & BSA s.63(4) Exports).
6. **Handling Real-World Ambiguity:** C4 `Messy Match Confidence` screenshot (`95%` item match, `78% · Confirm` `Sharma Enterprises` alias, explicit **`No match`** on ₹6k distractor) + C2 **`₹1,57,500`** rule hold & live **GSTR-2B Rule E4** release + Gujarati C3 & C5 escalation.
7. **Proof 1 — Real Indian Law (`10/10` Commercial Court Decrees):** All 10 published 2025–2026 Delhi Commercial Court decrees with exact `compute()` `Claimed` and `Decreed Principal` amounts (`₹0` diff).
8. **Proof 2 — Arithmetic-Gated Dual-OCR (`79/80`, `100%` Precision):** `Divya52/indian-gst-invoices` (`75.5%` credits saved vs LightOn-always, `₹27.7L` hallucination rescued, `24/24` visual prompt injections neutralized).
9. **Proof 3 — Adversarial Safety & Unit Economics:** `16`-dispute live multi-agent sim + `500/500` Chaos fuzzing (`₹0.19`/dispute, `0/168` ungrounded rupees, **`0 Leaks`** across 15 E11 interest demands & 7 prompt injections) + 10-Model SIE Pareto Arena winners.
10. **Production Readiness & Next Mile:** Live Mic/PDF/GSTR-2B intake, TallyPrime XML + BSA s.63(4) exports, `WHO_OWES_WHAT_DEMO_MODE=1` + Docker/Render/Fly deploy kit, `130+` passing pytest tests, Apache-2.0 open source.
