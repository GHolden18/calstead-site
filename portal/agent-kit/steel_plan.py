"""The steel buyer's two-quarter plan: how much steel is coming due, what covers it, and what each supplier agreement has left.

Plain arithmetic, no model and no network. buyer.py keeps the plan and serves it; this file works it out.

  need      the bigger of what's booked and what the shop usually uses (the average of the past quarters typed in),
            unless a person typed their own number for that quarter. Never less than what's booked.
  covered   stock first, then steel already on its way, then what is left on agreements, soonest to end first.
  short     what nothing covers. It runs out part way through the quarter, and the last day to order is that day less the lead time.
It shows what each choice costs. It doesn't predict prices, and it never orders anything.
"""
import datetime as dt
import re
import secrets

D = dt.date.fromisoformat
MAX_STEEL, MAX_DEALS, MAX_LB = 60, 40, 100_000_000
STALE_DAYS, ENDS_SOON, MOVED = 14, 30, 5       # when to say the numbers are old, an agreement is ending, the market moved (percent)


# ---------- quarters ----------
def quarter(d):
    return f"{d.year}Q{(d.month - 1) // 3 + 1}"


def span(q):
    """First and last day of "2027Q1"."""
    y, n = int(q[:4]), int(q[5])
    a = dt.date(y, 3 * n - 2, 1)
    return a, next_start(a) - dt.timedelta(1)


def next_start(a):
    return dt.date(a.year + 1, 1, 1) if a.month == 10 else dt.date(a.year, a.month + 3, 1)


def shift(q, by):
    n = int(q[:4]) * 4 + int(q[5]) - 1 + by
    return f"{n // 4}Q{n % 4 + 1}"


def today(p):
    return D(p["as_of"]) if p.get("as_of") else dt.date.today()


def periods(p):
    """The rest of this quarter, and all of the next."""
    now = today(p)
    q = quarter(now)
    out = []
    for k in (q, shift(q, 1)):
        a, z = span(k)
        start = max(a, now)
        out.append({"q": k, "start": start, "end": z, "days": (z - start).days + 1, "part": ((z - start).days + 1) / ((z - a).days + 1)})
    return out


def past(p):
    q = quarter(today(p))
    return [shift(q, -n) for n in (4, 3, 2, 1)]


# ---------- the plan ----------
def empty():
    return {"sample": False, "as_of": "", "counted": "", "steel": [], "deals": [], "releases": [], "offer": None}


def tidy(x):
    return int(round(x, -2)) if x >= 1000 else int(round(x))


def taken(p, deal, steel):
    """Pounds drawn from one line of an agreement: what was used before it was typed in, and every release since."""
    line = next(x for x in deal["lines"] if x["steel"] == steel)
    return line["used"] + sum(r["lb"] for r in p["releases"] if r["deal"] == deal["id"] and r["steel"] == steel)


def left(p, deal, steel):
    line = next(x for x in deal["lines"] if x["steel"] == steel)
    return max(0, line["lb"] - taken(p, deal, steel))


def coming(p, steel):
    return sum(r["lb"] for r in p["releases"] if r["steel"] == steel and r["status"] != "in")


def usual(p, x):
    """The average of the past quarters that were typed in, or None."""
    v = [x["used"][q] for q in past(p) if x["used"].get(q) is not None]
    return sum(v) / len(v) if v else None


