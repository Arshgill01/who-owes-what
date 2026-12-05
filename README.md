# Who Owes What

- **Workflow:** A trade association's case desk (e.g. Surat's textile associations, which take 10–15 payment complaints a day and settle about 1 in 3) prepares each seller-vs-buyer dispute by hand: reading both sides' WhatsApp chats, voice notes, bills and bilties to work out what is actually owed.
- **Input:** Both sides' WhatsApp exports (Hinglish/Hindi/Gujarati text), voice notes, photos of bills, challans and bilties, and bank/UPI statements.
- **Action:** Builds one two-sided ledger, stating what was claimed, what both sides' own evidence agrees on, what is in dispute and what a rule holds back. Then it asks each side one specific question per open item, in their language, and drafts a settlement for a person to approve.
- **Proof:** Every number opens its arithmetic and sources, and the ledger is plain code, not a model. It reproduces real commercial-court computations to the rupee (`tests/ledger/test_real_cases.py`: *Rani Sarees v. Prem Kumar*, 2025 → ₹2,82,191 undisputed).

Superlinked has permission to republish this project as an example.

---

## Superlinked SIE Models Used (and Where)

All model inference runs **100% on Superlinked SIE** (no external LLM API keys). Every call routes through [sie/client.py](src/who_owes_what/sie/client.py) and is SHA-256 disk-cached in [sie/cache.py](src/who_owes_what/sie/cache.py). **No model output enters ledger arithmetic** ([ledger/engine.py](src/who_owes_what/ledger/engine.py) is plain deterministic Python).

| Capability | SIE Model | SDK Method | Where Used in Code | Runtime |
|---|---|---|---|---|
| **Document OCR** (Arithmetic-Gated Router) | `zai-org/GLM-OCR` (primary) · `lightonai/LightOnOCR-3-4B` (arithmetic fallback) | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py), [ingest/consensus.py](src/who_owes_what/ingest/consensus.py), [evals/arena.py](src/who_owes_what/evals/arena.py) | SIE Serverless GPU |
| **Voice Note ASR** (Hindi & Gujarati `.opus`) | `openai/whisper-large-v3-turbo` | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py) (`ingest`), [agent/whatsapp_live.py](src/who_owes_what/agent/whatsapp_live.py) | SIE Serverless GPU |
| **Structured Extraction** (Hinglish chats & headers) | `fastino/gliner2-large-v1` | `extract` (`output_schema`) | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py) (`_facts`) | Self-hosted SIE CPU VM (`SIE_TEXT_URL`) |
| **Semantic Contradiction Reranking** | `Qwen/Qwen3-Reranker-0.6B` *(benchmarked vs `Qwen3-Reranker-4B`)* | `score` | [agent/intel.py](src/who_owes_what/agent/intel.py) (`retrieve_relevant_evidence`), [evals/arena.py](src/who_owes_what/evals/arena.py) | Self-hosted SIE CPU VM / Serverless |
| **PII Redaction** (anonymised panel briefs) | `superlinked/pii-redact` | `extract` | [agent/intel.py](src/who_owes_what/agent/intel.py) (`anonymize_brief`), [agent/packet.py](src/who_owes_what/agent/packet.py) | Self-hosted SIE CPU VM |
| **Multilingual Drafting** (Hinglish / Hindi / Gujarati) | `google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec` *(benchmarked vs `Qwen3.8-27B-FP8`, `Qwen3.5-4B`, `DeepSeek-V4.1-Flash`)* | `chat_completions` | [agent/loop.py](src/who_owes_what/agent/loop.py) (`_draft_with_sie`), [evals/arena.py](src/who_owes_what/evals/arena.py) | SIE Serverless GPU |
| **Outgoing Safety Guardrail** | `Qwen/Qwen3Guard-Gen-4B` *(benchmarked vs `granite-guardian-3.0-2b`)* | `chat_completions` | [agent/guard.py](src/who_owes_what/agent/guard.py) (`check_outgoing_message`), [evals/arena.py](src/who_owes_what/evals/arena.py) | SIE Serverless GPU |

