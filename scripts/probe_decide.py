"""Probe: is laya-multilingual wrong because of Hinglish, or wrong in general?"""
import os
from sie_sdk import SIEClient
from sie_sdk.types import Item

c = SIEClient(os.getenv("SIE_URL", "http://127.0.0.1:8090"), api_key=os.getenv("SIE_API_KEY"), timeout_s=900)
VARIANTS = {
    "hinglish": "Bhai 40 taka quality kharab thi wo 12 June ko transport se wapas bheja hai. Baaki ka 30,000 RTGS kar diya.",
    "english": "Brother, 40 pieces were bad quality, I sent them back by transport on 12 June. I paid the remaining 30,000 by RTGS.",
    "hindi": "भाई 40 थान की क्वालिटी खराब थी, वो 12 जून को ट्रांसपोर्ट से वापस भेज दिए। बाकी 30,000 RTGS कर दिया।",
}
Q = {
    "goods_returned": {"type": "noul", "instructions": "Does the sender say they sent goods back?"},
    "payment_made": {"type": "noul", "instructions": "Does the sender say they paid money?"},
}
for model in ["convaiinnovations/laya-multilingual", "convaiinnovations/laya"]:
    for k, text in VARIANTS.items():
        try:
            d = c.extract(model, Item(text=text), output_schema=Q)["data"]
            print(f"{model.split('/')[1]:20s} {k:9s}", {q: (v["answer"], round(v["confidence"], 2)) for q, v in d.items()})
        except Exception as e:
            print(model, k, "ERR", str(e)[:120])
