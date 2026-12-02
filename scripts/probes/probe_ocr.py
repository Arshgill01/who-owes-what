"""Which SIE OCR model reads our trade documents best? Checks key fields against the answer key."""
import re
import sys
import time
from pathlib import Path

from who_owes_what.sie.client import client

D = Path("data/cases/c1_seasonal_return/seller/WhatsApp Chat with Gupta Ji Lucknow")
DOCS = {  # file -> strings that must appear in the OCR text
    "IMG-20260406-WA0001.jpg": ["KF/2526/0503", "1,13,400", "900", "120", "5407"],      # invoice
    "IMG-20260406-WA0002.jpg": ["5790", "Gupta Vastra Bhandar", "not signed"],            # unsigned bilty
    "IMG-20260303-WA0002.jpg": ["5521", "KF/2526/0412", "RECEIVED IN GOOD CONDITION"],    # signed bilty
    "IMG-20260404-WA0001.jpg": ["60,000", "SBINR52026040412345678"],                      # payment screenshot
}
MODELS = sys.argv[1:] or ["lightonai/LightOnOCR-3-4B", "zai-org/GLM-OCR"]

def norm(s):  # OCR may drop spaces/commas differently; compare loosely
    return re.sub(r"[\s,]", "", s).lower()

for model in MODELS:
    hits = total = 0
    t0 = time.time()
    for f, must in DOCS.items():
        try:
            r = client().extract(model, {"images": [D / f]})
            text = "\n".join(e.get("text", "") for e in r.get("entities", [])) or str(r.get("data"))
        except Exception as e:
            print(f"{model} {f}: ERR {str(e)[:160]}"); total += len(must); continue
        found = [m for m in must if norm(m) in norm(text)]
        hits += len(found); total += len(must)
        missing = sorted(set(must) - set(found))
        print(f"{model.split('/')[1]:22s} {f}: {len(found)}/{len(must)}" + (f"  missing {missing}" if missing else ""))
    print(f"== {model}: {hits}/{total} fields, {time.time()-t0:.0f}s\n")
