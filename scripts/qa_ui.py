#!/usr/bin/env python3
"""Automated headless Chromium UI QA suite for Who Owes What.

Verifies:
  1. Every route (`/`, `/v4`, `/v4?view=arena`, `/v4?view=forensics`, `/v4?view=chaos`) loads HTTP 200
     with ZERO JS console errors and ZERO uncaught page errors.
  2. Hard legibility budgets on `/v4` (C1 default view at both 1440x900 and 1280x800):
     - Visible word count <= 220 words (`document.body.innerText.trim().split(/\\s+/).length`)
     - Body font-size >= 15px
     - Body line-height >= 1.55
  3. Interactive smoke checks on `/v4`:
     - Clicking an invoice row opens the Detail Drawer without console errors
     - Submitting a reply updates the ledger gap live (`₹42,588` -> `₹6,300`)
  4. Saves crisp screenshots to `docs/screenshots/` (or `--out-dir`).

Run:
  python3 scripts/qa_ui.py
  python3 scripts/qa_ui.py --out-dir /tmp/wow_qa
"""
from __future__ import annotations

import argparse
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "docs" / "screenshots"

MAX_WORDS_V4 = 220
MIN_FONT_PX = 15.0
MIN_LINE_HEIGHT = 1.55


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_health(base: str, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/api/health", timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Server at {base} did not become healthy within {timeout}s")


def _measure_page(page: Any) -> dict[str, Any]:
    return page.evaluate(
        """() => {
            const raw = (document.body.innerText || '').trim();
            const words = raw ? raw.split(/\\s+/).length : 0;
            const cs = getComputedStyle(document.body);
            const fontPx = parseFloat(cs.fontSize || '0');
            const lhRaw = cs.lineHeight || '0';
            const lhPx = lhRaw === 'normal' ? fontPx * 1.2 : parseFloat(lhRaw);
            const lhRatio = fontPx > 0 ? +(lhPx / fontPx).toFixed(3) : 0;
            return {
                words,
                fontPx: +fontPx.toFixed(2),
                lineHeightRatio: lhRatio,
                scrollH: document.documentElement.scrollHeight,
                viewportH: window.innerHeight,
                scrollW: document.documentElement.scrollWidth,
                viewportW: window.innerWidth,
            };
        }"""
    )


