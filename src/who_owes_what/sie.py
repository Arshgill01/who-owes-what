"""One place to build the SIE client.

Serverless by default (needs SIE_API_KEY in .env). Set SIE_BASE_URL to use a
local server, e.g. `sie-server serve --port 8090` for fast text-model iteration.
"""
from __future__ import annotations

from functools import lru_cache

from dotenv import load_dotenv
from sie_sdk import SIEClient

load_dotenv()


@lru_cache(maxsize=1)
def client() -> SIEClient:
    return SIEClient(timeout_s=900)
