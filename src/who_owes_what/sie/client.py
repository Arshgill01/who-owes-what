"""SIE clients, routed per model.

- Text models (GLiNER2, decide, classify, rerank, guard, translate): `SIE_TEXT_URL` if set, i.e. our
  CPU VM through `scripts/vm/tunnel.sh` (http://127.0.0.1:8090). Free, no rate errors.
- OCR and speech models: SIE Serverless (`SIE_API_KEY`), which has GPU-class serving.
If `SIE_TEXT_URL` is unset, everything goes to Serverless.
"""
from __future__ import annotations

import os
import socket
from functools import lru_cache
from urllib.parse import urlparse

from dotenv import load_dotenv
from sie_sdk import SIEClient

load_dotenv()

SERVERLESS_ONLY = (
    "zai-org/GLM-OCR",
    "zai-org/GLM-5",
    "lightonai/",
    "openai/whisper",
    "nvidia/parakeet",
    "PaddlePaddle/",
    "fastino/GLiNER2.5-",
    "fastino/gliguard-",
    "google/gemma-4-",
    "google/madlad400",
    "google/owlv2-",
    "IDEA-Research/",
    "facebook/sam3",
    "docling",
    "vllm-sr/",
    "Qwen/Qwen3-VL-",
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


def _url_reachable(url: str) -> bool:
    try:
        parsed = urlparse(url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        with socket.create_connection((host, port), timeout=0.25):
            return True
    except OSError:
        return False


def client(model: str | None = None) -> SIEClient:
    """The client that should serve `model` (falls back to Serverless if local VM tunnel is down)."""
    text_url = os.getenv("SIE_TEXT_URL")
    if model and text_url and not model.startswith(SERVERLESS_ONLY) and _url_reachable(text_url):
        return _client(text_url)
    return _client(None)


def where(model: str) -> str:
    return "vm" if client(model) is not _client(None) else "serverless"
