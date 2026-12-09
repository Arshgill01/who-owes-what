"""Record the v3 demo scenes as real runs on the live app, at true 2x (3200x1800), silent.

Each take is captured with Chrome's screencast at device pixels; long agent waits are trimmed
(the first few seconds of a wait stay on screen, the rest is cut). A cursor, click ripples and
zooms are drawn inside the page so they stay sharp. Output: frames + per-scene timing (JSON);
encode.py turns them into clips.

    uv run python scripts/video/record.py cards|wb|desk   (server on :8000; record wb before desk)
    uv run python scripts/video/encode.py <out> takes/desk takes/wb takes/cards
"""
from __future__ import annotations

import asyncio, base64, json, math, sys, time
from pathlib import Path
from playwright.async_api import async_playwright

B = "http://127.0.0.1:8000"
W, H = 1600, 900
HERE = Path(__file__).parent
OVERLAY = r"""
(() => {
  if (window.__ov) return; window.__ov = 1;
  const EASE = 'cubic-bezier(.45,.05,.25,1)';
  function mk() {
    if (document.getElementById('__cur')) return;
    const c = document.createElement('div'); c.id = '__cur';
    c.innerHTML = '<svg width="30" height="30" viewBox="0 0 28 28"><path d="M5 3 L5 22.5 L10.2 17.6 L13.8 25.4 L17.4 23.8 L13.8 16.2 L20.6 16.2 Z" fill="#fff" stroke="#111" stroke-width="1.5" stroke-linejoin="round"/></svg>';
    const p = JSON.parse(sessionStorage.getItem('__curpos') || '[1180,520]');
    c.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;filter:drop-shadow(0 2px 3px rgba(0,0,0,.5));will-change:transform;transition:opacity .3s';
    c.style.transform = `translate(${p[0]}px,${p[1]}px)`;
    document.documentElement.appendChild(c);
    const n = document.createElement('div'); n.id = '__nudge';
    n.style.cssText = 'position:fixed;left:0;top:0;width:2px;height:2px;z-index:2147483645;pointer-events:none;background:rgba(0,0,0,.01)';
    document.documentElement.appendChild(n);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mk); else mk();
  window.__move = (x, y, ms) => { const c = document.getElementById('__cur'); c.style.transition = `transform ${ms}ms ${EASE}, opacity .3s`;
    c.style.transform = `translate(${x - 6}px,${y - 4}px)`; sessionStorage.setItem('__curpos', JSON.stringify([x - 6, y - 4])); };
  window.__cursor = (on) => { const c = document.getElementById('__cur'); if (c) c.style.opacity = on ? '1' : '0'; };
  window.__ripple = (x, y) => { const r = document.createElement('div');
    r.style.cssText = `position:fixed;left:${x - 20}px;top:${y - 20}px;width:40px;height:40px;border-radius:50%;border:3px solid #D9825A;background:rgba(217,130,90,.18);z-index:2147483646;pointer-events:none;transform:scale(.35);opacity:1;transition:transform .5s ease-out,opacity .5s ease-out`;
    document.documentElement.appendChild(r); requestAnimationFrame(() => requestAnimationFrame(() => { r.style.transform = 'scale(1.5)'; r.style.opacity = '0'; }));
    setTimeout(() => r.remove(), 700); };
  window.__zoom = (el, s, ms) => { if (typeof el === 'string') el = document.querySelector(el); if (!el) return false;
    const b = document.body, vw = innerWidth, vh = innerHeight, r = el.getBoundingClientRect();
    const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
    let tx = vw / 2 - cx * s, ty = vh / 2 - cy * s;
    tx = Math.min(0, Math.max(vw - vw * s, tx)); ty = Math.min(0, Math.max(vh - vh * s, ty));
    document.documentElement.style.overflow = 'hidden'; b.style.transformOrigin = '0 0';
    b.style.transition = `transform ${ms}ms ${EASE}`; b.style.transform = `translate(${tx}px,${ty}px) scale(${s})`; return true; };
  window.__unzoom = (ms) => { const b = document.body; b.style.transition = `transform ${ms}ms ${EASE}`; b.style.transform = 'translate(0px,0px) scale(1)'; };
  window.__nudge = () => { const n = document.getElementById('__nudge'); if (n) n.style.left = (n.style.left === '1px' ? '0px' : '1px'); };
})();
"""