def cover(p):
    """Each steel over both quarters, and how much of each agreement that uses."""
    ps, rows = periods(p), []
    use, byq = {}, {}
    deals = sorted(p["deals"], key=lambda d: (d["end"], d["supplier"]))
    for x in p["steel"]:
        avg, have, road = usual(p, x), x["stock"], coming(p, x["id"])
        room = {d["id"]: left(p, d, x["id"]) for d in deals if any(n["steel"] == x["id"] for n in d["lines"])}
        cells, out_on = [], None
        for t in ps:
            booked, own = x["booked"].get(t["q"]) or 0, x["own"].get(t["q"])
            guess = own if own is not None else tidy(avg * t["part"]) if avg is not None else 0
            need = rest = max(booked, guess)
            stock = min(have, rest)
            have, rest = have - stock, rest - stock
            way = min(road, rest)
            road, rest = road - way, rest - way
            agreed = 0
            for d in deals:
                if d["id"] not in room:
                    continue
                days = (min(t["end"], D(d["end"])) - max(t["start"], D(d["start"]))).days + 1
                got = min(room[d["id"]], rest, round(need * days / t["days"]) if days > 0 else 0)      # one that ends part way covers only its part
                room[d["id"]] -= got
                rest -= got
                agreed += got
                use[d["id"], x["id"]] = use.get((d["id"], x["id"]), 0) + got
                byq[d["id"], t["q"]] = byq.get((d["id"], t["q"]), 0) + got
            if rest and out_on is None:
                out_on = t["start"] + dt.timedelta(int(t["days"] * (need - rest) / need))
            cells.append({"q": t["q"], "need": need, "booked": booked, "expected": need - booked, "own": own is not None, "stock": stock, "coming": way, "agreed": agreed, "short": rest})
        rows.append({**x, "usual": tidy(avg) if avg is not None else None, "coming": coming(p, x["id"]), "quarters": cells, "short": sum(c["short"] for c in cells), "runs_out": out_on,
                     "order_by": out_on - dt.timedelta(7 * x["lead"]) if out_on and x["lead"] else None,
                     "suppliers": [d["supplier"] for d in p["deals"] if d["id"] in room], "from": [{"deal": d["id"], "lb": use[d["id"], x["id"]]} for d in p["deals"] if use.get((d["id"], x["id"]))]})
    return rows, use, byq


def index_change(p, deal, market):
    """How far the market index moved since the month an agreement started. A guide only: it isn't the index in the contract."""
    if p["sample"]:
        return deal.get("index_up")
    pts = dict(((market or {}).get("index") or [{"points": []}])[0]["points"])
    base = pts.get(deal["start"][:7])
    last = max(pts, default="")
    return round(100 * (pts[last] / base - 1), 1) if base and last > deal["start"][:7] else None


def path(p, d, byq):
    """Pounds left on an agreement: agreed on the first day, left today, then at the end of each quarter if the plan holds."""
    now, have = today(p), sum(left(p, d, n["steel"]) for n in d["lines"])
    out = [{"day": min(D(d["start"]), now), "left": sum(n["lb"] for n in d["lines"])}, {"day": now, "left": have}]
    for t in periods(p):
        have -= byq.get((d["id"], t["q"]), 0)
        stop = min(t["end"], D(d["end"]))
        if stop > out[-1]["day"]:
            out.append({"day": stop, "left": have})
    return out


def deals(p, rows, use, byq, market):
    now, end = today(p), periods(p)[-1]["end"]
    name, short, out = {x["id"]: x["name"] for x in p["steel"]}, {x["id"] for x in rows if x["short"]}, []
    for d in p["deals"]:
        lines = []
        for n in d["lines"]:
            lf, u = left(p, d, n["steel"]), use.get((d["id"], n["steel"]), 0)
            spare = lf - u if D(d["end"]) <= end else 0                       # one that runs past the plan still has time
            spare = spare if spare > .05 * n["lb"] else 0
            lines.append({**n, "name": name[n["steel"]], "taken": taken(p, d, n["steel"]), "left": lf, "spare": spare, "spare_cost": round(spare * n["price"]), "short": n["steel"] in short})
        s = "ended" if D(d["end"]) < now else "spare" if any(x["spare"] for x in lines) else "short" if any(x["short"] for x in lines) else "ok"
        out.append({**d, "lines": lines, "lb": sum(x["lb"] for x in lines), "taken": sum(x["taken"] for x in lines), "left": sum(x["left"] for x in lines), "spare": sum(x["spare"] for x in lines),
                    "state": s, "path": path(p, d, byq), "days_left": (D(d["end"]) - now).days, "index_change": index_change(p, d, market)})
    return out


