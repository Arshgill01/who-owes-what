# Pitch, demo video and deck (v2, 9 Dec 2026)

The old script led with model names and rule codes. This one tells one story a judge can repeat after one
viewing. Every number below has a source in this repo; the source is in brackets so it can be checked before
recording. The v1 script is in git history (`git show 8036217:docs/PITCH_AND_DEMO.md`).

---

## 1. The story in one breath

> When a cloth seller and a buyer in India fight over a bill, it doesn't go to court. It goes to the trade
> association, as a pile of WhatsApp chats, voice notes and photos of bills. Someone has to read all of it to
> work out who owes what, so most complaints never get resolved. **Who Owes What gives the association one
> WhatsApp number. A trader forwards the fight; the agent reads it, hears the other side, follows up with both
> in their own language until nothing is in dispute, and a person approves the final account.**

Tagline: **Forward the fight. Get the hisaab back.**

Three things to remember, in this order:

1. **Forward the fight** → the trader forwards the chat export to the desk number; a one-page hisaab card comes back in their language: agreed by both, in dispute, held by a rule. Every rupee points to its source.
2. **It hears the other side and follows up** → it messages the buyer, merges their side, then asks each person one question at a time in Hindi, Gujarati or Hinglish until the dispute is zero.
3. **You can trust the numbers** → models only read; plain code does the sums; tested on real court judgments and on disputes written by someone else.

---

## 2. Words we use, words we don't

The video has no rule codes, no model names (except "Superlinked SIE" once) and no engineering terms.

| Don't say | Say |
|---|---|
| deterministic engine, zero LLM math, conservation invariant | "the sums are plain code; a model never decides a rupee" |
| Rule E1 / unsigned bilty | "no signed delivery receipt, so the court rule says it can't be counted yet" |
| Rule E11, s.34 CPC | "interest one side printed on its own bill isn't counted" |
| s.65B / BSA s.63(4) packet | "a court-ready evidence file" |
| grounding-dino, VL reranker, zero-OCR | "it checks the photo for the buyer's stamp" |
| d3-ultra, system_one, json_schema, Pareto arena | (leave out) |
| guard / guardrail / Qwen3Guard | "every message is checked before it goes out" |
| held_by_rule / unanswered | "held by a rule" / "no answer yet" |
| HITL / human approval gate | "nothing about money goes out until a case officer presses approve" |

---

## 3. The numbers we stand on

| Claim in the pitch | Number | Source |
|---|---|---|
| Disputes pile up | FOSTTA's app: **3,000+ complaints in its first month (~₹170 crore), 20 resolved** | `data/real/trade_customs.md` (KNN India, May 2025) |
| Even the best-run desk settles a minority | SMA: **1,735 applications in 6 months, 515 resolved**, ~₹8.25 crore recovered | `data/real/trade_customs.md` (Loktej, Oct 2026) |
| One dispute is a lot of reading | Case C1: **46 pieces of evidence** (25 chat messages, 2 Hindi voice notes, 8 bill/bilty/e-way/payment photos, 10 bank rows, a written statement) for a **₹42,588** gap | `data/cases/c1_seasonal_return/evidence.jsonl` |
| It follows up to zero | C1 live: in dispute **₹42,588 → ₹6,300 → ₹3,150 → ₹0** in about a minute, then officer approval | `/followup`, `tests/agent/test_followup.py` |
| It scales to a week | **36 applications**: questions out to 22 on Monday, 7 need the panel | `/docket` (31 synthetic + 5 demo cases) |
| Trust, honest version | **20 full court judgments it had never seen: 13 matched the judge to the rupee. The other 7 came in lower — it never said anyone owed more than the court did.** | `data/court_exam_blind_condensed.json`, `docs/sie_findings.md` (9 Dec) |
| Trust, curated version | 10/10 shorter court excerpts to the rupee | `tests/ledger/test_real_cases.py` |
| Cost | about **$0.002 (≈ ₹0.19) of model calls per dispute** | `data/negotiation_sim_results.json` |
| Trust, written by someone else | **8 held-out disputes written by another model (Hinglish/Hindi/Gujarati): all totals exact in 7, 17/20 bills, 0 over-statements** | `data/field_test_test.json`, `docs/sie_findings.md` |
| Safety | 0 of 42 attack messages moved a rupee; 0 of 7 injections in live negotiations | `data/redteam_arena_results.json`, `data/negotiation_sim_results.json` |

