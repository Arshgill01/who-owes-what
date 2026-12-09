"""The desk number: a trader forwards a dispute to the association's WhatsApp; the agent does the rest.

    seller → desk   "Namaste" + chat export (.zip/.txt), bill photos/PDFs, bank CSV, voice notes
    desk → seller   ✓ receipts per file, then a hisaab card (image) built from the evidence, in their language
    desk → seller   "What is <buyer>'s WhatsApp number?"
    desk → buyer    who filed, the card, "send your side (receipts, a line, a voice note)"
    desk → both     merged two-sided card; then the follow-up agent asks one question at a time
                    until the dispute is zero, and a case officer approves the final account.

Models only read (OCR, speech, extraction: `ingest.pipeline`); the card's numbers come from
`ledger.compile` + `ledger.engine` (plain Python). Every message the desk writes here is a fixed
template in the party's language. Files are kept under `data/intake/<filing>/` (git-ignored).

Safety: with a real WhatsApp transport the desk answers only numbers on an allowlist (consenting test
phones), and it messages a buyer only if that number is on the list too. Nothing that commits money is
sent here; the hand-over goes to `FollowUpRun`, which waits for a person to approve.
"""
from __future__ import annotations

import json
import hashlib
import re
import shutil
import threading
import time
import zipfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from ..ingest.whatsapp import load_export, parse_text
from .card import inr, render_card

