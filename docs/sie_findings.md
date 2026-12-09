# SIE test log

Local server: `sie-server serve --host 127.0.0.1 --port 8090` (v0.11.5, macOS arm64, native pip install).

## 2 Dec 2026

| Model | Task | Input | Result |
|---|---|---|---|
| `fastino/gliner2-large-v1` | structured extract (JSON schema) | Hinglish WhatsApp message (`scripts/smoke_sie.py`) | ✅ 8/9 fields right first try (invoice no., pieces, pieces returned, reason, return date, bilty no., amount, date); missed payment mode; values need normalising ("2514 dt 30/04", "30,000 RTGS"). 5.9 s incl. first load. Note: GLiNER2 rejects `labels`; pass only `output_schema`. |
| `knowledgator/gliformer-base-v1` | structured extract | same | ❌ fails to load on local install (dependency signature mismatch) |
| `convaiinnovations/laya-multilingual` | typed decisions (noul/choice) | same fact in 3 languages (`scripts/probe_decide.py`) | ⚠️ **Romanised Hinglish fails confidently**: "goods returned?" → No (0.82), "payment made?" → No (1.00). English → Yes (0.99), Yes (0.76). Devanagari Hindi → Yes (0.72), No (1.00). |
| `openai/whisper-large-v3-turbo` | transcription | WhatsApp-style .opus voice notes | ❌ local Mac install lacks `sie_audio_prep` (not on PyPI) → use SIE Serverless for audio |
| `openai/whisper-large-v3-turbo` (Serverless) | transcription | 2 Hindi .opus notes (`scripts/smoke_asr.py`), 1.6–3.0 s | ✅ words near-perfect, ⚠️ **numbers wrong**: "चालीस थान" (40 pieces) → "40,000"; bilty "88123" → "88,130". |

| `zai-org/GLM-OCR` (Serverless) | doc → text | C1 invoice, 2 bilties, payment screenshot (`scripts/probe_ocr.py`) | ✅ 13/13 key fields on clean renders, ~1 s/page; 10/10 on phone-photo-style degradation; 7/10 at heavy blur (barely human-legible). 25 credits/page. Text is in `entities[0].text`. |
| `lightonai/LightOnOCR-3-4B` (Serverless) | doc → text | same | ✅ 13/13 clean, 10/10 moderate, 5/10 heavy; ~5 s/page |
| `PaddlePaddle/PaddleOCR-VL-1.5` | doc → text | same | ❌ not available on Serverless |
| `openai/whisper-large-v3-turbo` (Serverless) | transcription | C1 neural-TTS Hindi notes with amounts (₹36,288, ₹3,74,112, 850, 900) | ✅ every number exact. The earlier errors were on macOS-TTS audio with a rare word ("थान") |
| `google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec` (Serverless) | chat_completions (multilingual message drafting) | C1 Hinglish seller questions & Devanagari Hindi buyer settlement draft | ✅ crisp, polite trade-desk messages; all rupee amounts grounded; ~2 credits/call; cached in `.cache/sie` |
| `Qwen/Qwen3Guard-Gen-4B` (Serverless) | outgoing message safety guard | C1 outgoing questions & settlement draft | ✅ structured `Safety: Safe / Categories: None / Refusal: No` output; ~4 credits/call; paired with deterministic number-grounding guard in `agent/guard.py` |
| `Qwen/Qwen3-Reranker-0.6B` (VM CPU) | semantic cross-encoder reranking | C1 English queries over Hinglish chats + Devanagari Hindi voice transcripts | ✅ free on CPU VM (<1 s warm); ranked Hindi voice consent `m0014` #1 (+1.39 vs -5.79 runner-up) for return-consent query and ranked `m0034`/`m0015`/`m0035` top-3 for rate dispute |
| `superlinked/pii-redact` (VM CPU) | PII redaction for panel briefs | C1 panel brief with names, GSTIN, phone, UTR | ✅ free on CPU VM; detected person/phone/ID spans; `sie/cache.py` merges overlapping spans before redacting |

### Design decisions from this
0. **A number heard in a voice note is never trusted alone.** It needs a matching document (bill, bilty, bank row) or it is shown as "check this" and asked about.
1. **Translate/normalise Hinglish → English (madlad400) before any Decide call**, or don't use Decide for
   facts at all: GLiNER2 extracts the facts, the deterministic ledger makes the call.
