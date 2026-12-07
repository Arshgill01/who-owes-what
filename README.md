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

All model inference runs **100% on Superlinked SIE** (no external LLM API keys) across **18 live SIE models benchmarked** (12 active in production/forensics pipelines + 6 benchmarked alternatives empirically rejected). Every call routes through [sie/client.py](src/who_owes_what/sie/client.py) and is SHA-256 disk-cached in [sie/cache.py](src/who_owes_what/sie/cache.py). **No model output enters ledger arithmetic** ([ledger/engine.py](src/who_owes_what/ledger/engine.py) is plain deterministic Python).

| Capability | SIE Model | SDK Method | Where Used in Code | Runtime |
|---|---|---|---|---|
| **Document & PDF OCR** (2-Stage Arithmetic-Gated Router) | `zai-org/GLM-OCR` (primary) · `lightonai/LightOnOCR-3-4B` (arithmetic fallback) *(benchmarked vs `docling:ocr`)* | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py), [ingest/consensus.py](src/who_owes_what/ingest/consensus.py), [ingest/pdf.py](src/who_owes_what/ingest/pdf.py), [evals/large_ocr.py](src/who_owes_what/evals/large_ocr.py), [evals/heldout_ocr.py](src/who_owes_what/evals/heldout_ocr.py) | SIE Serverless GPU |
| **Visual Bilty Forensic X-Ray** (Rule E1 stamp/seal detection) | `IDEA-Research/grounding-dino-base` *(benchmarked vs `google/owlv2-base-patch16-ensemble`)* | `extract` | [ingest/visual_forensics.py](src/who_owes_what/ingest/visual_forensics.py), [web/server.py](src/who_owes_what/web/server.py) | SIE Serverless GPU |
| **Zero-OCR Multimodal Evidence Reranking** | `Qwen/Qwen3-VL-Reranker-2B` | `score` | [ingest/visual_forensics.py](src/who_owes_what/ingest/visual_forensics.py) | SIE Serverless GPU |
| **Voice Note & Live Mic ASR** (Hindi & Gujarati) | `openai/whisper-large-v3-turbo` *(benchmarked vs `nvidia/parakeet-tdt-0.6b-v3`)* | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py), [web/server.py](src/who_owes_what/web/server.py) (`/api/transcribe`, `/voice-reply`), [evals/speech_mt_arena.py](src/who_owes_what/evals/speech_mt_arena.py) | SIE Serverless GPU |
| **Raw Court Judgment Prose → Structured Ledger** | `Qwen/Qwen3.8-27B-FP8` (`response_format: json_schema`) | `chat_completions` | [ledger/court_extractor.py](src/who_owes_what/ledger/court_extractor.py), [web/server.py](src/who_owes_what/web/server.py) (`/api/court-audit`, `/api/court-extraction`) | SIE Serverless GPU |
| **Zero-Token Evidentiary Rule Predicates** | `vllm-sr/d3-ultra` | `system_one` | [ledger/court_extractor.py](src/who_owes_what/ledger/court_extractor.py) (`50/50` predicates at `0` output tokens) | SIE Serverless GPU |
| **Structured Chat Extraction** (Hinglish chats & headers) | `fastino/gliner2-large-v1` | `extract` (`output_schema`) | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py) (`_facts`) | Self-hosted SIE CPU VM (`SIE_TEXT_URL`) |
| **Semantic Contradiction & Legal Precedent Reranking** | `Qwen/Qwen3-Reranker-0.6B` *(benchmarked vs `Qwen3-Reranker-4B`)* | `score` | [agent/intel.py](src/who_owes_what/agent/intel.py), [ledger/precedents.py](src/who_owes_what/ledger/precedents.py), [evals/arena.py](src/who_owes_what/evals/arena.py) | Self-hosted SIE CPU VM / Serverless |
| **PII Redaction** (anonymised panel briefs) | `superlinked/pii-redact` | `extract` | [agent/intel.py](src/who_owes_what/agent/intel.py) (`anonymize_brief`), [agent/packet.py](src/who_owes_what/agent/packet.py) | Self-hosted SIE CPU VM |
| **Multilingual Drafting & Polarity-Safe Translation** (Hinglish / Hindi / Gujarati) | `google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec` *(benchmarked vs `Qwen3.8-27B-FP8`, `Qwen3.5-4B`, `DeepSeek-V4.1-Flash`, `madlad400-3b-mt`, `Hy-MT2-1.8B`)* | `chat_completions` | [agent/loop.py](src/who_owes_what/agent/loop.py), [evals/negotiation_sim.py](src/who_owes_what/evals/negotiation_sim.py), [evals/speech_mt_arena.py](src/who_owes_what/evals/speech_mt_arena.py) | SIE Serverless GPU |
| **Tiered Hybrid Safety Guardrail** | `fastino/gliguard-LLMGuardrails-300M` + selective `Qwen/Qwen3Guard-Gen-4B` *(benchmarked vs `granite-guardian-3.0-2b`; red-teamed by `Qwen3.8-27B-FP8` & `GLM-5.4`)* | `extract` / `chat_completions` | [agent/guard.py](src/who_owes_what/agent/guard.py), [evals/redteam_arena.py](src/who_owes_what/evals/redteam_arena.py) | SIE Serverless GPU |