# ── what the desk says (fixed templates; {placeholders} filled from the ledger / file counts) ──────
M: dict[str, dict[str, str]] = {
    "welcome": {
        "hinglish": "Namaste 🙏 Main {desk} ka hisaab sahayak hoon (ek AI assistant).\nKisi party se bill ya payment ka jhagda hai? Yahan bhejiye:\n1️⃣ Uss party ki WhatsApp chat — chat kholiye → ⋮ → More → *Export chat* → *Include media*\n2️⃣ Bill, bilty, payment ki photo ya PDF, bank statement (agar ho)\nSab bhejne ke baad *ho gaya* likhiye. Paise ka koi bhi faisla panch officer ki manzoori ke bina final nahi hota.",
        "hindi": "नमस्ते 🙏 मैं {desk} का हिसाब सहायक हूँ (एक AI सहायक)।\nकिसी पार्टी से बिल या पेमेंट का झगड़ा है? यहाँ भेजिए:\n1️⃣ उस पार्टी की WhatsApp चैट — चैट खोलिए → ⋮ → More → *Export chat* → *Include media*\n2️⃣ बिल, बिल्टी, पेमेंट की फ़ोटो या PDF, बैंक स्टेटमेंट (अगर हो)\nसब भेजने के बाद *हो गया* लिखिए। पैसे का कोई भी फ़ैसला पंच अधिकारी की मंज़ूरी के बिना अंतिम नहीं होता।",
        "gujarati": "નમસ્તે 🙏 હું {desk} નો હિસાબ સહાયક છું (એક AI સહાયક).\nકોઈ પાર્ટી સાથે બિલ કે પેમેન્ટનો ઝઘડો છે? અહીં મોકલો:\n1️⃣ એ પાર્ટીની WhatsApp ચેટ — ચેટ ખોલો → ⋮ → More → *Export chat* → *Include media*\n2️⃣ બિલ, બિલ્ટી, પેમેન્ટનો ફોટો કે PDF, બેંક સ્ટેટમેન્ટ (હોય તો)\nબધું મોકલ્યા પછી *થઈ ગયું* લખો. પૈસાનો કોઈ પણ નિર્ણય પંચ અધિકારીની મંજૂરી વગર અંતિમ નથી.",
        "english": "Hello 🙏 I am the accounts assistant (an AI) for {desk}.\nIn a dispute with a party over a bill or payment? Send here:\n1️⃣ Your WhatsApp chat with them — open the chat → ⋮ → More → *Export chat* → *Include media*\n2️⃣ Photos or PDFs of bills, bilties, payments, and a bank statement if you have one\nType *done* when you have sent everything. No money decision is final until the panel officer approves it.",
    },
    "got_chat": {
        "hinglish": "✓ Chat mili: *{who}* ke saath — {n} messages, {v} voice notes, {p} photos.",
        "hindi": "✓ चैट मिली: *{who}* के साथ — {n} मैसेज, {v} वॉइस नोट, {p} फ़ोटो।",
        "gujarati": "✓ ચેટ મળી: *{who}* સાથે — {n} મેસેજ, {v} વૉઇસ નોટ, {p} ફોટા.",
        "english": "✓ Chat received: with *{who}* — {n} messages, {v} voice notes, {p} photos.",
    },
    "got_file": {
        "hinglish": "✓ Mila: {what}", "hindi": "✓ मिला: {what}", "gujarati": "✓ મળ્યું: {what}", "english": "✓ Received: {what}",
    },
    "noted": {
        "hinglish": "✓ Aapki baat note kar li.", "hindi": "✓ आपकी बात नोट कर ली।", "gujarati": "✓ તમારી વાત નોંધી લીધી.", "english": "✓ Noted.",
    },
    "dupe": {
        "hinglish": "Ye file pehle hi mil chuki hai, dobara nahi gini jayegi.", "hindi": "यह फ़ाइल पहले ही मिल चुकी है, दोबारा नहीं गिनी जाएगी।",
        "gujarati": "આ ફાઇલ પહેલેથી મળી ગઈ છે, ફરી ગણાશે નહીં.", "english": "Already have this file; it won't be counted twice.",
    },
    "need_more": {
        "hinglish": "Abhi tak koi chat, bill ya baat nahi mili. Pehle chat export ya bill ki photo bhejiye.",
        "hindi": "अभी तक कोई चैट, बिल या बात नहीं मिली। पहले चैट एक्सपोर्ट या बिल की फ़ोटो भेजिए।",
        "gujarati": "હજી સુધી કોઈ ચેટ, બિલ કે વાત મળી નથી. પહેલા ચેટ એક્સપોર્ટ અથવા બિલનો ફોટો મોકલો.",
        "english": "Nothing received yet. Please send the chat export or a photo of the bill first.",
    },
    "reading": {
        "hinglish": "🧾 Shuru kar diya: {what}. Thodi der lagegi.",
        "hindi": "🧾 शुरू कर दिया: {what}। थोड़ी देर लगेगी।",
        "gujarati": "🧾 શરૂ કરી દીધું: {what}. થોડી વાર લાગશે.",
        "english": "🧾 Started: {what}. This takes a moment.",
    },
    "card_seller": {
        "hinglish": "Aapka hisaab card upar hai.\nKul daava *{claimed}*. Chat ke hisaab se {buyer} *{agreed}* maante dikhte hain; *{open}* abhi khula hai.{held}\nAb {buyer} ki taraf ki baat sunna zaroori hai. Unka *WhatsApp number* bhejiye (unhe bataya jayega ki arzi aapne di hai).",
        "hindi": "आपका हिसाब कार्ड ऊपर है।\nकुल दावा *{claimed}*। चैट के हिसाब से {buyer} *{agreed}* मानते दिखते हैं; *{open}* अभी खुला है।{held}\nअब {buyer} की तरफ़ की बात सुनना ज़रूरी है। उनका *WhatsApp नंबर* भेजिए (उन्हें बताया जाएगा कि अर्ज़ी आपने दी है)।",
        "gujarati": "તમારું હિસાબ કાર્ડ ઉપર છે.\nકુલ દાવો *{claimed}*. ચેટ પ્રમાણે {buyer} *{agreed}* માનતા દેખાય છે; *{open}* હજી ખુલ્લું છે.{held}\nહવે {buyer} ની બાજુ સાંભળવી જરૂરી છે. એમનો *WhatsApp નંબર* મોકલો (એમને જણાવાશે કે અરજી તમે કરી છે).",
        "english": "Your account card is above.\nClaimed *{claimed}*. From the chat, {buyer} appears to accept *{agreed}*; *{open}* is still open.{held}\nNow we need {buyer}'s side. Please send their *WhatsApp number* (they will be told you filed this).",
    },
    "held_note": {
        "hinglish": "\n*{held}* niyam se roka hai (jaise sign ki hui bilty nahi).",
        "hindi": "\n*{held}* नियम से रोका है (जैसे साइन की हुई बिल्टी नहीं)।",
        "gujarati": "\n*{held}* નિયમથી રોકાયેલ છે (જેમ કે સહી કરેલી બિલ્ટી નથી).",
        "english": "\n*{held}* is held by a rule (e.g. no signed delivery receipt).",
    },
    "bad_number": {
        "hinglish": "Ye number samajh nahi aaya. 10 ankon ka mobile number bhejiye, jaise 98250 12345.",
        "hindi": "यह नंबर समझ नहीं आया। 10 अंकों का मोबाइल नंबर भेजिए, जैसे 98250 12345।",
        "gujarati": "આ નંબર સમજાયો નહીં. 10 અંકનો મોબાઇલ નંબર મોકલો, જેમ કે 98250 12345.",
        "english": "I couldn't read that number. Please send a 10-digit mobile number, e.g. 98250 12345.",
    },
    "not_allowed": {
        "hinglish": "Ye number is test desk ki list mein nahi hai, isliye main unhe message nahi karunga. Case officer se number list mein judwaiye.",
        "hindi": "यह नंबर इस टेस्ट डेस्क की सूची में नहीं है, इसलिए मैं उन्हें मैसेज नहीं करूँगा। केस अधिकारी से नंबर सूची में जुड़वाइए।",
        "gujarati": "આ નંબર આ ટેસ્ટ ડેસ્કની યાદીમાં નથી, એટલે હું એમને મેસેજ નહીં કરું. કેસ અધિકારી પાસે નંબર યાદીમાં ઉમેરાવો.",
        "english": "That number is not on this test desk's list, so I won't message it. Ask the case officer to add it.",
    },
    "invited": {
        "hinglish": "✓ {buyer} ko message bhej diya. Unka jawab aate hi bataunga.",
        "hindi": "✓ {buyer} को मैसेज भेज दिया। उनका जवाब आते ही बताऊँगा।",
        "gujarati": "✓ {buyer} ને મેસેજ મોકલી દીધો. એમનો જવાબ આવતાં જ જણાવીશ.",
        "english": "✓ Messaged {buyer}. I'll update you when they reply.",
    },
    "invite": {
        "hinglish": "Namaste {buyer} ji 🙏 Main {desk} ka hisaab sahayak hoon (ek AI assistant).\n*{seller}* ne aapke saath bill ke hisaab ke baare mein {desk} mein arzi di hai — kul daava *{claimed}*. Unke saboot se bana card upar hai.\nAapki taraf ki baat bhi utni hi zaroori hai: payment ki receipt, bill, ya bas ek line / voice note mein bataiye kya sahi nahi hai. Sab bhejne ke baad *ho gaya* likhiye.\nPaise ka koi bhi faisla panch officer ki manzoori ke bina final nahi hota.",
        "hindi": "नमस्ते {buyer} जी 🙏 मैं {desk} का हिसाब सहायक हूँ (एक AI सहायक)।\n*{seller}* ने आपके साथ बिल के हिसाब के बारे में {desk} में अर्ज़ी दी है — कुल दावा *{claimed}*। उनके सबूत से बना कार्ड ऊपर है।\nआपकी तरफ़ की बात भी उतनी ही ज़रूरी है: पेमेंट की रसीद, बिल, या बस एक लाइन / वॉइस नोट में बताइए क्या सही नहीं है। सब भेजने के बाद *हो गया* लिखिए।\nपैसे का कोई भी फ़ैसला पंच अधिकारी की मंज़ूरी के बिना अंतिम नहीं होता।",
        "gujarati": "નમસ્તે {buyer} જી 🙏 હું {desk} નો હિસાબ સહાયક છું (એક AI સહાયક).\n*{seller}* એ તમારી સાથેના બિલના હિસાબ વિશે {desk} માં અરજી કરી છે — કુલ દાવો *{claimed}*. એમના પુરાવાથી બનેલું કાર્ડ ઉપર છે.\nતમારી બાજુ પણ એટલી જ જરૂરી છે: પેમેન્ટની રસીદ, બિલ, અથવા એક લાઇન / વૉઇસ નોટમાં જણાવો શું સાચું નથી. બધું મોકલ્યા પછી *થઈ ગયું* લખો.\nપૈસાનો કોઈ પણ નિર્ણય પંચ અધિકારીની મંજૂરી વગર અંતિમ નથી.",
        "english": "Hello {buyer} 🙏 I am the accounts assistant (an AI) for {desk}.\n*{seller}* has filed a dispute about your account with {desk} — total claim *{claimed}*. The card above is built from their evidence.\nYour side matters just as much: send payment receipts, bills, or just tell me in one line or a voice note what is wrong. Type *done* when finished.\nNo money decision is final until the panel officer approves it.",
    },
    "still_there": {
        "hinglish": "Kuch aur bhejna hai? Nahi to *ho gaya* likhiye.",
        "hindi": "कुछ और भेजना है? नहीं तो *हो गया* लिखिए।",
        "gujarati": "બીજું કંઈ મોકલવું છે? નહીં તો *થઈ ગયું* લખો.",
        "english": "Anything else to send? If not, type *done*.",
    },
    "merged_seller": {
        "hinglish": "{buyer} ne apni taraf ki baat bhej di ✅ Dono taraf se bana naya card upar hai: *{agreed}* par dono raazi, *{open}* khula.\nAb main khule hisse par dono se ek-ek chhota sawaal poochunga.",
        "hindi": "{buyer} ने अपनी तरफ़ की बात भेज दी ✅ दोनों तरफ़ से बना नया कार्ड ऊपर है: *{agreed}* पर दोनों राज़ी, *{open}* खुला।\nअब मैं खुले हिस्से पर दोनों से एक-एक छोटा सवाल पूछूँगा।",
        "gujarati": "{buyer} એ પોતાની બાજુ મોકલી ✅ બંને બાજુથી બનેલું નવું કાર્ડ ઉપર છે: *{agreed}* પર બંને સહમત, *{open}* ખુલ્લું.\nહવે ખુલ્લા ભાગ પર બંનેને એક-એક નાનો પ્રશ્ન પૂછીશ.",
        "english": "{buyer} has sent their side ✅ The new card above uses both sides: both agree on *{agreed}*, *{open}* is open.\nI'll now ask each of you one short question at a time about the open part.",
    },
    "merged_buyer": {
        "hinglish": "Dhanyavaad 🙏 Aapki baat case mein jud gayi. Dono taraf se bana card upar hai. Ab khule hisse par ek-ek chhota sawaal aayega.",
        "hindi": "धन्यवाद 🙏 आपकी बात केस में जुड़ गई। दोनों तरफ़ से बना कार्ड ऊपर है। अब खुले हिस्से पर एक-एक छोटा सवाल आएगा।",
        "gujarati": "આભાર 🙏 તમારી વાત કેસમાં ઉમેરાઈ ગઈ. બંને બાજુથી બનેલું કાર્ડ ઉપર છે. હવે ખુલ્લા ભાગ પર એક-એક નાનો પ્રશ્ન આવશે.",
        "english": "Thank you 🙏 Your side is now in the case. The card above uses both sides. Short questions about the open part will follow.",
    },
    "buyer_silent": {
        "hinglish": "{buyer} ne abhi tak jawab nahi diya. Hisaab aapke saboot par aage badhega; unke jawab baaki hisse panch panel ke saamne jayenge.",
        "hindi": "{buyer} ने अभी तक जवाब नहीं दिया। हिसाब आपके सबूत पर आगे बढ़ेगा; उनके जवाब बाकी हिस्से पंच पैनल के सामने जाएँगे।",
        "gujarati": "{buyer} એ હજી જવાબ આપ્યો નથી. હિસાબ તમારા પુરાવા પર આગળ વધશે; એમના બાકી જવાબના ભાગ પંચ પેનલ સામે જશે.",
        "english": "{buyer} hasn't replied yet. The account goes ahead on your evidence; the parts awaiting their answer go to the panel.",
    },
    "cannot_read": {
        "hinglish": "Maaf kijiye, ye files abhi padh nahi paaya ({why}). Case officer ko bata diya hai; wo aapse sampark karenge.",
        "hindi": "माफ़ कीजिए, ये फ़ाइलें अभी पढ़ नहीं पाया ({why})। केस अधिकारी को बता दिया है; वो आपसे संपर्क करेंगे।",
        "gujarati": "માફ કરશો, આ ફાઇલો હમણાં વાંચી શક્યો નહીં ({why}). કેસ અધિકારીને જણાવ્યું છે; તેઓ તમારો સંપર્ક કરશે.",
        "english": "Sorry, I couldn't read these files right now ({why}). The case officer has been told and will contact you.",
    },
}
WHAT = {  # what a received file is, per language
    "photo": {"hinglish": "photo (bill/bilty padhunga)", "hindi": "फ़ोटो (बिल/बिल्टी पढ़ूँगा)", "gujarati": "ફોટો (બિલ/બિલ્ટી વાંચીશ)", "english": "photo (I'll read the bill/bilty)"},
    "pdf": {"hinglish": "PDF", "hindi": "PDF", "gujarati": "PDF", "english": "PDF"},
    "bank": {"hinglish": "bank statement", "hindi": "बैंक स्टेटमेंट", "gujarati": "બેંક સ્ટેટમેન્ટ", "english": "bank statement"},
    "voice": {"hinglish": "voice note", "hindi": "वॉइस नोट", "gujarati": "વૉઇસ નોટ", "english": "voice note"},
    "statement": {"hinglish": "likhit bayaan", "hindi": "लिखित बयान", "gujarati": "લેખિત નિવેદન", "english": "written statement"},
}

