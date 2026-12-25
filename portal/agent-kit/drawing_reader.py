"""Drawing reader: an AI estimator's first read of a sheet metal drawing.

Plugin for chat_server.py (set AGENT_TOOLS=~/drawing_reader.py). Runs on the
client's own agent computer. Drawings, quote sheets and shop setup are kept
here in AGENT_DATA_DIR/reader/ and never sent to Calstead. Calstead's portal
only gets daily counts: drawings read, questions found, ITAR files stopped.

Pages (all need a signed-in portal session, see chat_server.py):
  POST /x/read                {files: [{name, type, data (base64)}], commercial: true}   start a read
                              (the older {name, type, data} shape still works)
  GET  /x/reads               recent reads (newest first)
  GET  /x/reads/<id>          one read: status, steps, result
  GET  /x/reads/<id>/image    the drawing as the PNG Claude read (boxes are in its pixels); ?sheet=N for sheet N
  GET  /x/reads/<id>/xlsx     the quote sheet as an Excel file
  GET  /x/reads/<id>/csv      parts and routing as an ERP import CSV
  POST /x/reads/<id>/field    {key, value}   an estimator's correction
  POST /x/reads/<id>/answer   {id, answer, values, assumed}   answer to an open question; "" opens it again
  POST /x/reads/<id>/route    {route}   the estimator's own route
  GET  /x/shop, POST /x/shop  the shop setup the reader checks drawings against
  GET  /x/stats               this month's counts

Export-control rule: a file whose name or text layer carries an ITAR or EAR
marking is stopped before any AI sees it, and is deleted. Image files have no
text layer, so the person must confirm the drawing is commercial work, and the
reader still stops and deletes the result if it finds a marking while reading.

A request can be a whole RFQ package: multi-sheet PDFs, images, multi-page TIFFs, DXF flat patterns
(drawn and measured here), STEP / IGES headers, Excel, CSV, Word, saved emails (.eml) with their
attachments, and zip files. Each sheet is read on its own, then one combine step builds the quote sheet,
a sheet index and a parts list. Two checks run in code, apart from the model: every made part on a
parts list needs a detail sheet, and missing annual usage is always the first question.
Files it can't read (DWG, native CAD, meshes, .msg, 7z/rar, links) are listed with what to ask for.

Answers: every question, package mismatch and blank line can be answered on the page. Each answer updates the
quote sheet, parts, route and checks in plain code (settle), with no AI call. With nothing left open the sheet is final.

Settings (environment): ANTHROPIC_API_KEY, READER_MODEL (default claude-opus-5-6),
READER_EFFORT (how much the model thinks: low, medium or high; default high),
AGENT_DATA_DIR, and the portal settings used by report_counts.
Needs pdftoppm (poppler-utils) for PDFs and Pillow; openpyxl for Excel export.
"""
import base64
import concurrent.futures as cf
import datetime as dt
import email
import email.policy
import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
import zipfile
import zlib

DIR = os.path.join(os.path.expanduser(os.environ.get("AGENT_DATA_DIR", "~/.agent-chat")), "reader")
LOCK = threading.Lock()
MAX_BYTES = 50_000_000          # one file
MAX_TOTAL = 52_000_000          # one request (chat_server takes 70 MB of base64)
MAX_SHEETS = 24
MAX_FILES = 60
DOC_CHARS, ALL_DOC_CHARS = 12000, 40000
MINUTES = int(os.environ.get("READER_MINUTES_SAVED", "23"))   # estimator time one first read saves
STEPS = ["Export-control check", "Prepare the drawing", "Read the drawing", "Check against your shop", "Quote sheet ready"]
MARKINGS = re.compile(r"\bITAR\b|\bEAR\s*99\b|\bEAR[- ]controlled\b|export[- ]controlled|22\s*CFR\s*12[0-9]|15\s*CFR\s*7[3-9][0-9]"
                      r"|International Traffic in Arms|Export Administration Regulations|ECCN\s*[0-9][A-E][0-9]", re.I)
MARKINGS_CASE = re.compile(r"\bUSML\b|\bNOFORN\b|\bCUI\b|Controlled Unclassified|Distribution Statement [B-F]\b|\bECCN\b")


def find_marking(text):
    m = MARKINGS.search(text or "") or MARKINGS_CASE.search(text or "")
    return m.group(0) if m else ""

EXAMPLE_SHOP = {
    "example": True,
    "machines": [
        {"name": "Fiber laser", "model": "", "limits": "Up to 0.25 in aluminum, 0.5 in steel. 5 x 10 ft bed."},
        {"name": "Turret punch", "model": "", "limits": "Form tools: offsets, dimples. 0.125 in max."},
        {"name": "Press brake", "model": "", "limits": "Up to 10 ft, 135 ton."},
        {"name": "PEM insertion press", "model": "", "limits": "Studs, nuts, standoffs."},
        {"name": "Deburr", "model": "", "limits": "Up to 0.5 in."},
    ],
    "materials": [
        {"name": "AL 5052-H32", "range": "0.040 - 0.190 in"},
        {"name": "CRS A1008 / A1011", "range": "20 ga - 10 ga"},
        {"name": "304 SS #4", "range": "22 ga - 11 ga"},
        {"name": "Galvanneal", "range": "20 ga - 12 ga"},
    ],
    "outside": [
        {"name": "Powder coat", "vendor": ""},
        {"name": "Zinc plate", "vendor": ""},
        {"name": "Anodize", "vendor": ""},
    ],
    "standards": "Standard inside bend radius 0.06 in unless the drawing says otherwise. Break all sharp edges.",
}

# "View as" profiles: a demo of the reader set up for one prospect, with that shop's own public capabilities.
# Reads, history, stats and the shop setup are kept apart per profile. "" is Calstead's own reader.
WYOMING_SHOP = {
    "example": False,
    "source": "Wyoming Machine's public website (wyomingmachine.com), Dec 2026. Confirm with their estimators.",
    "machines": [
        {"name": "Fiber laser", "model": "Amada Ventis 3015 AJe",
         "limits": "Sheet, plate and coil up to 60 x 120 in. Tolerance +/-.005. Marks parts while cutting."},
        {"name": "CO2 lasers", "model": "Amada (various wattages)", "limits": "Up to 60 x 120 in. Tolerance +/-.005."},
        {"name": "CNC turret punch", "model": "",
         "limits": "Auto-index stations. Countersink, extrusion, emboss, card guide and cluster (perforation) tools. +/-.005."},
        {"name": "Press brakes", "model": "CNC electric and hydraulic",
         "limits": "Up to 250 tons, 6-axis back gauge. +/-.010 linear, +/-0.5 deg angular."},
        {"name": "Roll forming", "model": "", "limits": "In-house."},
        {"name": "Welding", "model": "MIG, TIG, spot, stud; DNE-HW-60 laser welder",
         "limits": "Weldments up to 500 lb. AWS certified weld inspection (CWI)."},
        {"name": "Hardware insertion", "model": "", "limits": "PEM-style studs, nuts and standoffs."},
        {"name": "Inspection", "model": "Virtek Laser QC", "limits": "2D parts to +/-.002. GD&T."},
        {"name": "Machining and grinding", "model": "", "limits": "Secondary operations, in-house tooling and fixtures."},
    ],
    "materials": [
        {"name": "Mild steel (CRS / HRPO)", "range": "Sheet and plate"},
        {"name": "Stainless steel", "range": "Sheet and plate"},
        {"name": "Aluminum", "range": "Sheet and plate"},
        {"name": "Galvanized and galvanneal", "range": "Sheet"},
        {"name": "Copper, brass, beryllium copper", "range": "Sheet"},
        {"name": "Titanium", "range": "Sheet"},
        {"name": "Spring steel, tread plate, perforated and expanded metal", "range": "As stocked"},
    ],
    "outside": [
        {"name": "Powder coat / paint", "vendor": ""},
        {"name": "Plating (zinc, etc.)", "vendor": ""},
        {"name": "Anodize", "vendor": ""},
    ],
    "standards": "ISO 9001:2015. Laser and punch +/-.005, forming +/-.010 and +/-0.5 deg. Typical lead time 3 to 4 weeks. "
                 "Commercial work only in this reader: never ITAR or export-controlled drawings.",
}
PROFILES = {"wyoming": {"name": "Wyoming Machine", "shop": WYOMING_SHOP}}
_CUR = threading.local()   # the profile of the read running on this thread


def _profile(v):
    v = str(v or "").strip().lower()
    return v if v in PROFILES else ""


FIELDS = [("part_no", "Part no."), ("revision", "Revision"), ("description", "Description"), ("customer", "Customer"),
          ("material", "Material"), ("thickness", "Thickness"), ("flat_size", "Flat blank"), ("bends", "Bends"),
          ("bend_radius", "Bend radius"), ("holes", "Holes"), ("forms", "Forms / louvers"), ("hardware", "Hardware"),
          ("welds", "Welds"), ("finish", "Finish"), ("cosmetic", "Cosmetic surfaces"), ("tolerances", "Tolerances"),
          ("quantity", "Quantity"), ("release_qty", "Release qty"), ("annual_qty", "Annual usage"),
          ("due_date", "Quote due")]

# Numbers the reader measures off the drawing so the code can do the sheet metal math itself.
# -1 means "not shown". All lengths in inches (convert mm / 25.4).
_N = {"type": "number"}
_S = {"type": "string"}
def _obj(**props):
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}
# Kept small on purpose: one generic item list. A schema with a nested object per feature kind
# compiles to a grammar the API refuses as too large ("compiled grammar is too large").
FEATURES = _obj(
    units=_S, material_family={"type": "string", "enum": ["steel", "stainless", "aluminum", "other", "unknown"]},
    thickness_in=_N, bend_radius_in=_N,
    items={"type": "array", "items": _obj(
        kind={"type": "string", "enum": ["hole", "countersink", "form", "hem", "hardware", "flat", "tolerance"]},
        label=_S, text=_S, flag={"type": "boolean"}, nums={"type": "array", "items": _N})},
)
_FEAT_LISTS = {"hole": "holes", "countersink": "countersinks", "form": "forms", "hem": "hems",
               "hardware": "hardware", "flat": "flat_checks", "tolerance": "tolerances"}


def _unpack_features(f):
    """The compact item list back to the per-kind lists design_checks reads."""
    if not f or "items" not in f:
        return f
    out = {k: v for k, v in f.items() if k != "items"}
    for k in _FEAT_LISTS.values():
        out[k] = []
    for it in f.get("items") or []:
        n = list(it.get("nums") or []) + [-1, -1, -1]
        kind, label, text = it.get("kind"), it.get("label", ""), it.get("text", "")
        if kind == "hole":
            row = {"label": label, "dia_in": n[0], "to_bend_in": n[1], "to_edge_in": n[2]}
        elif kind == "countersink":
            row = {"label": label, "hole_dia_in": n[0], "head_dia_in": n[1], "angle_deg": n[2]}
        elif kind == "form":
            row = {"label": label, "kind": text, "to_bend_in": n[0]}
        elif kind == "hem":
            row = {"label": label, "kind": text if text in ("closed", "open", "teardrop") else "open",
                   "gap_in": n[0], "length_in": n[1]}
        elif kind == "hardware":
            part, _, thread = text.partition("|")
            row = {"label": label, "part": part.strip(), "thread": thread.strip(), "metric": bool(it.get("flag"))}
        elif kind == "flat":
            given = list(it.get("nums") or [])
            row = {"label": label, "flat_in": given[0] if given else -1,
                   "outside_flanges_in": given[1:-1] if len(given) > 2 else given[1:],
                   "angle_deg": given[-1] if len(given) > 2 else 90}
        elif kind == "tolerance":
            row = {"label": label, "tol_in": n[0], "across_bend": bool(it.get("flag"))}
        else:
            continue
        out[_FEAT_LISTS[kind]].append(row)
    return out


SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["export_marking_found", "export_marking_text", "fields", "questions", "route", "shop_check", "unreadable"],
    "properties": {
        "export_marking_found": {"type": "boolean"},
        "export_marking_text": {"type": "string"},
        "fields": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["key", "value", "source", "status", "box"],
            "properties": {
                "key": {"type": "string", "enum": [k for k, _ in FIELDS]},
                "value": {"type": "string"},
                "source": {"type": "string"},
                "status": {"type": "string", "enum": ["ok", "ask", "missing"]},
                "box": {"type": "array", "items": {"type": "integer"}},
            }}},
        "questions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["key", "title", "detail", "suggested"],
            "properties": {"key": {"type": "string"}, "title": {"type": "string"}, "detail": {"type": "string"},
                           "suggested": {"type": "string"}}}},
        "route": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["operation", "work_center"],
            "properties": {"operation": {"type": "string"}, "work_center": {"type": "string"}}}},
        "shop_check": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["item", "result", "status"],
            "properties": {"item": {"type": "string"}, "result": {"type": "string"},
                           "status": {"type": "string", "enum": ["ok", "warn", "outside"]}}}},
        "unreadable": {"type": "array", "items": {"type": "string"}},
        "features": FEATURES,
    },
}
SCHEMA["required"] = SCHEMA["required"] + ["features"]

PROMPT = """You are the first-read estimator at a sheet metal fabrication shop. Read this customer drawing
the way an experienced estimator would before quoting. Never price anything.

Report each of these fields once, using exactly these keys: {keys}.
- value: short, shop-style, e.g. "AL 5052-H32", "0.090 in", "18.62 x 12.40 in", "2 x 90 deg up, 1.50 flange".
  Use "" when the drawing does not show it.
  cosmetic: surfaces called out as cosmetic / class A / "no tool marks" / "no visible weld", and where.
  quantity: every quantity the drawing gives, as written. release_qty: per-release or per-order quantity.
  annual_qty: annual or yearly usage (EAU) only if stated. due_date: the quote due date if stated.
- source: where on the drawing it came from, e.g. "Note 1", "Title block", "Flat pattern", "Formed view".
- status: "ok" when the drawing states it clearly; "ask" when it is vague or needs the customer
  (e.g. "per supplier standard"); "missing" when a quote needs it and the drawing does not show it.
- box: [x0, y0, x1, y1], the pixel rectangle of the text or feature you read it from, in this image
  ({w} x {h} px, origin top left). Use [] if it has no single place.

questions: one per "ask" or "missing" field that matters for the quote, written as a short question to the
customer (title: 4-8 words, detail: what the drawing says). suggested: what the shop would assume, taken
from the shop standards below when they apply, else "".
route: the operations in order with the work center from the shop setup that would run each.
shop_check: check material, size, gauge, forming, hardware and finish against the shop setup below:
"ok" when the shop can do it, "warn" when it is outside a listed limit or needs a tool the shop doesn't list,
"outside" when it goes to an outside vendor. If the shop setup is marked as example data, still check against it.
unreadable: anything you could not read clearly.
features: numbers measured off this drawing so the shop's own math can check them. Inches (mm / 25.4); -1 when not
shown. units: "inch", "metric" or "mixed" for the drawing's dimensions. thickness_in and bend_radius_in as dimensioned.
items: one entry per feature, with label (what the drawing calls it), text, flag and nums as follows:
kind "hole": each hole or hole group near a bend or edge; nums [diameter, edge of hole to the inside of the nearest bend
line or formed flange, edge of hole to the nearest blank edge].
kind "countersink": nums [hole diameter, countersink diameter, angle in degrees].
kind "form": louvers, extrusions, embosses, lances; text = which kind; nums [distance to the nearest bend].
kind "hem": text "closed", "open" or "teardrop"; nums [gap (0 for closed), return length].
kind "hardware": each PEM / insert / stud; text "part number as written | thread"; flag true for M-threads.
kind "flat": when a flat blank length and the formed outside flange lengths across the same direction are both
dimensioned; nums [flat length, each outside flange length in order, bend angle in degrees].
kind "tolerance": each tolerance tighter than +/-0.010; nums [the +/- value]; flag true when the dimension crosses a bend.
Use "" for text and false for flag when they don't apply. Leave items empty when the drawing shows none.
export_marking_found: true if the drawing carries any ITAR, EAR or export-control marking; quote it in
export_marking_text. Then leave every other list empty.

Shop setup:
{shop}
"""