> **Workflow vs. Agentic Split (why each model is chosen by evals):**
> - **Repeatable steps** (WhatsApp parsing, invoice table arithmetic, court-rule delivery holds E1–E6, bank-row matching) run in deterministic Python + cheap specialized SLMs on a free CPU VM (`gliner2-large-v1`, `Qwen3-Reranker-0.6B`, `pii-redact`) — zero tokens spent on predictable accounting, and **100% immune to WhatsApp prompt injection**.
> - **Multimodal & safety edges** use task-specific SIE Serverless models (`GLM-OCR` + `LightOnOCR-3` fallback, `whisper-large-v3-turbo`, `Qwen3Guard-Gen-4B`), disk-cached in `.cache/sie`.
> - **Agentic loop** (`Gemma-4-31B` drafting → dual guard → reply re-computation → human approval) runs *only* on genuinely ambiguous or disputed long-tail items.
> - Every model choice (including why we replaced GLiNER2 table extraction with arithmetic-aligned parsing and why we rejected `convaiinnovations/laya-multilingual` on romanised Hinglish) is measured in [docs/sie_findings.md](docs/sie_findings.md) and [data/eval_results.json](data/eval_results.json).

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
| **10-Model SIE Pareto Arena (`data/arena_results.json`)** | **4 / 4** Pareto winners | Arithmetic-Gated OCR (`5/5` at `184 cr`, 50% cheaper than LightOn-always), `Gemma-4-31B` (`100%`, `1.36s` warm, `50 cr` vs `DeepSeek-V4.1-Flash` `0%` reasoning trap), Hybrid Guard (`7/7` vs Granite Hinglish FP), `Qwen3-Reranker-0.6B` (`6/6`, 52% cheaper & wider margin than `4B`) |
| **Chaos Ledger Fuzzing Harness (`data/chaos_results.json`)** | **500 / 500** (`0` violations) | 100 randomized disputes in `43 ms` proving ₹0 conservation, E1/E2 delivery safety, English/Hindi/Gujarati prompt-injection immunity, doctored bill/kaccha parchi abstention, and Rule E11 interest isolation |

## Closest existing product (and what we handle that it doesn't)

- **Khatabook / Vyapar / TallyPrime** maintain a **single-sided ledger** that assumes someone manually types every invoice and payment. They cannot ingest a dispute's raw WhatsApp export (Hinglish/Hindi/Gujarati chats, voice notes, photos of bills/bilties, bank CSVs), reconcile conflicting claims from both sides, or hold back invoices lacking delivery proof under Indian commercial-court rules.
- **Association complaint portals & ODR platforms (FOSTTA app, Sama, Presolv360)** digitise filing and arbitrator scheduling, but a human clerk still reads every screenshot, listens to voice notes, and reconciles the hisaab by hand before the panel meets.
- **What Who Owes What handles that they don't:** turns both sides' messy multimodal evidence into one audited ledger (`claimed / agreed / in dispute / held by rule / unanswered`) with zero LLM arithmetic, matches messy references and bank rows with explicit confidence scores (saying "no match" instead of guessing), asks each side one guard-checked question per open item in their own language, and holds every money-committing settlement draft for human approval.

## Run

```bash
uv sync
uv run pytest                                                          # offline test suite (62 tests)
uv run python -m who_owes_what.web.server --port 8000                  # open http://127.0.0.1:8000 (auto-falls back to SIE Serverless if VM is off)
uv run python -m who_owes_what.ingest.pipeline data/cases/c1_seasonal_return
uv run python -m who_owes_what.evals.suite --live                      # run 5-benchmark SIE & adversarial suite
uv run python -m who_owes_what.evals.arena                             # run 10-model SIE Pareto Arena (cached)
uv run python -m who_owes_what.evals.chaos                             # run 100-dispute Chaos Ledger invariant fuzzing (500 checks)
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