DONE_RX = re.compile(r"^\s*(?:ho\s*gaya|hogaya|ho\s*gya|done|bas|ok\s*done|हो\s*गया|बस|થઈ\s*ગયું|થઇ\s*ગયું|પૂરું|bas\s*itna)\s*[.!🙏✅]*\s*$", re.I)
GREETING_RX = re.compile(r"^\s*(?:hi+|hello|hey|namaste|namaskar|jai\s*shree\s*krishna|ram\s*ram|नमस्ते|नमस्कार|નમસ્તે|જય\s*શ્રી\s*કૃષ્ણ)(?:\s+(?:ji|jee|bhai|sir|saheb|sahab|जी|भाई|જી|ભાઈ))*[\s!.,🙏]*$", re.I)
TRADE_RX = re.compile(r"\d|bill|payment|paisa|maal|rate|return|wapas|bilty|baaki|hisaab|बिल|पेमेंट|माल|रेट|वापस|हिसाब|બિલ|પેમેન્ટ|માલ|ભાવ|હિસાબ", re.I)
_GUJ, _DEV = re.compile(r"[઀-૿]"), re.compile(r"[ऀ-ॿ]")
AUDIO_EXT = (".opus", ".ogg", ".m4a", ".mp3", ".aac", ".wav")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp")


