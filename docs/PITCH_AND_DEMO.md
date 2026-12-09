# Pitch, demo video and deck (v3, 9 Dec 2026)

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
| Cost | **under ₹1 of model calls per dispute**: ≈600 SIE credits for C1 (8 bill photos ≈200, 2 voice notes ≈160, follow-up ≈220); 1 credit = $0.00001. The old "₹0.19" counted only the follow-up. | `docs/infra.md`, `docs/sie_findings.md`, `data/negotiation_sim_results.json` |
| Trust, written by someone else | **8 held-out disputes written by another model (Hinglish/Hindi/Gujarati): all totals exact in 7, 17/20 bills, 0 over-statements** | `data/field_test_test.json`, `docs/sie_findings.md` |
| Safety | 0 of 42 attack messages moved a rupee; 0 of 7 injections in live negotiations | `data/redteam_arena_results.json`, `data/negotiation_sim_results.json` |

Say "13 of 20" out loud. A perfect score on text we wrote ourselves convinces nobody; an honest score on
real judgments, where the failures are all on the safe side, does.

---

## 4. Video (v3, 2:30): every shot is a live run

**What was wrong with the first video (2:39):** 40 seconds on an empty landing page, then a click-through of
five static cases, then a scroll of benchmark tables too small to read. No phone, no WhatsApp, nothing
happening live. A judge couldn't tell what the agent *does*.

**The rule for this one:** the camera stays on things happening. One dispute, start to finish, on WhatsApp,
in about two minutes. Everything else (benchmarks, arenas, the workbench, the docket) is cut to two short
shots or dropped. The deck carries the detail.

### Two ways to film it (same voiceover)

- **A · Real phones (best).** The desk runs on your WhatsApp bridge; two other phones play seller and buyer.
  Record the Mac screen (`/desk` mirrors both chats live); film the phones in your hand for 3–4 cut-aways.
  Runbook: section 4b.
- **B · Simulated phones (fallback, no setup).** The same run on `/desk` with the built-in phones. Every
  shot below works as is.

### Shot list and voiceover