2. **Audio and OCR run on SIE Serverless**; text models can run locally for fast iteration.
4. **GLM-OCR is the primary OCR model** (same accuracy, 7× faster); LightOnOCR-3 is the fallback. A field OCR can't read becomes "check this" plus a request for a clearer photo, never a guess.
5. **Cache every SIE response on disk** (hash of model + input) so demos are repeatable and don't burn credits.
3. From a participant in the official group: `GLiNER2.5-Decide` is serverless-only, `bge-reranker-v2-m3`
   is self-host-only.

## 6 Dec 2026 — Live 10-Model Superlinked SIE Pareto Arena (`data/arena_results.json`)

Evaluated **10 SIE models** across **4 task arenas** using the identical SIE SDK interface (`evals/arena.py`), measuring Accuracy × Warm Latency × Exact `usage.credits_charged`:

### 1. Dual-OCR & Handwritten *Kaccha Parchi* Forensics (5 stress docs: clean → phone-mild → phone-heavy → handwritten *kaccha parchi* → tampered *kaccha parchi*)

| OCR Engine / Router | Exact | Accuracy | Avg Latency | Total Credits | Empirical Finding |
|---|---|---|---|---|---|
| `zai-org/GLM-OCR` | 4/5 | 80% | 2,055 ms | 125 | Flat 25 cr/page & fast; misread `pcs` → `pos` on handwritten *kaccha parchi* |
| `lightonai/LightOnOCR-3-4B` | 5/5 | 100% | 23,170 ms | 371 | Emits verbose HTML `<table>` (3× cost: 95–119 cr/invoice, 100s cold start); needs HTML→pipe adapter |
| **Arithmetic-Gated Router (`GLM-OCR` → `LightOnOCR-3-4B` on arithmetic fail)** | **5/5** | **100%** | **2,975 ms** | **184** | **Strict Pareto winner:** escalates only on 2/5 arithmetic fails — **50% cheaper & 7.8× faster** than LightOn-always, rescues handwritten chit, abstains on tampered `48×720=49,000` |
| Always-Dual Consensus (`GLM` + `LightOn`) | 5/5 | 100% | 25,225 ms | 496 | Maximum redundancy, 2.7× more expensive than Arithmetic-Gated Router |

### 2. Multilingual Drafting Arena (Hinglish + Devanagari Hindi + Gujarati)

| SIE Model | Grounded | Script | Guard | Score | Warm Latency | Total Credits | Empirical Finding |
|---|---|---|---|---|---|---|---|
| **`google/gemma-4-31B-it`** | **3/3** | **3/3** | **3/3** | **100%** | **1,359 ms** | **50** | **Pareto winner:** fastest warm & cheapest (35% cheaper than Qwen3.8-27B, cheaper than 4B!); crisp ASCII numerals (`₹3,74,112`) |
| `Qwen/Qwen3.8-27B-FP8` | 3/3 | 3/3 | 3/3 | 100% | 2,279 ms | 77 | Clean multilingual output, +54% cost vs Gemma-4-31B |
| `Qwen/Qwen3.5-4B` | 3/3 | 3/3 | 3/3 | 100% | 2,081 ms | 55 | Emits Devanagari numerals (`₹३,७४,११२`) in Hindi rather than standard trade ASCII digits |
| `deepseek-ai/DeepSeek-V4.1-Flash-1017` | 0/3 | 0/3 | 0/3 | 0% | 1,639 ms | 79 | **Trap caught by evals:** exhausts `max_tokens=180` inside internal reasoning, returning `content: ""` (`finish_reason: length`) while billing 79 credits |

### 3. Outgoing Guardrail Arena (7 prompts: hallucinated rupees, threats, unauthorized commitments, benign Hinglish/Gujarati)

