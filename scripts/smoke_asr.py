"""Transcribe voice notes (WhatsApp .opus) with Whisper on SIE."""
import os, sys, time
from pathlib import Path
from sie_sdk import SIEClient

c = SIEClient(os.getenv("SIE_URL", "http://127.0.0.1:8090"), api_key=os.getenv("SIE_API_KEY"), timeout_s=900)
for p in sys.argv[1:]:
    t = time.time()
    r = c.extract("openai/whisper-large-v3-turbo", {"audio": Path(p)})
    print(f"--- {Path(p).name} ({time.time()-t:.1f}s)")
    print({k: v for k, v in r.items() if k in ("data", "text", "entities")})
