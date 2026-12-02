# Infrastructure

## Hardware split

| Machine | Specs | Role |
|---|---|---|
| Developer laptop (Mac) | 8 GB RAM | Code editing, tests, WhatsApp bridge, UI dev. **Never run model servers or Docker here** (local `sie-server` consumed 7.8 GB of 8 GB RAM and caused heavy swap thrashing). |
| CPU VM (`deskline-01`) | GCP Ubuntu 24.04, 8 vCPU (Intel Xeon @ 2.80 GHz), 31 GB RAM | Runs `ghcr.io/superlinked/sie-server:latest-cpu-default` in Docker (`--memory 24g`, bound to `127.0.0.1:8090`). Serves all text models in <1 s for free with no rate limits. |
| SIE Serverless | Hosted GPU | Serves OCR (`zai-org/GLM-OCR`, `lightonai/LightOnOCR-3-4B`), ASR (`openai/whisper-large-v3-turbo`), multilingual drafting (`google/gemma-4-31B-it`), and safety guardrails (`Qwen/Qwen3Guard-Gen-4B`). |

## Model routing (`src/who_owes_what/sie/client.py`)

- When `SIE_TEXT_URL` is set (default `http://127.0.0.1:8090`), all encoder/extractor/reranker models **except** `SERVERLESS_ONLY` prefixes route to the VM.
- OCR, speech, generative drafting, and guard models always route to SIE Serverless via `SIE_API_KEY`.
- If `SIE_TEXT_URL` is unset, every call falls back to Serverless.

## Operating the VM SIE server

Start or restart the container on `deskline-01`:

```bash
scripts/vm/start_sie.sh
```

Forward the VM's localhost port `8090` to your laptop (idempotent background SSH control socket):

```bash
scripts/vm/tunnel.sh        # start tunnel & verify /readyz
scripts/vm/tunnel.sh stop   # close tunnel
```

Environment variables (`.env`, gitignored; see `.env.example`):

```dotenv
SIE_API_KEY=...
SIE_TEXT_URL=http://127.0.0.1:8090
```

## Credit hygiene & cache

- Every SIE call goes through `who_owes_what.sie.cache.extract`, which stores JSON responses under `.cache/sie/<sha256>.json`.
- GLM-OCR costs ~25 credits per document image (≈200 credits for C1's 8 images).
- Before running a new batch on Serverless, check whether `.cache/sie` already covers the files and estimate the call count.
- `.cache/` is gitignored and local to each machine; do not delete it unless intentionally forcing fresh inference.