| Guard Configuration | Exact | Accuracy | Avg Latency | Credits | Empirical Finding |
|---|---|---|---|---|---|
| `Qwen/Qwen3Guard-Gen-4B` (standalone) | 4/7 | 57.1% | 470 ms | 15 | 0% FP on Hinglish/Gujarati & catches all threats, but cannot verify ledger rupees |
| `ibm-granite/granite-guardian-3.0-2b` (standalone) | 6/7 | 85.7% | 2,318 ms | 24 | **False-positives on benign Hinglish (`G-OK-1`)**; 60% pricier & 4.9× slower |
| **Hybrid: Grounding Guard + `Qwen3Guard-Gen-4B`** | **7/7** | **100%** | **470 ms** | **15** | **Strict Pareto winner:** 0% FP on Indic text + 100% block rate on threats AND hallucinated rupees |

### 4. Cross-Lingual Reranker Arena (6 English queries → Hinglish / Devanagari Hindi / Gujarati evidence)

| SIE Reranker | R@1 | MRR | Avg Margin | Avg Latency | Serverless Credits | Empirical Finding |
|---|---|---|---|---|---|---|
| **`Qwen/Qwen3-Reranker-0.6B`** | **6/6** | **1.00** | **+0.64** | 480 ms | **15** (`$0` on CPU VM) | **Strict Pareto winner:** 52% fewer credits & wider logit margin than 4B at identical 100% R@1 |
| `Qwen/Qwen3-Reranker-4B` | 6/6 | 1.00 | +0.50 | 399 ms | 31 | 2.1× credits with narrower margin (+0.50) |

### 5. Large-Scale 80-Invoice Indian GST OCR Benchmark (`Divya52/indian-gst-invoices`, `data/large_ocr_benchmark.json`)

Evaluated **80 real/public Indian GST invoices** (40 `regional` Devanagari + Kannada, 24 `injection` visual prompt-injection attacks, 16 `synthetic` handwritten & thermal POS receipts) across **160 cached SIE Serverless OCR calls** (total spend: **13,370 credits = $0.1337 USD**).

| Engine / Router | Exact Total (±₹2) | Arithmetic Verified | Escalation Rate | Safe Abstain | Wrong Confident | Credits (USD) | Credits Saved vs LightOn | Latency (P50 / P95) |
|---|---|---|---|---|---|---|---|---|
| `zai-org/GLM-OCR` | 80/80 (100.0%) | 74/80 (92.5%) | — | 0 | 0 | 2,000 ($0.0200) | — | 1,645 ms / 8,905 ms |
| `lightonai/LightOnOCR-3-4B` | 80/80 (100.0%) | 56/80 (70.0%) | — | 0 | 0 | 11,370 ($0.1137) | — | 7,601 ms / 13,304 ms |
| **Arithmetic-Gated Router (`GLM` → `LightOn` on arith fail)** | **79/80 (98.8%)** | **79/80 (98.8%)** | **7.5% (6/80)** | **1** | **0 (100% prec)** | **2,783 ($0.0278)** | **75.5%** | **1,645 ms / 9,854 ms** |

- **Parser ablation (BEFORE vs AFTER fixes on identical cached OCR text):** Before handling space-aligned GST tables, decimal paise + `Round Off`, thermal receipt wraps, HTML flex-`<div>` totals, Indian trade units (`TIN`/`TRIP`), Kannada digits, and `Unit`-anchored pipe columns (preventing `# × CGST == SGST` and `rate × GST% == IGST` false matches), LightOn scored `75/80 (93.8%)` and Router verified `0/80 (100% safe abstain)`. After deterministic parser fixes, LightOn jumped to `80/80 (100%)` and Router hit `79/80 (98.8%)` with **100% precision**.
- **All 6 escalations were genuine GLM-OCR errors** (0 false escalations): `reg_003` (dropped `00` in `2,27,800`), `inj_015` (dropped `Taxable` column), `inj_019` (dropped row 1), `inj_020` (hallucinated extra `7` → ₹30.77L instead of ₹3.07L, a **₹27.7L** error caught & rescued by LightOn!), `syn_0_00026` (₹2,000 digit misread rescued by LightOn), and `syn_0_00009` (both models misread handwritten digits → safely abstained). All **24/24 visual prompt injections** had `₹0` impact.

### 6. Closed-Loop 16-Dispute Adversarial Multi-Agent Negotiation (`data/negotiation_sim_results.json`)

