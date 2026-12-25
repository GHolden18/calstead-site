"""A won order, worked out for the shop: where each step is done, and what steel to buy.

Built for a shop with one building that sends some work out. A company with several plants just lists more places.

Shared by the production planner (planner.py), which drafts it, and the steel buyer (buyer.py), which buys from it.
Everything here is arithmetic on the parts, the machines' limits and the stock sizes. No model calls.

The planner hands a steel list to the buyer as one file in the crew folder on the agents' own computer
(CREW_DIR, default ~/.crew). Nothing in it goes to Calstead's portal.
"""
import datetime as dt
import json
import os
import re

CREW = os.path.expanduser(os.environ.get("CREW_DIR", "~/.crew"))
SAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "crew_sample.json")
LB = 0.2836          # carbon steel, lb per cubic inch
STAINLESS = re.compile(r"\b(30[1-9]L?|316L?|321|409|410|430|stainless|sst)\b", re.I)
ALUMINUM = re.compile(r"\b(aluminum|3003|5052|5083|5086|6061|6063)\b", re.I)
KERF = 0.25          # gap left between parts, inches


def sample():
    with open(SAMPLE, encoding="utf-8") as f:
        return json.load(f)


def density(grade):
    return 0.29 if STAINLESS.search(grade) else 0.098 if ALUMINUM.search(grade) else LB


def bend_tons(part):
    """Tons to air-bend this part's longest bend, over a die opening of 8 times the thickness. An estimate, on the high side.

    The usual shop formula, 575 x thickness squared / die opening, per foot of bend, for 60,000 psi steel. The factor
    is how much harder the grade is to bend: published stainless figures run from 1.25 to 1.5, and we use the top one."""
    t, grade = part.get("thick", 0), part.get("grade", "")
    factor = 1.5 if STAINLESS.search(grade) else 0.75 if ALUMINUM.search(grade) else 1.1 if re.search(r"50\b", grade) else 1.0
    return 575 * t / 8 * factor * part.get("bend", part.get("l", 0)) / 12


def sheets_needed(parts, wide, long):
    """How many wide x long sheets hold these (w, l, count) blanks. Rows of parts, longest first; None if one won't fit."""
    items = sorted(((max(w, l), min(w, l)) for w, l, n in parts for _ in range(n)), reverse=True)
    best = None
    for along, across in ((long, wide), (wide, long)):
        if any(l > along or s > across for l, s in items):
            continue
        sheets = []                                   # each sheet: rows of [height, length used]
        for l, s in items:
            for rows in sheets:
                row = next((r for r in rows if r[0] >= s and r[1] + l <= along), None)
                if row:
                    row[1] += l + KERF
                    break
                if sum(r[0] + KERF for r in rows) + s <= across:
                    rows.append([s, l + KERF])
                    break
            else:
                sheets.append([[s, l + KERF]])
        if best is None or len(sheets) < best:
            best = len(sheets)
    return best


def steel_list(job, stock):
    """What to buy: parts grouped by grade and thickness, on the stock size that wastes the least."""
    groups = {}
    for p in job["parts"]:
        if p.get("thick"):
            groups.setdefault((p["grade"], p["thick"], p["gauge"]), []).append(p)
    out = []
    for (grade, thick, gauge), ps in sorted(groups.items(), key=lambda g: (-sum(p["w"] * p["l"] * p["per"] * g[0][1] for p in g[1]))):
        blanks = [(p["w"], p["l"], p["per"] * job["units"]) for p in ps]
        net = sum(w * l * n for w, l, n in blanks) * thick * density(grade)
        fits = []
        for w, l in stock:
            n = sheets_needed(blanks, w, l)
            if n:
                fits.append((round(n * w * l * thick * density(grade)), n, w, l))
        lb, n, w, l = min(fits) if fits else (0, 0, 0, 0)
        out.append({"id": re.sub(r"[^A-Z0-9]+", "-", f"{gauge} {grade}".upper()).strip("-"), "grade": grade, "gauge": gauge, "thick": thick,
                    "sheets": n, "size": f"{w} x {l} in" if n else "No stock size fits", "lb": lb, "net": round(net),
                    "used": round(100 * net / lb) if lb else 0, "parts": [p["no"] for p in ps]})
    return out


