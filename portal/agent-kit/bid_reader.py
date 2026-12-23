"""Steel bid reader: an estimator's first pass on a structural steel bid package.

Plugin for chat_server.py (set AGENT_TOOLS=~/bid_reader.py). It sits on the drawing reader's engine
(drawing_reader.py must be in the same folder): file intake, the export-control screen, storage and the
Claude call are shared. The steel work is here: big plan sheets, member takeoff, weights, scope and questions.

What it does with a package (plans, specs, addenda, the GC's email):
  1. Each plan sheet is read on its own: the whole sheet, four close-ups, and the PDF's own text.
  2. One combine step merges the sheets: which rows count, addenda changes, scope, questions for the GC.
  3. The code does the math, not the model: weight per foot from the section size, tons, missing sheets,
     pieces that are too long or heavy for the shop.
It never prices anything.

Pages (signed-in portal session): the same shapes as the drawing reader's under /x/:
  POST /x/read, GET /x/reads, GET /x/reads/<id>[/image|/xlsx|/csv|/letter], POST /x/reads/<id>/answer,
  POST /x/reads/<id>/row (an estimator's change to a takeoff row), GET+POST /x/shop, GET /x/stats

Command line, for testing without the portal:  python3 bid_reader.py --read FILE [FILE ...]
"""
import base64
import concurrent.futures as cf
import csv
import datetime as dt
import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import drawing_reader as dr  # noqa: E402

STEPS = ["Export-control check", "Sort the package", "Read each sheet", "Build the takeoff and scope", "Bid package ready"]
MINUTES = int(os.environ.get("BID_MINUTES_SAVED", "0"))   # 0 until a real shop has timed it
BIG_SHEET_IN = 20          # a page this long is a plan sheet: read it with close-ups
CLOSEUP_DPI = 125
SPEC_CHARS = 60000

EXAMPLE_SHOP = {
    "example": True,
    "machines": [
        {"name": "Beam line", "model": "", "limits": "Drill and saw, W8 to W36."},
        {"name": "Plate processor", "model": "", "limits": "Plasma and drill, plate to 2 in."},
        {"name": "Angle line", "model": "", "limits": "Up to L6x6x1/2."},
        {"name": "Welding", "model": "", "limits": "FCAW and GMAW, AWS D1.1."},
    ],
    "materials": [
        {"name": "W shapes A992", "range": "Mill order or service center"},
        {"name": "HSS A500 Gr. C", "range": "Service center"},
        {"name": "Plate and angle A36", "range": "Stock"},
    ],
    "outside": [
        {"name": "Hot-dip galvanizing", "vendor": ""},
        {"name": "Joists and deck", "vendor": ""},
        {"name": "Detailing", "vendor": ""},
        {"name": "Connection engineering", "vendor": ""},
        {"name": "Erection", "vendor": ""},
    ],
    "limits": {"piece_ft": 60, "crane_lb": 20000, "ship_width_ft": 8.5, "kettle": "40 x 6 ft", "connection_pct": 8},
    "standards": "AISC certified building fabricator (BU). One coat gray shop primer unless the spec says otherwise.",
}

FIELDS = [("project", "Project"), ("location", "Location"), ("gc", "General contractor"), ("engineer", "Structural engineer"),
          ("bid_due", "Bid due"), ("questions_due", "Questions due"), ("addenda", "Addenda"), ("base_bid", "Base bid"),
          ("alternates", "Alternates"), ("building", "Building"), ("steel", "W shapes"), ("hss", "HSS"),
          ("plate", "Plate and angle"), ("bolts", "Bolts"), ("welding", "Welding"), ("connections", "Connection design"),
          ("finish", "Finish and primer"), ("aess", "Exposed steel (AESS)"), ("joists", "Joists"), ("deck", "Deck"),
          ("certification", "Certification"), ("domestic", "Domestic steel"), ("delivery", "Delivery"),
          ("erection", "Erection"), ("tax", "Tax")]
KEYS = [k for k, _ in FIELDS]
KINDS = ["beam", "girder", "column", "brace", "joist", "angle", "plate", "tube", "lintel", "stair", "other"]

_S, _N, _I = {"type": "string"}, {"type": "number"}, {"type": "integer"}
_obj = dr._obj


def _list(**props):
    return {"type": "array", "items": _obj(**props)}


SHEET_SCHEMA = _obj(
    export_marking_found={"type": "boolean"}, export_marking_text=_S, sheet_no=_S, sheet_title=_S, revision=_S,
    kind={"type": "string", "enum": ["notes", "framing plan", "column plan", "elevation", "schedule", "details", "other"]},
    members=_list(mark=_S, size=_S, kind={"type": "string", "enum": KINDS}, qty=_I, length_ft=_N, level=_S, location=_S,
                  note=_S, box={"type": "array", "items": _I}),
    details=_list(ref=_S, title=_S, work=_S),
    facts=_list(topic=_S, text=_S),
    index=_list(number=_S, title=_S),
    problems={"type": "array", "items": _S})

