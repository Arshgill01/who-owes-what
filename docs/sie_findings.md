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

### Design decisions from this
0. **A number heard in a voice note is never trusted alone.** It needs a matching document (bill, bilty, bank row) or it is shown as "check this" and asked about.
1. **Translate/normalise Hinglish → English (madlad400) before any Decide call**, or don't use Decide for
   facts at all: GLiNER2 extracts the facts, the deterministic ledger makes the call.
2. **Audio and OCR run on SIE Serverless**; text models can run locally for fast iteration.
3. From a participant in the official group: `GLiNER2.5-Decide` is serverless-only, `bge-reranker-v2-m3`
   is self-host-only.

## Next tests (need SIE Serverless key)
- Whisper on 5 real Hinglish voice notes recorded by the team (WhatsApp .opus)
- LightOnOCR / GLM-OCR on `Divya52/indian-gst-invoices` scans (have JSON answer keys) + photos of handwritten chits
- madlad400 Hinglish → English, then re-run the Decide probe
