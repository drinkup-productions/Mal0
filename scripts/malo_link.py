#!/usr/bin/env python3
"""malo_link — LAN comms server between the user (phone/app) and MalO's session.

Stdlib only. Auth: X-Malo-Token header or ?token=. Token auto-generated on
first run at ~/.config/malo_link_token (printed once to stdout as NEW_TOKEN=).

Endpoints:
  GET  /            -> tiny chat page (works in a phone browser = instant "app")
  POST /msg         -> {text} appended to <MALO_DATA>/inbox.txt (MalO's poller wakes on it)
  GET  /msgs?since=N-> JSON {"outbox":[lines since N], "last":N', "inbox_total":K}
  POST /tasks       -> {title,detail}: queue a task for MalO; echoes "TASK <id> queued:" to inbox (wakes her)
  GET  /tasks       -> {"seq":K,"tasks":[...]}: all tasks + last notes (app polls this for progress)
  GET  /shot        -> fresh spectacle PNG of the current screen (no window changes)
  GET  /state       -> JSON: contents of <MALO_DATA>/state.json if present
  GET  /health      -> uptime, MC-bridge liveness, state-file age

Outbox convention: MalO appends one line per user-facing message to
<MALO_DATA>/outbox.txt; this server just serves that file.
"""
import hashlib
import json, os, secrets, shutil, subprocess, time, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("MALO_LINK_PORT", "8377"))
TOKEN_FILE = os.path.expanduser("~/.config/malo_link_token")
DATA_DIR = os.environ.get("MALO_DATA", os.path.expanduser("~/.malo/data"))
os.makedirs(DATA_DIR, exist_ok=True)
INBOX = os.path.join(DATA_DIR, "inbox.txt")
OUTBOX = os.path.join(DATA_DIR, "outbox.txt")
STATE = os.path.join(DATA_DIR, "state.json")
# MALO-BUNDLE v1: staging area for agent-state transfers + single-writer lease.
STAGING = os.environ.get("MALO_STAGING", os.path.expanduser("~/.malo/staging"))
LEASE_FILE = os.path.expanduser("~/.malo/lease.json")
DORMANT_FILE = os.path.expanduser("~/.malo/dormant")
BUNDLE_MAX = 512 << 20


def _dormant_info():
    try:
        d = json.load(open(DORMANT_FILE))
    except Exception:
        d = {}
    d.setdefault("reply", "MalO is not home - she's travelling in your pocket. "
                          "Bundles still get through; messages don't. "
                          "Run malo_travel.py come-home to wake her.")
    return d


def _safe_rel(raw):
    """Sanitize a bundle relpath: no absolute, no '..', dot-free segments."""
    rel = urllib.parse.unquote(raw).lstrip("/")
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    return "/".join(parts)


def _lease_read():
    try:
        return json.load(open(LEASE_FILE))
    except Exception:
        return {"holder": None, "state": "free", "ts": None}
SHOT_ENV = {**os.environ, "XDG_RUNTIME_DIR": "/run/user/1000",
            "WAYLAND_DISPLAY": "wayland-1", "DISPLAY": ":0"}

TASKS_FILE = os.environ.get("MALO_TASKS_FILE",
                            os.path.expanduser("~/.config/malo/tasks.jsonl"))
START_TS = time.time()
import socket, threading
TASK_LOCK = threading.Lock()


def _tasks_read():
    if not os.path.exists(TASKS_FILE):
        return []
    out = []
    for l in open(TASKS_FILE):
        l = l.strip()
        if l:
            try:
                out.append(json.loads(l))
            except Exception:
                pass
    return out


def _tasks_write(tasks):
    os.makedirs(os.path.dirname(TASKS_FILE), exist_ok=True)
    tmp = TASKS_FILE + ".tmp"
    with open(tmp, "w") as f:
        for t in tasks:
            f.write(json.dumps(t) + "\n")
    os.replace(tmp, TASKS_FILE)