SHEET_PROMPT = """You are a structural steel estimator doing a takeoff at a fabrication shop. This is one sheet of a bid
package ({src}). The first image is the whole sheet, {w} x {h} px. {closeups}
{text}
Report only what this sheet shows. Never price anything, and never fill a gap with a guess.

members: every piece of steel this sheet lets you count. One row per size + length + level + purpose, with qty = how many.
 - size: the section exactly as labeled, written like W16X26, HSS6X6X3/8, L4X4X1/4, C10X15.3, PL1/2X8, 18K6, 3/4 ROD.
   Use "" when the piece is drawn but has no size. Give each such piece its own row.
 - kind: beam, girder, column and brace are for the building's own frame. Canopies, roof screens, rails and their
   posts are "tube", "angle", "plate" or "other". Rods are "other".
 - A column drawn on a framing plan or elevation with no size next to it: leave it out, the schedule covers it.
 - "TYP", "UNO" and plan notes size the pieces they cover. Joists between labeled joists take the typical size.
 - length_ft: length of one piece in feet, from the grid dimensions (center to center) or the elevation. For
   continuous angle use qty 1 and the total run. -1 if it can't be worked out.
 - qty: count bay by bay along the grids before you answer. location: the grids or bays, e.g. "grids 1-6, C to C+20".
 - level: e.g. "2nd floor", "roof", "columns", "BF-1", "canopy". mark: C1, BF-1, or "".
 - note: camber, stud count per piece, "moment frame", "existing", "by others".
 - box: [x0,y0,x1,y1] in the first image around one example of the label, or [].
details: each connection or fabrication detail: ref like "3/S5.1", title, and work = what the shop has to do
 (plates, bolt size and grade, welds, CJP, grinding, galvanizing).
facts: every note on this sheet that changes the bid, with topic: steel grade, HSS grade, bolts, welding, connection
 design, primer, finish, AESS, deck, joists, studs, certification, inspection, scope, schedule, loads, dimensions, other.
 Quote the note closely in text.
index: rows of a drawing index, if this sheet has one. revision: this sheet's own revision.
problems: a piece with no size, a dimension string that doesn't add up, "TBD", "by others", "per manufacturer",
 a reference to a sheet or detail you can't confirm, or anything you couldn't read.
export_marking_found: true if the sheet carries an ITAR, EAR or other export-control marking; quote it in
 export_marking_text and leave every list empty.
"""

COMBINE_SCHEMA = _obj(
    fields=_list(key={"type": "string", "enum": KEYS}, value=_S, source=_S,
                 status={"type": "string", "enum": ["ok", "ask", "missing"]}),
    skip=_list(id=_S, why=_S),
    edits=_list(id=_S, size=_S, qty=_I, length_ft=_N, why=_S),
    adds=_list(mark=_S, size=_S, kind={"type": "string", "enum": KINDS}, qty=_I, length_ft=_N, level=_S, location=_S,
               note=_S, sheet=_I),
    connections=_list(type=_S, ref=_S, count=_S, work=_S),
    scope=_list(item=_S, status={"type": "string", "enum": ["include", "exclude", "unclear"]}, why=_S),
    conflicts=_list(topic=_S, detail=_S),
    questions=_list(title=_S, detail=_S, suggested=_S),
    shop_check=_list(item=_S, result=_S, status={"type": "string", "enum": ["ok", "warn", "outside"]}))

COMBINE_PROMPT = """You are the chief estimator at a structural steel fabrication shop. A general contractor (GC) sent one bid
package. Below is what was read from each plan sheet, then the text of the specs, addenda and emails. Build one bid
takeoff and scope for the whole package. Never price anything. Weights are added later by the shop's code.

The takeoff starts as every member row below, each with an id. Decide what counts, exactly once per real piece:
 - skip: the ids to leave out because another row already counts the same steel. Count beams and girders from the
   framing plans, columns from the column schedule, braces from the frame elevations. So skip columns listed on a
   plan when a schedule covers them, and skip beams that an elevation repeats from the plans. Also skip rows that
   are "existing" or clearly not steel the shop would supply. Say why in a few words.
 - edits: a row whose size, qty or length must change, above all for an addendum. Use "" or -1 for what stays the
   same. When an addendum changes only some of a row's pieces, lower that row's qty here and put the changed pieces
   in adds.
 - adds: steel that the package requires but no row has. sheet = its sheet number in the list below, 0 if from text.
Leave a piece with no size in the takeoff with size "", and ask about it. Don't assume a size.

fields: {keys}. One row for each key. value: short, in an estimator's words. source: the sheet, spec section, addendum
 or email. An addendum overrides the email and the drawings. status "ask" when the documents disagree, "missing" when
 the bid needs it and nothing gives it. bid_due: date and time only.
 building: stories and square feet. connections: who designs them, from what.
connections: connection types with ref, count (from the takeoff if you can, else "not counted") and the shop work.
scope: what a steel bid has to state: main steel, base plates, anchor rods, joists, deck, studs, stairs, rails,
 lintels, canopy, screens, primer, galvanizing, fireproofing, connection engineering, delivery, erection, testing.
 "unclear" when the documents disagree or don't say.
conflicts: every place where two documents or two sheets disagree. Name both places and both values. Compare sizes on
 plans, schedules, notes and elevations; grades, bolts, finish and AESS between notes, details and specs; deck gauge;
 scope between plan notes and specs; overall dimensions between sheets and against the sum of the bays.
 Leave out anything an addendum already settles.
questions: RFIs to the GC, most costly first. One question each, no repeats. title: 5-12 words ending in "?".
 detail: what the documents say, and where. suggested: the assumption
 to bid on if nobody answers, or "". It goes into the scope letter without the question, so it must make sense alone:
 "Second floor deck is 18 GA.", not "Carry 18 GA."
 Every conflict, missing size, missing reaction and missing sheet that affects the bid gets one.
shop_check: check the package against the shop setup: longest and heaviest pieces, assembly size against shipping width
 and the galvanizing kettle, certifications, weld and bolt requirements, outside work. "ok", "warn" or "outside".

Sheets that could not be read: {failed}
Sheets listed in the drawing index but not in the package (checked by code): {missing}

Shop setup:
{shop}

Sheet reads:
{reads}

Specs, addenda, emails and notes:
{docs}
"""


