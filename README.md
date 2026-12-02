# Who Owes What

- **Workflow:** A trade association's case desk (e.g. Surat's textile associations, which take 10–15 payment complaints a day and settle about 1 in 3) prepares each seller-vs-buyer dispute by hand: reading both sides' WhatsApp chats, voice notes, bills and bilties to work out what is actually owed.
- **Input:** Both sides' WhatsApp exports (Hinglish/Hindi/Gujarati text), voice notes, photos of bills, challans and bilties, and bank/UPI statements.
- **Action:** Builds one two-sided ledger, stating what was claimed, what both sides' own evidence agrees on, what is in dispute and what a rule holds back. Then it asks each side one specific question per open item, in their language, and drafts a settlement for a person to approve.
- **Proof:** Every number opens its arithmetic and sources, and the ledger is plain code, not a model. It reproduces real commercial-court computations to the rupee (`tests/test_real_cases.py`: *Rani Sarees v. Prem Kumar*, 2025 → ₹2,82,191 undisputed).

Superlinked has permission to republish this project as an example.

---

## Status (build day 3)

- [x] Deterministic ledger with delivery-evidence rules drawn from real judgments (`src/who_owes_what/ledger.py`)
- [x] Two real court cases as regression tests (`data/real/cases/`)
- [x] Researched domain rules and vocabulary with sources (`data/real/`)
- [x] SIE extraction tested on Hinglish (`docs/sie_findings.md`)
- [ ] Synthetic case set (5 demo cases) seeded from `data/real/`
- [ ] Ingest: WhatsApp export parser, Whisper (voice), OCR (bills/bilties) on SIE
- [ ] Agent loop: ask the right side, re-run the ledger on replies, guard check, human approval
- [ ] UI: three numbers, items with both sides' proof, source pane

## Run

```bash
uv sync
uv run pytest                      # ledger vs real court cases
sie-server serve --port 8090       # or use SIE Serverless: SIE_URL + SIE_API_KEY in .env
SIE_URL=http://127.0.0.1:8090 uv run python scripts/smoke_sie.py
```

## Layout

```
src/who_owes_what/ledger.py   deterministic hisaab: claimed / agreed / in dispute / held by rule
data/real/                    researched, sourced: court evidence rules, trade customs, datasets, real cases
docs/sie_findings.md          what each SIE model did on our inputs
scripts/                      SIE smoke tests
```

## License

Apache-2.0