# ---------- storage ----------
def _path(*parts):
    return os.path.join(DIR, *parts)


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _save(path, obj):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def shop(profile=None):
    p = _profile(getattr(_CUR, "profile", "") if profile is None else profile)
    if p:
        return _load(_path(f"shop-{p}.json"), PROFILES[p]["shop"])
    return _load(_path("shop.json"), EXAMPLE_SHOP)


def get_read(rid):
    return _load(_path("reads", rid, "read.json"), None) if re.fullmatch(r"[0-9a-f]{12}", rid or "") else None


def _put(rec):
    with LOCK:
        _save(_path("reads", rec["id"], "read.json"), rec)


def reads(profile=""):
    root = _path("reads")
    out = []
    for rid in os.listdir(root) if os.path.isdir(root) else []:
        r = get_read(rid)
        if r and r.get("profile", "") == profile:
            out.append(_summary(r))
    return sorted(out, key=lambda r: r["at"], reverse=True)


def _summary(r):
    res = r.get("result") or {}
    f = {x["key"]: x["value"] for x in res.get("fields", [])}
    return {"id": r["id"], "at": r["at"], "name": r["name"], "status": r["status"], "by": r.get("by", ""),
            "part_no": f.get("part_no", ""), "revision": f.get("revision", ""), "description": f.get("description", ""),
            "customer": f.get("customer", ""), "material": " / ".join(x for x in (f.get("material", ""), f.get("thickness", "")) if x),
            "quantity": f.get("quantity", ""), "questions": sum(1 for q in res.get("questions", []) if not q.get("gap")),
            "open": sum(1 for q in res.get("questions", []) if not q.get("answer")),
            "waiting": sum(1 for q in res.get("questions", []) if q.get("answer") == WAIT), "final": bool(res.get("final")),
            "warns": sum(1 for c in res.get("shop_check", []) if c["status"] == "warn"), "error": r.get("error", "")}


# ---------- export-control check, before any AI sees the file ----------
def pdf_text(raw):
    """The PDF's text layer: pdftotext when installed, else its streams decoded with zlib."""
    if shutil.which("pdftotext"):
        try:
            p = subprocess.run(["pdftotext", "-q", "-", "-"], input=raw, capture_output=True, timeout=60)
            if p.returncode == 0:
                return p.stdout.decode("utf-8", "replace")
        except subprocess.TimeoutExpired:
            pass
    parts = [raw.decode("latin-1")]
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", raw, re.S):
        try:
            parts.append(zlib.decompress(m.group(1)).decode("latin-1"))
        except zlib.error:
            continue
    text = "\n".join(parts)
    return text + "\n" + "".join(re.findall(r"\(((?:[^()\\]|\\.)*)\)\s*Tj", text))


# ---------- prepare: one PNG at the size Claude reads it ----------
def resized_size(width, height, max_edge=2576, max_tokens=4784):
    """The size Claude reads an image at (Claude 4.7 and later), so boxes map 1:1 to our PNG."""
    def fits(w, h):
        return (math.ceil(w / 28) * 28 <= max_edge and math.ceil(h / 28) * 28 <= max_edge
                and math.ceil(w / 28) * math.ceil(h / 28) <= max_tokens)
    if fits(width, height):
        return width, height
    if height > width:
        h, w = resized_size(height, width, max_edge, max_tokens)
        return w, h
    aspect = width / height
    lo, hi = 1, width
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits(mid, max(round(mid / aspect), 1)):
            lo = mid
        else:
            hi = mid
    return lo, max(round(lo / aspect), 1)


# ---------- the read ----------
RETRY_WAITS = (10, 20, 40, 60, 60)   # seconds; a big package can hit the account's per-minute limit


def _ask(req):
    """Send one request to Claude. Waits and tries again when the service is busy or over its rate limit."""
    for wait in RETRY_WAITS + (None,):
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", "replace")
            if "credit balance" in body:
                raise RuntimeError("The Claude account is out of credit.") from None
            if wait is None or err.code not in (408, 429, 500, 502, 503, 504, 529):
                raise RuntimeError(f"Claude returned an error ({err.code}).") from None
            after = str(err.headers.get("retry-after") or "")
            time.sleep(max(wait, min(int(after), 120)) if after.isdigit() else wait)


def call_claude(png, w, h):
    with open(png, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    payload = {
        "model": os.environ.get("READER_MODEL", "claude-opus-5-6"),
        "max_tokens": 16000,
        "output_config": {"effort": os.environ.get("READER_EFFORT", "high"), "format": {"type": "json_schema", "schema": SCHEMA}},
        "fallbacks": "default",
        "messages": [{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
            {"type": "text", "text": PROMPT.format(keys=", ".join(k for k, _ in FIELDS), w=w, h=h,
                                                     shop=json.dumps(shop(), indent=1))},
        ]}],
    }
    req = urllib.request.Request(
        os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages",
        data=json.dumps(payload).encode(),
        headers={"x-api-key": os.environ.get("ANTHROPIC_API_KEY", ""), "anthropic-version": "2023-06-01",
                 "anthropic-beta": "server-side-fallback-2026-07-01", "content-type": "application/json"})
    msg = _ask(req)
    if msg.get("stop_reason") == "refusal":
        raise RuntimeError("The AI model declined to read this drawing.")
    if msg.get("stop_reason") == "max_tokens":
        raise RuntimeError("The drawing was too detailed to finish in one read.")
    text = "".join(b.get("text", "") for b in msg.get("content", []) if b.get("type") == "text")
    return json.loads(text)


def _clean(res, w, h):
    labels = dict(FIELDS)
    seen, fields = set(), []
    for f in res.get("fields", []):
        if f["key"] in seen:
            continue
        seen.add(f["key"])
        box = f.get("box") or []
        if len(box) == 4:
            x0, y0, x1, y1 = (max(0, min(int(v), lim)) for v, lim in zip(box, (w, h, w, h)))
            box = [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)] if x1 != x0 and y1 != y0 else []
        else:
            box = []
        fields.append({**f, "label": labels[f["key"]], "box": box, "edited": False})
    order = {k: i for i, (k, _) in enumerate(FIELDS)}
    fields.sort(key=lambda f: order[f["key"]])
    return {**res, "fields": fields, "questions": [{**q, "answer": ""} for q in res.get("questions", [])]}


def _stop(rec, folder, why):
    """Export-controlled: delete the drawing and anything read from it. Keep only the fact."""
    for n in os.listdir(folder):
        if n != "read.json":
            q = os.path.join(folder, n)
            shutil.rmtree(q) if os.path.isdir(q) else os.remove(q)
    rec.update(status="itar", reason=why, result=None, file=None)
    _put(rec)


def start(data, person, worker=None):
    """Screen and store a request, then read it in the background. worker: another agent's reader (bid_reader.py)."""
    files = data.get("files")
    if not isinstance(files, list):   # the older one-file shape
        files = [{"name": data.get("name"), "type": data.get("type"), "data": data.get("data")}]
    files = [f for f in files if isinstance(f, dict)][:MAX_FILES]
    if not files:
        return 400, {"error": "Send a drawing or an RFQ package."}
    if data.get("commercial") is not True:
        return 400, {"error": "Confirm the drawing is commercial work, not ITAR or export-controlled."}
    got, total, ctx_idx = [], 0, set()
    for f in files:
        if f.get("context") is True:
            ctx_idx.add(len(got))
        name = os.path.basename(str(f.get("name") or "drawing"))[:120] or "drawing"
        if "." not in name and TYPE_EXT.get(str(f.get("type", ""))):
            name += "." + TYPE_EXT[str(f.get("type"))]
        try:
            raw = base64.b64decode(str(f.get("data", "")), validate=True)
        except ValueError:
            return 400, {"error": f"{name} couldn't be read."}
        total += len(raw)
        if total > MAX_TOTAL:
            return 400, {"error": "One request can be up to 50 MB in all. Send the drawings in smaller groups."}
        got.append((name, raw))
    names = [n for n, _ in got]
    notes = str(data.get("context") or "").strip()[:20000]
    hit = find_marking(notes)
    if hit:
        return 400, {"error": f'The RFQ notes mention "{hit}". This reader is for commercial work only.'}
    rid = secrets.token_hex(6)
    folder = _path("reads", rid)
    os.makedirs(os.path.join(folder, "in"), mode=0o700, exist_ok=True)
    label = names[0] if len(names) == 1 else f"{names[0]} + {len(names) - 1} more"
    rec = {"id": rid, "at": dt.datetime.now().isoformat(timespec="seconds"), "name": label, "names": names,
           "by": person.get("e", ""), "status": "running", "step": 0, "profile": _profile(data.get("profile"))}
    hit = next((f'file name: "{find_marking(n)}"' for n in names if find_marking(n)), "")
    if hit:   # stopped before anything is kept
        shutil.rmtree(os.path.join(folder, "in"), ignore_errors=True)
        rec.update(status="itar", reason=hit)
        _put(rec)
        _report()
        return 200, {"read": rec}
    for i, (name, raw) in enumerate(got):
        pre = "ctx_" if i in ctx_idx else ""
        with open(os.path.join(folder, "in", f"{pre}{i:03d}_{name}"), "wb") as fh:
            fh.write(raw)
    if notes:
        with open(os.path.join(folder, "in", "ctx_999_RFQ notes (typed).txt"), "w", encoding="utf-8") as fh:
            fh.write(notes)
    _put(rec)
    threading.Thread(target=worker or _read_package, args=(rid,), daemon=True).start()
    return 200, {"read": rec}


# ---------- a whole RFQ package: files in, sheets and text out ----------
REJECT = [
    (r"dwg|dwf|dwfx", "AutoCAD DWG files can't be read here.", "Ask for a PDF of the drawing, or a DXF of the flat pattern."),
    (r"sldprt|sldasm|slddrw|ipt|iam|idw|catpart|catproduct|catdrawing|prt|asm|par|psm|f3d|f3z|3dm|x_t|x_b|sat|jt|neu",
     "Native CAD files can't be read here.", "Ask for a PDF drawing and a STEP model."),
    (r"stl|obj|3mf|ply", "Mesh files have no dimensions or notes.", "Ask for a PDF drawing and a STEP model."),
    (r"msg", "Outlook .msg files can't be opened here.", "Save the email as .eml, or drop its attachments in directly."),
    (r"7z|rar|tar|gz|tgz|bz2", "That archive type can't be opened here.", "Send a .zip, or the files themselves."),
    (r"url|webloc|lnk|html?", "A link or web page isn't a drawing.", "Download the files from the customer's portal and drop them in."),
    (r"doc|rtf|pages|key|numbers", "That document type can't be read here.", "Save it as PDF, .docx or .xlsx."),
    (r"xls", "Old .xls spreadsheets can't be read here.", "Save it as .xlsx or .csv."),
    (r"heic|heif", "iPhone HEIC photos can't be read here.", "Send it as JPG (on the iPhone: Settings > Camera > Formats > Most Compatible)."),
]
IMG_EXT = {"png", "jpg", "jpeg", "gif", "bmp", "webp"}
TEXT_EXT = {"csv", "txt", "md", "tsv"}
TYPE_EXT = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/tiff": "tif"}


class Package:
    """Everything one request holds: sheets to look at, text to read, and files it couldn't use."""

    def __init__(self, folder):
        self.folder = folder
        self.sheets = []    # {"png", "src", "flat", "text"}
        self.docs = []      # {"name", "kind", "text"}
        self.log = []       # {"name", "status", "why"}
        self.texts = []     # (where, text) for the export-control screen
        self.over = 0
        self.count = 0

    def note(self, name, status, why=""):
        self.log.append({"name": name, "status": status, "why": why})

    def sheet_png(self, im, src, flat=False, text=""):
        from PIL import Image
        if len(self.sheets) >= MAX_SHEETS:
            self.over += 1
            return False
        im = im.convert("RGB") if im.mode not in ("RGB", "L") else im
        w, h = resized_size(*im.size)
        if (w, h) != im.size:
            im = im.resize((w, h), Image.LANCZOS)
        n = len(self.sheets) + 1
        out = os.path.join(self.folder, f"sheet-{n:02d}.png")
        im.save(out, optimize=False)
        self.sheets.append({"png": out, "src": src, "flat": flat, "text": text, "w": w, "h": h})
        return True

    def add(self, name, raw, depth=0, context=False):
        name = os.path.basename(name or "file")[:120] or "file"
        if context:   # RFQ info: the customer's email, specs or notes. Read as text, never as a drawing sheet.
            self.texts.append(("file name", name))
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            try:
                if ext == "pdf" or raw[:5] == b"%PDF-":
                    text = pdf_text(raw)
                    if not text.strip():
                        return self.note(name, "skipped", "RFQ info PDF has no text layer. If it's a drawing, add it with the drawings.")
                    return self.doc(name, "RFQ info from the customer (PDF)", text)
                if ext == "eml":
                    before = len(self.docs)
                    self.eml(name, raw, depth)
                    for d in self.docs[before:]:
                        d["kind"] = "RFQ info from the customer: " + d["kind"]
                    return None
                if ext in ("xlsx", "xlsm"):
                    return self.doc(name, "RFQ info from the customer (spreadsheet)", xlsx_text(raw))
                if ext == "docx":
                    return self.doc(name, "RFQ info from the customer (Word)", docx_text(raw))
                if ext in TEXT_EXT or not ext:
                    return self.doc(name, "RFQ info from the customer", raw.decode("utf-8", "replace"))
            except Exception as err:
                return self.note(name, "skipped", f"Couldn't open it ({str(err)[:80]}).")
        self.count += 1
        if self.count > MAX_FILES:
            return self.note(name, "skipped", f"More than {MAX_FILES} files in one request.")
        self.texts.append(("file name", name))
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if len(raw) > MAX_BYTES:
            return self.note(name, "skipped", "Over 50 MB. Ask for a smaller PDF, or split the package.")
        for pat, why, ask in REJECT:
            if re.fullmatch(pat, ext):
                return self.note(name, "skipped", f"{why} {ask}")
        try:
            if ext == "pdf" or raw[:5] == b"%PDF-":
                return self.pdf(name, raw)
            if ext in ("tif", "tiff"):
                return self.tiff(name, raw)
            if ext in IMG_EXT:
                return self.image(name, raw)
            if ext == "svg":
                return self.svg(name, raw)
            if ext == "dxf":
                return self.dxf(name, raw)
            if ext in ("step", "stp", "p21"):
                return self.doc(name, "3D model (STEP)", step_summary(raw))
            if ext in ("igs", "iges"):
                return self.doc(name, "3D model (IGES)", iges_summary(raw))
            if ext in ("xlsx", "xlsm"):
                return self.doc(name, "spreadsheet", xlsx_text(raw))
            if ext in TEXT_EXT:
                return self.doc(name, "text", raw.decode("utf-8", "replace"))
            if ext == "docx":
                return self.doc(name, "Word document", docx_text(raw))
            if ext == "eml":
                return self.eml(name, raw, depth)
            if ext == "zip":
                return self.zip(name, raw, depth)
        except Exception as err:   # one bad file shouldn't sink the request
            return self.note(name, "skipped", f"Couldn't open it ({str(err)[:80]}). Ask the customer to send it again.")
        return self.note(name, "skipped", "Unknown file type. Ask for a PDF drawing.")

    def doc(self, name, kind, text):
        text = (text or "").strip()
        self.texts.append((name, text))
        if not text:
            return self.note(name, "skipped", "Nothing readable inside.")
        self.docs.append({"name": name, "kind": kind, "text": text[:DOC_CHARS]})
        self.note(name, "text", kind)

    def pdf(self, name, raw):
        if b"/Encrypt" in raw[:4096] or b"/Encrypt" in raw[-4096:]:
            return self.note(name, "skipped", "The PDF is password-protected. Ask for an unlocked copy.")
        self.texts.append((name, pdf_text(raw)))
        src = os.path.join(self.folder, "files", f"{len(self.log):02d}.pdf")
        os.makedirs(os.path.dirname(src), exist_ok=True)
        with open(src, "wb") as f:
            f.write(raw)
        info = subprocess.run(["pdfinfo", src], capture_output=True, text=True, timeout=60) if shutil.which("pdfinfo") else None
        m = re.search(r"Pages:\s+(\d+)", info.stdout if info else "")
        pages = int(m.group(1)) if m else 1
        from PIL import Image
        took = 0
        for pg in range(1, pages + 1):
            if len(self.sheets) >= MAX_SHEETS:
                self.over += pages - pg + 1
                break
            base = os.path.join(self.folder, "files", "pg")
            subprocess.run(["pdftoppm", "-r", "200", "-png", "-f", str(pg), "-l", str(pg), "-singlefile", src, base],
                           check=True, capture_output=True, timeout=180)
            with Image.open(base + ".png") as im:
                im.load()
                self.sheet_png(im, f"{name} p{pg}" if pages > 1 else name)
            os.remove(base + ".png")
            took += 1
        self.note(name, "read", f"{took} sheet{'s' if took != 1 else ''}")

    def tiff(self, name, raw):
        from PIL import Image, ImageSequence
        im = Image.open(io.BytesIO(raw))
        n = 0
        for i, fr in enumerate(ImageSequence.Iterator(im)):
            if not self.sheet_png(fr.copy(), f"{name} p{i + 1}" if getattr(im, "n_frames", 1) > 1 else name):
                break
            n += 1
        self.note(name, "read", f"{n} sheet{'s' if n != 1 else ''}")

    def image(self, name, raw):
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        im.load()
        low = max(im.size) < 900
        self.sheet_png(im, name)
        self.note(name, "read", "image, low resolution: small text may be misread" if low else "image")

    def svg(self, name, raw):
        text = re.sub(r"<[^>]+>", " ", raw.decode("utf-8", "replace"))
        self.doc(name, "SVG drawing (text only)", re.sub(r"\s+", " ", text))

    def dxf(self, name, raw):
        im, summary = dxf_render(raw.decode("utf-8", "replace"))
        self.texts.append((name, summary))
        if im is None:
            return self.doc(name, "DXF (text only)", summary)
        self.sheet_png(im, name, flat=True, text=summary)
        self.note(name, "read", "DXF flat pattern, drawn and measured here")

    def eml(self, name, raw, depth):
        msg = email.message_from_bytes(raw, policy=email.policy.default)
        head = "\n".join(f"{k}: {msg[k]}" for k in ("From", "To", "Date", "Subject") if msg[k])
        body = msg.get_body(preferencelist=("plain", "html"))
        text = body.get_content() if body else ""
        if body and body.get_content_type() == "text/html":
            text = re.sub(r"<[^>]+>", " ", text)
        self.doc(name, "email", head + "\n\n" + re.sub(r"[ \t]+", " ", text))
        if depth < 2:
            for part in msg.iter_attachments():
                data = part.get_payload(decode=True)
                if data:
                    self.add(part.get_filename() or "attachment", data, depth + 1)

    def zip(self, name, raw, depth):
        if depth >= 2:
            return self.note(name, "skipped", "A zip inside a zip inside a zip. Ask for the files directly.")
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            items = [i for i in z.infolist() if not i.is_dir() and "__MACOSX" not in i.filename
                     and not os.path.basename(i.filename).startswith(".") and os.path.basename(i.filename) != "Thumbs.db"]
            self.note(name, "read", f"zip with {len(items)} files")
            for i in items:
                if i.file_size > MAX_BYTES:
                    self.note(os.path.basename(i.filename), "skipped", "Over 50 MB.")
                    continue
                self.add(os.path.basename(i.filename), z.read(i), depth + 1)

    def marking(self):
        for where, text in self.texts:
            hit = find_marking(text)
            if hit:
                return f'{where}: "{hit}"'
        return ""


