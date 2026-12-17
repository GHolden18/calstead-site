"""Themed slide decks for a Calstead AI employee. Runs on the agent's own computer.

The model fills in a short deck plan (title, theme, slides). This file lays it out
once and draws it twice from the same layout: a real PowerPoint file (python-pptx)
and PNG previews (Pillow) for the portal. Both stay on this computer.

    pip install python-pptx    (brings Pillow and lxml)
"""
import os
import re
import shutil
import tempfile
import zipfile

from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Pt

W, H = 13.333, 7.5          # inches, 16:9
PX = 96                     # preview pixels per inch (1280 x 720)

THEMES = {
    "calstead": {"bg": "#14101F", "text": "#F4F0FA", "accent": "#9B6BFF", "muted": "#B9AECF", "panel": "#221B33", "serif": False},
    "clean":    {"bg": "#FFFFFF", "text": "#1C1C1E", "accent": "#2563EB", "muted": "#5B6470", "panel": "#F1F4F9", "serif": False},
    "warm":     {"bg": "#FBF6EE", "text": "#2B2118", "accent": "#C2410C", "muted": "#7A6A5A", "panel": "#F2E8DA", "serif": True},
    "forest":   {"bg": "#0F1F1A", "text": "#EEF5F0", "accent": "#34D399", "muted": "#A7C4B5", "panel": "#183029", "serif": False},
    "steel":    {"bg": "#F3F4F6", "text": "#111827", "accent": "#0F766E", "muted": "#4B5563", "panel": "#E5E7EB", "serif": False},
}
LAYOUTS = ("title", "section", "bullets", "two_column", "big_number", "quote")

# The tool the model calls. Kept here so the deck and its description never drift apart.
TOOL = {
    "name": "make_deck",
    "description": (
        "Make a themed PowerPoint deck the person can download, with slide previews shown in the chat. "
        "Use it when they ask for slides, a deck or a presentation. Keep each slide short: a title and at most "
        "6 bullets of under 15 words. Use 4 to 12 slides unless they ask otherwise. Themes: calstead (dark purple), "
        "clean (white and blue), warm (cream, serif), forest (dark green), steel (light grey and teal). "
        "Pass accent as a hex color to match their brand. If the person attached a PowerPoint template (.pptx or .potx) "
        "and wants it used, pass its file id as template_file_id: the deck then uses that template's layouts, colors and fonts."),
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "subtitle": {"type": "string"},
            "theme": {"type": "string", "enum": list(THEMES)},
            "accent": {"type": "string", "description": "optional hex color like #1D4ED8"},
            "template_file_id": {"type": "string", "description": "optional: id of an attached .pptx or .potx to use as the template"},
            "slides": {"type": "array", "items": {"type": "object", "properties": {
                "layout": {"type": "string", "enum": list(LAYOUTS)},
                "title": {"type": "string"},
                "bullets": {"type": "array", "items": {"type": "string"}},
                "left": {"type": "array", "items": {"type": "string"}, "description": "two_column only"},
                "right": {"type": "array", "items": {"type": "string"}, "description": "two_column only"},
                "left_title": {"type": "string"}, "right_title": {"type": "string"},
                "number": {"type": "string", "description": "big_number only, e.g. 42% or $1.2M"},
                "caption": {"type": "string"},
                "quote": {"type": "string"}, "by": {"type": "string"},
                "notes": {"type": "string", "description": "speaker notes"},
            }, "required": ["layout"]}},
        },
        "required": ["title", "theme", "slides"],
    },
}


def _hex(c, fallback):
    return c if isinstance(c, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c) else fallback


def theme_for(plan):
    t = dict(THEMES.get(plan.get("theme"), THEMES["clean"]))
    t["accent"] = _hex(plan.get("accent"), t["accent"])
    return t


# ---------- fonts for measuring and previews ----------
_FONT_DIRS = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts")]
_font_cache = {}


