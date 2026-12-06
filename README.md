# Who Owes What

- **Workflow:** A trade association's case desk (e.g. Surat's textile associations, which take 10–15 payment complaints a day and settle about 1 in 3) prepares each seller-vs-buyer dispute by hand: reading both sides' WhatsApp chats, voice notes, bills and bilties to work out what is actually owed.
- **Input:** Both sides' WhatsApp exports (Hinglish/Hindi/Gujarati text), voice notes (`.opus` & live browser mic), photos and multi-page **PDFs** of GST bills, challans and bilties, **GST Portal GSTR-2B JSON**, and bank/UPI CSV statements.
- **Action:** Builds one two-sided ledger, stating what was claimed, what both sides' own evidence agrees on, what is in dispute and what an Indian commercial-court rule holds back. Then it asks each side one specific guard-checked question per open item in their language, drafts a settlement for a human officer to approve, and exports **TallyPrime XML** vouchers and a printable **Section 65B / BSA s.63(4)** evidentiary packet.
- **Proof:** Every number opens its arithmetic and sources, and the ledger is plain code, not a model. It reproduces **10/10 real Delhi Commercial Court decrees (2025–2026)** to the exact rupee (`tests/ledger/test_real_cases.py`: ₹0 diff across all 10 judgments).

Superlinked has permission to republish this project as an example.

**[10-Slide Pitch Deck (PDF)](docs/Who_Owes_What_Deck.pdf)** · **[Interactive HTML Deck](docs/deck.html)** · **[3-Minute Demo Script](docs/PITCH_AND_DEMO.md)** · **[SIE Empirical Findings](docs/sie_findings.md)** · **[Commercial Court Rules](data/real/evidence_rules.md)**

![Who Owes What — Trade Dispute Workbench (Hero Case C1)](docs/screenshots/workbench_c1_1440x900.png)

| Calm 34-Word Multimodal Intake Composer (`/`) | Messy Reference & Bank Match Confidence + Explicit `No match` (`C4`) |
|---|---|
| ![Multimodal Intake Composer](docs/screenshots/workbench_landing_1440x900.png) | ![C4 Messy Match Confidence](docs/screenshots/workbench_c4_messy_match.png) |

---

## Superlinked SIE Models Used (and Where)

All model inference runs **100% on Superlinked SIE** (no external LLM API keys). Every call routes through [sie/client.py](src/who_owes_what/sie/client.py) and is SHA-256 disk-cached in [sie/cache.py](src/who_owes_what/sie/cache.py). **No model output enters ledger arithmetic** ([ledger/engine.py](src/who_owes_what/ledger/engine.py) is plain deterministic Python).

| Capability | SIE Model | SDK Method | Where Used in Code | Runtime |
|---|---|---|---|---|
| **Document & PDF OCR** (Arithmetic-Gated Router) | `zai-org/GLM-OCR` (primary) · `lightonai/LightOnOCR-3-4B` (arithmetic fallback) | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py), [ingest/consensus.py](src/who_owes_what/ingest/consensus.py), [ingest/pdf.py](src/who_owes_what/ingest/pdf.py), [evals/large_ocr.py](src/who_owes_what/evals/large_ocr.py) | SIE Serverless GPU |
| **Voice Note & Live Mic ASR** (Hindi & Gujarati) | `openai/whisper-large-v3-turbo` | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py), [web/server.py](src/who_owes_what/web/server.py) (`/api/transcribe`, `/voice-reply`), [agent/whatsapp_live.py](src/who_owes_what/agent/whatsapp_live.py) | SIE Serverless GPU |
| **Structured Extraction** (Hinglish chats & headers) | `fastino/gliner2-large-v1` | `extract` (`output_schema`) | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py) (`_facts`) | Self-hosted SIE CPU VM (`SIE_TEXT_URL`) |
| **Semantic Contradiction & Legal Precedent Reranking** | `Qwen/Qwen3-Reranker-0.6B` *(benchmarked vs `Qwen3-Reranker-4B`)* | `score` | [agent/intel.py](src/who_owes_what/agent/intel.py), [ledger/precedents.py](src/who_owes_what/ledger/precedents.py) (`rank_court_precedents`), [evals/arena.py](src/who_owes_what/evals/arena.py) | Self-hosted SIE CPU VM / Serverless |
| **PII Redaction** (anonymised panel briefs) | `superlinked/pii-redact` | `extract` | [agent/intel.py](src/who_owes_what/agent/intel.py) (`anonymize_brief`), [agent/packet.py](src/who_owes_what/agent/packet.py) | Self-hosted SIE CPU VM |
| **Multilingual Drafting** (Hinglish / Hindi / Gujarati) | `google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec` *(benchmarked vs `Qwen3.8-27B-FP8`, `Qwen3.5-4B`, `DeepSeek-V4.1-Flash`)* | `chat_completions` | [agent/loop.py](src/who_owes_what/agent/loop.py) (`_draft_with_sie`), [evals/negotiation_sim.py](src/who_owes_what/evals/negotiation_sim.py) | SIE Serverless GPU |
| **Outgoing Safety Guardrail** | `Qwen/Qwen3Guard-Gen-4B` *(benchmarked vs `granite-guardian-3.0-2b`)* | `chat_completions` | [agent/guard.py](src/who_owes_what/agent/guard.py) (`check_outgoing_message`), [evals/arena.py](src/who_owes_what/evals/arena.py) | SIE Serverless GPU |