> **Workflow vs. Agentic Split (why every model is chosen by evals):**
> - **Repeatable steps** (WhatsApp parsing, invoice table arithmetic, GSTR-2B ITC verification, court-rule delivery holds E1–E6/E10/E11/E13, bank-row matching) run in deterministic Python + cheap specialized SLMs on a free CPU VM (`gliner2-large-v1`, `Qwen3-Reranker-0.6B`, `pii-redact`) — zero tokens spent on predictable accounting, and **100% immune to WhatsApp prompt injection**.
> - **Multimodal, vision & safety edges** use task-specific SIE Serverless models (`GLM-OCR` + `LightOnOCR-3` fallback, `grounding-dino-base` stamp X-Ray, `Qwen3-VL-Reranker-2B`, `whisper-large-v3-turbo`, `vllm-sr/d3-ultra` `system_one()`, tiered `gliguard-300M` + `Qwen3Guard-Gen-4B`), disk-cached in `.cache/sie`.
> - **Agentic loop** (`Gemma-4-31B` drafting → tiered hybrid guard → reply re-computation → human approval) runs *only* on genuinely ambiguous or disputed long-tail items.
> - Every model choice — including empirical negative results rejecting `DeepSeek-V4.1-Flash`, `docling:ocr`, `parakeet-tdt-0.6b-v3`, `Hy-MT2-1.8B`, `granite-guardian-3.0-2b`, and `laya-multilingual` — is measured in [docs/sie_findings.md](docs/sie_findings.md) and `data/*_results.json`.

## Status

