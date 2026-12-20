"""Drawing reader: an AI estimator's first read of a sheet metal drawing.

Plugin for chat_server.py (set AGENT_TOOLS=~/drawing_reader.py). Runs on the
client's own agent computer. Drawings, quote sheets and shop setup are kept
here in AGENT_DATA_DIR/reader/ and never sent to Calstead. Calstead's portal
only gets daily counts: drawings read, questions found, ITAR files stopped.

Pages (all need a signed-in portal session, see chat_server.py):
  POST /x/read                {name, type, data (base64), commercial: true}   start a read
  GET  /x/reads               recent reads (newest first)
  GET  /x/reads/<id>          one read: status, steps, result
  GET  /x/reads/<id>/image    the drawing as the PNG Claude read (boxes are in its pixels)
  GET  /x/reads/<id>/xlsx     the quote sheet as an Excel file
  POST /x/reads/<id>/field    {key, value}   an estimator's correction
  POST /x/reads/<id>/answer   {index, answer}   answer to an open question
  GET  /x/shop, POST /x/shop  the shop setup the reader checks drawings against
  GET  /x/stats               this month's counts

Export-control rule: a file whose name or text layer carries an ITAR or EAR
marking is stopped before any AI sees it, and is deleted. Image files have no
text layer, so the person must confirm the drawing is commercial work, and the
reader still stops and deletes the result if it finds a marking while reading.

Settings (environment): ANTHROPIC_API_KEY, READER_MODEL (default claude-opus-5-5),
AGENT_DATA_DIR, and the portal settings used by report_counts.
Needs pdftoppm (poppler-utils) for PDFs and Pillow; openpyxl for Excel export.
"""
import base64
import datetime as dt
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
import zlib

DIR = os.path.join(os.path.expanduser(os.environ.get("AGENT_DATA_DIR", "~/.agent-chat")), "reader")
LOCK = threading.Lock()
MAX_BYTES = 30_000_000
MINUTES = int(os.environ.get("READER_MINUTES_SAVED", "23"))   # estimator time one first read saves
STEPS = ["Export-control check", "Prepare the drawing", "Read the drawing", "Check against your shop", "Quote sheet ready"]
MARKINGS = re.compile(r"\bITAR\b|\bEAR\s*99\b|\bEAR[- ]controlled\b|export[- ]controlled|22\s*CFR\s*12[0-9]|15\s*CFR\s*7[3-9][0-9]"
                      r"|International Traffic in Arms|Export Administration Regulations|ECCN\s*[0-9][A-E][0-9]", re.I)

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

FIELDS = [("part_no", "Part no."), ("revision", "Revision"), ("description", "Description"), ("customer", "Customer"),
          ("material", "Material"), ("thickness", "Thickness"), ("flat_size", "Flat blank"), ("bends", "Bends"),
          ("bend_radius", "Bend radius"), ("holes", "Holes"), ("forms", "Forms / louvers"), ("hardware", "Hardware"),
          ("welds", "Welds"), ("finish", "Finish"), ("tolerances", "Tolerances"), ("quantity", "Quantity")]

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
    },
}

