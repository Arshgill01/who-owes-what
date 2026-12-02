# How Indian courts decide "who owes what" in trade recovery suits

Source: five Delhi District Court (Commercial) judgments on saree/garment wholesale disputes, 2025–26,
read in full on Indian Kanoon. These are the rules the ledger's verifier encodes. Each is tagged
with where it is applied in code.

| # | Rule | Seen in | In code |
|---|---|---|---|
| E1 | **An invoice alone does not prove delivery.** Delivery needs a buyer-signed receipt, a consignee-acknowledged bilty (Form 7/8, Carriage by Road Rules 2011), an e-way bill, or the buyer's GST returns. | Samunder Saree (invoice DDH14002 with no bilty disallowed); Sanjeela Fashions (all 18 unsigned invoices disallowed) | `Proof`, `STRONG_DELIVERY_PROOF`, `HELD_BY_RULE` |
| E2 | **An unsigned bilty is weak.** No consignee signature, no invoice number on it, no freight shown, copy never sent to buyer → not enough. | Rani Sarees (bilties Ex PW1/51–55) | `Proof.BILTY_UNSIGNED` (not strong) |
| E3 | **E-way bill not rejected within 72 hours is deemed accepted** (CGST Rule 138(12)). | Ravi Kumar Aggarwal v. Taruna Bansal | `Proof.EWAY_BILL_UNREJECTED` |
| E4 | **Buyer's GSTR-2A/2B showing the purchase is strong proof**; GST inspector can be summoned. | Ravi Kumar Aggarwal | `Proof.BUYER_GST_RETURN` |
| E5 | **Buyer collecting goods in own vehicle** → no bilty expected; stamp "Received" on invoice suffices. | Ravi Kumar Aggarwal | `Proof.BUYER_SIGNED_RECEIPT` |
| E6 | **Credits applied against a disputed invoice fall with it.** Court nets them off: disputed 4,05,106 − credits 2,38,426 = 1,66,680 not recoverable. | Rani Sarees | grouping by `against` |
| E7 | **A seller's own ledger only corroborates**; it is not proof by itself (s.28 Bharatiya Sakshya Adhiniyam / s.34 Evidence Act). | Ravi Kumar; Rani Sarees | ledger lines need sources |
| E8 | **Computer printouts need a s.65B certificate with the required details.** | Rani Sarees; Sanjeela | out of scope (flag only) |
| E9 | **A vague denial is an admission** (Order VIII r.5 CPC); only specifically denied items are disputed. | Neeraj Nagpal (10 invoices admitted) | buyer silence ≠ denial; we **ask** instead |
| E10 | **Limitation: 3 years**, restarting from the last payment/acknowledgment (s.19 Limitation Act). | Rani Sarees (last payment 04.05.2019 restarted the clock) | TODO: flag |
| E11 | **Interest claimed at 18–24% is usually cut to ~9%** (RBI deposit-rate advisory 30.08.2022) unless a written term exists; 18% allowed where invoice T&C said so. | Samunder, Ravi Kumar (9%); Rani (18% on T&C) | display only |
| E12 | **Association arbitration stamped on invoices doesn't oust the court**; a unilaterally appointed tribunal's award can be set aside. | Sanjeela (DHMA stamp); Neeraj Nagpal (DHMA award set aside) | context for pitch |

## Reproduced to the rupee (tests/test_real_cases.py)

| Case | Claimed | Court decreed (principal) | Ledger |
|---|---|---|---|
| Rani Sarees v. Prem Kumar, CS(COMM) 378/2023, 19.03.2025 | 4,48,871 | 2,82,191 | agreed 2,82,191 · held 1,66,680 ✅ |
| Samunder Saree Centre v. M/s Jannat, CS Comm 4908/2021, 13.08.2025 | 4,84,752 | 3,98,238 | held 86,514 · unanswered 3,98,238 ✅ |

## Sources
- https://indiankanoon.org/doc/163267754/ (Rani Sarees, 2025)
- https://indiankanoon.org/doc/86671684/ (Samunder Saree Centre, 2025)
- https://indiankanoon.org/doc/83279807/ (Sanjeela Fashions, 2025)
- https://indiankanoon.org/doc/15734334/ (Ravi Kumar Aggarwal, 2025)
- https://indiankanoon.org/doc/43267263/ (Neeraj Nagpal, 2025 — page truncated after para 38; outcome unverified)
