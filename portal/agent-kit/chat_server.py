#!/usr/bin/env python3
"""Calstead agent chat helper. Runs on the client's own agent computer.

The client's portal page talks straight to this program. Messages and chat
history stay on this computer (in ~/.agent-chat/). Calstead's portal only
hands out one-time sign-in tickets, so this program can check who is chatting.

Uses only the Python standard library, plus python-pptx for slide decks
(pip install python-pptx; without it everything else still works).

Settings (environment variables, e.g. in ~/.sorter.env):
  PORTAL_URL, PORTAL_PUBLISHABLE_KEY, PORTAL_AGENT_KEY   same as for counts
  ANTHROPIC_API_KEY      the client's own Claude key
  CHAT_MODEL             optional, default claude-sonnet-5-5 (it also writes slide decks)
  AGENT_NAME             optional, e.g. "The inbox sorter"
  AGENT_BRIEF            optional, one paragraph on what this agent does
  CHAT_CONTEXT_FILE      optional, a log the agent may read from, e.g. ~/sorter.log
  CHAT_PORT              optional, default 8787
  CHAT_ALLOWED_ORIGIN    optional, default https://calsteadstudios.com
  AGENT_TOOLS            optional, a Python file with extra chat tools and a live panel,
                         e.g. ~/stripe_money.py for the money tracker
  AGENT_TOOLS can also answer its own pages under /x/ with handle(method, path, data, person),
                         e.g. ~/drawing_reader.py for the drawing reader
  AGENT_ACTIONS          optional, a Python file with undo(event) and approve(item, body),
                         e.g. ~/sorter.py, used by Undo and Approve in the portal

Run:
  python3 chat_server.py            serve on 127.0.0.1 only
  python3 chat_server.py --tunnel   also start a Cloudflare quick tunnel and tell the
                                    portal its https address (needs `cloudflared`)
"""
import argparse
import hashlib
import importlib.util
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import agent_store   # noqa: E402  (same folder)
import chat_convos   # noqa: E402

HOME = agent_store.DIR
SECRET_FILE = os.path.join(HOME, "secret")
SESSION_HOURS = 1    # the portal quietly asks for a new one, so someone taken off the team is out within the hour
MAX_TEXT = 4000
RATE = (30, 600)   # at most 30 messages per 10 minutes per person
READS = (40, 3600)      # files sent to the AI by an app page (drawings, bids, vendor emails), per person
READ_PATHS = ("/x/read", "/x/updates", "/x/mail")
UPLOADS = (60, 600)     # files added to a chat, per person
SIGN_INS = (120, 600)   # sign-in tickets checked, for everyone together
lock = threading.Lock()
recent = {}


def too_many(what, who, rule):
    """True when this person already did this as often as the rule (times, seconds) allows. Counts this one if not."""
    now = time.time()
    with lock:
        times = [t for t in recent.get((what, who), []) if t > now - rule[1]]
        if len(times) < rule[0]:
            times.append(now)
            recent[(what, who)] = times
            return False
        return True


def env(name, default=None):
    return os.environ.get(name, default)


def log(line):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), line, flush=True)


# ---------- portal calls (tickets and address only; never messages) ----------
def portal(fn, body):
    url = env("PORTAL_URL", "").rstrip("/") + "/rest/v1/rpc/" + fn
    key = env("PORTAL_PUBLISHABLE_KEY", "")
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read() or b"null")


# ---------- sessions: signed with a secret that never leaves this computer ----------
def secret():
    os.makedirs(HOME, mode=0o700, exist_ok=True)
    if not os.path.exists(SECRET_FILE):
        with open(os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
    return open(SECRET_FILE).read().strip().encode()


ACTIONS = None


def actions():
    """The agent's own undo()/approve(), from the file named in AGENT_ACTIONS (e.g. ~/sorter.py)."""
    global ACTIONS
    if ACTIONS is None and env("AGENT_ACTIONS"):
        path = os.path.expanduser(env("AGENT_ACTIONS"))
        spec = importlib.util.spec_from_file_location("agent_actions", path)
        ACTIONS = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ACTIONS)
    return ACTIONS


def tell_portal_waiting():
    """Counts only: how many items wait for a person. Never what they are."""
    try:
        portal("agent_controls", {"p_key": env("PORTAL_AGENT_KEY"), "p_waiting": agent_store.waiting_count()})
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
        log(f"couldn't update the waiting count: {err}")


def make_session(email, name):
    body = json.dumps({"e": email, "n": name or "", "x": int(time.time()) + SESSION_HOURS * 3600}, separators=(",", ":"))
    b = body.encode().hex()
    return b + "." + hmac.new(secret(), b.encode(), hashlib.sha256).hexdigest()


