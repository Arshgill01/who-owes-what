"""Disk cache for SIE calls: repeatable demos, no repeated credit spend."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .client import client

CACHE = Path(".cache/sie")


def _key(model: str, item: dict, kwargs: dict) -> str:
    h = hashlib.sha256(model.encode())
    for k in sorted(item):
        v = item[k]
        if isinstance(v, Path):
            h.update(v.read_bytes())
        elif isinstance(v, list) and v and isinstance(v[0], Path):
            for p in v:
                h.update(p.read_bytes())
        else:
            h.update(json.dumps(v, sort_keys=True, default=str).encode())
    h.update(json.dumps(kwargs, sort_keys=True, default=str).encode())
    return h.hexdigest()


def extract(model: str, item: dict, **kwargs: Any) -> dict:
    path = CACHE / f"{_key(model, item, kwargs)}.json"
    if path.exists():
        return json.loads(path.read_text())
    for attempt in range(4):
        try:
            result = client(model).extract(model, item, **kwargs)
            break
        except Exception as e:  # transient serverless errors say "retry"
            if attempt == 3 or "retry" not in str(e).lower():
                what = {k: (str(v)[:80]) for k, v in item.items()}
                raise RuntimeError(f"SIE {model} failed on {what}: {e}") from e
            time.sleep(2 * 2**attempt)
    err = (result.get("error") or {}).get("message", "") if isinstance(result.get("error"), dict) else ""
    if err and "does not match output_schema" in err:
        result = {"data": {}, "entities": []}  # GLiNER2 reports "nothing found" this way (HTTP 200)
    elif err:
        raise RuntimeError(f"SIE {model} error: {err}")
    keep = {k: result.get(k) for k in ("data", "entities")}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(keep, default=str, ensure_ascii=False))
    return json.loads(path.read_text())
