"""Themed slide decks for a Calstead AI employee. Runs on the agent's own computer.

The model fills in a short deck plan (title, theme, slides). This file lays it out
once and draws it twice from the same layout: a real PowerPoint file (python-pptx)
and PNG previews (Pillow) for the portal. Both stay on this computer.

    pip install python-pptx    (brings Pillow and lxml)
"""
import os
import re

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
        "Pass accent as a hex color to match their brand."),
    "input_schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "subtitle": {"type": "string"},
            "theme": {"type": "string", "enum": list(THEMES)},
            "accent": {"type": "string", "description": "optional hex color like #1D4ED8"},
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


def clean_plan(plan):
    slides = [s for s in (plan.get("slides") or []) if isinstance(s, dict)][:30]
    if not slides:
        raise ValueError("the deck has no slides")
    if slides[0].get("layout") != "title":
        slides.insert(0, {"layout": "title", "title": plan.get("title", ""), "caption": plan.get("subtitle", "")})
    return {**plan, "slides": slides}


def build(plan, folder, name):
    """Write <name>.pptx and slide-N.png previews into folder. Returns (pptx_path, [png paths])."""
    plan = clean_plan(plan)
    t = theme_for(plan)
    n = len(plan["slides"])
    shapes = [layout(s, t, i + 1, n) for i, s in enumerate(plan["slides"])]
    os.makedirs(folder, mode=0o700, exist_ok=True)
    pptx_path = os.path.join(folder, name)
    _pptx(plan, shapes, pptx_path)
    pngs = []
    for i, sh in enumerate(shapes):
        p = os.path.join(folder, f"slide-{i + 1}.png")
        _png(sh, p, 0.75)
        pngs.append(p)
    for p in [pptx_path] + pngs:
        os.chmod(p, 0o600)
    return pptx_path, pngs