def choice(p, rows):
    """What it costs to lock the short steel at a supplier's offer, or to buy it later at today's price."""
    f = p["offer"]
    if not f:
        return None
    short = {x["id"]: x for x in rows}
    lines = [{**n, "name": short[n["steel"]]["name"], "lb": short[n["steel"]]["short"]} for n in f["lines"] if short.get(n["steel"], {}).get("short")]
    lock, wait = sum(x["lock"] * x["lb"] for x in lines), sum(x["spot"] * x["lb"] for x in lines)
    return {"supplier": f["supplier"], "valid": f["valid"], "gone": bool(f["valid"]) and D(f["valid"]) < today(p), "lines": lines, "lb": sum(x["lb"] for x in lines), "lock": round(lock), "wait": round(wait), "move": round(wait * .05),
            "even": round(100 * (lock / wait - 1), 1) if wait else None}         # how far the market has to move before waiting costs the same


def day(d):
    return f"{D(d) if isinstance(d, str) else d:%b %-d}"


def q_name(q):
    return f"Q{q[5]}"


def todo(p, rows, ds):
    now, out = today(p), []
    for x in sorted((x for x in rows if x["short"]), key=lambda x: x["order_by"] or dt.date.max):
        by = x["order_by"]
        out.append({"tab": "plan", "text": f"{x['name']} is {x['short']:,} lb short and runs out around {day(x['runs_out'])}. "
                    + ("Enter its lead time to see the last day to order." if not by else f"The last day to order was {day(by)}." if by < now else f"Order it by {day(by)}.")})
    for d in ds:
        for n in d["lines"]:
            if n["spare"]:
                out.append({"tab": "deals", "text": f"{d['supplier']}: {n['spare']:,} lb of {n['name']} won't be used by {day(d['end'])}" + (f", and you have to take it. That's ${n['spare_cost']:,}." if d["take"] else ". You don't have to take it.")})
        if 0 <= d["days_left"] <= ENDS_SOON:
            out.append({"tab": "deals", "text": f"{d['supplier']}'s agreement ends {day(d['end'])}."})
        if d["state"] != "ended" and d["index_change"] is not None and abs(d["index_change"]) >= MOVED:
            out.append({"tab": "deals", "text": f"The market index is {'up' if d['index_change'] > 0 else 'down'} {abs(d['index_change']):g}% since {d['supplier']}'s agreement started."})
    for r in p["releases"]:
        if r["status"] != "in" and D(r["by"]) < now:
            out.append({"tab": "deals", "text": f"The {r['lb']:,} lb release from {r['supplier']} was due {day(r['by'])}."})
        elif r["status"] == "approved":
            out.append({"tab": "deals", "text": f"The {r['lb']:,} lb release from {r['supplier']} is approved but not sent."})
    if p["steel"] and p["counted"] and (now - D(p["counted"])).days > STALE_DAYS:
        out.append({"tab": "plan", "text": f"The stock and booked numbers are from {day(p['counted'])}. Update them."})
    miss = shift(quarter(now), -1)
    if any(x["used"] and x["used"].get(miss) is None for x in p["steel"]):
        out.append({"tab": "plan", "text": f"Enter what you used in {q_name(miss)}."})
    return out


def request_text(rows):
    x = [r for r in rows if r["short"]]
    return ("Hi,\n\nWe'd like to agree on price and volume for this steel:\n\n" + "\n".join(f"- {r['name']}: {r['short']:,} lb" + (f", first needed around {day(r['runs_out'])}" if r["runs_out"] else "") for r in x)
            + "\n\nPlease send your price per pound, whether it is fixed or moves with an index, how long it holds, your lead time, and whether we have to take all of it.\n\nThank you") if x else ""


def release_text(p, r):
    steel = next((x["name"] for x in p["steel"] if x["id"] == r["steel"]), r["steel"])
    return (f"Hi {r['supplier']},\n\nPlease release this steel from our agreement" + (f" for job {r['job']}" if r["job"] else "") + f":\n\n- {r.get('text') or steel}, {r['lb']:,} lb at ${r['price']:g}/lb"
            + f"\n\nWe need it at our dock by {day(r['by'])}. Please confirm the delivery date and send certs with the steel.\n\nThank you")