# ---------- weights: from the section name, in pounds per foot ----------
PIPE = {"3/4": 1.13, "1": 1.68, "1-1/4": 2.27, "1-1/2": 2.72, "2": 3.66, "2-1/2": 5.80, "3": 7.58, "3-1/2": 9.12, "4": 10.8,
        "5": 14.6, "6": 19.0, "8": 28.6, "10": 40.5, "12": 49.6}


def _in(t):
    """A size in inches: 6, 0.375, 3/8, 1-1/2 or 1 1/2."""
    t = t.strip().strip('"')
    m = re.fullmatch(r"(?:(\d+)[\s-]+)?(\d+)/(\d+)", t)
    if m:
        return int(m.group(1) or 0) + int(m.group(2)) / int(m.group(3))
    return float(t)


def clean_size(s):
    s = (s or "").upper().replace("×", "X").replace("″", '"').replace("”", '"')
    s = re.sub(r"\s*X\s*", "X", s.strip())
    return re.sub(r"^(W|C|MC|S|HP|M|WT|HSS|L|2L|PL|PIPE)\s+", r"\1", s).replace('"', "")


def weight_per_ft(size):
    """Pounds per foot, or None when the size isn't one this knows. Steel is 3.4 lb per ft per square inch."""
    s = clean_size(size)
    m = re.fullmatch(r"(?:W|C|MC|S|HP|M|WT)\d+(?:\.\d+)?X(\d+(?:\.\d+)?)", s)
    if m:
        return float(m.group(1))
    try:
        m = re.fullmatch(r"HSS([^X]+)X([^X]+)X([^X]+)", s)
        if m:
            b, h, t = map(_in, m.groups())
            return 3.4 * (2 * t * (b + h) - 6.575 * t * t)      # outside corners at 2t, inside at t
        m = re.fullmatch(r"HSS([^X]+)X([^X]+)", s)
        if m:
            d, t = map(_in, m.groups())
            return 3.4 * 3.14159 * (d - t) * t
        m = re.fullmatch(r"(2?)L([^X]+)X([^X]+)X([^X]+)", s)
        if m:
            a, b, t = map(_in, m.groups()[1:])
            return 3.4 * t * (a + b - t) * (2 if m.group(1) else 1)
        m = re.fullmatch(r"([\d./ -]+?)(?:DIA)? ?(?:ANCHOR ?|HANGER ?|THREADED ?)?ROD", s)
        if m:
            return 2.67 * _in(m.group(1).strip()) ** 2          # solid round bar
        m = re.fullmatch(r"PL([^X]+)X([^X]+)", s)
        if m:
            return 3.4 * _in(m.group(1)) * _in(m.group(2))
    except (ValueError, ZeroDivisionError):
        return None
    m = re.fullmatch(r"(?:PIPE)?([\d/-]+)(?:STD|SCH\.?40)?", s) if "PIPE" in s or "STD" in s or "SCH" in s else None
    return PIPE.get(m.group(1)) if m else None


JOIST = re.compile(r"^\d+(?:\.\d+)?(?:K|KCS|LH|DLH|G|VG|BG)\d*", re.I)


def group_of(row):
    if row["kind"] == "joist" or JOIST.match(clean_size(row["size"])):
        return "buy"
    return "main" if row["kind"] in ("beam", "girder", "column", "brace") else "misc"


def weigh(row):
    row["size"] = clean_size(row["size"])
    row["group"] = group_of(row)
    w = weight_per_ft(row["size"]) if row["size"] and row["group"] != "buy" else None
    ok = w and row["length_ft"] > 0 and row["qty"] > 0
    row["plf"] = round(w, 2) if w else None
    row["lb"] = round(w * row["length_ft"] * row["qty"]) if ok else None
    return row


def totals(rows, shop):
    pct = float((shop.get("limits") or {}).get("connection_pct") or 0)
    live = [r for r in rows if not r.get("off")]
    lb = {g: sum(r["lb"] or 0 for r in live if r["group"] == g) for g in ("main", "misc")}
    by = {}
    for r in live:
        if r["lb"]:
            b = by.setdefault(r["size"], {"size": r["size"], "pieces": 0, "feet": 0, "lb": 0})
            b["pieces"] += r["qty"]
            b["feet"] += r["qty"] * r["length_ft"]
            b["lb"] += r["lb"]
    allow = round((lb["main"] + lb["misc"]) * pct / 100)
    return {"main_lb": lb["main"], "misc_lb": lb["misc"], "allow_pct": pct, "allow_lb": allow,
            "total_lb": lb["main"] + lb["misc"] + allow,
            "pieces": sum(r["qty"] for r in live if r["group"] == "main" and r["qty"] > 0),
            "joists": sum(r["qty"] for r in live if r["group"] == "buy" and r["qty"] > 0),
            "unweighed": sum(1 for r in live if r["group"] != "buy" and not r["lb"]),
            "by_size": sorted(({**b, "feet": round(b["feet"], 1)} for b in by.values()), key=lambda b: -b["lb"])}


# ---------- the package: plan sheets, spec text ----------
SHEET_NO = re.compile(r"^[A-Z]{1,2}-?\d{1,3}(?:\.\d{1,2})?[A-Z]?$")


def _norm_no(n):
    return re.sub(r"[^A-Z0-9.]", "", (n or "").upper())


