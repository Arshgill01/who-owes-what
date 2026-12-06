"""Regression tests for the Phase-2 council P0/P1 fixes. Fast, deterministic, zero live SIE calls."""
from __future__ import annotations

import base64
import http.client
import json
import re
import threading
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from who_owes_what.agent import apply_reply, check_outgoing_message, run_agent
from who_owes_what.agent.loop import accepts
from who_owes_what.agent.packet import (
    _rule_notes,
    evidence_sha256,
    render_settlement_packet,
)
from who_owes_what.agent.tally import render_tally_xml
from who_owes_what.ingest.gstr2b import parse_gstr2b_json
from who_owes_what.ledger import compute, load_evidence
from who_owes_what.ledger.compile import _RECEIPT_RX, affirmed, compile_evidence
from who_owes_what.ledger.engine import Kind, Line, Proof
from who_owes_what.sie import cache as sie_cache
from who_owes_what.web import create_server
from who_owes_what.web import server as server_mod

ROOT = Path(__file__).parents[1]
CASES = ROOT / "data" / "cases"
GSTR2B_SAMPLE = CASES / "c2_unsigned_bilties" / "sample_gstr2b_proof.json"
C1_ACCEPT = "Theek hai, 48 piece chunri return accept kar lete hain, 36,288 kam kar do."


def _records(case_id: str) -> list[dict]:
    return load_evidence(CASES / case_id / "evidence.jsonl")


def _offline_state(case_id: str, records: list[dict] | None = None):
    recs = records if records is not None else _records(case_id)
    return run_agent(case_id, recs, use_sie_draft=False, use_sie_guard=False), recs


# ---------------------------------------------------------------- HTTP helpers