def view(p, market=None):
    rows, use, byq = cover(p)
    ds = deals(p, rows, use, byq, market)
    need, short = sum(c["need"] for x in rows for c in x["quarters"]), sum(x["short"] for x in rows)
    first = min((x["order_by"] for x in rows if x["order_by"]), default=None)
    return {"sample": p["sample"], "as_of": today(p), "counted": p["counted"], "quarters": [{**t, "part": round(t["part"], 3)} for t in periods(p)], "past": past(p), "steel": rows, "deals": ds,
            "releases": [{**r, "message": release_text(p, r), "name": next((x["name"] for x in p["steel"] if x["id"] == r["steel"]), r["steel"]), "late": r["status"] != "in" and D(r["by"]) < today(p)} for r in p["releases"]],
            "need": need, "short": short, "covered": round(100 * (need - short) / need) if need else None, "order_by": first, "choice": choice(p, rows), "offer": p["offer"],
            "request": request_text(rows), "todo": todo(p, rows, ds)}


# ---------- a job takes from stock and agreements first ----------
def norm(s):
    return re.sub(r"[^a-z0-9.]+", "", str(s).lower())


def pull(p, steel, need):
    """For each size on a job: all of it from stock, an agreement or both, or none of it. What's left over needs quotes."""
    by = {norm(x["name"]): x for x in p["steel"]}
    have = {x["id"]: x["stock"] for x in p["steel"]}
    room = {(d["id"], n["steel"]): left(p, d, n["steel"]) for d in p["deals"] for n in d["lines"]}
    out = {}
    for x in steel:
        s = by.get(norm(f"{x['gauge']} {x['grade']}"))
        if not s:
            continue
        n, rest, src = x["sheets"], x["sheets"], []                          # whole pieces only: nobody ships part of a sheet
        weigh = lambda k: round(x["lb"] * (n - rest + k) / n) - round(x["lb"] * (n - rest) / n)      # adds up to the line's own weight
        fits = lambda room_: next((k for k in range(rest, 0, -1) if weigh(k) <= room_), 0)
        if k := fits(have[s["id"]]):
            src.append({"from": "Stock", "pcs": k, "lb": weigh(k), "price": None, "deal": ""})
            rest -= k
        for d in sorted((d for d in p["deals"] if D(d["start"]) <= need <= D(d["end"])), key=lambda d: d["end"]):
            if k := fits(room.get((d["id"], s["id"]), 0)) if rest else 0:
                src.append({"from": d["supplier"], "pcs": k, "lb": weigh(k), "price": next(m["price"] for m in d["lines"] if m["steel"] == s["id"]), "deal": d["id"]})
                rest -= k
        if rest:
            continue
        for g in src:
            if g["deal"]:
                room[g["deal"], s["id"]] -= g["lb"]
            else:
                have[s["id"]] -= g["lb"]
        out[x["id"]] = {"steel": s["id"], "sources": src}
    return out


# ---------- changes, each checked before it is kept ----------
def lb(v, what, least=0):
    try:
        n = float(str("" if v is None else v).replace(",", "").strip() or 0)
    except ValueError:
        n = -1
    if not least <= n <= MAX_LB:
        raise ValueError(f"Enter {what} as pounds.")
    return round(n)


def maybe(v, what):
    return None if v is None or str(v).strip() == "" else lb(v, what)


def price(v, what):
    try:
        n = float(str(v).replace("$", "").strip())
    except ValueError:
        n = 0
    if not .05 <= n <= 20:
        raise ValueError(f"Enter {what} as a price per pound, like 0.66.")
    return round(n, 4)


def date(v, what):
    try:
        d = D(str(v))
    except ValueError:
        d = None
    if not d or not 2000 <= d.year <= 2100:
        raise ValueError(f"Enter {what}.")
    return d.isoformat()