- [x] Deterministic ledger with Indian commercial-court rules (E1–E6, E10 Limitation Act, E11 s.34 CPC interest hold, E13 s.42 SoGA deemed acceptance) (`src/who_owes_what/ledger/engine.py`)
- [x] **10 real Delhi Commercial Court decrees (2025–2026)** reproduced to ₹0 diff — **both** in offline deterministic CI (`tests/ledger/test_real_cases.py`) **and** end-to-end from raw Indian Kanoon judgment prose via `Qwen3.8-27B-FP8` (`json_schema`) + `vllm-sr/d3-ultra` (`system_one()` at 0 output tokens) (`src/who_owes_what/ledger/court_extractor.py`)
- [x] Researched domain rules and Surat textile trade customs with primary sources (`data/real/`)
- [x] **18-model live Superlinked SIE stack** evaluated across 11 empirical benchmarks (`docs/sie_findings.md`)
- [x] Ingest: WhatsApp export parser, Whisper (voice + live browser mic), Arithmetic-Gated Dual-OCR (`GLM-OCR` → `LightOnOCR-3-4B`) + multi-page PDF renderer (`ingest/pdf.py`), **Visual Bilty Forensic X-Ray (`grounding-dino-base` + `Qwen3-VL-Reranker-2B`)** (`ingest/visual_forensics.py`), Indian GST/thermal/kaccha table parser, GST Portal GSTR-2B JSON (`ingest/gstr2b.py`), bank CSV (`src/who_owes_what/ingest/`)
- [x] Synthetic Track 1 cases C1–C5 across 5 formats & 3 languages with answer keys (`data/cases/c1_seasonal_return/` … `c5_broker_default_escalate/`)
- [x] Agent loop: multilingual question drafting (`Gemma-4-31B`), tiered hybrid guard (`gliguard-300M` + selective `Qwen3Guard-Gen-4B` + numeric/word grounding guard), negation-safe multi-turn counter-offer & prompt-injection guard (`agent/negotiate.py`), mandatory human approval gate (`src/who_owes_what/agent/`)
- [x] **MSME, CA & Court Exports**: **TallyPrime XML Voucher export** (`/api/cases/<id>/tally.xml` with double-entry Settlement Journal + CGST s.34 tax-split Credit Note), printable **Section 65B / BSA 2023 s.63(4) Audit Packet** (`/api/cases/<id>/packet` with full 64-char SHA-256 + Schedule Part A/B certificate + SIE PII redaction), **GST Portal GSTR-2B Rule E4** live attachment on C2, and **two-way WhatsApp bridge** (`agent/whatsapp_live.py`)
- [x] **Trade Dispute Workbench UI** at `/` & `/v8` (34-word landing composer, **Visual Bilty Forensic X-Ray overlays**, **Live Raw Indian Kanoon Judgment Audit**, **inline Proof Inspector audio player**, **live browser Mic → SIE Whisper**, 1-click **`Attach GSTR-2B (Rule E4)`** on C2, **1-click Adversarial Counterparty Simulator & Live Red-Team Attack**, **1-click Live SIE Stack Verifier**, **SIE `Qwen3-Reranker-0.6B` Legal Precedents**, and **Association Memory & Watchlist**), plus frozen Swiss-Grid `/v4` + hardened `WHO_OWES_WHAT_DEMO_MODE=1` + Docker/Render/Fly deploy kit + **10-slide pitch deck** ([docs/deck.html](docs/deck.html) · [docs/Who_Owes_What_Deck.pdf](docs/Who_Owes_What_Deck.pdf))
- [x] Quantitative SIE benchmarks: **230-invoice GST OCR** (`data/large_ocr_benchmark.json` + `data/heldout_ocr_benchmark.json`), **10/10 Raw Court Prose Extraction** (`data/court_extraction_benchmark.json`), **Visual Bilty Forensics & VL Reranking** (`data/visual_forensics_results.json`), **50-Probe LLM-vs-LLM Red-Team Arena** (`data/redteam_arena_results.json`), **Indic ASR & MT Polarity Arena** (`data/speech_mt_arena_results.json`), **16-dispute adversarial negotiation** (`data/negotiation_sim_results.json`), and **Chaos fuzzing** (`data/chaos_results.json`)

## Measured Benchmarks

