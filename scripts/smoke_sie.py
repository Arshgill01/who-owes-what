"""Smoke test: can SIE pull typed trade facts out of a Hinglish WhatsApp message?

Run:  SIE_URL=http://127.0.0.1:8090 uv run python scripts/smoke_sie.py
Serverless: set SIE_URL to your console endpoint and SIE_API_KEY.
"""
import json
import os
import time

from sie_sdk import SIEClient
from sie_sdk.types import Item

client = SIEClient(os.getenv("SIE_URL", "http://127.0.0.1:8090"), api_key=os.getenv("SIE_API_KEY"), timeout_s=900)

MSG = ("Bhai 120 taka ka maal aaya tha bill no 2514 dt 30/04, usme se 40 taka "
       "quality kharab thi wo 12 June ko VRL transport se wapas bheja hai, bilty no 88123. "
       "Baaki ka 30,000 RTGS kar diya 4 May ko.")

t = time.time()
rec = client.extract(
    "fastino/gliner2-large-v1",
    Item(text=MSG),
    output_schema={
        "type": "object",
        "properties": {
            "invoice_number": {"type": "string"},
            "pieces_received": {"type": "string"},
            "pieces_returned": {"type": "string"},
            "return_reason": {"type": "string"},
            "return_date": {"type": "string"},
            "bilty_number": {"type": "string"},
            "payment_amount": {"type": "string"},
            "payment_mode": {"type": "string"},
            "payment_date": {"type": "string"},
        },
    },
)
print(f"[extract] {time.time()-t:.1f}s")
print(json.dumps({"entities": [(e["text"], e["label"], round(e["score"], 2)) for e in rec.get("entities", [])],
                  "record": rec.get("data")}, indent=2, ensure_ascii=False))

t = time.time()
dec = client.extract(
    "convaiinnovations/laya-multilingual",
    Item(text=MSG),
    output_schema={
        "claims_goods_returned": {"type": "noul", "instructions": "Does the sender say they sent goods back?"},
        "claims_payment_made": {"type": "noul", "instructions": "Does the sender say they paid money?"},
        "dispute_type": {"type": "choice", "instructions": "What is the main issue?",
                         "criteria": {"quality": "goods defective or not as ordered",
                                      "late_payment": "money not paid on time",
                                      "rate_difference": "disagreement about price per unit",
                                      "non_delivery": "goods never received"}},
    },
)
print(f"[decide] {time.time()-t:.1f}s")
print(json.dumps(dec.get("data"), indent=2, ensure_ascii=False))
