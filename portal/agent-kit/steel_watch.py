"""The steel buyer's daily price check: free, public sources that allow automated use, plus the shop's own quote history.

  - Bureau of Labor Statistics: producer price indexes for steel. Monthly, and an index, not a price per pound.
    API v1 needs no key and allows 25 requests a day for each network address; one request a day covers every series.
    A computer that shares its address with others can find that used up, so BLS_KEY (free from BLS) switches to API v2.
  - Federal Register: new steel tariff notices. No key.
  - Every quote a person accepts is kept here, so each supplier's price per pound builds into a trend.

No source found so far gives US steel prices per pound every day for free with permission to copy them. CME's terms ban
automated and commercial use, so steel futures are left out on purpose. Nothing about the shop is sent to either source.

BLS asks for this line wherever its data is shown: see BLS_NOTE.
"""
import datetime as dt
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

BLS = "https://api.bls.gov/publicAPI/{}/timeseries/data/"
FR = "https://www.federalregister.gov/api/v1/documents.json"
BLS_NOTE = "BLS.gov cannot vouch for the data or analyses derived from these data after the data have been retrieved from BLS.gov."
SERIES = {"WPU1017": "All steel mill products", "WPU101704": "Plate, bar and structural shapes", "WPU10170710": "Cold rolled sheet"}
NEWS_DAYS = 365
MAX_LOG = 5000


def _get(url, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "User-Agent": "steel-price-check/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read(5_000_000))


def index(raw):
    """BLS's answer as [{id, name, points: [[YYYY-MM, value]], ...}], oldest first."""
    if raw.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError("BLS: " + " ".join(raw.get("message") or ["no answer"])[:200])
    out = []
    for s in raw["Results"]["series"]:
        pts = []
        for x in s["data"]:
            try:                                          # M13 is the year's average, and "-" is a month BLS never published
                if re.fullmatch(r"M(0[1-9]|1[0-2])", x["period"]):
                    pts.append([f"{x['year']}-{x['period'][1:]}", float(x["value"])])
            except ValueError:
                pass
        if not pts:
            continue
        pts.sort()
        by, (m, v) = dict(pts), pts[-1]
        y, n = int(m[:4]), int(m[5:])
        change = lambda k: round(100 * (v / by[k] - 1), 1) if by.get(k) else None
        out.append({"id": s["seriesID"], "name": SERIES.get(s["seriesID"], s["seriesID"]), "points": pts, "month": m, "value": v,
                    "month_change": change(f"{y}-{n - 1:02d}" if n > 1 else f"{y - 1}-12"), "year_change": change(f"{y - 1}-{n:02d}")})
    if not out:
        raise ValueError("BLS sent no steel numbers.")
    return sorted(out, key=lambda s: list(SERIES).index(s["id"]) if s["id"] in SERIES else 99)


def notices(raw):
    out = []
    for d in raw.get("results") or []:
        url = str(d.get("html_url") or "")
        title = d.get("title") or ""          # tariff changes, not every antidumping case or foreign-trade zone that mentions steel
        if re.search(r"\bsteel\b", title, re.I) and not title.startswith("Agency Information Collection") and re.search(r"tariff|duties|section 232|adjusting imports", title, re.I) and url.startswith("https://www.federalregister.gov/"):
            out.append({"title": title[:300], "date": d["publication_date"], "url": url, "kind": d.get("type") or ""})
    return out[:6]


def check(old, today=None):
    """One day's check. A source that fails keeps its last good answer and says so."""
    today = today or dt.date.today()
    new = {"index": [], "news": [], **(old or {}), "tried": dt.datetime.now().isoformat(timespec="seconds"), "problems": []}
    q = urllib.parse.urlencode([("conditions[term]", 'steel "section 232"'), ("conditions[publication_date][gte]", (today - dt.timedelta(NEWS_DAYS)).isoformat()),
                                ("order", "newest"), ("per_page", "200"), *(("conditions[type][]", t) for t in ("RULE", "NOTICE", "PRESDOCU")),
                                *(("fields[]", f) for f in ("title", "publication_date", "html_url", "type"))])
    for key, what, go in (("index", "the government price index", index_now),
                          ("news", "tariff notices", lambda: notices(_get(FR + "?" + q)))):
        try:
            new[key] = go()
            new[key + "_at"] = today.isoformat()
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
            print(f"steel watch: {key} failed:", str(err)[:200], flush=True)
            new["problems"].append(f"Couldn't get {what} today." + (f" Showing what we had on {new[key + '_at']}." if new.get(key + "_at") else ""))
    return new


def index_now():
    key = os.environ.get("BLS_KEY", "")
    return index(_get(BLS.format("v2" if key else "v1"), {"seriesid": list(SERIES), **({"registrationkey": key} if key else {})}))


# ---------- the shop's own quotes over time ----------
def add_quote(log, day, q, steel):
    """Keep one supplier's prices. The same supplier, steel and day is replaced, not doubled."""
    names = {x["id"]: f"{x['gauge']} {x['grade']}".strip() for x in steel}
    fresh = [{"day": day, "supplier": q["supplier"], "id": i, "name": names.get(i, i), "price": p} for i, p in q["prices"].items()]
    keys = {(x["day"], x["supplier"], x["id"]) for x in fresh}
    return ([x for x in log if (x["day"], x["supplier"], x["id"]) not in keys] + fresh)[-MAX_LOG:]


def trends(log, steel, today):
    """For each steel on this job: every supplier's price on each day it was quoted, oldest first."""
    out = []
    for x in steel:
        by = {}
        for r in sorted((r for r in log if r["id"] == x["id"] and r["day"] <= today), key=lambda r: r["day"]):
            by.setdefault(r["supplier"], []).append([r["day"], r["price"]])
        out.append({"id": x["id"], "name": f"{x['gauge']} {x['grade']}".strip(), "suppliers": [{"supplier": s, "points": by[s]} for s in sorted(by)]})
    return out