def run_qa(out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen(
        ["uv", "run", "python", "-m", "who_owes_what.web.server", "--host", "127.0.0.1", "--port", str(port), "--offline"],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    results: dict[str, Any] = {"base_url": base, "checks": [], "passed": True}
    try:
        _wait_health(base)
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)

            def check_route(
                name: str,
                path: str,
                viewport: tuple[int, int],
                *,
                enforce_budget: bool = False,
                screenshot_name: str | None = None,
                click_selector: str | None = None,
            ) -> dict[str, Any]:
                ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
                page = ctx.new_page()
                console_errs: list[str] = []
                page_errs: list[str] = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))

                resp = page.goto(f"{base}{path}", wait_until="networkidle", timeout=20000)
                status = resp.status if resp else 0
                page.wait_for_timeout(500)

                if click_selector:
                    page.locator(click_selector).first.click()
                    page.wait_for_timeout(350)

                metrics = _measure_page(page)
                if screenshot_name:
                    page.screenshot(path=str(out_dir / screenshot_name), full_page=False)

                failures: list[str] = []
                if status != 200:
                    failures.append(f"HTTP {status} != 200")
                if console_errs:
                    failures.append(f"console errors: {console_errs}")
                if page_errs:
                    failures.append(f"page errors: {page_errs}")
                if enforce_budget:
                    if metrics["words"] > MAX_WORDS_V4:
                        failures.append(f"words {metrics['words']} > {MAX_WORDS_V4}")
                    if metrics["fontPx"] < MIN_FONT_PX:
                        failures.append(f"fontPx {metrics['fontPx']} < {MIN_FONT_PX}")
                    if metrics["lineHeightRatio"] < MIN_LINE_HEIGHT:
                        failures.append(f"lineHeight {metrics['lineHeightRatio']} < {MIN_LINE_HEIGHT}")

                ctx.close()
                rec = {
                    "name": name,
                    "path": path,
                    "viewport": f"{viewport[0]}x{viewport[1]}",
                    "http_status": status,
                    "metrics": metrics,
                    "console_errors": len(console_errs),
                    "page_errors": len(page_errs),
                    "passed": not failures,
                    "failures": failures,
                    "screenshot": screenshot_name,
                }
                results["checks"].append(rec)
                if failures:
                    results["passed"] = False
                return rec

            # 1. Core `/v4` legibility budget checks at 1440x900 and 1280x800
            check_route("v4_c1_1440", "/v4", (1440, 900), enforce_budget=True, screenshot_name="v4_c1_1440x900.png")
            check_route("v4_c1_1280", "/v4", (1280, 800), enforce_budget=True, screenshot_name="v4_c1_1280x800.png")

            # 2. `/v4` progressive-disclosure Invoice Drawer check
            check_route(
                "v4_c1_drawer",
                "/v4",
                (1440, 900),
                enforce_budget=False,
                screenshot_name="v4_c1_drawer_1440x900.png",
                click_selector="#invoice-tbody tr",
            )

            # 3. Secondary `/v4` tabs (Arena, Forensics, Chaos) + promoted `/` workbench + `/legacy`
            check_route("v4_arena", "/v4?view=arena", (1440, 900), screenshot_name="v4_arena_1440x900.png")
            check_route("v4_forensics", "/v4?view=forensics", (1440, 900), screenshot_name="v4_forensics_1440x900.png")
            check_route("v4_chaos", "/v4?view=chaos", (1440, 900), screenshot_name="v4_chaos_1440x900.png")
            check_route("workbench_landing", "/", (1440, 900), screenshot_name="workbench_landing_1440x900.png")
            check_route("legacy_ui", "/legacy", (1440, 900))

            # 4. Interactive reply recompute check on `/v4`
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            errs: list[str] = []
            page.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            page.goto(f"{base}/v4", wait_until="networkidle", timeout=20000)
            page.wait_for_timeout(400)
            sample_btn = page.locator("#fill-sample")
            if sample_btn.count() > 0:
                sample_btn.click()
            else:
                page.locator("#reply-input").fill("Theek hai bhai, 48 piece chunri return accept kar lete hain, 36,288 kam kar do.")
            page.locator("#reply-btn").click()
            page.wait_for_timeout(600)
            body_txt = page.evaluate("document.body.innerText")
            recomputed_ok = ("6,300" in body_txt) and not errs
            results["checks"].append({
                "name": "v4_live_reply_recompute",
                "path": "/v4",
                "viewport": "1440x900",
                "passed": recomputed_ok,
                "failures": [] if recomputed_ok else [f"expected ₹6,300 after reply; errs={errs}"],
            })
            if not recomputed_ok:
                results["passed"] = False
            ctx.close()
            # Reset C1 so subsequent workbench checks see fresh initial state
            req = urllib.request.Request(f"{base}/api/cases/c1_seasonal_return/reset", data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=5):
                pass

            # 5. Interactive promoted `/` Trade Dispute Workbench smoke check (C1, C4 messy match, Proofs)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            wb_errs: list[str] = []
            page.on("console", lambda m: wb_errs.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: wb_errs.append(str(e)))
            page.goto(f"{base}/", wait_until="networkidle", timeout=20000)
            page.wait_for_timeout(400)
            landing_words = _measure_page(page)["words"]

            # Open C1
            page.locator("button.nav-item", has_text="Seasonal Return").click()
            page.wait_for_timeout(450)
            c1_txt = page.evaluate("document.body.innerText")
            page.screenshot(path=str(out_dir / "workbench_c1_1440x900.png"), full_page=False)

            # Open C4 Messy Payment + verify Messy Match Confidence card
            page.locator("button.nav-item", has_text="Messy Payment").click()
            page.wait_for_timeout(450)
            c4_txt = page.evaluate("document.body.innerText")
            page.screenshot(path=str(out_dir / "workbench_c4_messy_match.png"), full_page=False)

            # Open Proofs -> Adversarial · 16
            page.locator("#btn-proofs").click()
            page.wait_for_timeout(350)
            page.locator("button.seg-tab", has_text="Adversarial").click()
            page.wait_for_timeout(350)
            sim_txt = page.evaluate("document.body.innerText")

            wb_failures: list[str] = []
            if landing_words > 100:
                wb_failures.append(f"landing words {landing_words} > 100")
            if "3,74,112" not in c1_txt or "42,588" not in c1_txt:
                wb_failures.append("C1 ledger missing ₹3,74,112 or ₹42,588")
            if "messy match confidence" not in c4_txt.lower() or "78%" not in c4_txt:
                wb_failures.append("C4 missing Messy Match Confidence card (78%)")
            if "12/16" not in sim_txt and "12 / 16" not in sim_txt:
                wb_failures.append("Proofs Adversarial 16 tab missing 12/16 scenarios")
            if wb_errs:
                wb_failures.append(f"console/page errors: {wb_errs}")

            results["checks"].append({
                "name": "workbench_interactive_flow",
                "path": "/",
                "viewport": "1440x900",
                "passed": not wb_failures,
                "failures": wb_failures,
            })
            if wb_failures:
                results["passed"] = False
            ctx.close()
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    return results


def main() -> None:
    ap = argparse.ArgumentParser(description="Automated Chromium QA suite for Who Owes What UI")
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    report = run_qa(args.out_dir)
    for c in report["checks"]:
        mark = "PASS" if c["passed"] else "FAIL"
        m = c.get("metrics") or {}
        extra = f"words={m['words']} font={m['fontPx']}px lh={m['lineHeightRatio']} err={c.get('console_errors', 0)}" if m else ""
        print(f"[{mark}] {c['name']:24s} {c['path']:20s} {c['viewport']:9s} {extra}")
        for f in c.get("failures") or []:
            print(f"       -> {f}")
    print(json.dumps({"all_passed": report["passed"], "checks": len(report["checks"])}))
    sys.exit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