def read_session(token):
    try:
        b, sig = token.split(".", 1)
        if not hmac.compare_digest(sig, hmac.new(secret(), b.encode(), hashlib.sha256).hexdigest()):
            return None
        data = json.loads(bytes.fromhex(b))
        return data if data["x"] > time.time() else None
    except (ValueError, KeyError):
        return None


# ---------- the reply ----------
def context_tail(n=120):
    path = env("CHAT_CONTEXT_FILE")
    if not path:
        return ""
    try:
        with open(os.path.expanduser(path), encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-n:])[-12000:]
    except FileNotFoundError:
        return ""


# ---------- web server ----------
class Handler(BaseHTTPRequestHandler):
    server_version = "CalsteadAgentChat/1"

    def log_message(self, fmt, *args):
        pass

    def cors(self):
        origin = self.headers.get("Origin", "")
        allowed = [o.strip() for o in env("CHAT_ALLOWED_ORIGIN", "https://calsteadstudios.com").split(",")]
        if origin in allowed:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Expose-Headers", "Content-Disposition")
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Max-Age", "600")

    def send_file(self, path, ctype, name=None):
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if name:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(name))
        self.end_headers()
        self.wfile.write(data)

    def stream(self, events):
        """Server-sent events: the reply appears in the portal as it is written."""
        self.close_connection = True
        self.send_response(200)
        self.cors()
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        try:
            for ev in events:
                self.wfile.write(b"data: " + json.dumps(ev, ensure_ascii=False).encode() + b"\n\n")
                self.wfile.flush()
        except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError) as err:
            log(f"model call failed: {err}")
            self.wfile.write(b"data: " + json.dumps({"t": "error", "error": "The AI model didn't answer. Try again in a minute."}).encode() + b"\n\n")
        except (BrokenPipeError, ConnectionResetError):
            log("browser left before the reply finished")

    def send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        limit = 70_000_000 if self.path.startswith("/x/") else 15_000_000 if self.path == "/files" else 20000
        if n > limit:   # /x/: a whole RFQ package for the drawing reader, base64
            raise ValueError("too big")
        return json.loads(self.rfile.read(n) or b"{}")

    def person(self):
        auth = self.headers.get("Authorization", "")
        return read_session(auth[7:]) if auth.startswith("Bearer ") else None

    def plugin_page(self, method, data, person):
        """Pages of the agent's own app (e.g. the drawing reader). The plugin answers
        ("json", code, obj) or ("file", path, content_type, download_name)."""
        pl = chat_convos.plugin()
        if not pl or not hasattr(pl, "handle"):
            return self.send(404, {"error": "not found"})
        try:
            out = pl.handle(method, self.path[2:], data, person)
        except Exception as err:   # the plugin's own failure: say so, keep serving
            log(f"plugin page failed: {err}")
            return self.send(500, {"error": "Something went wrong on the agent computer."})
        if out[0] == "file":
            return self.send_file(out[1], out[2], out[3] if len(out) > 3 else None)
        return self.send(out[1], out[2])

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.send(200, {"ok": True, "name": env("AGENT_NAME", "")})
        p = self.person()
        if not p:
            return self.send(401, {"error": "sign in again"})
        if self.path == "/convos":
            return self.send(200, {"convos": chat_convos.convos()[:100]})
        m = re.fullmatch(r"/convos/([0-9a-f]{12}|main)", self.path)
        if m:
            c = chat_convos.get_convo(m.group(1))
            if not c:
                return self.send(404, {"error": "That conversation is gone."})
            return self.send(200, {"convo": c, "messages": chat_convos.messages(c["id"])})
        m = re.fullmatch(r"/files/([0-9a-f]{12})(?:/preview/(\d+))?", self.path)
        if m:
            path, ctype = chat_convos.file_path(m.group(1), int(m.group(2)) if m.group(2) else None)
            if not path or not os.path.exists(path):
                return self.send(404, {"error": "file not found"})
            return self.send_file(path, ctype, None if m.group(2) else os.path.basename(path))
        if self.path == "/history":   # older portal pages: the latest conversation
            cs = chat_convos.convos()
            return self.send(200, {"messages": chat_convos.messages(cs[0]["id"]) if cs else [], "you": p["e"]})
        if self.path == "/needs":
            return self.send(200, {"items": [strip_need(i) for i in agent_store.needs("waiting")[:50]],
                                   "recent": [strip_need(i) for i in agent_store.needs(None) if i["status"] != "waiting"][:10]})
        if self.path == "/activity":
            return self.send(200, {"items": [strip_ev(e) for e in agent_store.activity(150, 7)]})
        if self.path == "/rules":
            return self.send(200, {"rules": agent_store.rules()})
        if self.path.startswith("/x/"):
            return self.plugin_page("GET", {}, p)
        if self.path == "/panel":   # a live panel for the agent's Overview, e.g. Money (never stored by Calstead)
            pl = chat_convos.plugin()
            if not pl or not hasattr(pl, "panel"):
                return self.send(404, {"error": "no panel"})
            return self.send(200, pl.panel())
        self.send(404, {"error": "not found"})

    def do_POST(self):
        try:
            data = self.body()
        except (ValueError, json.JSONDecodeError):
            return self.send(400, {"error": "bad request"})
        if self.path == "/session":
            if too_many("session", "", SIGN_INS):
                return self.send(429, {"error": "Too many sign-ins just now. Try again in a few minutes."})
            try:
                who = portal("redeem_chat_ticket", {"p_key": env("PORTAL_AGENT_KEY"), "p_ticket": str(data.get("ticket", ""))})
            except urllib.error.HTTPError:
                return self.send(401, {"error": "Sign-in ticket not accepted. Reload the page."})
            except (urllib.error.URLError, TimeoutError):
                return self.send(502, {"error": "Couldn't check your sign-in. Try again."})
            log(f"session for {who['email']}")
            return self.send(200, {"session": make_session(who["email"], who.get("name")), "hours": SESSION_HOURS})
        p = self.person()
        if not p:
            return self.send(401, {"error": "sign in again"})
        if self.path.startswith("/x/"):
            if self.path.partition("?")[0] in READ_PATHS and too_many("read", p["e"], READS):
                return self.send(429, {"error": "That's a lot of files in an hour. Wait a bit, then send the rest."})
            return self.plugin_page("POST", data, p)
        m = re.fullmatch(r"/convos/([0-9a-f]{12}|main)/message", self.path)
        if m or self.path == "/message":
            if m:
                c = chat_convos.get_convo(m.group(1))
            else:   # older portal pages: the latest conversation
                c = (chat_convos.convos() or [None])[0] or chat_convos.new_convo(p["e"])
            if not c:
                return self.send(404, {"error": "That conversation is gone."})
            text = str(data.get("text", "")).strip()
            files = [chat_convos.file_meta(f) for f in (data.get("files") or [])[:5]]
            files = [chat_convos.public_meta(f) for f in files if f]
            if (not text and not files) or len(text) > MAX_TEXT:
                return self.send(400, {"error": f"Write 1 to {MAX_TEXT} characters."})
            if too_many("message", p["e"], RATE):
                return self.send(429, {"error": "That's a lot of messages. Wait a few minutes."})
            chat_convos.add_message(c["id"], "person", p["e"], text, files)
            events = chat_convos.run_turn(p, c["id"], context_tail())
            if m:
                return self.stream(events)
            try:
                done = [e for e in events if e["t"] == "done"][0]
            except (urllib.error.URLError, TimeoutError, RuntimeError, json.JSONDecodeError) as err:
                log(f"model call failed: {err}")
                return self.send(502, {"error": "The AI model didn't answer. Try again in a minute."})
            return self.send(200, {"reply": done["message"]["text"], "rule": done["rule"]})
        if self.path == "/convos":
            return self.send(200, {"convo": chat_convos.new_convo(p["e"], data.get("title", ""))})
        m = re.fullmatch(r"/convos/([0-9a-f]{12}|main)/(rename|delete)", self.path)
        if m:
            if not chat_convos.get_convo(m.group(1)):
                return self.send(404, {"error": "That conversation is gone."})
            if m.group(2) == "delete":
                chat_convos.delete_convo(m.group(1))
            else:
                chat_convos.update_convo(m.group(1), title=str(data.get("title", "")).strip()[:80])
            return self.send(200, {"ok": True})
        if self.path == "/files":
            if too_many("upload", p["e"], UPLOADS):
                return self.send(429, {"error": "That's a lot of files. Wait a few minutes."})
            try:
                meta = chat_convos.save_upload(data.get("name"), data.get("type"), str(data.get("data", "")), p["e"])
            except (ValueError, TypeError) as err:
                return self.send(400, {"error": str(err) if isinstance(err, ValueError) and "MB" in str(err) else "That file couldn't be read."})
            return self.send(200, {"file": chat_convos.public_meta(meta)})
        m = re.fullmatch(r"/needs/([0-9a-f]{12})", self.path)
        if m:
            item = agent_store.get_need(m.group(1))
            if not item or item["status"] != "waiting":
                return self.send(409, {"error": "Already handled."})
            act = data.get("action")
            if act == "skip":
                agent_store.resolve_need(item["id"], "skipped", p["e"])
                agent_store.add_activity(f"Skipped: {item['title']} ({p['e']})", "skipped")
                tell_portal_waiting()
                return self.send(200, {"ok": True, "note": "Skipped."})
            if act == "approve":
                body = str(data.get("body", item["body"]))[:20000]
                try:
                    note = actions().approve(item, body) if actions() else "Approved."
                except Exception as err:   # the agent's own action failed: tell the person why
                    log(f"approve failed: {err}")
                    return self.send(502, {"error": f"Couldn't do it: {err}"})
                agent_store.resolve_need(item["id"], "approved", p["e"], body)
                agent_store.add_activity(f"Approved: {item['title']} ({p['e']}). {note}", "approved")
                tell_portal_waiting()
                return self.send(200, {"ok": True, "note": note})
            return self.send(400, {"error": "say approve or skip"})
        m = re.fullmatch(r"/activity/([0-9a-f]{12})/undo", self.path)
        if m:
            ev = agent_store.find_activity(m.group(1))
            if not ev or ev["undone"] or not ev.get("undo"):
                return self.send(409, {"error": "This can't be undone."})
            try:
                note = actions().undo(ev) if actions() else ""
            except Exception as err:
                return self.send(502, {"error": f"Couldn't undo: {err}"})
            agent_store.mark_undone(ev["id"])
            agent_store.add_activity(f"Undid: {ev['text']} ({p['e']})", "undo")
            return self.send(200, {"ok": True, "note": note})
        try:
            if self.path == "/rules":
                return self.send(200, {"rule": agent_store.add_rule(data.get("text", ""), p["e"])})
            m = re.fullmatch(r"/rules/([0-9a-f]{12})(/delete)?", self.path)
            if m and m.group(2):
                return self.send(200 if agent_store.delete_rule(m.group(1), p["e"]) else 404, {"ok": True})
            if m:
                r = agent_store.update_rule(m.group(1), data.get("text", ""), p["e"])
                return self.send(200 if r else 404, {"rule": r})
        except ValueError as err:
            return self.send(400, {"error": str(err)})
        self.send(404, {"error": "not found"})


