"""SIE clients, routed per model.

- Text models (GLiNER2, decide, classify, rerank, guard, translate): `SIE_TEXT_URL` if set, i.e. our
  CPU VM through `scripts/vm/tunnel.sh` (http://127.0.0.1:8090). Free, no rate errors.
- OCR and speech models: SIE Serverless (`SIE_API_KEY`), which has GPU-class serving.
If `SIE_TEXT_URL` is unset, everything goes to Serverless.
"""
from __future__ import annotations

import os
from functools import lru_cache

from dotenv import load_dotenv
from sie_sdk import SIEClient

load_dotenv()

SERVERLESS_ONLY = (
    "zai-org/GLM-OCR",
    "zai-org/GLM-5",
    "lightonai/",
    "openai/whisper",
    "PaddlePaddle/",
    "fastino/GLiNER2.5-",
    "google/gemma-4-",
    "google/madlad400",
    "Qwen/Qwen3.5-",
    "Qwen/Qwen3.8-",
    "Qwen/Qwen3Guard-",
    "ibm-granite/granite-guardian-",
    "deepseek-ai/",
    "tencent/Hy-MT",
)


@lru_cache(maxsize=2)
def _client(base_url: str | None) -> SIEClient:
    if base_url:
        return SIEClient(base_url, timeout_s=900)
    return SIEClient(api_key=os.getenv("SIE_API_KEY"), timeout_s=900)


def client(model: str | None = None) -> SIEClient:
    """The client that should serve `model` (Serverless when no model is given)."""
    text_url = os.getenv("SIE_TEXT_URL")
    if model and text_url and not model.startswith(SERVERLESS_ONLY):
        return _client(text_url)
    return _client(None)


def where(model: str) -> str:
    return "vm" if client(model) is not _client(None) else "serverless"
