# Roadmap

Target: **Infer-a-thon 2026 (Track 1: Agentic Businesses in India)** — deadline **7 Dec 2026** (public repo + demo video + deck ≤10 slides).

## Completed

- [x] Domain research with primary sources: 5 Indian commercial court judgments (`data/real/evidence_rules.md`), Surat textile trade customs (`data/real/trade_customs.md`), open datasets (`data/real/datasets.md`)
- [x] Deterministic two-sided ledger (`src/who_owes_what/ledger/engine.py`) reproducing two real court decrees to the rupee (`tests/ledger/test_real_cases.py`)
- [x] SIE probes across extraction, Decide, ASR, and OCR (`docs/sie_findings.md`)
- [x] WhatsApp export parser (Android/iOS, 12h/24h, media, edits, zip) (`ingest/whatsapp.py`)
- [x] Currency & count normaliser (`ingest/normalize.py`)
- [x] SIE client router (VM CPU text + Serverless OCR/ASR) and disk cache (`sie/client.py`, `sie/cache.py`)
- [x] Hero case C1 synthetic generator + consistency tests (`synth/cases/c1_seasonal_return.py`, `data/cases/c1_seasonal_return/`)
- [x] Arithmetic-aligned invoice table parser (`ingest/documents.py`) + GLiNER2 empty-match fix
- [x] Repo restructured into `ledger/`, `ingest/`, `sie/` + agent docs (`AGENTS.md`, `CLAUDE.md`, `.kiro/steering/`)
- [x] Core documentation (`docs/ARCHITECTURE.md`, `DECISIONS.md`, `ROADMAP.md`, `infra.md`, `data/README.md`)
- [x] Wire `ingest/documents.py` into `ingest/pipeline.py` and rerun C1 ingest with VM tunnel (0 `extract_failed`, 3/3 invoices exact)
- [x] Clone repo onto `deskline-01` VM and verify test run there
- [x] Messy reference & bank-row matcher with confidence scores and explicit no-match (`ledger/match.py`)
- [x] Evidence → `Line` compiler feeding `ledger/engine.py` (`ledger/compile.py`), verified to the rupee against C1 answer key
- [x] Agent loop: detect open items → draft one question per item in party's language (`google/gemma-4-31B-it`) → dual guard check (`agent/guard.py` + `Qwen/Qwen3Guard-Gen-4B`) → re-run ledger on reply → settlement draft gated on human approval (`src/who_owes_what/agent/`)
- [x] Synthetic demo cases C2–C5 (`synth/cases/build_c2_to_c5.py`, `tests/cases/test_all_cases.py`):
  - [x] C2: unsigned bilties held by rule + credit note netting (E1/E2/E6)
  - [x] C3: silent buyer + Gujarati questions + missing-bilty rule hold
  - [x] C4: messy payment vs bank statement (different firm name + ₹6,000 distractor → UTR confirmation loop)
  - [x] C5: broker-introduced buyer (>6 months overdue → SMA blacklist escalation, no auto-settlement)