def xlsx_text(raw):
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        rows = []
        for row in ws.iter_rows(values_only=True):
            cells = ["" if v is None else str(v) for v in row]
            if any(c.strip() for c in cells):
                rows.append(",".join(c.replace(",", " ") for c in cells).rstrip(","))
        if rows:
            out.append(f"[tab: {ws.title}]\n" + "\n".join(rows))
    return "\n\n".join(out)


def docx_text(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>|<w:br/>|</w:tr>", "\n", xml)
    xml = re.sub(r"</w:tc>", " | ", xml)
    return re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", "", xml))


def step_summary(raw):
    t = raw[:4_000_000].decode("latin-1")
    lines = []
    for key in ("FILE_DESCRIPTION", "FILE_NAME", "FILE_SCHEMA"):
        m = re.search(key + r"\s*\((.*?)\);", t, re.S)
        if m:
            val = re.sub(r"\s+", " ", m.group(1))[:300]
            lines.append(f"{key}: {val}")
    prods = sorted(set(re.findall(r"PRODUCT\s*\(\s*'([^']*)'\s*,\s*'([^']*)'", t)))
    if prods:
        lines.append("Parts in the model: " + "; ".join(f"{a} {b}".strip() for a, b in prods[:40]))
    n = len(re.findall(r"NEXT_ASSEMBLY_USAGE_OCCURRENCE", t))
    if n:
        lines.append(f"Assembly with {n} part placements")
    unit = "inch" if re.search(r"'INCH'", t, re.I) else "mm" if re.search(r"\.MILLI\.", t) else "unknown"
    lines.append(f"Units: {unit}")
    props = re.findall(r"DESCRIPTIVE_REPRESENTATION_ITEM\s*\(\s*'([^']*)'\s*,\s*'([^']*)'", t)
    if props:
        lines.append("Properties: " + "; ".join(f"{a}={b}" for a, b in props[:20]))
    pmi = bool(re.search(r"DIMENSIONAL_SIZE|GEOMETRIC_TOLERANCE|DATUM_FEATURE", t))
    lines.append("Has model-based dimensions or tolerances (PMI)" if pmi else
                 "No dimensions or tolerances in the model: the drawing still governs")
    lines.append("Read from the STEP header only. Geometry is not measured here.")
    return "\n".join(lines)


def iges_summary(raw):
    t = raw[:2_000_000].decode("latin-1")
    g = "".join(l[:72] for l in t.splitlines() if len(l) >= 73 and l[72] == "G")
    unit = "inch" if "INCH" in g.upper() else "mm" if "MM" in g.upper() else "unknown"
    solid = any(len(l) >= 73 and l[72] == "D" and l[:8].strip() in ("186", "514") for l in t.splitlines())
    return (f"IGES model. Units: {unit}. {'Solid model' if solid else 'Surfaces only (no solid)'}.\n"
            f"Header: {g[:300]}\nRead from the header only. Geometry is not measured here. Ask for STEP if possible.")


def dxf_render(text):
    """Draw a DXF and measure it: blank size, holes by size, inner cutouts, bend lines, text."""
    pairs, it = [], iter(text.splitlines())
    for code in it:
        try:
            pairs.append((int(code.strip()), next(it).strip()))
        except (ValueError, StopIteration):
            continue
    ents, cur, sec, units = [], None, "", 0
    for i, (c, v) in enumerate(pairs):
        if c == 0:
            if v == "SECTION":
                sec = ""
            if cur:
                ents.append(cur)
                cur = None
            if v == "ENDSEC":
                sec = ""
                continue
            if sec == "ENTITIES" and v in ("LINE", "CIRCLE", "ARC", "LWPOLYLINE", "TEXT", "MTEXT"):
                cur = {"t": v, "pts": [], "layer": ""}
            continue
        if c == 2 and pairs[i - 1] == (0, "SECTION"):
            sec = v
        if c == 9 and v == "$INSUNITS" and i + 1 < len(pairs):
            try:
                units = int(pairs[i + 1][1])
            except ValueError:
                pass
        if cur is None:
            continue
        try:
            f = float(v) if c in (10, 20, 11, 21, 40, 42, 50, 51) else None
        except ValueError:
            continue
        if c == 8:
            cur["layer"] = v
        elif c == 10:
            cur["pts"].append([f, None])
        elif c == 20 and cur["pts"]:
            cur["pts"][-1][1] = f
        elif c == 11:
            cur["x2"] = f
        elif c == 21:
            cur["y2"] = f
        elif c == 40:
            cur["r"] = f
        elif c == 50:
            cur["a0"] = f
        elif c == 51:
            cur["a1"] = f
        elif c in (1, 3) and cur["t"] in ("TEXT", "MTEXT"):
            cur["text"] = cur.get("text", "") + re.sub(r"\\[A-Za-z][^;]*;|[{}]|\\P", " ", v).replace("%%d", "°").replace("%%c", "Ø")
        elif c == 42 and cur["t"] == "LWPOLYLINE" and cur["pts"]:
            cur.setdefault("bulge", {})[len(cur["pts"]) - 1] = f
        elif c == 70 and cur["t"] == "LWPOLYLINE":
            cur["closed"] = int(v) & 1
    if cur:
        ents.append(cur)
    for e in ents:   # arcs in polylines (bulges) become short chords
        if e["t"] == "LWPOLYLINE" and e.get("bulge"):
            p = [q for q in e["pts"] if q[1] is not None]
            out = []
            for i, a in enumerate(p):
                out.append(a)
                b = e["bulge"].get(i, 0.0)
                if not b or (i == len(p) - 1 and not e.get("closed")):
                    continue
                z = p[(i + 1) % len(p)]
                ang = 4 * math.atan(b)
                ch = math.hypot(z[0] - a[0], z[1] - a[1])
                if ch == 0:
                    continue
                r = ch / (2 * math.sin(abs(ang) / 2))
                mx, my = (a[0] + z[0]) / 2, (a[1] + z[1]) / 2
                h = math.sqrt(max(r * r - ch * ch / 4, 0)) * (1 if b > 0 else -1) * (1 if abs(ang) < math.pi else -1)
                cx, cy = mx - (z[1] - a[1]) / ch * h, my + (z[0] - a[0]) / ch * h
                a0 = math.atan2(a[1] - cy, a[0] - cx)
                for k in range(1, 16):
                    t = a0 + ang * k / 16
                    out.append([cx + r * math.cos(t), cy + r * math.sin(t)])
            e["pts"] = out
    xs, ys, holes, texts, bends, cut, cutouts = [], [], {}, [], 0, 0.0, []
    for e in ents:
        p = [q for q in e["pts"] if q[1] is not None]
        bend = bool(re.search(r"bend", e["layer"], re.I))
        if e["t"] == "LINE" and p and "x2" in e:
            xs += [p[0][0], e["x2"]]; ys += [p[0][1], e.get("y2", 0)]
            if bend:
                bends += 1
            else:
                cut += math.hypot(e["x2"] - p[0][0], e.get("y2", 0) - p[0][1])
        elif e["t"] == "CIRCLE" and p and "r" in e:
            d = round(2 * e["r"], 3)
            holes[d] = holes.get(d, 0) + 1
            xs += [p[0][0] - e["r"], p[0][0] + e["r"]]; ys += [p[0][1] - e["r"], p[0][1] + e["r"]]
            cut += math.pi * 2 * e["r"]
        elif e["t"] == "ARC" and p and "r" in e:
            xs += [p[0][0] - e["r"], p[0][0] + e["r"]]; ys += [p[0][1] - e["r"], p[0][1] + e["r"]]
            sweep = ((e.get("a1", 360) - e.get("a0", 0)) % 360) or 360
            cut += math.radians(sweep) * e["r"]
        elif e["t"] == "LWPOLYLINE" and p:
            xs += [q[0] for q in p]; ys += [q[1] for q in p]
            seg = p + ([p[0]] if e.get("closed") else [])
            cut += sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(seg, seg[1:]))
            if e.get("closed") and len(p) >= 4:
                w = max(q[0] for q in p) - min(q[0] for q in p)
                h = max(q[1] for q in p) - min(q[1] for q in p)
                cutouts.append((round(min(w, h), 3), round(max(w, h), 3)))
        elif e["t"] in ("TEXT", "MTEXT") and p:
            texts.append(e.get("text", "").strip())
            xs.append(p[0][0]); ys.append(p[0][1])
    unit = {1: "in", 4: "mm"}.get(units, "in (assumed: no units set)")
    if not xs:
        return None, "DXF has no drawable geometry."
    bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
    # the blank is the largest closed outline; smaller closed outlines are cutouts
    cutouts.sort(key=lambda c: c[0] * c[1], reverse=True)
    inner = cutouts[1:]
    geo = [e for e in ents if e["t"] not in ("TEXT", "MTEXT")]
    gxs = [q[0] for e in geo for q in e["pts"] if q[1] is not None] + [e["x2"] for e in geo if "x2" in e]
    gys = [q[1] for e in geo for q in e["pts"] if q[1] is not None] + [e["y2"] for e in geo if "y2" in e]
    W_, H_ = (max(gxs) - min(gxs), max(gys) - min(gys)) if gxs else (bx1 - bx0, by1 - by0)
    ins = {}
    for c in inner:
        ins[c] = ins.get(c, 0) + 1
    lines = [f"Flat blank (overall outline): {W_:.3f} x {H_:.3f} {unit}",
             "Holes: " + (", ".join(f"{n}x Ø{d:.3f}" for d, n in sorted(holes.items())) or "none"),
             "Inner cutouts / slots: " + (", ".join(f"{n}x {a:.3f} x {b:.3f}" for (a, b), n in ins.items()) or "none"),
             f"Bend lines (on a layer named bend): {bends}",
             f"Cut length, about: {cut:.1f} {unit.split()[0]}",
             "Text in the file: " + ("; ".join(t for t in texts if t)[:600] or "none"),
             "Measured here from the DXF geometry. This is the flat blank, bigger than the formed part."]
    # draw
    from PIL import Image, ImageDraw
    span = max(bx1 - bx0, by1 - by0) or 1
    k = 1600 / span
    pad = 60
    Wp, Hp = int((bx1 - bx0) * k) + 2 * pad, int((by1 - by0) * k) + 2 * pad
    im = Image.new("RGB", (max(Wp + (420 if texts else 0), 400), max(Hp, 300)), "white")
    d = ImageDraw.Draw(im)
    X = lambda x: pad + (x - bx0) * k
    Y = lambda y: Hp - pad - (y - by0) * k
    for e in ents:
        p = [q for q in e["pts"] if q[1] is not None]
        bend = bool(re.search(r"bend", e["layer"], re.I))
        col = (30, 90, 200) if bend else (0, 0, 0)
        if e["t"] == "LINE" and p and "x2" in e:
            d.line([X(p[0][0]), Y(p[0][1]), X(e["x2"]), Y(e.get("y2", 0))], fill=col, width=2)
        elif e["t"] in ("CIRCLE", "ARC") and p and "r" in e:
            r = e["r"] * k
            box = [X(p[0][0]) - r, Y(p[0][1]) - r, X(p[0][0]) + r, Y(p[0][1]) + r]
            if e["t"] == "CIRCLE":
                d.ellipse(box, outline=col, width=2)
            else:
                d.arc(box, -e.get("a1", 360), -e.get("a0", 0), fill=col, width=2)
        elif e["t"] == "LWPOLYLINE" and p:
            seg = p + ([p[0]] if e.get("closed") else [])
            d.line([(X(a), Y(b)) for a, b in seg], fill=col, width=2)
        elif e["t"] in ("TEXT", "MTEXT") and p:
            d.text((X(p[0][0]), Y(p[0][1]) - 12), e.get("text", ""), fill=(0, 0, 0))
    d.text((10, 10), "Drawn by the reader from " + "DXF: " + lines[0], fill=(30, 90, 200))
    return im, "\n".join(lines)


