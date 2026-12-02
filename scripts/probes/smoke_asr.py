"""Transcribe voice notes (WhatsApp .opus) with Whisper on SIE."""
import os, sys, time
from pathlib import Path
from sie_sdk import SIEClient

from who_owes_what.sie.client import client as _client
c = _client()
for p in sys.argv[1:]:
    t = time.time()
    r = c.extract("openai/whisper-large-v3-turbo", {"audio": Path(p)})
    print(f"--- {Path(p).name} ({time.time()-t:.1f}s)")
    print({k: v for k, v in r.items() if k in ("data", "text", "entities")})