- [x] UI: interactive Case-Desk web app (`src/who_owes_what/web/`) — reconciliation equation bar, two-sided ledger + court proofs, clickable source/photo/audio inspector, live reply & recompute loop, human approval gate, SIE `Qwen3-Reranker-0.6B` semantic search, `superlinked/pii-redact` panel brief anonymiser, guardrail red-team tester, real court decree tab, and custom WhatsApp/CSV upload
- [x] Additional SIE CPU-VM capabilities (`Qwen/Qwen3-Reranker-0.6B` + `superlinked/pii-redact`)
- [x] Dual-OCR Cross-Model Consensus & Arithmetic-Gated Router (`GLM-OCR` vs `LightOnOCR-3-4B`) + Handwritten & Tampered *Kaccha Parchi* Forensics (`ingest/consensus.py`, `synth/kaccha_parchi.py`)
- [x] Live 10-Model Superlinked SIE Pareto Arena (`evals/arena.py`, `data/arena_results.json`) + interactive **10-Model SIE Pareto Arena** & **Kaccha Parchi Dual-OCR** UI views
- [x] Multi-Turn Deterministic Negotiation State Machine (`agent/negotiate.py`): partial-return counter-offers, midpoint rate compromises, Court Rule E11 interest guard, prompt-injection hard block, and automatic party pivoting
- [x] High-Legibility Swiss-Grid Case-Desk UI (`/v4`, `web/static/v4_minimal.html`): 141 words on C1 (≤ 220 budget), 15.5px body, slide-over detail drawer, automated Chromium QA (`scripts/qa_ui.py`)
- [x] Expanded real Indian Commercial Court regression corpus from 2 → **10 published 2025–2026 Delhi Commercial Court decrees** (`data/real/cases/*.json`, 10/10 ₹0 diff) + Rules E10, E11, E13
- [x] 80-invoice public Indian GST OCR benchmark (`evals/large_ocr.py`, `data/large_ocr_benchmark.json`): Arithmetic-Gated Router **79/80 (98.8%)**, 100% precision, 75.5% credits saved vs LightOnOCR-3-4B
- [x] 16-dispute Closed-Loop Adversarial Multi-Agent Negotiation Simulator (`evals/negotiation_sim.py`, `data/negotiation_sim_results.json`): 0 conservation violations, 0 ungrounded rupee leaks (168 msgs), 0/15 E11 leaks, 0/7 injection shifts, $0.0022/dispute
- [x] Production Demo Kit: `WHO_OWES_WHAT_DEMO_MODE=1` (rate-limited + cache-only), `Dockerfile`, `render.yaml`, `fly.toml`
- [x] **Trade Dispute Workbench UI** (`/` & `/v8`, `web/static/v8_workbench.html`) + unified multimodal compose/attach backend (`POST /api/cases/compose`, `POST /api/cases/<id>/attach`, `pipeline_trace`): **9.4 / 10** across 4-agent UI council, 34-word landing composer, live GST bill OCR intake, inline Messy Match Confidence card, full C1–C5 multi-turn settlement & escalation flows, and English glosses across Hinglish/Hindi/Gujarati
- [x] Track 1 Demo Video Script & ≤10-Slide Pitch Deck Blueprint (`docs/PITCH_AND_DEMO.md`)

- [x] **Blind court exam** on 20 full, verbatim judgments (pre-labelled answer key): baseline 1/20 (8K context overflow) → **13/20** with the long-judgment reader (`ledger/judgment_reader.py`, `evals/blind_court_exam.py`); 0 over-statements
- [x] **WhatsApp follow-up agent** (`agent/followup.py`, `/followup`): asks each side in their language, reminders, voice-number read-back, recompute per reply, officer approval before the final account; real WhatsApp bridge or simulated phones
- [x] **Sunday docket** (`agent/docket.py`, `/docket`): 36 applications triaged into ready / asking / waiting for proof / panel
- [x] **The desk number** (`agent/intake.py`, `agent/card.py`, `/desk`): forward a chat export to one WhatsApp number → hisaab card image → buyer invited → merged → follow-up → officer approval; all 5 demo cases rebuild exactly when forwarded
- [x] **Field test** (`synth/field_test.py`): disputes written by Gemma-4; held-out test 5/8 exact, 7/8 totals exact, 17/20 bills, 0 over-statements
- [x] Pitch v2: plain-language story, 3-minute script, 10-slide outline (`docs/PITCH_AND_DEMO.md`)

## In progress / next

- [~] ~~Film the desk number on two real phones~~ — dropped for now (low impact vs. effort); real path is rehearsed by `scripts/rehearse_real_whatsapp.py`
- [ ] OCR id cross-check (RC→RG finding) and implicit-return wording, then a fresh field-test split
- [~] ~~Reach out to a Surat association~~ — dropped for now
- [x] Rebuild the deck from `docs/PITCH_AND_DEMO.md` (`docs/deck.html` + PDF, 10 slides)
- [x] Rehearse Real WhatsApp mode against a fake bridge (`scripts/rehearse_real_whatsapp.py`); fix @lid and number matching
- [x] Record the v3 video as silent live-run scenes (`scripts/video/`), 1440p; tighten & retime into `2:01` v4 cut with cleaned/de-muffled voiceover
- [x] Upload final `2:01` demo video (`https://youtu.be/vMNA1mwclCs`), host 10-slide deck on GitHub Pages (`https://arshgill01.github.io/who-owes-what/`), and update README links
- [x] Ship Whisper Hindustani Urdu→Hindi script recovery (`sie/cache.py`), bare-affirmation & Hindi/Urdu accept parsing (`agent/loop.py`), Round 2 pitch deck (`docs/round2_deck.html`), and `5:29` end-to-end walkthrough video (`https://youtu.be/z2mxQFJi-6c`)