| Time | Screen | Voiceover |
|---|---|---|
| **0:00–0:10** | **Cold open, live.** Phone in hand: the seller's WhatsApp. Share → `WhatsApp Chat with Gupta Ji Lucknow.zip` → *SMA Hisaab Desk* → send. *(B: on `/desk`, click the 📎 chips.)* | "A cloth seller in Surat is owed money. No lawyer, no form. They forward the whole WhatsApp fight to one number." |
| **0:10–0:22** | Black card, white text: **3,000 complaints in a month. 20 resolved.** (fade) | "That's how trade disputes in India actually arrive: chats, voice notes, photos of bills. One association got three thousand in a month and resolved twenty. Someone has to read all of it." |
| **0:22–0:45** | **`/desk`, full screen.** The rail ticks *Forwarded → Agent reads*; the timeline shows "Reading the seller's forwarded chat, 2 voice notes, 9 photos of bills and bank statement". The **hisaab card image** lands on the seller phone. Zoom into the card (2 s). | "The agent listens to the voice notes, reads the bill photos and the bank statement, and sends back one page in the seller's language: of four lakh sixteen thousand claimed, this much the buyer already agrees to, this much is in dispute. Every rupee points back to the message or bill it came from." |
| **0:45–1:05** | Seller types the buyer's number. **The buyer's phone lights up** (cut-away to the real phone): card + invite in Hindi. Buyer sends their statement, "हो गया". A two-sided card goes to both; centre: agreed ₹3,74,112 · in dispute ₹42,588. | "Then it asks for the other side, because you can't settle a fight by hearing one side. The buyer gets the same card, in Hindi, and sends their side. Now the real gap is clear: forty-two thousand five hundred, not four lakh." |
| **1:05–1:45** | **The agent moment.** Seller gets one question in Hinglish. **Seller replies with a voice note** ("48 piece return accept, 36,288 kam kar do"). The desk reads the number back; seller types "Haan". Hisaab drops to **₹6,300**. Rate question → seller offers ₹875 → buyer gets a Hindi question, accepts. **₹0.** (Let the numbers change on screen; don't talk over the drop.) | "Now it does what a good clerk would. It follows up, one question at a time, in each person's language. When the seller answers in a voice note with a number in it, the agent reads the number back and waits for a yes. A number heard in audio is never trusted on its own. Forty-two thousand... six thousand three hundred... the buyer meets halfway... zero." |
| **1:45–1:58** | Approval card: **Approve & send to both**. Click. Both phones get the final account, each in their language (cut-away: both phones side by side). | "And it never decides money by itself. The final account goes out only when a case officer presses approve." |
| **1:58–2:10** | Two quick shots in the workbench: **C2** "Held by a rule ₹1,57,500 · no signed delivery receipt", then **C4** "₹60,000 → 78% confirm · ₹6,000 → no match". | "When the evidence isn't good enough, it holds the money back under the court's rules, or says 'no match' instead of guessing." |
| **2:10–2:24** | **Proofs → Courts & field test**: the four tiles (13/20 · 7/8 · 10/10 · 0), slow push in on "Every miss is below the decree". | "Models only read. The sums are plain code. On twenty real court judgments it had never seen, it matched the judge to the rupee thirteen times, and every miss was on the safe side. All on Superlinked's SIE, for under a rupee per dispute." |
| **2:24–2:30** | Title card: **Who Owes What · Forward the fight. Get the hisaab back.** + repo link. | "Who Owes What. Forward the fight. Get the hisaab back." |

**Cut from the old video, on purpose:** the empty landing page, C1–C5 one by one, OCR / red-team / ASR arenas,
the decree list, the slide at the end, model names (except "Superlinked's SIE" once).

### 4b. Recording runbook

**Before recording (both options)**
1. Restart the server so the sidebar has no test filings: `pkill -f who_owes_what.web.server; uv run python -m who_owes_what.web.server --port 8000`.
2. Warm the cache with one simulated run of `/desk` (Open the desk → click through), then press **Restart**.
3. Chrome, 1440×900 window, zoom 100%, bookmarks bar hidden, dark theme. Record with the macOS screen recorder (⌘⇧5), one shot per take. Do the voiceover afterwards, so nobody waits on a model.

**Option A · real phones**
1. Get the two phones: seller and buyer, each with a different WhatsApp account, neither being the account linked to the bridge. Get consent from both owners. On both phones, save your bridge number as the contact **SMA Hisaab Desk**.
2. AirDrop `~/Desktop/Who Owes What - phone kit/1 Seller phone/*` to the seller phone and `2 Buyer phone/*` to the buyer phone.
3. Start the bridge: `cd ~/Developer/whatsapp-mcp/whatsapp-bridge && ./whatsapp-bridge`. If it shows a QR code, scan it from the desk account's WhatsApp (Linked devices).
4. Dry run without phones: `uv run python scripts/rehearse_real_whatsapp.py` must print `REHEARSAL PASS`.
5. On `/desk`: **Real WhatsApp** → enter both numbers → **Open the desk**. The desk answers only these two numbers; any other chat on your account is ignored.
6. Film: the seller sends "Namaste ji", shares the `.zip` and the `.csv` to *SMA Hisaab Desk*, and sends "ho gaya". When the card arrives, the seller types the buyer's number. The buyer shares `statement_to_panel.txt` and sends "हो गया". Then answer the questions as in the shot list: the seller's first answer is a voice note; type "Haan" when the number is read back.
7. If anything stalls, the timeline in the centre says why; press **Restart** and redo the shot.

**SIE cost of one real take:** about 10 new calls (Whisper on the live voice note, glosses and drafts for any
new wording); everything else comes from the cache.

---

## 5. Deck (10 slides) — built: `docs/deck.html`, `docs/Who_Owes_What_Deck.pdf`

One idea per slide, a headline that is a sentence, one picture. Model names live only on slide 8.

1. **Who Owes What — forward the fight, get the hisaab back.** "One WhatsApp number for a trade association's dispute desk." Hero: the desk screen, two phones and the hisaab card.
2. **3,000 complaints. 20 resolved.** FOSTTA's first month; SMA 515 of 1,735 in six months. Collage of chats, voice notes, bill photos.
3. **The bottleneck is reading, not deciding.** One dispute = 46 pieces of evidence (chat, 2 Hindi voice notes, 8 bill/bilty photos, 10 bank rows) for a ₹42,588 gap.
4. **Forward the fight.** Seller phone: chat export in → hisaab card (image) back in Hinglish within seconds. No app, no form.
5. **It hears the other side.** Buyer invited in Hindi, sends their side; two-sided card: claimed ₹4,16,700 → agreed ₹3,74,112 · in dispute ₹42,588, every rupee cited.
6. **It follows up until it's zero.** ₹42,588 → ₹6,300 → ₹3,150 → ₹0 strip. Callouts: own language · reads numbers back from voice · reminds · a person approves.
7. **A whole week, sorted before the meeting.** Docket board (36 applications). Label synthetic.
8. **Models read. Code counts. Tested by someone else.** Diagram (hear/read/translate → sums and court rules → a person approves) + two proof tiles: real court judgments (blind, 13/20 exact, 0 over) and the field test on disputes written by another model (fill in from `data/field_test_test.json`). One line on SIE models used and dropped.
9. **Who pays and why it's cheap.** Associations already run case desks and recover crores (SMA ~₹8.25 crore in six months). Model cost under ₹1 per dispute (≈600 SIE credits for C1). Pricing per resolved case is a proposal — say so.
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