def page_facts(src, pg):
    """One PDF page: its size in inches, its text, and the sheet number (the tallest word shaped like one)."""
    xml = subprocess.run(["pdftotext", "-q", "-bbox", "-f", str(pg), "-l", str(pg), src, "-"], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
    m = re.search(r'<page width="([\d.]+)" height="([\d.]+)"', xml)
    size = (float(m.group(1)) / 72, float(m.group(2)) / 72) if m else (0, 0)
    best = (0, "")
    for x0, y0, x1, y1, w in re.findall(r'<word xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</word>', xml):
        w = html.unescape(w)
        if SHEET_NO.match(w) and not re.match(r"^(?:W|C|L|M|S|HP|MC)\d+X", w):
            best = max(best, (float(y1) - float(y0), w))
    text = subprocess.run(["pdftotext", "-q", "-layout", "-f", str(pg), "-l", str(pg), src, "-"], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
    text = re.sub(r"[ \t]{3,}", "   ", re.sub(r"\n\s*\n+", "\n", text)).strip()
    return {"size": size, "text": text, "no": best[1] if best[0] >= 14 else ""}   # title-block lettering, not a mention in a sentence


def spec_part(text):
    """From a spec book keep what a steel bid needs: division 5, painting, fireproofing, bidding and alternates."""
    if len(text) <= SPEC_CHARS // 2:
        return text
    parts = re.split(r"(?=^\s*SECTION\s+\d{2}\s?\d{2}\s?\d{2})", text, flags=re.M)
    keep = [p for p in parts if re.match(r"\s*SECTION\s+(?:05|00|01\s?[12]|07\s?8|09\s?9)", p)]
    return "\n".join(keep)[:SPEC_CHARS] or text[:SPEC_CHARS // 2]


class BidPackage(dr.Package):
    def doc(self, name, kind, text):   # specs and addenda run long: keep more than the drawing reader does
        text = (text or "").strip()
        self.texts.append((name, text))
        if not text:
            return self.note(name, "skipped", "Nothing readable inside.")
        self.docs.append({"name": name, "kind": kind, "text": spec_part(text)})
        self.note(name, "text", kind)

    def pdf(self, name, raw):
        if b"/Encrypt" in raw[:4096] or b"/Encrypt" in raw[-4096:]:
            return self.note(name, "skipped", "The PDF is password-protected. Ask for an unlocked copy.")
        src = os.path.join(self.folder, "files", f"{len(self.log):02d}.pdf")
        os.makedirs(os.path.dirname(src), exist_ok=True)
        with open(src, "wb") as f:
            f.write(raw)
        info = subprocess.run(["pdfinfo", src], capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"Pages:\s+(\d+)", info)
        plans, words = [], []
        for pg in range(1, (int(m.group(1)) if m else 1) + 1):
            p = {**page_facts(src, pg), "pg": pg}
            self.texts.append((f"{name} p{pg}", p["text"]))
            # letter-size pages of words are specs, addenda or letters; everything else is a drawing
            small = max(p["size"]) < 15 and p["text"] and not p["no"]
            (words if small and (words or len(p["text"]) > 250) else plans).append(p)
        if words:
            self.doc(name, "document", "\n".join(p["text"] for p in words))
        if not plans:
            return None
        if len(plans) > dr.MAX_SHEETS:      # a full building set: the structural sheets matter most
            steel = [p for p in plans if p["no"].startswith("S")]
            also = [p for p in plans if p not in steel and re.search(r"\bW\d+\s?[xX]\s?\d+|\bHSS", p["text"])]
            left = len(plans) - len(steel) - len(also)
            if steel or also:
                plans = steel + also
                if left:
                    self.note(f"{left} other sheets in {name}", "skipped", "No structural sheet number or steel size on them.")
        took = 0
        for p in plans:
            took += bool(self.plan(src, p, name))
        return self.note(name, "read", f"{took} sheet{'s' if took != 1 else ''}")

    def plan(self, src, p, name):
        from PIL import Image
        if len(self.sheets) >= dr.MAX_SHEETS:
            self.over += 1
            return False
        base = os.path.join(self.folder, "files", "pg")
        big = max(p["size"]) >= BIG_SHEET_IN
        subprocess.run(["pdftoppm", "-r", str(CLOSEUP_DPI if big else 200), "-png", "-f", str(p["pg"]), "-l", str(p["pg"]),
                        "-singlefile", src, base], check=True, capture_output=True, timeout=180)
        Image.MAX_IMAGE_PIXELS = 200_000_000
        with Image.open(base + ".png") as im:
            im.load()
            self.sheet_png(im, f"{name} p{p['pg']}", text=p["text"][:9000])
            sh = self.sheets[-1]
            sh.update(no=p["no"], close=self.closeups(im, len(self.sheets)) if big else [])
        os.remove(base + ".png")
        return True

    def closeups(self, im, n):
        """Four overlapping quarters, so 3/32 in lettering on a big sheet stays readable."""
        from PIL import Image
        out, (w, h) = [], im.size
        for i, (fx, fy) in enumerate(((0, 0), (1, 0), (0, 1), (1, 1))):
            cw, ch = int(w * .54), int(h * .54)
            x, y = (w - cw) * fx, (h - ch) * fy
            t = im.crop((x, y, x + cw, y + ch)).convert("L")
            size = dr.resized_size(*t.size)
            if size != t.size:
                t = t.resize(size, Image.LANCZOS)
            path = os.path.join(self.folder, f"close-{n:02d}-{i}.png")
            t.save(path)
            out.append(path)
        return out


# ---------- reading ----------
def _image(path):
    with open(path, "rb") as f:
        return {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(f.read()).decode()}}


def read_sheet(sh):
    close = sh.get("close") or []
    text = SHEET_PROMPT.format(
        src=sh["src"], w=sh["w"], h=sh["h"],
        closeups="The next four are close-ups of the same sheet: top left, top right, bottom left, bottom right. "
                 "They overlap a little, so don't count a piece twice." if close else "",
        text="Text taken from the PDF, for exact spelling (its layout is rough):\n" + sh["text"] + "\n" if sh["text"] else "")
    return dr._api([_image(sh["png"])] + [_image(p) for p in close] + [{"type": "text", "text": text}], SHEET_SCHEMA, 32000)


def missing_sheets(reads, sheets):
    """Sheets that the drawing index lists but the package doesn't have."""
    have = {_norm_no(r.get("sheet_no")) for r in reads if r} | {_norm_no(s.get("no")) for s in sheets}
    out, seen = [], set()
    for r in reads:
        for x in (r or {}).get("index", []):
            n = _norm_no(x["number"])
            if n and n not in have and n not in seen:
                seen.add(n)
                out.append(f"{x['number']} {x['title']}".strip())
    return out


def combine(reads, sheets, docs, failed, missing, shop):
    slim = []
    for i, r in enumerate(reads):
        if r:
            slim.append({"sheet": i + 1, "from": sheets[i]["src"],
                         **{k: r[k] for k in ("sheet_no", "sheet_title", "revision", "kind", "details", "facts", "problems")},
                         "members": [{"id": f"{i + 1}.{n}", **{k: v for k, v in m.items() if k != "box"}}
                                     for n, m in enumerate(r["members"], 1)]})
    left, parts = SPEC_CHARS, []
    for d in sorted(docs, key=lambda d: "addend" not in (d["name"] + d["text"][:200]).lower()):   # addenda always fit
        parts.append(f"--- {d['name']} ({d['kind']}) ---\n{d['text'][:left]}")
        left -= len(d["text"])
        if left <= 0:
            break
    text = COMBINE_PROMPT.format(keys=", ".join(KEYS), failed="; ".join(failed) or "none", missing="; ".join(missing) or "none",
                                 shop=json.dumps(shop, indent=1), reads=json.dumps(slim, indent=1), docs="\n\n".join(parts) or "(none)")
    return dr._api([{"type": "text", "text": text}], COMBINE_SCHEMA, 40000)


def takeoff(reads, res):
    """The member rows from the sheets, less the repeats, with the addenda changes applied."""
    skip = {x["id"]: x["why"] for x in res.get("skip", [])}
    edits = {x["id"]: x for x in res.get("edits", [])}
    rows = []
    for i, r in enumerate(reads):
        for n, m in enumerate((r or {}).get("members", []), 1):
            rid = f"{i + 1}.{n}"
            row = {**m, "id": rid, "sheet": i + 1, "why": ""}
            if rid in edits:
                e = edits[rid]
                row.update({k: e[k] for k in ("size", "qty", "length_ft") if e[k] not in ("", -1)}, why=e["why"])
            if rid in skip or row["qty"] == 0:
                row.update(off=True, why=skip.get(rid) or row["why"])
            rows.append(weigh(row))
    for n, a in enumerate(res.get("adds", []), 1):
        rows.append(weigh({**a, "id": f"a.{n}", "box": [], "why": "Added from the package"}))
    return rows


def code_checks(rows, tot, missing, failed, over, shop, building):
    out, lim = [], shop.get("limits") or {}
    live = [r for r in rows if not r.get("off")]

    def row(check, finding, status="warn", sheet=0):
        out.append({"check": check, "finding": finding, "status": status, "sheet": sheet})

    for m in missing:
        row("Missing sheet", f"{m} is on the drawing index but isn't in the package.")
    for f in failed:
        row("Unread sheet", f"Couldn't read {f}. Send it again.")
    if over:
        row("Too many sheets", f"{over} sheets were over the {dr.MAX_SHEETS}-sheet limit and weren't read.")
    bare = [r for r in live if not r["size"]]
    for r in bare:
        row("No size", f"{r['qty']} {r['kind']} at {r['location'] or r['level']} has no size. It isn't in the tonnage.", sheet=r["sheet"])
    for r in live:
        if r["size"] and r["group"] != "buy" and not r["lb"]:
            row("Not weighed", f"{r['size']} at {r['location'] or r['level']}: "
                + ("no length on the drawings." if r["plf"] else "the code doesn't know this size.") + " It isn't in the tonnage.", sheet=r["sheet"])
    solid = [r for r in live if r["lb"] and r["group"] == "main"]
    if solid:
        longest = max(solid, key=lambda r: r["length_ft"])
        heavy = max(solid, key=lambda r: r["plf"] * r["length_ft"])
        cap, crane = float(lim.get("piece_ft") or 0), float(lim.get("crane_lb") or 0)
        if cap:
            row("Longest piece", f"{longest['size']}, {longest['length_ft']:g} ft. Shop limit {cap:g} ft.", "ok" if longest["length_ft"] <= cap else "warn", longest["sheet"])
        if crane:
            lb = heavy["plf"] * heavy["length_ft"]
            row("Heaviest piece", f"{heavy['size']}, {lb:,.0f} lb. Crane limit {crane:,.0f} lb.", "ok" if lb <= crane else "warn", heavy["sheet"])
    m = re.search(r"([\d,]{4,})\s*(?:sq|sf|gsf)", building or "", re.I)
    if m and tot["main_lb"]:
        sf = float(m.group(1).replace(",", ""))
        row("Steel per square foot", f"{tot['main_lb'] / sf:.1f} lb per sq ft of main steel over {sf:,.0f} sq ft. Compare it with your past jobs.", "ok")
    return out


def _read_bid(rid):
    rec = dr.get_read(rid)
    folder = dr._path("reads", rid)
    t0, before = time.time(), dict(dr.USAGE)

    def step(i, status="running", **kw):
        rec.update(kw, step=i, status=status)
        dr._put(rec)

    try:
        step(1)
        pkg = BidPackage(folder)
        for f in sorted(os.listdir(os.path.join(folder, "in"))):
            with open(os.path.join(folder, "in", f), "rb") as fh:
                ctx = f.startswith("ctx")
                pkg.add(f.split("_", 2)[2] if ctx else f.split("_", 1)[1], fh.read(), context=ctx)
        shutil.rmtree(os.path.join(folder, "in"), ignore_errors=True)
        hit = pkg.marking()
        if hit:
            return dr._stop(rec, folder, hit)
        if not pkg.sheets:
            raise RuntimeError("No plan sheets in these files. " + " ".join(f"{x['name']}: {x['why']}" for x in pkg.log if x["status"] == "skipped")[:200])
        for n, sh in enumerate(pkg.sheets, 1):
            new = os.path.join(folder, f"s{n:02d}.png")
            os.replace(sh["png"], new)
            sh["png"] = new
        shutil.copy(pkg.sheets[0]["png"], os.path.join(folder, "page.png"))
        sizes, total = [[s["w"], s["h"]] for s in pkg.sheets], len(pkg.sheets)
        step(2, w=sizes[0][0], h=sizes[0][1], pages=total, sizes=sizes, files=pkg.log, sub=f"Reading {total} sheet{'s' if total != 1 else ''}")
        reads, failed, done = [None] * total, [], [0]

        def one(i):
            try:
                reads[i] = read_sheet(pkg.sheets[i])
            except Exception as err:   # one bad sheet shouldn't sink the package
                failed.append(f"sheet {i + 1} ({pkg.sheets[i]['src']}): {str(err)[:80]}")
            with dr.LOCK:
                done[0] += 1
            rec["sub"] = f"Read {done[0]} of {total} sheets"
            dr._put(rec)

        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(one, range(total)))
        for r in reads:
            if r and r["export_marking_found"]:
                return dr._stop(rec, folder, "drawing: " + (r["export_marking_text"] or "export-control marking")[:120])
        if not any(reads):
            raise RuntimeError("No sheet could be read. " + "; ".join(failed)[:200])
        step(3, sub="Merging the sheets, specs and addenda")
        shop = dr.shop("") if os.path.exists(dr._path("shop.json")) else EXAMPLE_SHOP
        missing = missing_sheets(reads, pkg.sheets)
        res = combine(reads, pkg.sheets, pkg.docs, failed, missing, shop)
        labels, got = dict(FIELDS), {}
        for f in res["fields"]:
            got.setdefault(f["key"], {**f, "label": labels[f["key"]], "edited": False})
        rows = takeoff(reads, res)
        tot = totals(rows, shop)
        result = {"fields": [got[k] for k in KEYS if k in got], "takeoff": rows, "totals": tot,
                  "questions": [{**q, "answer": ""} for q in res["questions"]],
                  **{k: res[k] for k in ("connections", "scope", "conflicts", "shop_check")},
                  "checks": code_checks(rows, tot, missing, failed, pkg.over, shop, got.get("building", {}).get("value")),
                  "sheets": [{"sheet": i + 1, "number": (r or {}).get("sheet_no") or pkg.sheets[i].get("no", ""), "title": (r or {}).get("sheet_title", "Not read"),
                              "kind": (r or {}).get("kind", ""), "rev": (r or {}).get("revision", "")} for i, r in enumerate(reads)],
                  "missing": missing, "files": pkg.log, "shop_example": bool(shop.get("example"))}
        used = {k: v - before.get(k, 0) for k, v in dr.USAGE.items()}      # two reads at once would share this count
        step(4, status="done", result=result, usage=used, seconds=round(time.time() - t0), sub="")
    except Exception as err:   # report the failure on the page; the person can try again
        step(rec.get("step", 0), status="failed", error=str(err)[:300])
    finally:
        for n in os.listdir(folder):   # close-ups and source PDFs aren't needed after the read
            if n.startswith("close-") or n == "files":
                p = os.path.join(folder, n)
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
        _report()


# ---------- lists and counts ----------
def _reads():
    root, out = dr._path("reads"), []
    for rid in os.listdir(root) if os.path.isdir(root) else []:
        r = dr.get_read(rid)
        if not r:
            continue
        res = r.get("result") or {}
        f = {x["key"]: x["value"] for x in res.get("fields", [])}
        out.append({"id": r["id"], "at": r["at"], "name": r["name"], "status": r["status"], "project": f.get("project", ""), "gc": f.get("gc", ""),
                    "bid_due": f.get("bid_due", ""), "tons": round((res.get("totals") or {}).get("total_lb", 0) / 2000, 1),
                    "questions": sum(1 for q in res.get("questions", []) if not q.get("answer")), "found": len(res.get("questions", [])),
                    "error": r.get("error", "")})
    return sorted(out, key=lambda r: r["at"], reverse=True)


def stats():
    month = dt.date.today().strftime("%Y-%m")
    rs = [r for r in _reads() if r["at"].startswith(month)]
    done = [r for r in rs if r["status"] == "done"]
    return {"month": month, "read": len(done), "questions": sum(r["found"] for r in done), "tons": round(sum(r["tons"] for r in done), 1),
            "itar": sum(1 for r in rs if r["status"] == "itar")}


def _report():
    """Daily numbers only for the portal. No project names, drawings or takeoffs leave this computer."""
    if not os.environ.get("PORTAL_AGENT_KEY"):
        return
    rs = [r for r in _reads() if r["at"].startswith(dt.date.today().isoformat())]
    done, itar = [r for r in rs if r["status"] == "done"], sum(1 for r in rs if r["status"] == "itar")
    q = sum(r["found"] for r in done)
    try:
        from report_counts import report
        report(done=len(done), caught=q + itar, by_type={"Question for GC": q, "ITAR stopped": itar})
    except (RuntimeError, urllib.error.URLError, TimeoutError, KeyError, ImportError) as err:
        print("bid reader: couldn't report counts:", err, flush=True)


# ---------- exports ----------
GROUP = {"main": "Main steel", "misc": "Miscellaneous", "buy": "Joists (bought)"}


def _vals(rec):
    return {x["key"]: x["value"] for x in rec["result"]["fields"]}


def takeoff_rows(rec):
    return [[GROUP[r["group"]], r["mark"], r["kind"], r["size"] or "NO SIZE", r["qty"], r["length_ft"] if r["length_ft"] > 0 else "", r["plf"] or "",
             r["lb"] if r["lb"] is not None else "", r["level"], r["location"], next((s["number"] for s in rec["result"]["sheets"] if s["sheet"] == r["sheet"]), ""),
             "; ".join(x for x in (r["note"], r["why"]) if x)]
            for g in GROUP for r in rec["result"]["takeoff"] if r["group"] == g and not r.get("off")]


COLS = ["Group", "Mark", "Type", "Size", "Qty", "Length ft", "Lb per ft", "Weight lb", "Level", "Location", "Sheet", "Notes"]


def takeoff_csv(rec):
    out = dr._path("reads", rec["id"], "takeoff.csv")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(COLS)
        w.writerows(takeoff_rows(rec))
    return out


def xlsx(rec):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    res, f, t = rec["result"], _vals(rec), rec["result"]["totals"]
    wb = Workbook()
    ink, warn = PatternFill("solid", fgColor="1A1F36"), PatternFill("solid", fgColor="FFF1DC")

    def table(ws, r, heads, rows, flag=None):
        for i, h in enumerate(heads, 1):
            c = ws.cell(r, i, h)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), ink
        for row in rows:
            r += 1
            for i, v in enumerate(row, 1):
                c = ws.cell(r, i, v)
                c.alignment = Alignment(wrap_text=True, vertical="top")
                if flag and flag(row):
                    c.fill = warn
        return r

    def widths(ws, ws_):
        for i, w in enumerate(ws_):
            ws.column_dimensions[chr(65 + i)].width = w

    ws = wb.active
    ws.title = "Takeoff"
    ws["A1"] = f"Steel takeoff: {f.get('project', rec['name'])}"
    ws["A1"].font = Font(size=14, bold=True)
    ws["A2"] = f"First pass, not priced. Bid due {f.get('bid_due', '')}. Check it against the drawings."
    rows = takeoff_rows(rec)
    last = table(ws, 4, COLS, rows, lambda r: r[3] == "NO SIZE" or (r[7] == "" and r[0] != GROUP["buy"]))
    for r in range(5, last + 1):       # live weights, so an estimator can change a count or length
        if ws.cell(r, 8).value != "":
            ws.cell(r, 8, f"=ROUND(E{r}*F{r}*G{r},0)").number_format = "#,##0"
    for i, (label, formula) in enumerate((("Main steel, lb", f'=SUMIF(A5:A{last},"{GROUP["main"]}",H5:H{last})'), ("Miscellaneous, lb", f'=SUMIF(A5:A{last},"{GROUP["misc"]}",H5:H{last})'),
                                          ("Connection allowance, %", t["allow_pct"]), ("Total, tons", f"=(H{last + 2}+H{last + 3})*(1+H{last + 4}/100)/2000"))):
        ws.cell(last + 2 + i, 7, label).font = Font(bold=True)
        ws.cell(last + 2 + i, 8, formula).number_format = "#,##0.0" if "tons" in label else "#,##0"
    widths(ws, (16, 9, 10, 15, 7, 10, 10, 11, 13, 30, 9, 40))
    ws.freeze_panes = "A5"
    w2 = wb.create_sheet("By size")
    table(w2, 1, ["Size", "Pieces", "Total feet", "Weight lb"], [[b["size"], b["pieces"], b["feet"], b["lb"]] for b in t["by_size"]])
    widths(w2, (18, 10, 12, 12))
    w3 = wb.create_sheet("RFIs")
    table(w3, 1, ["No.", "Question", "What the documents say", "We'll carry", "Answer"],
          [[i, q["title"], q["detail"], q["suggested"], q["answer"]] for i, q in enumerate(res["questions"], 1)])
    widths(w3, (6, 44, 70, 34, 30))
    w4 = wb.create_sheet("Scope")
    r = table(w4, 1, ["Item", "Status", "Why"], [[s["item"], {"include": "Included", "exclude": "Excluded", "unclear": "Ask"}[s["status"]], s["why"]] for s in res["scope"]], lambda r: r[1] == "Ask")
    table(w4, r + 3, ["Conflict", "Detail", ""], [[c["topic"], c["detail"], ""] for c in res["conflicts"]])
    widths(w4, (34, 60, 60))
    w5 = wb.create_sheet("Job info")
    table(w5, 1, ["Item", "Value", "Source", "Status"], [[x["label"], x["value"], x["source"], {"ok": "OK", "ask": "Ask", "missing": "Missing"}[x["status"]]] for x in res["fields"]], lambda r: r[3] != "OK")
    r = table(w5, len(res["fields"]) + 4, ["Connection", "Detail", "Count", "Shop work"], [[c["type"], c["ref"], c["count"], c["work"]] for c in res["connections"]])
    widths(w5, (28, 60, 30, 60))
    out = dr._path("reads", rec["id"], "steel-takeoff.xlsx")
    wb.save(out)
    return out


