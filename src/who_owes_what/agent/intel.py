"""Additional SIE CPU-VM intelligence: semantic contradiction reranking + PII-redacted panel briefs.

Runs free on the CPU VM via `Qwen/Qwen3-Reranker-0.6B` and `superlinked/pii-redact`,
with every call disk-cached under `.cache/sie`. Never enters ledger arithmetic.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..sie import cache

RERANK_MODEL = "Qwen/Qwen3-Reranker-0.6B"
PII_MODEL = "superlinked/pii-redact"


@dataclass
class RankedEvidence:
    source_id: str
    kind: str
    sender: str | None
    text: str
    score: float


def retrieve_relevant_evidence(
    query: str,
    records: list[dict[str, Any]],
    *,
    top_k: int = 3,
    model: str = RERANK_MODEL,
) -> list[RankedEvidence]:
    """Rank chat messages, voice transcripts, and statements against a dispute query via SIE reranker."""
    candidates = [
        r for r in records
        if r.get("kind") in ("message", "voice", "statement") and (r.get("text") or "").strip()
    ]
    if not candidates:
        return []
    texts = [r["text"] for r in candidates]
    scores = cache.rerank(
        query,
        texts,
        model=model,
        instruction="Find chat messages or voice transcripts that prove, contradict, or clarify this trade dispute claim.",
    )
    ranked = [
        RankedEvidence(
            source_id=r["id"],
            kind=r["kind"],
            sender=r.get("sender"),
            text=r["text"],
            score=sc,
        )
        for r, sc in zip(candidates, scores)
    ]
    ranked.sort(key=lambda x: x.score, reverse=True)
    return ranked[:top_k]


def anonymize_brief(text: str, *, model: str = PII_MODEL) -> dict[str, Any]:
    """Produce a PII-redacted version of a panel brief using SIE `superlinked/pii-redact`."""
    return cache.redact_pii(text, model=model)
