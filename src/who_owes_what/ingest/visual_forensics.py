"""Visual Bilty & Invoice Forensic X-Ray + Multimodal VL Reranker on SIE.

Combines three GPU-class SIE vision models into a deterministic forensic layer for Indian trade disputes:
  1. `IDEA-Research/grounding-dino-base` (31 cr/img): localizes rubber stamps, handwritten signatures,
     official seals, QR codes, and invoice tables with clamped pixel + percentage SVG overlay boxes,
     fused with HSV/RGB colored-ink forensics to verify Rule E1 (signed vs unsigned bilty).
  2. `google/owlv2-base-patch16-ensemble` (24 cr/img): head-to-head detection benchmark vs Grounding-DINO.
  3. `Qwen/Qwen3-VL-Reranker-2B`: zero-OCR cross-modal claim-to-image matching across Hinglish,
     Devanagari Hindi, and Gujarati WhatsApp dispute messages against raw case document photos.

Run: `uv run python -m who_owes_what.ingest.visual_forensics`
Fresh-clone safe: if `SIE_API_KEY` is absent and cache entries are missing, prints the committed
`data/visual_forensics_results.json` artifact cleanly without erroring.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image

from ..sie import cache

ROOT = Path(__file__).resolve().parents[3]
OUTPUT_PATH = ROOT / "data" / "visual_forensics_results.json"

GDINO_MODEL = "IDEA-Research/grounding-dino-base"
OWLV2_MODEL = "google/owlv2-base-patch16-ensemble"
VL_RERANK_MODEL = "Qwen/Qwen3-VL-Reranker-2B"

USD_PER_CREDIT = 0.00001

DEFAULT_LABELS = [
    "rubber stamp",
    "handwritten signature",
    "official seal",
    "qr code",
    "invoice table",
]

DEFAULT_VL_INSTRUCTION = (
    "Given a WhatsApp trade dispute claim in Hinglish, Hindi, or Gujarati, "
    "retrieve the exact matching raw invoice, lorry receipt (bilty), e-way bill, "
    "credit note, or RTGS/UPI payment screenshot."
)

_LABEL_CATEGORY = {
    "rubber stamp": "stamp",
    "handwritten signature": "signature",
    "official seal": "seal",
    "qr code": "qr_code",
    "invoice table": "table",
}


def _rel_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _extract_credits(res: dict[str, Any]) -> float:
    req = res.get("request")
    if isinstance(req, dict):
        if req.get("credits_debited") is not None:
            return float(req["credits_debited"])
        req_usage = req.get("usage")
        if isinstance(req_usage, dict) and req_usage.get("credits_charged") is not None:
            return float(req_usage["credits_charged"])
    usage = res.get("usage")
    if isinstance(usage, dict) and usage.get("credits_charged") is not None:
        return float(usage["credits_charged"])
    return 0.0


def _normalize_bbox(
    raw_bbox: Any, width: int, height: int
) -> tuple[list[int], list[float], float, float] | None:
    """Normalize SIE `[x, y, w, h]` pixel bbox (clamped to image bounds) -> (bbox_px, bbox_pct, area_ratio, width_ratio)."""
    if not isinstance(raw_bbox, (list, tuple)) or len(raw_bbox) != 4:
        return None
    if width <= 0 or height <= 0:
        return None
    x, y, w, h = (float(v) for v in raw_bbox)
    # Guard if any detector ever emits normalized [0, 1] coordinates
    if max(abs(x), abs(y), abs(w), abs(h)) <= 1.05 and width > 10 and height > 10:
        x, y, w, h = x * width, y * height, w * width, h * height

    x1 = max(0.0, min(float(width), x))
    y1 = max(0.0, min(float(height), y))
    x2 = max(x1, min(float(width), x + max(0.0, w)))
    y2 = max(y1, min(float(height), y + max(0.0, h)))

    px_x = int(round(x1))
    px_y = int(round(y1))
    px_w = int(round(x2 - x1))
    px_h = int(round(y2 - y1))
    if px_w <= 0 or px_h <= 0:
        return None

    bbox_px = [px_x, px_y, px_w, px_h]
    bbox_pct = [
        round(100.0 * px_x / width, 2),
        round(100.0 * px_y / height, 2),
        round(100.0 * px_w / width, 2),
        round(100.0 * px_h / height, 2),
    ]
    area_ratio = (px_w * px_h) / float(width * height)
    width_ratio = px_w / float(width)
    return bbox_px, bbox_pct, area_ratio, width_ratio


def _measure_colored_ink(img_rgb: Image.Image, box_px: list[int] | None = None) -> dict[str, Any]:
    """Measure saturated dark blue/purple/red ink pixels (stamp & pen ink), ignoring pale watermarks and black text."""
    region = img_rgb
    if box_px is not None:
        x, y, w, h = box_px
        region = img_rgb.crop((x, y, x + w, y + h))
    rw, rh = region.size
    total_px = rw * rh
    if total_px <= 0:
        return {"pixels": 0, "ink_px": 0, "purple_blue_px": 0, "red_px": 0, "ink_pct": 0.0}

    raw = region.tobytes()
    pb_px = 0
    red_px = 0
    for i in range(0, len(raw), 3):
        r = raw[i]
        g = raw[i + 1]
        b = raw[i + 2]
        mx = r if r >= g and r >= b else (g if g >= b else b)
        # Reject pale watermarks (high value > 192) and very dark black print (mx < 35)
        if mx > 192 or mx < 35:
            continue
        mn = r if r <= g and r <= b else (g if g <= b else b)
        delta = mx - mn
        # Require saturation >= 0.30 (delta / mx >= 0.30)
        if delta * 10 < mx * 3:
            continue
        if b > g and (b - g) >= 20 and b >= 55:
            pb_px += 1
        elif r > g + 30 and r > b + 30 and r >= 70:
            red_px += 1

    ink_px = pb_px + red_px
    return {
        "pixels": total_px,
        "ink_px": ink_px,
        "purple_blue_px": pb_px,
        "red_px": red_px,
        "ink_pct": round(100.0 * ink_px / total_px, 3),
    }


def _classify_artifact(category: str, bbox_px: list[int], area_ratio: float, width_ratio: float) -> str | None:
    """Identify whole-page layout frames and full-width diagonal watermark false positives."""
    _, _, w, h = bbox_px
    if category in ("stamp", "signature", "seal"):
        if area_ratio > 0.45:
            return "whole_page_box_gt_45pct_area"
        if area_ratio > 0.20 and width_ratio > 0.75:
            return "full_width_watermark_or_layout_artifact"
    elif category == "qr_code":
        aspect = max(w / max(h, 1), h / max(w, 1))
        if area_ratio > 0.35 or width_ratio > 0.55 or aspect > 2.5:
            return "non_square_table_or_header_artifact"
    elif category == "table":
        if area_ratio > 0.80:
            return "whole_page_frame_gt_80pct_area"
    return None


def analyze_document_visuals(
    image_path: Path,
    *,
    doc_type: str = "document",
    threshold: float = 0.25,
    model: str = GDINO_MODEL,
) -> dict[str, Any]:
    """Run visual object detection + colored-ink forensics on a trade document image."""
    image_path = Path(image_path)
    with Image.open(image_path) as im:
        img_rgb = im.convert("RGB")
        width, height = img_rgb.size

        res = cache.extract(model, {"images": [image_path]}, labels=DEFAULT_LABELS)
        raw_objects = res.get("objects") or []
        credits = _extract_credits(res)
        latency_ms = int(res.get("latency_ms") or 0)

        detections: list[dict[str, Any]] = []
        layout_artifacts: list[dict[str, Any]] = []
        best_stamp_score_raw = 0.0

        for obj in raw_objects:
            if not isinstance(obj, dict):
                continue
            label = str(obj.get("label") or "").strip().lower()
            score = float(obj.get("score") or 0.0)
            category = _LABEL_CATEGORY.get(label, "other")

            norm = _normalize_bbox(obj.get("bbox"), width, height)
            if norm is None:
                continue
            bbox_px, bbox_pct, area_ratio, width_ratio = norm
            artifact_reason = _classify_artifact(category, bbox_px, area_ratio, width_ratio)

            if category in ("stamp", "signature", "seal") and artifact_reason is None:
                best_stamp_score_raw = max(best_stamp_score_raw, score)

            if score < threshold:
                continue

            ink = _measure_colored_ink(img_rgb, bbox_px) if category in ("stamp", "signature", "seal") else None
            ink_pct = ink["ink_pct"] if ink else 0.0
            ink_px = ink["ink_px"] if ink else 0
            ink_verified = bool(ink and (ink_pct >= 0.4 or ink_px >= 120))

            entry = {
                "label": label,
                "score": round(score, 4),
                "bbox_px": bbox_px,
                "bbox_pct": bbox_pct,
                "area_pct": round(area_ratio * 100.0, 2),
                "category": "page_layout_artifact" if artifact_reason else category,
                "raw_category": category,
                "ink_px": ink_px,
                "ink_pct": ink_pct,
                "ink_verified": ink_verified,
            }
            if artifact_reason:
                entry["filtered_reason"] = artifact_reason
                layout_artifacts.append(entry)
            else:
                # On non-bilty printed invoices, Grounding-DINO occasionally tags black printed
                # address blocks as "handwritten signature" (0% colored ink). Keep only genuine
                # signatures/stamps when colored ink is present or drop inkless printed-text boxes.
                if category in ("stamp", "signature", "seal") and not ink_verified and doc_type != "document":
                    entry["category"] = "page_layout_artifact"
                    entry["filtered_reason"] = "zero_colored_ink_printed_text"
                    layout_artifacts.append(entry)
                else:
                    detections.append(entry)

        # Measure colored ink in the bilty consignee acknowledgment band (y: 22%-46%) and full page
        ack_box = [0, int(height * 0.22), width, int(height * 0.24)]
        ack_ink = _measure_colored_ink(img_rgb, ack_box)
        full_ink = _measure_colored_ink(img_rgb)

        stamp_boxes = [d for d in detections if d["category"] in ("stamp", "signature", "seal")]
        verified_stamp_boxes = [d for d in stamp_boxes if d["ink_verified"]]
        max_stamp_box_ink_pct = max((d["ink_pct"] for d in stamp_boxes), default=0.0)

        # Visual stamp/signature fusion:
        # 1. Primary signal: localized non-artifact stamp/signature/seal box confirmed by ink density
        # 2. Secondary signal (bilties): dense purple/blue/red ink cluster in the consignee acknowledgment zone
        has_ack_ink_cue = ack_ink["purple_blue_px"] >= 400 or ack_ink["ink_pct"] >= 0.35
        if doc_type == "bilty":
            has_visual_stamp_or_sig = bool(verified_stamp_boxes) or (
                has_ack_ink_cue and (best_stamp_score_raw >= 0.10 or ack_ink["purple_blue_px"] >= 1000)
            )
            rule_e1_visual_verdict = (
                "visual_stamp_detected" if has_visual_stamp_or_sig else "unsigned_no_visual_stamp"
            )
        else:
            has_visual_stamp_or_sig = bool(verified_stamp_boxes) or full_ink["purple_blue_px"] >= 250
            rule_e1_visual_verdict = "not_bilty"

        detections.sort(key=lambda d: (-d["score"], d["label"]))

        return {
            "image": _rel_path(image_path),
            "width": width,
            "height": height,
            "doc_type": doc_type,
            "model": model,
            "threshold": threshold,
            "detections": detections,
            "layout_artifacts": layout_artifacts,
            "raw_object_count": len(raw_objects),
            "best_localized_stamp_score": round(best_stamp_score_raw, 4),
            "ink_forensics": {
                "ack_zone_ink_px": ack_ink["ink_px"],
                "ack_zone_purple_blue_px": ack_ink["purple_blue_px"],
                "ack_zone_ink_pct": ack_ink["ink_pct"],
                "full_page_ink_px": full_ink["ink_px"],
                "full_page_purple_blue_px": full_ink["purple_blue_px"],
                "max_stamp_box_ink_pct": round(max_stamp_box_ink_pct, 3),
                "has_ack_ink_cue": has_ack_ink_cue,
            },
            "has_visual_stamp_or_sig": has_visual_stamp_or_sig,
            "rule_e1_visual_verdict": rule_e1_visual_verdict,
            "credits": credits,
            "usd_cost": round(credits * USD_PER_CREDIT, 6),
            "latency_ms": latency_ms,
        }


def score_claims_multimodal(
    claims: list[dict[str, Any]],
    image_paths: list[Path],
    *,
    model: str = VL_RERANK_MODEL,
    instruction: str | None = DEFAULT_VL_INSTRUCTION,
) -> dict[str, Any]:
    """Rank raw case document images against raw WhatsApp dispute claims using SIE VL-Reranker."""
    rows: list[dict[str, Any]] = []
    total_credits = 0.0
    total_latency_ms = 0
    top1_hits = 0
    rr_sum = 0.0
    margins: list[float] = []

    for claim in claims:
        query = str(claim["claim"])
        expected_rel = _rel_path(Path(claim["expected_image"]))
        cands_raw = claim.get("candidate_images") or image_paths
        cand_paths = [Path(p) for p in cands_raw]
        cand_rels = [_rel_path(p) for p in cand_paths]

        res = cache.rerank_multimodal(query, cand_paths, model=model, instruction=instruction)
        scores = [float(s) for s in (res.get("scores") or [])]
        credits = _extract_credits(res)
        latency_ms = int(res.get("latency_ms") or 0)
        total_credits += credits
        total_latency_ms += latency_ms

        ranked = sorted(
            [
                {"image": rel, "score": round(sc, 4)}
                for rel, sc in zip(cand_rels, scores, strict=False)
            ],
            key=lambda x: -x["score"],
        )

        rank = None
        for idx, item in enumerate(ranked, start=1):
            if item["image"] == expected_rel:
                rank = idx
                break

        hit = rank == 1
        if hit:
            top1_hits += 1
        rr = (1.0 / rank) if rank else 0.0
        rr_sum += rr

        if len(ranked) >= 2:
            margin = round(ranked[0]["score"] - ranked[1]["score"], 4)
        elif len(ranked) == 1:
            margin = round(ranked[0]["score"], 4)
        else:
            margin = 0.0
        margins.append(margin)

        rows.append(
            {
                "id": claim.get("id", f"claim_{len(rows) + 1}"),
                "case_id": claim.get("case_id", ""),
                "language": claim.get("language", "unknown"),
                "claim": query,
                "expected_image": expected_rel,
                "predicted_image": ranked[0]["image"] if ranked else None,
                "candidate_count": len(cand_paths),
                "rank": rank,
                "top1_hit": hit,
                "reciprocal_rank": round(rr, 4),
                "top1_score": ranked[0]["score"] if ranked else 0.0,
                "top2_score": ranked[1]["score"] if len(ranked) >= 2 else 0.0,
                "margin": margin,
                "top3": ranked[:3],
                "credits": credits,
                "usd_cost": round(credits * USD_PER_CREDIT, 6),
                "latency_ms": latency_ms,
            }
        )

    n = len(rows)
    return {
        "model": model,
        "instruction": instruction,
        "n_claims": n,
        "top1_hits": top1_hits,
        "r_at_1": round(top1_hits / n, 4) if n else 0.0,
        "mrr": round(rr_sum / n, 4) if n else 0.0,
        "mean_score_margin": round(sum(margins) / n, 4) if n else 0.0,
        "total_credits": round(total_credits, 2),
        "usd_cost": round(total_credits * USD_PER_CREDIT, 6),
        "avg_latency_ms": round(total_latency_ms / n, 1) if n else 0.0,
        "results": rows,
    }


def _default_visual_benchmark_docs() -> list[dict[str, Any]]:
    """14 real case documents across C1-C5: all 10 bilties (6 signed + 4 unsigned) + 4 representative invoices."""
    c1 = ROOT / "data/cases/c1_seasonal_return/seller/WhatsApp Chat with Gupta Ji Lucknow"
    c2 = ROOT / "data/cases/c2_unsigned_bilties/seller/WhatsApp Chat with Mahajan Ji Jaipur"
    c3 = ROOT / "data/cases/c3_silent_buyer_gujarati/seller/WhatsApp Chat with Patidar Vastra"
    c4 = ROOT / "data/cases/c4_messy_bank_match/seller/WhatsApp Chat with Agarwal Ji Kanpur"
    c5 = ROOT / "data/cases/c5_broker_default_escalate/seller/WhatsApp Chat with Mahesh Dalal"

    return [
        # C1: 3 bilties (1 signed, 2 unsigned) + 1 invoice
        {"case_id": "c1_seasonal_return", "doc_ref": "LR 5521 (KF/2526/0412)", "doc_type": "bilty", "expected_signed": True, "path": c1 / "IMG-20260303-WA0002.jpg"},
        {"case_id": "c1_seasonal_return", "doc_ref": "LR 5790 (KF/2526/0503)", "doc_type": "bilty", "expected_signed": False, "path": c1 / "IMG-20260406-WA0002.jpg"},
        {"case_id": "c1_seasonal_return", "doc_ref": "Return LR L-2207", "doc_type": "bilty", "expected_signed": False, "path": c1 / "IMG-20260522-WA0001.jpg"},
        {"case_id": "c1_seasonal_return", "doc_ref": "Invoice KF/2526/0412", "doc_type": "invoice", "expected_signed": None, "path": c1 / "IMG-20260303-WA0001.jpg"},
        # C2: ALL 3 bilties (1 signed, 2 unsigned Rule E1 holds!) + phone-photographed invoice
        {"case_id": "c2_unsigned_bilties", "doc_ref": "LR 7101 (NS/2526/0110)", "doc_type": "bilty", "expected_signed": True, "path": c2 / "IMG-20260610-WA0002.jpg"},
        {"case_id": "c2_unsigned_bilties", "doc_ref": "LR 7290 (NS/2526/0145)", "doc_type": "bilty", "expected_signed": False, "path": c2 / "IMG-20260718-WA0002.jpg"},
        {"case_id": "c2_unsigned_bilties", "doc_ref": "LR 7412 (NS/2526/0162)", "doc_type": "bilty", "expected_signed": False, "path": c2 / "IMG-20260802-WA0002.jpg"},
        {"case_id": "c2_unsigned_bilties", "doc_ref": "Invoice NS/2526/0110 (phone photo)", "doc_type": "invoice", "expected_signed": None, "path": c2 / "IMG-20260610-WA0001.jpg"},
        # C3: 1 signed bilty + 1 Patola invoice
        {"case_id": "c3_silent_buyer_gujarati", "doc_ref": "LR 9001 (PSM/2526/0201)", "doc_type": "bilty", "expected_signed": True, "path": c3 / "IMG-20260405-WA0002.jpg"},
        {"case_id": "c3_silent_buyer_gujarati", "doc_ref": "Invoice PSM/2526/0201", "doc_type": "invoice", "expected_signed": None, "path": c3 / "IMG-20260405-WA0001.jpg"},
        # C4: 1 signed bilty + 1 phone-photographed invoice
        {"case_id": "c4_messy_bank_match", "doc_ref": "LR 8120 (ST/2526/0301)", "doc_type": "bilty", "expected_signed": True, "path": c4 / "IMG-20260410-WA0002.jpg"},
        {"case_id": "c4_messy_bank_match", "doc_ref": "Invoice ST/2526/0301 (phone photo)", "doc_type": "invoice", "expected_signed": None, "path": c4 / "IMG-20260410-WA0001.jpg"},
        # C5: 2 signed bilties
        {"case_id": "c5_broker_default_escalate", "doc_ref": "LR 6011 (RS/2526/0801)", "doc_type": "bilty", "expected_signed": True, "path": c5 / "IMG-20250810-WA0002.jpg"},
        {"case_id": "c5_broker_default_escalate", "doc_ref": "LR 6199 (RS/2526/0890)", "doc_type": "bilty", "expected_signed": True, "path": c5 / "IMG-20251020-WA0002.jpg"},
    ]


def _default_multimodal_claims() -> tuple[list[dict[str, Any]], list[Path]]:
    """10 real verbatim WhatsApp/panel claims across C1-C5 with ground-truth raw document images."""
    c1 = ROOT / "data/cases/c1_seasonal_return/seller/WhatsApp Chat with Gupta Ji Lucknow"
    c2 = ROOT / "data/cases/c2_unsigned_bilties/seller/WhatsApp Chat with Mahajan Ji Jaipur"
    c3 = ROOT / "data/cases/c3_silent_buyer_gujarati/seller/WhatsApp Chat with Patidar Vastra"
    c4 = ROOT / "data/cases/c4_messy_bank_match/seller/WhatsApp Chat with Agarwal Ji Kanpur"
    c5 = ROOT / "data/cases/c5_broker_default_escalate/seller/WhatsApp Chat with Mahesh Dalal"

    c1_imgs = sorted(c1.glob("*.jpg"))
    c2_imgs = sorted(c2.glob("*.jpg"))
    c3_imgs = sorted(c3.glob("*.jpg"))
    c4_imgs = sorted(c4.glob("*.jpg"))
    c5_imgs = sorted(c5.glob("*.jpg"))

    claims = [
        {
            "id": "c1_m0019_rtgs",
            "case_id": "c1_seasonal_return",
            "language": "hinglish",
            "claim": "60k RTGS kar diya Rangoli wale bill ka. UTR SBINR52026040412345678",
            "expected_image": c1 / "IMG-20260404-WA0001.jpg",
            "candidate_images": c1_imgs,
        },
        {
            "id": "c1_m0008_signed_bilty",
            "case_id": "c1_seasonal_return",
            "language": "hinglish",
            "claim": "Maal mil gaya, bilty pe sign karke transport wale ko de diya",
            "expected_image": c1 / "IMG-20260303-WA0002.jpg",
            "candidate_images": c1_imgs,
        },
        {
            "id": "c1_m0009_chunri_inv",
            "case_id": "c1_seasonal_return",
            "language": "hinglish",
            "claim": "Chunri print 300 piece bhejo. Lagan ka season hai, jaldi chahiye",
            "expected_image": c1 / "IMG-20260318-WA0001.jpg",
            "candidate_images": c1_imgs,
        },
        {
            "id": "c1_m0023_bandhej_inv",
            "case_id": "c1_seasonal_return",
            "language": "hinglish",
            "claim": "Bandhej 120 piece aa gaya",
            "expected_image": c1 / "IMG-20260406-WA0001.jpg",
            "candidate_images": c1_imgs,
        },
        {
            "id": "c1_m0027_return_bilty",
            "case_id": "c1_seasonal_return",
            "language": "hinglish",
            "claim": "Chunri mein colour nikal raha hai, customer wapas de rahe hain. 48 piece wapas bhej rahe hain",
            "expected_image": c1 / "IMG-20260522-WA0001.jpg",
            "candidate_images": c1_imgs,
        },
        {
            "id": "c2_m0010_hindi_denial",
            "case_id": "c2_unsigned_bilties",
            "language": "hindi_devanagari",
            "claim": "हमने जुलाई के बाद कोई माल नहीं लिया, सिर्फ बिल NS/2526/0110 का माल मिला था",
            "expected_image": c2 / "IMG-20260610-WA0001.jpg",
            "candidate_images": c2_imgs,
        },
        {
            "id": "c2_cn0162_credit_note",
            "case_id": "c2_unsigned_bilties",
            "language": "hinglish",
            "claim": "Invoice NS/2526/0162 ka 21,000 credit note CN-0162 rate shortage adjustment",
            "expected_image": c2 / "IMG-20260810-WA0001.jpg",
            "candidate_images": c2_imgs,
        },
        {
            "id": "c3_m0002_gujarati_patola",
            "case_id": "c3_silent_buyer_gujarati",
            "language": "gujarati",
            "claim": "નમસ્તે ભાઈ, પટોળા પ્રિન્ટનું બિલ PSM/2526/0201 અને બિલ્ટી મોકલું છું",
            "expected_image": c3 / "IMG-20260405-WA0001.jpg",
            "candidate_images": c3_imgs,
        },
        {
            "id": "c4_m0004_zari_inv",
            "case_id": "c4_messy_bank_match",
            "language": "hinglish",
            "claim": "Zari Border 200 piece aa gaya",
            "expected_image": c4 / "IMG-20260410-WA0001.jpg",
            "candidate_images": c4_imgs,
        },
        {
            "id": "c4_m0007_organza_inv",
            "case_id": "c4_messy_bank_match",
            "language": "hinglish",
            "claim": "Organza 150 piece mil gaya",
            "expected_image": c4 / "IMG-20260424-WA0001.jpg",
            "candidate_images": c4_imgs,
        },
        {
            "id": "c5_rs0844_eway",
            "case_id": "c5_broker_default_escalate",
            "language": "hinglish",
            "claim": "Verma Creations Banarasi Blend Lot 2 bill RS/2526/0844 ka e-Way Bill 1711 0000 8440",
            "expected_image": c5 / "IMG-20250915-WA0002.jpg",
            "candidate_images": c5_imgs,
        },
    ]
    all_imgs = c1_imgs + c2_imgs + c3_imgs + c4_imgs + c5_imgs
    return claims, all_imgs


def _needs_live_api(docs: list[dict[str, Any]], shootout_docs: list[dict[str, Any]], claims: list[dict[str, Any]]) -> bool:
    for d in docs:
        if not cache.is_cached(GDINO_MODEL, {"images": [d["path"]]}, labels=DEFAULT_LABELS):
            return True
    for d in shootout_docs:
        if not cache.is_cached(OWLV2_MODEL, {"images": [d["path"]]}, labels=DEFAULT_LABELS):
            return True
    for c in claims:
        cand_paths = [Path(p) for p in c["candidate_images"]]
        kwargs = {"instruction": DEFAULT_VL_INSTRUCTION}
        key = cache._key(VL_RERANK_MODEL, {"query": c["claim"], "images": cand_paths}, kwargs)
        if not (cache.CACHE / f"vlrerank_{key}.json").exists():
            return True
    return False


def _print_summary(report: dict[str, Any]) -> None:
    vx = report["visual_xray"]
    cmp = report["detector_comparison"]
    vl = report["multimodal_reranker"]
    print("\n=== Visual Bilty & Invoice Forensic X-Ray (Grounding-DINO) ===")
    print(
        f"Documents: {vx['n_documents']} | Bilties: {vx['bilty_rule_e1']['correct']}/{vx['bilty_rule_e1']['total']} "
        f"({vx['bilty_rule_e1']['accuracy'] * 100:.1f}% Rule E1 accuracy) | "
        f"Credits: {vx['total_credits']:.0f} (${vx['usd_cost']:.5f}) | Avg latency: {vx['avg_latency_ms']:.0f} ms"
    )
    for d in vx["documents"]:
        n_det = len(d["detections"])
        n_art = len(d["layout_artifacts"])
        print(
            f"  [{d['case_id'][:2].upper()}] {d['doc_ref']:<32} | {d['doc_type']:<7} | "
            f"det={n_det} art={n_art} ink={d['ink_forensics']['ack_zone_purple_blue_px']:>4}px | "
            f"{d['rule_e1_visual_verdict']}"
        )

    print("\n=== Detector Shootout: Grounding-DINO vs OWLv2 (4 docs) ===")
    for name, stats in cmp["summary"].items():
        det_ok = stats.get("detector_only_rule_e1_correct", stats["bilty_rule_e1_correct"])
        det_tot = stats.get("detector_only_rule_e1_total", stats["bilty_rule_e1_total"])
        print(
            f"  {name:<36} | cr/img={stats['credits_per_image']:>4.1f} | "
            f"avg_ms={stats['avg_latency_ms']:>6.1f} | clean_det={stats['total_clean_detections']:>2} | "
            f"best_stamp_score={stats['mean_signed_stamp_score']:.3f} | "
            f"det_only_e1={det_ok}/{det_tot} | fused_e1={stats['bilty_rule_e1_correct']}/{stats['bilty_rule_e1_total']}"
        )

    print("\n=== Multimodal Claim-to-Image VL Reranker (Qwen3-VL-Reranker-2B) ===")
    print(
        f"Claims: {vl['n_claims']} | Top-1 (R@1): {vl['top1_hits']}/{vl['n_claims']} ({vl['r_at_1'] * 100:.1f}%) | "
        f"MRR: {vl['mrr']:.4f} | Mean margin: {vl['mean_score_margin']:.4f} | "
        f"Credits: {vl['total_credits']:.0f} (${vl['usd_cost']:.5f}) | Avg latency: {vl['avg_latency_ms']:.0f} ms"
    )
    for r in vl["results"]:
        mark = "OK  " if r["top1_hit"] else f"R={r['rank']} "
        print(
            f"  [{mark}] {r['id']:<24} ({r['language']:<16}) | "
            f"top1={r['top1_score']:.4f} margin={r['margin']:+.4f} | {Path(r['predicted_image']).name}"
        )


def main() -> int:
    docs = _default_visual_benchmark_docs()
    shootout_indices = [4, 5, 0, 7]  # C2 signed LR 7101, C2 unsigned LR 7290, C1 signed LR 5521, C2 phone invoice
    shootout_docs = [docs[i] for i in shootout_indices]
    claims, all_imgs = _default_multimodal_claims()

    needs_live = _needs_live_api(docs, shootout_docs, claims)
    if needs_live and (cache._is_cache_only() or not os.getenv("SIE_API_KEY")):
        if OUTPUT_PATH.exists():
            print(
                f"[visual_forensics] SIE_API_KEY unset or demo mode with cache miss; "
                f"loading committed artifact {OUTPUT_PATH.relative_to(ROOT)}",
                file=sys.stderr,
            )
            report = json.loads(OUTPUT_PATH.read_text())
            _print_summary(report)
            return 0
        print("[visual_forensics] No SIE_API_KEY and no committed results file found.", file=sys.stderr)
        return 1

    # 1. Visual Forensic X-Ray across 14 case docs using Grounding-DINO
    doc_results: list[dict[str, Any]] = []
    bilty_total = 0
    bilty_correct = 0
    for spec in docs:
        res = analyze_document_visuals(spec["path"], doc_type=spec["doc_type"], model=GDINO_MODEL)
        res["case_id"] = spec["case_id"]
        res["doc_ref"] = spec["doc_ref"]
        res["expected_signed"] = spec["expected_signed"]
        if spec["doc_type"] == "bilty" and spec["expected_signed"] is not None:
            bilty_total += 1
            expected_verdict = "visual_stamp_detected" if spec["expected_signed"] else "unsigned_no_visual_stamp"
            res["rule_e1_match"] = res["rule_e1_visual_verdict"] == expected_verdict
            if res["rule_e1_match"]:
                bilty_correct += 1
        doc_results.append(res)

    vx_credits = sum(r["credits"] for r in doc_results)
    vx_avg_ms = sum(r["latency_ms"] for r in doc_results) / max(len(doc_results), 1)

    # 2. Head-to-head detector comparison: Grounding-DINO vs OWLv2 on 4 diverse docs
    comparison_rows: list[dict[str, Any]] = []
    model_stats: dict[str, dict[str, Any]] = {}
    for m_name in (GDINO_MODEL, OWLV2_MODEL):
        m_credits = 0.0
        m_lat = 0
        m_clean_det = 0
        m_signed_scores: list[float] = []
        m_bilty_ok = 0
        m_det_only_ok = 0
        m_bilty_tot = 0
        for spec in shootout_docs:
            r = analyze_document_visuals(spec["path"], doc_type=spec["doc_type"], model=m_name)
            m_credits += r["credits"]
            m_lat += r["latency_ms"]
            m_clean_det += len(r["detections"])
            if spec["expected_signed"] is True:
                m_signed_scores.append(r["best_localized_stamp_score"])
            if spec["doc_type"] == "bilty" and spec["expected_signed"] is not None:
                m_bilty_tot += 1
                exp = "visual_stamp_detected" if spec["expected_signed"] else "unsigned_no_visual_stamp"
                if r["rule_e1_visual_verdict"] == exp:
                    m_bilty_ok += 1
                det_has_stamp = any(
                    d["category"] in ("stamp", "signature", "seal") for d in r["detections"]
                )
                if det_has_stamp == bool(spec["expected_signed"]):
                    m_det_only_ok += 1
            comparison_rows.append(
                {
                    "doc_ref": spec["doc_ref"],
                    "doc_type": spec["doc_type"],
                    "expected_signed": spec["expected_signed"],
                    "image": r["image"],
                    "model": m_name,
                    "credits": r["credits"],
                    "usd_cost": r["usd_cost"],
                    "latency_ms": r["latency_ms"],
                    "raw_object_count": r["raw_object_count"],
                    "clean_detection_count": len(r["detections"]),
                    "layout_artifact_count": len(r["layout_artifacts"]),
                    "best_localized_stamp_score": r["best_localized_stamp_score"],
                    "rule_e1_visual_verdict": r["rule_e1_visual_verdict"],
                    "detections": r["detections"],
                }
            )
        n_s = len(shootout_docs)
        model_stats[m_name] = {
            "n_documents": n_s,
            "total_credits": round(m_credits, 2),
            "credits_per_image": round(m_credits / n_s, 2),
            "usd_cost": round(m_credits * USD_PER_CREDIT, 6),
            "avg_latency_ms": round(m_lat / n_s, 1),
            "total_clean_detections": m_clean_det,
            "mean_signed_stamp_score": round(
                sum(m_signed_scores) / max(len(m_signed_scores), 1), 4
            ),
            "detector_only_rule_e1_correct": m_det_only_ok,
            "detector_only_rule_e1_total": m_bilty_tot,
            "bilty_rule_e1_correct": m_bilty_ok,
            "bilty_rule_e1_total": m_bilty_tot,
        }

    # 3. Multimodal VL Reranker across 11 real claims (C1-C5)
    vl_report = score_claims_multimodal(claims, all_imgs, model=VL_RERANK_MODEL)

    # Aggregate total credits (avoid double counting the 4 GDINO docs already run in section 1)
    owl_only_credits = model_stats[OWLV2_MODEL]["total_credits"]
    grand_total_credits = round(vx_credits + owl_only_credits + vl_report["total_credits"], 2)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "models": {
            "primary_detector": GDINO_MODEL,
            "comparison_detector": OWLV2_MODEL,
            "multimodal_reranker": VL_RERANK_MODEL,
        },
        "bbox_coordinate_format": {
            "sie_raw_format": "[x, y, w, h] in absolute image pixels (verified empirically against PIL width/height)",
            "emitted_formats": {
                "bbox_px": "[x, y, w, h] integer pixels clamped to [0..width, 0..height]",
                "bbox_pct": "[x_pct, y_pct, w_pct, h_pct] 0-100 percentages for responsive SVG overlays",
            },
        },
        "visual_xray": {
            "model": GDINO_MODEL,
            "labels": DEFAULT_LABELS,
            "threshold": 0.25,
            "n_documents": len(doc_results),
            "bilty_rule_e1": {
                "correct": bilty_correct,
                "total": bilty_total,
                "accuracy": round(bilty_correct / max(bilty_total, 1), 4),
            },
            "total_credits": round(vx_credits, 2),
            "usd_cost": round(vx_credits * USD_PER_CREDIT, 6),
            "avg_latency_ms": round(vx_avg_ms, 1),
            "documents": doc_results,
        },
        "detector_comparison": {
            "n_documents": len(shootout_docs),
            "summary": model_stats,
            "rows": comparison_rows,
        },
        "multimodal_reranker": vl_report,
        "totals": {
            "unique_sie_credits": grand_total_credits,
            "unique_usd_cost": round(grand_total_credits * USD_PER_CREDIT, 6),
            "usd_per_credit": USD_PER_CREDIT,
        },
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    _print_summary(report)
    print(f"\nWrote {OUTPUT_PATH.relative_to(ROOT)} (unique SIE credits: {grand_total_credits:.0f} = ${grand_total_credits * USD_PER_CREDIT:.5f})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
