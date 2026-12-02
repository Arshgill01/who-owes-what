"""Load a case file (JSON) into ledger lines."""
from __future__ import annotations

import json
from pathlib import Path

from .ledger import Kind, Line, Proof


def load_case(path: str | Path) -> dict:
    raw = json.loads(Path(path).read_text())
    raw["lines"] = [
        Line(
            id=l["id"],
            kind=Kind(l["kind"]),
            seller_amount=l.get("seller_amount"),
            buyer_amount=l.get("buyer_amount"),
            date=l.get("date"),
            against=l.get("against", []),
            proof={Proof(p) for p in l.get("proof", [])},
            sources=l.get("sources", []),
            note=l.get("note", ""),
        )
        for l in raw["lines"]
    ]
    return raw
