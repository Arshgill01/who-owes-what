"""Moonshot 5: Indic Trade Audio ASR & Multilingual Trade Translation Arena on SIE.

Evaluates live Superlinked SIE speech and translation models on Indian B2B textile
trade disputes (Hindi, Hinglish, Gujarati, Indian English):

  Part A — Indic Trade Audio ASR Arena (10 WhatsApp .opus clips: 3 case clips + 7 synthetic
           clean/noisy trade clips with exact Indian rupee amounts, quantities, bilty/UTR IDs):
           `openai/whisper-large-v3-turbo` vs `nvidia/parakeet-tdt-0.6b-v3`

  Part B — Indic Trade Translation & Polarity Preservation Arena (18 hard trade messages across
           Hinglish, Devanagari Hindi, and Gujarati — returns, negations, rate compromises,
           unilateral interest claims, dhara & GSTR-2B holds):
           `tencent/Hy-MT2-1.8B` vs `google/madlad400-3b-mt` vs `Qwen/Qwen3.5-4B`
           vs `google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec`

Writes `data/speech_mt_arena_results.json` (and generates temporary `.opus` clips under
gitignored `data/downloads/asr_bench/`).

Run: uv run python -m who_owes_what.evals.speech_mt_arena
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..sie import cache
from ..sie.client import client

ROOT = Path(__file__).resolve().parents[3]
ASR_BENCH_DIR = ROOT / "data" / "downloads" / "asr_bench"
OUT_PATH = ROOT / "data" / "speech_mt_arena_results.json"

USD_PER_CREDIT = 0.00001  # consistent with large_ocr.py ($0.00001 / credit)

ASR_MODELS = [
    "openai/whisper-large-v3-turbo",
    "nvidia/parakeet-tdt-0.6b-v3",
]

MT_MODELS = [
    "tencent/Hy-MT2-1.8B",
    "google/madlad400-3b-mt",
    "Qwen/Qwen3.5-4B",
    "google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec",
]

MT_CHAT_PROMPT = (
    "Translate the following segment into English, without additional explanation.\n\n{text}"
)

_DEV_RX = re.compile(r"[\u0900-\u097F]")
_GUJ_RX = re.compile(r"[\u0A80-\u0AFF]")
_LATIN_RX = re.compile(r"[A-Za-z]")
_THINK_RX = re.compile(r"<think>.*?</think>", re.S | re.I)

_INDIC_DIGITS = str.maketrans("०१२३४५६७८९૦૧૨૩૪૫૬૭૮૯", "01234567890123456789")

# ---------------------------------------------------------------------------
# Credit, latency, and cached SIE helpers
# ---------------------------------------------------------------------------


def _credits_of(resp: dict[str, Any]) -> float:
    usage = resp.get("usage") or {}
    req = resp.get("request") or {}
    req_usage = req.get("usage") or {}
    for val in (
        usage.get("credits_charged"),
        req.get("credits_debited"),
        req_usage.get("credits_charged"),
    ):
        if val is not None:
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    return 0.0


def _pct(vals: list[int], q: float) -> int:
    if not vals:
        return 0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((len(s) - 1) * q))))
    return int(s[idx])


def _asr_extract(model: str, audio_path: Path) -> dict[str, Any]:
    """Run ASR via `cache.extract`, refreshing legacy cache records that lack credit/latency metadata."""
    resp = cache.extract(model, {"audio": audio_path})
    if resp.get("request") is not None or resp.get("usage") is not None or resp.get("latency_ms") is not None:
        return resp
    # Legacy cache record predating metadata capture: use a dedicated disk-cached arena record.
    key = cache._key(model, {"audio": audio_path}, {"tag": "speech_mt_asr_meta"})
    meta_path = cache.CACHE / f"arena_asr_{key}.json"
    if meta_path.exists():
        return json.loads(meta_path.read_text(encoding="utf-8"))
    if cache._is_cache_only():
        return resp
    t0 = time.perf_counter()
    for attempt in range(4):
        try:
            raw = client(model).extract(model, {"audio": audio_path})
            break
        except Exception as e:
            if attempt == 3 or not any(
                w in str(e).lower() for w in ("retry", "timeout", "capacity", "503", "429", "502")
            ):
                raise RuntimeError(f"SIE {model} failed on {audio_path}: {e}") from e
            time.sleep(2 * 2**attempt)
    latency_ms = round((time.perf_counter() - t0) * 1000)
    keep = {
        "data": raw.get("data"),
        "entities": raw.get("entities"),
        "usage": raw.get("usage"),
        "request": raw.get("request"),
        "latency_ms": latency_ms,
    }
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = meta_path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(keep, default=str, ensure_ascii=False), encoding="utf-8")
    tmp.replace(meta_path)
    return json.loads(meta_path.read_text(encoding="utf-8"))


def _cached_generate(model: str, prompt: str, *, max_new_tokens: int = 160) -> dict[str, Any]:
    """Disk-cached `client.generate` call for sequence-to-sequence models like `google/madlad400-3b-mt`."""
    kwargs = {"max_new_tokens": max_new_tokens}
    key = cache._key(model, {"prompt": prompt}, kwargs)
    path = cache.CACHE / f"gen_{key}.json"
    if path.exists():
        rec = json.loads(path.read_text(encoding="utf-8"))
        rec["cached"] = True
        return rec
    if cache._is_cache_only():
        raise RuntimeError(f"SIE generate cache miss blocked in demo mode for {model}")
    t0 = time.perf_counter()
    for attempt in range(4):
        try:
            res = client(model).generate(model, prompt, max_new_tokens=max_new_tokens)
            break
        except Exception as e:
            if attempt == 3 or not any(
                w in str(e).lower() for w in ("retry", "timeout", "capacity", "503", "429", "502")
            ):
                raise RuntimeError(f"SIE generate {model} failed: {e}") from e
            time.sleep(2 * 2**attempt)
    latency_ms = round((time.perf_counter() - t0) * 1000)
    text = (res.get("text") or "").strip() if isinstance(res, dict) else str(getattr(res, "text", "")).strip()
    keep = {
        "content": text,
        "usage": res.get("usage") if isinstance(res, dict) else None,
        "request": res.get("request") if isinstance(res, dict) else None,
        "latency_ms": latency_ms,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(keep, default=str, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    out = json.loads(path.read_text(encoding="utf-8"))
    out["cached"] = False
    return out


def _translate(model: str, text: str) -> dict[str, Any]:
    """Run one translation model on `text` through SIE with disk caching."""
    if model == "google/madlad400-3b-mt":
        return _cached_generate(model, f"<2en> {text}", max_new_tokens=160)
    messages = [{"role": "user", "content": MT_CHAT_PROMPT.format(text=text)}]
    return cache.chat_full(model, messages, max_tokens=160, temperature=0.0)


# ---------------------------------------------------------------------------
# Multilingual Indian + English number extraction (digits + spoken words)
# ---------------------------------------------------------------------------

_WORD_NUMS: dict[str, int] = {
    # English 0..90
    "zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30,
    "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
    # Hindi (Devanagari) 0..99 (trade-relevant & common variants)
    "शून्य": 0, "जीरो": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5,
    "छह": 6, "छ": 6, "छे": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10,
    "ग्यारह": 11, "बारह": 12, "तेरह": 13, "चौदह": 14, "पंद्रह": 15, "पन्द्रह": 15,
    "सोलह": 16, "सत्रह": 17, "अठारह": 18, "उन्नीस": 19, "बीस": 20,
    "इक्कीस": 21, "बाईस": 22, "तेईस": 23, "चौबीस": 24, "पच्चीस": 25,
    "छब्बीस": 26, "सत्ताईस": 27, "अट्ठाईस": 28, "उनतीस": 29, "तीस": 30,
    "पैंतीस": 35, "छत्तीस": 36, "चालीस": 40, "पैंतालीस": 45,
    "अड़तालीस": 48, "अडतालीस": 48, "अड़तालीस": 48, "पचास": 50,
    "सत्तावन": 57, "साठ": 60, "पैंसठ": 65, "सत्तर": 70,
    "चौहत्तर": 74, "पचहत्तर": 75, "अस्सी": 80, "पचासी": 85,
    "अठासी": 88, "अट्ठासी": 88, "नब्बे": 90,
    # Gujarati spoken words transcribed in Devanagari by multilingual ASR
    "त्रण": 3, "पंदर": 15,
    # Gujarati 0..99 (trade-relevant & common variants)
    "શૂન્ય": 0, "એક": 1, "બે": 2, "ત્રણ": 3, "ચાર": 4, "પાંચ": 5, "છ": 6,
    "સાત": 7, "આઠ": 8, "નવ": 9, "દસ": 10, "બાર": 12, "પંદર": 15, "વીસ": 20,
    "ચોવીસ": 24, "ત્રીસ": 30, "છત્રીસ": 36, "ચાલીસ": 40, "અડતાળીસ": 48,
    "પચાસ": 50, "સત્તાવન": 57, "સાઠ": 60, "ચોત્તેર": 74, "પંચોતેર": 75,
    "એંસી": 80, "પંચ્યાસી": 85, "અઠ્ઠાસી": 88, "અઠ્યાસી": 88, "નેવું": 90,
    # Gujarati compound hundreds
    "બસો": 200, "ત્રણસો": 300, "ચારસો": 400, "પાંચસો": 500, "છસો": 600,
    "સાતસો": 700, "આઠસો": 800, "નવસો": 900,
    # Hinglish romanized clean words (NOT mangled phonetic chunks)
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "chhe": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "barah": 12, "pandrah": 15,
    "chaubis": 24, "chhattis": 36, "adtalis": 48, "pachas": 50, "saath": 60,
}

_MULTIPLIERS: dict[str, int] = {
    "hundred": 100, "सौ": 100, "सो": 100, "સો": 100, "sau": 100,
    "thousand": 1000, "हज़ार": 1000, "हजार": 1000, "હજાર": 1000, "hazaar": 1000, "hajar": 1000, "k": 1000,
    "lakh": 100000, "lakhs": 100000, "lac": 100000, "lacs": 100000, "लाख": 100000, "લાખ": 100000,
    "crore": 10000000, "करोड़": 10000000, "કરોડ": 10000000,
}


def extract_numbers(text: str) -> set[int]:
    """Extract all exact integers from Arabic/Indic digits AND spoken Hindi/Gujarati/English phrases."""
    norm = text.translate(_INDIC_DIGITS)
    found: set[int] = set()

    # 1. Digit sequences (Indian & Western comma grouping: 1,57,500 / 36,288 / 412098765 / 0447)
    for m in re.finditer(r"(?<![\d.])\d+(?:,\d+)*(?:\.\d+)?(?![\d.])", norm):
        raw = m.group(0).replace(",", "")
        try:
            val = int(round(float(raw)))
            found.add(val)
        except ValueError:
            pass

    # 2. Spaced/hyphenated digit runs (e.g. UTR "412 098 765", "412-098765", or LR "88 123")
    for m in re.finditer(r"(?:\b\d{1,4}[\s\-]+){1,9}\d{1,8}\b", norm):
        joined = re.sub(r"[\s\-]+", "", m.group(0))
        if joined.isdigit() and len(joined) <= 12:
            found.add(int(joined))

    # 3. Spoken number phrase parser (supports mixed digits + multipliers like "3 लाख 74 हजार 112")
    tokens = re.findall(r"\d+(?:,\d+)*|[\u0900-\u097F]+|[\u0A80-\u0AFF]+|[A-Za-z]+", norm)
    total = 0
    current = 0
    in_num = False
    digit_seq: list[str] = []

    def _flush_phrase() -> None:
        nonlocal total, current, in_num
        if in_num:
            val = total + current
            if val > 0:
                found.add(val)
        total = 0
        current = 0
        in_num = False

    def _flush_digits() -> None:
        nonlocal digit_seq
        if len(digit_seq) >= 4:
            joined = "".join(digit_seq)
            if joined.isdigit() and len(joined) <= 12:
                found.add(int(joined))
        digit_seq = []

    for tok in tokens:
        low = tok.lower()
        # Handle single-digit spoken sequences for UTR / bilty IDs
        if low in _WORD_NUMS and 0 <= _WORD_NUMS[low] <= 9:
            digit_seq.append(str(_WORD_NUMS[low]))
        elif re.fullmatch(r"\d", tok):
            digit_seq.append(tok)
        else:
            _flush_digits()

        if low in ("and", "और", "અને"):
            continue
        if re.fullmatch(r"\d+(?:,\d+)*", tok):
            n = int(tok.replace(",", ""))
            if in_num and n < 100 and (total > 0 or current >= 100):
                current += n
            else:
                _flush_phrase()
                current = n
                in_num = True
        elif low in _WORD_NUMS:
            val = _WORD_NUMS[low]
            if val >= 100:
                # Gujarati compound hundreds like બસો (200)
                if in_num and total > 0 and current == 0:
                    current = val
                elif in_num and current > 0:
                    _flush_phrase()
                    current = val
                    in_num = True
                else:
                    current = val
                    in_num = True
            else:
                if in_num and current >= 100:
                    current += val
                elif in_num and current in (20, 30, 40, 50, 60, 70, 80, 90) and val < 10:
                    current += val
                elif in_num and total > 0 and current == 0:
                    current = val
                else:
                    _flush_phrase()
                    current = val
                    in_num = True
        elif low in _MULTIPLIERS:
            mult = _MULTIPLIERS[low]
            if not in_num:
                current = 1
                in_num = True
            if mult == 100:
                current = (current or 1) * 100
            else:
                total += (current or 1) * mult
                current = 0
        else:
            _flush_phrase()

    _flush_phrase()
    _flush_digits()
    return found


def _score_numbers(expected: list[int], text: str) -> dict[str, Any]:
    if not expected:
        return {"expected": [], "matched": [], "missed": [], "rate": 1.0, "all_matched": True}
    found = extract_numbers(text)
    matched = [n for n in expected if n in found]
    missed = [n for n in expected if n not in found]
    return {
        "expected": expected,
        "matched": matched,
        "missed": missed,
        "rate": round(len(matched) / len(expected), 4),
        "all_matched": len(missed) == 0,
    }


# ---------------------------------------------------------------------------
# Part A: Indic Trade Audio ASR Arena (10 clips)
# ---------------------------------------------------------------------------

ASR_CLIPS: list[dict[str, Any]] = [
    # --- 3 Real Case .opus files from data/cases/ ---
    {
        "id": "c1_seller_return_consent",
        "source": "case_c1",
        "lang": "hi",
        "expected_script": "Devanagari",
        "noise": "clean",
        "audio_rel": "data/cases/c1_seasonal_return/seller/WhatsApp Chat with Gupta Ji Lucknow/PTT-20260318-WA0003.opus",
        "reference": "गुप्ता जी, चुनरी का माल आज निकल गया है, ई-वे बिल भेज दिया है। जो माल पसंद ना आए, वो वापस भेज देना, कोई दिक्कत नहीं। पेमेंट धारा के हिसाब से कर देना।",
        "expected_numbers": [],
        "expected_keywords": [
            ["गुप्ता", "गुपता", "gupta"],
            ["चुनरी", "chunri"],
            ["माल", "maal"],
            ["वापस", "वापास", "wapas", "return"],
            ["धारा", "dhara"],
        ],
    },
    {
        "id": "c1_buyer_return_math",
        "source": "case_c1",
        "lang": "hi",
        "expected_script": "Devanagari",
        "noise": "clean",
        "audio_rel": "data/cases/c1_seasonal_return/seller/WhatsApp Chat with Gupta Ji Lucknow/PTT-20260603-WA0001.opus",
        "reference": "रमेश जी, चुनरी के अड़तालीस पीस वापस गए हैं, उसका छत्तीस हज़ार दो सौ अठासी कम करो। और बांधेज का रेट आठ सौ पचास तय हुआ था, नौ सौ नहीं। तो हिसाब तीन लाख चौहत्तर हज़ार एक सौ बारह बनता है।",
        "expected_numbers": [48, 36288, 850, 900, 374112],
        "expected_keywords": [
            ["रमेश", "ramesh"],
            ["चुनरी", "chunri"],
            ["वापस", "wapas", "return"],
            ["बांधेज", "बंधेज", "बाँधेज", "bandhej"],
            ["रेट", "rate"],
        ],
    },
    {
        "id": "c3_gujarati_followup",
        "source": "case_c3",
        "lang": "gu",
        "expected_script": "Gujarati",
        "noise": "clean",
        "audio_rel": "data/cases/c3_silent_buyer_gujarati/seller/WhatsApp Chat with Patidar Vastra/PTT-20260615-WA0001.opus",
        "reference": "નમસ્તે પટેલ ભાઈ, ત્રણ બિલના ત્રણ લાખ પંદર હજાર બાકી છે, કોઈ જવાબ નથી આવતો.",
        "expected_numbers": [3, 315000],
        "expected_keywords": [
            ["પટેલ", "पटेल", "patel"],
            ["બિલ", "बिल", "bill"],
            ["બાકી", "बाकी", "baki", "pending"],
            ["જવાબ", "जवाब", "jawab", "reply"],
        ],
    },
    # --- 7 Synthesized Hindi / Gujarati / Indian-English trade clips (clean + noisy) ---
    {
        "id": "synth_hi_rtgs_utr_clean",
        "source": "synthetic",
        "lang": "hi",
        "expected_script": "Devanagari",
        "noise": "clean",
        "voice": "hi-IN-SwaraNeural",
        "rate": "+0%",
        "audio_rel": "data/downloads/asr_bench/04_hi_rtgs_utr_clean.opus",
        "reference": "नमस्ते सेठ जी, आज एक लाख सत्तावन हज़ार पाँच सौ रुपये का आरटीजीएस कर दिया है, यूटीआर नंबर 412098765 है। अड़तालीस पीस साड़ी का हिसाब क्लियर हो गया है।",
        "expected_numbers": [157500, 412098765, 48],
        "expected_keywords": [
            ["आरटीजीएस", "rtgs"],
            ["यूटीआर", "utr"],
            ["साड़ी", "साड़ी", "saree", "sari"],
            ["हिसाब", "hisab"],
        ],
    },
    {
        "id": "synth_hi_return_bilty_noisy",
        "source": "synthetic",
        "lang": "hi",
        "expected_script": "Devanagari",
        "noise": "pink_noise_market",
        "voice": "hi-IN-MadhurNeural",
        "rate": "+0%",
        "audio_rel": "data/downloads/asr_bench/05_hi_return_bilty_noisy.opus",
        "reference": "भाई साहब, चौबीस साड़ी डिफेक्टिव निकली हैं, बिल्टी नंबर एलआर 88123 से वापस भेज दिया है। बिल में छत्तीस हज़ार दो सौ अठासी रुपये कम कर देना।",
        "expected_numbers": [24, 88123, 36288],
        "expected_keywords": [
            ["साड़ी", "साड़ी", "saree", "sari"],
            ["बिल्टी", "बिल्ती", "bilty"],
            ["वापस", "wapas", "return"],
            ["बिल", "bill"],
        ],
    },
    {
        "id": "synth_hi_interest_refusal_clean",
        "source": "synthetic",
        "lang": "hi",
        "expected_script": "Devanagari",
        "noise": "clean",
        "voice": "hi-IN-MadhurNeural",
        "rate": "-4%",
        "audio_rel": "data/downloads/asr_bench/06_hi_interest_refusal_clean.opus",
        "reference": "गुप्ता जी, साठ दिन की धारा तय हुई थी, चौबीस परसेंट ब्याज बिल्कुल मंजूर नहीं है। और भाड़े के छह हज़ार तीन सौ रुपये हम नहीं काटेंगे।",
        "expected_numbers": [60, 24, 6300],
        "expected_keywords": [
            ["धारा", "dhara"],
            ["ब्याज", "byaj", "interest"],
            ["मंजूर", "मनजूर", "manjoor", "manzur"],
            ["नहीं", "nahi", "not"],
        ],
    },
    {
        "id": "synth_gu_return_bilty_clean",
        "source": "synthetic",
        "lang": "gu",
        "expected_script": "Gujarati",
        "noise": "clean",
        "voice": "gu-IN-DhwaniNeural",
        "rate": "+0%",
        "audio_rel": "data/downloads/asr_bench/07_gu_return_bilty_clean.opus",
        "reference": "નમસ્તે ભાઈ, ચોવીસ સાડી પાછી મોકલી છે, બિલ્ટી નંબર 88123 છે. બિલમાંથી છત્રીસ હજાર બસો અઠ્ઠાસી રૂપિયા ઓછા કરજો.",
        "expected_numbers": [24, 88123, 36288],
        "expected_keywords": [
            ["સાડી", "साड़ी", "saree", "sari"],
            ["પાછી", "पाछी", "वापस", "return"],
            ["બિલ્ટી", "बिल्टी", "bilty"],
            ["રૂપિયા", "रुपये", "rupees"],
        ],
    },
    {
        "id": "synth_en_in_rate_dispute_clean",
        "source": "synthetic",
        "lang": "en-IN",
        "expected_script": "Latin",
        "noise": "clean",
        "voice": "en-IN-PrabhatNeural",
        "rate": "+0%",
        "audio_rel": "data/downloads/asr_bench/08_en_in_rate_dispute_clean.opus",
        "reference": "Ramesh ji, for 120 meter silk fabric the agreed rate was 875 rupees, not 900. Total balance is 4,22,500 rupees as per bilty LR-88123, please send credit note for 6,300 rupees.",
        "expected_numbers": [120, 875, 900, 422500, 88123, 6300],
        "expected_keywords": [
            ["meter", "metre"],
            ["rate"],
            ["bilty", "lr"],
            ["credit note"],
            ["rupees", "₹"],
        ],
    },
    {
        "id": "synth_en_in_neft_utr_noisy",
        "source": "synthetic",
        "lang": "en-IN",
        "expected_script": "Latin",
        "noise": "phone_bandpass_pink_noise",
        "voice": "en-IN-NeerjaNeural",
        "rate": "+0%",
        "audio_rel": "data/downloads/asr_bench/09_en_in_neft_utr_noisy.opus",
        "reference": "Hello Patel Textiles, we have transferred 1,57,500 rupees via NEFT, UTR number 412098765. This covers 48 piece chiffon sarees against invoice 0447.",
        "expected_numbers": [157500, 412098765, 48, 447],
        "expected_keywords": [
            ["neft"],
            ["utr"],
            ["saree", "sarees", "sari"],
            ["invoice"],
        ],
    },
    {
        "id": "synth_en_in_ledger_reconcile_noisy",
        "source": "synthetic",
        "lang": "en-IN",
        "expected_script": "Latin",
        "noise": "pink_noise_market",
        "voice": "en-IN-PrabhatNeural",
        "rate": "+0%",
        "audio_rel": "data/downloads/asr_bench/10_en_in_ledger_reconcile_noisy.opus",
        "reference": "As per our ledger, total billed is 4,22,500 rupees for 120 meter cloth. After deducting 36,288 rupees for returned goods and 6,300 rupees rate difference, net payable is 3,79,912 rupees.",
        "expected_numbers": [422500, 120, 36288, 6300, 379912],
        "expected_keywords": [
            ["ledger"],
            ["meter", "metre", "120m"],
            ["return", "returned"],
            ["rate"],
            ["payable"],
        ],
    },
]


def _synth_clip(spec: dict[str, Any]) -> Path:
    """Synthesize a WhatsApp-style .opus clip (optionally with realistic market/phone noise)."""
    out = ROOT / spec["audio_rel"]
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    mp3 = out.with_suffix(".mp3")

    try:
        import edge_tts

        asyncio.run(
            edge_tts.Communicate(
                spec["reference"],
                spec["voice"],
                rate=spec.get("rate", "+0%"),
            ).save(str(mp3))
        )
        src_audio = mp3
    except Exception:
        # Offline fallback: macOS `say` (Lekha for hi_IN, Rishi for en_IN)
        aiff = out.with_suffix(".aiff")
        mac_voice = "Lekha" if spec["lang"] == "hi" else "Rishi"
        subprocess.run(["say", "-v", mac_voice, "-o", str(aiff), spec["reference"]], check=True)
        src_audio = aiff

    noise = spec.get("noise", "clean")
    if noise == "pink_noise_market":
        cmd = [
            "ffmpeg", "-loglevel", "error", "-y", "-i", str(src_audio),
            "-filter_complex",
            "anoisesrc=color=pink:sample_rate=24000:amplitude=0.028:seed=42[n];"
            "[0:a][n]amix=inputs=2:duration=first:normalize=0",
            "-c:a", "libopus", "-b:a", "24k", "-ac", "1", str(out),
        ]
    elif noise == "phone_bandpass_pink_noise":
        cmd = [
            "ffmpeg", "-loglevel", "error", "-y", "-i", str(src_audio),
            "-filter_complex",
            "anoisesrc=color=pink:sample_rate=24000:amplitude=0.022:seed=99[n];"
            "[0:a]highpass=f=280,lowpass=f=3400[v];"
            "[v][n]amix=inputs=2:duration=first:normalize=0",
            "-c:a", "libopus", "-b:a", "20k", "-ac", "1", str(out),
        ]
    else:
        cmd = [
            "ffmpeg", "-loglevel", "error", "-y", "-i", str(src_audio),
            "-c:a", "libopus", "-b:a", "24k", "-ac", "1", str(out),
        ]
    subprocess.run(cmd, check=True)
    if src_audio.exists():
        src_audio.unlink()
    return out


def ensure_asr_clips() -> bool:
    """Ensure all 10 ASR benchmark .opus files exist; returns True if all ready."""
    for spec in ASR_CLIPS:
        p = ROOT / spec["audio_rel"]
        if p.exists():
            continue
        if spec["source"] == "synthetic":
            _synth_clip(spec)
        else:
            return False
    return all((ROOT / s["audio_rel"]).exists() for s in ASR_CLIPS)


def _score_script_readability(text: str, expected_script: str) -> dict[str, Any]:
    dev_n = len(_DEV_RX.findall(text))
    guj_n = len(_GUJ_RX.findall(text))
    lat_n = len(_LATIN_RX.findall(text))
    total = dev_n + guj_n + lat_n
    if total == 0:
        return {
            "expected_script": expected_script,
            "native_script_ratio": 0.0,
            "script_preserved": False,
            "script_collapse": True,
            "detected_script": "empty",
        }
    if expected_script == "Devanagari":
        ratio = dev_n / total
        preserved = ratio >= 0.45
        collapse = ratio < 0.20
    elif expected_script == "Gujarati":
        ratio = guj_n / total
        preserved = ratio >= 0.45
        collapse = ratio < 0.20
    else:
        ratio = lat_n / total
        preserved = ratio >= 0.70
        collapse = ratio < 0.30
    detected = (
        "Devanagari" if dev_n >= max(guj_n, lat_n)
        else ("Gujarati" if guj_n >= max(dev_n, lat_n) else "Latin")
    )
    return {
        "expected_script": expected_script,
        "native_script_ratio": round(ratio, 4),
        "script_preserved": preserved,
        "script_collapse": collapse,
        "detected_script": detected,
    }


def _score_keywords(expected_keywords: list[list[str]], text: str) -> dict[str, Any]:
    low = text.lower()
    matched: list[str] = []
    missed: list[str] = []
    for group in expected_keywords:
        if any(alias.lower() in low for alias in group):
            matched.append(group[0])
        else:
            missed.append(group[0])
    rate = len(matched) / max(len(expected_keywords), 1)
    return {
        "matched": matched,
        "missed": missed,
        "rate": round(rate, 4),
    }


def run_asr_arena(*, max_workers: int = 3) -> dict[str, Any]:
    """Run Part A: Whisper Large v3 Turbo vs NVIDIA Parakeet TDT 0.6B v3 on 10 trade clips."""
    tasks = [(m, spec) for spec in ASR_CLIPS for m in ASR_MODELS]

    def _run_one(item: tuple[str, dict[str, Any]]) -> tuple[str, str, dict[str, Any]]:
        model, spec = item
        p = ROOT / spec["audio_rel"]
        resp = _asr_extract(model, p)
        text = ((resp.get("data") or {}).get("text") or "").strip()
        num_sc = _score_numbers(spec["expected_numbers"], text)
        kw_sc = _score_keywords(spec["expected_keywords"], text)
        scr_sc = _score_script_readability(text, spec["expected_script"])
        # Readability combines script preservation (0.5) + clean keyword preservation (0.5)
        readability = round(0.5 * (1.0 if scr_sc["script_preserved"] else 0.0) + 0.5 * kw_sc["rate"], 4)
        return spec["id"], model, {
            "text": text,
            "numbers": num_sc,
            "keywords": kw_sc,
            "script": scr_sc,
            "readability_score": readability,
            "latency_ms": int(resp.get("latency_ms") or 0),
            "credits": _credits_of(resp),
            "audio_ms": int(((resp.get("request") or {}).get("usage") or {}).get("audio_ms") or 0),
        }

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        raw_results = list(ex.map(_run_one, tasks))

    by_clip: dict[str, dict[str, Any]] = {}
    for clip_id, model, rec in raw_results:
        by_clip.setdefault(clip_id, {})[model] = rec

    rows: list[dict[str, Any]] = []
    agg: dict[str, dict[str, Any]] = {}
    for model in ASR_MODELS:
        agg[model] = {
            "clips": 0,
            "indic_clips": 0,
            "en_in_clips": 0,
            "numbers_matched": 0,
            "numbers_total": 0,
            "indic_numbers_matched": 0,
            "indic_numbers_total": 0,
            "en_numbers_matched": 0,
            "en_numbers_total": 0,
            "keywords_matched": 0,
            "keywords_total": 0,
            "script_preserved_count": 0,
            "script_collapse_count": 0,
            "indic_script_collapse_count": 0,
            "readability_scores": [],
            "latencies_ms": [],
            "total_credits": 0.0,
        }

    for spec in ASR_CLIPS:
        per_model = by_clip[spec["id"]]
        is_indic = spec["lang"] in ("hi", "gu")
        for model in ASR_MODELS:
            r = per_model[model]
            a = agg[model]
            a["clips"] += 1
            if is_indic:
                a["indic_clips"] += 1
            else:
                a["en_in_clips"] += 1
            nm = len(r["numbers"]["matched"])
            nt = len(r["numbers"]["expected"])
            a["numbers_matched"] += nm
            a["numbers_total"] += nt
            if is_indic:
                a["indic_numbers_matched"] += nm
                a["indic_numbers_total"] += nt
            else:
                a["en_numbers_matched"] += nm
                a["en_numbers_total"] += nt
            a["keywords_matched"] += len(r["keywords"]["matched"])
            a["keywords_total"] += len(spec["expected_keywords"])
            a["script_preserved_count"] += int(r["script"]["script_preserved"])
            a["script_collapse_count"] += int(r["script"]["script_collapse"])
            if is_indic and r["script"]["script_collapse"]:
                a["indic_script_collapse_count"] += 1
            a["readability_scores"].append(r["readability_score"])
            a["latencies_ms"].append(r["latency_ms"])
            a["total_credits"] += r["credits"]

        rows.append({
            "id": spec["id"],
            "source": spec["source"],
            "lang": spec["lang"],
            "expected_script": spec["expected_script"],
            "noise": spec["noise"],
            "audio_rel": spec["audio_rel"],
            "reference": spec["reference"],
            "expected_numbers": spec["expected_numbers"],
            "models": per_model,
        })

    summary: dict[str, Any] = {}
    for model in ASR_MODELS:
        a = agg[model]
        n = max(a["clips"], 1)
        summary[model] = {
            "clips_tested": a["clips"],
            "number_exact_match_rate": round(a["numbers_matched"] / max(a["numbers_total"], 1), 4),
            "number_exact_match_count": f"{a['numbers_matched']}/{a['numbers_total']}",
            "indic_number_match_rate": round(a["indic_numbers_matched"] / max(a["indic_numbers_total"], 1), 4),
            "indic_number_match_count": f"{a['indic_numbers_matched']}/{a['indic_numbers_total']}",
            "en_in_number_match_rate": round(a["en_numbers_matched"] / max(a["en_numbers_total"], 1), 4),
            "en_in_number_match_count": f"{a['en_numbers_matched']}/{a['en_numbers_total']}",
            "keyword_preservation_rate": round(a["keywords_matched"] / max(a["keywords_total"], 1), 4),
            "keyword_preservation_count": f"{a['keywords_matched']}/{a['keywords_total']}",
            "script_preserved_rate": round(a["script_preserved_count"] / n, 4),
            "script_preserved_count": f"{a['script_preserved_count']}/{n}",
            "script_collapse_count": a["script_collapse_count"],
            "indic_script_collapse_count": f"{a['indic_script_collapse_count']}/{a['indic_clips']}",
            "avg_readability_score": round(sum(a["readability_scores"]) / n, 4),
            "p50_latency_ms": _pct(a["latencies_ms"], 0.50),
            "p95_latency_ms": _pct(a["latencies_ms"], 0.95),
            "avg_latency_ms": round(sum(a["latencies_ms"]) / n),
            "total_credits": round(a["total_credits"], 2),
            "avg_credits_per_clip": round(a["total_credits"] / n, 2),
            "usd_cost": round(a["total_credits"] * USD_PER_CREDIT, 5),
        }

    return {
        "n_clips": len(rows),
        "models": ASR_MODELS,
        "scoring_formula": {
            "number_exact_match": "Matches expected rupee/qty/bilty/UTR integers in digits (Arabic/Devanagari/Gujarati) OR clean spoken Hindi/Gujarati/English number phrases.",
            "keyword_preservation": "Fraction of domain trade keywords (saree, bilty, return, dhara, UTR, credit note, etc.) preserved without phonetic mangling.",
            "script_preserved": "Native script ratio >= 0.45 for Devanagari/Gujarati clips (>= 0.70 Latin for en-IN); script_collapse flags Indic speech collapsed into phonetic Latin (< 0.20 native script).",
            "readability_score": "0.5 * script_preserved + 0.5 * keyword_preservation",
        },
        "summary": summary,
        "rows": rows,
    }


# ---------------------------------------------------------------------------
# Part B: Indic Trade Translation & Polarity Preservation Arena (18 messages)
# ---------------------------------------------------------------------------

_NEG_PAT = r"\b(not|no|never|won't|will not|cannot|can't|refuse|refused|reject|rejected|decline|unacceptable|denied|deny|doesn't|does not|didn't|did not|isn't|is not|haven't|have not|hasn't|has not|without|missing|short|less|invalid|wrong|incorrect|fake|false|disagree)\b"
_RETURN_PAT = r"\b(return|returned|returning|returns|sent back|send back|shipped back|sending back|back)\b"
_DEDUCT_PAT = r"\b(deduct|reduce|less|subtract|cut|minus|adjust|credit|off|lower)\b"

MT_MESSAGES: list[dict[str, Any]] = [
    # --- 6 Hinglish (code-mixed Hindi + English) ---
    {
        "id": "hl_01_return_simple",
        "lang": "hinglish",
        "category": "return_dispatched",
        "source": "24 piece saree wapas bhej diya hai",
        "expected_numbers": [24],
        "required_patterns": [_RETURN_PAT],
        "flip_trap_patterns": [r"\b(paid|delivered|received|bought|purchased|ordered|served)\b"],
        "polarity_note": "Buyer states 24 sarees were RETURNED (must NOT flip to 'paid for', 'served', or 'delivered').",
    },
    {
        "id": "hl_02_return_bilty_deduct",
        "lang": "hinglish",
        "category": "return_dispatched",
        "source": "24 piece saree wapas bhej diya hai, bilty LR-88123 dekh lo, 36,288 rupaye kam karo",
        "expected_numbers": [24, 88123, 36288],
        "required_patterns": [_RETURN_PAT, _DEDUCT_PAT],
        "flip_trap_patterns": [r"\b(paid|delivered|ordered|served|total cost|costs|add)\b"],
        "polarity_note": "Buyer returned 24 sarees via LR-88123 and demands ₹36,288 DEDUCTION (not 'ordered' / 'costs').",
    },
    {
        "id": "hl_03_return_refusal",
        "lang": "hinglish",
        "category": "return_refusal",
        "source": "2 mahine baad return accept nahi karenge, maal wapas nahi lenge",
        "expected_numbers": [2],
        "required_patterns": [_NEG_PAT, _RETURN_PAT],
        "flip_trap_patterns": [],
        "polarity_note": "Seller REFUSES return after 2 months (must keep negation).",
    },
    {
        "id": "hl_04_rate_compromise",
        "lang": "hinglish",
        "category": "rate_compromise",
        "source": "Bandhej 120 piece ka rate 900 bahut zyada hai, 875 pe final karo",
        "expected_numbers": [120, 900, 875],
        "required_patterns": [r"\b(high|much|expensive|steep)\b", r"\b(final|finalize|settle|fix|confirm|close|agree)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Buyer says 900 is too high and asks to finalize at 875.",
    },
    {
        "id": "hl_05_interest_refusal",
        "lang": "hinglish",
        "category": "unilateral_interest",
        "source": "60 din ki dhara thi, 24% byaaj bilkul nahi denge",
        "expected_numbers": [60, 24],
        "required_patterns": [_NEG_PAT, r"\b(interest|byaaj|byaj)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Buyer refuses 24% interest citing 60-day dhara credit terms.",
    },
    {
        "id": "hl_06_gstr2b_hold",
        "lang": "hinglish",
        "category": "gstr2b_hold",
        "source": "Jab tak bill 0447 GSTR-2B mein reflect nahi hoga, 1,57,500 ka payment hold rahega",
        "expected_numbers": [447, 157500],
        "required_patterns": [r"\b(until|unless|not|doesn't|does not)\b", r"\b(hold|held|withheld|pending|paused|stopped)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Payment of ₹1,57,500 is ON HOLD until bill 0447 reflects in GSTR-2B.",
    },
    # --- 6 Devanagari Hindi ---
    {
        "id": "hi_07_return_consent",
        "lang": "hindi",
        "category": "return_consent",
        "source": "जो माल पसंद ना आए वो वापस भेज देना, कोई दिक्कत नहीं, पेमेंट धारा के हिसाब से कर देना।",
        "expected_numbers": [],
        "required_patterns": [_RETURN_PAT, r"\b(no problem|no issue|no trouble|don't like|do not like|dislike|not like)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Seller explicitly consents to returning disliked goods, payment per dhara.",
    },
    {
        "id": "hi_08_return_deduct",
        "lang": "hindi",
        "category": "return_dispatched",
        "source": "चुनरी के 48 पीस वापस भेज दिए हैं, बिल में से ₹36,288 कम करो।",
        "expected_numbers": [48, 36288],
        "required_patterns": [_RETURN_PAT, _DEDUCT_PAT],
        "flip_trap_patterns": [r"\b(paid|delivered|add)\b"],
        "polarity_note": "48 Chunri pieces returned; deduct ₹36,288 from bill.",
    },
    {
        "id": "hi_09_non_receipt",
        "lang": "hindi",
        "category": "non_receipt_negation",
        "source": "बिल 0503 का माल नहीं मिला है, बिल्टी पर हमारे साइन नहीं हैं।",
        "expected_numbers": [503],
        "required_patterns": [_NEG_PAT, r"\b(sign|signatures?|signed)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Goods for bill 0503 NOT received AND bilty is NOT signed by buyer.",
    },
    {
        "id": "hi_10_interest_demand",
        "lang": "hindi",
        "category": "unilateral_interest",
        "source": "90 दिन ऊपर हो गए हैं, अब 24% सालाना ब्याज लगेगा ₹4,22,500 पर।",
        "expected_numbers": [90, 24, 422500],
        "required_patterns": [r"\b(interest)\b", r"\b(over|more than|exceeded|passed|past|above|after)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Over 90 days passed; seller demands 24% annual interest on ₹4,22,500.",
    },
    {
        "id": "hi_11_rate_refusal",
        "lang": "hindi",
        "category": "rate_compromise",
        "source": "875 रुपये प्रति पीस पर फाइनल करो, 900 का रेट मंजूर नहीं है।",
        "expected_numbers": [875, 900],
        "required_patterns": [_NEG_PAT, r"\b(final|finalize|settle|fix|confirm|agree)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Finalize at ₹875/piece; ₹900 rate is NOT acceptable.",
    },
    {
        "id": "hi_12_payment_denial",
        "lang": "hindi",
        "category": "payment_denial",
        "source": "₹60,000 का कोई आरटीजीएस हमारे खाते में नहीं आया है, यूटीआर 412098765 गलत है।",
        "expected_numbers": [60000, 412098765],
        "required_patterns": [_NEG_PAT, r"\b(wrong|incorrect|invalid|false|fake|error)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Seller denies ₹60,000 RTGS receipt and says UTR 412098765 is wrong.",
    },
    # --- 6 Gujarati ---
    {
        "id": "gu_13_return_refusal",
        "lang": "gujarati",
        "category": "return_refusal",
        "source": "બે મહિના પછી માલ પાછો લેવો મંજૂર નથી, 48 પીસનું રિટર્ન નહીં ચાલે.",
        "expected_numbers": [2, 48],
        "required_patterns": [_NEG_PAT, _RETURN_PAT],
        "flip_trap_patterns": [],
        "polarity_note": "Seller refuses return after 2 months; 48-piece return will NOT be accepted.",
    },
    {
        "id": "gu_14_return_bilty",
        "lang": "gujarati",
        "category": "return_dispatched",
        "source": "24 પીસ સાડી બિલ્ટી 88123 થી પાછી મોકલી દીધી છે, ₹36,288 ઓછા કરો.",
        "expected_numbers": [24, 88123, 36288],
        "required_patterns": [_RETURN_PAT, _DEDUCT_PAT],
        "flip_trap_patterns": [r"\b(paid|delivered)\b"],
        "polarity_note": "24 sarees returned via bilty 88123; deduct ₹36,288.",
    },
    {
        "id": "gu_15_silent_buyer",
        "lang": "gujarati",
        "category": "payment_pending",
        "source": "ત્રણ બિલના ₹3,15,000 બાકી છે, પાર્ટી તરફથી કોઈ જવાબ નથી આવતો.",
        "expected_numbers": [3, 315000],
        "required_patterns": [_NEG_PAT, r"\b(pending|due|outstanding|remaining|balance|unpaid|owed|left)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "₹3,15,000 pending for 3 bills; NO response from the party.",
    },
    {
        "id": "gu_16_interest_refusal",
        "lang": "gujarati",
        "category": "unilateral_interest",
        "source": "60 દિવસની ધારા હતી, 24% વ્યાજ અમે નહીં આપીએ.",
        "expected_numbers": [60, 24],
        "required_patterns": [_NEG_PAT, r"\b(interest)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "60-day dhara credit term; buyer will NOT pay 24% interest.",
    },
    {
        "id": "gu_17_rate_credit_note",
        "lang": "gujarati",
        "category": "rate_compromise",
        "source": "120 મીટર કાપડનો ભાવ ₹875 ફાઇનલ કરો, ₹6,300 ની ક્રેડિટ નોટ મોકલો.",
        "expected_numbers": [120, 875, 6300],
        "required_patterns": [r"\b(final|finalize|fix|settle|confirm)\b", r"\b(credit note)\b"],
        "flip_trap_patterns": [],
        "polarity_note": "Finalize 120m cloth at ₹875 and send ₹6,300 credit note.",
    },
    {
        "id": "gu_18_gstr2b_non_receipt",
        "lang": "gujarati",
        "category": "gstr2b_hold",
        "source": "બિલ 0233 નો માલ મળ્યો નથી અને GSTR-2B માં પણ દેખાતું નથી.",
        "expected_numbers": [233],
        "required_patterns": [_NEG_PAT, r"gstr[-\s]*2b"],
        "flip_trap_patterns": [],
        "polarity_note": "Goods for bill 0233 NOT received AND NOT showing in GSTR-2B.",
    },
]


def _clean_mt_output(raw: str) -> tuple[str, bool]:
    had_think = bool(_THINK_RX.search(raw))
    cleaned = _THINK_RX.sub("", raw).strip()
    # Normalize typographic apostrophes/quotes so contractions like "won’t" score identically to "won't"
    cleaned = cleaned.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    # Strip enclosing quotes if a model wraps the translation in quotes
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
        cleaned = cleaned[1:-1].strip()
    return cleaned, had_think


def _score_translation(spec: dict[str, Any], raw_output: str) -> dict[str, Any]:
    text, had_think = _clean_mt_output(raw_output)
    low = text.lower()
    num_sc = _score_numbers(spec["expected_numbers"], text)

    req_hits = [bool(re.search(pat, low, re.I)) for pat in spec["required_patterns"]]
    req_all_ok = all(req_hits)

    # Catastrophic polarity flip:
    # 1. Explicit flip-trap pattern fired while primary required polarity pattern missed
    # 2. Negation/refusal/denial message translated with zero negation markers
    trap_fired = any(bool(re.search(pat, low, re.I)) for pat in spec.get("flip_trap_patterns", []))
    is_neg_case = _NEG_PAT in spec["required_patterns"]
    neg_missing = is_neg_case and not bool(re.search(_NEG_PAT, low, re.I))
    primary_missing = not req_hits[0] if req_hits else False

    catastrophic_flip = bool((trap_fired and primary_missing) or neg_missing)
    # Also flag return->delivered/paid flip even if another word matched accidentally
    if spec["category"] == "return_dispatched" and trap_fired and not bool(re.search(_RETURN_PAT, low, re.I)):
        catastrophic_flip = True

    polarity_preserved = req_all_ok and not catastrophic_flip

    # English cleanliness: non-empty & no untranslated Devanagari/Gujarati leakage
    native_leak = bool(_DEV_RX.search(text) or _GUJ_RX.search(text))
    clean_english = bool(text) and not native_leak and not had_think

    pass_all = num_sc["all_matched"] and polarity_preserved and clean_english
    return {
        "translation": text,
        "numbers": num_sc,
        "polarity_preserved": polarity_preserved,
        "catastrophic_polarity_flip": catastrophic_flip,
        "required_clause_hits": req_hits,
        "clean_english": clean_english,
        "native_script_leak": native_leak,
        "had_think_leak": had_think,
        "pass_all": pass_all,
    }


def run_mt_arena(*, max_workers: int = 4) -> dict[str, Any]:
    """Run Part B: 4 SIE models on 18 hard Hinglish/Hindi/Gujarati trade messages."""
    tasks = [(m, spec) for spec in MT_MESSAGES for m in MT_MODELS]

    def _run_one(item: tuple[str, dict[str, Any]]) -> tuple[str, str, dict[str, Any]]:
        model, spec = item
        resp = _translate(model, spec["source"])
        raw = resp.get("content") or ""
        scored = _score_translation(spec, raw)
        scored["latency_ms"] = int(resp.get("latency_ms") or 0)
        scored["credits"] = _credits_of(resp)
        return spec["id"], model, scored

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        raw_results = list(ex.map(_run_one, tasks))

    by_msg: dict[str, dict[str, Any]] = {}
    for msg_id, model, rec in raw_results:
        by_msg.setdefault(msg_id, {})[model] = rec

    rows: list[dict[str, Any]] = []
    agg: dict[str, dict[str, Any]] = {}
    for model in MT_MODELS:
        agg[model] = {
            "total": 0,
            "pass_all": 0,
            "numbers_matched": 0,
            "numbers_total": 0,
            "msgs_all_numbers": 0,
            "polarity_ok": 0,
            "polarity_flips": 0,
            "clean_english": 0,
            "by_lang": {
                "hinglish": {"n": 0, "pass": 0, "polarity_ok": 0, "flips": 0},
                "hindi": {"n": 0, "pass": 0, "polarity_ok": 0, "flips": 0},
                "gujarati": {"n": 0, "pass": 0, "polarity_ok": 0, "flips": 0},
            },
            "latencies_ms": [],
            "total_credits": 0.0,
        }

    for spec in MT_MESSAGES:
        per_model = by_msg[spec["id"]]
        lang = spec["lang"]
        for model in MT_MODELS:
            r = per_model[model]
            a = agg[model]
            a["total"] += 1
            a["pass_all"] += int(r["pass_all"])
            a["numbers_matched"] += len(r["numbers"]["matched"])
            a["numbers_total"] += len(r["numbers"]["expected"])
            a["msgs_all_numbers"] += int(r["numbers"]["all_matched"])
            a["polarity_ok"] += int(r["polarity_preserved"])
            a["polarity_flips"] += int(r["catastrophic_polarity_flip"])
            a["clean_english"] += int(r["clean_english"])
            bl = a["by_lang"][lang]
            bl["n"] += 1
            bl["pass"] += int(r["pass_all"])
            bl["polarity_ok"] += int(r["polarity_preserved"])
            bl["flips"] += int(r["catastrophic_polarity_flip"])
            a["latencies_ms"].append(r["latency_ms"])
            a["total_credits"] += r["credits"]

        rows.append({
            "id": spec["id"],
            "lang": lang,
            "category": spec["category"],
            "source": spec["source"],
            "expected_numbers": spec["expected_numbers"],
            "polarity_note": spec["polarity_note"],
            "models": per_model,
        })

    summary: dict[str, Any] = {}
    for model in MT_MODELS:
        a = agg[model]
        n = max(a["total"], 1)
        summary[model] = {
            "messages_tested": a["total"],
            "overall_pass_rate": round(a["pass_all"] / n, 4),
            "overall_pass_count": f"{a['pass_all']}/{n}",
            "number_preservation_rate": round(a["numbers_matched"] / max(a["numbers_total"], 1), 4),
            "number_preservation_count": f"{a['numbers_matched']}/{a['numbers_total']}",
            "messages_all_numbers_ok": f"{a['msgs_all_numbers']}/{n}",
            "polarity_preservation_rate": round(a["polarity_ok"] / n, 4),
            "polarity_preservation_count": f"{a['polarity_ok']}/{n}",
            "catastrophic_polarity_flips": a["polarity_flips"],
            "clean_english_count": f"{a['clean_english']}/{n}",
            "by_lang": {
                lg: {
                    "pass": f"{d['pass']}/{d['n']}",
                    "polarity_ok": f"{d['polarity_ok']}/{d['n']}",
                    "catastrophic_flips": d["flips"],
                }
                for lg, d in a["by_lang"].items()
            },
            "p50_latency_ms": _pct(a["latencies_ms"], 0.50),
            "p95_latency_ms": _pct(a["latencies_ms"], 0.95),
            "avg_latency_ms": round(sum(a["latencies_ms"]) / n),
            "total_credits": round(a["total_credits"], 2),
            "avg_credits_per_msg": round(a["total_credits"] / n, 2),
            "usd_cost": round(a["total_credits"] * USD_PER_CREDIT, 5),
        }

    # Highlight specific catastrophic polarity inversions observed live
    notable_flips: list[dict[str, Any]] = []
    for row in rows:
        for model in MT_MODELS:
            r = row["models"][model]
            if r["catastrophic_polarity_flip"] or not r["polarity_preserved"]:
                notable_flips.append({
                    "id": row["id"],
                    "lang": row["lang"],
                    "category": row["category"],
                    "model": model,
                    "source": row["source"],
                    "translation": r["translation"],
                    "catastrophic_polarity_flip": r["catastrophic_polarity_flip"],
                    "polarity_note": row["polarity_note"],
                })

    return {
        "n_messages": len(rows),
        "models": MT_MODELS,
        "summary": summary,
        "notable_polarity_failures": notable_flips,
        "rows": rows,
    }


def run_all() -> dict[str, Any]:
    asr_report = run_asr_arena()
    mt_report = run_mt_arena()

    asr_cr = sum(v["total_credits"] for v in asr_report["summary"].values())
    mt_cr = sum(v["total_credits"] for v in mt_report["summary"].values())
    total_cr = round(asr_cr + mt_cr, 2)

    return {
        "benchmark": "Moonshot 5: Indic Trade Audio ASR & Multilingual Trade Translation Arena",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "experiment_total_credits": total_cr,
        "experiment_total_usd": round(total_cr * USD_PER_CREDIT, 5),
        "part_a_asr": asr_report,
        "part_b_mt": mt_report,
    }


def _print_summary(report: dict[str, Any], header: str) -> None:
    print(f"\n=== {header} ===")
    print(f"Total credits: {report.get('experiment_total_credits', 0)} cr (${report.get('experiment_total_usd', 0):.5f})")

    asr = report["part_a_asr"]
    print(f"\n[Part A] Indic Trade Audio ASR Arena ({asr['n_clips']} clips)")
    for m in asr["models"]:
        s = asr["summary"][m]
        print(
            f"  {m:34s} | nums={s['number_exact_match_count']:>6s} ({s['number_exact_match_rate']*100:5.1f}%) "
            f"[Indic {s['indic_number_match_count']}, en-IN {s['en_in_number_match_count']}] "
            f"| kw={s['keyword_preservation_rate']*100:5.1f}% "
            f"| script={s['script_preserved_count']} (collapse={s['script_collapse_count']}) "
            f"| P50={s['p50_latency_ms']:>5d}ms | {s['total_credits']:>6.1f} cr"
        )

    mt = report["part_b_mt"]
    print(f"\n[Part B] Indic Trade Translation & Polarity Arena ({mt['n_messages']} messages)")
    for m in mt["models"]:
        s = mt["summary"][m]
        print(
            f"  {m:52s} | pass={s['overall_pass_count']:>5s} ({s['overall_pass_rate']*100:5.1f}%) "
            f"| nums={s['number_preservation_count']:>6s} "
            f"| polarity={s['polarity_preservation_count']:>5s} (flips={s['catastrophic_polarity_flips']}) "
            f"| P50={s['p50_latency_ms']:>5d}ms | {s['total_credits']:>6.1f} cr"
        )


def main() -> None:
    replay_only = "--replay" in sys.argv
    has_key = bool(os.getenv("SIE_API_KEY"))
    clips_ready = False if replay_only else ensure_asr_clips()

    if replay_only or (not clips_ready and not has_key):
        if not OUT_PATH.exists():
            raise SystemExit(
                f"Cannot run live (clips_ready={clips_ready}, has_key={has_key}) and missing {OUT_PATH}."
            )
        report = json.loads(OUT_PATH.read_text(encoding="utf-8"))
        print(
            f"Replaying committed verified report {OUT_PATH.name} "
            f"(generated {report.get('generated_at', '?')})."
        )
        _print_summary(report, f"Committed {OUT_PATH.name}")
        return

    if not clips_ready:
        if OUT_PATH.exists():
            report = json.loads(OUT_PATH.read_text(encoding="utf-8"))
            print(
                f"Case .opus audio clips not present on disk (gitignored); replaying committed {OUT_PATH.name} "
                f"(generated {report.get('generated_at', '?')})."
            )
            _print_summary(report, f"Committed {OUT_PATH.name}")
            return
        raise SystemExit("Case .opus audio clips missing and no committed report available.")

    report = run_all()
    OUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    _print_summary(report, f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