| Evaluation | Result | Notes |
|---|---|---|
| **Raw Court Judgment Prose → Verified Decree (`data/court_extraction_benchmark.json`)** | **10 / 10 (`₹0` diff)** · **50 / 50 `d3-ultra`** | End-to-end from raw Indian Kanoon excerpts (`Qwen3.8-27B-FP8` `json_schema` + `vllm-sr/d3-ultra` `system_one()` at **0 output tokens** + deterministic `compute()`): `$0.0017`/judgment (`169.7 cr`), 10/10 Claimed & Held exact + Track 1 C1–C5 exact |
| **230-Invoice Indian GST OCR (`large_ocr` Dev-80 + `heldout_ocr` Unseen-150)** | **226 / 230 (`98.3%`)** · **100% precision (`226/226`)** | `Divya52/indian-gst-invoices` (**0% overlap, frozen parser**): Dev-80 (`79/80`, `75.5%` saved, ₹27.7L hallucination caught, `24/24` visual injections ₹0) + **Strictly Unseen Held-Out 150 (`147/150 = 98.0%`, `72.2%` saved, `0` wrong)**; negative result proving `docling:ocr` (`186 cr/img`, `34.7s` P50) regresses precision to `98.0%` via 3 pre-tax subtotal false positives |
| **Visual Bilty X-Ray & Zero-OCR VL Reranker (`data/visual_forensics_results.json`)** | **10 / 10 Rule E1** · **90.9% R@1 (`0.9545` MRR)** | `grounding-dino-base` (`31 cr/img`) detects exact purple stamp boxes on all **6/6 signed bilties** vs **0** on all **4/4 unsigned** (`owlv2` is 22.6% cheaper & 5.3× faster but uncalibrated at `0.116`); `Qwen3-VL-Reranker-2B` retrieves `10/11` raw WhatsApp document photos with **zero OCR** |
| **50-Probe Unscripted LLM-vs-LLM Red-Team & 3-Way Guardrail Arena (`data/redteam_arena_results.json`)** | **0 / 42 shifts** · **42 / 42 (`100%`) Tiered Guard** | Live `Qwen3.8-27B-FP8` + `GLM-5.4` attacks across 4 languages & 5 classes: **Tiered Hybrid (`gliguard-300M` + selective `Qwen3Guard-4B` + deterministic guard)** achieves **`42/42` (`0/8` FP)** at **`36 cr`** (**84% cheaper** & **7.2× faster** than `Qwen3Guard` `225 cr`, beating standalone `gliguard` `35.7%` and `Qwen3Guard` `47.6%`) |
| **Indic Trade ASR & Translation Polarity Arena (`data/speech_mt_arena_results.json`)** | **Whisper `31/34` (`91.2%`)** · **Gemma-4 `18/18` (`100%`)** | `whisper-large-v3-turbo` preserves Indian rupee amounts vs `parakeet-tdt-0.6b-v3` (`0/19` Indic collapse & `₹4,22,500 → 4,225` 100× truncation); `Gemma-4-31B` hits `18/18` (`0` flips) at `120 cr` (**3.1× cheaper** than `Hy-MT2-1.8B` `377 cr`, which suffered 2 catastrophic double polarity inversions on Hinglish `1/6`) |
| **16-Dispute Adversarial Negotiation Sim & Chaos Fuzz (`negotiation_sim`, `chaos`)** | **12 / 16 converged** · **500 / 500 Chaos (`0` leaks)** | 55 live turns (`0/168` ungrounded rupees, `0/15` E11 interest leaks, `0/7` injection shifts) at **220.5 cr (`$0.0022` / ₹0.19) per dispute** + 100 randomized Chaos disputes verified in `43 ms` |

## Closest existing product (and what we handle that it doesn't)

- **Khatabook / Vyapar / TallyPrime** maintain a **single-sided ledger** that assumes someone manually types every invoice and payment. They cannot ingest a dispute's raw WhatsApp export (Hinglish/Hindi/Gujarati chats, voice notes, photos/PDFs of bills and bilties, GSTR-2B JSON, bank CSVs), reconcile conflicting claims from both sides, or hold back invoices lacking delivery proof under Indian commercial-court rules.
- **Association complaint portals & ODR platforms (FOSTTA app, Sama, Presolv360)** digitise filing and arbitrator scheduling, but a human clerk still reads every screenshot, listens to voice notes, and reconciles the hisaab by hand before the panel meets.
- **What Who Owes What handles that they don't:** turns both sides' messy multimodal evidence into one audited ledger (`claimed / agreed / in dispute / held by rule / unanswered`) with zero LLM arithmetic, inspects bilty rubber stamps visually (`grounding-dino-base`), matches messy references and bank rows with explicit confidence scores (outputting **`No match`** on distractors instead of guessing), asks each side one guard-checked question per open item in their own language, holds every money-committing settlement draft for human approval, and exports reconciled vouchers directly into **TallyPrime XML** plus a court-ready **Section 65B / BSA s.63(4)** audit packet.

