# Who Owes What

- **Workflow:** A trade association's case desk (e.g. Surat's textile associations, which take 10–15 payment complaints a day and settle about 1 in 3) prepares each seller-vs-buyer dispute by hand: reading both sides' WhatsApp chats, voice notes, bills and bilties to work out what is actually owed.
- **Input:** Both sides' WhatsApp exports (Hinglish/Hindi/Gujarati text), voice notes, photos of bills, challans and bilties, and bank/UPI statements.
- **Action:** Builds one two-sided ledger, stating what was claimed, what both sides' own evidence agrees on, what is in dispute and what a rule holds back. Then it asks each side one specific question per open item, in their language, and drafts a settlement for a person to approve.
- **Proof:** Every number opens its arithmetic and sources, and the ledger is plain code, not a model. It reproduces **10/10 real Delhi Commercial Court decrees (2025–2026)** to the exact rupee (`tests/ledger/test_real_cases.py`: ₹0 diff across all 10 judgments).

Superlinked has permission to republish this project as an example.

---

## Superlinked SIE Models Used (and Where)

All model inference runs **100% on Superlinked SIE** (no external LLM API keys). Every call routes through [sie/client.py](src/who_owes_what/sie/client.py) and is SHA-256 disk-cached in [sie/cache.py](src/who_owes_what/sie/cache.py). **No model output enters ledger arithmetic** ([ledger/engine.py](src/who_owes_what/ledger/engine.py) is plain deterministic Python).

| Capability | SIE Model | SDK Method | Where Used in Code | Runtime |
|---|---|---|---|---|
| **Document OCR** (Arithmetic-Gated Router) | `zai-org/GLM-OCR` (primary) · `lightonai/LightOnOCR-3-4B` (arithmetic fallback) | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py), [ingest/consensus.py](src/who_owes_what/ingest/consensus.py), [evals/large_ocr.py](src/who_owes_what/evals/large_ocr.py) | SIE Serverless GPU |
| **Voice Note ASR** (Hindi & Gujarati `.opus`) | `openai/whisper-large-v3-turbo` | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py) (`ingest`), [agent/whatsapp_live.py](src/who_owes_what/agent/whatsapp_live.py) | SIE Serverless GPU |
| **Structured Extraction** (Hinglish chats & headers) | `fastino/gliner2-large-v1` | `extract` (`output_schema`) | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py) (`_facts`) | Self-hosted SIE CPU VM (`SIE_TEXT_URL`) |
| **Semantic Contradiction & Legal Precedent Reranking** | `Qwen/Qwen3-Reranker-0.6B` *(benchmarked vs `Qwen3-Reranker-4B`)* | `score` | [agent/intel.py](src/who_owes_what/agent/intel.py), [ledger/precedents.py](src/who_owes_what/ledger/precedents.py) (`rank_court_precedents`), [evals/arena.py](src/who_owes_what/evals/arena.py) | Self-hosted SIE CPU VM / Serverless |
| **PII Redaction** (anonymised panel briefs) | `superlinked/pii-redact` | `extract` | [agent/intel.py](src/who_owes_what/agent/intel.py) (`anonymize_brief`), [agent/packet.py](src/who_owes_what/agent/packet.py) | Self-hosted SIE CPU VM |
| **Multilingual Drafting** (Hinglish / Hindi / Gujarati) | `google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec` *(benchmarked vs `Qwen3.8-27B-FP8`, `Qwen3.5-4B`, `DeepSeek-V4.1-Flash`)* | `chat_completions` | [agent/loop.py](src/who_owes_what/agent/loop.py) (`_draft_with_sie`), [evals/negotiation_sim.py](src/who_owes_what/evals/negotiation_sim.py) | SIE Serverless GPU |
| **Outgoing Safety Guardrail** | `Qwen/Qwen3Guard-Gen-4B` *(benchmarked vs `granite-guardian-3.0-2b`)* | `chat_completions` | [agent/guard.py](src/who_owes_what/agent/guard.py) (`check_outgoing_message`), [evals/arena.py](src/who_owes_what/evals/arena.py) | SIE Serverless GPU |

> **Workflow vs. Agentic Split (why each model is chosen by evals):**
> - **Repeatable steps** (WhatsApp parsing, invoice table arithmetic, court-rule delivery holds E1–E6/E10/E11/E13, bank-row matching) run in deterministic Python + cheap specialized SLMs on a free CPU VM (`gliner2-large-v1`, `Qwen3-Reranker-0.6B`, `pii-redact`) — zero tokens spent on predictable accounting, and **100% immune to WhatsApp prompt injection**.
> - **Multimodal & safety edges** use task-specific SIE Serverless models (`GLM-OCR` + `LightOnOCR-3` fallback, `whisper-large-v3-turbo`, `Qwen3Guard-Gen-4B`), disk-cached in `.cache/sie`.
> - **Agentic loop** (`Gemma-4-31B` drafting → dual guard → reply re-computation → human approval) runs *only* on genuinely ambiguous or disputed long-tail items.
> - Every model choice (including why we replaced GLiNER2 table extraction with arithmetic-aligned parsing and why we rejected `convaiinnovations/laya-multilingual` on romanised Hinglish) is measured in [docs/sie_findings.md](docs/sie_findings.md) and [data/eval_results.json](data/eval_results.json).

