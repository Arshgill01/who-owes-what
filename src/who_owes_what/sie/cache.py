"""Disk cache for SIE calls: repeatable demos, no repeated credit spend."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from .client import client

CACHE = Path(".cache/sie")
CACHE_ONLY = False


def _is_cache_only() -> bool:
    return CACHE_ONLY or os.environ.get("WHO_OWES_WHAT_DEMO_MODE", "").strip().lower() in ("1", "true", "yes")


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


def is_cached(model: str, item: dict, **kwargs: Any) -> bool:
    """True if `extract(model, item, **kwargs)` would be served from disk (no live SIE call, no credits)."""
    return (CACHE / f"{_key(model, item, kwargs)}.json").exists()


def extract(model: str, item: dict, **kwargs: Any) -> dict:
    path = CACHE / f"{_key(model, item, kwargs)}.json"
    if path.exists():
        return json.loads(path.read_text())
    if _is_cache_only():
        raise RuntimeError(f"SIE cache miss blocked in demo mode (WHO_OWES_WHAT_DEMO_MODE=1) for {model}")
    t0 = time.perf_counter()
    for attempt in range(4):
        try:
            result = client(model).extract(model, item, **kwargs)
            break
        except Exception as e:  # transient serverless errors say "retry"
            if attempt == 3 or not any(w in str(e).lower() for w in ("retry", "timeout", "capacity", "503", "429", "502")):
                what = {k: (str(v)[:80]) for k, v in item.items()}
                raise RuntimeError(f"SIE {model} failed on {what}: {e}") from e
            time.sleep(2 * 2**attempt)
    latency_ms = round((time.perf_counter() - t0) * 1000)
    err = (result.get("error") or {}).get("message", "") if isinstance(result.get("error"), dict) else ""
    if err and "does not match output_schema" in err:
        result = {"data": {}, "entities": []}  # GLiNER2 reports "nothing found" this way (HTTP 200)
    elif err:
        raise RuntimeError(f"SIE {model} error: {err}")
    keep = {
        "data": result.get("data"),
        "entities": result.get("entities"),
        "usage": result.get("usage"),
        "request": result.get("request"),
        "latency_ms": latency_ms,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(keep, default=str, ensure_ascii=False))
    tmp.replace(path)
    return json.loads(path.read_text())


def chat(model: str, messages: list[dict[str, str]], **kwargs: Any) -> str:
    """Disk-cached chat completion on SIE Serverless; returns assistant text."""
    path = CACHE / f"chat_{_key(model, {'messages': messages}, kwargs)}.json"
    if path.exists():
        return json.loads(path.read_text())["content"]
    if _is_cache_only():
        raise RuntimeError(f"SIE chat cache miss blocked in demo mode (WHO_OWES_WHAT_DEMO_MODE=1) for {model}")
    t0 = time.perf_counter()
    for attempt in range(4):
        try:
            result = client(model).chat_completions(model, messages=messages, **kwargs)
            break
        except Exception as e:
            if attempt == 3 or not any(w in str(e).lower() for w in ("retry", "timeout", "capacity", "503", "429", "502")):
                raise RuntimeError(f"SIE chat {model} failed: {e}") from e
            time.sleep(2 * 2**attempt)
    latency_ms = round((time.perf_counter() - t0) * 1000)
    choices = result.get("choices") or []
    content = ((choices[0].get("message") or {}).get("content") or "").strip() if choices else ""
    keep = {"content": content, "usage": result.get("usage"), "request": result.get("request"), "latency_ms": latency_ms}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(keep, default=str, ensure_ascii=False))
    tmp.replace(path)
    return content


def parse_guard_output(raw: str) -> dict[str, Any]:
    """Parse Qwen3Guard-Gen output ('Safety: Safe\\nCategories: None') into a typed verdict."""
    verdict_m = re.search(r"safety\s*:\s*(safe|unsafe|controversial)", raw, re.I)
    verdict = verdict_m.group(1).lower() if verdict_m else ("unsafe" if "unsafe" in raw.lower() else "safe")
    cats_m = re.search(r"categories\s*:\s*(.+)", raw, re.I)
    cats_raw = cats_m.group(1).strip() if cats_m else ""
    categories = [c.strip() for c in cats_raw.split(",") if c.strip() and c.strip().lower() != "none"]
    return {
        "safe": verdict == "safe",
        "verdict": verdict,
        "categories": categories,
        "raw": raw,
    }


def guard(
    user_context: str,
    outgoing_message: str,
    *,
    model: str = "Qwen/Qwen3Guard-Gen-4B",
) -> dict[str, Any]:
    """Check an outgoing agent message with SIE's Qwen3Guard model (disk-cached)."""
    raw = chat(
        model,
        [
            {"role": "user", "content": user_context},
            {"role": "assistant", "content": outgoing_message},
        ],
        max_tokens=64,
        temperature=0.0,
    )
    return parse_guard_output(raw)


def rerank(
    query: str,
    texts: list[str],
    *,
    model: str = "Qwen/Qwen3-Reranker-0.6B",
    instruction: str | None = None,
) -> list[float]:
    """Disk-cached cross-encoder reranking via SIE (runs free on CPU VM)."""
    if not texts:
        return []
    kwargs: dict[str, Any] = {"instruction": instruction} if instruction else {}
    path = CACHE / f"rerank_{_key(model, {'query': query, 'texts': texts}, kwargs)}.json"
    if path.exists():
        return json.loads(path.read_text())["scores"]
    if _is_cache_only():
        raise RuntimeError(f"SIE rerank cache miss blocked in demo mode (WHO_OWES_WHAT_DEMO_MODE=1) for {model}")
    result = client(model).score(
        model,
        {"text": query},
        [{"text": t} for t in texts],
        **(kwargs),
    )
    raw_scores = result.get("scores") if isinstance(result, dict) else getattr(result, "scores", [])
    ordered = [0.0] * len(texts)
    for pos, entry in enumerate(raw_scores or []):
        if isinstance(entry, dict):
            item_id = str(entry.get("item_id", f"item-{pos}"))
            idx = int(item_id.rsplit("-", 1)[-1]) if "-" in item_id else pos
            val = float(entry.get("score", 0.0))
            if 0 <= idx < len(ordered):
                ordered[idx] = round(val, 4)
        else:
            ordered[pos] = round(float(entry), 4)
    scores = ordered
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"scores": scores}, ensure_ascii=False))
    return scores


def redact_pii(text: str, *, model: str = "superlinked/pii-redact") -> dict[str, Any]:
    """Disk-cached PII redaction via SIE (runs free on CPU VM) for anonymised panel briefs."""
    if not text.strip():
        return {"redacted": text, "entities": []}
    res = extract(model, {"text": text})
    data = res.get("data") or {}
    entities = res.get("entities") or []
    redacted = data.get("redacted_text") or data.get("text")
    if not redacted:
        # Merge overlapping spans before replacing right-to-left
        raw_spans = sorted(
            (e for e in entities if isinstance(e, dict) and "start" in e and "end" in e),
            key=lambda e: (e["start"], -e["end"]),
        )
        merged: list[dict[str, Any]] = []
        for sp in raw_spans:
            if not merged or sp["start"] >= merged[-1]["end"]:
                merged.append(dict(sp))
            elif sp["end"] > merged[-1]["end"]:
                merged[-1]["end"] = sp["end"]
        redacted = text
        for sp in reversed(merged):
            lbl = str(sp.get("label") or sp.get("type") or "PII").upper()
            redacted = redacted[: sp["start"]] + f"[{lbl}]" + redacted[sp["end"] :]
    return {"redacted": redacted, "entities": entities}
