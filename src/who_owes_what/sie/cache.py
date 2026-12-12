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
        "objects": result.get("objects"),
        "classifications": result.get("classifications"),
        "usage": result.get("usage"),
        "request": result.get("request"),
        "latency_ms": latency_ms,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(keep, default=str, ensure_ascii=False))
    tmp.replace(path)
    return json.loads(path.read_text())


def chat_full(model: str, messages: list[dict[str, str]], **kwargs: Any) -> dict[str, Any]:
    """Disk-cached chat completion on SIE Serverless; returns full cached record (content, usage, latency_ms, cached)."""
    path = CACHE / f"chat_{_key(model, {'messages': messages}, kwargs)}.json"
    if path.exists():
        rec = json.loads(path.read_text())
        rec["cached"] = True
        return rec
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
    out = json.loads(path.read_text())
    out["cached"] = False
    return out


def chat(model: str, messages: list[dict[str, str]], **kwargs: Any) -> str:
    """Disk-cached chat completion on SIE Serverless; returns assistant text."""
    return chat_full(model, messages, **kwargs)["content"]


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


def rerank_multimodal(
    query: str,
    image_paths: list[Path],
    *,
    model: str = "Qwen/Qwen3-VL-Reranker-2B",
    instruction: str | None = None,
) -> dict[str, Any]:
    """Disk-cached text-to-image multimodal reranking via SIE (Qwen3-VL-Reranker-2B)."""
    if not image_paths:
        return {"scores": [], "usage": None, "latency_ms": 0, "cached": True}
    kwargs: dict[str, Any] = {"instruction": instruction} if instruction else {}
    path = CACHE / f"vlrerank_{_key(model, {'query': query, 'images': list(image_paths)}, kwargs)}.json"
    if path.exists():
        rec = json.loads(path.read_text())
        rec["cached"] = True
        return rec
    if _is_cache_only():
        raise RuntimeError(f"SIE VL rerank cache miss blocked in demo mode (WHO_OWES_WHAT_DEMO_MODE=1) for {model}")
    t0 = time.perf_counter()
    for attempt in range(4):
        try:
            result = client(model).score(
                model,
                {"text": query},
                [{"images": [p]} for p in image_paths],
                **kwargs,
            )
            break
        except Exception as e:
            if attempt == 3 or not any(w in str(e).lower() for w in ("retry", "timeout", "capacity", "503", "429", "502")):
                raise RuntimeError(f"SIE VL rerank {model} failed: {e}") from e
            time.sleep(2 * 2**attempt)
    latency_ms = round((time.perf_counter() - t0) * 1000)
    raw_scores = result.get("scores") if isinstance(result, dict) else getattr(result, "scores", [])
    ordered = [0.0] * len(image_paths)
    for pos, entry in enumerate(raw_scores or []):
        if isinstance(entry, dict):
            item_id = str(entry.get("item_id", f"item-{pos}"))
            idx = int(item_id.rsplit("-", 1)[-1]) if "-" in item_id else pos
            val = float(entry.get("score", 0.0))
            if 0 <= idx < len(ordered):
                ordered[idx] = round(val, 4)
        else:
            ordered[pos] = round(float(entry), 4)
    keep = {
        "scores": ordered,
        "usage": result.get("usage") if isinstance(result, dict) else None,
        "request": result.get("request") if isinstance(result, dict) else None,
        "latency_ms": latency_ms,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(keep, default=str, ensure_ascii=False))
    tmp.replace(path)
    out = json.loads(path.read_text())
    out["cached"] = False
    return out


def system_one(
    state: str | dict[str, Any] | list[Any],
    questions: dict[str, Any],
    *,
    model: str = "vllm-sr/d3-ultra",
) -> dict[str, Any]:
    """Disk-cached typed-decision call via SIE's native `system_one()` (vllm-sr/d3-ultra)."""
    path = CACHE / f"sys1_{_key(model, {'state': state, 'questions': questions}, {})}.json"
    if path.exists():
        rec = json.loads(path.read_text())
        rec["cached"] = True
        return rec
    if _is_cache_only():
        raise RuntimeError(f"SIE system_one cache miss blocked in demo mode (WHO_OWES_WHAT_DEMO_MODE=1) for {model}")
    t0 = time.perf_counter()
    for attempt in range(4):
        try:
            result = client(model).system_one(model, state, questions)
            break
        except Exception as e:
            if attempt == 3 or not any(w in str(e).lower() for w in ("retry", "timeout", "capacity", "503", "429", "502")):
                raise RuntimeError(f"SIE system_one {model} failed: {e}") from e
            time.sleep(2 * 2**attempt)
    latency_ms = round((time.perf_counter() - t0) * 1000)
    keep = {
        "result": result,
        "usage": result.get("usage") if isinstance(result, dict) else None,
        "request": result.get("request") if isinstance(result, dict) else None,
        "latency_ms": latency_ms,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.time_ns()}.tmp")
    tmp.write_text(json.dumps(keep, default=str, ensure_ascii=False))
    tmp.replace(path)
    out = json.loads(path.read_text())
    out["cached"] = False
    return out


_URDU_SCRIPT_RX = re.compile(r"[\u0600-\u06FF]")


def _extract_credits(res: dict[str, Any]) -> float:
    usage = res.get("usage") or {}
    return float(usage.get("credits_charged") or (res.get("request") or {}).get("credits_debited") or 0.0)


def transcribe_audio(
    audio_path: Path,
    *,
    model: str = "openai/whisper-large-v3-turbo",
) -> dict[str, Any]:
    """Transcribe Indian trade audio via SIE Whisper, recovering Hindi when Hindustani is mis-scripted as Urdu.

    Auto-detect preserves English, Gujarati, and Devanagari Hindi in one call (unconditionally forcing
    language='hi' causes hallucination loops on English speech). When Whisper outputs Arabic/Urdu script
    (U+0600..U+06FF) for spoken Hindustani, we retry with options={'language': 'hi'} to recover Devanagari
    Hindi and numeric digits cleanly.
    """
    was_cached_1 = is_cached(model, {"audio": audio_path})
    t0 = time.perf_counter()
    res = extract(model, {"audio": audio_path})
    ms_1 = round((time.perf_counter() - t0) * 1000)
    transcript = str((res.get("data") or {}).get("text") or "").strip()
    cr_1 = _extract_credits(res)
    calls: list[dict[str, Any]] = [{"suffix": "", "latency_ms": ms_1, "credits": cr_1, "cached": was_cached_1}]
    retried_hi = False

    if transcript and _URDU_SCRIPT_RX.search(transcript):
        try:
            was_cached_2 = is_cached(model, {"audio": audio_path}, options={"language": "hi"})
            t1 = time.perf_counter()
            res_hi = extract(model, {"audio": audio_path}, options={"language": "hi"})
            ms_2 = round((time.perf_counter() - t1) * 1000)
            hi_text = str((res_hi.get("data") or {}).get("text") or "").strip()
            cr_2 = _extract_credits(res_hi)
            calls.append({"suffix": "_hi", "latency_ms": ms_2, "credits": cr_2, "cached": was_cached_2})
            if hi_text and not _URDU_SCRIPT_RX.search(hi_text):
                transcript = hi_text
                res = res_hi
                retried_hi = True
        except Exception:
            pass  # Demo-mode cache miss or transient retry failure: keep initial transcript

    return {
        "text": transcript,
        "raw": res,
        "latency_ms": sum(c["latency_ms"] for c in calls),
        "credits": round(sum(c["credits"] for c in calls), 2),
        "cached": all(c["cached"] for c in calls),
        "retried_hi": retried_hi,
        "calls": calls,
    }