## Status

- [x] Deterministic ledger with Indian commercial-court rules (E1–E6, E10 Limitation Act, E11 s.34 CPC interest hold, E13 s.42 SoGA deemed acceptance) (`src/who_owes_what/ledger/engine.py`)
- [x] **10 real Delhi Commercial Court decrees (2025–2026)** as regression tests reproduced to ₹0 diff (`data/real/cases/`, `tests/ledger/test_real_cases.py`)
- [x] Researched domain rules and vocabulary with primary sources (`data/real/`)
- [x] SIE extraction, OCR, ASR, Reranker, Guard, and Decide evaluated (`docs/sie_findings.md`)
- [x] Ingest: WhatsApp export parser, Whisper (voice), Arithmetic-Gated Dual-OCR (`GLM-OCR` → `LightOnOCR-3-4B`) + Indian GST/thermal/kaccha table parser, bank CSV (`src/who_owes_what/ingest/`)
- [x] Synthetic Track 1 cases C1–C5 with answer keys (`data/cases/c1_seasonal_return/` … `c5_broker_default_escalate/`)
- [x] Agent loop: multilingual question drafting (`Gemma-4-31B`), dual guard (`Qwen3Guard-Gen-4B` + grounding guard), multi-turn counter-offer & prompt-injection guard (`agent/negotiate.py`), human approval gate (`src/who_owes_what/agent/`)
- [x] **Real-world MSME & CA integrations**: Native **PDF invoice OCR** (`pdftoppm` → Arithmetic-Gated Dual-OCR), **GST Portal GSTR-2B JSON importer** (Court Rule E4: buyer ITC claim releases held invoices automatically), **TallyPrime XML Voucher export** (`/api/cases/<id>/tally.xml`), live **Browser Mic → SIE Whisper** voice-to-ledger, and **two-way WhatsApp bridge** (`agent/whatsapp_live.py`)
- [x] **Trade Dispute Workbench UI** at `/` & `/v8` (**9.4 / 10** across a 4-critic UI council, 34-word calm landing composer, **live browser Mic → SIE Whisper voice-to-ledger**, live drag-and-drop multimodal `/api/cases/compose` + `/api/cases/<id>/attach` for bills/PDF/GSTR-2B/CSV/voice, **1-click Live SIE Adversarial Counterparty Simulator**, **1-click Live SIE Stack Verifier & SDK Audit Log**, **SIE `Qwen3-Reranker-0.6B` Legal Precedents** in Proof Inspector & s.65B packet, **Association Memory & Risk Watchlist**, and live Proofs tabs), with frozen Swiss-Grid `/v4` (**141 words**, 15.5px) preserved + `WHO_OWES_WHAT_DEMO_MODE=1` + Docker/Render/Fly deploy kit + **10-slide keynote deck** ([docs/deck.html](docs/deck.html) · [docs/Who_Owes_What_Deck.pdf](docs/Who_Owes_What_Deck.pdf)) (`src/who_owes_what/web/`)
- [x] Quantitative SIE, 80-invoice GST OCR, 16-dispute adversarial negotiation, and Chaos fuzzing benchmarks (`data/eval_results.json`, `data/large_ocr_benchmark.json`, `data/negotiation_sim_results.json`, `data/chaos_results.json`)

## Measured Benchmarks