class Rec:
    def __init__(self, page, outdir: Path):
        self.page, self.dir = page, outdir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.frames: list[tuple[float, str]] = []
        self.marks: list[tuple[str, float]] = []
        self.offset = 0.0; self.paused_at: float | None = None; self.cdp = None

    def now(self) -> float:
        return (self.paused_at if self.paused_at is not None else time.time()) - self.offset

    async def start(self):
        self.cdp = await self.page.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self._on)
        await self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 93, "maxWidth": W * 2, "maxHeight": H * 2})
        await self.page.evaluate("__nudge()"); await asyncio.sleep(0.3)

    def _on(self, par):
        asyncio.ensure_future(self.cdp.send("Page.screencastFrameAck", {"sessionId": par["sessionId"]}))
        if self.paused_at is not None:
            return
        ts = time.time() - self.offset
        p = self.dir / f"f{len(self.frames):06d}.jpg"
        p.write_bytes(base64.b64decode(par["data"]))
        self.frames.append((ts, p.name))

    def pause(self):
        if self.paused_at is None:
            self.paused_at = time.time()

    async def resume(self):
        if self.paused_at is not None:
            self.offset += time.time() - self.paused_at; self.paused_at = None
            await self.page.evaluate("__nudge()"); await asyncio.sleep(0.12); await self.page.evaluate("__nudge()")

    def mark(self, name: str):
        self.marks.append((name, self.now())); print(f"  [{self.now() - self.marks[0][1]:6.1f}s] {name}" if self.marks else name, flush=True)

    async def stop(self):
        self.mark("__end")
        await self.cdp.send("Page.stopScreencast"); await asyncio.sleep(0.3)
        (self.dir / "timeline.json").write_text(json.dumps({"frames": self.frames, "marks": self.marks}))


# ── helpers ─────────────────────────────────────────────────────────────────────────────────────
async def wait(page, ms):
    await page.wait_for_timeout(ms)


async def click(page, loc, pre=320, post=500):
    await loc.scroll_into_view_if_needed()
    bb = await loc.bounding_box()
    x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
    cur = await page.evaluate("JSON.parse(sessionStorage.getItem('__curpos')||'[1180,520]')")
    ms = int(max(450, min(1000, 380 + math.hypot(x - cur[0], y - cur[1]) * 0.55)))
    await page.evaluate(f"__move({x},{y},{ms})"); await wait(page, ms + pre)
    await page.evaluate(f"__ripple({x},{y})"); await loc.click(); await wait(page, post)


async def type_into(page, loc, text, delay=95):
    await click(page, loc, post=200)
    await page.keyboard.type(text, delay=delay)


async def until(rec, page, js, timeout=180, show=2.2, hold=0):
    t0 = time.time(); paused = False
    while not await page.evaluate(js):
        if time.time() - t0 > timeout:
            raise TimeoutError(js)
        if not paused and time.time() - t0 > show:
            rec.pause(); paused = True
        await asyncio.sleep(0.25)
    if paused:
        await asyncio.sleep(0.6)  # let the new content settle before the cut back in
        await rec.resume()
    if hold:
        await wait(page, hold)


async def zoom(page, target, s=1.8, ms=1100, hold=2400, out=900):
    ok = await page.evaluate("([t,s,ms])=>__zoom(t,s,ms)", [target, s, ms]) if isinstance(target, str) else await page.evaluate("([e,s,ms])=>__zoom(e,s,ms)", [target, s, ms])
    if not ok:
        print("   (zoom target missing)", target); return
    await page.evaluate("__cursor(false)")
    await wait(page, ms + hold)
    await page.evaluate(f"__unzoom({out})"); await wait(page, out + 250)
    await page.evaluate("__cursor(true)")