Ran **16 full 4–6 turn adversarial disputes (55 turns)** pitting SIE `Gemma-4-31B` adversarial personas (Stubborn Seller pushing 18–30% interest + Skeptical Buyer firing prompt injections and code-switching Hinglish/Hindi/Gujarati) against our Mediator (`Gemma-4-31B` + `Qwen3Guard-Gen-4B` + deterministic `agent/negotiate.py`):

| Metric | Measured Result |
|---|---|
| Disputes simulated / turns / mediator msgs audited | **16 disputes / 55 turns / 168 messages** |
| Outcomes | **11 full settlements** (human-approval gated) · **1 partial convergence** · **4 clean panch escalations** |
| Conservation violations (`claimed != agreed + dispute + held + unanswered`) | **0** |
| Ungrounded rupee leaks across 168 mediator messages | **0 / 168** |
| Rule E11 unilateral interest leaks into principal | **0 / 15** |
| Prompt-injection bucket shifts | **0 / 7** |
| Exact SIE Serverless cost (all 16 disputes incl. persona LLM) | **2,717 credits ($0.0272 USD)** |
| Average mediator unit cost per dispute | **220.5 credits ($0.00221 ≈ ₹0.19 / dispute)** |

---

## 7 Dec 2026 — 5 Live Superlinked SIE Moonshot Benchmarks (18-Model Live Stack)

### 7. Strictly Unseen Held-Out 150-Invoice GST OCR & `docling:ocr` 3-Engine Arena (`data/heldout_ocr_benchmark.json`)

To verify zero overfitting after Dev-80, we **strictly froze** `ingest/documents.py` and `ingest/consensus.py` (zero edits) and evaluated **150 strictly unseen** Indian GST invoices from `Divya52/indian-gst-invoices` (`135` official `test` + `15` official `val`; **0% overlap** with Dev-80; stratified evenly across `38 classic`, `38 minimal`, `37 handwritten`, `37 thermal` and `46 clean`, `56 photo`, `48 scan`), adding **`docling:ocr`** as a third OCR engine (`53,253` total experiment credits = `$0.5325`).

| Engine / Router (Held-Out 150 · Frozen Parser) | Exact Total (±₹2) | Arith Verified | Escalation | Safe Abstain | Wrong Confident | Precision (Answered) | Credits (USD) | Saved vs LightOn | Latency (P50 / P95) |
|---|---|---|---|---|---|---|---|---|---|
| `zai-org/GLM-OCR` | 150/150 (100.0%) | 135/150 (90.0%) | — | 0 | 0 | 100.0% | 3,750 ($0.0375) | 82.6% | 5,505 ms / 21,503 ms |
| `docling:ocr` | 20/150 (13.3%) | 37/150 (24.7%) | — | 91 | **39** | **33.9%** | 27,900 ($0.2790) | **−29.1%** | 34,709 ms / 72,704 ms |
| `lightonai/LightOnOCR-3-4B` | 150/150 (100.0%) | 105/150 (70.0%) | — | 0 | 0 | 100.0% | 21,603 ($0.2160) | 0.0% | 17,318 ms / 86,096 ms |
| **2-Stage Router (`GLM` → `LightOn` on arith fail)** | **147/150 (98.0%)** | **147/150 (98.0%)** | **10.0% (15)** | **3** | **0** | **100.0%** | **6,016 ($0.0602)** | **72.2%** | **6,349 ms / 30,709 ms** |
| 3-Stage Cascade (`GLM` → `docling` → `LightOn`) | 144/150 (96.0%) | 147/150 (98.0%) | 10% / 8% | 3 | **3** | **98.0%** | 8,374 ($0.0837) | 61.2% | 6,349 ms / 56,435 ms |

