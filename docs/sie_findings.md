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

## Next tests (need SIE Serverless key)
- Whisper on 5 real Hinglish voice notes recorded by the team (WhatsApp .opus)
- LightOnOCR / GLM-OCR on `Divya52/indian-gst-invoices` scans (have JSON answer keys) + photos of handwritten chits
- madlad400 Hinglish → English, then re-run the Decide probe
