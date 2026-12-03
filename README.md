# Who Owes What

- **Workflow:** A trade association's case desk (e.g. Surat's textile associations, which take 10–15 payment complaints a day and settle about 1 in 3) prepares each seller-vs-buyer dispute by hand: reading both sides' WhatsApp chats, voice notes, bills and bilties to work out what is actually owed.
- **Input:** Both sides' WhatsApp exports (Hinglish/Hindi/Gujarati text), voice notes, photos of bills, challans and bilties, and bank/UPI statements.
- **Action:** Builds one two-sided ledger, stating what was claimed, what both sides' own evidence agrees on, what is in dispute and what a rule holds back. Then it asks each side one specific question per open item, in their language, and drafts a settlement for a person to approve.
- **Proof:** Every number opens its arithmetic and sources, and the ledger is plain code, not a model. It reproduces real commercial-court computations to the rupee (`tests/ledger/test_real_cases.py`: *Rani Sarees v. Prem Kumar*, 2025 → ₹2,82,191 undisputed).

Superlinked has permission to republish this project as an example.

---

## Status

- [x] Deterministic ledger with delivery-evidence rules drawn from real judgments (`src/who_owes_what/ledger/engine.py`)
- [x] Two real court cases as regression tests (`data/real/cases/`)
- [x] Researched domain rules and vocabulary with sources (`data/real/`)
- [x] SIE extraction, OCR, ASR, and Decide evaluated (`docs/sie_findings.md`)
- [x] Ingest: WhatsApp export parser, Whisper (voice), GLM-OCR + deterministic invoice table parser, bank CSV (`src/who_owes_what/ingest/`)
- [x] Hero synthetic case C1 with answer key (`data/cases/c1_seasonal_return/`)
- [x] Reference/bank matching & evidence-to-ledger compilation (`src/who_owes_what/ledger/match.py`, `compile.py`)
- [x] Synthetic cases C2–C5 (`data/cases/c2_unsigned_bilties/` … `c5_broker_default_escalate/`)
- [x] Agent loop: multilingual question drafting (`Gemma-4-31B`), dual guard (`Qwen3Guard-Gen-4B` + grounding guard), reply re-computation, human approval gate (`src/who_owes_what/agent/`)
- [x] Additional SIE CPU-VM capabilities: semantic contradiction reranking (`Qwen/Qwen3-Reranker-0.6B`) + PII-redacted panel briefs (`superlinked/pii-redact`)
- [x] Interactive Case-Desk Web UI: all 5 cases + 2 real court decrees, clickable source/photo/audio viewer with deterministic Bill↔Arithmetic diff, live reply recompute, guard red-team tester, custom upload, printable **Panch Panel Settlement & s.65B Audit Packet**, and optional **live two-way WhatsApp bridge** hookup (`src/who_owes_what/web/`)
- [x] Quantitative SIE & adversarial benchmark suite (`src/who_owes_what/evals/suite.py`, `data/eval_results.json`)

## Measured Benchmarks (`data/eval_results.json`)

| Evaluation | Result | Notes |
|---|---|---|
| Real Delhi Commercial Court decrees (2025) + Track 1 cases C1–C5 | **7 / 7** (`₹0` diff) | *Rani Sarees* (`₹2,82,191`), *Samunder Saree* (`₹3,98,238`), C1–C5 exact |
| Invoice table parser ablation (`documents.py` vs raw GLiNER2) | **14 / 14** (`100%`) | Raw GLiNER2 got `0/3` qty/rate on C1 (HSN→qty, GST%→rate) |
| External unseen Indian GST invoices (`Divya52/indian-gst-invoices`, CC-BY-4.0) | **5 / 5** regional · **5 / 5** injection | Devanagari handwritten + Kannada photos + `total_zero`/`gstin_swap` visual prompt injections |
| SIE Semantic Contradiction Reranker (`Qwen/Qwen3-Reranker-0.6B`, CPU VM) | **100% Recall@1** (`MRR 1.000`) | 6/6 English queries over Hinglish, Hindi voice transcripts, and chats |
| Adversarial Security Suite (Prompt Injections + Doctored Bills + Dual Guard) | **18 / 18** (`100%`) | 6/6 WhatsApp prompt injections `₹0` impact; 4/4 tampered bills flagged; 8/8 `Qwen3Guard` + grounding checks exact |

## Closest existing product (and what we handle that it doesn't)

- **Khatabook / Vyapar / TallyPrime** maintain a **single-sided ledger** that assumes someone manually types every invoice and payment. They cannot ingest a dispute's raw WhatsApp export (Hinglish/Hindi/Gujarati chats, voice notes, photos of bills/bilties, bank CSVs), reconcile conflicting claims from both sides, or hold back invoices lacking delivery proof under Indian commercial-court rules.
- **Association complaint portals & ODR platforms (FOSTTA app, Sama, Presolv360)** digitise filing and arbitrator scheduling, but a human clerk still reads every screenshot, listens to voice notes, and reconciles the hisaab by hand before the panel meets.
- **What Who Owes What handles that they don't:** turns both sides' messy multimodal evidence into one audited ledger (`claimed / agreed / in dispute / held by rule / unanswered`) with zero LLM arithmetic, matches messy references and bank rows with explicit confidence scores (saying "no match" instead of guessing), asks each side one guard-checked question per open item in their own language, and holds every money-committing settlement draft for human approval.

## Run

```bash
uv sync
uv run pytest                                                          # offline test suite (55 tests)
scripts/vm/tunnel.sh                                                   # forward VM SIE text server to :8090
uv run python -m who_owes_what.web.server --port 8000                  # open http://127.0.0.1:8000
uv run python -m who_owes_what.ingest.pipeline data/cases/c1_seasonal_return
```

## Layout

```
src/who_owes_what/
  ledger/    deterministic hisaab: claimed / agreed / in dispute / held by rule
  ingest/    WhatsApp export parser, amount normaliser, invoice table parser, case → evidence.jsonl
  sie/       SIE client router (VM text + Serverless OCR/ASR) + disk cache
synth/       synthetic demo case generators (watermarked docs, TTS voice notes)
data/real/   researched, sourced: court evidence rules, trade customs, datasets, real cases
data/cases/  synthetic demo cases + answer keys
docs/        ARCHITECTURE, DECISIONS, ROADMAP, infra, sie_findings, synthetic_spec
scripts/     probes/ (SIE experiments), vm/ (remote SIE server + tunnel)
```

## License

Apache-2.0