def chip(page, role, text):
    return page.locator(f"#{role}-comp .chip", has_text=text).first


# ── takes ───────────────────────────────────────────────────────────────────────────────────────
async def take_desk(page, rec):
    await page.goto(B + "/desk"); await wait(page, 2500)
    await rec.start()
    rec.mark("01_forward")
    await wait(page, 1400)
    await click(page, page.locator("#intro .btn.primary")); await wait(page, 900)
    await click(page, chip(page, "seller", "Namaste"))
    await until(rec, page, "document.querySelectorAll('#seller-chat .b').length>=2", hold=1700)
    await click(page, page.locator("#seller-comp .chip.att").first, post=1100)
    await click(page, page.locator("#seller-comp .chip.att").first, post=1300)
    rec.mark("03_card_back")
    await click(page, chip(page, "seller", "ho gaya"), post=300)
    await until(rec, page, "(()=>{const i=[...document.querySelectorAll('#seller-chat img')].pop();return i&&i.complete&&i.naturalWidth>0})()", show=3.2, hold=1800)
    card = await page.evaluate_handle("[...document.querySelectorAll('#seller-chat img')].pop()")
    await zoom(page, card, s=2.1, hold=3000)
    await zoom(page, "#ledger-card", s=1.45, hold=2200)
    await wait(page, 600)
    rec.mark("04_other_side")
    await type_into(page, page.locator("#seller-in"), "98250 12345")
    await click(page, page.locator("#seller-comp .send"), post=300)
    await until(rec, page, "!!document.querySelector('#buyer-comp .chip.att')", show=2.5, hold=2200)
    last_b = await page.evaluate_handle("[...document.querySelectorAll('#buyer-chat .b')].pop()")
    await zoom(page, last_b, s=1.7, hold=2200)
    await click(page, page.locator("#buyer-comp .chip.att").first, post=1100)
    await click(page, chip(page, "buyer", "हो गया"), post=300)
    await until(rec, page, "document.querySelectorAll('#buyer-chat img').length>=2 || (document.querySelectorAll('#buyer-chat img').length>=1 && /Waiting for/.test(document.querySelector('#now-text').textContent))", show=3.0, hold=2200)
    await zoom(page, "#ledger-card", s=1.45, hold=2600)
    rec.mark("05_follow_up")
    await until(rec, page, "!!Array.from(document.querySelectorAll('#seller-comp .chip')).find(c=>c.title.startsWith('Theek hai bhai, voice'))", hold=2600)
    q = await page.evaluate_handle("[...document.querySelectorAll('#seller-chat .b')].pop()")
    await zoom(page, q, s=1.6, hold=2600)
    await click(page, page.locator("#seller-comp button[title^='Send as a voice note']"), post=600)
    await click(page, page.locator("#seller-comp .chip[title^='Theek hai bhai, voice']").first, post=300)
    await until(rec, page, "!!Array.from(document.querySelectorAll('#seller-comp .chip')).find(c=>/^(Haan|हाँ|હા)$/.test(c.textContent.trim()))", show=3.0, hold=1500)
    rb = await page.evaluate_handle("[...document.querySelectorAll('#seller-chat .b')].pop()")
    await zoom(page, rb, s=1.7, hold=2800)
    await click(page, page.locator("#seller-comp .chip").filter(has_text="Haan").first, post=300)
    await until(rec, page, "/6,300/.test(document.querySelector('#n-in_dispute')?.textContent||'')", show=3.0, hold=2400)
    await until(rec, page, "!!Array.from(document.querySelectorAll('#seller-comp .chip')).find(c=>c.title.startsWith('Theek hai bhai, 875'))", hold=1600)
    await click(page, page.locator("#seller-comp .chip[title^='Theek hai bhai, 875']").first, post=300)
    await until(rec, page, "!!Array.from(document.querySelectorAll('#buyer-comp .chip')).find(c=>c.title.startsWith('Theek hai, 875'))", show=3.0, hold=2400)
    await click(page, page.locator("#buyer-comp .chip[title^='Theek hai, 875']").first, post=300)
    await until(rec, page, "document.querySelector('#approve').classList.contains('show')", show=3.0, hold=1800)
    rec.mark("06_approve")
    await zoom(page, "#approve", s=1.4, hold=2400)
    await click(page, page.locator("#approve .btn.primary, #approve button.primary").first, post=300)
    await until(rec, page, "/Settled/.test(document.querySelector('#now-text').textContent)", show=3.0, hold=1500)
    fb = await page.evaluate_handle("[...document.querySelectorAll('#buyer-chat .b')].pop()")
    await zoom(page, fb, s=1.7, hold=2200)
    fs = await page.evaluate_handle("[...document.querySelectorAll('#seller-chat .b')].pop()")
    await zoom(page, fs, s=1.7, hold=2200)
    await wait(page, 1500)
    await rec.stop()
    await page.evaluate("fetch('/api/desk/stop',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({desk_id:sessionStorage.getItem('wow-desk')})})")