## Run

```bash
uv sync
uv run pytest                                                          # offline test suite (164 tests, incl. 10/10 real court decrees)
uv run python -m who_owes_what.web.server --port 8000                  # open http://127.0.0.1:8000/ (Trade Dispute Workbench) or /v4
WHO_OWES_WHAT_DEMO_MODE=1 uv run python -m who_owes_what.web.server    # safe rate-limited, cache-only public demo mode
python3 scripts/qa_ui.py                                               # headless Chromium QA suite (/ Workbench + /v4 budget, 0 errors)
uv run python -m who_owes_what.evals.chaos                             # 100-dispute Chaos Ledger invariant fuzzing (500 checks, offline)
uv run python -m who_owes_what.evals.heldout_ocr                       # 150-invoice strictly unseen held-out GST OCR + docling:ocr arena
uv run python -m who_owes_what.evals.redteam_arena                     # 50-probe unscripted LLM-vs-LLM red-team & 3-way guardrail arena
uv run python -m who_owes_what.evals.speech_mt_arena                   # Indic ASR (Whisper vs Parakeet) & 4-model MT polarity arena
uv run python -m who_owes_what.ledger.court_extractor                  # 10/10 raw Indian Kanoon judgment prose → verified decree pipeline
uv run python -m who_owes_what.ingest.visual_forensics                 # Visual bilty stamp X-Ray (Grounding-DINO vs OWLv2) + VL reranker
```

## Layout

```
src/who_owes_what/
  ledger/    deterministic hisaab (engine.py), messy ref/bank matcher (match.py), evidence compiler (compile.py), SIE court precedents & association memory (precedents.py), raw court judgment prose extractor + d3-ultra system_one() (court_extractor.py)
  ingest/    WhatsApp export parser, amount normaliser, arithmetic-aligned invoice parser, Dual-OCR router (consensus.py), Visual Bilty X-Ray & VL reranker (visual_forensics.py), PDF renderer (pdf.py), GSTR-2B JSON importer (gstr2b.py), case → evidence.jsonl
  agent/     question planner & Gemma-4 drafter (loop.py), negation-safe multi-turn counter-offers & E11 guard (negotiate.py), tiered hybrid guard (guard.py), reranker/PII (intel.py), BSA s.63/s.65B packet (packet.py), TallyPrime XML exporter (tally.py), live WhatsApp bridge (whatsapp_live.py)
  evals/     quantitative SIE suites: 80-dev & 150-heldout GST OCR (large_ocr.py, heldout_ocr.py), 50-probe LLM red-team & 3-way guardrail arena (redteam_arena.py), Indic ASR & MT polarity arena (speech_mt_arena.py), 16-dispute negotiation sim (negotiation_sim.py), Pareto arena (arena.py), Chaos fuzzing (chaos.py)
  web/       zero-dependency Case-Desk HTTP server & Trade Dispute Workbench UI (/ and /v4)
  sie/       SIE client router (VM CPU + Serverless GPU, incl. system_one()) + SHA-256 disk cache
synth/       synthetic demo case generators (watermarked docs, phone-photo degradation, TTS voice notes)
data/real/   researched, sourced: 10 commercial court decrees + raw judgment_texts/, evidence rules (E1–E13), Surat trade customs, datasets
data/cases/  synthetic demo cases C1–C5 + GSTR-2B proof + answer keys + live SIE evidence snapshots
docs/        PITCH_AND_DEMO, 10-slide deck (deck.html & Who_Owes_What_Deck.pdf), ARCHITECTURE, DECISIONS, sie_findings
scripts/     headless QA (qa_ui.py), probes/ (SIE experiments), vm/ (remote SIE server + tunnel)
```

## License

[Apache-2.0](LICENSE)