def _font_file(serif, bold):
    want = ("DejaVuSerif" if serif else "DejaVuSans") + ("-Bold" if bold else "") + ".ttf"
    for d in _FONT_DIRS:
        for root, _, files in os.walk(d):
            if want in files:
                return os.path.join(root, want)
    return None


def font(size_pt, serif=False, bold=False):
    px = max(8, round(size_pt / 72 * PX))
    key = (px, serif, bold)
    if key not in _font_cache:
        f = _font_file(serif, bold)
        _font_cache[key] = ImageFont.truetype(f, px) if f else ImageFont.load_default(px)
    return _font_cache[key]


def wrap(text, size_pt, width_in, serif=False, bold=False):
    f, lines, cur = font(size_pt, serif, bold), [], ""
    for word in str(text).split():
        trial = (cur + " " + word).strip()
        if cur and f.getlength(trial) > width_in * PX:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + [cur] if cur else lines or [""]


def fit(items, width_in, height_in, sizes=(28, 26, 24, 22, 20, 18, 16), serif=False, gap=0.55):
    """Largest size at which the bullet list fits the box."""
    for s in sizes:
        lines = sum(len(wrap(i, s, width_in, serif)) for i in items)
        if lines * s * 1.25 / 72 + len(items) * gap * s / 72 <= height_in:
            return s
    return sizes[-1]


# ---------- layout: a list of shapes in inches ----------
def _clip(items, n=8, chars=200):
    return [str(i)[:chars] for i in (items or []) if str(i).strip()][:n]


def layout(slide, t, number, total):
    """Return shapes: ("rect", x, y, w, h, color) or ("text", x, y, w, h, paras, opts)."""
    kind = slide.get("layout") if slide.get("layout") in LAYOUTS else "bullets"
    sf = t["serif"]
    out = [("rect", 0, 0, W, H, t["bg"])]
    title = str(slide.get("title") or "")[:140]

    def txt(x, y, w, h, paras, **o):
        out.append(("text", x, y, w, h, paras, o))

    def heading(y=0.75, size=36):
        lines = wrap(title, size, W - 1.6, sf, True)
        if len(lines) > 2:
            size = 30
            lines = wrap(title, size, W - 1.6, sf, True)
        txt(0.8, y, W - 1.6, 1.5, [[(title, t["text"])]], size=size, bold=True, serif=sf)
        out.append(("rect", 0.8, y + min(len(lines), 2) * size * 1.25 / 72 + 0.25, 0.9, 0.08, t["accent"]))

    def bullet_box(items, x, y, w, h):
        if not items:
            return
        s = fit(items, w - 0.45, h, serif=sf)
        txt(x, y, w, h, [[("■  ", t["accent"], 0.6), (i, t["text"])] for i in items], size=s, serif=sf, space=s * 0.55)

    if kind == "title":
        out.append(("rect", 0, 0, 0.35, H, t["accent"]))
        txt(1.2, 2.2, W - 2.4, 2.4, [[(title, t["text"])]], size=48 if len(title) < 50 else 40, bold=True, serif=sf, anchor="bottom")
        if slide.get("caption"):
            txt(1.2, 4.8, W - 2.4, 1.2, [[(str(slide["caption"])[:200], t["muted"])]], size=22, serif=sf)
    elif kind == "section":
        out[0] = ("rect", 0, 0, W, H, t["accent"])
        txt(1.2, 2.6, W - 2.4, 2.2, [[(title, "#FFFFFF")]], size=44, bold=True, serif=sf, anchor="middle")
        if slide.get("caption"):
            txt(1.2, 4.9, W - 2.4, 1.0, [[(str(slide["caption"])[:160], "#FFFFFF")]], size=20, serif=sf)
    elif kind == "two_column":
        heading()
        for i, side in enumerate(("left", "right")):
            x = 0.8 + i * ((W - 1.6) / 2 + 0.2)
            w = (W - 1.6) / 2 - 0.2
            out.append(("rect", x, 2.65, w, 4.2, t["panel"]))
            head = str(slide.get(side + "_title") or "")[:60]
            y = 2.9
            if head:
                txt(x + 0.3, y, w - 0.6, 0.6, [[(head, t["accent"])]], size=20, bold=True, serif=sf)
                y += 0.75
            bullet_box(_clip(slide.get(side), 6, 140), x + 0.3, y, w - 0.6, 6.6 - y)
    elif kind == "big_number":
        heading()
        txt(0.8, 2.6, W - 1.6, 2.4, [[(str(slide.get("number") or "")[:16], t["accent"])]], size=110, bold=True, serif=sf, anchor="middle")
        if slide.get("caption"):
            txt(0.8, 5.1, W - 1.6, 1.6, [[(str(slide["caption"])[:220], t["muted"])]], size=24, serif=sf)
    elif kind == "quote":
        out.append(("rect", 0.8, 1.5, 0.12, 3.6, t["accent"]))
        q = str(slide.get("quote") or title)[:400]
        txt(1.3, 1.4, W - 2.6, 3.9, [[("“" + q + "”", t["text"])]], size=fit([q], W - 2.6, 3.6, (36, 32, 28, 24, 22), sf, 0), serif=True, anchor="middle")
        if slide.get("by"):
            txt(1.3, 5.5, W - 2.6, 0.8, [[("— " + str(slide["by"])[:100], t["muted"])]], size=20, serif=sf)
    else:
        heading()
        bullet_box(_clip(slide.get("bullets")), 0.8, 2.7, W - 1.6, 4.2)
    if kind not in ("title", "section"):
        txt(W - 2.0, H - 0.6, 1.2, 0.4, [[(f"{number} / {total}", t["muted"])]], size=12, align="right", serif=sf)
    return out