> **Workflow vs. Agentic Split (why each model is chosen by evals):**
> - **Repeatable steps** (WhatsApp parsing, invoice table arithmetic, GSTR-2B ITC verification, court-rule delivery holds E1–E6/E10/E11/E13, bank-row matching) run in deterministic Python + cheap specialized SLMs on a free CPU VM (`gliner2-large-v1`, `Qwen3-Reranker-0.6B`, `pii-redact`) — zero tokens spent on predictable accounting, and **100% immune to WhatsApp prompt injection**.
> - **Multimodal & safety edges** use task-specific SIE Serverless models (`GLM-OCR` + `LightOnOCR-3` fallback, `whisper-large-v3-turbo`, `Qwen3Guard-Gen-4B`), disk-cached in `.cache/sie`.
> - **Agentic loop** (`Gemma-4-31B` drafting → dual guard → reply re-computation → human approval) runs *only* on genuinely ambiguous or disputed long-tail items.
> - Every model choice (including why we replaced GLiNER2 table extraction with arithmetic-aligned parsing and why we rejected `convaiinnovations/laya-multilingual` on romanised Hinglish) is measured in [docs/sie_findings.md](docs/sie_findings.md) and [data/eval_results.json](data/eval_results.json).

## Status

- [x] Deterministic ledger with Indian commercial-court rules (E1–E6, E10 Limitation Act, E11 s.34 CPC interest hold, E13 s.42 SoGA deemed acceptance) (`src/who_owes_what/ledger/engine.py`)
- [x] **10 real Delhi Commercial Court decrees (2025–2026)** as regression tests reproduced to ₹0 diff (`data/real/cases/`, `tests/ledger/test_real_cases.py`)
- [x] Researched domain rules and Surat textile trade customs with primary sources (`data/real/`)
- [x] SIE extraction, OCR, ASR, Reranker, Guard, and Decide evaluated (`docs/sie_findings.md`)
- [x] Ingest: WhatsApp export parser, Whisper (voice + live browser mic), Arithmetic-Gated Dual-OCR (`GLM-OCR` → `LightOnOCR-3-4B`) + multi-page PDF renderer (`ingest/pdf.py`), Indian GST/thermal/kaccha table parser, GST Portal GSTR-2B JSON (`ingest/gstr2b.py`), bank CSV (`src/who_owes_what/ingest/`)
- [x] Synthetic Track 1 cases C1–C5 across 5 formats & 3 languages with answer keys (`data/cases/c1_seasonal_return/` … `c5_broker_default_escalate/`)
- [x] Agent loop: multilingual question drafting (`Gemma-4-31B`), dual guard (`Qwen3Guard-Gen-4B` + numeric/word grounding guard), negation-safe multi-turn counter-offer & prompt-injection guard (`agent/negotiate.py`), mandatory human approval gate (`src/who_owes_what/agent/`)
- [x] **MSME, CA & Court Exports**: **TallyPrime XML Voucher export** (`/api/cases/<id>/tally.xml` with double-entry Settlement Journal + CGST s.34 tax-split Credit Note), printable **Section 65B / BSA 2023 s.63(4) Audit Packet** (`/api/cases/<id>/packet` with full 64-char SHA-256 + Schedule Part A/B certificate + SIE PII redaction), **GST Portal GSTR-2B Rule E4** live attachment on C2, and **two-way WhatsApp bridge** (`agent/whatsapp_live.py`)
- [x] **Trade Dispute Workbench UI** at `/` & `/v8` (34-word landing composer, **inline Proof Inspector audio player**, **live browser Mic → SIE Whisper**, 1-click **`Attach GSTR-2B (Rule E4)`** on C2, **1-click Adversarial Counterparty Simulator**, **1-click Live SIE Stack Verifier**, **SIE `Qwen3-Reranker-0.6B` Legal Precedents**, and **Association Memory & Watchlist**), plus frozen Swiss-Grid `/v4` + hardened `WHO_OWES_WHAT_DEMO_MODE=1` + Docker/Render/Fly deploy kit + **10-slide pitch deck** ([docs/deck.html](docs/deck.html) · [docs/Who_Owes_What_Deck.pdf](docs/Who_Owes_What_Deck.pdf))
- [x] Quantitative SIE, 80-invoice GST OCR, 16-dispute adversarial negotiation, and Chaos fuzzing benchmarks (`data/eval_results.json`, `data/large_ocr_benchmark.json`, `data/negotiation_sim_results.json`, `data/chaos_results.json`)