# ---------- many sheets: read each, then combine ----------
SHEET_EXTRA = {
    "sheet_no": {"type": "string"}, "sheet_title": {"type": "string"},
    "kind": {"type": "string", "enum": ["assembly", "detail", "parts list", "flat pattern", "other"]},
    "parts": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["part_no", "rev", "description", "qty", "material", "source"],
        "properties": {"part_no": {"type": "string"}, "rev": {"type": "string"}, "description": {"type": "string"}, "qty": {"type": "string"},
                       "material": {"type": "string"},
                       "source": {"type": "string", "enum": ["make", "buy", "customer"]}}}},
}
SHEET_SCHEMA = {**SCHEMA, "required": SCHEMA["required"] + list(SHEET_EXTRA),
                "properties": {**SCHEMA["properties"], **SHEET_EXTRA}}

SHEET_NOTE = """
This image is one sheet of a larger request ({src}). Also report:
sheet_no (as printed, e.g. "2 of 4", or ""), sheet_title, kind (assembly, detail, parts list, flat pattern, other),
and parts: every row of a parts list / BOM on this sheet, or for a detail sheet the part it details.
rev: the part's revision letter or number as printed in its row (or in the detail sheet's title block), else "".
source: "make" for parts the shop fabricates, "buy" for purchased hardware (PEMs, fasteners, feet, gaskets),
"customer" when the drawing says customer supplied.
Fill the fields from this sheet only; leave a field "" when it is on another sheet.
{flat}"""
FLAT_NOTE = """This sheet was drawn by the reader from a DXF file. It is not a customer sheet and has no title block.
Use these measurements, made from the DXF geometry, instead of guessing from the picture:
{text}"""

COMBINE_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["fields", "questions", "route", "shop_check", "unreadable", "sheets", "parts", "bom_check", "due"],
    "properties": {
        "fields": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["key", "value", "source", "status", "sheet"],
            "properties": {"key": {"type": "string", "enum": [k for k, _ in FIELDS]}, "value": {"type": "string"},
                           "source": {"type": "string"}, "status": {"type": "string", "enum": ["ok", "ask", "missing"]},
                           "sheet": {"type": "integer"}}}},
        "questions": SCHEMA["properties"]["questions"],
        "route": SCHEMA["properties"]["route"],
        "shop_check": SCHEMA["properties"]["shop_check"],
        "unreadable": SCHEMA["properties"]["unreadable"],
        "sheets": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["sheet", "number", "title", "kind"],
            "properties": {"sheet": {"type": "integer"}, "number": {"type": "string"}, "title": {"type": "string"},
                           "kind": {"type": "string"}}}},
        "parts": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["part_no", "description", "qty", "material", "thickness", "source", "sheet", "route"],
            "properties": {"part_no": {"type": "string"}, "description": {"type": "string"}, "qty": {"type": "string"},
                           "material": {"type": "string"}, "thickness": {"type": "string"},
                           "source": {"type": "string", "enum": ["make", "buy", "customer"]},
                           "sheet": {"type": "integer"}, "route": {"type": "string"}}}},
        "bom_check": {"type": "array", "items": {"type": "string"}},
        "due": {"type": "string"},
    },
}

COMBINE_PROMPT = """You are the first-read estimator at a sheet metal fabrication shop. A customer sent one request
for quote. Below is what was read from each sheet, one at a time, plus the text of the other files that came with it.
Build one quote sheet for the whole request. Never price anything.

fields: the same keys as the sheet reads ({keys}), for the top-level part or assembly. sheet: the 1-based sheet
number the value came from (0 if from the other files). A value on a detail sheet or in the other files answers a
field that an assembly sheet leaves blank, so don't ask the customer for what another sheet already shows.
questions: one list for the whole request, most important first, no repeats across sheets. suggested: from the shop
standards when they apply, else "".
sheets: one row per sheet (sheet = 1-based index below, number as printed, title, kind).
parts: one row per distinct part, merging the parts list with the detail sheets: material and thickness from
whichever sheet gives them, source make / buy / customer, sheet = its detail sheet (0 if none), and route: a short
operation chain for made parts, e.g. "laser > deburr > brake > PEM".
bom_check: only problems: a made part on a parts list with no detail sheet, a detail sheet not on the parts list,
quantity or material that disagree between sheets, revisions that disagree. Empty if everything matches.
due: the quote due date if any file states one, else "".
route and shop_check: for the whole request, against the shop setup below.
unreadable: anything that could not be read, including sheets that failed.
{flat}
Sheets that could not be read: {failed}

Annual usage: if no sheet or file gives an annual or yearly quantity (EAU), asking for it is the first question.

Shop setup:
{shop}

Sheet reads:
{reads}

Other files in the request:
{docs}

Files marked "RFQ info from the customer" (and "RFQ notes (typed)") are what the customer told us outside the
drawings: the RFQ email, specs, quantities, due dates, notes. Treat what they say as answered: fill fields from them
(sheet 0) and don't ask the customer again. Where they disagree with a drawing, say so in bom_check and ask which governs.
"""


USAGE = {}


def _api(content, schema, max_tokens=16000):
    payload = {
        "model": os.environ.get("READER_MODEL", "claude-opus-5-6"),
        "max_tokens": max_tokens,
        "output_config": {"effort": os.environ.get("READER_EFFORT", "high"), "format": {"type": "json_schema", "schema": schema}},
        "fallbacks": "default",
        "messages": [{"role": "user", "content": content}],
    }
    req = urllib.request.Request(
        os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/") + "/v1/messages",
        data=json.dumps(payload).encode(),
        headers={"x-api-key": os.environ.get("ANTHROPIC_API_KEY", ""), "anthropic-version": "2023-06-01",
                 "anthropic-beta": "server-side-fallback-2026-07-01", "content-type": "application/json"})
    for _ in range(2):            # Opus 5.6 can stop with "schema_enforcement_failed"; asking again can succeed
        msg = _ask(req)
        with LOCK:                # tokens used so far, so a read's real cost can be worked out
            for k in ("input_tokens", "output_tokens"):
                USAGE[k] = USAGE.get(k, 0) + ((msg.get("usage") or {}).get(k) or 0)
        if msg.get("stop_reason") != "schema_enforcement_failed":
            break
    else:
        raise RuntimeError("The AI model's answer came back in the wrong shape. Try the read again.")
    if msg.get("stop_reason") == "refusal":
        raise RuntimeError("The AI model declined to read this.")
    if msg.get("stop_reason") == "max_tokens":
        raise RuntimeError("Too detailed to finish in one read.")
    return json.loads("".join(b.get("text", "") for b in msg.get("content", []) if b.get("type") == "text"))