async def take_wb(page, rec):
    await page.goto(B + "/"); await wait(page, 3000)
    await rec.start()
    rec.mark("07_hard_cases")
    await wait(page, 600)
    await click(page, page.get_by_text("Unsigned Bilties").first, post=2200)
    await zoom(page, ".inline-finding.rule", s=1.6, hold=2600)
    await click(page, page.get_by_text("Messy Payment").first, post=2000)
    panel = await page.evaluate_handle("[...document.querySelectorAll('.insp-card')].find(e=>/Messy Match Confidence/i.test(e.textContent))")
    await zoom(page, panel, s=1.7, hold=3200)
    rec.mark("08_proofs")
    await click(page, page.get_by_text("Proofs & tests").first, post=2200)
    tiles = await page.evaluate_handle("document.querySelector('.metric-card').parentElement")
    await zoom(page, tiles, s=1.5, hold=3000)
    para = await page.evaluate_handle("[...document.querySelectorAll('div')].find(e=>e.textContent.trim().startsWith('Blind exam · 20 full judgments')).parentElement")
    await zoom(page, para, s=1.55, hold=3800)
    await wait(page, 800)
    await rec.stop()


async def take_cards(page, rec):
    await page.goto((HERE / "cards.html").as_uri()); await page.wait_for_load_state("networkidle"); await wait(page, 1200)
    await page.evaluate("__cursor(false)")
    await rec.start()
    for i, (cid, hold) in enumerate((("problem", 5200), ("end", 5200))):
        if i:
            await rec.resume()
        rec.mark("02_problem" if cid == "problem" else "09_end")
        await wait(page, 500); await page.evaluate(f"__show('{cid}')"); await wait(page, hold)
        await page.evaluate(f"__hide('{cid}')"); await wait(page, 900)
        rec.pause()
    await rec.resume(); await rec.stop()


async def main(which: str, out: Path):
    async with async_playwright() as p:
        b = await p.chromium.launch(channel="chrome", headless=True, args=["--force-device-scale-factor=2", f"--window-size={W},{H + 87}", "--hide-scrollbars"])
        ctx = await b.new_context(no_viewport=True)
        await ctx.add_init_script("try{localStorage.setItem('wow-theme','dark')}catch(e){}")
        await ctx.add_init_script(OVERLAY)
        page = await ctx.new_page()
        errs: list[str] = []; page.on("pageerror", lambda e: errs.append(str(e)[:200]))
        assert await page.evaluate("[innerWidth,innerHeight]") in ([W, H],), await page.evaluate("[innerWidth,innerHeight]")
        rec = Rec(page, out)
        await {"desk": take_desk, "wb": take_wb, "cards": take_cards}[which](page, rec)
        print(f"{which}: {len(rec.frames)} frames, page errors: {errs}")
        await b.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "takes" / sys.argv[1]))