def dicts(v):
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def set_steel(p, rows):
    """The whole list at once: stock, booked jobs, past use and lead time for each steel."""
    now, old, out, seen = [t["q"] for t in periods(p)], {x["id"]: x for x in p["steel"]}, [], set()
    for r in dicts(rows):
        name = str(r.get("name") or "").strip()[:80]
        if not name:
            continue
        if norm(name) in seen:
            raise ValueError(f"{name} is listed twice.")
        seen.add(norm(name))
        was = old.get(str(r.get("id") or "")) or {"id": secrets.token_hex(4), "booked": {}, "used": {}, "own": {}}
        g = lambda k: r.get(k) if isinstance(r.get(k), dict) else {}
        try:
            lead = float(r.get("lead") or 0)
        except (TypeError, ValueError):
            lead = -1
        if not 0 <= lead <= 60:
            raise ValueError(f"{name}: enter the lead time in weeks, up to 60.")
        used = {**was["used"], **{q: maybe(g("used").get(q), f"what you used of {name}") for q in past(p) if q in g("used")}}
        out.append({"id": was["id"], "name": name, "stock": lb(r.get("stock"), f"the stock of {name}"), "lead": lead,
                    "booked": {q: lb(g("booked").get(q, was["booked"].get(q)), f"what's booked for {name}") for q in now},
                    "used": {q: v for q, v in used.items() if v is not None},
                    "own": {q: v for q in now if (v := maybe(g("own").get(q, was["own"].get(q)), f"your number for {name}")) is not None}})
    if len(out) > MAX_STEEL:
        raise ValueError(f"Up to {MAX_STEEL} kinds of steel.")
    kept = {x["id"] for x in out}
    for i, x in old.items():
        if i not in kept and any(n["steel"] == i for d in p["deals"] for n in d["lines"]):
            raise ValueError(f"{x['name']} is on an agreement. Remove it there first.")
    p["steel"], p["counted"] = out, today(p).isoformat()
    p["releases"] = [r for r in p["releases"] if r["steel"] in kept]
    if p["offer"]:
        p["offer"]["lines"] = [n for n in p["offer"]["lines"] if n["steel"] in kept]


def set_deal(p, r):
    who = str(r.get("supplier") or "").strip()[:80]
    if not who:
        raise ValueError("Enter the supplier.")
    if r.get("kind") not in ("fixed", "index"):
        raise ValueError("Say whether the price is fixed or moves with an index.")
    if not isinstance(r.get("take"), bool):
        raise ValueError("Say whether you have to take all of it.")
    a, z = date(r.get("start"), "the day it starts"), date(r.get("end"), "the day it ends")
    if z < a:
        raise ValueError("It ends before it starts.")
    was, lines = next((d for d in p["deals"] if d["id"] == r.get("id")), None), []
    names = {x["id"]: x["name"] for x in p["steel"]}
    for n in dicts(r.get("lines")):
        if n.get("steel") not in names or n["steel"] in {x["steel"] for x in lines}:
            raise ValueError("Pick each steel once, from your steel list.")
        nm = names[n["steel"]]
        x = {"steel": n["steel"], "lb": lb(n.get("lb"), f"the pounds of {nm}", 1), "used": lb(n.get("used"), f"what you've used of {nm}"), "price": price(n.get("price"), f"the price of {nm}")}
        if x["used"] > x["lb"]:
            raise ValueError(f"{nm}: more is used than agreed.")
        lines.append(x)
    if not lines:
        raise ValueError("Add at least one steel.")
    new = {"id": was["id"] if was else secrets.token_hex(4), "supplier": who, "kind": r["kind"], "take": r["take"], "start": a, "end": z, "lines": lines}
    if was:
        if any(x["deal"] == was["id"] and x["steel"] not in {n["steel"] for n in lines} for x in p["releases"]):
            raise ValueError("Steel was already released from this agreement, so it has to stay on it.")
        if was.get("index_up") is not None:
            new["index_up"] = was["index_up"]
        p["deals"][p["deals"].index(was)] = new
        if any(taken(p, new, n["steel"]) > n["lb"] for n in lines):
            p["deals"][p["deals"].index(new)] = was
            raise ValueError("More was already released than that.")
    else:
        if len(p["deals"]) >= MAX_DEALS:
            raise ValueError(f"Up to {MAX_DEALS} agreements.")
        p["deals"].append(new)


def find(xs, i, what):
    x = next((x for x in xs if x["id"] == i), None)
    if not x:
        raise ValueError(f"That {what} isn't there any more.")
    return x


def drop_deal(p, i):
    d = find(p["deals"], i, "agreement")
    if any(r["deal"] == i and r["status"] != "in" for r in p["releases"]):
        raise ValueError("Steel from this agreement is still on its way.")
    p["deals"].remove(d)