def letter(rec):
    """A scope letter for the estimator to price and send. Every price is a blank line."""
    res, f, t = rec["result"], _vals(rec), rec["result"]["totals"]
    by = {k: [s["item"] for s in res["scope"] if s["status"] == k] for k in ("include", "exclude", "unclear")}
    carry = [q for q in res["questions"] if (q["answer"] and q["answer"] != "Ask GC") or q["suggested"]]
    lines = [f"Project: {f.get('project', '')}", f"Location: {f.get('location', '')}", f"To: {f.get('gc', '')}", f"Bid due: {f.get('bid_due', '')}",
             f"Addenda received: {f.get('addenda') or 'none'}", "", "We propose to furnish the structural steel for this project as follows.", "",
             "Base bid: " + (f.get("base_bid") or ""), "  $ ____________", ""]
    if f.get("alternates"):
        lines += ["Alternates: " + f["alternates"], "  $ ____________", ""]
    lines += [f"Estimated weight: {t['total_lb'] / 2000:.1f} tons, including {t['allow_pct']:g}% for connections.", ""]
    for head, k in (("Included:", "include"), ("Not included:", "exclude"), ("To be confirmed with you:", "unclear")):
        if by[k]:
            lines += [head] + ["  - " + x for x in by[k]] + [""]
    if carry:
        lines += ["This bid is based on:"] + ["  - " + (q["answer"] if q["answer"] and q["answer"] != "Ask GC" else q["suggested"]) for q in carry] + [""]
    return "\n".join(lines)


