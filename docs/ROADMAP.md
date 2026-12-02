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

## In progress / next

- [ ] UI: three headline numbers (`claimed / agreed / in dispute + held`), line items with both sides' proof, clickable source citations, approval gate
- [ ] Submission pack: README polish (closest existing product comparison), demo video, ≤10-slide deck
