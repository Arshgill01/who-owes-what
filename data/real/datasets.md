# Open datasets for testing SIE on real inputs

Checked 2 Dec 2026 via the Hugging Face API. Only use CC-BY / MIT data in the public repo, with attribution.

| Need | Dataset | License | Access | Use |
|---|---|---|---|---|
| Hindi + Gujarati speech (real speakers) | `google/fleurs` (configs `hi_in`, `gu_in`) | CC-BY-4.0 | open; big parquet shards (~300 MB), rows API refuses | ASR baseline for Whisper on SIE |
| Hindi/Gujarati speech, read + extempore + conversational | `ai4bharat/IndicVoices` | CC-BY-4.0 | gated (HF login + accept) | best realism; needs your HF account |
| Hindi speech, many dialects | `ai4bharat/Lahaja` | MIT | gated (auto-accept) | accent robustness |
| Indian GST invoices, image + JSON ground truth | `Divya52/indian-gst-invoices` (2.06k; clean renders + scans/photos; synthetic) | CC-BY-4.0 | open | OCR + extraction accuracy with answer keys |
| Real Indian tax invoices (photos) | Kaggle `surajitsadhukhan/indian-grocery-tax-invoice-image-dataset` (~162) | check page | Kaggle login | real-photo OCR robustness |
| Hinglish conversations (text) | GupShup (6,831 code-switched convs, arXiv 2104.08578) | check repo | GitHub | style reference for synthetic chats |
| Hinglish generation/eval | HinGE (arXiv 2107.03760) | check repo | GitHub | code-mixing patterns |

**Best real data of all: your own.** Five WhatsApp voice notes in Hinglish recorded by the team
(Export chat → .opus) beat any public corpus for this demo: real accents, real compression, real format.

## Domain sources used to seed synthetic data
- `evidence_rules.md`: court rules on delivery, bilty, e-way bill, GST, credits, limitation, interest
- `trade_customs.md`: Surat association rules, statistics, vocabulary
- `cases/*.json`: two real judgments transcribed into the ledger schema (the regression tests)