def release(p, deal, steel, pounds, by, person, job="", text=""):
    d = find(p["deals"], deal, "agreement")
    n = next((n for n in d["lines"] if n["steel"] == steel), None)
    if not n:
        raise ValueError("That steel isn't on this agreement.")
    w, by = lb(pounds, "how much to release", 1), date(by, "the day you need it")
    if w > left(p, d, steel):
        raise ValueError(f"Only {left(p, d, steel):,} lb is left on that agreement.")
    if D(by) < today(p):
        raise ValueError("That day has passed.")
    if not D(d["start"]) <= D(by) <= D(d["end"]):
        raise ValueError(f"That agreement runs {day(d['start'])} to {day(d['end'])}.")
    r = {"id": secrets.token_hex(4), "deal": d["id"], "supplier": d["supplier"], "steel": steel, "lb": w, "by": by, "price": n["price"], "job": job, "text": text, "status": "approved", "by_whom": person}
    p["releases"].append(r)
    return r["id"]


def step(p, i, to):
    """approved -> sent -> in. Undo only before it is sent. Steel that arrives goes into stock."""
    r = find(p["releases"], i, "release")
    if to == "undo" and r["status"] == "approved":
        p["releases"].remove(r)
    elif to == "sent" and r["status"] == "approved":
        r["status"] = "sent"
    elif to == "in" and r["status"] == "sent":
        r["status"] = "in"
        find(p["steel"], r["steel"], "steel")["stock"] += r["lb"]
    else:
        raise ValueError("That release has already moved on.")


def set_offer(p, r):
    if r.get("clear"):
        p["offer"] = None
        return
    names, lines = {x["id"]: x["name"] for x in p["steel"]}, []
    who = str(r.get("supplier") or "").strip()[:80]
    if not who:
        raise ValueError("Enter who made the offer.")
    for n in dicts(r.get("lines")):
        if n.get("steel") in names and str(n.get("lock") or "").strip():
            nm = names[n["steel"]]
            lines.append({"steel": n["steel"], "lock": price(n["lock"], f"the offer for {nm}"), "spot": price(n.get("spot"), f"today's price for {nm}")})
    if not lines:
        raise ValueError("Enter at least one price they offered.")
    p["offer"] = {"supplier": who, "valid": date(r["valid"], "the day the offer ends") if r.get("valid") else "", "lines": lines}


def sample():
    """Made-up steel, suppliers, prices and tonnage, on the same day the sample job buys its steel."""
    past_q = ["2026Q1", "2026Q2", "2026Q3", "2026Q4"]
    st = lambda i, name, stock, lead, booked, used: {"id": i, "name": name, "stock": stock, "lead": lead, "booked": dict(zip(("2027Q1", "2027Q2"), booked)), "used": dict(zip(past_q, used)), "own": {}}
    ln = lambda steel, w, used, pr: {"steel": steel, "lb": w, "used": used, "price": pr}
    dl = lambda i, who, kind, take, up, lines: {"id": i, "supplier": who, "kind": kind, "take": take, "start": "2027-01-01", "end": "2027-06-30", "lines": lines, "index_up": up}
    return {**empty(), "sample": True, "as_of": "2027-01-26", "counted": "2027-01-26",
            "steel": [st("quarter", "1/4 in A572 GR 50", 6000, 10, (62000, 30000), (71000, 78000, 74000, 77000)),
                      st("tenga", "10 ga A1011 SS GR 50", 2000, 8, (20000, 10000), (27000, 30000, 26000, 29000)),
                      st("half", "1/2 in A36", 1000, 10, (15000, 8000), (19000, 22000, 18000, 21000)),
                      st("three8", "3/8 in A36", 2000, 8, (6000, 3000), (10000, 8000, 9000, 9000)),
                      st("three4", "3/4 in A36", 6000, 8, (5000, 2000), (6000, 8000, 7000, 7000))],
            "deals": [dl("harrow", "Harrow Steel Supply", "fixed", True, 6.0, [ln("quarter", 125000, 25000, .66), ln("half", 35000, 10000, .64)]),
                      dl("tallgrass", "Tallgrass Steel", "index", False, None, [ln("tenga", 58000, 10000, .68)]),
                      dl("bluestem", "Bluestem Plate", "fixed", True, None, [ln("three8", 26000, 2000, .72)])],
            "offer": {"supplier": "Harrow Steel Supply", "valid": "2027-02-05", "lines": [{"steel": "quarter", "lock": .69, "spot": .73}, {"steel": "half", "lock": .67, "spot": .71}]}}