def t(key: str, lang: str, **kw: Any) -> str:
    d = M[key]
    return (d.get(lang) or d["hinglish"]).format(**kw)


def lang_of(text: str, default: str = "hinglish") -> str:
    if _GUJ.search(text):
        return "gujarati"
    dev, latin = len(_DEV.findall(text)), len(re.findall(r"[A-Za-z]", text))
    if dev and dev >= 2 * latin:
        return "hindi"
    if re.search(r"\b(?:hello|please|dispute|payment pending|regarding)\b", text, re.I) and not re.search(r"\b(?:hai|ji|kya|nahi|bhai)\b", text, re.I):
        return "english"
    return default


def phone(text: str) -> str | None:
    """An Indian mobile number in the text, normalised to 91XXXXXXXXXX, else None."""
    digits = re.sub(r"\D", "", text)
    if len(digits) == 10 and digits[0] in "6789":
        return "91" + digits
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return digits
    if len(digits) == 11 and digits.startswith("0") and digits[1] in "6789":
        return "91" + digits[1:]
    return None


def _safe_name(name: str) -> str:
    name = Path(name).name
    return re.sub(r"[^\w.\- ()]+", "_", name)[:120] or "file"


# ── state ──────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class Party:
    role: str
    address: str
    name: str
    language: str = "hinglish"
    last_seen: float = 0.0
    last_input: float = 0.0
    received: list[str] = field(default_factory=list)   # what they sent, for the officer
    inside: dict[str, int] = field(default_factory=dict)  # voice notes / photos inside forwarded chats
    nudged: bool = False
    seen: set[str] = field(default_factory=set)            # sha256 of files already received


