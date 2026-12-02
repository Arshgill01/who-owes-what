"""Render synthetic trade documents (HTML) to PNG with headless Chrome, and voice notes with TTS.

Every document carries a visible SYNTHETIC watermark: these are demo fixtures, not records.
"""
from __future__ import annotations

import asyncio
import subprocess
import tempfile
from pathlib import Path

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

BASE_CSS = """
* { box-sizing: border-box; }
body { margin: 0; padding: 28px; background: #fbfaf6; font-family: "Helvetica Neue", Arial, sans-serif;
       color: #1d1d1d; font-size: 14px; position: relative; }
.wm { position: fixed; top: 42%; left: -10%; width: 120%; text-align: center; transform: rotate(-24deg);
      font: 700 64px/1 Arial; color: rgba(200, 30, 30, .13); letter-spacing: 6px; pointer-events: none; }
.wm small { display: block; font-size: 18px; letter-spacing: 2px; margin-top: 8px; }
table { border-collapse: collapse; width: 100%; }
td, th { border: 1px solid #444; padding: 5px 7px; vertical-align: top; }
th { background: #eee; text-align: left; }
.r { text-align: right; } .c { text-align: center; } .b { font-weight: 700; }
.hand { font-family: "Bradley Hand", "Noteworthy", cursive; color: #1a3a8a; font-size: 20px; }
.stamp { display: inline-block; border: 3px double #7a1f8a; color: #7a1f8a; padding: 6px 12px;
         transform: rotate(-6deg); font-weight: 700; letter-spacing: 1px; }
"""

WATERMARK = '<div class="wm">SYNTHETIC · DEMO DATA<small>Who Owes What · not a real document</small></div>'


def html_page(body: str, css: str = "") -> str:
    return f"<!doctype html><html><head><meta charset='utf-8'><style>{BASE_CSS}{css}</style></head><body>{body}{WATERMARK}</body></html>"


def render_png(html: str, out: Path, size: tuple[int, int] = (900, 1100)) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "doc.html"
        src.write_text(html, encoding="utf-8")
        subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
             f"--window-size={size[0]},{size[1]}", f"--screenshot={out}", src.as_uri()],
            check=True, capture_output=True, timeout=60,
        )
    return out


def tts_opus(text: str, out: Path, voice: str = "hi-IN-MadhurNeural", rate: str = "+0%") -> Path:
    """Neural TTS → WhatsApp-style .opus. Sends only this synthetic text to the TTS service."""
    import edge_tts

    out.parent.mkdir(parents=True, exist_ok=True)
    mp3 = out.with_suffix(".mp3")
    asyncio.run(edge_tts.Communicate(text, voice, rate=rate).save(str(mp3)))
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(mp3), "-c:a", "libopus", "-b:a", "24k",
                    "-ac", "1", str(out)], check=True)
    mp3.unlink()
    return out