def read_sheet(sh, docs_hint=""):
    with open(sh["png"], "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    text = PROMPT.format(keys=", ".join(k for k, _ in FIELDS), w=sh["w"], h=sh["h"], shop=json.dumps(shop(), indent=1))
    text += SHEET_NOTE.format(src=sh["src"], flat=FLAT_NOTE.format(text=sh["text"]) if sh["flat"] else "")
    return _api([{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                 {"type": "text", "text": text}], SHEET_SCHEMA)


def combine(reads, sheets, docs, failed):
    slim = []
    for i, r in enumerate(reads):
        if r is None:
            continue
        slim.append({"sheet": i + 1, "from": sheets[i]["src"], "drawn_from_dxf": sheets[i]["flat"],
                     **{k: r.get(k) for k in ("sheet_no", "sheet_title", "kind", "parts", "questions", "unreadable")},
                     "fields": [{k: f[k] for k in ("key", "value", "source", "status")} for f in r.get("fields", [])]})
    left, parts = ALL_DOC_CHARS, []
    for d in docs:
        t = d["text"][:left]
        left -= len(t)
        parts.append(f"--- {d['name']} ({d['kind']}) ---\n{t}")
        if left <= 0:
            break
    flat = ("Sheets marked drawn_from_dxf were drawn by the reader from a DXF flat pattern: don't count them as "
            "customer sheets, and remember the flat blank is bigger than the formed part.") if any(s["flat"] for s in sheets) else ""
    text = COMBINE_PROMPT.format(keys=", ".join(k for k, _ in FIELDS), flat=flat, failed=", ".join(failed) or "none",
                                 shop=json.dumps(shop(), indent=1), reads=json.dumps(slim, indent=1),
                                 docs="\n\n".join(parts) or "(none)")
    return _api([{"type": "text", "text": text}], COMBINE_SCHEMA, 24000)


HARDWARE = re.compile(r"\bPEM\b|\bscrew|\bnut\b|\bwasher|\bbolt|\brivet|\bstud\b|standoff|\bfoot\b|\bfeet\b|grommet|gasket"
                      r"|\blabel|\bdecal|\bhinge|\blatch|\bhandle|\bcaster|\bwheel|\bbearing|\bclip\b", re.I)


def _norm(pn):
    return re.sub(r"[^A-Z0-9]", "", (pn or "").upper())


def bom_check(reads, sheets, failed):
    """Every made part on a parts list should have its own detail sheet in the package."""
    out = []
    lists = [(i, r) for i, r in enumerate(reads) if r and not sheets[i]["flat"]
             and (r.get("kind") in ("assembly", "parts list") or (r.get("kind") == "other" and len(r.get("parts", [])) > 2))]
    # a detail or flat-pattern sheet often lists its own hardware; it is still a detail sheet
    details = [(i, r) for i, r in enumerate(reads) if r and not sheets[i]["flat"] and (i, r) not in lists]
    have = set()
    for i, r in details:
        for p in r.get("parts", []):
            have.add(_norm(p.get("part_no")))
        for f in r.get("fields", []):
            if f["key"] == "part_no":
                have.add(_norm(f["value"]))
        have.update(_norm(w) for w in re.findall(r"[A-Z]{1,5}-?\d{3,}[A-Z0-9-]*", (r.get("sheet_title") or "").upper()))
    have.discard("")
    tail = " It may be on a sheet that could not be read." if failed else ""
    seen = set()
    for i, r in lists:
        top = {_norm(f["value"]) for f in r.get("fields", []) if f["key"] == "part_no"}
        for p in r.get("parts", []):
            pn = _norm(p.get("part_no"))
            if not pn or pn in seen or pn in top or p.get("source") != "make":
                continue
            if HARDWARE.search(p.get("description", "")):
                continue
            seen.add(pn)
            if not any(pn in h or h in pn for h in have if len(h) >= 4):
                out.append(f"{p.get('part_no')} {p.get('description', '')}".strip()
                           + f" is on the parts list (sheet {i + 1}) but has no detail sheet in this package." + tail)
    return out


def _rev(text):
    """'REV. C (12/04/26)' and 'C' are the same revision. "" when there isn't a clear one."""
    m = re.fullmatch(r"\s*(?:rev(?:ision)?\b[\s.:]*)?([A-Z]{1,2}|\d{1,3})\s*(?:\(.*\)|[,;].*)?\s*", text or "", re.I)
    return m.group(1).upper() if m else ""


def rev_check(reads, sheets):
    """Parts whose revision on the parts list differs from the one on their own detail sheet."""
    listed, detail = {}, {}
    for i, r in enumerate(reads):
        if not r or sheets[i]["flat"]:
            continue
        if r.get("kind") in ("assembly", "parts list"):
            for p in r.get("parts", []):
                if _norm(p.get("part_no")) and _rev(p.get("rev")):
                    listed.setdefault(_norm(p["part_no"]), (i + 1, _rev(p["rev"]), p))
        elif r.get("kind") == "detail":
            f = {x["key"]: x.get("value", "") for x in r.get("fields", [])}
            if _norm(f.get("part_no")) and _rev(f.get("revision")):
                detail.setdefault(_norm(f["part_no"]), (i + 1, _rev(f["revision"])))
    return [{"part_no": p["part_no"], "name": f"{p['part_no']} {p.get('description', '')}".strip(),
             "list_sheet": a, "list_rev": ra, "sheet": detail[pn][0], "rev": detail[pn][1]}
            for pn, (a, ra, p) in listed.items() if pn in detail and detail[pn][1] != ra]


def add_revs(res, found):
    """Put revision mismatches the combined sheet left out on the check list and in the questions."""
    says = re.compile(r"\brev", re.I)
    for x in found:
        pn = _norm(x["part_no"])
        if not any(pn in _norm(b) and says.search(b) for b in res["bom_check"]):
            res["bom_check"].append(f"{x['name']}: parts list says rev {x['list_rev']}, sheet {x['sheet']} is rev {x['rev']}")
        asked = (q.get("title", "") + " " + q.get("detail", "") for q in res["questions"])
        if not any(pn in _norm(t) and says.search(t) for t in asked):
            res["questions"].insert(0, {
                "key": "revision", "title": f"Is {x['part_no']} rev {x['list_rev']} or rev {x['rev']}?",
                "detail": f"The parts list on sheet {x['list_sheet']} calls {x['name']} rev {x['list_rev']}, but its detail on "
                          f"sheet {x['sheet']} is rev {x['rev']}. Which one should we quote?", "suggested": "", "answer": ""})
    return res


EAU = re.compile(r"annual|per\s*(?:year|yr)|/\s*(?:year|yr)\b|\byearly\b|\bEAU\b|\bper\s*annum", re.I)


def ensure_eau(res, docs_text=""):
    """Missing annual usage is always the first question."""
    q = {f["key"]: f for f in res.get("fields", [])}.get("quantity")
    a = {f["key"]: f for f in res.get("fields", [])}.get("annual_qty")
    known = (a and a.get("value")) or EAU.search((q or {}).get("value", "")) or EAU.search(docs_text or "")
    if known:
        return res
    qs = [x for x in res.get("questions", []) if not EAU.search(x.get("title", "") + " " + x.get("detail", ""))]
    qs.insert(0, {"key": "quantity", "title": "About how many per year, and how many per release?",
                  "detail": "No annual usage on the drawing" + (f" (it says: {q['value']})" if q and q.get("value") else "")
                  + ". Price breaks and material buys depend on it.", "suggested": ""})
    res["questions"] = qs
    if q and q.get("status") == "ok":
        q["status"] = "ask"
    return res


def _read_package(rid):
    rec = get_read(rid)
    _CUR.profile = rec.get("profile", "")
    folder = _path("reads", rid)
    t0 = time.time()

    def step(i, status="running", **kw):
        rec.update(kw, step=i, status=status)
        _put(rec)

    try:
        step(1)
        pkg = Package(folder)
        for f in sorted(os.listdir(os.path.join(folder, "in"))):
            with open(os.path.join(folder, "in", f), "rb") as fh:
                ctx = f.startswith("ctx")   # "RFQ info": what the customer said, read as text
                pkg.add(f.split("_", 2)[2] if ctx else f.split("_", 1)[1], fh.read(), context=ctx)
        shutil.rmtree(os.path.join(folder, "in"), ignore_errors=True)
        hit = pkg.marking()
        if hit:
            return _stop(rec, folder, hit)
        # DXF flats go last, after the customer's own sheets
        pkg.sheets.sort(key=lambda s: s["flat"])
        for n, sh in enumerate(pkg.sheets, 1):
            new = os.path.join(folder, f"s{n:02d}.png")
            os.replace(sh["png"], new)
            sh["png"] = new
        if not pkg.sheets:
            raise RuntimeError("No drawing to read in these files. "
                               + " ".join(f"{x['name']}: {x['why']}" for x in pkg.log if x["status"] == "skipped")[:200])
        shutil.copy(pkg.sheets[0]["png"], os.path.join(folder, "page.png"))
        sizes = [[s["w"], s["h"]] for s in pkg.sheets]
        step(2, w=sizes[0][0], h=sizes[0][1], pages=len(pkg.sheets), sizes=sizes, files=pkg.log, over=pkg.over,
             sub=f"Reading {len(pkg.sheets)} sheet{'s' if len(pkg.sheets) != 1 else ''}")
        if len(pkg.sheets) == 1 and not pkg.docs and not pkg.sheets[0]["flat"]:
            res = call_claude(pkg.sheets[0]["png"], *sizes[0])   # one plain drawing: the original read
            if res.get("export_marking_found"):
                return _stop(rec, folder, "drawing: " + (res.get("export_marking_text") or "export-control marking")[:120])
            step(3)
            feats = [(1, res.get("features"))]
            res = _clean(res, *sizes[0])
            res = ensure_eau(res)
            res = apply_checks(res, feats)
            rec["measured"] = {"std": _std_radius(), "feats": feats}
        else:
            reads, failed, done = [None] * len(pkg.sheets), [], [0]

            def one(i, prof=rec.get("profile", "")):
                _CUR.profile = prof
                try:
                    reads[i] = read_sheet(pkg.sheets[i])
                except Exception as err:
                    failed.append(f"sheet {i + 1} ({pkg.sheets[i]['src']}): {str(err)[:80]}")
                with LOCK:
                    done[0] += 1
                rec["sub"] = f"Read {done[0]} of {len(pkg.sheets)} sheets"
                _put(rec)

            with cf.ThreadPoolExecutor(max_workers=4) as ex:
                list(ex.map(one, range(len(pkg.sheets))))
            for r in reads:
                if r and r.get("export_marking_found"):
                    return _stop(rec, folder, "drawing: " + (r.get("export_marking_text") or "export-control marking")[:120])
            if all(r is None for r in reads):
                raise RuntimeError("No sheet could be read. " + "; ".join(failed)[:200])
            step(3, sub="Building one quote sheet for the whole request")
            res = combine(reads, pkg.sheets, pkg.docs, failed)
            # boxes: take each field's box from the sheet it came from
            per = []
            for i, r in enumerate(reads):
                per.append({f["key"]: f.get("box") or [] for f in (_clean(r, *sizes[i])["fields"] if r else [])})
            labels = dict(FIELDS)
            fields, seen = [], set()
            for f in res.get("fields", []):
                if f["key"] in seen:
                    continue
                seen.add(f["key"])
                sh = f.get("sheet", 0)
                box = per[sh - 1].get(f["key"], []) if 1 <= sh <= len(per) else []
                fields.append({**f, "sheet": sh, "box": box, "label": labels[f["key"]], "edited": False})
            order = {k: i for i, (k, _) in enumerate(FIELDS)}
            fields.sort(key=lambda f: order[f["key"]])
            res["fields"] = fields
            res["questions"] = [{**q, "answer": ""} for q in res.get("questions", [])]
            mine = bom_check(reads, pkg.sheets, failed)
            theirs = [x for x in res.get("bom_check", [])
                      if not any(_norm(m.split(" ")[0]) and _norm(m.split(" ")[0]) in _norm(x) for m in mine)]
            res["bom_check"] = mine + theirs
            res = add_revs(res, rev_check(reads, pkg.sheets))
            res["failed"] = failed
            seen_qty = [f.get("value", "") for r in reads if r for f in r.get("fields", []) if f["key"] == "quantity"]
            seen_qty += [f.get("value", "") for r in reads if r for f in r.get("fields", []) if f["key"] == "annual_qty" and f.get("value")]
            res = ensure_eau(res, "\n".join([d["text"] for d in pkg.docs] + seen_qty))
            if res.get("due"):
                dd = next((f for f in res["fields"] if f["key"] == "due_date"), None)
                if dd and not dd.get("value"):
                    dd.update(value=res["due"], status="ok", source=dd.get("source") or "Request")
                elif not dd:
                    res["fields"].append({"key": "due_date", "value": res["due"], "source": "Request", "status": "ok",
                                          "sheet": 0, "box": [], "label": "Quote due", "edited": False})
            feats = [(i + 1, r.get("features")) for i, r in enumerate(reads) if r]
            res = apply_checks(res, feats)
            rec["measured"] = {"std": _std_radius(), "feats": feats}
        res["shop_example"] = bool(shop().get("example"))
        res["files"] = pkg.log
        res["over"] = pkg.over
        rec["result"] = res
        settle(rec)
        step(4, status="done", seconds=round(time.time() - t0), sub="")
    except Exception as err:   # report the failure on the page; the person can try again
        step(rec.get("step", 0), status="failed", error=str(err)[:300])
    finally:
        _report()


# ---------- sheet metal checks: the shop's math, run in code on what the reader measured ----------
K_FACTOR = 0.44


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if v >= 0 else None


def _thick_from(text):
    m = re.search(r"(\d*\.\d+)\s*(?:in|\"|$)", text or "")
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*mm", text or "", re.I)
    if m:
        return float(m.group(1)) / 25.4
    g = re.search(r"\b(\d{1,2})\s*(?:ga|gauge)\b", text or "", re.I)
    return {7: .1793, 8: .1644, 10: .1345, 11: .1196, 12: .1046, 13: .0897, 14: .0747, 16: .0598, 18: .0478,
            20: .0359, 22: .0299, 24: .0239}.get(int(g.group(1))) if g else None


def design_checks(feats, std_radius=0.06):
    """feats: [(sheet, features)]. Returns rows {check, finding, status, sheet} and questions for each warning."""
    rows, qs = [], []
    fmt = lambda v: f"{v:.3f}".lstrip("0") if v < 1 else f"{v:.3f}"

    def warn(check, finding, sheet, ask):
        same = next((r for r in rows if r["finding"] == finding), None)
        if same:   # the same finding on another sheet: one row, one question
            same["sheets"].append(sheet)
            same["sheet"] = 0
            return
        rows.append({"check": check, "finding": finding, "status": "warn", "sheet": sheet, "sheets": [sheet], "ask": ask})
        if ask not in {q["title"] for q in qs}:
            qs.append({"key": "rule", "title": ask, "detail": finding, "suggested": "", "answer": ""})

    counts = {}
    for sheet, f in feats:
        if not f:
            continue
        f = _unpack_features(f)
        T = _num(f.get("thickness_in"))
        R = _num(f.get("bend_radius_in"))
        r_note = ""
        if R is None:
            R, r_note = std_radius, f" (using the shop standard {fmt(std_radius)} radius)"
        fam = f.get("material_family", "unknown")
        if T:
            for h in f.get("holes", []):
                d, tb, te = _num(h.get("dia_in")), _num(h.get("to_bend_in")), _num(h.get("to_edge_in"))
                counts["Hole to bend"] = counts.get("Hole to bend", 0) + 1
                need = 2 * T + R
                if tb is not None and tb < need:
                    warn("Hole to bend", f"{h.get('label') or 'Hole'} is {fmt(tb)} from the bend; about {fmt(need)} "
                         f"(2T + R) keeps it round{r_note}.", sheet, f"Can {h.get('label') or 'the hole'} move off the bend, or be pierced after forming?")
                if d is not None and d < T:
                    warn("Hole size", f"{h.get('label') or 'Hole'} is Ø{fmt(d)} in {fmt(T)} stock, smaller than the thickness.",
                         sheet, f"OK to drill or ream {h.get('label') or 'the small hole'}?")
                if te is not None and te < T:
                    warn("Hole to edge", f"{h.get('label') or 'Hole'} is {fmt(te)} from the edge, less than the {fmt(T)} thickness.",
                         sheet, f"Can {h.get('label') or 'the hole'} move in from the edge?")
            for c in f.get("countersinks", []):
                hd, dd, a = _num(c.get("hole_dia_in")), _num(c.get("head_dia_in")), _num(c.get("angle_deg"))
                counts["Countersink depth"] = counts.get("Countersink depth", 0) + 1
                if hd and dd and a and dd > hd and 0 < a < 180:
                    import math
                    depth = (dd - hd) / 2 / math.tan(math.radians(a / 2))
                    if depth >= T:
                        warn("Countersink depth", f"{c.get('label') or 'Countersink'} Ø{fmt(dd)} x {a:g}° is about {fmt(depth)} deep, "
                             f"deeper than the {fmt(T)} stock. It would cut through and leave a knife edge.", sheet,
                             f"Dimple or use a smaller head for {c.get('label') or 'the countersink'}?")
                    elif depth > 0.6 * T:
                        warn("Countersink depth", f"{c.get('label') or 'Countersink'} is about {fmt(depth)} deep in {fmt(T)} stock "
                             f"({depth / T:.0%} of the thickness), leaving a thin land.", sheet,
                             f"Is the countersink depth on {c.get('label') or 'the hole'} OK as drawn?")
            for m in f.get("forms", []):
                tb = _num(m.get("to_bend_in"))
                counts["Form to bend"] = counts.get("Form to bend", 0) + 1
                need = 3 * T + R
                if tb is not None and tb < need:
                    warn("Form to bend", f"{m.get('label') or m.get('kind') or 'Form'} is {fmt(tb)} from the bend; about {fmt(need)} "
                         f"(3T + R) keeps the tooling clear{r_note}.", sheet, f"Can {m.get('label') or 'the form'} move away from the bend?")
            for h in f.get("hems", []):
                g, ln = _num(h.get("gap_in")), _num(h.get("length_in"))
                counts["Hems"] = counts.get("Hems", 0) + 1
                if h.get("kind") == "open" and g is not None and 0 < g < T:
                    warn("Hem", f"{h.get('label') or 'Open hem'} gap {fmt(g)} is under the {fmt(T)} thickness; most hem tools hold about 1T.",
                         sheet, f"Can the hem gap on {h.get('label') or 'the hem'} be {fmt(T)} or closed?")
                if ln is not None and ln < 4 * T:
                    warn("Hem", f"{h.get('label') or 'Hem'} return {fmt(ln)} is under about {fmt(4 * T)} (4T), short for the hemming die.",
                         sheet, f"Can the hem on {h.get('label') or 'the part'} be {fmt(4 * T)} long?")
                if h.get("kind") == "closed" and fam == "aluminum":
                    warn("Hem", f"{h.get('label') or 'Closed hem'} in aluminum can crack on the fold.", sheet,
                         "Is an open or teardrop hem OK in aluminum?")
            r_min = {"aluminum": 1.0, "stainless": 0.5, "steel": 0.5}.get(fam)
            if r_min and _num(f.get("bend_radius_in")) is not None and R < r_min * T:
                warn("Bend radius", f"Inside radius {fmt(R)} is under about {fmt(r_min * T)} ({r_min:g}T) for {fam} at {fmt(T)}.",
                     sheet, "Can the inside bend radius open up?")
            for fc in f.get("flat_checks", []):
                import math
                flat, fl, a = _num(fc.get("flat_in")), [x for x in (fc.get("outside_flanges_in") or []) if _num(x)], _num(fc.get("angle_deg")) or 90
                if flat and len(fl) >= 2:
                    n = len(fl) - 1
                    ba = math.pi / 180 * a * (R + K_FACTOR * T)
                    bd = 2 * (R + T) * math.tan(math.radians(a / 2)) - ba
                    calc = sum(fl) - n * bd
                    counts["Flat vs formed"] = counts.get("Flat vs formed", 0) + 1
                    if abs(calc - flat) > max(0.03, 0.003 * flat):
                        warn("Flat vs formed", f"{fc.get('label') or 'Flat'} says {fmt(flat)}, but the formed flanges "
                             f"{' + '.join(fmt(x) for x in fl)} with {n} bend(s) at R{fmt(R)} work out to about {fmt(calc)} (K {K_FACTOR}).",
                             sheet, "Which governs, the flat pattern or the formed dimensions?")
        for t in f.get("tolerances", []):
            tol = _num(t.get("tol_in"))
            counts["Tolerances"] = counts.get("Tolerances", 0) + 1
            if tol is None:
                continue
            if t.get("across_bend") and tol < 0.010:
                warn("Tolerance", f"{t.get('label') or 'A dimension'} holds ±{fmt(tol)} across a bend; a press brake holds about ±.010 per bend.",
                     sheet, f"Can {t.get('label') or 'that dimension'} open to ±.010 across the bend?")
            elif tol < 0.005:
                warn("Tolerance", f"{t.get('label') or 'A dimension'} holds ±{fmt(tol)}, tighter than laser cutting holds (about ±.005).",
                     sheet, f"Is ±{fmt(tol)} on {t.get('label') or 'that dimension'} needed?")
        units = (f.get("units") or "").lower()
        hw = f.get("hardware", [])
        counts["Hardware threads"] = counts.get("Hardware threads", 0) + len(hw)
        metric = [h for h in hw if h.get("metric")]
        inch = [h for h in hw if not h.get("metric")]
        if metric and (units == "inch" or inch):
            warn("Mixed units", f"Metric hardware ({', '.join(h.get('part') or h.get('thread') for h in metric)}) on an "
                 f"{'inch drawing' if units == 'inch' else 'assembly that also uses inch hardware'}.", sheet,
                 "Are the metric studs or nuts intended?")
    seen = {r["check"] for r in rows}
    for k, n in counts.items():
        if n and k not in seen and not (k == "Hems" and "Hem" in seen) and not (k == "Tolerances" and "Tolerance" in seen) \
                and not (k == "Hardware threads" and "Mixed units" in seen):
            rows.append({"check": k, "finding": f"{n} checked, all clear.", "status": "ok", "sheet": 0})
    return rows, qs


def _std_radius():
    return _thick_from((shop().get("standards") or "").split("radius")[-1]) or 0.06


def apply_checks(res, feats):
    std = _std_radius()
    rows, qs = design_checks(feats, std)
    res["checks"] = rows
    have = {q["title"] for q in res.get("questions", [])}
    eau = [q for q in res.get("questions", []) if q.get("key") == "quantity" and EAU.search(q.get("title", ""))]
    rest = [q for q in res.get("questions", []) if q not in eau]
    res["questions"] = eau + rest + [q for q in qs if q["title"] not in have]
    return res


# ---------- answers: from a first read to a finished quote sheet ----------
# The read itself is kept untouched in rec["base"]; every answer and correction is one entry in rec["log"].
# settle() rebuilds rec["result"] from the two, so an answer can be changed or taken back at any time.
# All plain code: answering never calls the AI model.
WAIT, SKIP, AS_READ = "Ask customer", "Not needed", "OK as read"
EDIT_LOCK = threading.Lock()          # one answer at a time, so two people can't overwrite each other
VAGUE = re.compile(r"\bTBD\b|\bT\.B\.D|to be (?:determined|confirmed|advised)|per (?:supplier|shop|vendor|your|manufacturer)\S* standard"
                   r"|\bnot (?:shown|stated|specified|given|dimensioned|called out|on drawing)|\bunspecified\b|\bunknown\b|\?$", re.I)
CUTTING = r"laser|punch|\bcut|blank|shear|plasma|waterjet"
BENDING = r"brake|\bform|\bbend"
INSERTING = r"\bPEM|insert|self.clinch|standoff|rivet nut|weld stud"
WELDING = r"\bweld|\bMIG\b|\bTIG\b|\bspot\b"
NO_WELD = re.compile(r"\bno weld|\bnot weld|\bwithout weld|\bnone\b", re.I)
NO_FINISH = re.compile(r"^\s*(?:none\b|no\b|bare\b|raw\b|mill finish|as is\b|unfinished)", re.I)
FINISHES = [(r"powder", "Powder coat"), (r"e-?coat", "E-coat"), (r"paint", "Paint"), (r"anodi", "Anodize"), (r"zinc", "Zinc plate"),
            (r"galvaniz", "Galvanize"), (r"passivat", "Passivate"), (r"black oxide", "Black oxide"),
            (r"chromate|chem film|alodine", "Chromate convert"), (r"\bplat(?:e|ed|ing)\b", "Plate")]
FINISHING = "|".join(p for p, _ in FINISHES) + r"|\bfinish"
ONE_VALUE = {"part_no", "revision", "customer", "description", "due_date", "annual_qty", "release_qty", "thickness", "bend_radius", "flat_size"}
_NUM = r"[#Øø]?(?:\d+(?:[./-]\d+)*|\.\d+)(?:\s?(?:ga|gauge|in|mm|ft)\b|\")?"
KEEP = "Keep as drawn"
# The design-check questions this file writes, and the clear ways to answer each one.
RULE_CHOICES = [
    (r"^Can (?P<x>.+) move off the bend, or be pierced after forming\?", ["Move it off the bend", "Pierce it after forming", KEEP]),
    (r"^OK to drill or ream (?P<x>.+)\?", ["Yes, drill or ream it", KEEP]),
    (r"^Can (?P<x>.+) move in from the edge\?", ["Yes, move it in", KEEP]),
    (r"^Dimple or use a smaller head for (?P<x>.+)\?", ["Dimple it", "Use a smaller head", KEEP]),
    (r"^Is the countersink depth on (?P<x>.+) OK as drawn\?", ["Yes, OK as drawn", "Use a smaller head"]),
    (r"^Can (?P<x>.+) move away from the bend\?", ["Yes, move it", KEEP]),
    (r"^Can the hem gap on (?P<x>.+) be (?P<v>\S+) or closed\?", ["Open the gap to {v}", "Close the hem", KEEP]),
    (r"^Can the hem on (?P<x>.+) be (?P<v>\S+) long\?", ["Yes, make it {v}", KEEP]),
    (r"^Is an open or teardrop hem OK", ["Open hem", "Teardrop hem", KEEP]),
    (r"^Can the inside bend radius open up\?", [KEEP]),
    (r"^Which governs, the flat pattern", ["Flat pattern", "Formed dimensions"]),
    (r"^Can (?P<x>.+) open to ±\.010 across the bend\?", ["Yes, open to ±.010", KEEP]),
    (r"^Is ±\S+ on (?P<x>.+) needed\?", ["Yes, hold it", "No, open to ±.005"]),
    (r"^Are the metric studs or nuts intended\?", ["Yes, metric", "No, use inch hardware"]),
]
KINDS = [re.compile(p, re.I) for p in (r"no detail|missing|not on the", r"material|thick|gauge|\bga\b", r"\bqty\b|quantit", r"\brev\b|revision")]


def _qid(q):
    """Stays the same when the sheet is rebuilt: a design question keeps its id even if its numbers change."""
    s = q["title"] if q.get("key") == "rule" else "|".join((q.get("key", ""), q["title"], q.get("detail", "")))
    return "q" + hashlib.sha1(s.encode()).hexdigest()[:10]


def _part_nos(text):
    return {x for x in re.findall(r"[A-Z0-9]+(?:-[A-Z0-9]+)+", (text or "").upper()) if re.search(r"\d{3}", x)}


def _asks_about(q, problem):
    """Does this question already cover this line of the package check?"""
    text = q["title"] + " " + q.get("detail", "")
    kinds = [k for k in KINDS if k.search(problem)]
    return bool(kinds) and bool(_part_nos(text) & _part_nos(problem)) and all(k.search(text) for k in kinds)


def _target(q, res):
    """The one part a question is about: (index in parts, what the question calls it), or (None, "")."""
    parts = res.get("parts") or []
    top = _norm(next((f["value"] for f in res["fields"] if f["key"] == "part_no"), ""))
    title, text = q["title"], q["title"] + " " + q.get("detail", "")
    hits = [i for i, p in enumerate(parts) if len(_norm(p["part_no"])) >= 4 and _norm(p["part_no"]) != top
            and _norm(p["part_no"]) in {_norm(x) for x in _part_nos(text)}]
    if len(hits) == 1:
        return hits[0], parts[hits[0]]["part_no"]
    if hits:
        return None, ""
    words = {}
    for i, p in enumerate(parts):
        if p["source"] == "make" and _norm(p["part_no"]) != top:
            w = re.findall(r"[a-z]{4,}", p["description"].lower())
            if w:
                words.setdefault(w[-1].rstrip("s"), []).append(i)
    found = [(w, i) for w, i in words.items() if re.search(rf"\b{w}s?\b", title, re.I)]
    return (found[0][1][0], found[0][0]) if len(found) == 1 and len(found[0][1]) == 1 else (None, "")


def _form(q, res):
    """How the page asks this question: buttons where the choices are clear, number boxes for quantities, else a text box."""
    title = q["title"]
    form = {"kind": "text", "choices": [], "inputs": []}
    val = {f["key"]: f["value"] for f in res["fields"]}
    if q["key"] == "quantity" and EAU.search(title):
        num = re.match(r"[\d,]+", val.get("release_qty") or "")
        return {"kind": "usage", "choices": ["One-time order"], "inputs": [
            {"id": "annual", "label": "Per year", "value": ""},
            {"id": "release", "label": "Per release", "value": num.group(0) if num else ""}]}
    if q["key"] == "rule":
        form["kind"] = "rule"
        for pat, choices in RULE_CHOICES:
            m = re.match(pat, title)
            if m:
                form["choices"] = [c.format(**m.groupdict()) for c in choices]
                break
        return form
    i, name = _target(q, res)
    text = title + " " + q.get("detail", "")
    if i is not None:
        form.update(part=i, name=name)
        if KINDS[0].search(text) and any(_asks_about(q, b) or b == title for b in res.get("bom_check") or []):
            return {**form, "kind": "nodetail", "choices": ["We buy it", "Customer supplies it", "Leave it out of the quote"]}
        attr = {"material": "material", "thickness": "thickness"}.get(q["key"])
        if not attr:
            attr = next((a for a, p in (("qty", KINDS[2].pattern), ("thickness", r"thick|gauge|\bga\b"), ("material", r"material")) if re.search(p, title, re.I)), None)
        if attr and not (attr == "material" and q["key"] == "finish"):
            form.update(kind="part", attr=attr)
    m = re.search(r"\brev\.? (\w{1,3}) or rev\.? (\w{1,3})\?", title, re.I)
    if m:
        return {**form, "kind": "revision", "choices": ["Rev " + m.group(1), "Rev " + m.group(2)]}
    m = re.search(rf"(?<![\w.])({_NUM}) or ({_NUM})(?![\w.]*\d)", title, re.I)
    if m:
        form["choices"] = [m.group(1).strip(), m.group(2).strip()]
    elif q.get("gap") or re.match(r"(?:can|could|will) you (?:send|share|provide)", title, re.I):
        form["choices"] = [AS_READ if q.get("gap") and q["detail"] else SKIP]
    elif not q.get("suggested") and re.match(r"(?:is|are|can|do|does|should|ok|will|has|have)\b", title, re.I) and " or " not in title:
        form["choices"] = ["Yes", "No"]
    return form


def _merge(old, ans, key, name="", other=""):
    """Put an answer on a quote sheet line without losing what the drawing already said."""
    old, ans = (old or "").strip(), ans.strip()
    m = re.match(r"(?:yes|no|yep|nope|ok|okay|correct)\b[\s,.:]*(.*)$", ans, re.I | re.S)
    if ans == AS_READ:
        return old
    if m and not (key == "finish" and NO_FINISH.match(ans)):
        ans = m.group(1).strip()
        if not ans:
            return old        # a bare yes or no answers the question, but isn't a value
    ans = re.sub(r"^use\s+", "", ans, flags=re.I)
    if other and len(re.findall(rf"(?<![\w.]){re.escape(other)}(?!\w)", old)) == 1:
        return re.sub(rf"(?<![\w.]){re.escape(other)}(?!\w)", lambda _: ans, old)
    tag = f"{name}: {ans}" if name and name.lower() not in ans.lower() else ans
    bits = [b for b in re.split(r";\s*|,\s+", old) if b]
    kept = [b for b in bits if not VAGUE.search(b) or re.search(r"\d", b)]
    if not kept or (not name and _norm(old) in _norm(ans)):
        return tag
    if key in ("material", "finish") and not name and (set(re.findall(r"\d{3,}", old)) & set(re.findall(r"\d{3,}", ans)) or NO_FINISH.match(ans)):
        return ans
    if key == "welds" and NO_WELD.search(ans):
        return tag                     # "weld here; no weld" would contradict itself
    if key in ONE_VALUE and not name and len(kept) == len(bits) and not re.search(r"±|\+/-|\btol", ans, re.I):
        return ans
    if _norm(tag) in _norm(old):
        return old
    return ", ".join(kept + [tag]) if len(kept) < len(bits) else f"{old}; {tag}"


def _length(text, material=""):
    """Inches from an answer like ".090", "0.06 in", "2 mm" or "16 ga". Gauge numbers here are for steel only."""
    text = (text or "").strip()
    if re.search(r"\b(?:ga|gauge)\b", text, re.I) and re.search(r"\bal\b|alum|5052|6061|3003", material + " " + text, re.I):
        m = re.search(r"\d*\.\d+", text)
        return float(m.group(0)) if m else None
    got = _thick_from(text)
    if got is None:
        m = re.search(r"\d*\.\d+", text)
        got = float(m.group(0)) if m else None
    return got if got and 0 < got < 6 else None


def _center(sh, pattern):
    for m in sh.get("machines", []):
        if re.search(pattern, m.get("name", ""), re.I):
            return m["name"]
    for m in sh.get("outside", []):
        if re.search(pattern, m.get("name", ""), re.I):
            return m.get("vendor") or "Outside vendor"
    return "To confirm"


def _add_op(route, operation, center, after):
    if any(_norm(r["operation"]) == _norm(operation) for r in route):
        return
    spots = [i for i, r in enumerate(route) if re.search(after, r["operation"] + " " + r["work_center"], re.I)]
    ends = [i for i, r in enumerate(route) if re.search(FINISHING, r["operation"], re.I)]
    at = spots[-1] + 1 if spots else (ends[0] if ends and after != FINISHING else len(route))
    route.insert(at, {"operation": operation, "work_center": center, "added": True})


def _part_op(part, operation, after):
    chain = [x.strip() for x in (part.get("route") or "").split(">") if x.strip()]
    if operation.lower() in (x.lower() for x in chain):
        return
    spots = [i for i, x in enumerate(chain) if re.search(after, x, re.I)]
    chain.insert(spots[-1] + 1 if spots else len(chain), operation)
    part["route"] = " > ".join(chain)


FAMILIES = [("aluminum", r"\bal\b|alum|\b[3567]\d{3}-"), ("stainless", r"stainless|\bss\b|\b(?:304|316|430)L?\b"),
            ("galvanized", r"galv"), ("steel", r"\bcrs\b|\bhrpo?\b|\bhrs\b|cold.rolled|hot.rolled|\bA36\b|A10(?:08|11)|mild steel|carbon steel")]


def stock_check(material, thickness, sh):
    """Is this material and thickness on the shop's own stock list?"""
    fam = lambda t: next((n for n, p in FAMILIES if re.search(p, t, re.I)), "")
    grades = lambda t: set(re.findall(r"\d{3,4}", t))
    mine = fam(material)
    if not mine:
        return None
    t = _length(thickness, material)
    miss = ""
    for m in sh.get("materials", []):
        name = m.get("name", "")
        if fam(name) != mine or (grades(name) and grades(material) and not grades(name) & grades(material)):
            continue
        ends = [_length(x, name) for x in re.split(r"\s+(?:-|to)\s+|–", m.get("range", ""))]
        if t and len(ends) == 2 and all(ends) and not min(ends) - .002 <= t <= max(ends) + .002:
            miss = f"Outside the {m['range']} you stock in {name}."
            continue
        return "ok", f"On your stock list ({name}{', ' + m['range'] if m.get('range') else ''})."
    return "warn", miss or "Not on your stock list."


def _as_read(res):
    """The read without any answers, and the answers an older read already had, as log entries."""
    base, log = json.loads(json.dumps(res)), []
    for f in base["fields"]:
        if f.get("edited"):
            log.append({"t": "field", "key": f["key"], "value": f["value"], "by": "", "at": ""})
        f["edited"] = False
    for q in base["questions"]:
        if q.get("answer"):
            log.append({"t": "answer", "id": _qid(q), "answer": q["answer"], "by": "", "at": ""})
        q["answer"] = ""
    return base, log


def _gaps(res):
    """Problems the read found but never asked about: package mismatches and lines the drawing leaves blank."""
    out, asked = [], {q["key"] for q in res["questions"]}
    if "quantity" in asked:
        asked |= {"annual_qty", "release_qty"}
    if any(f["key"] in ("quantity", "release_qty") and f["value"] and f["status"] == "ok" for f in res["fields"]):
        asked |= {"quantity", "release_qty"}
    for b in res.get("bom_check") or []:
        if not any(_asks_about(q, b) for q in res["questions"]):
            out.append({"key": "package", "title": b, "detail": "", "suggested": "", "gap": True})
    for f in res["fields"]:
        if f["status"] != "ok" and f["key"] not in asked:
            title = ("Please confirm: " if f["value"] else "Not on the drawing: ") + f["label"].rstrip(".").lower()
            out.append({"key": f["key"], "title": title, "detail": f"The drawing says: {f['value']}" if f["value"] else "", "suggested": "", "gap": True})
    return out


def settle(rec):
    """Rebuild the quote sheet: the read as it came in, plus every answer and correction, in order."""
    if "base" not in rec:
        rec["base"], rec["log"] = _as_read(rec["result"])
    out, log, sh = json.loads(json.dumps(rec["base"])), rec["log"], shop(rec.get("profile", ""))
    out["questions"] = out["questions"] + _gaps(out)
    fields = {f["key"]: f for f in out["fields"]}
    first = {k: f["value"] for k, f in fields.items()}
    base_parts = [dict(p) for p in out.get("parts") or []]

    def field(key):
        if key not in fields:
            fields[key] = {"key": key, "value": "", "source": "", "status": "missing", "box": [], "sheet": 0, "label": dict(FIELDS)[key], "edited": False}
            out["fields"].append(fields[key])
        return fields[key]

    # 1. A new thickness or bend radius changes the sheet metal math, so run those checks again.
    byid = {_qid(q): q for q in out["questions"]}
    measured, sizes = rec.get("measured"), []
    for e in log:
        q = byid.get(e.get("id")) or e.get("q") or {}
        key = e.get("key") or q.get("key")
        if e["t"] == "answer" and key == "rule" and q.get("title", "").startswith("Can the inside bend radius open"):
            key = "bend_radius"
        if key in ("thickness", "bend_radius") and e.get("answer", e.get("value")) not in (WAIT, SKIP, KEEP):
            form = _form(q, out) if q.get("title") else {}
            sheet = base_parts[form["part"]].get("sheet") if "part" in form else 0
            size = _length(e.get("answer", e.get("value")), first.get("material", ""))
            if size and not re.search(r"±|\+/-", e.get("answer", e.get("value"))):
                sizes.append((key + "_in", sheet, size, "part" in form))
    if measured and sizes:
        feats = json.loads(json.dumps(measured["feats"]))
        for key, sheet, size, one_part in sizes:
            for s, f in feats:
                if f and (s == sheet if one_part else len(feats) == 1 or _num(f.get(key)) is None):
                    f[key] = size
        rows, qs = design_checks(feats, measured["std"])
        out["checks"] = rows
        have = {q["title"] for q in out["questions"] if q["key"] != "rule"}
        gaps = [q for q in out["questions"] if q.get("gap")]
        out["questions"] = [q for q in out["questions"] if q["key"] != "rule" and not q.get("gap")] + [q for q in qs if q["title"] not in have] + gaps
    seen = set()
    for q in out["questions"]:
        q.update(id=_qid(q), answer="")
        while q["id"] in seen:
            q["id"] += "x"
        seen.add(q["id"])
        q["form"] = _form(q, out)
    for e in log:                     # an answer that cleared its own design check stays on the record
        if e["t"] == "answer" and e["id"] not in seen and e.get("q") and e["answer"] != WAIT:
            seen.add(e["id"])
            out["questions"].append({**e["q"], "id": e["id"], "answer": "", "form": _form(e["q"], out)})
    byid = {q["id"]: q for q in out["questions"]}

    # 2. Answers and corrections, oldest first.
    gone = set()
    for e in log:
        if e["t"] == "field":
            field(e["key"]).update(value=e["value"], edited=True, status="ok")
            for q in out["questions"]:      # typing the value on the quote sheet answers "isn't on the drawing"
                if q.get("gap") and q["key"] == e["key"] and e["value"]:
                    q.update(answer=e["value"], by=e["by"], at=e["at"])
        elif e["t"] == "route":
            out["route"] = [dict(r) for r in e["route"]]
        elif e["t"] == "answer" and e["id"] in byid:
            q = byid[e["id"]]
            q.update({k: e[k] for k in ("answer", "by", "at", "assumed") if e.get(k)})
            if e["answer"] != WAIT:
                _apply(out, q, e, field, sh, gone)
    if gone:
        out["parts"] = [p for i, p in enumerate(out["parts"]) if i not in gone]
    waiting_on = {q["key"] for q in out["questions"] if q["answer"] in ("", WAIT)}
    if "quantity" in waiting_on:
        waiting_on.add("annual_qty")
    for q in out["questions"]:        # a line is settled once every question about it is
        if q["answer"] and q["key"] in fields and q["key"] not in waiting_on:
            fields[q["key"]]["status"] = "ok"

    # 3. What the new values mean for the route and the shop check.
    now = {k: f["value"] for k, f in fields.items()}
    if now.get("finish") != first.get("finish"):
        _refinish(out, now["finish"], sh)
    if not out.get("parts") and (now.get("material"), now.get("thickness")) != (first.get("material"), first.get("thickness")):
        got = stock_check(now.get("material", ""), now.get("thickness", ""), sh)
        if got:
            out["shop_check"] = [c for c in out["shop_check"] if not re.search(r"material|stock|gauge|thickness", c["item"], re.I)
                                 and _norm(c["item"]) not in (_norm(first.get("material")), _norm(now.get("material")))]
            out["shop_check"].insert(0, {"item": f"{now['material']} {now.get('thickness', '')}".strip(), "result": got[1], "status": got[0], "added": True})
    for p in out.get("parts") or []:
        if p.get("changed") and p["source"] == "make" and set(p["changed"]) & {"material", "thickness"}:
            got = stock_check(p["material"], p["thickness"], sh)
            if got:
                out["shop_check"].append({"item": f"{p['part_no']} {p['material']} {p['thickness']}".strip(), "result": got[1], "status": got[0], "added": True})
    done = [q for q in out["questions"] if q["answer"] not in ("", WAIT)]
    for q in done:
        for c in out.get("checks") or []:
            if q["key"] == "rule" and c["status"] == "warn" and (c.get("ask") == q["title"] or c["finding"] == q["detail"]):
                c.update(status="settled", answer=q["answer"])
    left, settled = [], []
    for b in out.get("bom_check") or []:
        q = next((q for q in done if q["title"] == b or _asks_about(q, b)), None)
        settled.append({"text": b, "answer": q["answer"]}) if q else left.append(b)
    out["bom_check"], out["bom_settled"] = left, settled
    order = {k: i for i, (k, _) in enumerate(FIELDS)}
    out["fields"].sort(key=lambda f: order[f["key"]])
    out["waiting"] = sum(1 for q in out["questions"] if q["answer"] == WAIT)
    out["open"] = sum(1 for q in out["questions"] if not q["answer"])
    out["final"] = not out["open"] and not out["waiting"]
    rec["result"] = out
    return rec


def _apply(out, q, e, field, sh, gone):
    """One answer onto the quote sheet, the parts, and the route."""
    ans, form, key = e["answer"], q["form"], q["key"]
    if ans == SKIP:
        return
    parts, route = out.get("parts") or [], out["route"]
    part = parts[form["part"]] if form.get("part") is not None and form["part"] < len(parts) else None
    vals = e.get("values") or {}

    def put(k, value):
        f = field(k)
        if value != f["value"]:
            f.update(value=value, answered=True)
            q["sets"] = [*q.get("sets", []), {"label": f["label"], "value": value}]

    def put_part(k, value):
        if value != part.get(k):
            part[k] = value
            part["changed"] = [*part.get("changed", []), k]
            label = {"qty": "quantity", "source": "source"}.get(k, k)
            shown = {"buy": "Buy", "customer": "Customer supplied", "make": "Make"}.get(value, value) if k == "source" else value
            q["sets"] = [*q.get("sets", []), {"label": f"{part['part_no']} {label}", "value": shown}]

    def op(operation, center, after):
        before = len(route)
        _add_op(route, operation, center, after)
        if len(route) > before:
            q["sets"] = [*q.get("sets", []), {"label": "Route", "value": f"added {operation}"}]

    if form["kind"] == "usage":
        yearly, release = vals.get("annual", ""), vals.get("release", "")
        if not vals:                   # typed or reused as one line
            m = re.search(r"([\d,]*\d)\s*(?:pcs?\s*)?(?:per|/|a)\s*(?:year|yr)", ans, re.I)
            r = re.search(r"([\d,]*\d)\s*(?:pcs?\s*)?(?:per|/|a)\s*(?:release|order|lot)", ans, re.I)
            yearly, release = (m.group(1) if m else ans), (r.group(1) if r else "")
        if yearly:
            put("annual_qty", yearly)
        if release:
            put("release_qty", release)
        if not field("quantity")["value"] or VAGUE.search(field("quantity")["value"]):
            put("quantity", ans)
        for k in ("quantity", "annual_qty", "release_qty"):
            if field(k)["value"]:
                field(k)["status"] = "ok"
    elif form["kind"] == "rule":
        x = next((m.groupdict().get("x") for p, _ in RULE_CHOICES for m in [re.match(p, q["title"])] if m), "") or "hole"
        row = next((c for c in out.get("checks") or [] if c.get("ask") == q["title"] or c["finding"] == q["detail"]), {})
        on = [p for p in parts if row.get("sheet") and p.get("sheet") == row["sheet"] and p["source"] == "make"]
        new = {"Pierce it after forming": (f"Pierce {x} after forming", r"drill|machining", BENDING),
               "Yes, drill or ream it": (f"Drill or ream {x}", r"drill|machining", CUTTING),
               "Dimple it": (f"Dimple {x}", r"punch|dimple", CUTTING)}.get(ans)
        if new:
            op(new[0], _center(sh, new[1]), new[2])
            if len(on) == 1:
                _part_op(on[0], new[0], new[2])
        if q["title"].startswith("Can the inside bend radius open") and ans != KEEP and _length(ans):
            put("bend_radius", ans)
        if q["title"].startswith("Which governs") and ans == "Formed dimensions":
            f = field("flat_size")
            put("flat_size", (f["value"] + "; " if f["value"] else "") + "lay out again from the formed dimensions")
    elif form["kind"] == "nodetail":
        if ans == "Leave it out of the quote":
            gone.add(form["part"])
            q["sets"] = [{"label": "Parts", "value": f"{part['part_no']} left out"}]
        elif ans in ("We buy it", "Customer supplies it"):
            put_part("source", "buy" if ans == "We buy it" else "customer")
            part["route"] = ""
    elif form["kind"] == "revision":
        rev = _rev(ans)
        if rev and part is not None:
            put_part("rev", rev)
        elif rev:
            put("revision", rev)
    else:
        other = next((c for c in form["choices"] if len(form["choices"]) == 2 and c != ans), "") if ans in form["choices"] and ans not in ("Yes", "No") else ""
        if form["kind"] == "part" and part is not None:
            text = re.sub(r"^(?:yes|no|use)\b[\s,.:]*", "", ans, flags=re.I)
            count = re.match(r"\D{0,4}(\d[\d,]*)\b(?!\.\d)", text)
            if form["attr"] != "qty":
                if text:
                    put_part(form["attr"], text)
            elif count:
                put_part("qty", count.group(1))
        if key in dict(FIELDS) and not (form["kind"] == "part" and form["attr"] == "qty"):
            put(key, _merge(field(key)["value"], ans, key, form.get("name", ""), other))
        nope = re.match(r"\s*(?:no|none|not|n/a)\b", ans, re.I)
        have = " ".join(r["operation"] + " " + r["work_center"] for r in route)
        if key == "hardware" and not nope and re.search(INSERTING, ans, re.I) and not re.search(INSERTING + "|hardware", have, re.I):
            op("Install hardware", _center(sh, r"hardware|pem|insert"), BENDING)
        if key == "welds" and NO_WELD.search(ans) and part is None:
            out["route"] = [r for r in route if not re.search(WELDING, r["operation"], re.I)]
            out["shop_check"] = [c for c in out["shop_check"] if not re.search(WELDING, c["item"], re.I)]
        elif key == "welds" and not nope and re.search(WELDING, ans, re.I) and not re.search(WELDING + "|join", have, re.I):
            op("Weld", _center(sh, r"weld"), BENDING + "|" + INSERTING + "|hardware")


def _refinish(out, finish, sh):
    """The finish changed: the last step of the route and its shop check have to match."""
    route = out["route"]
    if NO_FINISH.match(finish):
        out["route"] = [r for r in route if not re.search(FINISHING, r["operation"], re.I)]
        out["shop_check"] = [c for c in out["shop_check"] if not re.search(FINISHING, c["item"], re.I)]
        return
    pat, name = next(((p, n) for p, n in FINISHES if re.search(p, finish, re.I)), ("", ""))
    if not name or any(re.search(pat, r["operation"], re.I) for r in route):
        return
    center = _center(sh, pat)
    old = [r for r in route if re.search("|".join(p for p, _ in FINISHES), r["operation"], re.I)]
    if len(old) == 1:                  # a different finish than the reader guessed
        out["shop_check"] = [c for c in out["shop_check"] if not re.search(next(p for p, _ in FINISHES if re.search(p, old[0]["operation"], re.I)), c["item"], re.I)]
        old[0].update(operation=name, work_center=center, added=True)
    else:
        _add_op(route, name, center, FINISHING)
    if not any(re.search(pat, c["item"], re.I) for c in out["shop_check"]):
        inside = any(re.search(pat, m.get("name", ""), re.I) for m in sh.get("machines", []))
        known = center != "To confirm"
        out["shop_check"].append({"item": name, "added": True, "status": "ok" if inside else "outside" if known else "warn",
                                  "result": center if inside else "Goes to an outside vendor." if known else "Not on your shop setup."})


def _change(rec, what, data, person):
    """Record one answer, correction or route change, then rebuild. Returns (code, error)."""
    def text(v, n=300):
        return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:n]
    who = {"by": person.get("e", ""), "at": dt.datetime.now().isoformat(timespec="seconds")}
    settle(rec)
    log = rec["log"]
    if what == "field":
        if data.get("key") not in dict(FIELDS):
            return 404, "no such field"
        event = {"t": "field", "key": data["key"], "value": text(data.get("value")), **who}
        said = event["value"]
    elif what == "route":
        rows = [{"operation": text(r.get("operation"), 120), "work_center": text(r.get("work_center"), 120), **({"added": True} if r.get("added") else {})}
                for r in (data.get("route") if isinstance(data.get("route"), list) else [])[:40] if isinstance(r, dict)]
        rows = [r for r in rows if r["operation"]]
        if not rows:
            return 400, "A route needs at least one operation."
        event = {"t": "route", "route": rows, **who}
        said = json.dumps(rows)
    else:
        qs, i = rec["result"]["questions"], data.get("index")
        if data.get("id"):
            q = next((q for q in qs if q["id"] == data["id"]), None)
        else:                          # portal pages from before questions had ids
            q = qs[i] if isinstance(i, int) and 0 <= i < len(qs) else None
        if not q:
            return 404, "That question has changed. Reload the page."
        vals = data.get("values") if isinstance(data.get("values"), dict) else {}
        vals = {k: text(vals.get(k), 60) for k in ("annual", "release") if text(vals.get(k), 60)} if q["form"]["kind"] == "usage" else {}
        ans = text(data.get("answer"))
        if vals and not ans:
            if not vals.get("annual"):
                return 400, "Add about how many per year, or press Ask customer."
            ans = ", ".join(f"{vals[k]} per {n}" for k, n in (("annual", "year"), ("release", "release")) if vals.get(k))
        elif ans:
            vals = {}
        said = ans + " " + " ".join(vals.values())
        event = {"t": "answer", "id": q["id"], "answer": ans, **who, "q": {k: q.get(k, "") for k in ("key", "title", "detail", "suggested")}}
        if vals:
            event["values"] = vals
        if data.get("assumed") is True and ans != WAIT:
            event["assumed"] = True
        log[:] = [e for e in log if not (e["t"] == "answer" and e["id"] == q["id"])]
        if not ans:
            event = None               # taken back: the question is open again
            if q.get("gap"):
                log[:] = [e for e in log if not (e["t"] == "field" and e["key"] == q["key"])]
    hit = find_marking(said)
    if hit:
        return 400, f'That mentions "{hit}". This reader is for commercial work only.'
    if event:
        log.append(event)
    settle(rec)
    return 200, ""


def _public(rec):
    return {k: v for k, v in rec.items() if k not in ("base", "log", "measured")}


# ---------- repeat parts: earlier reads of the same part numbers ----------
def _pns(rec):
    res = rec.get("result") or {}
    f = {x["key"]: x["value"] for x in res.get("fields", [])}
    out = {_norm(f.get("part_no", ""))} | {_norm(p.get("part_no", "")) for p in res.get("parts", [])}
    return {x for x in out if len(x) >= 4}


def history(rec):
    mine = _pns(rec)
    if not mine or rec.get("status") != "done":
        return []
    top = _norm(next((x["value"] for x in rec["result"].get("fields", []) if x["key"] == "part_no"), ""))
    out = []
    root = _path("reads")
    for rid in os.listdir(root) if os.path.isdir(root) else []:
        if rid == rec["id"]:
            continue
        r = get_read(rid)
        if not r or r.get("status") != "done" or r.get("profile", "") != rec.get("profile", ""):
            continue
        shared = mine & _pns(r)
        if not shared:
            continue
        res = r["result"]
        f = {x["key"]: x["value"] for x in res.get("fields", [])}
        out.append({"id": r["id"], "at": r["at"], "name": r["name"], "part_no": f.get("part_no", ""),
                    "revision": f.get("revision", ""), "customer": f.get("customer", ""),
                    "same_top": bool(top) and _norm(f.get("part_no", "")) == top,
                    "shared": sorted(shared)[:12],
                    "answers": [{"title": q["title"], "answer": q["answer"]} for q in res.get("questions", [])
                                if q.get("answer") and q["answer"] not in (WAIT, SKIP, AS_READ)][:12],
                    "open": sum(1 for q in res.get("questions", []) if q.get("answer") in ("", None, WAIT))})
    return sorted(out, key=lambda x: x["at"], reverse=True)[:8]


# ---------- read the RFQ inbox on its own ----------
# Off unless READER_IMAP_HOST, READER_IMAP_USER and READER_IMAP_PASSWORD are set (an app password, never the
# person's real one). Every READER_IMAP_EVERY seconds (default 120) it looks for new mail in READER_IMAP_FOLDER
# (default INBOX) that carries a drawing-type attachment and reads the whole email, attachments and all, so the
# result is waiting before anyone opens it. It only reads (BODY.PEEK): mail stays unread and nothing is sent or
# moved. On first start it only notes where the inbox is, so old mail is never read. The export-control screen runs
# first as usual; a marking that exists only as a picture is caught after the read, so point it at a commercial
# RFQ inbox only.
INBOX_EXT = re.compile(r"\.(pdf|dxf|step|stp|igs|iges|tif|tiff|png|jpe?g|zip|xlsx|xls|csv|docx)$", re.I)


def _inbox_attachments(msg):
    names = []
    for part in msg.walk():
        fn = part.get_filename()
        if fn and INBOX_EXT.search(fn):
            names.append(fn)
    return names


def inbox_once(imap=None):
    import email
    import email.header
    import email.utils
    import imaplib
    host, user, pw = (os.environ.get(k, "") for k in ("READER_IMAP_HOST", "READER_IMAP_USER", "READER_IMAP_PASSWORD"))
    if not imap and not (host and user and pw):
        return []
    st_path = _path("inbox.json")
    st = _load(st_path, {})
    own = imap is None
    if own:
        imap = imaplib.IMAP4_SSL(host, int(os.environ.get("READER_IMAP_PORT", "993")))
        imap.login(user, pw)
    started = []
    try:
        imap.select(os.environ.get("READER_IMAP_FOLDER", "INBOX"), readonly=True)
        typ, data = imap.uid("SEARCH", None, "ALL")
        uids = [int(x) for x in (data[0] or b"").split()] if typ == "OK" else []
        if "last_uid" not in st:   # first start: begin with the next email that arrives
            st["last_uid"] = max(uids, default=0)
            _save(st_path, st)
            return []
        for uid in [u for u in uids if u > st["last_uid"]][:20]:
            st["last_uid"] = uid
            typ, got = imap.uid("FETCH", str(uid), "(BODY.PEEK[])")
            raw = next((x[1] for x in got if isinstance(x, tuple)), b"") if typ == "OK" else b""
            if not raw:
                continue
            msg = email.message_from_bytes(raw)
            if not _inbox_attachments(msg):
                continue
            subj = str(email.header.make_header(email.header.decode_header(msg.get("Subject", "")))) or "RFQ email"
            frm = email.utils.parseaddr(msg.get("From", ""))[1]
            name = (re.sub(r"[^\w .-]+", " ", subj).strip()[:80] or "RFQ email") + ".eml"
            code, out = start({"files": [{"name": name, "data": base64.b64encode(raw).decode()}], "commercial": True},
                              {"e": "inbox: " + frm})
            if code == 200:
                rec = get_read(out["read"]["id"]) or out["read"]
                rec.update(source="inbox", subject=subj, sender=frm)
                _put(rec)
                started.append(rec["id"])
        _save(st_path, st)
    finally:
        if own:
            try:
                imap.logout()
            except Exception:
                pass
    return started


def _inbox_loop():
    every = max(30, int(os.environ.get("READER_IMAP_EVERY", "120") or 120))
    time.sleep(15)   # let the server finish starting
    while True:
        try:
            got = inbox_once()
            if got:
                print(f"reader: inbox started {len(got)} read(s)", flush=True)
        except Exception as err:   # keep watching; say why once per failure
            print("reader: inbox check failed:", str(err)[:200], flush=True)
        time.sleep(every)


if os.environ.get("READER_IMAP_HOST") and not globals().get("_INBOX_STARTED"):
    _INBOX_STARTED = True
    threading.Thread(target=_inbox_loop, daemon=True).start()


# ---------- counts for the portal: numbers only ----------
def stats(month=None, profile=""):
    month = month or dt.date.today().strftime("%Y-%m")
    rs = [r for r in reads(profile) if r["at"].startswith(month)]
    done = [r for r in rs if r["status"] == "done"]
    return {"month": month, "read": len(done), "questions": sum(r["questions"] for r in done),
            "itar": sum(1 for r in rs if r["status"] == "itar"), "minutes_per": MINUTES,
            "minutes_saved": len(done) * MINUTES}


def _report():
    if not os.environ.get("PORTAL_AGENT_KEY"):
        return
    today = dt.date.today().isoformat()
    rs = [r for r in reads() if r["at"].startswith(today)]
    done = [r for r in rs if r["status"] == "done"]
    itar = sum(1 for r in rs if r["status"] == "itar")
    q = sum(r["questions"] for r in done)
    try:
        import sys
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from report_counts import report
        report(done=len(done), caught=q + itar, by_type={"Question for customer": q, "ITAR stopped": itar})
    except (RuntimeError, urllib.error.URLError, TimeoutError, KeyError, ImportError) as err:
        print("reader: couldn't report counts:", err, flush=True)


# ---------- exports ----------
def xlsx(rec):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    res = rec["result"]
    f = {x["key"]: x["value"] for x in res["fields"]}
    wb = Workbook()
    ws = wb.active
    ws.title = "Quote sheet"
    head = PatternFill("solid", fgColor="130B5E")
    ws["A1"] = f"Drawing pre-read: {f.get('part_no', '')} rev {f.get('revision', '')}".strip()
    ws["A1"].font = Font(size=14, bold=True)
    left = sum(1 for q in res["questions"] if q.get("answer") in ("", None, WAIT))
    state = f"DRAFT, {left} question{'s' if left != 1 else ''} still open" if left else "FINAL, every question answered"
    ws["A2"] = f"{state} · {f.get('description', '')} · {f.get('customer', '')} · read {rec['at'][:16].replace('T', ' ')} · not priced"
    r = 4
    for i, h in enumerate(["Field", "Value", "Source", "Status"]):
        c = ws.cell(r, i + 1, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), head
    for x in res["fields"]:
        r += 1
        for i, v in enumerate([x["label"], x["value"], x["source"], "Answered" if x["status"] == "ok" and x.get("answered") else {"ok": "OK", "ask": "Ask", "missing": "Missing"}[x["status"]]]):
            ws.cell(r, i + 1, v).alignment = Alignment(wrap_text=True, vertical="top")
        if x["status"] != "ok":
            for i in range(4):
                ws.cell(r, i + 1).fill = PatternFill("solid", fgColor="FFF1DC")
    r += 2
    ws.cell(r, 1, "Route").font = Font(bold=True)
    r += 1
    for i, h in enumerate(["Op", "Operation", "Work center", "Setup hrs", "Run min / pc"]):
        c = ws.cell(r, i + 1, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), head
    for n, op in enumerate(res["route"], 1):
        r += 1
        for i, v in enumerate([f"{n * 10:03d}", op["operation"], op["work_center"]]):
            ws.cell(r, i + 1, v)
    if res["questions"]:
        r += 2
        ws.cell(r, 1, "Questions and answers").font = Font(bold=True)
        r += 1
        for i, h in enumerate(["Question", "Detail", "Answer", "From"]):
            c = ws.cell(r, i + 1, h)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head
        for q in res["questions"]:
            r += 1
            a = q.get("answer")
            who = "" if a in ("", None, WAIT, SKIP) else "Our assumption" if q.get("assumed") else "Confirmed"
            for i, v in enumerate([q["title"], q["detail"], {"": "OPEN", None: "OPEN", WAIT: "Waiting on the customer"}.get(a, a), who]):
                ws.cell(r, i + 1, v).alignment = Alignment(wrap_text=True, vertical="top")
            if a in ("", None, WAIT):
                for i in range(4):
                    ws.cell(r, i + 1).fill = PatternFill("solid", fgColor="FFF1DC")
    for col, wdt in zip("ABCDE", (22, 44, 22, 12, 13)):
        ws.column_dimensions[col].width = wdt
    if res.get("parts") or res.get("bom_check") or res.get("sheets"):
        wp = wb.create_sheet("Package")
        r = 1
        for title, headers, rows in (
                ("Sheets", ["Sheet", "Number", "Title", "Kind"],
                 [[x["sheet"], x["number"], x["title"], x["kind"]] for x in res.get("sheets", [])]),
                ("Parts", ["Part no.", "Description", "Qty", "Material", "Thickness", "Make / buy", "Sheet", "Route"],
                 [[x["part_no"], x["description"], x["qty"], x["material"], x["thickness"],
                   {"make": "Make", "buy": "Buy", "customer": "Customer supplied"}.get(x["source"], x["source"]),
                   x["sheet"] or "", x["route"]] for x in res.get("parts", [])]),
                ("Package check", ["Problem"], [[x] for x in res.get("bom_check", []) + res.get("failed", []) + [f"Settled: {x['text']} Answer: {x['answer']}" for x in res.get("bom_settled", [])]])):
            if not rows:
                continue
            wp.cell(r, 1, title).font = Font(bold=True, size=12)
            r += 1
            for i, h in enumerate(headers):
                c = wp.cell(r, i + 1, h)
                c.font, c.fill = Font(bold=True, color="FFFFFF"), head
            for row in rows:
                r += 1
                for i, v in enumerate(row):
                    wp.cell(r, i + 1, v).alignment = Alignment(wrap_text=True, vertical="top")
            r += 2
        for col, wdt in zip("ABCDEFGH", (16, 34, 8, 18, 12, 16, 8, 34)):
            wp.column_dimensions[col].width = wdt
    if res.get("checks"):
        wc = wb.create_sheet("Design checks")
        for i, h in enumerate(["Check", "Finding", "Sheets", "Result"]):
            c = wc.cell(1, i + 1, h)
            c.font, c.fill = Font(bold=True, color="FFFFFF"), head
        for n, x in enumerate(res["checks"], 2):
            for i, v in enumerate([x["check"], x["finding"], ", ".join(map(str, x.get("sheets") or ([x["sheet"]] if x.get("sheet") else []))),
                                   {"ok": "Clear", "settled": "Settled: " + x.get("answer", "")}.get(x["status"], "Check")]):
                wc.cell(n, i + 1, v).alignment = Alignment(wrap_text=True, vertical="top")
        for col, wdt in zip("ABCD", (20, 80, 12, 10)):
            wc.column_dimensions[col].width = wdt
    wi = wb.create_sheet("ERP import")
    rows = import_rows(rec)
    for i, h in enumerate(IMPORT_COLS):
        c = wi.cell(1, i + 1, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), head
    for n, row in enumerate(rows, 2):
        for i, v in enumerate(row):
            wi.cell(n, i + 1, v)
    for i in range(len(IMPORT_COLS)):
        wi.column_dimensions[chr(65 + i)].width = 16
    out = _path("reads", rec["id"], "quote-sheet.xlsx")
    wb.save(out)
    return out


# One row per part per operation: the shape most job-shop ERPs (JobBOSS, E2, ProShop, Global Shop) map on import.
IMPORT_COLS = ["Level", "Part No", "Rev", "Description", "Parent", "Qty Per", "Make/Buy", "Material", "Thickness",
               "Op Seq", "Operation", "Work Center", "Setup Hrs", "Run Min/Pc", "Customer", "Quote Due", "Release Qty",
               "Annual Qty", "Notes"]


def import_rows(rec):
    res = rec["result"]
    f = {x["key"]: x["value"] for x in res["fields"]}
    top = f.get("part_no") or rec.get("name", "")
    common = [f.get("customer", ""), f.get("due_date") or res.get("due", ""), f.get("release_qty", ""), f.get("annual_qty", "")]
    rows = []
    ops = res.get("route") or [{"operation": "", "work_center": ""}]
    for n, op in enumerate(ops, 1):
        rows.append([0, top, f.get("revision", ""), f.get("description", ""), "", 1, "Make", f.get("material", ""),
                     f.get("thickness", ""), n * 10, op["operation"], op["work_center"], "", ""] + common
                    + ["Open questions: %d" % sum(1 for q in res.get("questions", []) if q.get("answer") in ("", None, WAIT)) if n == 1 else ""])
    for p in res.get("parts", []):
        if _norm(p["part_no"]) == _norm(top):
            continue
        mb = {"make": "Make", "buy": "Buy", "customer": "Customer supplied"}.get(p["source"], p["source"])
        chain = [x.strip() for x in re.split(r">|->|,", p.get("route") or "") if x.strip()] if p["source"] == "make" else []
        for n, op in enumerate(chain or [""], 1):
            rows.append([1, p["part_no"], p.get("rev", ""), p["description"], top, p["qty"], mb, p["material"], p["thickness"],
                         n * 10 if op else "", op, "", "", ""] + common + [""])
    return rows


def import_csv(rec):
    import csv
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(IMPORT_COLS)
    w.writerows(import_rows(rec))
    out = _path("reads", rec["id"], "erp-import.csv")
    with open(out, "w", encoding="utf-8", newline="") as fh:
        fh.write(buf.getvalue())
    return out


# ---------- pages ----------
def handle(method, path, data, person):
    if method == "POST" and path == "/read":
        code, obj = start(data, person)
        return "json", code, obj
    q = dict(x.partition("=")[::2] for x in path.partition("?")[2].split("&") if x)
    prof = _profile(q.get("profile") or (data or {}).get("profile"))
    path = path if method == "POST" or "/image" in path else path.partition("?")[0]
    if method == "GET" and path == "/reads":
        return "json", 200, {"reads": reads(prof)[:200]}
    if method == "GET" and path == "/stats":
        return "json", 200, stats(profile=prof)
    if method == "GET" and path == "/profiles":
        return "json", 200, {"profiles": [{"id": k, "name": v["name"]} for k, v in PROFILES.items()]}
    if path.partition("?")[0] == "/shop":
        if method == "POST":
            s = data.get("shop")
            if not isinstance(s, dict):
                return "json", 400, {"error": "bad shop setup"}
            s = {k: s.get(k, EXAMPLE_SHOP[k]) for k in ("machines", "materials", "outside", "standards")}
            s["example"] = bool(data.get("example", False))
            _save(_path(f"shop-{prof}.json" if prof else "shop.json"), s)
            return "json", 200, {"shop": s}
        return "json", 200, {"shop": shop(prof)}
    path, _, query = path.partition("?")
    m = re.fullmatch(r"/reads/([0-9a-f]{12})(?:/(image|xlsx|csv|field|answer|route))?", path)
    if not m:
        return "json", 404, {"error": "not found"}
    rec = get_read(m.group(1))
    if not rec:
        return "json", 404, {"error": "That read is gone."}
    what = m.group(2)
    if what is None:
        if rec.get("status") == "done" and "base" not in rec:      # read before answers updated the sheet
            with EDIT_LOCK:
                rec = get_read(rec["id"])
                _put(settle(rec))
        return "json", 200, {"read": _public(rec), "history": history(rec)}
    if what == "image":
        sm = re.search(r"(?:^|&)sheet=(\d+)", query)
        png = _path("reads", rec["id"], f"s{int(sm.group(1)):02d}.png" if sm else "page.png")
        return ("file", png, "image/png") if os.path.exists(png) else ("json", 404, {"error": "no image"})
    if rec.get("status") != "done":
        return "json", 409, {"error": "The read isn't finished."}
    if what == "xlsx":
        f = {x["key"]: x["value"] for x in rec["result"]["fields"]}
        name = re.sub(r"[^\w.-]+", "-", f"{f.get('part_no') or 'drawing'}-rev-{f.get('revision') or 'x'}-quote-sheet.xlsx")
        return "file", xlsx(rec), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", name
    if what == "csv":
        f = {x["key"]: x["value"] for x in rec["result"]["fields"]}
        name = re.sub(r"[^\w.-]+", "-", f"{f.get('part_no') or 'drawing'}-rev-{f.get('revision') or 'x'}-erp-import.csv")
        return "file", import_csv(rec), "text/csv", name
    if what in ("field", "answer", "route") and method == "POST":
        with EDIT_LOCK:
            rec = get_read(rec["id"])
            code, err = _change(rec, what, data, person)
            if err:
                return "json", code, {"error": err}
            _put(rec)
        return "json", 200, {"read": _public(rec)}
    return "json", 404, {"error": "not found"}


# chat_server's plugin contract: no chat tools of its own (the reader works through its pages).
TOOLS = []
BRIEF = "You are the drawing reader. People use the Read drawing page to upload drawings; in chat, answer questions about how it works."


def run(name, args):   # plugin contract (no chat tools)
    return "No tools."