PROMPT = """You are the first-read estimator at a sheet metal fabrication shop. Read this customer drawing
the way an experienced estimator would before quoting. Never price anything.

Report each of these fields once, using exactly these keys: {keys}.
- value: short, shop-style, e.g. "AL 5052-H32", "0.090 in", "18.62 x 12.40 in", "2 x 90 deg up, 1.50 flange".
  Use "" when the drawing does not show it.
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


def shop():
    return _load(_path("shop.json"), EXAMPLE_SHOP)


def get_read(rid):
    return _load(_path("reads", rid, "read.json"), None) if re.fullmatch(r"[0-9a-f]{12}", rid or "") else None


def _put(rec):
    with LOCK:
        _save(_path("reads", rec["id"], "read.json"), rec)


def reads():
    root = _path("reads")
    out = []
    for rid in os.listdir(root) if os.path.isdir(root) else []:
        r = get_read(rid)
        if r:
            out.append(_summary(r))
    return sorted(out, key=lambda r: r["at"], reverse=True)


def _summary(r):
    res = r.get("result") or {}
    f = {x["key"]: x["value"] for x in res.get("fields", [])}
    return {"id": r["id"], "at": r["at"], "name": r["name"], "status": r["status"], "by": r.get("by", ""),
            "part_no": f.get("part_no", ""), "revision": f.get("revision", ""), "description": f.get("description", ""),
            "customer": f.get("customer", ""), "material": " / ".join(x for x in (f.get("material", ""), f.get("thickness", "")) if x),
            "quantity": f.get("quantity", ""), "questions": len(res.get("questions", [])),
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


def marking(name, raw, ctype):
    hit = MARKINGS.search(name or "")
    if hit:
        return f'file name: "{hit.group(0)}"'
    if ctype == "application/pdf":
        hit = MARKINGS.search(pdf_text(raw))
        if hit:
            return f'drawing text: "{hit.group(0)}"'
    return ""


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


def prepare(folder, src, ctype):
    from PIL import Image
    out = os.path.join(folder, "page.png")
    pages = 1
    if ctype == "application/pdf":
        info = subprocess.run(["pdfinfo", src], capture_output=True, text=True, timeout=60) if shutil.which("pdfinfo") else None
        m = re.search(r"Pages:\s+(\d+)", info.stdout if info else "")
        pages = int(m.group(1)) if m else 1
        subprocess.run(["pdftoppm", "-r", "200", "-png", "-f", "1", "-l", "1", "-singlefile", src, os.path.join(folder, "raw")],
                       check=True, capture_output=True, timeout=120)
        src = os.path.join(folder, "raw.png")
    im = Image.open(src)
    im = im.convert("RGB") if im.mode not in ("RGB", "L") else im
    w, h = resized_size(*im.size)
    if (w, h) != im.size:
        im = im.resize((w, h), Image.LANCZOS)
    im.save(out, optimize=False)
    if src.endswith("raw.png"):
        os.remove(src)
    return out, w, h, pages


# ---------- the read ----------
def call_claude(png, w, h):
    with open(png, "rb") as f:
        b64 = base64.b64encode(f.read()).decode()
    payload = {
        "model": os.environ.get("READER_MODEL", "claude-opus-5-5"),
        "max_tokens": 16000,
        "output_config": {"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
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
    with urllib.request.urlopen(req, timeout=600) as resp:
        msg = json.loads(resp.read())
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


def _read_job(rid):
    rec = get_read(rid)
    folder = _path("reads", rid)
    t0 = time.time()

    def step(i, status="running", **kw):
        rec.update(kw, step=i, status=status)
        _put(rec)

    try:
        step(1)
        png, w, h, pages = prepare(folder, os.path.join(folder, rec["file"]), rec["type"])
        step(2, w=w, h=h, pages=pages)
        res = call_claude(png, w, h)
        if res.get("export_marking_found"):
            _stop(rec, folder, "drawing: " + (res.get("export_marking_text") or "export-control marking")[:120])
            return
        step(3)
        res = _clean(res, w, h)
        res["shop_example"] = bool(shop().get("example"))
        step(4, status="done", result=res, seconds=round(time.time() - t0))
    except Exception as err:   # report the failure on the page; the person can try again
        step(rec.get("step", 0), status="failed", error=str(err)[:300])
    finally:
        _report()


def _stop(rec, folder, why):
    """Export-controlled: delete the drawing and anything read from it. Keep only the fact."""
    for n in os.listdir(folder):
        if n != "read.json":
            os.remove(os.path.join(folder, n))
    rec.update(status="itar", reason=why, result=None, file=None)
    _put(rec)


def start(data, person):
    name = os.path.basename(str(data.get("name", "drawing")))[:120] or "drawing"
    ctype = str(data.get("type", ""))
    ext = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "image/tiff": ".tif"}.get(ctype)
    if not ext:
        return 400, {"error": "Send a PDF, PNG, JPG or TIF drawing."}
    if data.get("commercial") is not True:
        return 400, {"error": "Confirm the drawing is commercial work, not ITAR or export-controlled."}
    try:
        raw = base64.b64decode(str(data.get("data", "")), validate=True)
    except ValueError:
        return 400, {"error": "That file couldn't be read."}
    if not raw or len(raw) > MAX_BYTES:
        return 400, {"error": "Drawings can be up to 30 MB."}
    rid = secrets.token_hex(6)
    folder = _path("reads", rid)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    rec = {"id": rid, "at": dt.datetime.now().isoformat(timespec="seconds"), "name": name, "type": ctype,
           "by": person.get("e", ""), "status": "running", "step": 0, "file": "drawing" + ext}
    hit = marking(name, raw, ctype)
    if hit:
        rec.update(status="itar", reason=hit, file=None)
        _put(rec)
        _report()
        return 200, {"read": rec}
    with open(os.path.join(folder, rec["file"]), "wb") as f:
        f.write(raw)
    _put(rec)
    threading.Thread(target=_read_job, args=(rid,), daemon=True).start()
    return 200, {"read": rec}


# ---------- counts for the portal: numbers only ----------
def stats(month=None):
    month = month or dt.date.today().strftime("%Y-%m")
    rs = [r for r in reads() if r["at"].startswith(month)]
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
    ws["A2"] = f"{f.get('description', '')} · {f.get('customer', '')} · read {rec['at'][:16].replace('T', ' ')} · not priced"
    r = 4
    for i, h in enumerate(["Field", "Value", "Source", "Status"]):
        c = ws.cell(r, i + 1, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), head
    for x in res["fields"]:
        r += 1
        for i, v in enumerate([x["label"], x["value"], x["source"], {"ok": "OK", "ask": "Ask", "missing": "Missing"}[x["status"]]]):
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
        ws.cell(r, 1, "Questions for the customer").font = Font(bold=True)
        for q in res["questions"]:
            r += 1
            ws.cell(r, 1, q["title"])
            ws.cell(r, 2, q["detail"] + (f"  Answer: {q['answer']}" if q.get("answer") else ""))
    for col, wdt in zip("ABCDE", (22, 44, 22, 12, 13)):
        ws.column_dimensions[col].width = wdt
    out = _path("reads", rec["id"], "quote-sheet.xlsx")
    wb.save(out)
    return out


# ---------- pages ----------
def handle(method, path, data, person):
    if method == "POST" and path == "/read":
        code, obj = start(data, person)
        return "json", code, obj
    if method == "GET" and path == "/reads":
        return "json", 200, {"reads": reads()[:200]}
    if method == "GET" and path == "/stats":
        return "json", 200, stats()
    if path == "/shop":
        if method == "POST":
            s = data.get("shop")
            if not isinstance(s, dict):
                return "json", 400, {"error": "bad shop setup"}
            s = {k: s.get(k, EXAMPLE_SHOP[k]) for k in ("machines", "materials", "outside", "standards")}
            s["example"] = bool(data.get("example", False))
            _save(_path("shop.json"), s)
            return "json", 200, {"shop": s}
        return "json", 200, {"shop": shop()}
    m = re.fullmatch(r"/reads/([0-9a-f]{12})(?:/(image|xlsx|field|answer))?", path)
    if not m:
        return "json", 404, {"error": "not found"}
    rec = get_read(m.group(1))
    if not rec:
        return "json", 404, {"error": "That read is gone."}
    what = m.group(2)
    if what is None:
        return "json", 200, {"read": rec}
    if what == "image":
        png = _path("reads", rec["id"], "page.png")
        return ("file", png, "image/png") if os.path.exists(png) else ("json", 404, {"error": "no image"})
    if rec.get("status") != "done":
        return "json", 409, {"error": "The read isn't finished."}
    if what == "xlsx":
        f = {x["key"]: x["value"] for x in rec["result"]["fields"]}
        name = re.sub(r"[^\w.-]+", "-", f"{f.get('part_no') or 'drawing'}-rev-{f.get('revision') or 'x'}-quote-sheet.xlsx")
        return "file", xlsx(rec), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", name
    if what == "field":
        for x in rec["result"]["fields"]:
            if x["key"] == data.get("key"):
                x.update(value=str(data.get("value", ""))[:300], edited=True, status="ok")
                _put(rec)
                return "json", 200, {"read": rec}
        return "json", 404, {"error": "no such field"}
    if what == "answer":
        qs = rec["result"]["questions"]
        i = data.get("index")
        if not isinstance(i, int) or not 0 <= i < len(qs):
            return "json", 404, {"error": "no such question"}
        qs[i]["answer"] = str(data.get("answer", ""))[:300]
        for x in rec["result"]["fields"]:
            if x["key"] == qs[i]["key"] and qs[i]["answer"] != "Ask customer":
                x.update(value=qs[i]["answer"], status="ok", edited=True)
        _put(rec)
        return "json", 200, {"read": rec}
    return "json", 404, {"error": "not found"}


# chat_server's plugin contract: no chat tools of its own (the reader works through its pages).
TOOLS = []
BRIEF = "You are the drawing reader. People use the Read drawing page to upload drawings; in chat, answer questions about how it works."


def run(name, args):   # plugin contract (no chat tools)
    return "No tools."
