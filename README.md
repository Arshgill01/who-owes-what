# Who Owes What

<p align="left">
  <a href="https://youtu.be/z2mxQFJi-6c"><img src="https://img.shields.io/badge/Demo_Video-5:29_Full_Walkthrough-E5484D?style=flat-square&logo=youtube&logoColor=white" alt="Full Walkthrough Video"></a>
  <a href="https://arshgill01.github.io/who-owes-what/"><img src="https://img.shields.io/badge/Pitch_Deck-10_Slides_Live-F59E0B?style=flat-square&logo=googlechrome&logoColor=white" alt="Pitch Deck"></a>
  <a href="#superlinked-sie-integration-18-models-benchmarked"><img src="https://img.shields.io/badge/Superlinked_SIE-18_Models_Benchmarked-10B981?style=flat-square" alt="Superlinked SIE"></a>
  <a href="#all-10-real-delhi-commercial-court-decrees-20252026"><img src="https://img.shields.io/badge/Delhi_Court_Decrees-10%2F10_₹0_Diff-10B981?style=flat-square" alt="10/10 Court Decrees"></a>
  <a href="#verified-benchmarks"><img src="https://img.shields.io/badge/GST_OCR_Precision-100%25_(226%2F226)-3B82F6?style=flat-square" alt="100% OCR Precision"></a>
  <a href="tests/"><img src="https://img.shields.io/badge/Pytest-198_Passing-10B981?style=flat-square" alt="198 Tests Passing"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-6B7280?style=flat-square" alt="Apache-2.0"></a>
</p>

- **Workflow:** A trade association's case desk (e.g. Surat's textile associations, which handle 10–15 payment complaints a day and settle ~1 in 3) prepares each seller-vs-buyer dispute by hand — reading both sides' WhatsApp chats, voice notes, bills, and bilties to establish what is actually owed.
- **Input:** Both sides' WhatsApp exports (Hinglish, Hindi, Gujarati), voice notes (`.opus` & live browser mic), photos and multi-page **PDFs** of GST bills, challans, and bilties, **GST Portal GSTR-2B JSON**, and bank/UPI CSV statements.
- **Action:** Gives the association **one WhatsApp number**. A trader forwards the chat export; the agent reads it (voice notes, bill and bilty photos, bank rows) and sends back a one-page **hisaab card** in their language: `agreed by both` / `in dispute` / `held by a rule` / `no answer yet`, every rupee citing its source. It then invites the other side, merges their account, and **follows up with each person one question at a time** (reminders; numbers heard in voice notes read back for confirmation) until nothing is in dispute. The final account goes out only after a case officer approves it. Try it at `/desk`.
- **Proof:** No model output enters the arithmetic ([ledger/engine.py](src/who_owes_what/ledger/engine.py) is plain Python). **Real court judgments it had never seen:** on 20 full judgments (answer key labelled before any run) it reaches the judge's decree to the rupee in **13/20**, and all 7 misses come in *below* the decree, never above ([results](data/court_exam_blind_condensed.json)). **Disputes written by someone else:** on 8 held-out disputes whose WhatsApp talk was written by another model in Hinglish/Hindi/Gujarati, all five totals are exact in **7/8**, 17/20 bills exact, **0 over-statements** ([results](data/field_test_test.json)). Also 0/42 attack messages moved a rupee.

> Superlinked has permission to republish this project as an example.

