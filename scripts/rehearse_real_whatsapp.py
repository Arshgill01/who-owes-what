"""Rehearse Real WhatsApp mode end to end against a FAKE bridge, before filming with real phones.

No real WhatsApp is involved: this script stands in for the Go whatsapp-bridge (serves /api/send and
/api/download on :8091 and writes incoming messages into a throwaway messages.db, the way the bridge does),
starts a second app server on :8001 wired to it, and plays both phones through a full filing:
seller writes from a hidden @lid id -> forwards the C1 chat export + bank statement -> card back ->
types the buyer's number -> buyer sends a statement -> follow-up to zero -> officer approves.
A stranger also writes to the desk and must get no reply.

    uv run python scripts/rehearse_real_whatsapp.py

Uses the phone-kit files from data/cases/c1_seasonal_return and the warm .cache/sie (≈0 new SIE calls
after one simulated run of the desk).
"""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, threading, time, urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from who_owes_what.web.server import _desk_preset  # noqa: E402

FAKE = Path(tempfile.mkdtemp(prefix="wow_fakebridge_"))
APP = "http://127.0.0.1:8001"
SELLER_ZIP, SELLER_CSV, BUYER_TXT = (_desk_preset(k)[0] for k in ("c1_chat", "c1_bank", "c1_buyer"))

SELLER, BUYER, STRANGER, LID = "919800000001", "919800000002", "919800000077", "155300000000001"
OUT: list[dict] = []
MEDIA: dict[str, str] = {}


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        if self.path.endswith("/send"):
            OUT.append({"to": str(body.get("recipient")), "text": body.get("message") or "", "media": body.get("media_path"), "t": time.time()})
            res = {"success": True, "message": "sent"}
        elif self.path.endswith("/download"):
            p = MEDIA.get(body.get("message_id"))
            res = {"success": bool(p), "path": p}
        else:
            res = {"success": False}
        data = json.dumps(res).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)


def put(chat: str, text: str = "", media: Path | None = None, mtype: str = ""):
    mid = f"m{len(MEDIA)}_{time.time_ns()}"
    if media:
        dst = FAKE / "media" / media.name; dst.parent.mkdir(exist_ok=True); shutil.copy(media, dst); MEDIA[mid] = str(dst)
    c = sqlite3.connect(FAKE / "messages.db")
    c.execute("INSERT INTO messages (id, chat_jid, sender, content, timestamp, is_from_me, media_type, filename) VALUES (?,?,?,?,?,0,?,?)",
              (mid, chat, chat.split("@")[0], text, datetime.now(timezone.utc).astimezone().isoformat(sep=" "), mtype, media.name if media else None))
    c.commit(); c.close()
    MEDIA.setdefault(mid, "")
    time.sleep(1.1)


def api(path, body=None):
    req = urllib.request.Request(APP + path, data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=60))


def to(num):
    return [m for m in OUT if num in m["to"]]


def wait(cond, what, t=120):
    t0 = time.time()
    while time.time() - t0 < t:
        if cond(): print(f"  ok  {what}  ({time.time()-t0:.0f}s)"); return True
        time.sleep(1)
    print(f"  FAIL {what}"); return False


def state():
    return api("/api/desk?desk_id=rehearsal")


ok = True
def check(c, m):
    global ok; ok = ok and bool(c); print(("  ok  " if c else "  FAIL ") + m)