@dataclass
class Filing:
    id: str
    case_dir: Path
    seller: Party
    buyer: Party | None = None
    buyer_hint: str = ""                  # the other party's name, from the chat export
    seller_firm: str = ""
    buyer_firm: str = ""
    stage: str = "collecting"             # collecting | reading | awaiting_number | buyer_collecting | merging | handed_over | failed
    events: list[dict[str, Any]] = field(default_factory=list)
    hisaab: dict[str, int] = field(default_factory=dict)
    cards: list[str] = field(default_factory=list)
    case_id: str | None = None
    invited_at: float = 0.0
    buyer_lang: str = "hinglish"
    error: str = ""

    def party(self, role: str) -> Party | None:
        return self.seller if role == "seller" else self.buyer


class IntakeDesk:
    def __init__(
        self,
        transport: Any,
        *,
        desk_name: str,
        workdir: Path,
        ingest: Callable[[Path], list[dict[str, Any]]],
        compile_records: Callable[[list[dict[str, Any]]], Any],
        on_ready: Callable[[Filing, list[dict[str, Any]], Any], str],
        allowlist: set[str] | None = None,
        demo: bool = False,
        transcribe: Callable[[str], str] | None = None,
        idle_s: float = 40.0,
        buyer_wait_s: float = 240.0,
        render: Callable[..., Path | None] = render_card,
        background: bool = True,
    ) -> None:
        self.transport = transport
        self.desk = desk_name
        self.workdir = Path(workdir)
        self.ingest = ingest
        self.compile = compile_records
        self.on_ready = on_ready
        self.allow = {phone(a) or re.sub(r"\D", "", a) for a in allowlist} if allowlist is not None else None
        self.demo = demo
        self.transcribe = transcribe
        self.idle_s = idle_s
        self.buyer_wait_s = buyer_wait_s
        self.render = render
        self.background = background
        self.started = time.time()
        self.filings: dict[str, Filing] = {}
        self.by_address: dict[str, str] = {}
        self._lock = threading.RLock()
        self._n = 0
        self.active = True

    # -- plumbing -----------------------------------------------------------------------------------
    @staticmethod
    def _key(address: str) -> str:
        """One identity per phone: '9198…' typed by the seller and '9198…@s.whatsapp.net' reported by WhatsApp match."""
        if address.startswith("sim-"):
            return address
        digits = re.sub(r"\D", "", address.split("@")[0])
        return phone(digits) or digits or address

    def _allowed(self, address: str) -> bool:
        return self.allow is None or address.startswith("sim-") or self._key(address) in self.allow

    def _log(self, f: Filing, kind: str, *, role: str | None = None, direction: str = "system", text: str = "", **extra: Any) -> None:
        f.events.append({"ts": time.time(), "kind": kind, "role": role, "direction": direction, "text": text, **extra})

    def _say(self, f: Filing, role: str, key: str, *, en: dict[str, Any] | None = None, **kw: Any) -> None:
        """Send one templated message; `en` overrides fields for the English gloss shown to the officer."""
        p = f.party(role)
        assert p is not None
        text = t(key, p.language, desk=self.desk, **kw)
        self.transport.send_text(p.address, text)
        gloss = t(key, "english", desk=self.desk, **{**kw, **(en or {})}) if p.language != "english" else None
        self._log(f, key, role=role, direction="out", text=text, gloss=gloss)

    def _send_card(self, f: Filing, role: str, *, two_sided: bool) -> None:
        p = f.party(role)
        assert p is not None
        h = f.hisaab_obj  # type: ignore[attr-defined]
        seller = f.seller_firm or f.seller.name
        buyer = f.buyer_firm or (f.buyer.name if f.buyer else f.buyer_hint) or "—"
        png = self.render(h, language=p.language, desk=self.desk, seller=seller, buyer=buyer,
                          ref=f"{f.id.upper()} · {len(h.items)} bills", two_sided=two_sided, demo=self.demo)
        if png is None:
            return
        f.cards.append(str(png))
        sender = getattr(self.transport, "send_image", None)
        if sender:
            sender(p.address, Path(png), "")
        self._log(f, "card", role=role, direction="out", image=Path(png).name, two_sided=two_sided)

    # -- the loop -----------------------------------------------------------------------------------
    def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            if not self.active:
                return
            for addr in self.transport.senders(self.started):
                if self._key(addr) not in self.by_address and self._allowed(addr):
                    self._new_filing(addr, now)
            for f in list(self.filings.values()):
                if f.stage in ("handed_over", "failed", "reading", "merging"):
                    continue
                for role in ("seller", "buyer"):
                    p = f.party(role)
                    if p is None:
                        continue
                    for m in self.transport.poll(p.address, p.last_seen):
                        p.last_seen = max(p.last_seen, m.ts)
                        self._handle(f, role, m, now)
                self._timers(f, now)

    def _new_filing(self, addr: str, now: float) -> None:
        self._n += 1
        fid = f"intake_{time.strftime('%Y%m%d_%H%M%S')}_{self._n}"
        f = Filing(fid, self.workdir / fid, Party("seller", addr, "", last_seen=self.started))
        (f.case_dir / "seller").mkdir(parents=True, exist_ok=True)
        first = self.transport.poll(addr, self.started)
        f.seller.language = lang_of(" ".join(m.text for m in first[:3] if m.text))
        self.filings[fid] = f
        self.by_address[self._key(addr)] = fid
        self._log(f, "filing_opened", text=f"New filing from {addr[-4:].rjust(len(addr), '•')}")
        self._say(f, "seller", "welcome")

    def _handle(self, f: Filing, role: str, m: Any, now: float) -> None:
        p = f.party(role)
        assert p is not None
        media = getattr(m, "media_path", None)
        fname = getattr(m, "filename", None) or (Path(media).name if media else None)
        self._log(f, "message", role=role, direction="in", text=m.text, file=fname, from_voice=bool(m.audio_path))
        if f.stage == "awaiting_number" and role == "seller":
            self._take_number(f, m.text or "", now)
            return
        collecting = (role == "seller" and f.stage == "collecting") or (role == "buyer" and f.stage == "buyer_collecting")
        if not collecting:
            return
        root = f.case_dir / role
        root.mkdir(parents=True, exist_ok=True)
        if m.audio_path or media:
            self._save_file(f, role, Path(m.audio_path or media), fname or "file", voice=bool(m.audio_path))
            p.last_input = now
            if m.text and not DONE_RX.match(m.text):
                self._save_statement(f, role, m.text)
            return
        text = (m.text or "").strip()
        if not text:
            return
        if DONE_RX.match(text):
            if not p.received:
                self._say(f, role, "need_more")
                return
            self._start_read(f, role)
            return
        if GREETING_RX.match(text) or (len(text) < 40 and not TRADE_RX.search(text)):
            return  # chit-chat is not evidence
        self._save_statement(f, role, text)
        p.last_input = now
        self._say(f, role, "noted")

    def _save_statement(self, f: Filing, role: str, text: str) -> None:
        p = f.party(role)
        assert p is not None
        path = f.case_dir / role / "statement_whatsapp.txt"
        with path.open("a", encoding="utf-8") as fh:
            fh.write(text.strip() + "\n")
        if "statement" not in p.received:
            p.received.append("statement")
        if len(text.strip()) >= 40:  # answer in the language they actually write in
            p.language = lang_of(text, p.language)

    def _save_file(self, f: Filing, role: str, src: Path, fname: str, *, voice: bool) -> None:
        p = f.party(role)
        assert p is not None
        root = f.case_dir / role
        name = _safe_name(fname)
        ext = Path(name).suffix.lower()
        lang = p.language
        digest = hashlib.sha256(src.read_bytes()).hexdigest()
        if digest in p.seen:  # the same file forwarded twice must not count twice
            self._say(f, role, "dupe")
            return
        p.seen.add(digest)
        if ext == ".zip":
            self._unpack_chat(f, role, src, Path(name).stem)
            return
        if ext == ".txt":
            body = src.read_text(encoding="utf-8", errors="replace")
            msgs = [x for x in parse_text(body) if x.sender]
            if len(msgs) >= 3:  # a chat exported without media
                other = re.sub(r"^WhatsApp Chat (?:with|-)\s*", "", Path(name).stem).strip() or "party"
                folder = root / f"WhatsApp Chat with {other}"
                folder.mkdir(parents=True, exist_ok=True)
                shutil.copy(src, folder / f"WhatsApp Chat with {other}.txt")
                self._ack_chat(f, role, folder, other)
                return
            self._save_statement(f, role, body)
            self._say(f, role, "got_file", what=WHAT["statement"].get(lang, "statement"), en={"what": WHAT["statement"].get("english", "statement")})
            return
        dest = root / name
        if dest.exists():
            dest = root / f"{dest.stem}_{int(time.time() * 1000) % 100000}{dest.suffix}"
        shutil.copy(src, dest)
        kind = "voice" if voice or ext in AUDIO_EXT else "photo" if ext in IMAGE_EXT else "pdf" if ext == ".pdf" else "bank" if ext == ".csv" else None
        if kind is None:
            dest.unlink(missing_ok=True)
            return
        p.received.append(kind)
        self._say(f, role, "got_file", what=WHAT[kind].get(lang) or kind, en={"what": WHAT[kind].get("english") or kind})

    def _unpack_chat(self, f: Filing, role: str, zpath: Path, stem: str) -> None:
        other = re.sub(r"^WhatsApp Chat (?:with|-)\s*", "", stem).strip() or "party"
        folder = f.case_dir / role / f"WhatsApp Chat with {other}"
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zpath) as z:
            total = 0
            for info in z.infolist():
                total += info.file_size
                if total > 200 * 1024 * 1024:
                    raise ValueError("export too large")
                target = (folder / Path(info.filename).name).resolve()
                if info.is_dir() or not target.is_relative_to(folder.resolve()):
                    continue
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
        txts = [x for x in folder.glob("*.txt")]
        if txts and not any(x.name.startswith("WhatsApp Chat") for x in txts):
            txts[0].rename(folder / f"WhatsApp Chat with {other}.txt")  # iOS exports name it _chat.txt
        self._ack_chat(f, role, folder, other)

    def _ack_chat(self, f: Filing, role: str, folder: Path, other: str) -> None:
        p = f.party(role)
        assert p is not None
        try:
            msgs, _ = load_export(folder)
        except (FileNotFoundError, ValueError):
            return
        n = sum(1 for x in msgs if x.sender)
        v = sum(1 for x in msgs if x.kind == "audio")
        ph = sum(1 for x in msgs if x.kind in ("image", "document"))
        p.received.append("chat")
        p.inside["voice"] = p.inside.get("voice", 0) + v
        p.inside["photo"] = p.inside.get("photo", 0) + ph
        if role == "seller" and not f.buyer_hint:
            f.buyer_hint = other
        self._say(f, role, "got_chat", who=other, n=n, v=v, p=ph)

    def _timers(self, f: Filing, now: float) -> None:
        s = f.seller
        if f.stage == "collecting" and s.received and s.last_input and now - s.last_input >= self.idle_s:
            self._start_read(f, "seller")
        if f.stage == "buyer_collecting" and f.buyer:
            b = f.buyer
            if b.received and b.last_input and now - b.last_input >= self.idle_s:
                self._start_read(f, "buyer")
            elif not b.received and now - f.invited_at >= self.buyer_wait_s:
                self._say(f, "seller", "buyer_silent", buyer=f.buyer_firm or b.name)
                self._log(f, "buyer_silent", text="Buyer did not reply; going ahead one-sided.")
                self._start_read(f, "buyer")
            elif b.received and not b.nudged and b.last_input and now - b.last_input >= self.idle_s / 2:
                b.nudged = True
                self._say(f, "buyer", "still_there")

    # -- reading (models read the files; plain code does the sums) ----------------------------------
    def _start_read(self, f: Filing, role: str) -> None:
        f.stage = "reading" if role == "seller" else "merging"
        p = f.party(role)
        assert p is not None
        counts = {k: p.received.count(k) for k in set(p.received)}
        nv = counts.get("voice", 0) + p.inside.get("voice", 0)
        nph = counts.get("photo", 0) + counts.get("pdf", 0) + p.inside.get("photo", 0)
        L = p.language
        bits = []
        if counts.get("chat"):
            bits.append({"hindi": "पूरी चैट", "gujarati": "આખી ચેટ", "english": "the whole chat"}.get(L, "poori chat"))
        if nv:
            bits.append({"hindi": f"{nv} वॉइस नोट सुन रहा हूँ", "gujarati": f"{nv} વૉઇસ નોટ સાંભળી રહ્યો છું", "english": f"listening to {nv} voice notes"}.get(L, f"{nv} voice notes sun raha hoon"))
        if nph:
            bits.append({"hindi": f"{nph} फ़ोटो/बिल पढ़ रहा हूँ", "gujarati": f"{nph} ફોટા/બિલ વાંચી રહ્યો છું", "english": f"reading {nph} photos and bills"}.get(L, f"{nph} photo/bill padh raha hoon"))
        if counts.get("statement") and not counts.get("chat"):
            bits.append({"hindi": "आपका बयान", "gujarati": "તમારું નિવેદન", "english": "your statement"}.get(L, "aapka bayaan"))
        if counts.get("bank"):
            bits.append({"hindi": "बैंक स्टेटमेंट मिला रहा हूँ", "gujarati": "બેંક સ્ટેટમેન્ટ મેળવી રહ્યો છું", "english": "matching the bank statement"}.get(L, "bank statement mila raha hoon"))

        en = []
        if counts.get("chat"):
            en.append("forwarded chat" if counts["chat"] == 1 else f"{counts['chat']} forwarded chats")
        if nv:
            en.append(f"{nv} voice note{'s' * (nv != 1)}")
        if nph:
            en.append(f"{nph} photo{'s' * (nph != 1)} of bills")
        if counts.get("statement"):
            en.append("written statement")
        if counts.get("bank"):
            en.append("bank statement")
        listed = ", ".join(en[:-1]) + f" and {en[-1]}" if len(en) > 1 else (en[0] if en else "messages")
        if role == "seller" or p.received:
            self._say(f, role, "reading", what=", ".join(bits) or "...", en={"what": ", ".join(en) or "your messages"})
        self._log(f, "reading", text=f"Reading the {role}'s {listed}")
        if self.background:
            threading.Thread(target=self._read, args=(f, role), daemon=True).start()
        else:
            self._read(f, role)

    def _read(self, f: Filing, role: str) -> None:
        t0 = time.time()
        try:
            records = self.ingest(f.case_dir)
            (f.case_dir / "evidence.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
            compiled = self.compile(records)
        except Exception as exc:  # noqa: BLE001 - tell the person, flag the officer; never guess
            with self._lock:
                f.stage, f.error = "failed", str(exc)[:300]
                why = "demo mein sirf sample files" if "demo mode" in str(exc) else "padhne mein dikkat"
                self._say(f, role, "cannot_read", why=why)
                self._log(f, "error", text=f.error)
            return
        with self._lock:
            from ..ledger.compile import _identify_roles

            ss, bs, sf, bf = _identify_roles(records)
            f.seller_firm, f.buyer_firm = sf or f.seller_firm, bf or f.buyer_firm
            if role == "seller":
                # how the buyer writes now (their latest real message); if they never wrote, the chat's language
                said = [r.get("text", "") for r in records if r.get("sender") in bs and r.get("kind") in ("message", "voice") and len(r.get("text", "")) >= 20]
                chat = [r.get("text", "") for r in records if r.get("kind") in ("message", "voice")]
                f.buyer_lang = lang_of(said[-1]) if said else lang_of(" ".join(chat[:40])) if chat else "hinglish"
            if not f.seller.name:
                f.seller.name = sf or "Seller"
            h = compiled.hisaab
            f.hisaab_obj = h  # type: ignore[attr-defined]
            f.hisaab = {k: getattr(h, k) for k in ("claimed", "agreed", "in_dispute", "held_by_rule", "unanswered")}
            n_ev = len(records)
            self._log(f, "ledger", text=f"{n_ev} pieces of evidence → ledger in {time.time() - t0:.1f}s", hisaab=dict(f.hisaab),
                      evidence=n_ev, kinds=_kinds(records))
            buyer = f.buyer_firm or f.buyer_hint or "buyer"
            if role == "seller":
                self._send_card(f, "seller", two_sided=False)
                held = t("held_note", f.seller.language, held=inr(h.held_by_rule)) if h.held_by_rule else ""
                self._say(f, "seller", "card_seller", claimed=inr(h.claimed), agreed=inr(h.agreed),
                          open=inr(h.in_dispute + h.unanswered), held=held, buyer=buyer)
                f.stage = "awaiting_number"
                return
            # buyer side read (or buyer silent): two-sided card to both, then hand over
            two = bool(f.buyer and f.buyer.received)
            if two:
                self._send_card(f, "seller", two_sided=True)
                self._say(f, "seller", "merged_seller", buyer=buyer, agreed=inr(h.agreed), open=inr(h.in_dispute + h.unanswered))
                self._send_card(f, "buyer", two_sided=True)
                self._say(f, "buyer", "merged_buyer")
            try:
                f.case_id = self.on_ready(f, records, compiled)
                f.stage = "handed_over"
                self._log(f, "handed_over", text=f"Case {f.case_id} handed to the follow-up agent")
            except Exception as exc:  # noqa: BLE001
                f.stage, f.error = "failed", str(exc)[:300]
                self._log(f, "error", text=f.error)

    def _take_number(self, f: Filing, text: str, now: float) -> None:
        num = phone(text)
        if num is None and text.strip().startswith("sim-"):
            num = text.strip()
        if num is None:
            self._say(f, "seller", "bad_number")
            return
        if not self._allowed(num) or self._key(num) == self._key(f.seller.address):
            self._say(f, "seller", "not_allowed")
            return
        addr = num
        lang = f.buyer_lang
        f.buyer = Party("buyer", addr, f.buyer_firm or f.buyer_hint or "Buyer", lang, last_seen=now)
        self.by_address[self._key(addr)] = f.id
        (f.case_dir / "buyer").mkdir(parents=True, exist_ok=True)
        f.invited_at = now
        f.stage = "buyer_collecting"
        self._send_card(f, "buyer", two_sided=False)
        self._say(f, "buyer", "invite", buyer=f.buyer.name, seller=f.seller_firm or f.seller.name, claimed=inr(f.hisaab.get("claimed", 0)))
        self._say(f, "seller", "invited", buyer=f.buyer.name)
        self._log(f, "buyer_invited", text=f"Invited {f.buyer.name} ({lang})")

    # -- view ---------------------------------------------------------------------------------------
    def to_dict(self, mask: Callable[[str], str] = lambda a: a) -> dict[str, Any]:
        with self._lock:
            out = []
            for f in self.filings.values():
                out.append({
                    "id": f.id, "stage": f.stage, "case_id": f.case_id, "error": f.error,
                    "seller": _pdict(f.seller, mask), "buyer": _pdict(f.buyer, mask) if f.buyer else None,
                    "seller_firm": f.seller_firm, "buyer_firm": f.buyer_firm or f.buyer_hint,
                    "hisaab": f.hisaab, "events": f.events,
                })
            return {"active": self.active, "transport": getattr(self.transport, "name", "sim"), "desk": self.desk,
                    "allowlist": None if self.allow is None else len(self.allow), "filings": out}


def _pdict(p: Party, mask: Callable[[str], str]) -> dict[str, Any]:
    return {"name": p.name, "language": p.language, "address": mask(p.address), "received": p.received}


def _kinds(records: list[dict[str, Any]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in records:
        k = r.get("doc_type") or r.get("kind")
        out[k] = out.get(k, 0) + 1
    return out


def records_of(evidence: list[Any]) -> list[dict[str, Any]]:
    return [asdict(e) if not isinstance(e, dict) else e for e in evidence]