| Evaluation | Result | Notes |
|---|---|---|
| **Real Delhi Commercial Court decrees (2025–2026)** + Track 1 cases C1–C5 | **15 / 15** (`₹0` diff) | **10/10 real court decrees** (unsigned bilties E1, limitation E10, 18–24% interest rejection E11, s.42 SoGA deemed acceptance E13, dishonoured cheques, GSTR-2A/2B) + C1–C5 exact |
| **80-Invoice Indian GST OCR Benchmark (`data/large_ocr_benchmark.json`)** | **79 / 80** (`98.8%`) · **100% precision** | `Divya52/indian-gst-invoices` (40 Devanagari/Kannada + 24 visual prompt injections + 16 handwritten/thermal): Arithmetic-Gated Router saves **75.5% credits** vs LightOn-always (`2,783` vs `11,370 cr`), escalates only on 6/80 genuine GLM-OCR errors (rescuing 5/6 incl. a ₹27.7L digit hallucination), safely abstains on 1 dual-error handwritten bill (`0` wrong, `0` injection leaks) |
| **16-Dispute Adversarial Negotiation Sim (`data/negotiation_sim_results.json`)** | **12 / 16** converged · **0 leaks** | 55 live turns (`Gemma-4-31B` + `Qwen3Guard-Gen-4B`): 11 full settlements (human-approval gated), 1 partial convergence, 4 clean panch escalations; **0** ungrounded rupees across 168 messages, **0/15** Rule E11 interest leaks, **0/7** prompt-injection bucket shifts; avg cost **220.5 cr (\$0.0022 / ₹0.19) per dispute** |
| **10-Model SIE Pareto Arena (`data/arena_results.json`)** | **4 / 4** Pareto winners | Arithmetic-Gated OCR (`5/5` at `184 cr`), `Gemma-4-31B` (`100%`, `1.36s` warm, `50 cr` vs `DeepSeek-V4.1-Flash` `0%` reasoning trap), Hybrid Guard (`7/7` vs Granite Hinglish FP), `Qwen3-Reranker-0.6B` (`6/6`, 52% cheaper & wider margin than `4B`) |
| **Adversarial Security & Chaos Fuzzing (`data/eval_results.json`, `data/chaos_results.json`)** | **18 / 18** + **500 / 500** (`0` violations) | 100 randomized disputes in `43 ms` proving ₹0 conservation, E1/E2 delivery safety, Hinglish/Hindi/Gujarati prompt-injection immunity, doctored bill abstention, and Rule E11 interest isolation |

## Closest existing product (and what we handle that it doesn't)

- **Khatabook / Vyapar / TallyPrime** maintain a **single-sided ledger** that assumes someone manually types every invoice and payment. They cannot ingest a dispute's raw WhatsApp export (Hinglish/Hindi/Gujarati chats, voice notes, photos of bills/bilties, bank CSVs), reconcile conflicting claims from both sides, or hold back invoices lacking delivery proof under Indian commercial-court rules.
- **Association complaint portals & ODR platforms (FOSTTA app, Sama, Presolv360)** digitise filing and arbitrator scheduling, but a human clerk still reads every screenshot, listens to voice notes, and reconciles the hisaab by hand before the panel meets.
- **What Who Owes What handles that they don't:** turns both sides' messy multimodal evidence into one audited ledger (`claimed / agreed / in dispute / held by rule / unanswered`) with zero LLM arithmetic, matches messy references and bank rows with explicit confidence scores (saying "no match" instead of guessing), asks each side one guard-checked question per open item in their own language, and holds every money-committing settlement draft for human approval.

## Run

```bash
uv sync
uv run pytest                                                          # offline test suite (83 tests, incl. 10/10 real court decrees)
uv run python -m who_owes_what.web.server --port 8000                  # open http://127.0.0.1:8000/ (Trade Dispute Workbench) or /v4
WHO_OWES_WHAT_DEMO_MODE=1 uv run python -m who_owes_what.web.server    # safe rate-limited, cache-only public demo mode
python3 scripts/qa_ui.py                                               # headless Chromium QA suite (/ Workbench + /v4 budget, 0 errors)
uv run python -m who_owes_what.evals.suite --live                      # 5-benchmark SIE & adversarial suite
uv run python -m who_owes_what.evals.large_ocr                         # 80-invoice Indian GST OCR benchmark (cached)
uv run python -m who_owes_what.evals.negotiation_sim                   # 16-dispute adversarial negotiation simulator (cached)
uv run python -m who_owes_what.evals.chaos                             # 100-dispute Chaos Ledger invariant fuzzing (500 checks)
```

## Layout

```
src/who_owes_what/
  ledger/    deterministic hisaab (engine.py), messy ref/bank matcher (match.py), evidence compiler (compile.py)
  ingest/    WhatsApp export parser, amount normaliser, arithmetic-aligned invoice parser, case → evidence.jsonl
  agent/     question planner, Gemma-4 drafting, Qwen3Guard + grounding guard, reranker/PII, s.65B packet, live WhatsApp
  evals/     quantitative SIE & adversarial security benchmark suite (Divya52/indian-gst-invoices + red-team)
  web/       zero-dependency Case-Desk HTTP server & UI
  sie/       SIE client router (VM CPU + Serverless GPU) + SHA-256 disk cache
synth/       synthetic demo case generators (watermarked docs, phone-photo degradation, TTS voice notes)
data/real/   researched, sourced: court evidence rules, trade customs, datasets, real cases
data/cases/  synthetic demo cases C1–C5 + answer keys + live SIE evidence snapshots
docs/        ARCHITECTURE, DECISIONS, ROADMAP, infra, sie_findings, synthetic_spec
scripts/     probes/ (SIE experiments), vm/ (remote SIE server + tunnel)
```

## License

Apache-2.0