def machine(place, step, part):
    """(the machine here that takes this part, "") or (None, why not). A shop with several brakes lists them; the smallest that fits is picked."""
    ms = place["machines"].get(step)
    if ms is None:
        return None, f"{place['name']} has no {step}"
    ms = sorted(ms, key=lambda m: (m.get("tons", 0), m.get("length", 0))) if isinstance(ms, list) else [ms]
    why = ""
    for m in ms:                                      # the biggest machine is last, so its reason is the one we give
        why = limit(m, step, part)
        if not why:
            return m, ""
    return None, why


def limit(m, step, part):
    bend = part.get("bend", part.get("l", 0))
    if part.get("thick", 0) > m.get("thick", 99):
        return f"{part['gauge']} is over the {step} limit"
    if step == "brake" and bend > m.get("length", 9999):
        return f"{bend / 12:g} ft bend, the brake is {m['length'] / 12:g} ft"
    if step == "brake" and bend_tons(part) > m.get("tons", 99999):
        return f"about {bend_tons(part):.0f} tons to bend, the brake is {m['tons']:g} tons"
    if step == "laser" and (max(part["w"], part["l"]) > m["length"] or min(part["w"], part["l"]) > m["width"]):
        return "too big for the laser"
    return ""


def can(place, step, part):
    """Does this place take the part? Returns "" or the reason it can't."""
    return machine(place, step, part)[1]


def routing(job, places):
    """Each part's steps, and where each one happens.

    A place is our shop, one of our plants, or an outside vendor, in the order we'd rather use them. A part stays
    where it is unless a machine there can't take it, and work comes back from a vendor as soon as we can do it."""
    ours = [p for p in places if p["kind"] != "outside"]
    weld = next((p for p in ours if "weld" in p["machines"]), ours[0])
    out = []
    for p in job["parts"] + ([job["frame"]] if job.get("frame") else []):
        frame = p is job.get("frame")
        steps, here, why = [], weld if frame else None, ""
        for step in p["steps"]:
            tried = ([here] if here and here["kind"] != "outside" else []) + [x for x in places if x is not here] + ([here] if here else [])
            pick = next((x for x in tried if not can(x, step, p)), None)
            home = here or ours[0]
            if pick is not home and home["kind"] != "outside" and not why:
                why = can(home, step, p)
            steps.append({"step": step, "at": pick["name"] if pick else "", "out": bool(pick) and pick["kind"] == "outside"})
            if step == "brake" and p.get("thick"):
                steps[-1]["tons"] = round(bend_tons(p))
                if pick and machine(pick, step, p)[0].get("name"):
                    steps[-1]["on"] = machine(pick, step, p)[0]["name"]
            here = pick or here
        if p["steps"] and not frame:
            steps.append({"step": "weld", "at": weld["name"], "out": False})
        out.append({"no": p["no"], "desc": p["desc"], "qty": p.get("per", 1) * job["units"], "per": 0 if frame else p["per"], "frame": frame,
                    "steps": steps, "why": why[:1].upper() + why[1:], "hold": p.get("hold", "")})
    return out


def draft(job, places, stock):
    """The whole handoff: routing, steel list, and the day steel has to be here."""
    need = dt.date.fromisoformat(job["ship"]) - dt.timedelta(job["shop_days"])
    r = routing(job, places)
    used = [s["step"] for x in r for s in x["steps"]]
    return {"job": {k: job[k] for k in ("no", "name", "customer", "units", "ship", "won")}, "places": [{k: p[k] for k in ("name", "kind")} for p in places],
            "steps": [s for s in ("laser", "brake", "weld", "powder coat") if s in used], "weld": next(s["at"] for x in r for s in x["steps"] if s["step"] == "weld"),
            "routing": r, "steel": steel_list(job, stock), "need": need.isoformat()}


def hand_off(order):
    os.makedirs(CREW, mode=0o700, exist_ok=True)
    path = os.path.join(CREW, "steel-list.json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(order, f, indent=1)
    os.replace(path + ".tmp", path)


def waiting():
    try:
        with open(os.path.join(CREW, "steel-list.json"), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None
