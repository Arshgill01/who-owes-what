# How Indian courts decide "who owes what" in trade recovery suits

Source: ten published Delhi District Court (Commercial) judgments on saree, fabric, and garment wholesale
disputes (2025–2026), read in full on Indian Kanoon (plus *Neeraj Nagpal*, 2025 for Order VIII r.5 CPC).
These are the statutory and evidentiary rules the deterministic ledger encodes, with exact code locations.

| # | Rule | Seen in | In code |
|---|---|---|---|
| E1 | **An invoice alone does not prove delivery.** Delivery needs a buyer-signed receipt, a consignee-acknowledged bilty (Form 7/8, Carriage by Road Rules 2011), an e-way bill, or the buyer's GST returns. | Samunder Saree (invoice DDH14002 with no bilty disallowed); Sanjeela Fashions (all 18 unsigned invoices disallowed) | `Proof`, `STRONG_DELIVERY_PROOF`, `HELD_BY_RULE` |
| E2 | **An unsigned bilty is weak.** No consignee signature, no invoice number on it, no freight shown, copy never sent to buyer → not enough. | Rani Sarees (bilties Ex PW1/51–55) | `Proof.BILTY_UNSIGNED` (not strong) |
| E3 | **E-way bill not rejected within 72 hours is deemed accepted** (CGST Rule 138(12)). | Ravi Kumar Aggarwal v. Taruna Bansal | `Proof.EWAY_BILL_UNREJECTED` |
| E4 | **Buyer's GSTR-2A/2B showing the purchase is strong proof**; GST inspector can be summoned. | Ravi Kumar Aggarwal | `Proof.BUYER_GST_RETURN` |
| E5 | **Buyer collecting goods in own vehicle** → no bilty expected; stamp "Received" on invoice suffices. | Ravi Kumar Aggarwal | `Proof.BUYER_SIGNED_RECEIPT` |
| E6 | **Credits applied against a disputed invoice fall with it.** Court nets them off: disputed 4,05,106 − credits 2,38,426 = 1,66,680 not recoverable. | Rani Sarees | grouping by `against` |
| E7 | **A seller's own ledger only corroborates**; it is not proof by itself (s.28 Bharatiya Sakshya Adhiniyam / s.34 Evidence Act). | Ravi Kumar; Rani Sarees | ledger lines need sources |
| E8 | **Electronic records (WhatsApp exports, voice transcripts, OCR bills, bank CSVs) require a Section 65B(4) IEA / Section 63(4) BSA 2023 certificate (Schedule Part A & Part B) with SHA-256 integrity hash.** | Rani Sarees; Sanjeela | `agent/packet.py` (`render_settlement_packet`, 64-char SHA-256 + BSA s.63(4) certificate) |
| E9 | **A vague denial is an admission** (Order VIII r.5 CPC); only specifically denied items are disputed. | Neeraj Nagpal (10 invoices admitted) | buyer silence ≠ denial; we **ask** instead |
| E10 | **Limitation: 3 years**, restarting from a timely written acknowledgment (s.18) or part payment (s.19); pre-limitation invoices older than 3 years before the acknowledgment remain time-barred (Art. 14). | Rani Sarees (last payment 04.05.2019 restarted clock); Reeta Agarwal v. Jatinder Gupta (pre-31.03.2015 invoices of ₹1,58,628 barred under Art. 14/s.18) | `Line.time_barred`, `HELD_BY_RULE` |
| E11 | **Unilateral 18–24% pre-suit interest printed on unsigned invoices is disallowed** (s.34 CPC); courts isolate principal and award ~7–9% (RBI deposit-rate advisory 30.08.2022). | Samunder (9%), Ravi Kumar (24%→9%), Suresh Apparels (24%→7%), Shobhit Bhushan (18%→9%), Shiv Kumar Gandhi (18%→9%), Reeta Agarwal (12%→8%) | `Kind.UNILATERAL_INTEREST` (`HELD_BY_RULE`), `agent/negotiate.py` E11 guard |
| E12 | **Association arbitration stamped on invoices doesn't oust the court**; a unilaterally appointed tribunal's award can be set aside. | Sanjeela (DHMA stamp); Neeraj Nagpal (DHMA award set aside) | context for pitch |
| E13 | **Deemed acceptance of goods without timely rejection notice or debit note** (s.42 Sale of Goods Act, 1930): unproved defective-goods deduction raised months later without return bilty/notice is rejected. | Shiv Kumar Gandhi v. Pranay Jain (unproved ₹1,84,613 defect claim rejected) | `Line.unsubstantiated_defect` |