def _bridge_alive():
    disc = os.path.expanduser("~/.mcpfabric/bridge.json")
    if not os.path.exists(disc):
        return "down"
    try:
        d = json.load(open(disc))
        b = d.get("bridge", d) if isinstance(d, dict) else {}
        host = str(b.get("host") or "127.0.0.1")
        port = int(b.get("port") or 25599)
        s = socket.create_connection((host, port), timeout=0.4); s.close()
        return "up"
    except Exception:
        return "down (game not running)"

if os.path.exists(TOKEN_FILE):
    TOKEN = open(TOKEN_FILE).read().strip()
else:
    os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
    TOKEN = secrets.token_urlsafe(16)
    with open(TOKEN_FILE, "w") as f:
        f.write(TOKEN + "\n")
    print("NEW_TOKEN=" + TOKEN, flush=True)


def tail_lines(path, since=0):
    if not os.path.exists(path):
        return [], 0
    lines = [l.rstrip("\n") for l in open(path) if l.strip()]
    return lines[since:], len(lines)


PAGE = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>MalO link</title>
<style>body{background:#14121a;color:#e8e4f0;font-family:system-ui;margin:0;padding:12px}
#chat{display:flex;flex-direction:column;height:62vh;overflow-y:auto;border-bottom:1px solid #3a3550}
.m{max-width:85%;padding:6px 10px;border-radius:10px;margin:4px 0;white-space:pre-wrap}
.in{align-self:flex-end;background:#4b3d78}.out{align-self:flex-start;background:#2a2735}
.ok{color:#9fe89f;font-size:.8em;text-align:right}
#row{display:flex;gap:6px;padding-top:8px}input{flex:1;padding:10px;border-radius:8px;border:0}
button{padding:10px 14px;border-radius:8px;border:0;background:#7c5cd6;color:white}
#shotwrap{margin-top:8px;text-align:center}
#shot{width:100%;display:none}</style></head><body>
<h3 style="margin:4px 0">MalO link</h3>
<div id=tokenwrap>Token: <input id=tok style="width:9em;padding:6px">
<button onclick=save()>connect</button></div>
<div id=chat></div>
<div id=row><input id=in placeholder=message MalO... onkeydown='if(event.key==Enter)send()' >
<button onclick=send()>send</button> <button style="background:#4a5" onclick=shot()>screen</button></div>
<div id=shotwrap><img id=shot alt=screenshot onload='this.style.display="block"'></div>
<script>
let tok=localStorage.getItem("malo_tok")||"", since=0, mySent=0;
const chat=document.getElementById("chat");
document.getElementById("tok").value=tok;
function add(w,cls){const d=document.createElement("div");d.className="m "+cls;d.textContent=w;chat.appendChild(d);chat.scrollTop=chat.scrollHeight;return d}
async function j(u,o){try{const r=await fetch(u,{headers:{"X-Malo-Token":tok},...o});if(r.status==401)return {unauth:1};return await r.json()}catch(e){return null}}
function save(){tok=document.getElementById("tok").value.trim();localStorage.setItem("malo_tok",tok);document.getElementById("tokenwrap").style.opacity=.5;poll()}
let lastMine=null, delivered=false;
async function poll(){const m=await j("/msgs?since="+since);if(!m)return;if(m.unauth)return;
 for(const l of m.outbox)add(l,"out");since=m.last;
 if(mySent>0 && m.inbox_total>mySent-delivered){delivered=true;if(lastMine)lastMine.insertAdjacentHTML("beforeend","<div class=ok>&#10003; delivered</div>")}
 setTimeout(poll,2500)}
async function send(){const el=document.getElementById("in"),t=el.value.trim();if(!t)return;el.value="";
 lastMine=add(t,"in");delivered=false;mySent++;
 await j("/msg",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({text:t})})}
async function shot(){const r=await fetch("/shot?token="+tok);if(r.ok){document.getElementById("shot").src=r.url}else alert("bad token")}
setInterval(poll,2500)
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _auth(self, q):
        t = self.headers.get("X-Malo-Token") or q.get("token", [""])[0]
        return t == TOKEN

    def _json(self, code, obj):
        body = (json.dumps(obj) + "\n").encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if not self._auth(q):
            return self.send_error(401, "bad token")
        if u.path == "/":
            b = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/msgs":
            since = int(q.get("since", 0))
            out, last = tail_lines(OUTBOX, since)
            _, in_n = tail_lines(INBOX, 0)
            body = json.dumps({"outbox": out, "last": last,
                               "inbox_total": in_n}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/shot":
            tmp = os.path.join(DATA_DIR, f"shot_{int(time.time())}.png")
            try:
                subprocess.run(["spectacle", "-b", "-n", "-o", tmp],
                               env=SHOT_ENV, timeout=15)
            except Exception:
                pass
            if not os.path.exists(tmp):
                return self.send_error(404, "no shot")
            b = open(tmp, "rb").read()
            os.unlink(tmp)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.end_headers()
            self.wfile.write(b)
        elif u.path == "/state":
            body = b'{"state":"unknown"}\n'
            if os.path.exists(STATE):
                try:
                    body = (json.dumps(json.load(open(STATE))) + "\n").encode()
                except Exception:
                    pass
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/tasks":
            with TASK_LOCK:
                tasks = _tasks_read()
            seq = max([t.get("rev", 0) for t in tasks], default=0)
            feed = []
            for t in tasks:
                notes = t.get("notes") or []
                feed.append({"id": t["id"], "title": t.get("title", ""),
                             "status": t.get("status", "queued"),
                             "updated": t.get("updated"), "rev": t.get("rev", 0),
                             "last_note": notes[-1].get("text", "") if notes else ""})
            body = json.dumps({"seq": seq, "tasks": feed}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/health":
            st_age = None
            if os.path.exists(STATE):
                st_age = round(time.time() - os.path.getmtime(STATE), 1)
            body = json.dumps({"up": True, "uptime_s": int(time.time() - START_TS),
                               "mc_bridge": _bridge_alive(),
                               "state_age_s": st_age}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/lease":
            body = (json.dumps(_lease_read()) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/home":
            away = os.path.exists(DORMANT_FILE)
            d = _dormant_info() if away else {}
            self._json(200, {"home": not away, "lease": _lease_read(),
                             "dormant_since": d.get("since"), "holder": d.get("holder")})
        elif u.path == "/bundle/manifest":
            p = os.path.join(STAGING, "manifest.json")
            if not os.path.exists(p):
                return self.send_error(404, "no bundle staged")
            b = open(p, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b)
        elif u.path.startswith("/bundle/"):
            rel = _safe_rel(u.path[len("/bundle/"):])
            if rel is None or rel == "manifest.json":
                return self.send_error(400, "bad path")
            p = os.path.join(STAGING, *rel.split("/"))
            if not (p.startswith(os.path.abspath(STAGING) + os.sep) and os.path.isfile(p)):
                return self.send_error(404, "not staged")
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.end_headers()
            with open(p, "rb") as f:
                shutil.copyfileobj(f, self.wfile)
        else:
            self.send_error(404)

    def do_PUT(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if not self._auth(q):
            return self.send_error(401, "bad token")
        if not u.path.startswith("/bundle/"):
            return self.send_error(404)
        rel = _safe_rel(u.path[len("/bundle/"):])
        if rel is None:
            return self.send_error(400, "bad path")
        n = int(self.headers.get("Content-Length", 0))
        if n < 0 or n > BUNDLE_MAX:
            return self.send_error(400, "bad size")
        p = os.path.join(STAGING, *rel.split("/"))
        ap = os.path.abspath(STAGING) + os.sep
        if not p.startswith(ap):
            return self.send_error(400, "bad path")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        want = (self.headers.get("x-sha256") or "").lower()
        h = hashlib.sha256()
        tmp = p + ".part"
        left = n
        with open(tmp, "wb") as f:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    os.unlink(tmp)
                    return self.send_error(400, "short body")
                left -= len(chunk)
                h.update(chunk)
                f.write(chunk)
        if want and h.hexdigest() != want:
            os.unlink(tmp)
            return self.send_error(422, "sha mismatch")
        os.replace(tmp, p)
        body = json.dumps({"ok": True, "path": rel, "size": n}).encode()
        self.send_response(201)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if not self._auth(q):
            return self.send_error(401, "bad token")
        if u.path in ("/msg", "/tasks") and os.path.exists(DORMANT_FILE):
            d = _dormant_info()
            return self._json(503, {"error": "malo-not-home", "reply": d["reply"],
                                    "holder": d.get("holder"), "since": d.get("since")})
        if u.path == "/msg":
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n) if n else b""
            try:
                text = json.loads(raw).get("text", "").strip()
            except Exception:
                text = raw.decode(errors="ignore").strip()
            if not text:
                return self.send_error(400, "empty")
            with open(INBOX, "a") as f:
                f.write(text + "\n")
            body = b'{"ok":true}\n'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/tasks":
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n) if n else b""
            try:
                d = json.loads(raw)
                title = str(d.get("title", "")).strip()[:200]
                detail = str(d.get("detail", "")).strip()[:4000]
            except Exception:
                return self.send_error(400, "bad json")
            if not title:
                return self.send_error(400, "title required")
            with TASK_LOCK:
                tasks = _tasks_read()
                tid = max([t.get("id", 0) for t in tasks], default=0) + 1
                now = time.time()
                task = {"id": tid, "title": title, "detail": detail,
                        "status": "queued", "created": now, "updated": now,
                        "rev": 1,
                        "notes": [{"ts": now, "text": "queued from phone"}]}
                tasks.append(task)
                _tasks_write(tasks)
            with open(INBOX, "a") as f:
                f.write("TASK %d queued: %s\n" % (tid, title))
            body = json.dumps({"id": tid}).encode()
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/dormant":
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n) if n else b"{}"
            try:
                d = json.loads(raw or b"{}")
            except Exception:
                return self.send_error(400, "bad json")
            if d.get("on"):
                os.makedirs(os.path.dirname(DORMANT_FILE), exist_ok=True)
                info = {"holder": str(d.get("id", ""))[:120] or _lease_read().get("holder"),
                        "since": time.time(), "note": str(d.get("note", ""))[:300]}
                tmp = DORMANT_FILE + ".part"
                with open(tmp, "w") as f:
                    json.dump(info, f)
                os.replace(tmp, DORMANT_FILE)
            else:
                try:
                    os.unlink(DORMANT_FILE)
                except FileNotFoundError:
                    pass
            self._json(200, {"ok": True, "home": not os.path.exists(DORMANT_FILE)})
        elif u.path == "/claim":
            n = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(n) if n else b"{}"
            try:
                d = json.loads(raw or b"{}")
            except Exception:
                return self.send_error(400, "bad json")
            action = str(d.get("action", ""))
            ident = str(d.get("id", ""))[:120]
            prev = _lease_read()
            if action == "reset":
                lease = {"holder": None, "state": "free", "ts": time.time()}
            elif action in ("wake", "handoff") and ident:
                lease = {"holder": ident, "state": "active",
                         "ts": time.time(), "prev_holder": prev.get("holder")}
            else:
                return self.send_error(400, "need id + action wake|handoff|reset")
            os.makedirs(os.path.dirname(LEASE_FILE), exist_ok=True)
            tmp = LEASE_FILE + ".part"
            with open(tmp, "w") as f:
                json.dump(lease, f)
            os.replace(tmp, LEASE_FILE)
            body = (json.dumps({"ok": True, "lease": lease}) + "\n").encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_error(404)


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    print("MALO_LINK_READY port=%d token_len=%d" % (PORT, len(TOKEN)), flush=True)
    srv.serve_forever()