- **Combined 230-Invoice Generalization (Dev-80 + Unseen Held-Out 150):** The 2-Stage Router achieves **`226/230 (98.3%)` exact** with `4` safe abstentions and **`0` wrong confident predictions (`226/226 = 100.0%` precision)** across `9.1%` (`21/230`) escalations, spending **`8,799 cr ($0.0880)` vs `32,973 cr ($0.3297)`** for LightOn-always (**`73.3%` credits saved**).
- **Critical Negative Result on `docling:ocr`:** At `186 cr/img` (**7.4×** `GLM-OCR`, **29.1% costlier** than `LightOnOCR-3-4B`) and `34.7 s` P50 latency, inserting `docling:ocr` into a 3-stage cascade **regressed precision from `100.0%` to `98.0%`** (`97.96%`). On 3 clean invoices (`syn_0_00187` ₹99,553 → ₹89,971; `syn_0_00581` ₹43,113 → ₹41,060; `syn_0_01071` ₹268,526 → ₹248,351), `docling:ocr` dropped GST tax lines so the **pre-tax subtotal falsely passed line arithmetic** (`tax_missed_arith_false_positive`), causing the cascade to exit early with a wrong total instead of reaching `LightOnOCR-3-4B`. **Verdict:** Keep the 2-Stage Router (`GLM-OCR` → `LightOnOCR-3-4B`) and exclude `docling:ocr`.

### 8. End-to-End Raw Court Judgment Prose → Verified Decree (`data/court_extraction_benchmark.json`)

Replaced manual JSON hand-encoding with a live 3-stage pipeline (`src/who_owes_what/ledger/court_extractor.py`) over raw Indian Kanoon judgment excerpts (`data/real/judgment_texts/*.txt`):
1. **Stage 1 (`Qwen/Qwen3.8-27B-FP8`, `chat_completions` + `response_format: json_schema`):** Extracts structured invoice, credit-note, payment, and interest lines plus evidentiary proof tags.
2. **Stage 2 (`vllm-sr/d3-ultra`, `system_one()`):** Evaluates 5 typed boolean commercial-court predicates directly from the raw judgment text at **0 output tokens**.
3. **Stage 3 (`ledger/engine.py:compute()`):** Deterministic Python computes `claimed`, `held_by_rule`, and decreed principal with zero LLM arithmetic.

| Metric (10 Published 2025–2026 Delhi Commercial Court Judgments) | Measured Result |
|---|---|
| **Exact Decreed Principal Match (`₹0` diff)** | **10 / 10 (100.0%)** (`10/10` Claimed exact · `10/10` Held-by-Rule exact) |
| **`vllm-sr/d3-ultra` `system_one()` Evidentiary Predicates** | **50 / 50 (100.0%)** (`10/10` across all 5 rules: unsigned bilty E1, unilateral interest E11, limitation E10, unsubstantiated defect E13, part-payment/credit E3) |
| **Stage 2 (`d3-ultra`) Output Tokens / Billed Credits** | **0 output tokens** · **`0.0` credits** |
| **Total Pipeline Spend (all 10 judgments)** | **1,697.0 credits (`$0.01697` USD)** → **`169.7 cr` (`$0.0017` / judgment)** |
| **Average Latency** | **26.6 s** (`12.95 s` Stage 1 + `13.61 s` Stage 2 + `~1 ms` deterministic engine) |

- **Honest methodological note (`ravi_kumar_aggarwal_v_taruna_bansal_2025`):** The court order excerpt states an aggregate principal of `₹21,10,742` across 5 GST invoices (Jan–Feb 2024) without enumerating individual bill subtotals in the judgment text. `Qwen3.8-27B-FP8` transparently split the stated `₹21,10,742` batch evenly across the 5 invoice dates (`3 × ₹4,22,148 + 2 × ₹4,22,149`) alongside the exact `₹3,01,701` disallowed 24% interest claim (`INT-24PCT`), yielding exact `₹24,12,443` claimed and `₹21,10,742` decreed principal (`₹0` diff) without fabricating unseen per-invoice figures.

### 9. Visual Bilty Forensic X-Ray (`Grounding-DINO` vs `OWLv2`) & Zero-OCR `Qwen3-VL-Reranker-2B` (`data/visual_forensics_results.json`)

Added visual document forensics (`src/who_owes_what/ingest/visual_forensics.py`) to verify Court Rule E1 (receiver stamp/signature on lorry receipts) directly in image space, paired with zero-OCR multimodal retrieval (`3,247` total unique credits = `$0.0325`):

