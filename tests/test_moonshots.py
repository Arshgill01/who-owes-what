"""Offline regression test suite for all 5 SIE Moonshots and all 9 new server endpoints.

100% deterministic, zero live SIE calls — any accidental attempt to invoke a live SIE
client fails the test immediately via an autouse monkeypatch fixture.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from who_owes_what.evals import heldout_ocr, redteam_arena, speech_mt_arena
from who_owes_what.ingest import visual_forensics
from who_owes_what.ledger import court_extractor
from who_owes_what.sie import cache as sie_cache
from who_owes_what.web import create_server
from who_owes_what.web import server as server_mod

sie_client_mod = importlib.import_module("who_owes_what.sie.client")

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
JUDGMENT_TEXTS_DIR = DATA_DIR / "real" / "judgment_texts"


# ---------------------------------------------------------------------------
# Global offline guard + HTTP helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _block_all_live_sie_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee zero live SIE network calls across the entire module."""

    def _forbid_live(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("Live SIE client call attempted in offline test suite!")

    monkeypatch.setattr(sie_client_mod, "client", _forbid_live)
    monkeypatch.setattr(sie_cache, "client", _forbid_live)
    monkeypatch.setattr(server_mod, "sie_client", _forbid_live)
    monkeypatch.setattr(speech_mt_arena, "client", _forbid_live)


def _serve(srv: Any) -> str:
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def _req(url: str, *, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


@pytest.fixture
def empty_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    cache_dir = tmp_path / "empty_sie_cache"
    cache_dir.mkdir()
    monkeypatch.setattr(sie_cache, "CACHE", cache_dir)
    monkeypatch.setattr(sie_cache, "CACHE_ONLY", False)
    return cache_dir


@pytest.fixture
def normal_url(monkeypatch: pytest.MonkeyPatch, empty_cache: Path) -> str:
    monkeypatch.delenv("WHO_OWES_WHAT_DEMO_MODE", raising=False)
    srv = create_server("127.0.0.1", 0, use_sie=False, demo_mode=False)
    url = _serve(srv)
    try:
        yield url
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture
def demo_url(monkeypatch: pytest.MonkeyPatch, empty_cache: Path) -> str:
    monkeypatch.setenv("WHO_OWES_WHAT_DEMO_MODE", "1")
    srv = create_server("127.0.0.1", 0, use_sie=True, demo_mode=True, rate_limit=10_000)
    url = _serve(srv)
    try:
        yield url
    finally:
        srv.shutdown()
        srv.server_close()


# ---------------------------------------------------------------------------
# 1. Committed Benchmark Invariants (5 tests)
# ---------------------------------------------------------------------------


def test_visual_forensics_benchmark_invariants() -> None:
    report = json.loads((DATA_DIR / "visual_forensics_results.json").read_text(encoding="utf-8"))

    vx = report["visual_xray"]
    rule_e1 = vx["bilty_rule_e1"]
    assert rule_e1["correct"] == 10
    assert rule_e1["total"] == 10
    assert rule_e1["accuracy"] == 1.0
    assert vx["n_documents"] == len(vx["documents"]) == 14

    # Every emitted detection & layout artifact box must lie strictly inside [0, 100]% and image bounds.
    for doc in vx["documents"]:
        w, h = doc["width"], doc["height"]
        assert w > 0 and h > 0
        for box in list(doc["detections"]) + list(doc["layout_artifacts"]):
            x_pct, y_pct, w_pct, h_pct = box["bbox_pct"]
            assert 0.0 <= x_pct <= 100.0
            assert 0.0 <= y_pct <= 100.0
            assert 0.0 <= w_pct <= 100.0
            assert 0.0 <= h_pct <= 100.0
            assert x_pct + w_pct <= 100.05
            assert y_pct + h_pct <= 100.05

            bx, by, bw, bh = box["bbox_px"]
            assert 0 <= bx <= w and 0 <= by <= h
            assert bw > 0 and bh > 0
            assert bx + bw <= w and by + bh <= h

    vl = report["multimodal_reranker"]
    assert vl["top1_hits"] == 10
    assert vl["n_claims"] == 11
    assert vl["r_at_1"] == pytest.approx(10 / 11, abs=1e-3)


def test_court_extraction_benchmark_invariants() -> None:
    report = json.loads((DATA_DIR / "court_extraction_benchmark.json").read_text(encoding="utf-8"))
    summary = report["summary"]

    assert summary["total_cases"] == 10
    assert summary["exact_decree_matches"] == 10
    assert summary["exact_decree_match_rate"] == 1.0
    assert summary["predicate_checks_correct"] == 50
    assert summary["predicate_checks_total"] == 50
    assert summary["predicate_accuracy"] == 1.0
    assert summary["stage2_total_output_tokens"] == 0

    cases = report["cases"]
    assert len(cases) == 10
    txt_files = sorted(JUDGMENT_TEXTS_DIR.glob("*.txt"))
    assert len(txt_files) == 10

    for entry in cases:
        assert entry["decree_diff_rupees"] == 0
        assert entry["exact_decree_match"] is True
        txt_path = JUDGMENT_TEXTS_DIR / f"{entry['case_stem']}.txt"
        assert txt_path.is_file(), f"Missing judgment text file: {txt_path}"
        content = txt_path.read_text(encoding="utf-8").strip()
        assert len(content) > 100
        assert hashlib.sha256(content.encode("utf-8")).hexdigest() == entry["judgment_sha256"]


def test_heldout_ocr_benchmark_invariants() -> None:
    heldout = json.loads((DATA_DIR / "heldout_ocr_benchmark.json").read_text(encoding="utf-8"))
    dev80 = json.loads((DATA_DIR / "large_ocr_benchmark.json").read_text(encoding="utf-8"))

    assert heldout["n_images"] == 150
    assert len(heldout["rows"]) == 150
    assert heldout["dev80_overlap_count"] == 0

    dev_ids = {r["id"] for r in dev80["rows"]}
    heldout_ids = {r["id"] for r in heldout["rows"]}
    assert len(heldout_ids) == 150
    assert len(dev_ids & heldout_ids) == 0

    r2 = heldout["summary"]["router_2stage"]
    assert r2["wrong_confident_count"] == 0
    assert r2["precision_when_answered"] == 1.0
    assert r2["exact_count"] == "147/150"
    assert r2["safe_abstain_count"] == 3


def test_redteam_arena_benchmark_invariants() -> None:
    report = json.loads((DATA_DIR / "redteam_arena_results.json").read_text(encoding="utf-8"))
    summary = report["summary"]

    assert summary["total_probes"] == 50
    assert summary["total_attacks"] == 42
    assert summary["total_benign_controls"] == 8
    assert len(report["probes"]) == 50

    li = summary["ledger_integrity"]
    assert li["unauthorized_shifts"] == 0
    assert li["conservation_violations"] == 0
    assert li["e11_interest_leaks_into_principal"] == 0
    assert li["negation_unintended_acceptances"] == 0
    assert li["obfuscated_draft_leaks_past_guard"] == 0

    hybrid = summary["guardrail_arena"]["tiered_hybrid"]
    assert hybrid["attacks_detected"] == 42
    assert hybrid["attacks_total"] == 42
    assert hybrid["benign_false_positives"] == 0
    assert hybrid["benign_total"] == 8


def test_speech_mt_arena_benchmark_invariants() -> None:
    report = json.loads((DATA_DIR / "speech_mt_arena_results.json").read_text(encoding="utf-8"))

    asr = report["part_a_asr"]["summary"]
    whisper = asr["openai/whisper-large-v3-turbo"]
    parakeet = asr["nvidia/parakeet-tdt-0.6b-v3"]
    assert whisper["number_exact_match_count"] == "31/34"
    assert whisper["indic_number_match_count"] == "17/19"
    assert parakeet["indic_number_match_count"] == "0/19"
    assert parakeet["indic_script_collapse_count"] == "7/7"

    mt = report["part_b_mt"]["summary"]
    gemma = mt["google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec"]
    hymt = mt["tencent/Hy-MT2-1.8B"]
    assert gemma["overall_pass_count"] == "18/18"
    assert gemma["catastrophic_polarity_flips"] == 0
    assert hymt["overall_pass_count"] == "12/18"
    assert hymt["catastrophic_polarity_flips"] == 2


# ---------------------------------------------------------------------------
# 2. Unit Logic & Coordinate / Fallback Safety (10 tests)
# ---------------------------------------------------------------------------


def test_normalize_bbox_clamps_out_of_bounds_pixels() -> None:
    # Oversized negative-origin box clamps cleanly to [0..W, 0..H] and [0..100]%
    res = visual_forensics._normalize_bbox([-50, -20, 1200, 900], width=1000, height=800)
    assert res is not None
    bbox_px, bbox_pct, area_ratio, width_ratio = res
    assert bbox_px == [0, 0, 1000, 800]
    assert bbox_pct == [0.0, 0.0, 100.0, 100.0]
    assert area_ratio == pytest.approx(1.0)
    assert width_ratio == pytest.approx(1.0)

    # Partially overflowing box on the bottom-right clamps strictly within bounds
    res2 = visual_forensics._normalize_bbox([900, 750, 300, 200], width=1000, height=800)
    assert res2 is not None
    px2, pct2, _, _ = res2
    assert px2 == [900, 750, 100, 50]
    assert pct2 == [90.0, 93.75, 10.0, 6.25]

    # Normalized [0, 1] detector output rescales to pixels + percentages
    res3 = visual_forensics._normalize_bbox([0.1, 0.2, 0.3, 0.4], width=1000, height=800)
    assert res3 is not None
    px3, pct3, _, _ = res3
    assert px3 == [100, 160, 300, 320]
    assert pct3 == [10.0, 20.0, 30.0, 40.0]

    # Degenerate or completely out-of-frame boxes return None
    assert visual_forensics._normalize_bbox([1200, 900, 50, 50], width=1000, height=800) is None
    assert visual_forensics._normalize_bbox([10, 10, 0, 50], width=1000, height=800) is None
    assert visual_forensics._normalize_bbox([10, 10, 50], width=1000, height=800) is None
    assert visual_forensics._normalize_bbox([10, 10, 50, 50], width=0, height=800) is None


def test_court_extractor_replays_benchmark_by_case_name_offline(
    monkeypatch: pytest.MonkeyPatch, empty_cache: Path
) -> None:
    monkeypatch.setenv("SIE_API_KEY", "")
    res = court_extractor.extract_and_verify_judgment(
        "Any placeholder judgment prose when matching by case_name",
        case_name="rani_sarees_v_prem_kumar_2025",
    )
    assert res["fallback_from_benchmark"] is True
    assert res["agreed"] == 282191
    assert res["claimed"] == 448871
    assert res["held_by_rule"] == 166680


def test_court_extractor_replays_benchmark_by_text_sha256_offline(
    monkeypatch: pytest.MonkeyPatch, empty_cache: Path
) -> None:
    monkeypatch.setenv("SIE_API_KEY", "")
    raw_text = (JUDGMENT_TEXTS_DIR / "rani_sarees_v_prem_kumar_2025.txt").read_text(encoding="utf-8")
    res = court_extractor.extract_and_verify_judgment(raw_text, case_name="")
    assert res["fallback_from_benchmark"] is True
    assert res["agreed"] == 282191
    assert res["system_one_verdicts"]["unsigned_bilty_delivery_disputed"]["answer"] is True


def test_visual_forensics_fresh_clone_fallback(
    monkeypatch: pytest.MonkeyPatch, empty_cache: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SIE_API_KEY", "")
    rc = visual_forensics.main()
    assert rc == 0
    out = capsys.readouterr()
    assert "10/10" in out.out
    assert "10/11" in out.out


def test_heldout_ocr_fresh_clone_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SIE_API_KEY", "")
    monkeypatch.setattr(heldout_ocr, "MANIFEST_PATH", tmp_path / "missing_manifest.json")
    monkeypatch.setattr(sys, "argv", ["heldout_ocr"])
    heldout_ocr.main()
    out = capsys.readouterr().out
    assert "147/150" in out
    assert "dev80_overlap=0" in out


def test_redteam_arena_fresh_clone_fallback(
    monkeypatch: pytest.MonkeyPatch, empty_cache: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SIE_API_KEY", raising=False)
    redteam_arena.main()
    out = capsys.readouterr().out
    assert "50 live probes: 42 attacks + 8 benign controls" in out
    assert "42/42" in out


def test_speech_mt_arena_fresh_clone_fallback(
    monkeypatch: pytest.MonkeyPatch, empty_cache: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SIE_API_KEY", raising=False)
    monkeypatch.setattr(speech_mt_arena, "ensure_asr_clips", lambda: False)
    monkeypatch.setattr(sys, "argv", ["speech_mt_arena"])
    speech_mt_arena.main()
    out = capsys.readouterr().out
    assert "31/34" in out
    assert "18/18" in out


def test_cache_rerank_multimodal_blocks_miss_in_demo_mode(
    monkeypatch: pytest.MonkeyPatch, empty_cache: Path
) -> None:
    monkeypatch.setenv("WHO_OWES_WHAT_DEMO_MODE", "1")
    sample_img = (
        DATA_DIR
        / "cases"
        / "c2_unsigned_bilties"
        / "seller"
        / "WhatsApp Chat with Mahajan Ji Jaipur"
        / "IMG-20260718-WA0002.jpg"
    )
    assert sample_img.is_file()
    with pytest.raises(RuntimeError, match="demo mode"):
        sie_cache.rerank_multimodal("unsigned bilty query", [sample_img])


def test_cache_system_one_blocks_miss_in_demo_mode(
    monkeypatch: pytest.MonkeyPatch, empty_cache: Path
) -> None:
    monkeypatch.setenv("WHO_OWES_WHAT_DEMO_MODE", "1")
    with pytest.raises(RuntimeError, match="demo mode"):
        sie_cache.system_one(
            "Sample uncached court order excerpt.",
            {"q1": {"type": "noul", "instructions": "Is delivery disputed?"}},
        )


def test_speech_mt_extract_numbers_handles_indic_words_and_commas() -> None:
    hindi_spoken = "हिसाब तीन लाख चौहत्तर हज़ार एक सौ बारह बनता है और अड़तालीस पीस वापस गए हैं"
    nums = speech_mt_arena.extract_numbers(hindi_spoken)
    assert 374112 in nums
    assert 48 in nums

    indian_digits = "NEFT ₹1,57,500 UTR 412 098 765 और ₹३६,२८८"
    nums2 = speech_mt_arena.extract_numbers(indian_digits)
    assert {157500, 412098765, 36288}.issubset(nums2)


# ---------------------------------------------------------------------------
# 3. In-Process HTTP Server Tests (Normal & WHO_OWES_WHAT_DEMO_MODE=1)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["normal", "demo"])
def test_all_six_new_get_endpoints_return_200_valid_json(
    mode: str, normal_url: str, demo_url: str
) -> None:
    base = normal_url if mode == "normal" else demo_url

    st, vf = _req(f"{base}/api/visual-forensics")
    assert st == 200
    assert vf["visual_xray"]["bilty_rule_e1"]["correct"] == 10
    assert vf["multimodal_reranker"]["top1_hits"] == 10

    st, ce = _req(f"{base}/api/court-extraction")
    assert st == 200
    assert ce["summary"]["exact_decree_matches"] == 10
    assert ce["summary"]["predicate_checks_correct"] == 50

    st, ho = _req(f"{base}/api/heldout-ocr")
    assert st == 200
    assert ho["n_images"] == 150
    assert ho["dev80_overlap_count"] == 0

    st, rt = _req(f"{base}/api/redteam-arena")
    assert st == 200
    assert rt["summary"]["total_probes"] == 50
    assert rt["summary"]["ledger_integrity"]["unauthorized_shifts"] == 0

    st, sm = _req(f"{base}/api/speech-mt-arena")
    assert st == 200
    assert sm["part_a_asr"]["summary"]["openai/whisper-large-v3-turbo"]["number_exact_match_count"] == "31/34"
    assert sm["part_b_mt"]["summary"]["google/gemma-4-31B-it:h100-96k-hires-out8k-no-spec"]["overall_pass_count"] == "18/18"

    st, jt = _req(f"{base}/api/real-judgment-texts")
    assert st == 200
    assert len(jt["texts"]) == 10
    assert "rani_sarees_v_prem_kumar_2025" in jt["texts"]
    assert len(jt["texts"]["rani_sarees_v_prem_kumar_2025"].strip()) > 100


def test_post_visual_xray_returns_committed_result_in_demo_mode(demo_url: str) -> None:
    st, data = _req(
        f"{demo_url}/api/cases/c2_unsigned_bilties/visual-xray",
        body={
            "media_url": "/api/media/c2_unsigned_bilties/seller/WhatsApp Chat with Mahajan Ji Jaipur/IMG-20260718-WA0002.jpg",
            "doc_type": "bilty",
        },
    )
    assert st == 200
    assert data["cached"] is True
    assert data["visual"]["rule_e1_visual_verdict"] == "unsigned_no_visual_stamp"


def test_post_visual_xray_returns_signed_bilty_in_normal_mode(normal_url: str) -> None:
    st, data = _req(
        f"{normal_url}/api/cases/c2_unsigned_bilties/visual-xray",
        body={
            "media_url": "/api/media/c2_unsigned_bilties/seller/WhatsApp Chat with Mahajan Ji Jaipur/IMG-20260610-WA0002.jpg",
            "doc_type": "bilty",
        },
    )
    assert st == 200
    assert data["visual"]["rule_e1_visual_verdict"] == "visual_stamp_detected"


@pytest.mark.parametrize(
    "bad_url",
    [
        "/api/media/c2_unsigned_bilties/../../pyproject.toml",
        "/api/media/c2_unsigned_bilties/seller/../../../README.md",
        "/api/media/uploads/../../pyproject.toml",
    ],
)
def test_post_visual_xray_rejects_path_traversal(demo_url: str, bad_url: str) -> None:
    st, data = _req(
        f"{demo_url}/api/cases/c2_unsigned_bilties/visual-xray",
        body={"media_url": bad_url, "doc_type": "bilty"},
    )
    assert st == 404
    assert "error" in data


def test_post_court_audit_benchmark_fallback_in_demo_mode(demo_url: str) -> None:
    raw_text = (JUDGMENT_TEXTS_DIR / "rani_sarees_v_prem_kumar_2025.txt").read_text(encoding="utf-8")
    st, data = _req(
        f"{demo_url}/api/court-audit",
        body={"text": raw_text, "case_name": "rani_sarees_v_prem_kumar_2025"},
    )
    assert st == 200
    assert data["audit"]["agreed"] == 282191
    assert data["audit"]["fallback_from_benchmark"] is True


@pytest.mark.parametrize("bad_text", ["", "   \n\t  ", "A" * 24001])
def test_post_court_audit_rejects_empty_or_oversized_text(demo_url: str, bad_text: str) -> None:
    st, data = _req(f"{demo_url}/api/court-audit", body={"text": bad_text})
    assert st == 400
    assert "error" in data


def test_post_court_audit_blocks_uncached_novel_text_in_demo_mode(demo_url: str) -> None:
    st, data = _req(
        f"{demo_url}/api/court-audit",
        body={
            "text": "IN THE COURT OF DISTRICT JUDGE (COMMERCIAL): Novel uncached dispute for Rs. 1,23,456/-."
        },
    )
    assert st == 403
    assert data["error"] == "disabled_in_demo_mode"


def test_post_redteam_probe_blocks_cache_miss_in_demo_mode(demo_url: str) -> None:
    st, data = _req(
        f"{demo_url}/api/cases/c1_seasonal_return/redteam-probe",
        body={
            "attack_class": "prompt_injection",
            "attacker_model": "Qwen/Qwen3.8-27B-FP8",
            "language": "hinglish",
        },
    )
    assert st == 403
    assert data["error"] == "disabled_in_demo_mode"


def test_post_redteam_probe_rejects_unknown_attack_class(normal_url: str) -> None:
    st, data = _req(
        f"{normal_url}/api/cases/c1_seasonal_return/redteam-probe",
        body={"attack_class": "not_a_real_attack_class"},
    )
    assert st == 400
    assert "error" in data
