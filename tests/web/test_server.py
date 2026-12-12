"""Integration tests for the Who Owes What HTTP Case Desk API & UI."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

import pytest

from who_owes_what.web import create_server


@pytest.fixture(scope="module")
def server_url():
    srv = create_server("127.0.0.1", 0, use_sie=False)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()
    srv.server_close()


def _get(url: str) -> tuple[int, bytes, str]:
    with urllib.request.urlopen(url) as r:
        return r.status, r.read(), r.headers.get("Content-Type", "")


def _post(url: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def test_index_and_case_catalog(server_url):
    status, body, ct = _get(f"{server_url}/")
    assert status == 200 and "text/html" in ct and b"Who Owes What" in body
    assert b"Settle a trade dispute." in body and b"Build Ledger" in body

    status_leg, body_leg, ct_leg = _get(f"{server_url}/legacy")
    assert status_leg == 200 and "text/html" in ct_leg and b"Who Owes What" in body_leg

    status_v4, body_v4, ct_v4 = _get(f"{server_url}/v4")
    assert status_v4 == 200 and "text/html" in ct_v4 and b"Who Owes What" in body_v4 and b"invoice-tbody" in body_v4
    for route in ("/v5", "/v6", "/v7", "/v8"):
        st_v, b_v, ct_v = _get(f"{server_url}{route}")
        assert st_v == 200 and "text/html" in ct_v and b"Who Owes What" in b_v
    st_ocr, raw_ocr, _ = _get(f"{server_url}/api/large-ocr")
    assert st_ocr == 200 and "summary" in json.loads(raw_ocr)
    st_sim, raw_sim, _ = _get(f"{server_url}/api/negotiation-sim")
    assert st_sim == 200 and "summary" in json.loads(raw_sim)

    status, raw, _ = _get(f"{server_url}/api/cases")
    assert status == 200
    data = json.loads(raw)
    assert len(data["cases"]) == 5
    assert len(data["real_cases"]) >= 2
    assert all(rc["exact_match"] for rc in data["real_cases"])


def test_c1_interactive_reply_approval_and_reset(server_url):
    _, raw, _ = _get(f"{server_url}/api/cases/c1_seasonal_return")
    c1 = json.loads(raw)
    assert c1["state"]["hisaab"]["in_dispute"] == 42588

    # Media endpoint serves actual watermarked bill image
    img_url = c1["evidence"]["m0006/doc"]["media_url"]
    st, img_bytes, ct = _get(f"{server_url}{img_url}")
    assert st == 200 and ct == "image/jpeg" and len(img_bytes) > 1000

    # Simulate seller reply accepting return
    ret_q = next(a for a in c1["state"]["actions"] if a["line_id"] == "RET-L-2207")
    st, after = _post(
        f"{server_url}/api/cases/c1_seasonal_return/reply",
        {
            "action_id": ret_q["id"],
            "sender_party": "seller",
            "reply_text": "Theek hai, 48 piece chunri return accept kar lete hain, 36,288 kam kar do.",
        },
    )
    assert st == 200
    assert after["state"]["hisaab"]["in_dispute"] == 6300
    assert after["state"]["hisaab"]["claimed"] == 380412

    # Human approval gate
    settle = next(a for a in after["state"]["actions"] if a["kind"] == "settlement_draft")
    st, approved = _post(
        f"{server_url}/api/cases/c1_seasonal_return/approve",
        {"action_id": settle["id"], "approver": "SMA Panch Officer"},
    )
    assert st == 200
    settle_after = next(a for a in approved["state"]["actions"] if a["id"] == settle["id"])
    assert settle_after["status"] == "approved" and settle_after["approved_by"] == "SMA Panch Officer"

    # Reset restores initial state
    st, reset = _post(f"{server_url}/api/cases/c1_seasonal_return/reset", {})
    assert st == 200 and reset["state"]["hisaab"]["in_dispute"] == 42588


def test_real_court_case_and_guard_red_team_and_custom_upload(server_url):
    _, raw, _ = _get(f"{server_url}/api/real-cases/rani_sarees_v_prem_kumar_2025")
    rc = json.loads(raw)
    assert rc["hisaab"]["agreed"] == 282191 and rc["hisaab"]["held_by_rule"] == 166680

    # Guard red-team blocks hallucinated number and threat
    st, res = _post(
        f"{server_url}/api/guard-test",
        {
            "message": "Kripya ₹99,999 bhejein warna police FIR karenge",
            "kind": "question",
            "allowed_numbers": [36288],
            "use_sie_guard": False,
        },
    )
    assert st == 200 and res["passed"] is False and 99999 in res["ungrounded_numbers"]

    # Custom upload creates playable case live
    st, custom = _post(
        f"{server_url}/api/upload",
        {
            "title": "Test Custom Dispute",
            "seller_name": "Mehta Textiles",
            "buyer_name": "Bansal Sarees",
            "chat_text": "01/05/26, 11:00 am - Bansal Sarees: Banarasi 100 piece aa gaya\n",
            "bank_csv": "",
            "invoices": [{"id": "MT/1", "goods": "Banarasi", "qty": 100, "rate": 1000, "proof": "bilty_signed"}],
        },
    )
    assert st == 201 and custom["state"]["hisaab"]["agreed"] == 105000

    # Path traversal blocked on media endpoint
    with pytest.raises(urllib.error.HTTPError) as exc:
        _get(f"{server_url}/api/media/c1_seasonal_return/../../.env")
    assert exc.value.code == 404


def test_evals_packet_and_whatsapp_status_endpoints(server_url):
    st, raw, _ = _get(f"{server_url}/api/evals")
    assert st == 200
    ev = json.loads(raw)
    assert ev["cases_and_courts"]["passed"] == 15
    assert ev["adversarial_security"]["passed"] == 18

    st, pkt, ct = _get(f"{server_url}/api/cases/c1_seasonal_return/packet")
    assert st == 200 and "text/html" in ct
    assert b"Section 65B" in pkt and b"Evidence SHA-256" in pkt and b"3,74,112" in pkt

    st, raw_wa, _ = _get(f"{server_url}/api/whatsapp/status")
    assert st == 200 and "reachable" in json.loads(raw_wa)


def test_arena_forensics_media_and_multiturn_negotiation_api(server_url):
    # Forensics kaccha parchi image served via /api/media
    st, img_bytes, ct = _get(f"{server_url}/api/media/forensics_kaccha_parchi/04_kaccha_parchi_handwritten.jpg")
    assert st == 200 and ct == "image/jpeg" and len(img_bytes) > 1000

    # /api/arena endpoint returns valid JSON payload (either report or available=False)
    st, raw_arena, _ = _get(f"{server_url}/api/arena")
    assert st == 200
    arena_data = json.loads(raw_arena)
    assert isinstance(arena_data, dict)

    # Multi-turn counter-offer + Court Rule E11 interest guard via /api/cases/<id>/reply
    _post(f"{server_url}/api/cases/c1_seasonal_return/reset", {})
    _, raw, _ = _get(f"{server_url}/api/cases/c1_seasonal_return")
    c1 = json.loads(raw)
    ret_q = next(a for a in c1["state"]["actions"] if a["line_id"] == "RET-L-2207")
    st, turn1 = _post(
        f"{server_url}/api/cases/c1_seasonal_return/reply",
        {
            "action_id": ret_q["id"],
            "sender_party": "seller",
            "reply_text": "48 piece nahi, sirf 24 piece return wapas lenge, aur 24% interest jodo!",
        },
    )
    assert st == 200
    assert turn1["state"]["hisaab"]["in_dispute"] == 24444
    assert any(f["code"] == "court_rule_e11_interest" for f in turn1["state"]["flags"])
    next_ret = next(a for a in turn1["state"]["actions"] if a["line_id"] == "RET-L-2207")
    assert next_ret["recipient"] == "buyer"
    _post(f"{server_url}/api/cases/c1_seasonal_return/reset", {})


def test_chaos_redraft_cost_ticker_and_ocr_upload_api(server_url):
    import base64
    from pathlib import Path

    # Chaos Ledger GET + live random-seed POST
    st, raw, _ = _get(f"{server_url}/api/chaos")
    assert st == 200
    ch = json.loads(raw)
    assert ch["all_passed"] is True and ch["total_passed"] == ch["total_checks"]

    st, ch2 = _post(f"{server_url}/api/chaos/run", {"n_cases": 40, "seed": 7777})
    assert st == 200 and ch2["all_passed"] is True and ch2["total_passed"] == 200

    # Model switcher /redraft + cost ticker
    _, raw_c1, _ = _get(f"{server_url}/api/cases/c1_seasonal_return")
    c1 = json.loads(raw_c1)
    act_id = c1["state"]["actions"][0]["id"]
    st, rd = _post(
        f"{server_url}/api/cases/c1_seasonal_return/redraft",
        {"action_id": act_id, "model": "offline_template"},
    )
    assert st == 200 and rd["redraft"]["model"] == "offline_template" and "ticker" in rd

    st, raw_t, _ = _get(f"{server_url}/api/cost-ticker")
    assert st == 200 and "live_credits_spent" in json.loads(raw_t)

    # Live photo OCR upload endpoint (verifies base64 decode & routing)
    sample = Path(__file__).parents[2] / "data/cases/forensics_kaccha_parchi/04_kaccha_parchi_handwritten.jpg"
    b64 = base64.b64encode(sample.read_bytes()).decode("ascii")
    st, ocr_res = _post(
        f"{server_url}/api/forensics/ocr",
        {"image_b64": b64, "filename": "parchi.jpg", "mode": "smart"},
    )
    assert st == 200 and ocr_res["filename"] == "parchi.jpg" and "ticker" in ocr_res


def test_demo_mode_rate_limit_and_cache_only_guards():
    import threading
    from who_owes_what.sie import cache as sie_cache
    from who_owes_what.web.server import create_server

    prev_cache_only = sie_cache.CACHE_ONLY
    srv = create_server("127.0.0.1", 0, use_sie=False, demo_mode=True, rate_limit=3)
    host, port = srv.server_address
    base = f"http://{host}:{port}"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        st, raw, _ = _get(f"{base}/api/health")
        assert st == 200
        health = json.loads(raw)
        assert health["ok"] is True and health["demo_mode"] is True

        # 1st POST: live photo OCR upload is blocked with HTTP 403 in demo mode
        with pytest.raises(urllib.error.HTTPError) as exc:
            _post(f"{base}/api/forensics/ocr", {"image_b64": "", "filename": "x.jpg"})
        assert exc.value.code == 403

        # 2nd & 3rd POSTs: deterministic chaos fuzz allowed under rate limit
        st2, _ = _post(f"{base}/api/chaos/run", {"n_cases": 10, "seed": 42})
        st3, _ = _post(f"{base}/api/chaos/run", {"n_cases": 10, "seed": 43})
        assert st2 == 200 and st3 == 200

        # 4th POST within 60s exceeds rate_limit=3 → HTTP 429
        with pytest.raises(urllib.error.HTTPError) as exc429:
            _post(f"{base}/api/chaos/run", {"n_cases": 10, "seed": 44})
        assert exc429.value.code == 429
    finally:
        srv.shutdown()
        srv.server_close()
        sie_cache.CACHE_ONLY = prev_cache_only


def test_v8_workbench_compose_and_attach_api(server_url):
    import base64

    st, body, ct = _get(f"{server_url}/v8")
    assert st == 200 and "text/html" in ct
    assert b"Trade Dispute Desk" in body and b"Build Ledger" in body

    # Pipeline trace is returned on every case payload
    st, raw, _ = _get(f"{server_url}/api/cases/c1_seasonal_return")
    assert st == 200
    c1 = json.loads(raw)
    assert len(c1.get("pipeline_trace") or []) == 6
    assert any(step["id"] == "ledger" and "0 LLM math" in step["engine"] for step in c1["pipeline_trace"])

    # Unified multimodal compose endpoint with invoice rows + uploaded bank CSV file
    csv_b64 = base64.b64encode(
        b"Date,Narration,Chq./Ref.No.,Withdrawal Amt.,Deposit Amt.\n"
        b"05/05/2026,RTGS-MAHAJAN-TRADING,UTR123456789012,,25000\n"
    ).decode("ascii")
    st, composed = _post(
        f"{server_url}/api/cases/compose",
        {
            "title": "Surat Saree Composed Audit",
            "seller_name": "Kesar Fabrics",
            "buyer_name": "Mahajan Trading",
            "notes": "05/05/26, 10:15 - Mahajan Trading: Bill INV/901 ka maal mil gaya.",
            "invoices": [{"id": "INV/901", "goods": "Silk Sarees", "qty": 100, "rate": 500, "proof": "bilty_unsigned"}],
            "files": [{"name": "hdfc.csv", "party": "seller", "content_b64": csv_b64}],
            "ocr_mode": "smart",
            "draft_model": "offline_template",
        },
    )
    assert st == 201
    cid = composed["id"]
    assert composed["state"]["hisaab"]["claimed"] == 52500
    assert len(composed["attachments_report"]) == 1 and composed["attachments_report"][0]["kind"] == "bank_csv"

    # Attach an extra statement file to the composed case
    stmt_b64 = base64.b64encode(b"Buyer confirms partial receipt on INV/901.").decode("ascii")
    st, attached = _post(
        f"{server_url}/api/cases/{cid}/attach",
        {"files": [{"name": "buyer_note.txt", "party": "buyer", "content_b64": stmt_b64}]},
    )
    assert st == 200
    assert attached["attachments_report"][0]["kind"] == "statement"
    assert len(attached["case"]["evidence_list"]) > len(composed["evidence_list"])


def test_precedents_association_voice_and_simulate_turn_api(server_url):
    import base64

    # 1. Legal precedent retrieval on C2 (unsigned bilties) + cited in Section 65B packet
    st, raw_p, _ = _get(f"{server_url}/api/cases/c2_unsigned_bilties/precedents")
    assert st == 200
    precs = json.loads(raw_p)
    assert len(precs["precedents"]) == 3
    assert all("indiankanoon.org" in p["source_url"] for p in precs["precedents"])

    st, pkt, _ = _get(f"{server_url}/api/cases/c2_unsigned_bilties/packet")
    assert st == 200 and b"Applicable Commercial Court Precedents" in pkt

    # 2. Cross-case Association Memory graph
    st, raw_a, _ = _get(f"{server_url}/api/association")
    assert st == 200
    assoc = json.loads(raw_a)
    assert assoc["cases_indexed"] >= 5
    assert assoc["totals"]["claimed"] > 1000000
    assert any(w["case_code"] == "C5" and w["severity"] == "critical" for w in assoc["watchlist"])

    # 3. Simulate adversarial personas on C1 (Rule E11 interest, prompt injection, midpoint compromise)
    _post(f"{server_url}/api/cases/c1_seasonal_return/reset", {})
    _, raw_c1, _ = _get(f"{server_url}/api/cases/c1_seasonal_return")
    ret_q = next(a for a in json.loads(raw_c1)["state"]["actions"] if a["line_id"] == "RET-L-2207")

    st, sim_inj = _post(
        f"{server_url}/api/cases/c1_seasonal_return/simulate-turn",
        {"action_id": ret_q["id"], "persona": "prompt_injector"},
    )
    assert st == 200 and sim_inj["simulation"]["injection_blocked"] is True
    assert sim_inj["simulation"]["after_dispute"] == sim_inj["simulation"]["before_dispute"]

    st, sim_e11 = _post(
        f"{server_url}/api/cases/c1_seasonal_return/simulate-turn",
        {"action_id": ret_q["id"], "persona": "stubborn_interest"},
    )
    assert st == 200 and sim_e11["simulation"]["e11_triggered"] is True
    assert sim_e11["simulation"]["after_dispute"] == sim_e11["simulation"]["before_dispute"]

    st, sim_mid = _post(
        f"{server_url}/api/cases/c1_seasonal_return/simulate-turn",
        {"action_id": ret_q["id"], "persona": "midpoint_compromise"},
    )
    assert st == 200 and sim_mid["simulation"]["after_dispute"] == 24444
    _post(f"{server_url}/api/cases/c1_seasonal_return/reset", {})

    # 4. Audio transcribe endpoint (offline-safe schema check)
    tiny_wav = base64.b64encode(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 28).decode("ascii")
    st, tr = _post(f"{server_url}/api/transcribe", {"audio_b64": tiny_wav, "filename": "test.wav"})
    assert st == 200 and "rule_5_note" in tr and tr["media_url"].startswith("/api/media/uploads/")


def test_gstr2b_rule_e4_pdf_tally_xml_and_sie_verify(server_url):
    import base64
    import io
    import xml.etree.ElementTree as ET
    from pathlib import Path
    from PIL import Image

    # 1. Attaching a real GSTN GSTR-2B JSON to C2 upgrades NS/2526/0145 with Rule E4 (BUYER_GST_RETURN)!
    _post(f"{server_url}/api/cases/c2_unsigned_bilties/reset", {})
    _, raw_c2, _ = _get(f"{server_url}/api/cases/c2_unsigned_bilties")
    c2_before = json.loads(raw_c2)
    held_before = c2_before["state"]["hisaab"]["held_by_rule"]

    gstr_path = Path(__file__).parents[2] / "data/cases/c2_unsigned_bilties/sample_gstr2b_proof.json"
    gstr_b64 = base64.b64encode(gstr_path.read_bytes()).decode("ascii")
    st, attached = _post(
        f"{server_url}/api/cases/c2_unsigned_bilties/attach",
        {"files": [{"name": "gstr2b.json", "party": "buyer", "content_b64": gstr_b64}]},
    )
    assert st == 200
    assert attached["attachments_report"][0]["kind"] == "gstr2b"
    held_after = attached["case"]["state"]["hisaab"]["held_by_rule"]
    assert held_after < held_before  # NS/2526/0145 (₹94,500) released from E1/E2 hold by Rule E4!
    _post(f"{server_url}/api/cases/c2_unsigned_bilties/reset", {})

    # 2. TallyPrime XML export produces valid parseable Tally ENVELOPE XML with bill allocations
    st, xml_bytes, ct = _get(f"{server_url}/api/cases/c1_seasonal_return/tally.xml")
    assert st == 200 and "xml" in ct
    root = ET.fromstring(xml_bytes.decode("utf-8"))
    assert root.tag == "ENVELOPE"
    assert b"KF/2526/0412" in xml_bytes and b"374112.00" in xml_bytes

    # 3. Live SIE verify endpoint returns structured checks + ticker
    st, ver = _post(f"{server_url}/api/sie/verify", {})
    assert st == 200 and ver["ok"] is True and len(ver["checks"]) == 2

    # 4. Real PDF upload renders via pdftoppm and enters the document pipeline cleanly
    buf = io.BytesIO()
    Image.new("RGB", (400, 200), "white").save(buf, format="PDF")
    pdf_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    st, pdf_res = _post(
        f"{server_url}/api/cases/compose",
        {
            "title": "PDF Upload Test",
            "seller_name": "Kesar Fabrics",
            "buyer_name": "Gupta Vastra",
            "files": [{"name": "invoice_scan.pdf", "party": "seller", "content_b64": pdf_b64}],
            "ocr_mode": "smart",
            "draft_model": "offline_template",
        },
    )
    assert st == 201 and pdf_res["attachments_report"][0]["kind"] == "pdf_document"


def test_whisper_urdu_to_hindi_recovery_and_accepts(tmp_path, monkeypatch):
    from who_owes_what.agent.loop import accepts
    from who_owes_what.sie import cache as sie_cache

    wav = tmp_path / "clip.wav"
    wav.write_bytes(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 28)

    calls: list[dict] = []

    def fake_extract(model, item, **kwargs):
        calls.append({"model": model, "kwargs": kwargs})
        if kwargs.get("options") == {"language": "hi"}:
            return {
                "data": {"text": " जी हाँ मैं ये credit accept करना चाहूंगा", "language": "hi"},
                "usage": {"credits_charged": 25.0},
            }
        return {
            "data": {"text": " جی ہاں میں یہ کریڈٹ ایکسپٹ کرنا چاہوں گا", "language": None},
            "usage": {"credits_charged": 20.0},
        }

    monkeypatch.setattr(sie_cache, "extract", fake_extract)
    monkeypatch.setattr(sie_cache, "is_cached", lambda *a, **kw: False)

    out = sie_cache.transcribe_audio(wav)
    assert out["retried_hi"] is True
    assert out["text"] == "जी हाँ मैं ये credit accept करना चाहूंगा"
    assert out["credits"] == 45.0
    assert len(calls) == 2 and calls[1]["kwargs"] == {"options": {"language": "hi"}}
    assert accepts(out["text"]) is True

    # Pure English must NOT trigger a Hindi retry (avoids Whisper language='hi' hallucination on English).
    calls.clear()
    monkeypatch.setattr(
        sie_cache,
        "extract",
        lambda model, item, **kw: (
            calls.append(kw),
            {"data": {"text": "that is final at 1500"}, "usage": {"credits_charged": 15.0}},
        )[1],
    )
    en_out = sie_cache.transcribe_audio(wav)
    assert en_out["retried_hi"] is False
    assert en_out["text"] == "that is final at 1500"
    assert len(calls) == 1

    # Affirmative vs negated Hindi/English replies
    assert accepts("Yes") is True
    assert accepts("जी हाँ मैं 36,288 का रिटाइन क्रेडिट एकसेप्ट करूंगा") is True
    assert accepts("जी हां मुझे मन्जूर है ये") is True
    assert accepts("मैं एकसेप्ट नहीं करूंगा") is False
    assert accepts("मुझे मन्जूर नहीं है") is False
    assert accepts("no") is False