**Quick Links:** [▶ Watch 5:29 Full Walkthrough](https://youtu.be/z2mxQFJi-6c) · [2:01 Teaser](https://youtu.be/vMNA1mwclCs) · [Interactive Pitch Deck](https://arshgill01.github.io/who-owes-what/) · [10-Slide Deck (PDF)](https://arshgill01.github.io/who-owes-what/Who_Owes_What_Deck.pdf) · [SIE Findings (§1–§11)](docs/sie_findings.md) · [Commercial Court Rules (E1–E13)](data/real/evidence_rules.md) · [Architecture](docs/ARCHITECTURE.md)

---

## Live Association Desk (`/desk`) & Dispute Workbench (`/`)

![Who Owes What — Association WhatsApp Desk (two-sided hisaab card, seller in Hinglish, buyer in Hindi)](docs/deck_assets/desk_twosided.jpg)
*Live run on `/desk`: Seller forwards a WhatsApp chat export (`.zip` with voice notes, bills & bank CSV); the agent sends a one-page **hisaab card** in each side's language, narrows the gap from `₹42,588 → ₹6,300 → ₹0` via one-question-at-a-time follow-up, and holds the final account for officer approval.*

| Follow-Up to `₹0` & Human Approval (`/desk`) | Messy Reference & Bank Confidence + Explicit `No match` (`C4`) |
|---|---|
| ![Follow-up reaching zero and officer approval](docs/deck_assets/desk_approval.jpg) | ![C4 Messy Match Confidence](docs/screenshots/workbench_c4_messy_match.png) |

---

## At-a-Glance Results

| Metric | Verified Result | Source |
|---|---|---|
| **Blind Court Exam · 20 Full Unseen Judgments** | **13 / 20 exact to the rupee** · **0 above the court** (all 7 misses below decree; baseline without reader: `1/20`) | [court_exam_blind_condensed.json](data/court_exam_blind_condensed.json) |
| **Held-Out Field Test · 8 Model-Written Disputes** | **7 / 8 all five totals exact** · **17 / 20 bills exact** · **0 over-statements** (Hinglish, Hindi, Gujarati) | [field_test_test.json](data/field_test_test.json) |
| **Curated Court Excerpts → Verified Decree** | **10 / 10 (`₹0` diff)** · **50 / 50 `d3-ultra` predicates (`0` out tok)** | [court_extraction_benchmark.json](data/court_extraction_benchmark.json) |
| **Indian GST Invoice OCR (Dev-80 + Unseen-150)** | **226 / 230 (`98.3%`)** · **100.0% precision (`226/226`, `0` wrong)** | [heldout_ocr_benchmark.json](data/heldout_ocr_benchmark.json) |
| **Visual Bilty X-Ray & Zero-OCR VL Reranker** | **10 / 10 Rule E1 stamps** · **90.9% R@1 (`0.955` MRR)** | [visual_forensics_results.json](data/visual_forensics_results.json) |
| **Unscripted LLM Red-Team & Guardrail Arena** | **0 / 42 ledger shifts** · **42 / 42 (`0%` FP) at `-84%` credits** | [redteam_arena_results.json](data/redteam_arena_results.json) |
| **Unit Economics** | **under ₹1 per dispute in model calls** (≈600 SIE credits for C1: bill photos, voice notes, follow-up; the follow-up alone is $0.0022 ≈ ₹0.19) · **0 / 168 ungrounded ₹** | [negotiation_sim_results.json](data/negotiation_sim_results.json) |
| **Offline Deterministic Verification** | **197 / 197 pytest passing** · **500 / 500 Chaos invariants** | [tests/](tests/) · [chaos_results.json](data/chaos_results.json) |

---

## System Architecture

```mermaid
flowchart LR
    subgraph IN["1. Multimodal Ingest · Superlinked SIE"]
        A1["Bills & PDFs<br/>GLM-OCR → LightOnOCR-3"]
        A2["Bilty Scans<br/>grounding-dino-base + Qwen3-VL"]
        A3["Voice & Mic<br/>whisper-large-v3-turbo"]
        A4["WhatsApp & Court Prose<br/>gliner2 · Qwen3.8 · d3-ultra"]
        A5["Deterministic Feeds<br/>GSTR-2B JSON · Bank CSV"]
    end

    subgraph CORE["2. Deterministic Ledger · Plain Python (0% LLM Math)"]
        B1["Arithmetic Parser<br/>qty × rate + GST == total"]
        B2["Messy Ref & Bank Matcher<br/>Exact · Confirm · No match"]
        B3["Court Rules E1–E13<br/>Conservation Invariant"]
    end

    subgraph ACT["3. Guarded Mediation · Human Sign-Off · Exports"]
        C1["Gemma-4-31B Drafts<br/>Hinglish · Hindi · Gujarati"]
        C2["Tiered Guardrail<br/>gliguard-300M + Qwen3Guard + Py"]
        C3["Human Officer Sign-Off<br/>TallyPrime XML · BSA s.63(4)"]
    end

    A1 & A2 & A3 & A4 & A5 --> B1 --> B2 --> B3
    B3 --> C1 --> C2 --> C3
    C2 -. "Blocked / Ungrounded ₹" .-> C1
```

> [!IMPORTANT]
> **Strict Workflow vs. Agentic Boundary**
> 1. **Repeatable accounting & legal rules** (WhatsApp parsing, invoice table arithmetic, GSTR-2B anti-spoofing, court delivery holds E1–E13, bank matching) run in **deterministic Python + specialized CPU-VM SLMs** — zero tokens burned on predictable math and **100% immune to WhatsApp prompt injection**.
> 2. **Perception, vision & safety edges** route through **task-specific Superlinked SIE Serverless models**, SHA-256 disk-cached in [sie/cache.py](src/who_owes_what/sie/cache.py) with strict `WHO_OWES_WHAT_DEMO_MODE=1` cache-only gating.
> 3. **Agentic negotiation** (`Gemma-4-31B` → tiered hybrid guard → negation-safe recompute → mandatory human approval) triggers **only** on genuinely disputed or ambiguous items.

---

## Superlinked SIE Integration (18 Models Benchmarked)

All inference runs **100% on Superlinked SIE** (zero third-party LLM API keys) via [sie/client.py](src/who_owes_what/sie/client.py) and [sie/cache.py](src/who_owes_what/sie/cache.py). **12 models** power production/forensics pipelines; **6 additional models** were head-to-head benchmarked and empirically rejected.

### Production SIE Stack

| Capability | Active SIE Model(s) | SDK Method | Where Used in Code | Runtime |
|---|---|---|---|---|
| **Invoice & PDF OCR Router** | `zai-org/GLM-OCR` → `lightonai/LightOnOCR-3-4B` *(arith fallback)* | `extract` | [ingest/consensus.py](src/who_owes_what/ingest/consensus.py), [ingest/pdf.py](src/who_owes_what/ingest/pdf.py), [evals/heldout_ocr.py](src/who_owes_what/evals/heldout_ocr.py) | SIE Serverless |
| **Visual Bilty Stamp X-Ray** | `IDEA-Research/grounding-dino-base` | `extract` | [ingest/visual_forensics.py](src/who_owes_what/ingest/visual_forensics.py), [web/server.py](src/who_owes_what/web/server.py) | SIE Serverless |
| **Zero-OCR Image Reranking** | `Qwen/Qwen3-VL-Reranker-2B` | `score` | [ingest/visual_forensics.py](src/who_owes_what/ingest/visual_forensics.py) | SIE Serverless |
| **Voice Note & Live Mic ASR** | `openai/whisper-large-v3-turbo` | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py), [web/server.py](src/who_owes_what/web/server.py) (`/api/transcribe`, `/voice-reply`) | SIE Serverless |
| **Raw Judgment → Ledger JSON** | `Qwen/Qwen3.8-27B-FP8` (`json_schema` grammar) | `chat_completions` | [ledger/court_extractor.py](src/who_owes_what/ledger/court_extractor.py), [web/server.py](src/who_owes_what/web/server.py) (`/api/court-audit`) | SIE Serverless |
| **Zero-Token Legal Predicates** | `vllm-sr/d3-ultra` *(50/50 predicates @ `0` output tokens)* | `system_one` | [ledger/court_extractor.py](src/who_owes_what/ledger/court_extractor.py) | SIE Serverless |
| **Structured Chat Extraction** | `fastino/gliner2-large-v1` | `extract` | [ingest/pipeline.py](src/who_owes_what/ingest/pipeline.py) | SIE CPU VM / Serverless |
| **Evidence & Court Precedents** | `Qwen/Qwen3-Reranker-0.6B` | `score` | [agent/intel.py](src/who_owes_what/agent/intel.py), [ledger/precedents.py](src/who_owes_what/ledger/precedents.py) | SIE CPU VM / Serverless |
| **Panel Brief PII Redaction** | `superlinked/pii-redact` | `extract` | [agent/intel.py](src/who_owes_what/agent/intel.py), [agent/packet.py](src/who_owes_what/agent/packet.py) | SIE CPU VM / Serverless |
| **Multilingual Drafting & MT** | `google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec` | `chat_completions` | [agent/loop.py](src/who_owes_what/agent/loop.py), [evals/negotiation_sim.py](src/who_owes_what/evals/negotiation_sim.py) | SIE Serverless |
| **Tiered Hybrid Safety Guard** | `fastino/gliguard-LLMGuardrails-300M` + `Qwen/Qwen3Guard-Gen-4B` | `extract` / `chat_completions` | [agent/guard.py](src/who_owes_what/agent/guard.py), [evals/redteam_arena.py](src/who_owes_what/evals/redteam_arena.py) | SIE Serverless |

