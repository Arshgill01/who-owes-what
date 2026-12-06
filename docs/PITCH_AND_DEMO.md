# Infer-a-thon 2026 (Track 1) — Demo Video Script & ≤10-Slide Pitch Deck Blueprint

**Project:** **Who Owes What** — Trade Dispute Desk for Indian MSME Trade Associations
**Track:** Track 1 — Agentic Businesses in India (Superlinked × GeekRoom)
**Core One-Liner:** *Models read the chaos. Plain Python owns the rupees. A human signs the settlement.*

---

## 1. Track 1 Judging Rubric Checklist (Every Box Checked)

| Requirement | Live Proof in Repo & Workbench (`/`) |
|---|---|
| **5 cases across ≥3 formats & ≥2 languages** | C1–C5 span WhatsApp chat (Hinglish, Hindi, Gujarati), `.opus` voice notes (Hindi & Gujarati), degraded GST bill & bilty photos, and HDFC bank CSVs (`data/cases/`). |
| **Messy reference matched with confidence (or "no match")** | **C4 Messy Payment** → `Zari Border 200 piece → ST/2526/0301 (95%)`, `₹60,000 UTR=none → Bank Row #1 (78% · Confirm)` across firm-name mismatch, and `₹6,000` distractor explicitly shown as **`No match`** (`ledger/match.py`). |
| **Unclear case where agent asks instead of guessing** | **C1 Seasonal Return** & **C3 Silent Buyer (Gujarati)** — drafts one guard-checked question per open item in the party's language (`Gemma-4-31B` + `Qwen3Guard-Gen-4B`), never auto-guesses disputed rates or unconfirmed UTRs. |
| **Case held back because of a rule** | **C2 Unsigned Bilties** (`₹3,40,200` held under Court Rule E1/E2: unsigned bilty ≠ delivery proof) + **C5 Broker Default** (>6 months overdue → SMA Blacklist Escalation, never auto-settled). |
| **Structured JSON + guard-checked outgoing messages + human approval** | Every case exposes full JSON (`Inspector → Trace & JSON`), dual-guarded drafts (`grounding + Qwen3Guard-4B`), and a mandatory **`Approve Settlement`** / **`Approve Escalation`** human sign-off gate. |
| **100% Superlinked SIE + Workflow vs Agentic discipline** | 7 SIE models (`GLM-OCR`, `LightOnOCR-3-4B`, `Whisper-v3-turbo`, `GLiNER2`, `Qwen3-Reranker-0.6B`, `pii-redact`, `Gemma-4-31B`, `Qwen3Guard-Gen-4B`), all SHA-256 cached; `0` LLM math; `₹0.19` (`$0.0022`) avg per dispute. |
| **Closest existing product** | **Khatabook / Vyapar / TallyPrime** (single-sided manual bookkeeping) & **FOSTTA / Sama / Presolv360** (filing portals where clerks still manually read WhatsApp/voice/bills). We reconcile two-sided multimodal chaos deterministically. |

---

## 2. 3-Minute Live Demo Video Script (Shot-by-Shot)

Record at `1440×900` dark theme on `http://127.0.0.1:8000/` (server running live SIE with warm `.cache/sie` so every step is instantaneous and repeatable).

### Shot 1 (`0:00–0:25`) — The Problem & Live Multimodal Intake
- **Screen:** Landing view (`/`) — calm 34-word Trade Dispute Desk composer (`Settle a trade dispute.`).
- **Action:** Click `+` → open `Add Parties` or drop a real degraded GST bill photo (`01_bill_412.jpg` or `KF/2526/0447`) + paste a 2-line Hinglish chat snippet. Briefly show the engine picker (`Auto OCR (GLM→LightOn3)` · `Gemma-4-31B` · `Guard ON`). Click **`Build Ledger`**.
- **Narration:** *"Surat's textile associations receive 10 to 15 payment disputes every day — buried in Hinglish and Gujarati WhatsApp chats, voice notes, blurry bilty photos, and bank CSVs. Clerks reconcile them by hand and close only one in three. Watch what happens when we drop a real phone-photo GST bill directly into Who Owes What: Superlinked GLM-OCR extracts the table, deterministic arithmetic checks `qty × rate + GST = ₹2,26,800`, and because there's no delivery bilty yet, Indian commercial court Rule E1 automatically holds it back instead of guessing."*