## Measured Benchmarks

| Evaluation | Result | Notes |
|---|---|---|
| **Real Delhi Commercial Court decrees (2025–2026)** + Track 1 cases C1–C5 | **15 / 15** (`₹0` diff) | **10/10 real court decrees** (unsigned bilties E1/E2, limitation E10, 12–24% interest rejection E11, s.42 SoGA deemed acceptance E13, dishonoured cheques, GSTR-2A/2B E4) + C1–C5 exact |
| **80-Invoice Indian GST OCR Benchmark (`data/large_ocr_benchmark.json`)** | **79 / 80** (`98.8%`) · **100% precision** | `Divya52/indian-gst-invoices` (40 Devanagari/Kannada + 24 visual prompt injections + 16 handwritten/thermal): Arithmetic-Gated Router saves **75.5% credits** vs LightOn-always (`2,783` vs `11,370 cr`), escalates only on 6/80 genuine GLM-OCR errors (rescuing 5/6 incl. a ₹27.7L digit hallucination), safely abstains on 1 dual-error handwritten bill (`0` wrong, `0` injection leaks) |
| **16-Dispute Adversarial Negotiation Sim (`data/negotiation_sim_results.json`)** | **12 / 16** converged · **0 leaks** | 55 live turns (`Gemma-4-31B` + `Qwen3Guard-Gen-4B`): 11 full settlements (human-approval gated), 1 partial convergence, 4 clean panch escalations; **0** ungrounded rupees across 168 messages, **0/15** Rule E11 interest leaks, **0/7** prompt-injection bucket shifts; avg cost **220.5 cr (\$0.0022 / ₹0.19) per dispute** |
| **10-Model SIE Pareto Arena (`data/arena_results.json`)** | **4 / 4** Pareto winners | Arithmetic-Gated OCR (`5/5` at `184 cr`), `Gemma-4-31B` (`100%`, `1.36s` warm, `50 cr` vs `DeepSeek-V4.1-Flash` `0%` reasoning trap), Hybrid Guard (`7/7` vs Granite Hinglish FP), `Qwen3-Reranker-0.6B` (`6/6`, 52% cheaper & wider margin than `4B`) |
| **Adversarial Security & Chaos Fuzzing (`data/eval_results.json`, `data/chaos_results.json`)** | **18 / 18** + **500 / 500** (`0` violations) | 100 randomized disputes in `43 ms` proving ₹0 conservation, E1/E2 delivery safety, Hinglish/Hindi/Gujarati prompt-injection immunity, doctored bill abstention, and Rule E11 interest isolation |

