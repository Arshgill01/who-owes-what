---
inclusion: always
---
# Structure

```
src/who_owes_what/ledger/   deterministic ledger + evidence rules (court-derived)
src/who_owes_what/ingest/   WhatsApp export parser, amount normaliser, case → evidence.jsonl pipeline
src/who_owes_what/sie/      SIE client + disk cache
synth/                      synthetic case generators (watermarked documents, TTS voice notes)
data/real/                  sourced research and two real court cases (regression tests)
data/cases/                 synthetic demo cases with answer keys
docs/                       ARCHITECTURE, DECISIONS, ROADMAP, infra, sie_findings, synthetic_spec
tests/                      mirrors src: ledger/, ingest/, cases/
```

Data provenance rules for this repo: #[[file:data/README.md]]