def strip_need(i):
    return {k: i.get(k) for k in ("id", "at", "kind", "title", "body", "context", "status", "by", "done_at")}


def strip_ev(e):
    return {"id": e["id"], "at": e["at"], "kind": e["kind"], "text": e["text"], "can_undo": bool(e.get("undo")) and not e["undone"], "undone": e["undone"]}


def resolves(host, wait=1800):
    """New quick-tunnel names can take 5 to 20+ minutes to be published (cloudflare/cloudflared#1835).
    Ask Cloudflare's own DNS over HTTPS (so no resolver caches the "not found") until the name exists.
    Don't restart while waiting: a new tunnel gets a new name and the wait starts over."""
    end = time.time() + wait
    while time.time() < end:
        try:
            req = urllib.request.Request("https://cloudflare-dns.com/dns-query?type=A&name=" + host,
                                         headers={"accept": "application/dns-json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                if json.load(resp).get("Answer"):
                    return True
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
            pass
        time.sleep(20)
    return False


def start_tunnel(port):
    """Start a Cloudflare quick tunnel and tell the portal its address once it is reachable."""
    proc = subprocess.Popen(["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def announce(url):
        log(f"tunnel registered at {url}; waiting for its name to be published")
        if not resolves(url[len("https://"):]):
            log(f"tunnel {url} still had no public name after 30 minutes; starting a new one")
            proc.kill()
            return
        try:
            portal("set_chat_url", {"p_key": env("PORTAL_AGENT_KEY"), "p_url": url})
            log(f"tunnel up at {url}; portal told")
        except (urllib.error.URLError, TimeoutError) as err:
            log(f"tunnel up at {url} but couldn't tell the portal: {err}")

    def watch():
        told = False
        for line in proc.stdout:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not told:
                told = True
                threading.Thread(target=announce, args=(m.group(0),), daemon=True).start()
        log("tunnel stopped")
        os._exit(1)   # let cron or the restart loop bring everything back
    threading.Thread(target=watch, daemon=True).start()


def main():
    ap = argparse.ArgumentParser(description="Chat helper for a Calstead AI employee.")
    ap.add_argument("--tunnel", action="store_true", help="start a Cloudflare quick tunnel and report it")
    args = ap.parse_args()
    missing = [n for n in ("PORTAL_URL", "PORTAL_PUBLISHABLE_KEY", "PORTAL_AGENT_KEY", "ANTHROPIC_API_KEY") if not env(n)]
    if missing:
        sys.exit("Missing settings: " + ", ".join(missing))
    port = int(env("CHAT_PORT", "8787"))
    secret()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    log(f"chat helper on 127.0.0.1:{port}")
    if args.tunnel:
        start_tunnel(port)
    srv.serve_forever()


if __name__ == "__main__":
    main()
