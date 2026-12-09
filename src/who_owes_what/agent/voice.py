"""Turn an outgoing question into a WhatsApp voice note (.opus) in the party's language.

Opt-in only: edge-tts sends the message text to Microsoft's TTS service, so it is off by default for
real disputes and never used in demo mode. Output is cached by text hash under `.cache/tts/`.
"""
from __future__ import annotations

import asyncio
import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TTS_DIR = ROOT / ".cache" / "tts"
VOICES = {
    "hindi": "hi-IN-MadhurNeural",
    "gujarati": "gu-IN-NiranjanNeural",
    "hinglish": "en-IN-PrabhatNeural",  # reads romanised Hindi more naturally than a Devanagari voice
    "english": "en-IN-PrabhatNeural",
}


def voice_note(text: str, language: str) -> Path:
    import edge_tts

    voice = VOICES.get(language, VOICES["hinglish"])
    key = hashlib.sha256(f"{voice}|{text}".encode()).hexdigest()[:24]
    out = TTS_DIR / f"{key}.ogg"
    if out.exists():
        return out
    TTS_DIR.mkdir(parents=True, exist_ok=True)
    mp3 = out.with_suffix(".mp3")
    spoken = text.replace("*", "").replace("₹", "rupees ")
    asyncio.run(edge_tts.Communicate(spoken, voice).save(str(mp3)))
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-i", str(mp3), "-c:a", "libopus", "-b:a", "24k", "-ac", "1", str(out)],
        check=True,
    )
    mp3.unlink(missing_ok=True)
    return out
