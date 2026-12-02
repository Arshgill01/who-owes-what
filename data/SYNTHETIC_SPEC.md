# Synthetic demo cases: spec

Every synthetic case copies a **real** pattern from `data/real/` and is labelled synthetic. Each has an
answer key (expected ledger buckets to the rupee, expected questions, expected holds) so we can measure.

## Brief coverage (Track 1 "Your demo must show")

| Requirement | Covered by |
|---|---|
| 5 cases, 3+ input formats, 2+ languages | C1–C5: text, voice (.opus), photo (bill/bilty), bank CSV/PDF; Hinglish, Hindi, Gujarati |
| One messy reference matched | C1 "120 taka wala lot" → invoice 2514; C4 payment ↔ bank row by amount/date/UTR with a confidence score |
| One unclear case where the agent asks instead of guessing | C3 buyer silent → one question per item, in Gujarati |
| One case held back because of a rule | C2 invoices with only unsigned bilties (court rule E1/E2) |
| Final output + messages | per case: ledger JSON, panel brief, guard-checked outgoing messages, settlement draft awaiting approval |

## Cases

**C1: Seasonal return after the wedding season (hero).** Real basis: Business Patra (returns after the
season, "दस्तूर"), SMA proposal (return terms belong on the order form). Surat saree seller vs Lucknow
retailer. Seller claims ₹4,80,000 on 3 invoices. Buyer: 40 taka of one lot returned for quality, plus a
₹60,000 RTGS payment. Evidence: Hinglish chat (~150 msgs), 4 Hindi voice notes, 3 invoice photos, 2 bilty
photos (one signed, one not), bank CSV. Twist: the seller's own voice note says "जो माल पसंद नहीं आए, वो
वापस भेज देना", so the return was consented to and the agent re-computes.
Answer key: claimed / agreed / in dispute to the rupee before and after the voice note.

**C2: Bills the buyer says never came (rule hold).** Real basis: *Rani Sarees v. Prem Kumar*. Seller's
ledger includes 4 late invoices; buyer (Hindi chat) says he stopped buying in July; proof is only unsigned
bilties without invoice numbers. Credit notes applied against those invoices. Answer key: held by rule
= disputed invoices − credits against them.

**C3: Silent buyer (ask, don't assume).** Real basis: *Samunder Saree v. Jannat* (ex parte). Buyer in
Ahmedabad stops answering; seller sends a Gujarati voice note and invoice PDFs, and one invoice has no
bilty. Agent: holds that invoice by rule, marks the rest "unanswered" and drafts one Gujarati question
per item. Answer key: unanswered vs held split.

**C4: Payment claimed vs bank statement (messy match).** Real basis: Rani Sarees (payment dates differ
between plaint and ledger: 28.05 vs 04.05). Buyer says "60k RTGS kiya tha 4 tareekh ko"; the bank CSV
has ₹60,000 on the 4th from a different firm name (proprietor's other firm) and ₹6,000 on the 14th.
Agent matches with confidence and asks for the UTR, then a simulated reply resolves it.

**C5: Broker-introduced buyer gone quiet (escalate).** Real basis: Loktej 27 Sep 2024 (dalal vouched,
phones off, ₹52.49 lakh). Smaller scale: 4 invoices over 4 months via a broker; nothing paid for
> 6 months, so the SMA blacklist threshold flags it for the panel. Broker's WhatsApp promises ("dhara
pe payment pakka") are extracted as commitments. No settlement is drafted; the case goes to a person.

## Generation notes
- Amounts in round-ish trade numbers; GST 5% on fabric invoices (confirm the current rate for HSN 5407 before printing).
- Units: taka/than (pieces), meters; rates ₹/meter. Transporter names fictional.
- Real voice notes from the team beat TTS; use TTS only as a fallback.
- Render bills/bilties as images (HTML→PNG), then photograph a printout for 2 of them (real camera noise).