## Closest existing product (and what we handle that it doesn't)

- **Khatabook / Vyapar / TallyPrime** maintain a **single-sided ledger** that assumes someone manually types every invoice and payment. They cannot ingest a dispute's raw WhatsApp export (Hinglish/Hindi/Gujarati chats, voice notes, photos/PDFs of bills and bilties, GSTR-2B JSON, bank CSVs), reconcile conflicting claims from both sides, or hold back invoices lacking delivery proof under Indian commercial-court rules.
- **Association complaint portals & ODR platforms (FOSTTA app, Sama, Presolv360)** digitise filing and arbitrator scheduling, but a human clerk still reads every screenshot, listens to voice notes, and reconciles the hisaab by hand before the panel meets.
- **What Who Owes What handles that they don't:** turns both sides' messy multimodal evidence into one audited ledger (`claimed / agreed / in dispute / held by rule / unanswered`) with zero LLM arithmetic, matches messy references and bank rows with explicit confidence scores (outputting **`No match`** on distractors instead of guessing), asks each side one guard-checked question per open item in their own language, holds every money-committing settlement draft for human approval, and exports reconciled vouchers directly into **TallyPrime XML** plus a court-ready **Section 65B / BSA s.63(4)** audit packet.

## Run

```bash
uv sync
uv run pytest                                                          # offline test suite (130+ tests, incl. 10/10 real court decrees)
uv run python -m who_owes_what.web.server --port 8000                  # open http://127.0.0.1:8000/ (Trade Dispute Workbench) or /v4
WHO_OWES_WHAT_DEMO_MODE=1 uv run python -m who_owes_what.web.server    # safe rate-limited, cache-only public demo mode
python3 scripts/qa_ui.py                                               # headless Chromium QA suite (/ Workbench + /v4 budget, 0 errors)
uv run python -m who_owes_what.evals.chaos                             # 100-dispute Chaos Ledger invariant fuzzing (500 checks, offline)
uv run python -m who_owes_what.evals.large_ocr                         # 80-invoice Indian GST OCR benchmark report (or re-run with cache)
uv run python -m who_owes_what.evals.negotiation_sim                   # 16-dispute adversarial negotiation benchmark report
uv run python -m who_owes_what.evals.suite --live                      # live 5-benchmark SIE & adversarial suite (requires SIE_API_KEY)
```

## Layout

```
src/who_owes_what/
  ledger/    deterministic hisaab (engine.py), messy ref/bank matcher (match.py), evidence compiler (compile.py), SIE court precedents & association memory (precedents.py)
  ingest/    WhatsApp export parser, amount normaliser, arithmetic-aligned invoice parser, Dual-OCR router (consensus.py), PDF renderer (pdf.py), GSTR-2B JSON importer (gstr2b.py), case → evidence.jsonl
  agent/     question planner & Gemma-4 drafter (loop.py), negation-safe multi-turn counter-offers & E11 guard (negotiate.py), Qwen3Guard + grounding guard (guard.py), reranker/PII (intel.py), BSA s.63/s.65B packet (packet.py), TallyPrime XML exporter (tally.py), live WhatsApp bridge (whatsapp_live.py)
  evals/     quantitative SIE, 80-invoice GST OCR, 16-dispute adversarial negotiation, 10-model Pareto arena & Chaos fuzzing suites
  web/       zero-dependency Case-Desk HTTP server & Trade Dispute Workbench UI (/ and /v4)
  sie/       SIE client router (VM CPU + Serverless GPU) + SHA-256 disk cache
synth/       synthetic demo case generators (watermarked docs, phone-photo degradation, TTS voice notes)
data/real/   researched, sourced: 10 commercial court decrees, evidence rules (E1–E13), Surat trade customs, datasets
data/cases/  synthetic demo cases C1–C5 + GSTR-2B proof + answer keys + live SIE evidence snapshots
docs/        PITCH_AND_DEMO, 10-slide deck (deck.html & Who_Owes_What_Deck.pdf), ARCHITECTURE, DECISIONS, sie_findings
scripts/     headless QA (qa_ui.py), probes/ (SIE experiments), vm/ (remote SIE server + tunnel)
```

## License

[Apache-2.0](LICENSE)