# ---------- the two renderers ----------
def _rgb(h):
    return RGBColor.from_string(h.lstrip("#").upper())


def _pptx(plan, shapes_per_slide, path):
    prs = Presentation()
    prs.slide_width, prs.slide_height = Emu(int(W * 914400)), Emu(int(H * 914400))
    blank = prs.slide_layouts[6]
    font_name = "Georgia" if theme_for(plan)["serif"] else "Calibri"
    for slide_plan, shapes in zip(plan["slides"], shapes_per_slide):
        s = prs.slides.add_slide(blank)
        for sh in shapes:
            x, y, w, h = (Emu(int(v * 914400)) for v in sh[1:5])
            if sh[0] == "rect":
                r = s.shapes.add_shape(1, x, y, w, h)
                r.fill.solid()
                r.fill.fore_color.rgb = _rgb(sh[5])
                r.line.fill.background()
                r.shadow.inherit = False
                continue
            paras, o = sh[5], sh[6]
            tb = s.shapes.add_textbox(x, y, w, h)
            tf = tb.text_frame
            tf.word_wrap = True
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            tf.vertical_anchor = {"bottom": MSO_ANCHOR.BOTTOM, "middle": MSO_ANCHOR.MIDDLE}.get(o.get("anchor"), MSO_ANCHOR.TOP)
            for i, runs in enumerate(paras):
                p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                p.alignment = PP_ALIGN.RIGHT if o.get("align") == "right" else PP_ALIGN.LEFT
                if o.get("space") and i:
                    p.space_before = Pt(o["space"])
                for run in runs:
                    r = p.add_run()
                    r.text = run[0]
                    r.font.size = Pt(o["size"] * (run[2] if len(run) > 2 else 1))
                    r.font.bold = bool(o.get("bold"))
                    r.font.color.rgb = _rgb(run[1])
                    r.font.name = "Georgia" if o.get("serif") else font_name
        if slide_plan.get("notes"):
            s.notes_slide.notes_text_frame.text = str(slide_plan["notes"])[:3000]
    prs.save(path)