### Shot 2 (`0:25–1:15`) — Hero Case C1: Voice Contradiction & 3-Turn Live Settlement
- **Screen:** Click **`Seasonal Return`** (C1) in the sidebar.
- **Show:** 3-number reconciliation strip: `₹3,74,112 Agreed · ₹42,588 In Dispute · ₹4,16,700 Claimed`.
- **Action 1:** Open **`Inspector`** on `KF/2526/0447` → show the Hindi voice note (`m0008`: *"pasand na aaye toh wapas bhej dena"* + English gloss) right beside the scanned GST bill & return bilty photos. Note Rule 5: voice numbers are never trusted alone without a matching document.
- **Action 2:** Point to the **Gemma-4-31B + Qwen3Guard** Hinglish question draft asking the seller about the 48-piece return (`₹36,288`). Click the quick-reply chip **`Seller accepts 48-pc return →`** in the bottom composer dock.
- **Show:** Ledger immediately recomputes in plain Python (`Disputed: ₹42,588 → ₹6,300`) and auto-advances to the rate dispute (`KF/2526/0503`).
- **Action 3:** Click **`Seller offers ₹875 midpoint →`**, then **`Buyer accepts ₹3,150 compromise →`**.
- **Show:** Disputed hits `₹0`, **Settlement Ready** card appears with the `Approve Settlement` human gate. Click **`Approve Settlement`** → toast + `Approved by SMA Case Officer — ready to dispatch.`
- **Narration:** *"No LLM ever touches a rupee. Each reply recalculates the ledger in plain Python, pivots to the next open question, checks every outgoing message through Qwen3Guard plus a numeric grounding guard, and refuses to commit money until a human case officer signs off."*

### Shot 3 (`1:15–1:55`) — Messy Matching, Court Rules, Gujarati & Escalation
- **Screen (15s):** Click **`Messy Payment`** (C4). Open Proof Inspector → highlight **`Messy Match Confidence`**:
  - `Zari Border 200 piece → ST/2526/0301 · 95%`
  - `₹60,000 UTR=none → Bank Row #1 · 78% · Confirm` (firm name mismatch: `Ramesh Brothers` vs `Sharma Enterprises`)
  - `₹6,000` distractor → **`No match`** (coral).
- **Screen (10s):** Click **`Unsigned Bilties`** (C2) → show `₹3,40,200` **Held by Rule (E1/E2)** (`Unsigned bilty does not prove delivery`).
- **Screen (10s):** Click **`Silent Buyer`** (C3) → show native **Gujarati** WhatsApp draft with English gloss; then click **`Broker Dispute`** (C5) → show >6-month overdue **SMA Blacklist Escalation** (`Approve Escalation`, never auto-settled).
- **Narration:** *"Across all five cases we handle three input formats and three languages — matching messy references with explicit confidence scores, saying 'no match' instead of guessing, enforcing Indian commercial court rules, and escalating bad-faith defaults instead of auto-settling."*

### Shot 4 (`1:55–2:35`) — Hard Proof & Real Benchmarks
- **Screen:** Click **`Proofs & Benchmarks`** in the sidebar and tap through the 4 tabs:
  1. **`Court Decrees · 10/10`**: 10 real published Delhi Commercial Court judgments (2025–2026) reproduced to **₹0 diff**.
  2. **`OCR Router · 79/80`**: 80 real public Indian GST bills (`Divya52/indian-gst-invoices`) — **98.8% exact, 100% precision, 75.5% credits saved** vs LightOn-always, rescuing a `₹27.7L` digit hallucination and safely abstaining on dual-error bills.
  3. **`Adversarial · 16`**: 16 closed-loop multi-agent negotiations — `12/16` converged, **`0/168` ungrounded rupees, `0/7` prompt-injection bucket shifts, `0/15` Rule E11 interest leaks**, at **`₹0.19` (`$0.0022`) per dispute**.
  4. **`Chaos · 500/500`**: 100 randomized disputes verified in `43 ms` (`0` invariant violations).
- **Screen (5s):** Switch back to C1 → open **`Trace & JSON`** to flash the 6-stage pipeline trace + structured JSON export.