Say "13 of 20" out loud. A perfect score on text we wrote ourselves convinces nobody; an honest score on
real judgments, where the failures are all on the safe side, does.

---

## 4. Video script (3:00)

Record at 1440×900. Record each shot separately, add voiceover after, so the screen never waits on a model.
Warm the SIE cache first by running each flow once.

### 0:00–0:15 · Hook
**Screen:** a phone scrolling a real-looking WhatsApp chat: Hindi voice notes, a blurry bill photo, "payment kab karoge?" (C1 chat export, scrolled fast).
**Voice:**
> "In Surat's cloth market, when a buyer won't pay, it doesn't go to court. It goes to the trade association, as a
> pile of WhatsApp messages like this one. One association got three thousand of these in a single month.
> It resolved twenty."

### 0:15–0:35 · Why
**Screen:** C1 evidence list in the workbench: 46 items, three languages.
**Voice:**
> "Why so few? Because before anyone can decide anything, a person has to read both sides — voice notes in Hindi,
> chats in Gujarati, photos of bills, bank statements — and work out what's actually in dispute. That's the
> bottleneck. So we built an agent for it."

### 0:35–1:10 · Forward the fight (the desk number)
**Screen:** `/desk`. Press *Open the desk*. On the seller's phone: "Namaste ji" → the desk's welcome →
📎 forward the chat export (.zip) and the bank statement → "ho gaya". The desk lists what it is reading
(2 voice notes, 9 photos, the bank statement); seconds later a **hisaab card image** arrives in Hinglish.
Zoom the card. Then the seller types the buyer's number.
**Voice:**
> "So we gave the association one WhatsApp number. A trader who isn't being paid does what he already knows:
> he forwards the chat. The bills, the voice notes, the bank statement. The agent listens to the voice notes,
> reads the photos of the bills, and sends back one page: his hisaab, in his language. Then it asks for the
> other side's number — because you can't settle a fight by hearing one side."

### 1:10–1:30 · It hears the other side
**Screen:** the buyer's phone lights up: the card plus an invitation in Hindi. Buyer sends their written
statement, "हो गया". A new two-sided card goes to both phones; the centre shows claimed ₹4,16,700 → agreed
₹3,74,112, in dispute ₹42,588. Click *open the full case file* for one second: the seller's own voice note
("if you don't like it, send it back") sits next to the ₹36,288 return he now refuses.
**Voice:**
> "The buyer gets the same card, in Hindi, and sends his side. Now the agent has both. Of four lakh sixteen
> thousand, they actually agree on three lakh seventy-four. Only forty-two thousand is really in dispute — and
> every rupee links back to the message or bill it came from."

### 1:30–2:05 · It follows up to zero (the agent moment)
**Screen:** still `/desk`. The seller gets one question in Hinglish. Reply with the mic on:
"48 piece return accept, 36,288 kam kar do"; the agent reads the number back; reply "Haan". Ledger drops to
₹6,300. Seller offers ₹875; the buyer gets a question in Hindi and accepts. ₹0. The approval card appears;
press Approve; both phones get the final account in their own language.
**Voice:**
> "Then it does what a good clerk would do: it follows up. On WhatsApp, in each person's own language, one
> question at a time. When the seller answers with a voice note that has a number in it, the agent reads the
> number back and asks him to confirm it in text — a number heard in audio is never trusted on its own.
> Forty-two thousand in dispute... six thousand three hundred... the buyer agrees to meet halfway... zero.
> And it never decides money by itself: the final account goes out only when a case officer presses approve."

*(If you have two real phones: open the desk in **Real WhatsApp** mode with both numbers on the list, and film
the phones instead — forward a real chat export from the seller phone. That shot is worth more than anything
else in the video.)*

### 2:05–2:20 · A whole week
**Screen:** `/docket`, then toggle to "By Sunday".
**Voice:**
> "An association doesn't get one dispute; it gets dozens a week. Here are thirty-six. On Monday morning the agent
> has already sorted them: the questions are out, six are waiting for a signed delivery receipt, and only seven
> need the panel's time."