def _png(shapes, path, scale=1.0):
    img = Image.new("RGB", (int(W * PX), int(H * PX)), "#FFFFFF")
    d = ImageDraw.Draw(img)
    for sh in shapes:
        x, y, w, h = (v * PX for v in sh[1:5])
        if sh[0] == "rect":
            d.rectangle([x, y, x + w - 1, y + h - 1], fill=sh[5])
            continue
        paras, o = sh[5], sh[6]
        size, sf, bold = o["size"], o.get("serif", False), o.get("bold", False)
        lh = size / 72 * PX * 1.2
        rows = []   # (dy, [(x_off, text, color, font)])
        cy = 0
        for i, runs in enumerate(paras):
            if i and o.get("space"):
                cy += o["space"] / 72 * PX
            lead = runs[0] if len(runs) > 1 else None
            body = runs[-1]
            lead_w = 0
            if lead:
                lf = font(size * (lead[2] if len(lead) > 2 else 1), sf, bold)
                lead_w = font(size, sf, bold).getlength(lead[0])
            lines = wrap(body[0], size, (w - lead_w) / PX, sf, bold)
            for j, line in enumerate(lines):
                parts = []
                if lead and j == 0:
                    parts.append((0, lead[0], lead[1], lf, size * 0.2 / 72 * PX))
                parts.append((lead_w, line, body[1], font(size, sf, bold), 0))
                rows.append((cy, parts))
                cy += lh
        top = y if o.get("anchor") not in ("bottom", "middle") else (y + h - cy if o["anchor"] == "bottom" else y + (h - cy) / 2)
        for dy, parts in rows:
            for xo, text, color, f, extra in parts:
                tx = x + xo
                if o.get("align") == "right":
                    tx = x + w - f.getlength(text)
                d.text((tx, top + dy + extra), text, fill=color, font=f)
    if scale != 1:
        img = img.resize((int(img.width * scale), int(img.height * scale)), Image.LANCZOS)
    img.save(path)


# ---------- the client's own template ----------
_NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}


def _open_template(path):
    """python-pptx opens .pptx; a .potx only differs in one content type, so copy and relabel it."""
    if not path.lower().endswith(".potx"):
        return Presentation(path)
    tmp = tempfile.NamedTemporaryFile(suffix=".pptx", delete=False)
    tmp.close()
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp.name, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "[Content_Types].xml":
                data = data.replace(b"presentationml.template.main+xml", b"presentationml.presentation.main+xml")
            zout.writestr(item, data)
    try:
        return Presentation(tmp.name)
    finally:
        os.unlink(tmp.name)


def template_theme(path):
    """Colors and font from the template's theme, so the previews look like the real thing."""
    from lxml import etree
    t = dict(THEMES["clean"])
    try:
        with zipfile.ZipFile(path) as z:
            name = next(n for n in sorted(z.namelist()) if re.fullmatch(r"ppt/theme/theme\d+\.xml", n))
            root = etree.fromstring(z.read(name))
    except (StopIteration, zipfile.BadZipFile, etree.XMLSyntaxError, KeyError):
        return t

    def color(tag):
        el = root.find(f".//a:clrScheme/a:{tag}", _NS)
        if el is None:
            return None
        c = el.find("a:srgbClr", _NS)
        if c is not None:
            return "#" + c.get("val")
        c = el.find("a:sysClr", _NS)
        return "#" + c.get("lastClr") if c is not None and c.get("lastClr") else None

    t["text"] = color("dk1") or t["text"]
    t["bg"] = color("lt1") or t["bg"]
    t["accent"] = color("accent1") or t["accent"]
    t["muted"] = color("dk2") or t["muted"]
    t["panel"] = color("lt2") or t["panel"]
    font_el = root.find(".//a:majorFont/a:latin", _NS)
    t["serif"] = bool(font_el is not None and re.search(r"georgia|times|garamond|serif|cambria|baskerville", font_el.get("typeface", ""), re.I))
    return t


_TITLE_TYPES = ("TITLE", "CENTER_TITLE")
_BODY_TYPES = ("BODY", "SUBTITLE", "OBJECT")