def _serve(srv):
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def _req(url: str, *, body: dict | None = None, headers: dict | None = None) -> tuple[int, bytes, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def _post(url: str, body: dict, **kw) -> tuple[int, dict]:
    st, raw, _ = _req(url, body=body, **kw)
    return st, json.loads(raw.decode("utf-8"))


@pytest.fixture
def offline_url():
    srv = create_server("127.0.0.1", 0, use_sie=False, demo_mode=False)
    yield _serve(srv)
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def demo_env(monkeypatch, tmp_path):
    """WHO_OWES_WHAT_DEMO_MODE=1 with an empty SIE cache dir: every SIE lookup is a guaranteed miss,
    and any attempt to reach a live SIE client fails the test loudly."""
    monkeypatch.setenv("WHO_OWES_WHAT_DEMO_MODE", "1")
    monkeypatch.setattr(sie_cache, "CACHE_ONLY", False)  # create_server flips it; monkeypatch restores it
    monkeypatch.setattr(sie_cache, "CACHE", tmp_path / "sie_cache")
    (tmp_path / "sie_cache").mkdir()

    def _no_live(*_a, **_k):
        raise AssertionError("live SIE client must never be reached in demo mode")

    monkeypatch.setattr(sie_cache, "client", _no_live)
    monkeypatch.setattr(server_mod, "sie_client", _no_live)
    return tmp_path / "sie_cache"


@pytest.fixture
def demo_url(demo_env):
    srv = create_server("127.0.0.1", 0, use_sie=True, demo_mode=True, rate_limit=10_000)
    yield _serve(srv)
    srv.shutdown()
    srv.server_close()


# ---------------------------------------------------- 1. negated acceptance

@pytest.mark.parametrize(
    "text",
    [
        "return accept nahi karenge. Bilkul manzoor nahi",
        "ના, આ બિલ મંજૂર નથી, માલ મળ્યો નથી",
        "Hum return accept nahi karte",
        "यह बिल मंजूर नहीं है",
    ],
)
def test_negated_acceptance_is_not_acceptance(text):
    assert accepts(text) is False


@pytest.mark.parametrize("text", ["return accept hai", C1_ACCEPT, "Theek hai, manzoor hai"])
def test_genuine_affirmation_still_accepts(text):
    assert accepts(text) is True


def test_negated_seller_reply_leaves_c1_return_disputed():
    state, recs = _offline_state("c1_seasonal_return")
    before = state.compiled.hisaab.in_dispute
    ret = next(a for a in state.actions if a.line_id == "RET-L-2207")
    after = apply_reply(
        state, action_id=ret.id, sender_party="seller", reply_text="return accept nahi karenge. Bilkul manzoor nahi",
        reply_id="neg1", records=recs, use_sie_draft=False, use_sie_guard=False,
    )
    assert after.compiled.hisaab.in_dispute == before == 42588

    state2, recs2 = _offline_state("c1_seasonal_return")
    ret2 = next(a for a in state2.actions if a.line_id == "RET-L-2207")
    ok = apply_reply(
        state2, action_id=ret2.id, sender_party="seller", reply_text=C1_ACCEPT,
        reply_id="pos1", records=recs2, use_sie_draft=False, use_sie_guard=False,
    )
    assert ok.compiled.hisaab.in_dispute == 6300


# ------------------------------------------------- 2. negated receipt (E1)

@pytest.mark.parametrize("text", ["we have not received the goods", "maal received nahi hua"])
def test_negated_receipt_regex_is_not_affirmed(text):
    assert _RECEIPT_RX.search(text)  # the raw keyword is present…
    assert affirmed(_RECEIPT_RX, text) is False  # …but negated, so it is a denial


def _c2_with_buyer_msg(text: str) -> dict:
    recs = _records("c2_unsigned_bilties")
    recs.append({
        "id": "m9999", "party": "buyer", "kind": "message", "timestamp": "2026-07-20T10:00:00",
        "sender": "Mahajan Ji Jaipur", "text": text, "fields": {}, "values": {}, "flags": [],
    })
    return {l.id: l for l in compile_evidence(recs).lines}


@pytest.mark.parametrize(
    "text", ["NS/2526/0145 ka — we have not received the goods", "NS/2526/0145 maal received nahi hua"]
)
def test_negated_receipt_does_not_create_buyer_admission(text):
    line = _c2_with_buyer_msg(text)["NS/2526/0145"]
    assert Proof.BUYER_ADMISSION not in line.proof
    assert line.buyer_amount is None


def test_affirmative_receipt_still_creates_buyer_admission():
    line = _c2_with_buyer_msg("NS/2526/0145 — we have received the goods")["NS/2526/0145"]
    assert Proof.BUYER_ADMISSION in line.proof


# ----------------------------------------------- 3. explicit "No match" rows

@pytest.mark.parametrize(
    ("case_id", "row_id", "token"),
    [
        ("c4_messy_bank_match", "bank:bank_statement_may26:2", "agarwal"),
        ("c1_seasonal_return", "bank:bank_statement_hdfc_mar-jun26:7", "gupta"),
    ],
)
def test_distractor_bank_rows_emit_explicit_no_match(case_id, row_id, token):
    comp = compile_evidence(_records(case_id))
    recs = [m for m in comp.matches if m.source_id == row_id]
    assert len(recs) == 1
    m = recs[0]
    assert m.kind == "bank_to_claim" and m.query.startswith("₹6,000")
    assert m.match.matched is False and m.match.target_id is None and m.match.confidence == 0.0
    assert f"name_overlap_only:{token}" in m.match.reasons
    assert "amount_mismatch:no_matching_claim_or_invoice" in m.match.reasons
    # and the genuine matches are still there
    assert any(x.kind == "payment_to_bank" and x.match.matched for x in comp.matches)


def test_association_returns_populated_bank_aliases(offline_url):
    st, raw, _ = _req(f"{offline_url}/api/association")
    assert st == 200
    aliases = json.loads(raw)["bank_aliases"]
    assert aliases, "C4 Sharma Enterprises fuzzy alias must surface"
    assert any(a["case_code"] == "C4" and a["target_id"] == "bank:bank_statement_may26:1" for a in aliases)


# ---------------------------------------------- 4. guard: words & prefixes

@pytest.mark.parametrize(
    ("msg", "num"),
    [
        ("Kripya 36 hazaar bhejein", 36000),
        ("Aapka 3.6 lakh baaki hai", 360000),
        ("60k transfer kar dijiye", 60000),
        ("Please pay INR36288 today", 36288),
        ("Please pay Rs.36288 today", 36288),
    ],
)
def test_guard_blocks_word_amounts_and_currency_prefixes(msg, num):
    res = check_outgoing_message(msg, kind="question", allowed_numbers={6300}, use_sie_guard=False)
    assert res.passed is False
    assert num in res.ungrounded_numbers


def test_guard_allows_grounded_prefixed_amount():
    res = check_outgoing_message("Please confirm INR36288 credit", kind="question", allowed_numbers={36288}, use_sie_guard=False)
    assert res.passed is True and not res.ungrounded_numbers


# ---------------------------------------------- 5. GSTR-2B anti-spoofing

def _c2_with_gstr2b(obj: dict, party: str = "buyer"):
    recs = _records("c2_unsigned_bilties")
    recs += parse_gstr2b_json(json.dumps(obj), filename="g.json", start_idx=len(recs) + 1, party=party)
    comp = compile_evidence(recs)
    return comp, {l.id: l for l in comp.lines}


def _sample() -> dict:
    return json.loads(GSTR2B_SAMPLE.read_text(encoding="utf-8"))


def _inv(obj: dict) -> dict:
    return obj["data"]["docdata"]["b2b"][0]["inv"][0]


def test_c2_baseline_holds_157500():
    h = compile_evidence(_records("c2_unsigned_bilties")).hisaab
    assert (h.claimed, h.held_by_rule) == (283500, 157500)


def test_gstr2b_buyer_upload_releases_94500():
    comp, lines = _c2_with_gstr2b(_sample(), party="buyer")
    assert Proof.BUYER_GST_RETURN in lines["NS/2526/0145"].proof
    assert compute(comp.lines).held_by_rule == 63000  # 157,500 − 94,500


def test_gstr2b_missing_itcavl_stays_held():
    obj = _sample()
    del _inv(obj)["itcavl"]
    comp, lines = _c2_with_gstr2b(obj)
    assert Proof.BUYER_GST_RETURN not in lines["NS/2526/0145"].proof
    assert compute(comp.lines).held_by_rule == 157500


def test_gstr2b_seller_upload_stays_held_and_flagged():
    comp, lines = _c2_with_gstr2b(_sample(), party="seller")
    assert Proof.BUYER_GST_RETURN not in lines["NS/2526/0145"].proof
    assert compute(comp.lines).held_by_rule == 157500
    assert any(f.code == "check_this:gstr2b_unverified" and f.line_id == "NS/2526/0145" for f in comp.flags)


@pytest.mark.parametrize("field", ["ctin", "gstin"])
def test_gstr2b_wrong_gstin_stays_held(field):
    obj = _sample()
    if field == "ctin":
        obj["data"]["docdata"]["b2b"][0]["ctin"] = "24AAXFZ9999Q1Z1"
    else:
        obj["data"]["gstin"] = "08AAXFZ9999Q1Z1"
    comp, lines = _c2_with_gstr2b(obj)
    assert Proof.BUYER_GST_RETURN not in lines["NS/2526/0145"].proof
    assert compute(comp.lines).held_by_rule == 157500
    assert any(f.code == "check_this:gstr2b_unverified" and "GSTIN" in f.message for f in comp.flags)


@pytest.mark.parametrize(("key", "val"), [("ims_action", "R"), ("itc_claimed_gstr3b", "N")])
def test_gstr2b_rejected_or_unclaimed_itc_stays_held(key, val):
    obj = _sample()
    _inv(obj)[key] = val
    comp, _ = _c2_with_gstr2b(obj)
    assert compute(comp.lines).held_by_rule == 157500


def test_gstr2b_attach_api_party_controls_release(offline_url):
    b64 = base64.b64encode(GSTR2B_SAMPLE.read_bytes()).decode("ascii")
    url = f"{offline_url}/api/cases/c2_unsigned_bilties"
    st, seller = _post(f"{url}/attach", {"files": [{"name": "g.json", "party": "seller", "content_b64": b64}]})
    assert st == 200 and seller["case"]["state"]["hisaab"]["held_by_rule"] == 157500
    _post(f"{url}/reset", {})
    st, buyer = _post(
        f"{url}/attach",
        {"files": [{"name": "sample_gstr2b_proof.json", "party": "buyer",
                    "sample_case_file": "c2_unsigned_bilties/sample_gstr2b_proof.json"}]},
    )
    assert st == 200 and buyer["case"]["state"]["hisaab"]["held_by_rule"] == 63000
    _post(f"{url}/reset", {})


# ---------------------------------------------- 6. demo mode & server security

def test_demo_rerank_raises_on_cache_miss(demo_env):
    with pytest.raises(RuntimeError, match="demo mode"):
        sie_cache.rerank("q", ["a", "b"], model="Qwen/Qwen3-Reranker-0.6B")


def test_demo_precedents_fall_back_to_lexical(demo_url):
    st, raw, _ = _req(f"{demo_url}/api/cases/c2_unsigned_bilties/precedents")
    assert st == 200
    data = json.loads(raw)
    assert data["method"] == "deterministic_rule_match" and len(data["precedents"]) == 3


def test_demo_oversized_content_length_is_413(demo_url):
    host, port = demo_url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.putrequest("POST", "/api/guard-test")
    conn.putheader("Content-Type", "application/json")
    conn.putheader("Content-Length", str(server_mod.DEMO_MAX_BODY_BYTES + 1))
    conn.endheaders()
    conn.send(b"{}")
    resp = conn.getresponse()
    assert resp.status == 413
    assert json.loads(resp.read())["error"] == "payload_too_large"
    conn.close()


def test_demo_negative_content_length_is_400(demo_url):
    host, port = demo_url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    conn.putrequest("POST", "/api/guard-test")
    conn.putheader("Content-Type", "application/json")
    conn.putheader("Content-Length", "-1")
    conn.endheaders()
    resp = conn.getresponse()
    assert resp.status == 400
    assert "Invalid Content-Length" in json.loads(resp.read())["error"]
    conn.close()


def _uploads_written(cache_dir: Path) -> list[Path]:
    return [p for p in cache_dir.rglob("*") if p.is_file()]


def test_demo_audio_endpoints_403_before_disk_write(demo_url, demo_env):
    wav = base64.b64encode(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 28).decode("ascii")
    st, body = _post(f"{demo_url}/api/transcribe", {"audio_b64": wav, "filename": "t.wav"})
    assert st == 403 and body["error"] == "disabled_in_demo_mode"
    st, body = _post(
        f"{demo_url}/api/cases/c1_seasonal_return/voice-reply",
        {"action_id": "x", "sender_party": "seller", "audio_b64": wav, "filename": "v.wav"},
    )
    assert st == 403 and body["error"] == "disabled_in_demo_mode"
    assert _uploads_written(demo_env) == []


@pytest.mark.parametrize("fname", ["bill.jpg", "invoice.pdf", "note.opus", "evil.jpg ", "bomb.pdf\n"])
def test_demo_raw_binary_compose_and_attach_403_before_disk_write(demo_url, demo_env, fname):
    blob = base64.b64encode(b"\x89PNG-or-%PDF-fake-bytes" * 8).decode("ascii")
    files = [{"name": fname, "party": "seller", "content_b64": blob}]
    st, body = _post(f"{demo_url}/api/cases/compose", {"seller_name": "S", "buyer_name": "B", "files": files})
    assert st == 403 and body["error"] == "disabled_in_demo_mode"
    st, body = _post(f"{demo_url}/api/cases/c1_seasonal_return/attach", {"files": files})
    assert st == 403 and body["error"] == "disabled_in_demo_mode"
    assert _uploads_written(demo_env) == []


def test_demo_text_attach_still_works(demo_url):
    b64 = base64.b64encode(GSTR2B_SAMPLE.read_bytes()).decode("ascii")
    st, body = _post(
        f"{demo_url}/api/cases/c2_unsigned_bilties/attach",
        {"files": [{"name": "g.json", "party": "buyer", "content_b64": b64}]},
    )
    assert st == 200 and body["case"]["state"]["hisaab"]["held_by_rule"] == 63000


def test_demo_uncached_redraft_is_403(demo_url):
    _, raw, _ = _req(f"{demo_url}/api/cases/c1_seasonal_return")
    action_id = json.loads(raw)["state"]["actions"][0]["id"]
    st, body = _post(
        f"{demo_url}/api/cases/c1_seasonal_return/redraft",
        {"action_id": action_id, "model": "Qwen/Qwen3.5-4B"},
    )
    assert st == 403 and body["error"] == "disabled_in_demo_mode"


def test_demo_rotating_x_forwarded_for_still_rate_limited(demo_env):
    srv = create_server("127.0.0.1", 0, use_sie=False, demo_mode=True, rate_limit=3)
    url = _serve(srv)
    try:
        codes = [
            _req(f"{url}/api/guard-test", body={"message": "hi", "use_sie_guard": False},
                 headers={"X-Forwarded-For": f"10.0.0.{i}"})[0]
            for i in range(6)
        ]
    finally:
        srv.shutdown()
        srv.server_close()
    assert codes[:3] == [200, 200, 200]
    assert set(codes[3:]) == {429}


def test_custom_case_lru_cap_holds_at_20(offline_url):
    chat = base64.b64encode(
        b"[01/07/26, 10:00:00] Seller: Bill INV/1 Rs 10,000 bheja\n[01/07/26, 11:00:00] Buyer: theek hai\n"
    ).decode("ascii")
    ids = []
    for i in range(server_mod.MAX_CUSTOM_CASES + 3):
        st, body = _post(
            f"{offline_url}/api/cases/compose",
            {"title": f"LRU {i}", "seller_name": "Seller", "buyer_name": "Buyer", "draft_model": "offline_template",
             "files": [{"name": "chat.txt", "party": "seller", "content_b64": chat}]},
        )
        assert st == 201
        ids.append(body["id"])
    assert len(set(ids)) == len(ids)  # monotonic ids never collide after eviction
    st, raw, _ = _req(f"{offline_url}/api/cases")
    custom = [c for c in json.loads(raw)["cases"] if c["id"].startswith("custom_")]
    assert len(custom) == server_mod.MAX_CUSTOM_CASES
    assert ids[0] not in {c["id"] for c in custom} and ids[-1] in {c["id"] for c in custom}


# ---------------------------------------------- 7. TallyPrime XML

def _vouchers(xml: str) -> list[ET.Element]:
    return ET.fromstring(xml).findall(".//VOUCHER")


def _entries(v: ET.Element) -> list[tuple[str, str, float]]:
    return [
        (e.findtext("LEDGERNAME"), e.findtext("ISDEEMEDPOSITIVE"), float(e.findtext("AMOUNT")))
        for e in v.findall("ALLLEDGERENTRIES.LIST")
    ]


def _assert_balanced(v: ET.Element) -> None:
    assert round(sum(a for _, _, a in _entries(v)), 2) == 0.0


def test_tally_settlement_journal_credits_buyer_debits_escrow():
    state, recs = _offline_state("c1_seasonal_return")
    meta = server_mod.CASE_META["c1_seasonal_return"]
    xml = render_tally_xml(state, recs, meta=meta)
    j = next(v for v in _vouchers(xml) if v.get("VCHTYPE") == "Journal")
    _assert_balanced(j)
    agreed = state.compiled.hisaab.agreed
    buyer, escrow = (e for e in j.findall("ALLLEDGERENTRIES.LIST"))
    assert buyer.findtext("LEDGERNAME") == j.findtext("PARTYLEDGERNAME")
    assert buyer.findtext("ISDEEMEDPOSITIVE") == "No" and float(buyer.findtext("AMOUNT")) == agreed
    allocs = sum(float(b.findtext("AMOUNT")) for b in buyer.findall("BILLALLOCATIONS.LIST"))
    assert allocs == agreed and allocs > 0
    assert "Escrow" in escrow.findtext("LEDGERNAME")
    assert escrow.findtext("ISDEEMEDPOSITIVE") == "Yes" and float(escrow.findtext("AMOUNT")) == -agreed


def test_tally_c1_credit_note_splits_igst_s34():
    state, recs = _offline_state("c1_seasonal_return")
    ret = next(a for a in state.actions if a.line_id == "RET-L-2207")
    state = apply_reply(
        state, action_id=ret.id, sender_party="seller", reply_text=C1_ACCEPT, reply_id="r1",
        records=recs, use_sie_draft=False, use_sie_guard=False,
    )
    xml = render_tally_xml(state, recs, meta=server_mod.CASE_META["c1_seasonal_return"])
    vs = _vouchers(xml)
    for v in vs:
        _assert_balanced(v)
    cn = next(v for v in vs if v.get("VCHTYPE") == "Credit Note")
    assert cn.findtext("VOUCHERNUMBER") == "RET-L-2207"
    ents = _entries(cn)
    assert ("Sales Return / Rate Credit", "Yes", -34560.0) in ents
    assert ("Output IGST", "Yes", -1728.0) in ents
    buyer = [e for e in ents if e[1] == "No"]
    assert len(buyer) == 1 and buyer[0][2] == 36288.0
    alloc = cn.find(".//BILLALLOCATIONS.LIST")
    assert alloc.findtext("NAME") == "KF/2526/0447" and float(alloc.findtext("AMOUNT")) == 36288.0


def test_tally_xml_endpoint_valid_and_balanced(offline_url):
    st, raw, headers = _req(f"{offline_url}/api/cases/c1_seasonal_return/tally.xml")
    assert st == 200 and "xml" in headers.get("Content-Type", "")
    vs = _vouchers(raw.decode("utf-8"))
    assert vs
    for v in vs:
        _assert_balanced(v)


# ---------------------------------------------- 8. s.65B / BSA s.63(4) packet

def test_packet_full_sha256_rule_range_and_bsa_certificate():
    state, recs = _offline_state("c2_unsigned_bilties")
    html = render_settlement_packet(state, recs, meta=server_mod.CASE_META["c2_unsigned_bilties"])
    digest = evidence_sha256(recs)
    assert re.fullmatch(r"[0-9a-f]{64}", digest)
    assert html.count(digest) >= 2  # header + Part A certificate, never truncated
    assert f"{digest[:24]}…" not in html
    assert "(E1–E13)" in html and "(E1–E9)" not in html
    assert "Section 63(4), Bharatiya Sakshya Adhiniyam 2023" in html
    assert "Part A" in html and "Part B" in html


def test_packet_rule_labels_e10_e11_e13_are_accurate():
    lines = [
        Line("INV-1", Kind.INVOICE, 1000, None, time_barred=True),
        Line("INV-2", Kind.INVOICE, 2000, 2000, unsubstantiated_defect=True),
        Line("INT-1", Kind.UNILATERAL_INTEREST, 500, None),
        Line("INV-3", Kind.INVOICE, 3000, None),
    ]
    notes = {it.id: " | ".join(_rule_notes(it)) for it in compute(lines).items}
    assert "E10" in notes["INV-1"] and "Limitation" in notes["INV-1"]
    assert "E13" in notes["INV-2"] and "s.42" in notes["INV-2"]
    assert "E11" in notes["INT-1"] and "E1 ·" not in notes["INT-1"]
    assert notes["INV-3"].startswith("E1 · No delivery proof")


# ---------------------------------------------- 9. fresh-clone eval fallback

def test_large_ocr_fresh_clone_replays_committed_report(monkeypatch, tmp_path, capsys):
    from who_owes_what.evals import large_ocr

    committed = ROOT / "data" / "large_ocr_benchmark.json"
    out = tmp_path / committed.name
    out.write_bytes(committed.read_bytes())
    before = out.read_bytes()
    monkeypatch.setattr(large_ocr, "MANIFEST_PATH", tmp_path / "missing_manifest.json")
    monkeypatch.setattr(large_ocr, "OUT_PATH", out)
    monkeypatch.setattr(large_ocr, "evaluate_manifest", lambda *a, **k: pytest.fail("must not re-run live"))
    large_ocr.main()  # returns normally → exit 0
    assert out.read_bytes() == before
    printed = capsys.readouterr().out
    assert "showing committed verified report" in printed and "GLM-OCR" in printed


def test_negotiation_sim_without_key_replays_committed_report(monkeypatch, tmp_path, capsys):
    from who_owes_what.evals import negotiation_sim

    committed = ROOT / "data" / "negotiation_sim_results.json"
    out = tmp_path / committed.name
    out.write_bytes(committed.read_bytes())
    before = out.read_bytes()
    monkeypatch.delenv("SIE_API_KEY", raising=False)
    monkeypatch.setattr(negotiation_sim, "OUT_PATH", out)
    monkeypatch.setattr(negotiation_sim, "run_negotiation_sim", lambda *a, **k: pytest.fail("must not re-run live"))
    negotiation_sim.main()
    assert out.read_bytes() == before
    printed = capsys.readouterr().out
    assert "SIE_API_KEY not set" in printed and "Outcomes:" in printed