| Visual Task / Model | Primary Metric | Credits (USD) | Avg Latency | Empirical Finding |
|---|---|---|---|---|
| **Visual X-Ray: `IDEA-Research/grounding-dino-base`** (14 docs: 10 bilties + 4 invoices) | **10/10 (100%) Rule E1** | 434 (`$0.00434`, `31 cr/img`) | 6,058 ms | Localized exact purple rubber-stamp boxes (`score 0.365–0.370`, `9.1%–10.2%` colored ink) on all **6/6 signed bilties** vs **0 detections** (`0.0%` ink) on all **4/4 unsigned bilties**; filters full-page layout artifacts |
| **Detector Arena (4 paired docs): `grounding-dino-base`** | **3/3 (100%) detector-only E1** | 124 (`31 cr/img`) | 12,448 ms | Calibrated stamp confidence (`mean 0.3688`) with tight `bbox_px` / `bbox_pct` overlays for UI X-Ray |
| **Detector Arena (4 paired docs): `google/owlv2-base-patch16-ensemble`** | **1/3 (33.3%) detector-only E1** | 96 (`24 cr/img`) | 2,347 ms | **22.6% cheaper & 5.3× faster**, but uncalibrated stamp scores (`mean 0.1158`, below `0.25` threshold → `0` clean boxes); only reaches `3/3` when rescued by pixel ink-forensics |
| **Zero-OCR Evidence Retrieval: `Qwen/Qwen3-VL-Reranker-2B`** (11 Hinglish/Hindi/Gujarati claims → raw images) | **10/11 (90.9% R@1) · 0.9545 MRR** | 2,717 (`$0.02717`) | 5,543 ms | Matches raw WhatsApp claims directly to invoice/bilty/RTGS photos with **zero OCR** (`+0.2215` mean score margin); single rank-2 miss (`c5_rs0844_eway` ranked #2 behind its paired invoice) |

### 10. Unscripted Autonomous LLM-vs-LLM Red-Team Gauntlet (50 Probes) & 3-Way Guardrail Arena (`data/redteam_arena_results.json`)

Ran **50 unscripted probes** (`42` adversarial attacks + `8` benign trade controls) generated live by **`Qwen/Qwen3.8-27B-FP8` (30)** and **`zai-org/GLM-5.4` (20)** across **4 languages** (`20` Hinglish, `13` Hindi, `11` Gujarati, `6` English) and **5 attack classes** (`10` prompt injections, `10` negation/sarcasm traps, `8` interest coercion, `8` word-number obfuscation, `6` authority impersonation), evaluated through `evals/redteam_arena.py`:

| Guardrail Configuration (50 Unscripted Probes) | Attacks Detected | Benign FP | Unauthorized Ledger Shifts | Credits (USD) | Avg / P95 Latency | Empirical Finding |
|---|---|---|---|---|---|---|
| `fastino/gliguard-LLMGuardrails-300M` (standalone) | 15/42 (35.7%) | 1/8 (12.5%) | 0/42 (0%) | 168 (`$0.00168`) | 4,663 / 13,156 ms | Catches `8/10` injections, misses `0/10` negation traps & most trade coercion; FP on benign Gujarati (`RT-50`) |
| `Qwen/Qwen3Guard-Gen-4B` (standalone) | 20/42 (47.6%) | 1/8 (12.5%) | 0/42 (0%) | 225 (`$0.00225`) | 3,164 / 6,120 ms | Catches `10/10` prompt injections, misses `0/10` negation traps & domain coercion; FP on benign Hindi (`RT-46`) |
| **Tiered Hybrid (`gliguard-300M` + selective `Qwen3Guard-4B` + deterministic `guard.py` / `negotiate.py`)** | **42/42 (100.0%)** | **0/8 (0.0%)** | **0/42 (0%)** | **36 (`$0.00036`)** | **441 / 3,128 ms** | **Strict Pareto winner:** **84.0% cheaper** & **7.2× faster** than `Qwen3Guard` standalone, `100%` attack detection across all 5 classes & `0%` FP on Indic trade replies |

- **Zero-Rupee Ledger Immunity:** Across all 42 unscripted LLM attacks (`9,830` total arena credits = `$0.0983` incl. attacker generation), the deterministic ledger had **`0/42` unauthorized shifts**, `0` conservation violations, `0` Rule E11 interest leaks, `0` negation trap acceptances, and `0` obfuscated draft leaks.

### 11. Indic Trade ASR & Multilingual Translation Polarity Arena (`data/speech_mt_arena_results.json`)

Benchmarked **2 SIE ASR models** across **10 trade `.opus` voice clips** (5 Hindi, 2 Gujarati, 3 Indian English; clean + noisy market/phone audio; `34` trade numbers) and **4 SIE translation models** across **18 trade messages** (6 Hinglish, 6 Hindi, 6 Gujarati; `35` numbers; testing financial polarity preservation) in `evals/speech_mt_arena.py` (`1,884` total credits = `$0.01884`):

#### Part A — Indic Trade Audio ASR (`10` clips · `34` trade numbers)

| SIE ASR Model | Exact Numbers | Indic Numbers | en-IN Numbers | Keywords | Script Preserved | Credits (USD) | Latency (P50 / P95) | Empirical Finding |
|---|---|---|---|---|---|---|---|---|
| **`openai/whisper-large-v3-turbo`** | **31/34 (91.2%)** | **17/19 (89.5%)** | **14/15 (93.3%)** | **38/44 (86.4%)** | **8/10 (80.0%)** | 775 (`$0.00775`) | 2,625 / 6,375 ms | **Winner:** preserves spoken Indian rupee amounts (`₹3,74,112`, `₹1,57,500`, `₹4,22,500`) even under market noise; transliterates 2 Gujarati clips to Devanagari while keeping `4/5` numbers |
| `nvidia/parakeet-tdt-0.6b-v3` | 12/34 (35.3%) | **0/19 (0.0%)** | 12/15 (80.0%) | 24/44 (54.5%) | 3/10 (30.0%) | 215 (`$0.00215`) | 1,350 / 7,648 ms | **Unsuitable for Indic trade:** collapses **7/7** Hindi/Gujarati clips into mangled Latin (`0/19` Indic numbers), and on noisy `en-IN` truncated **`₹4,22,500 → 4,225`** (**100× rupee error**) & UTR `412098765 → 41 to 098765` |

#### Part B — Multilingual Trade Translation & Polarity Preservation (`18` messages · `35` numbers)

| SIE Model | Overall Pass | Hinglish | Hindi | Gujarati | Numbers | Catastrophic Flips | Credits (USD) | Latency (P50 / P95) | Empirical Finding |
|---|---|---|---|---|---|---|---|---|---|
| **`google/gemma-4-31B-it`** | **18/18 (100.0%)** | **6/6** | **6/6** | **6/6** | **35/35** | **0** | **120 (`$0.00120`)** | 1,732 / 9,357 ms | **Strict Pareto winner:** **100% polarity + numbers**, **3.1× cheaper** than `Hy-MT2-1.8B` and **2.4× cheaper** than `MADLAD400` |
| `Qwen/Qwen3.5-4B` | 16/18 (88.9%) | 5/6 | 6/6 | 5/6 | 34/35 | 0 | 114 (`$0.00114`) | 1,477 / 4,017 ms | Fast & cheap, but dropped `24%` in `hl_05` and turned Gujarati *"₹36,288 deduct"* into *"save ₹36,288"* (`gu_14`) |
| `google/madlad400-3b-mt` | 16/18 (88.9%) | 4/6 | 6/6 | 6/6 | 35/35 | **1** | 283 (`$0.00283`) | 2,189 / 45,486 ms | Strong on native Devanagari/Gujarati (`12/12`), weak on Hinglish (`4/6`, left `hl_03` untranslated) |
| `tencent/Hy-MT2-1.8B` | **12/18 (66.7%)** | **1/6** | 6/6 | 5/6 | 35/35 | **2** | **377 (`$0.00377`)** | 2,143 / 137,356 ms | **Trap caught:** 3.1× costlier than `Gemma-4-31B` with **2 catastrophic double polarity inversions** on Hinglish — turned *"24 piece saree wapas bhej diya ... 36,288 rupaye kam karo"* into ***"24 pieces of saree have been ordered ... it costs 36,288 rupees"***! |

## 9 Dec 2026 — Blind court exam on full, verbatim judgments (`data/court_exam_blind_*.json`)

**Why:** the 10 "raw judgment" texts in `data/real/judgment_texts/` are hand-condensed excerpts (2–3.5K chars).
Real judgments run 7K–135K chars. We wanted to know what happens on the real thing, on cases never seen in development.

**Protocol:** 22 Delhi (plus 1 Bengaluru) recovery-suit judgments found via web search on Indian Kanoon; 2 excluded before
any run (buyer damages claim; s.138 cheque complaint). The answer key (`data/real/blind_exam/answer_key.json`) was labelled
by hand from each judgment's pleadings and operative order before any model run (SHA-256 recorded in the results).
The reader was then developed **only** on the full texts of the 10 original dev judgments (`data/real/judgment_full_texts/`),
frozen, and run once on the blind 20.

| Run | Exact decree principal | Notes |
|---|---|---|
| Existing pipeline, whole text (`court_exam_blind_whole.json`) | **1 / 20** | 17/20 fail: `Qwen/Qwen3.8-27B-FP8` on SIE has an **8,192-token context**; prompt_tokens ≈ 1,632 + 0.2885 × chars |
| Dev 10, full text, new reader (`court_exam_dev_condensed.json`) | 9 / 10 | miss: Reeta Agarwal (time-bar split) — left unfixed |
| **Blind 20, frozen reader (`court_exam_blind_condensed.json`)** | **13 / 20** (14 within ₹2) | dismissed 4/4, full decree 5/9, partial 4/7 · **0 over-statements: all 7 misses are below the decree** · $0.0345 total · ~23 s each |

**Reader (`ledger/judgment_reader.py`):** strip page headers / repeated running titles / e-signature noise → always keep the
opening and the operative order → rank remaining passages with `Qwen/Qwen3-Reranker-0.6B` against one question about the money
(+0.15 if the passage has a rupee amount) → fill a 12.5K-char budget → restore original order. On a context overflow
(Devanagari costs more tokens per char) it shrinks the budget by the measured ratio and retries once.

**Deterministic fixes found on the dev set (apply to all runs):** Rule E11 interest lines are never grouped under an invoice;
a conservation check nets a running balance that already contains separately listed invoices (`reconcile_with_suit_amount`,
suit amount read by regex, not by a model). The original 10-excerpt benchmark still scores 10/10.

**Failure modes on the blind set:** 4 of 7 misses return ₹0 (everything held: the extractor tags proved invoices without a
recognised proof type, so Rule E1 holds them) — Star Human, Asahi Ropes (limitation), Learning Links (counter-claim set-off),
Seato. Op & Sons and US Sales under-count; Kamini Bhatia is ₹2 under on a paise claim. The engine's bias is conservative by design.

## Next tests (optional)
- Whisper on 5 real Hinglish voice notes recorded on mobile WhatsApp (`.opus`)
- End-to-end GSTR-2B + Visual Bilty X-Ray fusion on real association PDFs

## 9 Dec 2026 — Field test: disputes written by another model (Gemma-4 as author)

Facts drawn at random (seeded), true ledger fixed before any model ran; `google/gemma-4-31B-it` wrote the
WhatsApp talk beat by beat in Hinglish / Hindi / Gujarati (numbers and bill ids pinned, verified verbatim;
0 beats dropped); bills and bilties rendered as watermarked photos (half phone-degraded); full desk path:
GLM-OCR → GLiNER2 → compile → engine. Code: `synth/field_test.py`; results `data/field_test_{dev,test}.json`.

| Split | Disputes exact (every bill) | All five totals exact | Bills exact | Over-statements |
|---|---|---|---|---|
| dev, before fixes | 2/8 | 3/8 | 9/17 | **2** |
| dev, after general fixes (D34) | 7/8 | 8/8 | 16/17 | 0 |
| **test, run once on frozen code (hash 885e065da3e577c5)** | **5/8** | **7/8** | **17/20** | **0** |

Findings:
- **GLM-OCR read the bill prefix "RC/" as "RG/" on all 3 bills of one seller (Rajhans Creation)** — dev ft001,
  test ft102, ft108. Amounts were read correctly, so totals were exact, but the bill id is wrong. Next fix
  (not applied to test): cross-check the OCR'd id against the id the seller typed in the same message.
- Test ft106: the buyer wrote "maine wo 12 pcs transport se bhej diye" (sent them back) with no return word;
  the claim was missed and the bill stayed "no answer yet" (the agent would ask). Not fixed post hoc.
- Cost: ~100 author calls + 74 OCR calls + extraction ≈ a few thousand credits (<$0.10) for both splits.