# ---------- pages ----------
def handle(method, path, data, person):
    path, _, query = path.partition("?")
    if method == "POST" and path == "/read":
        code, obj = dr.start(data, person, worker=_read_bid)
        return "json", code, obj
    if method == "GET" and path == "/reads":
        return "json", 200, {"reads": _reads()[:200]}
    if method == "GET" and path == "/stats":
        return "json", 200, stats()
    if path == "/shop":
        if method == "POST":
            s = data.get("shop")
            if not isinstance(s, dict):
                return "json", 400, {"error": "bad shop setup"}
            s = {k: s.get(k, EXAMPLE_SHOP[k]) for k in ("machines", "materials", "outside", "limits", "standards")}
            s["example"] = bool(data.get("example", False))
            dr._save(dr._path("shop.json"), s)
        return "json", 200, {"shop": dr._load(dr._path("shop.json"), EXAMPLE_SHOP)}
    m = re.fullmatch(r"/reads/([0-9a-f]{12})(?:/(image|xlsx|csv|letter|answer|row))?", path)
    rec = dr.get_read(m.group(1)) if m else None
    if not rec:
        return "json", 404, {"error": "That bid is gone." if m else "not found"}
    what = m.group(2)
    if what is None:
        return "json", 200, {"read": rec}
    if what == "image":
        sm = re.search(r"(?:^|&)sheet=(\d+)", query)
        png = dr._path("reads", rec["id"], f"s{int(sm.group(1)):02d}.png" if sm else "page.png")
        return ("file", png, "image/png") if os.path.exists(png) else ("json", 404, {"error": "no image"})
    if rec.get("status") != "done":
        return "json", 409, {"error": "The read isn't finished."}
    name = re.sub(r"[^\w.-]+", "-", _vals(rec).get("project") or "steel").strip("-")
    if what == "xlsx":
        return "file", xlsx(rec), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{name}-takeoff.xlsx"
    if what == "csv":
        return "file", takeoff_csv(rec), "text/csv", f"{name}-takeoff.csv"
    if what == "letter":
        return "json", 200, {"text": letter(rec)}
    if method != "POST":
        return "json", 404, {"error": "not found"}
    if what == "answer":
        qs, i = rec["result"]["questions"], data.get("index")
        if not isinstance(i, int) or not 0 <= i < len(qs):
            return "json", 404, {"error": "no such question"}
        qs[i]["answer"] = str(data.get("answer", ""))[:300]
    if what == "row":
        row = next((r for r in rec["result"]["takeoff"] if r["id"] == data.get("id")), None)
        if not row:
            return "json", 404, {"error": "no such row"}
        try:
            row.update(size=str(data.get("size", row["size"]))[:40], qty=max(0, int(data.get("qty", row["qty"]))),
                       length_ft=float(data.get("length_ft", row["length_ft"])))
        except (TypeError, ValueError):
            return "json", 400, {"error": "Quantity and length need to be numbers."}
        row["edited"] = True
        if isinstance(data.get("off"), bool):
            row["off"] = data["off"]
        weigh(row)
        res, shop = rec["result"], dr._load(dr._path("shop.json"), EXAMPLE_SHOP)
        res["totals"] = totals(res["takeoff"], shop)
        failed = [c for c in res["checks"] if c["check"] in ("Unread sheet", "Too many sheets")]
        res["checks"] = failed + code_checks(res["takeoff"], res["totals"], res["missing"], [], 0, shop, _vals(rec).get("building"))
    dr._put(rec)
    return "json", 200, {"read": rec}


# chat_server's plugin contract: no chat tools of its own (the reader works through its pages).
TOOLS = []
BRIEF = "You are the steel bid reader. People use the Read a bid page to upload plans and specs; in chat, answer questions about how it works."


def run(name, args):   # plugin contract (no chat tools)
    return "No tools."


if __name__ == "__main__":
    if sys.argv[1:2] != ["--read"] or len(sys.argv) < 3:
        sys.exit("usage: python3 bid_reader.py --read FILE [FILE ...]")
    sent = [{"name": os.path.basename(p), "data": base64.b64encode(open(p, "rb").read()).decode()} for p in sys.argv[2:]]
    code_, obj_ = dr.start({"files": sent, "commercial": True}, {"e": "command line"}, worker=lambda rid: None)
    if code_ != 200:
        sys.exit(obj_["error"])
    _read_bid(obj_["read"]["id"])
    done_ = dr.get_read(obj_["read"]["id"])
    print(done_["id"], done_["status"], done_.get("seconds", ""), done_.get("usage", ""), done_.get("error", ""))
    if done_["status"] == "done":
        print(json.dumps(done_["result"]["totals"], indent=1))