### Shot 5 (`2:35–3:00`) — Why It Wins & Close
- **Narration:** *"Tally and Khatabook keep one side's clean books; ODR portals schedule hearings. Who Owes What is the missing first mile: turning two-sided WhatsApp chaos into a court-grade ledger for 19 paise a case. Models read the chaos. Plain Python owns the rupees. A human signs the settlement."*

---

## 3. ≤10-Slide Pitch Deck Blueprint

Keep slides dark warm charcoal (`#141311`), off-white editorial type, amber/emerald/coral accents matching the workbench, **≤30 words per slide**, screenshots straight from `docs/screenshots/`.

1. **Title:** *Who Owes What* — Trade Dispute Desk for Indian MSME Associations. Subtitle: *"Models read the chaos. Plain Python owns the rupees. A human signs the settlement."* (Hero screenshot: `workbench_c1_1440x900.png`).
2. **The Real Problem (Surat Textile Market):** 10–15 payment complaints/day per association; ~1 in 3 settled. Evidence arrives as Hinglish/Hindi/Gujarati WhatsApp chats, voice notes, blurry bills/bilties, and bank CSVs. Clerks do forensic accounting by hand.
3. **Why Existing Tools Fail:** Table comparing **Khatabook / TallyPrime** (single-sided manual ledger), **FOSTTA / Sama / Presolv360** (filing & scheduling only), vs **Who Owes What** (two-sided multimodal ingestion → court-rule ledger → multilingual mediation → human sign-off).
4. **Architecture — The Strict Split:** Clean 4-layer diagram:
   - *Ingest (SIE GPU/CPU)*: `GLM-OCR → LightOnOCR-3`, `Whisper-v3-turbo`, `GLiNER2`.
   - *Math & Law (Plain Python, 0 LLM)*: Arithmetic table parser, messy ref/bank matcher, Court Rules `E1–E6 / E10 / E11 / E13`.
   - *Mediation (SIE Serverless)*: `Gemma-4-31B` drafting + `Qwen3Guard-Gen-4B` + numeric grounding guard.
   - *Control*: Human-in-the-loop `Approve Settlement` / `Approve Escalation` + Section 65B packet.
5. **Product Walkthrough (Live Workbench):** 2-panel screenshot (`workbench_landing_1440x900.png` + `workbench_c1_1440x900.png`) showing the 34-word multimodal composer + live 3-turn reconciliation (`₹42,588 → ₹6,300 → ₹0`).
6. **Handling Real-World Ambiguity (Track 1 Core):** Screenshot `workbench_c4_messy_match.png` + 3 callouts:
   - *Messy match with confidence* (`95%` item alias, `78%` firm-mismatch bank row, `No match` on ₹6k distractor).
   - *Ask, never guess* (Hinglish, Hindi & Gujarati drafts with English glosses).
   - *Rule holds* (E1 unsigned bilty hold, E11 unilateral 24% interest hold, C5 6-month escalation).
7. **Proof 1 — Real Law (`10/10` Commercial Court Decrees):** Table of 10 published 2025–2026 Delhi Commercial Court decrees reproduced to **₹0 diff** (`tests/ledger/test_real_cases.py`).
8. **Proof 2 — Arithmetic-Gated Dual-OCR (`79/80`, `100%` Precision):** `Divya52/indian-gst-invoices` (Devanagari, Kannada, thermal, handwritten, 24 visual prompt injections): `GLM-OCR` primary escalates to `LightOnOCR-3-4B` *only* on `qty×rate+GST` failure → **75.5% credits saved**, `₹27.7L` hallucination rescued, `0` wrong numbers.
9. **Proof 3 — Adversarial Safety & Economics:** `16`-dispute live multi-agent sim + `500/500` Chaos Ledger fuzzing: **0/168 ungrounded rupees · 0/7 prompt-injection shifts · 0/15 interest leaks · ₹0.19 ($0.0022) per dispute**.
10. **Deployment & Next Mile:** Live zero-dependency Python web workbench (`/` & `/v4`), WhatsApp bridge adapter (`whatsapp_live.py`), Section 65B court-ready packet export, `WHO_OWES_WHAT_DEMO_MODE=1`, Docker/Render/Fly deployable today. QR/link to GitHub repo + live demo.