### 5 Silent Model Traps Caught by Live SIE Arenas

Every model choice is backed by head-to-head SIE Serverless measurements (full logs in [docs/sie_findings.md](docs/sie_findings.md)):

| SIE Arena | Empirical Pareto Winner | Rejected Alternative & Exact Failure Caught |
|---|---|---|
| **3-Engine GST OCR** *(150 Unseen Bills)* | **`GLM-OCR → LightOnOCR-3-4B`** (`147/150`, `100%` prec, `72.2%` cr saved) | `docling:ocr` (`186 cr/img` = **7.4×** GLM-OCR, `34.7s` P50) regressed precision to `98.0%` via **3 pre-tax subtotal false positives** |
| **Multilingual Drafting** *(Hinglish/HI/GU)* | **`google/gemma-4-31B-it`** (`3/3`, `50 cr`, `1.36s` warm) | `DeepSeek-V4.1-Flash` scored **0/3** — internal reasoning exhausted `max_tokens`, returning `""` while billing `79 cr` |
| **Indic Trade Audio ASR** *(10 clips, 34 nums)* | **`whisper-large-v3-turbo`** (`31/34 = 91.2%`, `17/19` Indic) | `nvidia/parakeet-tdt-0.6b-v3` collapsed **0/19 Indic numbers** to phonetic Latin & truncated noisy en-IN `₹4,22,500 → 4,225` (**100× error**) |
| **Trade Translation Polarity** *(18 msgs)* | **`google/gemma-4-31B-it`** (`18/18`, `0` flips, `120 cr`) | `tencent/Hy-MT2-1.8B` (`377 cr` = **3.1×** cost) failed **1/6 Hinglish** with **2 double polarity inversions** (*returned/deduct → ordered/costs*) |
| **Safety Guardrails** *(50 Unscripted Probes)* | **Tiered Hybrid (`gliguard-300M + Qwen3Guard + Py`)** (`42/42`, `0/8` FP, `36 cr`, **`-84%`**) | `granite-guardian-3.0-2b`, `gliguard-300M` (`35.7%`), and `Qwen3Guard-4B` (`47.6%`) false-positived Indic trade replies and missed negation traps |

