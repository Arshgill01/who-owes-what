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

## Next tests (optional)
- Whisper on 5 real Hinglish voice notes recorded on mobile WhatsApp (`.opus`)
- madlad400 Hinglish → English, then re-run the Decide probe