m = sqlite3.connect(FAKE / "messages.db")
m.execute("CREATE TABLE chats (jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP)")
m.execute("CREATE TABLE messages (id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, is_from_me BOOLEAN, media_type TEXT, filename TEXT, url TEXT, media_key BLOB, file_sha256 BLOB, file_enc_sha256 BLOB, file_length INTEGER, PRIMARY KEY (id, chat_jid))")
m.commit(); m.close()
w = sqlite3.connect(FAKE / "whatsapp.db")
w.execute("CREATE TABLE whatsmeow_lid_map (lid TEXT PRIMARY KEY, pn TEXT UNIQUE NOT NULL)")
w.execute("INSERT INTO whatsmeow_lid_map VALUES (?, ?)", (LID, SELLER)); w.commit(); w.close()
env = {**os.environ, "WHATSAPP_BRIDGE_URL": "http://127.0.0.1:8091/api", "WHATSAPP_DB_PATH": str(FAKE / "messages.db")}
APP_PROC = subprocess.Popen([sys.executable, "-m", "who_owes_what.web.server", "--port", "8001"], cwd=ROOT, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(90):
    try:
        urllib.request.urlopen(APP + "/api/health", timeout=1); break
    except Exception:
        time.sleep(1)
srv = ThreadingHTTPServer(("127.0.0.1", 8091), Bridge); threading.Thread(target=srv.serve_forever, daemon=True).start()
print("start desk (real mode, allow-list = seller + buyer)")
api("/api/desk/start", {"desk_id": "rehearsal", "transport": "whatsapp", "allow": [SELLER, BUYER], "idle_s": 4, "buyer_wait_s": 120, "reminder_after_s": 900})
time.sleep(2.5)
put(f"{STRANGER}@s.whatsapp.net", "hello, is this the association?")
put(f"{LID}@lid", "Namaste ji")
ok &= wait(lambda: to(SELLER), "desk welcomes the seller (who wrote from an @lid id)")
put(f"{LID}@lid", "", SELLER_ZIP, "document")
put(f"{SELLER}@s.whatsapp.net", "", SELLER_CSV, "document")
put(f"{SELLER}@s.whatsapp.net", "ho gaya")
ok &= wait(lambda: any(m["media"] and str(m["media"]).endswith(".png") for m in to(SELLER)), "hisaab card image sent to seller", 240)
ok &= wait(lambda: any("number" in (m["text"] or "").lower() for m in to(SELLER)), "desk asks the seller for the buyer's number")
put(f"{SELLER}@s.whatsapp.net", "+91 98000 00002")
ok &= wait(lambda: to(BUYER), "buyer invited", 60)
put(f"{BUYER}@s.whatsapp.net", "", BUYER_TXT, "document")
put(f"{BUYER}@s.whatsapp.net", "हो गया")
ok &= wait(lambda: state()["filings"] and state()["filings"][-1].get("stage") == "handed_over", "both sides merged, handed to follow-up", 240)

replies = {"seller": ["Theek hai bhai, voice note sun liya. 48 piece chunri return accept kar lete hain, 36,288 kam kar do.",
                      "Theek hai bhai, 875 rate final kar dete hain 120 piece ka."],
           "buyer": ["Theek hai, 875 rate aur ₹3,150 compromise manzoor hai."]}
addr = {"seller": f"{LID}@lid", "buyer": f"{BUYER}@s.whatsapp.net"}
t0 = time.time(); last = None
while time.time() - t0 < 300:
    fu = (state()["filings"][-1].get("followup") or {})
    st, pend = fu.get("status"), (fu.get("pending") or {})
    if st in ("awaiting_approval", "settled", "escalated", "stopped"): break
    party = pend.get("party")
    key = (party, pend.get("action_id"), pend.get("sent_at"))
    if party and key != last and replies.get(party):
        last = key; txt = replies[party].pop(0); print(f"  ..  {party} replies: {txt[:50]}"); put(addr[party], txt)
    time.sleep(1.5)
fu = state()["filings"][-1]["followup"]
print("  ledger now:", fu["events"][-1]["ledger"])
check(fu["status"] == "awaiting_approval", f"follow-up reaches the approval step (status={fu['status']})")
check(fu["events"][-1]["ledger"]["in_dispute"] == 0, "nothing left in dispute")
n_before = {p: len(to(n)) for p, n in (("seller", SELLER), ("buyer", BUYER))}
api("/api/desk/approve", {"desk_id": "rehearsal", "case_id": state()["filings"][-1]["case_id"], "approver": "Case Officer (rehearsal)"})
ok &= wait(lambda: len(to(SELLER)) > n_before["seller"] and len(to(BUYER)) > n_before["buyer"], "final account sent to both phones after approval", 60)
check(not to(STRANGER), "the stranger got no reply (allow-list)")
api("/api/desk/stop", {"desk_id": "rehearsal"})
print("\nmessages the desk sent:", len(OUT), "| to seller:", len(to(SELLER)), "| to buyer:", len(to(BUYER)), "| to stranger:", len(to(STRANGER)))
for m in OUT[-2:]:
    print("  last ->", m["to"][-4:], (m["text"] or "")[:110].replace("\n", " "))
print("REHEARSAL PASS" if ok else "REHEARSAL FAILED")
srv.shutdown()
APP_PROC.terminate()
shutil.rmtree(FAKE, ignore_errors=True)
sys.exit(0 if ok else 1)
