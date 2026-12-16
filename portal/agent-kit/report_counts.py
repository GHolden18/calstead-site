"""Send one day's counts from an AI employee to the Calstead client portal.

Only numbers leave the client's machine: how many tasks were done, how many
problems were caught, and how many of each catch type (labels from the agent's
fixed list in the portal). Never names, files, emails or any text from the work.

Setup on the agent's computer (values come from Gabe's admin page):
    PORTAL_URL=https://<project>.supabase.co
    PORTAL_PUBLISHABLE_KEY=sb_publishable_...
    PORTAL_AGENT_KEY=cak_...

Use from Python:
    from report_counts import report
    report(done=41, caught=27, by_type={"missing dimensions": 9})

Or from a shell / cron:
    python3 report_counts.py --done 41 --caught 27 --type "missing dimensions=9"
"""
import argparse
import datetime as dt
import json
import os
import urllib.error
import urllib.request


def report(done, caught=0, by_type=None, day=None, uptime=None, timeout=20):
    url = os.environ["PORTAL_URL"].rstrip("/") + "/rest/v1/rpc/report_counts"
    key = os.environ["PORTAL_PUBLISHABLE_KEY"]
    body = {
        "p_key": os.environ["PORTAL_AGENT_KEY"],
        "p_day": (day or dt.date.today()).isoformat(),
        "p_done": int(done),
        "p_caught": int(caught),
        "p_by_type": {str(k): int(v) for k, v in (by_type or {}).items()},
        "p_uptime": uptime,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"apikey": key, "Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or '""')
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode()).get("message", "")
        except Exception:
            msg = ""
        raise RuntimeError(f"portal refused the report ({e.code}): {msg}") from None


def _main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--done", type=int, required=True)
    ap.add_argument("--caught", type=int, default=0)
    ap.add_argument("--type", action="append", default=[], help='catch type and count, like "finish=2"')
    ap.add_argument("--day", help="YYYY-MM-DD, default today")
    ap.add_argument("--uptime", type=float)
    a = ap.parse_args()
    by_type = {}
    for t in a.type:
        name, _, n = t.rpartition("=")
        by_type[name] = int(n)
    day = dt.date.fromisoformat(a.day) if a.day else None
    print(report(a.done, a.caught, by_type, day, a.uptime))


if __name__ == "__main__":
    _main()