*(Also benchmarked: `grounding-dino-base` `10/10` calibrated Rule E1 vs `owlv2` `22.6%` cheaper / `5.3×` faster but uncalibrated `0.116`; `Qwen3-Reranker-0.6B` `6/6` at `-52%` credits & wider margin vs `4B`; `vllm-sr/d3-ultra` `50/50` vs `laya-multilingual` failing Romanised Hinglish.)*

---

## Verified Benchmarks

| Benchmark | Measured Result | Key Finding | Artifact |
|---|---|---|---|
| **Raw Court Prose → Decree** | **10/10 (`₹0` diff)** · **50/50 `d3-ultra`** | End-to-end `Qwen3.8` (`json_schema`) + `d3-ultra` (`system_one()` @ 0 out tok) → `engine.compute()` at **$0.0017/judgment** | [court_extraction_benchmark.json](data/court_extraction_benchmark.json) |
| **230-Bill GST OCR** *(Dev-80 + Unseen-150)* | **226/230 (`98.3%`)** · **100% prec** | Frozen parser, **0% dev/test overlap**: Dev `79/80` (`75.5%` saved, ₹27.7L error rescued, `24/24` visual injections ₹0) + Unseen `147/150` (`72.2%` saved, `0` wrong) | [large_ocr_benchmark.json](data/large_ocr_benchmark.json) · [heldout_ocr_benchmark.json](data/heldout_ocr_benchmark.json) |
| **Visual Bilty X-Ray & VL Reranker** | **10/10 Rule E1** · **10/11 R@1** | `6/6` signed bilties localized purple stamp (`0.37`) vs `0` on `4/4` unsigned; `Qwen3-VL-Reranker-2B` hit `0.9545` MRR with zero OCR | [visual_forensics_results.json](data/visual_forensics_results.json) |
| **50-Probe LLM-vs-LLM Red-Team** | **0/42 shifts** · **42/42 Tiered Guard** | Unscripted `Qwen3.8-27B` & `GLM-5.4` attackers across 4 langs & 5 classes; **0/8** benign FP, `441 ms` avg, `36 cr` (**84% cheaper**) | [redteam_arena_results.json](data/redteam_arena_results.json) |
| **Indic ASR & MT Polarity Arena** | **Whisper `91.2%`** · **Gemma-4 `100%`** | `34` spoken numbers + `18` multilingual polarity traps across Hinglish, Devanagari Hindi & Gujarati | [speech_mt_arena_results.json](data/speech_mt_arena_results.json) |
| **16-Dispute Sim & Chaos Fuzz** | **12/16 converged** · **500/500 Chaos** | 55 live turns (`0/168` ungrounded ₹, `0/15` E11 leaks) at **$0.0022 (₹0.19)/dispute**; 100 random Chaos cases in `43 ms` | [negotiation_sim_results.json](data/negotiation_sim_results.json) · [chaos_results.json](data/chaos_results.json) |