def _ph_type(ph):
    return str(ph.placeholder_format.type).split(".")[-1].split(" ")[0]


def _parts(container):
    """(title placeholder, body placeholders in reading order) of a layout or slide."""
    phs = list(container.placeholders)
    title = next((p for p in phs if _ph_type(p) in _TITLE_TYPES), None)
    bodies = [p for p in phs if _ph_type(p) in _BODY_TYPES]
    bodies.sort(key=lambda p: ((p.left or 0) // 914400, p.top or 0))   # column by column, top to bottom
    return title, bodies


def _pick_layouts(prs):
    """Find the template's layouts by name first, then by what placeholders they have."""
    lays = []
    for lay in prs.slide_layouts:
        t, bodies = _parts(lay)
        lays.append((lay, lay.name.lower(), t is not None, len(bodies)))

    def find(name_re, test):
        for lay, name, has_t, nb in lays:
            if has_t and re.search(name_re, name) and test(nb):
                return lay
        for lay, name, has_t, nb in lays:
            if has_t and test(nb) and not re.search(r"image|picture|closing|end", name):
                return lay
        return None
    body = find(r"content|text|bullet", lambda nb: nb == 1)
    title = find(r"title slide|cover|^.*\btitle$", lambda nb: nb >= 1) or body
    pick = {
        "title": title,
        "bullets": body,
        "two_column": find(r"two|comparison|column", lambda nb: nb >= 2) or body,
        "section": find(r"section|divider", lambda nb: nb >= 0) or title,
        "only": find(r"title only", lambda nb: nb == 0) or body,
    }
    if not pick["bullets"]:
        raise ValueError("that template has no layout with a title and a text box")
    return pick


def _fill(ph, lines):
    tf = ph.text_frame
    tf.clear()
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = line


def _pptx_from_template(plan, template, path):
    prs = _open_template(template)
    # Drop any example slides the template came with; keep its layouts.
    ids = prs.slides._sldIdLst
    for sid in list(ids):
        prs.part.drop_rel(sid.rId)
        ids.remove(sid)
    t = template_theme(template)
    lays = _pick_layouts(prs)
    W_, H_ = prs.slide_width, prs.slide_height
    for sp in plan["slides"]:
        kind = sp.get("layout") if sp.get("layout") in LAYOUTS else "bullets"
        lay = lays[{"big_number": "only", "quote": "only"}.get(kind, kind)]
        s = prs.slides.add_slide(lay)
        title_ph, bodies = _parts(s)
        if title_ph is not None and kind != "quote":
            title_ph.text = str(sp.get("title") or "")[:140]
        if kind in ("title", "section"):
            if bodies and sp.get("caption"):
                bodies[-1].text = str(sp["caption"])[:200]
        elif kind == "two_column":
            cols = [(str(sp.get(x + "_title") or ""), _clip(sp.get(x), 6, 140)) for x in ("left", "right")]
            if len(bodies) >= 4:   # heading box and text box per column
                for (head, items), (hb, bb) in zip(cols, ((bodies[0], bodies[1]), (bodies[2], bodies[3]))):
                    hb.text = head
                    _fill(bb, items)
            else:
                for (head, items), ph in zip(cols, bodies[:2]):
                    _fill(ph, ([head] if head else []) + items)
        elif kind == "big_number":
            box = s.shapes.add_textbox(int(W_ * 0.08), int(H_ * 0.32), int(W_ * 0.84), int(H_ * 0.5))
            tf = box.text_frame
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text = str(sp.get("number") or "")[:16]
            r.font.size = Pt(96)
            r.font.bold = True
            r.font.color.rgb = _rgb(t["accent"])
            if sp.get("caption"):
                r2 = tf.add_paragraph().add_run()
                r2.text = str(sp["caption"])[:220]
                r2.font.size = Pt(22)
        elif kind == "quote":
            if title_ph is not None:
                title_ph.text = str(sp.get("title") or "")[:140]
            box = s.shapes.add_textbox(int(W_ * 0.1), int(H_ * 0.3), int(W_ * 0.8), int(H_ * 0.5))
            tf = box.text_frame
            tf.word_wrap = True
            r = tf.paragraphs[0].add_run()
            r.text = "“" + str(sp.get("quote") or "")[:400] + "”"
            r.font.size = Pt(30)
            if sp.get("by"):
                r2 = tf.add_paragraph().add_run()
                r2.text = "— " + str(sp["by"])[:100]
                r2.font.size = Pt(18)
        elif bodies:
            _fill(bodies[0], _clip(sp.get("bullets")))
        for ph in list(s.placeholders):   # empty boxes would show "Click to add text"
            if _ph_type(ph) != "SLIDE_NUMBER" and ph.has_text_frame and not ph.text_frame.text.strip():
                ph._element.getparent().remove(ph._element)
        if sp.get("notes"):
            s.notes_slide.notes_text_frame.text = str(sp["notes"])[:3000]
    prs.save(path)
    return t


def _office_previews(pptx_path, folder, n):
    """Real previews of a template deck, when LibreOffice and pdftoppm are installed. Else []."""
    import subprocess
    if not (shutil.which("soffice") and shutil.which("pdftoppm")):
        return []
    work = tempfile.mkdtemp(dir=folder)
    try:
        subprocess.run(["soffice", "--headless", "-env:UserInstallation=file://" + work + "/profile",
                        "--convert-to", "pdf", "--outdir", work, pptx_path], capture_output=True, timeout=120, check=True)
        pdf = os.path.join(work, os.path.splitext(os.path.basename(pptx_path))[0] + ".pdf")
        subprocess.run(["pdftoppm", "-png", "-scale-to-x", "960", "-scale-to-y", "-1", pdf, os.path.join(work, "pg")],
                       capture_output=True, timeout=120, check=True)
        pages = sorted((f for f in os.listdir(work) if f.startswith("pg") and f.endswith(".png")), key=lambda f: int(re.sub(r"\D", "", f)))
        if len(pages) != n:
            return []
        out = []
        for i, f in enumerate(pages):
            dest = os.path.join(folder, f"slide-{i + 1}.png")
            shutil.move(os.path.join(work, f), dest)
            out.append(dest)
        return out
    except (subprocess.SubprocessError, OSError):
        return []
    finally:
        shutil.rmtree(work, ignore_errors=True)


def clean_plan(plan):
    slides = [s for s in (plan.get("slides") or []) if isinstance(s, dict)][:30]
    if not slides:
        raise ValueError("the deck has no slides")
    if slides[0].get("layout") != "title":
        slides.insert(0, {"layout": "title", "title": plan.get("title", ""), "caption": plan.get("subtitle", "")})
    return {**plan, "slides": slides}


def build(plan, folder, name, template=None):
    """Write <name>.pptx and slide-N.png previews into folder. Returns (pptx_path, [png paths]).
    With a template (.pptx/.potx path) the file uses its layouts; previews use its colors."""
    plan = clean_plan(plan)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    pptx_path = os.path.join(folder, name)
    n = len(plan["slides"])
    if template:
        t = _pptx_from_template(plan, template, pptx_path)
        shapes = [layout(s, t, i + 1, n) for i, s in enumerate(plan["slides"])]
    else:
        t = theme_for(plan)
        shapes = [layout(s, t, i + 1, n) for i, s in enumerate(plan["slides"])]
        _pptx(plan, shapes, pptx_path)
    pngs = _office_previews(pptx_path, folder, n) if template else []
    if pngs:
        for p in [pptx_path] + pngs:
            os.chmod(p, 0o600)
        return pptx_path, pngs
    for i, sh in enumerate(shapes):
        p = os.path.join(folder, f"slide-{i + 1}.png")
        _png(sh, p, 0.75)
        pngs.append(p)
    for p in [pptx_path] + pngs:
        os.chmod(p, 0o600)
    return pptx_path, pngs