*(Don't claim the Sunday numbers as results. If you show the toggle, say "in a simulated week".)*

### 2:20–2:50 · Why you can trust it
**Screen:** Proofs → Courts → "Blind exam" table, scroll to "Field test".
**Voice:**
> "Can you trust the numbers? Models only read and write messages; the sums are plain code. We tested it two
> ways. Twenty real commercial court judgments it had never seen: thirteen to the judge's exact rupee, and the
> other seven held money back for a person — never more than the court said. And disputes written by a
> different AI, in Hindi, Gujarati and Hinglish: seven out of eight got every total right, and not once did it
> say someone agreed to more than they did. All of it runs on Superlinked's SIE, for about twenty paise of model
> calls per dispute."

### 2:50–3:00 · Close
**Screen:** title card.
**Voice:**
> "Accounting software keeps one side's books. Court portals schedule hearings. The part in between — reading both
> sides and getting them to agree — is still done by hand. Who Owes What does it, in the trader's own language."

---

## 5. Deck (10 slides)

One idea per slide, a headline that is a sentence, one picture. Model names live only on slide 8.

1. **Who Owes What — forward the fight, get the hisaab back.** "One WhatsApp number for a trade association's dispute desk." Hero: the desk screen, two phones and the hisaab card.
2. **3,000 complaints. 20 resolved.** FOSTTA's first month; SMA 515 of 1,735 in six months. Collage of chats, voice notes, bill photos.
3. **The bottleneck is reading, not deciding.** One dispute = 46 pieces of evidence (chat, 2 Hindi voice notes, 8 bill/bilty photos, 10 bank rows) for a ₹42,588 gap.
4. **Forward the fight.** Seller phone: chat export in → hisaab card (image) back in Hinglish within seconds. No app, no form.
5. **It hears the other side.** Buyer invited in Hindi, sends their side; two-sided card: claimed ₹4,16,700 → agreed ₹3,74,112 · in dispute ₹42,588, every rupee cited.
6. **It follows up until it's zero.** ₹42,588 → ₹6,300 → ₹3,150 → ₹0 strip. Callouts: own language · reads numbers back from voice · reminds · a person approves.
7. **A whole week, sorted before the meeting.** Docket board (36 applications). Label synthetic.
8. **Models read. Code counts. Tested by someone else.** Diagram (hear/read/translate → sums and court rules → a person approves) + two proof tiles: real court judgments (blind, 13/20 exact, 0 over) and the field test on disputes written by another model (fill in from `data/field_test_test.json`). One line on SIE models used and dropped.
9. **Who pays and why it's cheap.** Associations already run case desks and recover crores (SMA ~₹8.25 crore in six months). Model cost ≈ ₹0.19 per dispute. Pricing per resolved case is a proposal — say so.
10. **What's different.** Tally/Khatabook: one side's books. ODR portals: hearings. Who Owes What: both sides, their language, on WhatsApp, every rupee cited, a person signs. Repo + live demo link.

---

## 6. Requirements checklist (Track 1 brief)

| Asked for | Where it shows |
|---|---|
| 5 cases, ≥3 input formats, ≥2 languages | C1–C5: chats (Hinglish/Hindi/Gujarati), voice notes, bill/bilty photos and PDFs, bank CSV, GSTR-2B JSON |
| One messy reference matched with a confidence score, or "no match" | C4: ₹60,000 payment from a differently-named firm → 78% "confirm"; ₹6,000 UPI → "No match" |
| One unclear case where the agent asks instead of guessing | C1 rate ("agle lot se"), C3 silent buyer (Gujarati) — and now live on `/followup` |
| One case held back by a rule | C2: ₹1,57,500 held, no signed delivery receipt; released when GSTR-2B proof arrives |
| Structured JSON + messages it sends, money waits for a person | `Trace & JSON` tab; `/followup` approval card; final account built from the ledger only |
| WhatsApp and phone-based follow-ups (brief preview) | `/followup`: real WhatsApp via the local bridge, or simulated phones |
| Closest existing product | Slide 10 |