<details id="all-10-real-delhi-commercial-court-decrees-20252026">
<summary><strong>All 10 Real Delhi Commercial Court Decrees (2025–2026) — 10/10 Exact (₹0 Diff) Both Offline & From Raw Prose</strong></summary>

| Published Judgment (Indian Kanoon) | Claimed | Decreed Principal | Held by Rule | Offline Diff | Raw Prose (`Qwen3.8` + `d3-ultra`) |
|---|---:|---:|---:|---:|---:|
| [H.N.H. Escorts Garments v. Half Shadow Films](https://indiankanoon.org/doc/65808375/) | ₹32,40,000 | ₹0 | ₹32,40,000 | `₹0` | `₹0` · `5/5` |
| [Rani Sarees Pvt Ltd v. Prem Kumar](https://indiankanoon.org/doc/163267754/) | ₹4,48,871 | ₹2,82,191 | ₹1,66,680 | `₹0` | `₹0` · `5/5` |
| [Ravi Kumar Aggarwal v. Taruna Bansal](https://indiankanoon.org/doc/15734334/) | ₹24,12,443 | ₹21,10,742 | ₹3,01,701 | `₹0` | `₹0` · `5/5` |
| [Reeta Agarwal v. Jatinder Gupta](https://indiankanoon.org/doc/184185757/) | ₹4,14,889 | ₹1,18,559 | ₹2,96,330 | `₹0` | `₹0` · `5/5` |
| [Samunder Saree Centre v. M/s Jannat](https://indiankanoon.org/doc/86671684/) | ₹4,84,752 | ₹3,98,238 | ₹86,514 | `₹0` | `₹0` · `5/5` |
| [Sanjeela Fashions Pvt Ltd v. Taruna Bansal](https://indiankanoon.org/doc/83279807/) | ₹15,57,406 | ₹0 | ₹15,57,406 | `₹0` | `₹0` · `5/5` |
| [Shiv Kumar Gandhi v. Pranay Jain](https://indiankanoon.org/doc/62268061/) | ₹2,81,075 | ₹1,84,613 | ₹96,462 | `₹0` | `₹0` · `5/5` |
| [Shobhit Bhushan v. Mohd. Qamar Ansari](https://indiankanoon.org/doc/53379249/) | ₹9,17,466 | ₹7,37,649 | ₹1,79,817 | `₹0` | `₹0` · `5/5` |
| [Suresh Apparels v. Anurag Jain](https://indiankanoon.org/doc/174255156/) | ₹4,06,454 | ₹3,62,905 | ₹43,549 | `₹0` | `₹0` · `5/5` |
| [Vijay Kumar v. City Style Mart Pvt Ltd](https://indiankanoon.org/doc/105689181/) | ₹10,03,518 | ₹10,03,518 | ₹0 | `₹0` | `₹0` · `5/5` |

</details>

<details>
<summary><strong>Track 1 Interactive Demo Cases (C1–C5) Included in the Workbench</strong></summary>

| Case | Scenario & Languages | Key Capabilities Demonstrated |
|---|---|---|
| **C1 · `Seasonal Return`** | Surat wholesaler vs Lucknow buyer (Hinglish + Hindi voice `.opus`, scans, bank CSV) | Visual Bilty X-Ray (`rubber stamp · 0.37`), Whisper `m0014` voice contradiction, `Qwen3-Reranker-0.6B` precedents, live `Qwen3.8` red-team attack (`₹0` shift), return settlement (`₹42,588 → ₹6,300`), TallyPrime XML & BSA s.63(4) packet |
| **C2 · `Unsigned Bilties`** | Textile dispute modeled on *Rani Sarees (2025)* (Hinglish + Hindi) | `₹1,57,500` held under Rule E1 (`Visual Rule E1 · 0 Buyer Stamps`), 1-click **GSTR-2B JSON (Rule E4)** live release (`₹94,500`), anti-spoofing blocks seller uploads & mismatched GSTINs |
| **C3 · `Silent Buyer`** | Surat-to-Ahmedabad patola dispute (Gujarati + voice `.opus`) | Native Gujarati question drafting (`Gemma-4-31B`), negation-safe Gujarati refusal guard (`"ના, આ બિલ મંજૂર નથી"`), zero-LLM rupee grounding |
| **C4 · `Messy Payment`** | Alias-firm RTGS + distractor UPI (Hinglish + bank CSV) | Messy Match Confidence: `95%` goods match, `78% · Confirm` alias (`Sharma Enterprises`), explicit coral **`No match`** on ₹6,000 distractor, `Qwen3-VL-Reranker-2B` (`0.71`), Association Memory alias recall |
| **C5 · `Broker Default`** | >6-month unpaid multi-lot default (Hinglish + e-way bill) | Clean deterministic escalation straight to SMA Panch Panel (never auto-settles high-risk defaults), PII-redacted panel brief via `superlinked/pii-redact` |

</details>

---

## Closest Existing Products & What They Miss

| Capability | TallyPrime / Khatabook / Vyapar | Association Portals / ODR (FOSTTA, Sama) | **Who Owes What** |
|---|---|---|---|
| **Ledger Model** | Single-sided bookkeeping (manual entry) | Ticket & hearing scheduler (manual clerk review) | **Two-sided audited reconciliation** (`claimed / agreed / dispute / held / unanswered`) |
| **Messy Multimodal Intake** | None (manual invoices only) | File attachments read by humans | **WhatsApp (HI/EN/GU), `.opus` & live mic, blurry bills/PDFs, GSTR-2B JSON, bank CSV** |
| **Visual Delivery Proof** | None | Human eyeballs scans | **`grounding-dino-base` stamp X-Ray + `Qwen3-VL` zero-OCR matching (Rule E1)** |
| **Ambiguity & Legal Rules** | Assumes clean accounting | Manual legal research | **Explicit `No match` on distractors, Rules E1–E13, live court precedents** |
| **Output & Compliance** | Native vouchers | Hearing PDFs | **Human-approved TallyPrime XML (s.34 CGST split) + BSA 2023 s.63(4) SHA-256 packet** |

---

## Quick Start

### 1. Run the Trade Dispute Workbench & Offline Test Suite

```bash
uv sync
uv run pytest                                            # 197 offline tests (0 live SIE calls, incl. 10/10 real court decrees)
uv run python -m who_owes_what.web.server --port 8000    # open http://127.0.0.1:8000/desk (WhatsApp Desk), / (Workbench), or /docket
```

### 2. Public Demo Mode & Deployment

```bash
WHO_OWES_WHAT_DEMO_MODE=1 uv run python -m who_owes_what.web.server --port 8000   # rate-limited, cache-only, 403 on uncached binary/audio
python3 scripts/qa_ui.py                                                          # headless Chromium QA suite (0 console/network errors)
```
Container & cloud manifests included: [Dockerfile](Dockerfile) · [render.yaml](render.yaml) · [fly.toml](fly.toml)

### 3. Reproduce Every SIE Benchmark *(Fresh-Clone Safe)*

All benchmark CLIs fall back cleanly to their committed JSON results if `SIE_API_KEY` or `data/downloads/` is absent:

```bash
uv run python -m who_owes_what.evals.chaos               # 100-dispute Chaos Ledger invariant fuzzing (500 checks, ~43 ms, offline)
uv run python -m who_owes_what.ledger.court_extractor    # 10/10 raw Indian Kanoon prose → verified decree (Qwen3.8 + d3-ultra)
uv run python -m who_owes_what.ingest.visual_forensics   # Visual bilty stamp X-Ray (Grounding-DINO vs OWLv2) + Qwen3-VL reranker
uv run python -m who_owes_what.evals.heldout_ocr         # 150 strictly unseen GST invoices: GLM-OCR vs LightOn3 vs docling:ocr
uv run python -m who_owes_what.evals.redteam_arena       # 50 unscripted LLM attacks & 3-way guardrail arena
uv run python -m who_owes_what.evals.speech_mt_arena     # Indic ASR (Whisper vs Parakeet) & 4-model MT polarity arena
```

---

## Repository Layout

```text
src/who_owes_what/
├── ledger/   engine.py (deterministic hisaab & rules E1–E13), match.py, compile.py,
│             precedents.py (court reranking & association memory), court_extractor.py (Qwen3.8 + d3-ultra),
│             judgment_reader.py (long verbatim judgment reader for the 20-case blind exam)
├── ingest/   whatsapp.py, documents.py (arithmetic-aligned table parser), consensus.py (Dual-OCR router),
│             visual_forensics.py (Grounding-DINO + Qwen3-VL), pdf.py, gstr2b.py, pipeline.py
├── agent/    intake.py & card.py (WhatsApp desk intake & hisaab card PNG), followup.py & voice.py (multi-turn follow-up),
│             docket.py (weekly triage), loop.py (Gemma-4 drafting), negotiate.py (negation-safe counter-offers & E11 guard),
│             guard.py (tiered hybrid guard), intel.py (rerank & PII), tally.py, packet.py, whatsapp_live.py
├── evals/    blind_court_exam.py, large_ocr.py, heldout_ocr.py, redteam_arena.py, speech_mt_arena.py,
│             negotiation_sim.py, arena.py, chaos.py
├── web/      server.py (zero-dependency HTTP server) & static/ (desk.html, v8_workbench.html, docket.html, followup.html)
└── sie/      client.py (CPU VM + Serverless router) & cache.py (SHA-256 disk cache + demo gate)

data/
├── real/     10 verified Delhi Commercial Court decrees + blind_exam/ (20 unseen full judgments), evidence_rules.md, trade_customs.md
├── cases/    Track 1 demo cases C1–C5 + field_test/ (8 held-out Gemma-4 disputes) + GSTR-2B proof + answer keys
└── *.json    committed empirical benchmark outputs (all quantitative suites, incl. blind exam & field test)

docs/         index.html & deck.html (GitHub Pages), Who_Owes_What_Deck.pdf, sie_findings.md, PITCH_AND_DEMO.md, ARCHITECTURE.md, DECISIONS.md
tests/        197 deterministic offline tests (incl. test_real_cases.py, test_intake.py, test_followup.py, test_judgment_reader.py, test_field_fixes.py)
```

---

## License

[Apache-2.0](LICENSE)
