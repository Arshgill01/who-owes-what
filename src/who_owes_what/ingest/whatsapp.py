"""Parse WhatsApp "Export chat" text files (Android and iOS) into typed messages.

Handles the quirks that break naive parsers:
- Android `12/06/26, 9:41 pm - Name: text` and iOS `[12/06/26, 9:41:05 PM] Name: text`
- 12h (am/pm, with the narrow no-break space WhatsApp inserts) and 24h clocks
- dd/mm vs mm/dd dates (decided per file from the values seen)
- multi-line messages (continuation lines have no timestamp)
- attachments: Android `IMG-...jpg (file attached)`, iOS `<attached: 0000-PHOTO-...jpg>`,
  `<Media omitted>` when exported without media
- system lines (encryption notice, "X added Y") with no sender
- invisible direction marks (U+200E/U+200F) and `<This message was edited>` tags

Every message gets a stable id (`m0001`, ...) so the ledger can cite it.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

_INVISIBLE = dict.fromkeys(map(ord, "‎‏‪‫‬⁦⁧⁨⁩﻿"), None)
_SPACES = dict.fromkeys(map(ord, "   "), " ")

_HEADER = re.compile(
    r"^\[?(?P<date>\d{1,4}[./-]\d{1,2}[./-]\d{1,4}),?\s+"
    r"(?P<time>\d{1,2}[:.]\d{2}(?:[:.]\d{2})?)\s*(?P<ampm>[ap]\.?\s?m\.?)?\]?"
    r"(?:\s+-\s+|\s+)(?P<rest>.*)$",
    re.IGNORECASE,
)
_SENDER = re.compile(r"^(?P<sender>[^:]{1,80}?):\s(?P<text>.*)$", re.DOTALL)
_ANDROID_FILE = re.compile(r"^(?P<file>\S+\.\w{2,5}) \(file attached\)\s*(?P<caption>.*)$", re.DOTALL)
_IOS_FILE = re.compile(r"^<attached: (?P<file>[^>]+)>\s*(?P<caption>.*)$", re.DOTALL)
_OMITTED = re.compile(r"^<?(?:Media|image|video|audio|sticker|GIF|document) omitted>?$", re.IGNORECASE)
_EDITED = re.compile(r"\s*<This message was edited>\s*$")

_KIND_BY_EXT = {
    "opus": "audio", "ogg": "audio", "m4a": "audio", "mp3": "audio", "aac": "audio", "wav": "audio",
    "jpg": "image", "jpeg": "image", "png": "image", "webp": "image", "heic": "image",
    "pdf": "document", "xlsx": "document", "xls": "document", "csv": "document", "docx": "document",
    "mp4": "video", "3gp": "video", "mov": "video", "vcf": "contact",
}


@dataclass
class Message:
    id: str
    timestamp: datetime
    sender: str | None              # None for system lines
    text: str
    attachment: str | None = None   # file name inside the export
    kind: str = "text"              # text | audio | image | document | video | contact | omitted | system | deleted
    edited: bool = False
    line_no: int = 0                # 1-based line in the export file, for citations
    raw: str = field(default="", repr=False)


def _clean(line: str) -> str:
    return line.translate(_INVISIBLE).translate(_SPACES).rstrip("\r\n")


def _date_order(date_strings: list[str]) -> str:
    """'dmy' or 'mdy' (or 'ymd'), decided from the whole file, not line by line."""
    firsts, seconds = [], []
    for d in date_strings:
        a, b, _ = re.split(r"[./-]", d)
        if len(a) == 4:
            return "ymd"
        firsts.append(int(a))
        seconds.append(int(b))
    if any(x > 12 for x in firsts):
        return "dmy"
    if any(x > 12 for x in seconds):
        return "mdy"
    return "dmy"  # Indian exports default to day-first


def _parse_ts(date: str, time: str, ampm: str | None, order: str) -> datetime:
    parts = [int(p) for p in re.split(r"[./-]", date)]
    if order == "ymd":
        y, m, d = parts
    elif order == "mdy":
        m, d, y = parts
    else:
        d, m, y = parts
    if y < 100:
        y += 2000
    tparts = [int(p) for p in re.split(r"[:.]", time)]
    hh, mm, ss = (tparts + [0])[:3]
    if ampm:
        pm = ampm.lower().startswith("p")
        hh = (hh % 12) + (12 if pm else 0)
    return datetime(y, m, d, hh, mm, ss)


def parse_text(text: str) -> list[Message]:
    lines = [_clean(l) for l in text.splitlines()]
    heads = [(i, m) for i, l in enumerate(lines) if (m := _HEADER.match(l))]
    order = _date_order([m["date"] for _, m in heads])
    head_at = dict(heads)

    blocks: list[tuple[int, re.Match, list[str]]] = []
    for i, line in enumerate(lines):
        if i in head_at:
            blocks.append((i, head_at[i], [head_at[i]["rest"]]))
        elif blocks:
            blocks[-1][2].append(line)
        # lines before the first header (rare) are dropped

    messages: list[Message] = []
    for n, (i, m, body_lines) in enumerate(blocks, start=1):
        body = "\n".join(body_lines).strip()
        ts = _parse_ts(m["date"], m["time"], m["ampm"], order)
        msg = Message(id=f"m{n:04d}", timestamp=ts, sender=None, text=body, line_no=i + 1, raw=body)

        sm = _SENDER.match(body)
        if not sm:
            msg.kind = "system"
            messages.append(msg)
            continue
        msg.sender = sm["sender"].strip()
        content = sm["text"].strip()

        if _EDITED.search(content):
            msg.edited = True
            content = _EDITED.sub("", content)

        if fm := (_IOS_FILE.match(content) or _ANDROID_FILE.match(content)):
            msg.attachment = fm["file"].strip()
            ext = msg.attachment.rsplit(".", 1)[-1].lower()
            msg.kind = _KIND_BY_EXT.get(ext, "document")
            content = fm["caption"].strip()
        elif _OMITTED.match(content):
            msg.kind = "omitted"
            content = ""
        elif content in ("This message was deleted", "You deleted this message"):
            msg.kind = "deleted"

        msg.text = content
        messages.append(msg)
    return messages


def load_export(path: str | Path) -> tuple[list[Message], Path | None]:
    """Load an export: a `.txt`, a `.zip` from "Export chat → Attach media", or a folder.

    Returns the messages and the folder holding attachments (if any).
    A zip is extracted next to itself into `<name>_media/`.
    """
    path = Path(path)
    if path.suffix == ".zip":
        out = path.with_name(path.stem + "_media")
        with zipfile.ZipFile(path) as z:
            for member in z.namelist():
                target = (out / member).resolve()
                if not str(target).startswith(str(out.resolve())):
                    raise ValueError(f"unsafe path in zip: {member}")
            z.extractall(out)
        path = out
    if path.is_dir():
        txts = sorted(path.glob("*.txt"))
        if not txts:
            raise FileNotFoundError(f"no chat .txt in {path}")
        return parse_text(txts[0].read_text(encoding="utf-8")), path
    return parse_text(path.read_text(encoding="utf-8")), None