## Reproduced to the rupee (`tests/ledger/test_real_cases.py` — 10 / 10 exact)

| # | Case | Claimed | Court decreed (principal) | Ledger |
|---|---|---|---|---|
| 1 | Rani Sarees v. Prem Kumar, CS(COMM) 378/2023, 19.03.2025 | ₹4,48,871 | ₹2,82,191 | agreed ₹2,82,191 · held ₹1,66,680 (E2/E6) ✅ |
| 2 | Samunder Saree Centre v. M/s Jannat, CS Comm 4908/2021, 13.08.2025 | ₹4,84,752 | ₹3,98,238 | held ₹86,514 (E1) · unanswered ₹3,98,238 ✅ |
| 3 | Sanjeela Fashions v. Taruna Bansal, CS Comm 05/2022, 21.04.2025 | ₹15,57,406 | ₹0 | held ₹15,57,406 (E1 — 18 unsigned bills) ✅ |
| 4 | Ravi Kumar Aggarwal v. Taruna Bansal, CS Comm 1313/2024, 07.05.2025 | ₹24,12,443 | ₹21,10,742 | held ₹3,01,701 (E11) · unanswered ₹21,10,742 (E3/E4/E5) ✅ |
| 5 | M/s Suresh Apparels v. Anurag Jain, CS(COMM) 66/2026, 11.07.2026 | ₹4,06,454 | ₹3,62,905 | held ₹43,549 (E11) · unanswered ₹3,62,905 (E3/E4/E5) ✅ |
| 6 | Shobhit Bhushan v. Mohd. Qamar Ansari, CS(COMM) 227/2025, 17.11.2025 | ₹9,17,466 | ₹7,37,649 | held ₹1,79,817 (E11) · unanswered ₹7,37,649 (E3/cheque) ✅ |
| 7 | Vijay Kumar v. City Style Mart Pvt Ltd, CS(COMM) 175/2019, 25.11.2025 | ₹10,03,518 | ₹10,03,518 | 4 signed bills − 3 bank transfers = ₹10,03,518 ✅ |
| 8 | M/s H.N.H. Escorts Garments v. Half Shadow Films, CS(COMM) 429/2022, 29.05.2026 | ₹32,40,000 | ₹0 | held ₹32,40,000 (E1 — cheque alone ≠ delivery) ✅ |
| 9 | Reeta Agarwal v. Jatinder Gupta, CS(COMM) 1611/2023, 24.07.2025 | ₹4,14,889 | ₹1,18,559 | agreed ₹1,18,559 · held ₹2,96,330 (E10 + E11) ✅ |
| 10 | Shiv Kumar Gandhi v. Pranay Jain, CS(Comm.) 538/2023, 02.09.2025 | ₹2,81,075 | ₹1,84,613 | agreed ₹1,84,613 (E13) · held ₹96,462 (E11) ✅ |

## Sources
- https://indiankanoon.org/doc/163267754/ (Rani Sarees, 19.03.2025)
- https://indiankanoon.org/doc/86671684/ (Samunder Saree Centre, 13.08.2025)
- https://indiankanoon.org/doc/83279807/ (Sanjeela Fashions, 21.04.2025)
- https://indiankanoon.org/doc/15734334/ (Ravi Kumar Aggarwal, 07.05.2025)
- https://indiankanoon.org/doc/174255156/ (M/s Suresh Apparels, 11.07.2026)
- https://indiankanoon.org/doc/53379249/ (Shobhit Bhushan, 17.11.2025)
- https://indiankanoon.org/doc/105689181/ (Vijay Kumar v. City Style Mart, 25.11.2025)
- https://indiankanoon.org/doc/65808375/ (M/s H.N.H. Escorts Garments, 29.05.2026)
- https://indiankanoon.org/doc/184185757/ (Reeta Agarwal v. Jatinder Gupta, 24.07.2025)
- https://indiankanoon.org/doc/62268061/ (Shiv Kumar Gandhi v. Pranay Jain, 02.09.2025)
- https://indiankanoon.org/doc/43267263/ (Neeraj Nagpal, 2025 — page truncated after para 38; outcome unverified)
