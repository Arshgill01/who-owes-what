"""The desk number over HTTP: simulated phones, C1 forwarded from presets, through hand-over and approval.

Cache-only (demo mode): the presets are byte-identical to C1's files, so no SIE credits are spent.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from who_owes_what.web import create_server


@pytest.fixture(scope="module")
def url():
    old = os.environ.get("WHO_OWES_WHAT_DEMO_MODE")
    os.environ["WHO_OWES_WHAT_DEMO_MODE"] = "1"
    srv = create_server("127.0.0.1", 0, use_sie=False)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()
    if old is None:
        os.environ.pop("WHO_OWES_WHAT_DEMO_MODE", None)
    else:
        os.environ["WHO_OWES_WHAT_DEMO_MODE"] = old


def _post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read().decode())


def _get(url: str) -> dict:
    with urllib.request.urlopen(url) as r:
        return json.loads(r.read().decode())


def _wait(url: str, pred, timeout: float = 20.0) -> dict:
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = _get(url + "/api/desk")
        if d["filings"] and pred(d["filings"][-1]):
            return d["filings"][-1]
        time.sleep(0.2)
    raise AssertionError("timed out: " + json.dumps(_get(url + "/api/desk")["filings"][-1]["events"][-3:], ensure_ascii=False))


def test_desk_number_end_to_end(url):
    _post(url + "/api/desk/start", {"transport": "sim"})
    for body in ({"role": "seller", "text": "Namaste ji"}, {"role": "seller", "preset": "c1_chat"},
                 {"role": "seller", "preset": "c1_bank"}, {"role": "seller", "text": "ho gaya"}):
        _post(url + "/api/desk/send", body)
    f = _wait(url, lambda f: f["stage"] == "awaiting_number")
    assert f["hisaab"]["claimed"] == 416700
    card = next((e for e in f["events"] if e["kind"] == "card"), None)   # None where Chrome isn't installed
    _post(url + "/api/desk/send", {"role": "seller", "text": "98250 12345"})
    _post(url + "/api/desk/send", {"role": "buyer", "preset": "c1_buyer"})
    _post(url + "/api/desk/send", {"role": "buyer", "text": "हो गया"})
    f = _wait(url, lambda f: f["stage"] == "handed_over" and f.get("followup"))
    assert f["buyer"]["language"] == "hindi"
    assert f["followup"]["ledger"]["in_dispute"] == 42588
    cases = {c["id"] for c in _get(url + "/api/cases")["cases"]}
    assert f["case_id"] in cases                                   # shows up in the workbench too
    if card:
        with urllib.request.urlopen(url + "/api/desk/card/" + card["image"]) as r:
            assert r.headers["Content-Type"] == "image/png" and r.read(8) == b"\x89PNG\r\n\x1a\n"
    shutil.rmtree(Path(__file__).resolve().parents[2] / "data" / "intake" / f["id"], ignore_errors=True)


def test_desk_refuses_real_whatsapp_in_demo_mode(url):
    req = urllib.request.Request(url + "/api/desk/start", data=json.dumps({"transport": "whatsapp", "allow": ["919800000001"]}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req)
    assert e.value.code == 403

