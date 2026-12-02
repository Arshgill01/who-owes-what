# Architecture

**Who Owes What** separates *fact extraction* (models on Superlinked SIE) from *accounting and evidentiary rules* (plain deterministic Python). No model output enters the arithmetic.

## End-to-end data flow

```text
  Seller & Buyer case folder (data/cases/<case>/)
  ├── seller/  WhatsApp export (.txt + .jpg/.opus) + bank CSV
  └── buyer/   WhatsApp export / panel statement (.txt)
          │
          ▼
  1. Ingest (who_owes_what/ingest/)
     ├── whatsapp.py   Android/iOS export → stable message ids (m0001…)
     ├── pipeline.py   Routes each artifact through sie/cache.py:
     │                 • trade-relevant chat  → GLiNER2 (VM)
     │                 • voice notes (.opus)  → Whisper (Serverless) → GLiNER2 (VM), flagged `from_voice`
     │                 • document photos      → GLM-OCR / LightOnOCR-3 (Serverless) → deterministic doc type
     │                                          • invoices: documents.py (arithmetic-aligned table parser)
     │                                          • bilty/e-way/payment: regex rules + GLiNER2
     │                 • bank CSV             → deterministic rows (`bank:<stem>:<row>`)
     └── normalize.py  Indian currency/count strings → integer rupees / counts (None if ambiguous)
          │
          ▼
     evidence.jsonl    Every record carries its source id, party, raw fields, normalised values, and flags
          │
          ▼
  2. Matching & Ledger Compilation (who_owes_what/ledger/)
     ├── match.py      Matches messy references ("Rangoli wala bill", "chunri", "bandhej 120 piece")
     │                 and payment claims ↔ bank CSV rows with explicit confidence scores
     │                 (returns no match rather than guessing when ambiguous)
     └── compile.py    Turns typed evidence + matches into `Line`s with delivery `Proof` and `sources`
          │
          ▼
  3. Deterministic Ledger (who_owes_what/ledger/engine.py)
     compute(lines) → Hisaab
     Buckets: claimed == agreed + in_dispute + held_by_rule + unanswered
     • Court evidence rules E1–E6 (data/real/evidence_rules.md)
     • Signed integer rupees (+ buyer owes seller; − payment/return/credit)
     • Reproduces real commercial-court decrees to the rupee (tests/ledger/test_real_cases.py)
          │
          ▼
  4. Agent Loop (who_owes_what/agent/)
     ├── loop.py       Detects open items (`in_dispute`, `unanswered`, `held_by_rule`, `escalate:*`)
     │                 Drafts one specific question per open item in the party's language
     │                 (Hinglish/Hindi/Gujarati) via SIE `google/gemma-4-31B-it`
     │                 Applies replies and re-runs `ledger/engine.py` deterministically
     │                 Settlement drafts ALWAYS wait for explicit human approval (`approved_by`)
     └── guard.py      Dual guardrail on every outgoing message:
                       • Deterministic Python check (all numbers grounded, no threats/coercion)
                       • SIE safety check (`Qwen/Qwen3Guard-Gen-4B`, disk-cached)
```

## Package boundaries

| Package | Responsibility | Model calls? |
|---|---|---|
| `who_owes_what.sie` | Single `SIEClient` router (`client.py`) and SHA-256 disk cache (`cache.py`: `extract`, `chat`, `guard`) | Yes (sole gateway) |
| `who_owes_what.ingest` | Parsers (WhatsApp, invoice tables, currency/count) and case → `evidence.jsonl` pipeline | Via `sie.cache.extract` only |
| `who_owes_what.ledger` | Deterministic `Hisaab` engine (`engine.py`), JSON case loader (`case_file.py`), reference/bank matcher (`match.py`), evidence compiler (`compile.py`) | No (plain Python) |
| `who_owes_what.agent` | Question planner, reply re-computation, approval gate (`loop.py`), dual grounding + safety guard (`guard.py`) | Via `sie.cache.chat` / `guard` |
| `synth/` | Watermarked synthetic case generators (HTML→PNG, camera degradation, TTS) | No |

## Core invariants

1. **No model output in arithmetic.** `ledger/engine.py` takes typed `Line` objects with integer rupees and enforces `claimed == agreed + in_dispute + held_by_rule + unanswered` on every run.
2. **Never guess.** Ambiguous amounts (`normalize.amount`), unmultiplied table rows (`documents.parse_line_items`), and low-margin reference matches return `None` / `consistent=False` / `matched=False` and surface as `check_this:*` or agent questions.
3. **Full source provenance.** Every `Evidence` record and `Line` carries immutable source ids (`m0012`, `m0012/doc`, `bank:<file>:<n>`, `file:<party>/<name>`).
4. **Voice numbers require corroboration.** Every voice transcript carries `from_voice`; numbers heard only in voice are flagged rather than trusted unconditionally.
5. **Single cached SIE entry point.** All SIE calls go through `who_owes_what.sie.cache.extract` so demo runs are reproducible and Serverless credits are not spent twice.
