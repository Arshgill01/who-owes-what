---
inclusion: always
---
# Tech

- Python 3.12 managed with `uv`; run everything as `uv run …`; tests with `uv run pytest`.
- Models are served by Superlinked SIE: text models on a CPU VM via SSH tunnel (`SIE_TEXT_URL`), OCR and
  speech on SIE Serverless (`SIE_API_KEY`). Every call goes through `who_owes_what.sie.cache.extract`.
- The ledger arithmetic is plain Python and must stay model-free.

Architecture: #[[file:docs/ARCHITECTURE.md]]
Model behaviour we measured: #[[file:docs/sie_findings.md]]
Decisions and why: #[[file:docs/DECISIONS.md]]
