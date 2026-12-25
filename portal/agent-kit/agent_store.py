"""Calstead agent kit: what an AI employee keeps on its OWN computer.

Three small files under ~/.agent-chat/ (only this computer's user can read them):
  needs.json         items waiting for a person ("Needs you")
  activity.jsonl     what the agent did ("What I did"), with undo details
  rules.json         rules the client taught it ("What it knows"); every change
                     is also appended to rules-history.jsonl so it can be rolled back

Nothing here is sent to Calstead. The portal reads it live through the agent's
own chat helper, with the same one-time sign-in passes as chat.
"""
import fcntl
import json
import os
import secrets
import shutil
import time
from contextlib import contextmanager

DIR = os.path.expanduser(os.environ.get("AGENT_DATA_DIR", "~/.agent-chat"))


def _path(name):
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    return os.path.join(DIR, name)


@contextmanager
def _locked():
    with open(_path(".lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _read_json(name, default):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write_json(name, data):
    tmp = _path(name + ".tmp")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _path(name))


def _append(name, obj):
    p = _path(name)
    with open(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")


def _id():
    return secrets.token_hex(6)


# ---------- trash ----------
def trash(path):
    """Instead of erasing: move a file or folder to trash/, where it stays 30 days. To put it back, move it back."""
    root = _path("trash")
    os.makedirs(root, mode=0o700, exist_ok=True)
    for n in os.listdir(root):
        if n[:10].isdigit() and int(n[:10]) < time.time() - 30 * 86400:
            shutil.rmtree(os.path.join(root, n), ignore_errors=True)
    if os.path.exists(path):
        box = os.path.join(root, f"{int(time.time())}-{_id()}")
        os.mkdir(box, 0o700)
        shutil.move(path, os.path.join(box, os.path.basename(path)))


# ---------- What I did ----------
def add_activity(text, kind="done", undo=None):
    """undo: a dict the agent's own undo() understands, or None if it can't be undone."""
    ev = {"id": _id(), "at": int(time.time()), "kind": kind, "text": text, "undo": undo, "undone": False}
    with _locked():
        _append("activity.jsonl", ev)
    return ev["id"]


def activity(limit=200, since_days=7):
    cutoff = time.time() - since_days * 86400
    try:
        with open(_path("activity.jsonl"), encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]
    except FileNotFoundError:
        return []
    undone = {r["id"] for r in rows if r.get("kind") == "undone-mark"}
    out = [dict(r, undone=r["id"] in undone) for r in rows if r.get("kind") != "undone-mark" and r["at"] >= cutoff]
    return out[-limit:][::-1]


def find_activity(ev_id):
    return next((r for r in activity(5000, 60) if r["id"] == ev_id), None)


def mark_undone(ev_id):
    with _locked():
        _append("activity.jsonl", {"id": ev_id, "at": int(time.time()), "kind": "undone-mark"})


# ---------- Needs you ----------
def add_need(kind, title, body, data=None, context=""):
    item = {"id": _id(), "at": int(time.time()), "kind": kind, "title": title, "body": body,
            "context": context, "data": data or {}, "status": "waiting"}
    with _locked():
        items = _read_json("needs.json", [])
        items.append(item)
        _write_json("needs.json", items[-500:])
    return item["id"]


def needs(status="waiting"):
    items = _read_json("needs.json", [])
    return [i for i in items if status is None or i["status"] == status][::-1]


def waiting_count():
    return len(needs("waiting"))


def get_need(item_id):
    return next((i for i in _read_json("needs.json", []) if i["id"] == item_id), None)


def resolve_need(item_id, status, by, body=None):
    with _locked():
        items = _read_json("needs.json", [])
        for i in items:
            if i["id"] == item_id:
                if i["status"] != "waiting":
                    return None
                i.update(status=status, by=by, done_at=int(time.time()))
                if body is not None:
                    i["body"] = body
                _write_json("needs.json", items)
                return i
    return None


# ---------- What it knows ----------
def rules():
    return _read_json("rules.json", [])


def _save_rules(rs, change):
    _write_json("rules.json", rs)
    _append("rules-history.jsonl", dict(change, at=int(time.time())))


def add_rule(text, by):
    text = " ".join(str(text).split())[:500]
    if not text:
        raise ValueError("empty rule")
    r = {"id": _id(), "text": text, "by": by, "at": int(time.time())}
    with _locked():
        rs = rules()
        if len(rs) >= 100:
            raise ValueError("too many rules")
        rs.append(r)
        _save_rules(rs, {"op": "add", "rule": r, "who": by})
    return r


def update_rule(rule_id, text, by):
    text = " ".join(str(text).split())[:500]
    if not text:
        raise ValueError("empty rule")
    with _locked():
        rs = rules()
        for r in rs:
            if r["id"] == rule_id:
                old = r["text"]
                r.update(text=text, by=by, at=int(time.time()))
                _save_rules(rs, {"op": "edit", "id": rule_id, "old": old, "new": text, "who": by})
                return r
    return None


def delete_rule(rule_id, by):
    with _locked():
        rs = rules()
        keep = [r for r in rs if r["id"] != rule_id]
        if len(keep) == len(rs):
            return False
        gone = next(r for r in rs if r["id"] == rule_id)
        _save_rules(keep, {"op": "delete", "rule": gone, "who": by})
        return True


def rules_text():
    rs = rules()
    return "\n".join(f"- {r['text']}" for r in rs)
