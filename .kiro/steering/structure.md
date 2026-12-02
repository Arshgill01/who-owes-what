---
inclusion: always
---
# Structure

```
src/who_owes_what/ledger/   deterministic ledger + court evidence rules + matcher + compiler
src/who_owes_what/ingest/   WhatsApp export parser, amount normaliser, invoice table parser, case → evidence.jsonl
src/who_owes_what/agent/    question planner, Gemma-4 multilingual drafting, dual guard (Qwen3Guard), reply recompute, approval gate
src/who_owes_what/sie/      SIE client router + disk cache (extract, chat, guard)
synth/                      synthetic case generators (watermarked documents, TTS voice notes)
data/real/                  sourced research and two real court cases (regression tests)
data/cases/                 synthetic demo cases with answer keys
docs/                       ARCHITECTURE, DECISIONS, ROADMAP, infra, sie_findings, synthetic_spec
tests/                      mirrors src: ledger/, ingest/, cases/
```

Data provenance rules for this repo: #[[file:data/README.md]]
