"""Card rendering engine (Qt painter based).

The same `render_design` routine paints on screen, to QImage rasters and onto QPdfWriter pages,
so PDF text stays vector/embedded-font text and every output agrees. The painter must be set up
so that ONE UNIT = ONE MILLIMETRE with the origin at the card's top-left trim corner.
Original artwork is never modified: images are only scaled/clipped at draw time.
"""
from __future__ import annotations

import math
import re
from collections import OrderedDict
from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QSizeF, QSize
from PySide6.QtGui import (QBrush, QColor, QColorSpace, QFont, QFontDatabase, QFontMetricsF, QImage, QImageReader, QTextCharFormat,
                           QPainter, QPainterPath, QPen, QPolygonF, QTextLayout, QTextOption, QTransform)

from .model import Design, Layer, find_layer
from .units import MM_PER_INCH, effective_dpi

TU = 100.0  # text units per millimetre


def qcolor(s, default="#000000") -> QColor:
    if not s:
        return QColor(0, 0, 0, 0)
    c = QColor(s)
    if not c.isValid():
        c = QColor(default)
    return c


def binding_value(card, field_name: str):
    if card is None or not field_name:
        return None
    f = field_name
    if f.startswith("custom:"):
        return str(card.custom.get(f[7:], ""))
    m = {"name": "name", "character": "character", "role": "role", "value": "value", "effect": "effect",
         "flavor": "flavor", "number": "number", "group": "group"}
    return str(getattr(card, m[f], "")) if f in m else None


BINDABLE_FIELDS = ["name", "character", "role", "value", "effect", "flavor", "number", "group"]


# ------------------------------------------------------------------------ image cache

class ImageCache:
    """LRU cache of decoded QImages keyed by (asset hash, max dimension)."""

    def __init__(self, project=None, budget_bytes=768 * 1024 * 1024):
        self.project = project
        self.budget = budget_bytes
        self._d: OrderedDict = OrderedDict()
        self._bytes = 0

    def clear(self):
        self._d.clear(); self._bytes = 0

    def get(self, h: str, max_dim: int = 0) -> QImage | None:
        info = self.project.data.assets.get(h) if self.project else None
        if not info:
            return None
        full = max(info.width, info.height)
        if max_dim <= 0 or max_dim >= full:
            max_dim = 0
        else:  # snap to power-of-two ladder so a zoom range shares few entries
            m = 64
            while m < max_dim:
                m *= 2
            max_dim = 0 if m >= full else m
        key = (h, max_dim)
        if key in self._d:
            self._d.move_to_end(key)
            return self._d[key]
        path = self.project.asset_path(h)
        if path is None:
            return None
        rd = QImageReader(str(path))
        rd.setAutoTransform(True)
        if max_dim:
            sz = rd.size()
            if sz.isValid():
                sz.scale(max_dim, max_dim, Qt.KeepAspectRatio)
                rd.setScaledSize(sz)
        img = rd.read()
        if img.isNull():
            return None
        cs = img.colorSpace()
        if cs.isValid() and cs != QColorSpace(QColorSpace.SRgb):
            img.convertToColorSpace(QColorSpace(QColorSpace.SRgb))
        fmt = QImage.Format_ARGB32_Premultiplied if img.hasAlphaChannel() else QImage.Format_RGB32
        if img.format() != fmt:
            img = img.convertToFormat(fmt)
        self._d[key] = img
        self._bytes += img.sizeInBytes()
        while self._bytes > self.budget and len(self._d) > 1:
            _, old = self._d.popitem(last=False)
            self._bytes -= old.sizeInBytes()
        return img

    @property
    def bytes_used(self):
        return self._bytes


_fonts_loaded: dict = {}


def load_project_fonts(project):
    """Register custom fonts stored in the project with Qt (idempotent)."""
    for h, info in project.data.assets.items():
        if info.kind == "font" and h not in _fonts_loaded:
            p = project.asset_path(h)
            if p:
                fid = QFontDatabase.addApplicationFont(str(p))
                _fonts_loaded[h] = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    return _fonts_loaded


# ------------------------------------------------------------------------ context

@dataclass
class RenderContext:
    project: object
    cache: ImageCache
    px_per_mm: float = 12.0          # target device resolution (picks image pyramid level)
    card: object = None              # Card providing metadata bindings
    role: str = "print"              # "print" | "finish" | "all"
    min_dpi: float = 200.0
    warnings: list = field(default_factory=list)
    preview: bool = False
    design: object = None

    def warn(self, code, msg, layer=None):
        item = (code, msg, layer.id if layer else "")
        if item not in self.warnings:
            self.warnings.append(item)


# ------------------------------------------------------------------------ geometry helpers

def fit_rect(iw, ih, bw, bh, mode, zoom=1.0, offset=(0.0, 0.0)):
    """Destination rect (x, y, w, h) of an iw x ih image inside box bw x bh. Never silent: modes explicit."""
    if iw <= 0 or ih <= 0:
        return (0, 0, bw, bh)
    if mode == "stretch":
        return (0, 0, bw, bh)
    if mode == "fit":
        s = min(bw / iw, bh / ih)
    elif mode == "fill":
        s = max(bw / iw, bh / ih) * max(zoom, 1.0)
    else:  # manual
        s = (bw / iw) * zoom
    w, h = iw * s, ih * s
    if mode == "manual":
        return ((bw - w) / 2 + offset[0] * bw, (bh - h) / 2 + offset[1] * bh, w, h)
    ox, oy = offset
    return ((bw - w) / 2 + ox * (w - bw) / 2, (bh - h) / 2 + oy * (h - bh) / 2, w, h)


def image_dest(layer: Layer, iw, ih):
    """Return (dest rect of the FULL image in layer-local mm, drawn px/mm scale)."""
    p = layer.props
    cl, ct, cr, cb = p.get("crop", [0, 0, 0, 0])
    cw, ch = iw * (1 - cl - cr), ih * (1 - ct - cb)
    if cw <= 0 or ch <= 0:
        cw, ch, cl, ct, cr, cb = iw, ih, 0, 0, 0, 0
    x, y, w, h = fit_rect(cw, ch, layer.w, layer.h, p.get("fit", "fill"), p.get("zoom", 1.0), p.get("offset", [0, 0]))
    sx, sy = w / cw, h / ch
    return (x - cl * iw * sx, y - ct * ih * sy, iw * sx, ih * sy), (cw / w if w else 0, ch / h if h else 0)


# ------------------------------------------------------------------------ drawing

def render_design(p: QPainter, design: Design, ctx: RenderContext, draw_background=True, bleed=0.0, clip_to_card=False):
    """Paint `design` with its trim rect at (0,0,w,h). Content may extend into the bleed zone."""
    ctx.design = design
    p.save()
    if clip_to_card:
        p.setClipRect(QRectF(-bleed, -bleed, design.width + 2 * bleed, design.height + 2 * bleed), Qt.IntersectClip)
    if draw_background and not design.transparent_bg and ctx.role != "finish":
        p.fillRect(QRectF(-bleed, -bleed, design.width + 2 * bleed, design.height + 2 * bleed), qcolor(design.background, "#ffffff"))
    draw_layers(p, design.layers, ctx, 1.0)
    p.restore()


def draw_layers(p, layers, ctx, parent_opacity):
    for l in layers:  # list order = bottom -> top
        if not l.visible:
            continue
        if ctx.role == "finish" and l.role == "finish" and l.props.get("follow") and ctx.design is not None:
            target = find_layer(ctx.design.layers, l.props["follow"])   # finishing mask that follows another layer's silhouette
            if target is not None:
                draw_layer(p, target, ctx, parent_opacity)
            continue
        if ctx.role == "print" and l.role == "finish":
            continue
        if ctx.role == "finish" and l.role != "finish" and l.type != "group":
            continue
        draw_layer(p, l, ctx, parent_opacity)


def layer_transform_apply(p: QPainter, l: Layer):
    p.translate(l.x + l.w / 2, l.y + l.h / 2)
    if l.rotation:
        p.rotate(l.rotation)
    if l.flip_h or l.flip_v:
        p.scale(-1 if l.flip_h else 1, -1 if l.flip_v else 1)
    p.translate(-l.w / 2, -l.h / 2)


def draw_layer(p: QPainter, l: Layer, ctx: RenderContext, parent_opacity=1.0):
    op = parent_opacity * max(0.0, min(1.0, l.opacity))
    if op <= 0:
        return
    if l.type == "group":
        _draw_group(p, l, ctx, op)
        return
    p.save()
    layer_transform_apply(p, l)
    p.setOpacity(p.opacity() * op)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    try:
        if l.type == "image":
            _draw_image(p, l, ctx)
        elif l.type == "text":
            _draw_text(p, l, ctx)
        elif l.type == "shape":
            _draw_shape(p, l, ctx)
        elif l.type == "svg":
            _draw_svg(p, l, ctx)
    finally:
        p.restore()


def _group_xform(p, g: Layer):
    cx, cy = g.x + g.w / 2, g.y + g.h / 2
    p.translate(cx, cy)
    if g.rotation:
        p.rotate(g.rotation)
    if g.flip_h or g.flip_v:
        p.scale(-1 if g.flip_h else 1, -1 if g.flip_v else 1)
    p.translate(-cx, -cy)


def _draw_group(p, g: Layer, ctx, op):
    if not g.children:
        return
    if g.mask_first_child and len(g.children) > 1:
        # raster composite: children clipped by alpha of the first child
        px = max(2.0, min(ctx.px_per_mm, 40.0))
        xs = [c.x for c in g.children] + [c.x + c.w for c in g.children]
        ys = [c.y for c in g.children] + [c.y + c.h for c in g.children]
        bx, by = min(xs) - 5, min(ys) - 5
        bw, bh = max(xs) - bx + 5, max(ys) - by + 5
        W, H = max(1, int(bw * px)), max(1, int(bh * px))
        buf = QImage(W, H, QImage.Format_ARGB32_Premultiplied); buf.fill(0)
        q = QPainter(buf); q.setRenderHint(QPainter.Antialiasing, True); q.setRenderHint(QPainter.SmoothPixmapTransform, True)
        q.scale(px, px); q.translate(-bx, -by)
        draw_layers(q, g.children[1:], ctx, 1.0)
        mask = QImage(W, H, QImage.Format_ARGB32_Premultiplied); mask.fill(0)
        m = QPainter(mask); m.setRenderHint(QPainter.Antialiasing, True); m.setRenderHint(QPainter.SmoothPixmapTransform, True)
        m.scale(px, px); m.translate(-bx, -by)
        first = g.children[0]
        draw_layer(m, Layer(**{**first.__dict__, "visible": True}), ctx, 1.0); m.end()
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        q.resetTransform(); q.drawImage(0, 0, mask); q.end()
        p.save(); _group_xform(p, g); p.setOpacity(p.opacity() * op)
        p.drawImage(QRectF(bx, by, bw, bh), buf); p.restore()
        return
    p.save()
    _group_xform(p, g)   # children are expressed in parent coordinates
    draw_layers(p, g.children, ctx, op)
    p.restore()


def _draw_shape(p, l: Layer, ctx):
    pr = l.props
    fill = qcolor(pr.get("fill"))
    stroke_w = float(pr.get("stroke_w", 0) or 0)
    pen = QPen(qcolor(pr.get("stroke"), "#000000"), stroke_w) if stroke_w > 0 and pr.get("stroke") else QPen(Qt.NoPen)
    pen.setJoinStyle(Qt.MiterJoin)
    p.setPen(pen)
    p.setBrush(QBrush(fill) if pr.get("fill") else Qt.NoBrush)
    kind = pr.get("kind", "rect")
    r = QRectF(0, 0, l.w, l.h)
    if kind == "rect":
        p.drawRect(r)
    elif kind == "round":
        rad = min(float(pr.get("radius", 0)), l.w / 2, l.h / 2)
        p.drawRoundedRect(r, rad, rad)
    elif kind == "ellipse":
        p.drawEllipse(r)
    elif kind == "line":
        if stroke_w <= 0:
            pen = QPen(qcolor(pr.get("fill") or pr.get("stroke"), "#000000"), 0.3); p.setPen(pen)
        p.drawLine(QPointF(0, 0), QPointF(l.w, l.h))
    elif kind == "polygon":
        pts = QPolygonF([QPointF(x * l.w, y * l.h) for x, y in pr.get("points", [])])
        p.drawPolygon(pts)


def _draw_svg(p, l: Layer, ctx):
    from PySide6.QtSvg import QSvgRenderer
    path = ctx.project.asset_path(l.props.get("asset", ""))
    if path is None:
        return
    r = QSvgRenderer(str(path))
    if not r.isValid():
        ctx.warn("svg", f"SVG in layer '{l.name}' cannot be parsed", l)
        return
    sz = r.defaultSize()
    x, y, w, h = fit_rect(sz.width(), sz.height(), l.w, l.h, l.props.get("fit", "fit"))
    r.render(p, QRectF(x, y, w, h))


def _draw_image(p, l: Layer, ctx):
    pr = l.props
    h = pr.get("asset", "")
    info = ctx.project.data.assets.get(h)
    if not info:
        if pr.get("placeholder") or not h:
            if ctx.role != "finish" and ctx.preview:
                p.setPen(QPen(QColor("#888"), 0.3, Qt.DashLine)); p.setBrush(QColor(200, 200, 200, 90))
                p.drawRect(QRectF(0, 0, l.w, l.h))
                p.setPen(QColor("#666")); p.drawLine(QPointF(0, 0), QPointF(l.w, l.h)); p.drawLine(QPointF(l.w, 0), QPointF(0, l.h))
        else:
            ctx.warn("missing-asset", f"Image asset missing for layer '{l.name}'", l)
        return
    # choose pyramid level from the destination size in device pixels
    (dx, dy, dw, dh), _ = image_dest(l, info.width, info.height)
    want = int(max(dw, dh) * ctx.px_per_mm * 1.0) + 1
    img = ctx.cache.get(h, want)
    if img is None:
        ctx.warn("missing-asset", f"Image file for layer '{l.name}' could not be loaded", l)
        return
    # effective dpi against ORIGINAL pixels
    eff = effective_dpi(info.width, dw)
    if eff < ctx.min_dpi and ctx.role != "finish":
        ctx.warn("low-dpi", f"'{l.name}': effective {eff:.0f} dpi is below {ctx.min_dpi:.0f} dpi at this size", l)
    p.save()
    clip = QPainterPath(); rad = float(pr.get("clip_radius", 0) or 0)
    if rad > 0:
        clip.addRoundedRect(QRectF(0, 0, l.w, l.h), rad, rad)
    else:
        clip.addRect(QRectF(0, 0, l.w, l.h))
    p.setClipPath(clip, Qt.IntersectClip)
    p.drawImage(QRectF(dx, dy, dw, dh), img)   # full image object, clipped: keeps PDF embedding lossless/de-duplicated
    p.restore()


# ---- text -----------------------------------------------------------------------

def make_font(pr: dict, size_pt: float) -> QFont:
    f = QFont(pr.get("font") or "Segoe UI")
    f.setPixelSize(max(1, int(round(size_pt / 72.0 * MM_PER_INCH * TU))))
    f.setBold(bool(pr.get("bold"))); f.setItalic(bool(pr.get("italic")))
    f.setHintingPreference(QFont.PreferNoHinting)
    ls = float(pr.get("letter_spacing", 0) or 0)
    if ls:
        f.setLetterSpacing(QFont.AbsoluteSpacing, ls / 72.0 * MM_PER_INCH * TU)
    return f


def text_content(l: Layer, ctx) -> str:
    b = l.props.get("binding")
    v = binding_value(ctx.card, b) if b else None
    return l.props.get("text", "") if v is None else v


def layout_text_lines(text, font, width_u, wrap, line_spacing):
    """Return (list of (text, x_natural_width, y_top, ascent, height), total_height)."""
    text = text.replace("\r\n", "\n").replace("\n", " ")
    lay = QTextLayout(text, font)
    opt = QTextOption(); opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere if wrap else QTextOption.NoWrap)
    opt.setUseDesignMetrics(True)
    lay.setTextOption(opt)
    lines = []; y = 0.0
    lay.beginLayout()
    while True:
        ln = lay.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(width_u if wrap else 1e7)
        h = ln.height() * line_spacing
        ln.setPosition(QPointF(0, y))
        s, n = ln.textStart(), ln.textLength()
        seg = text[s:s + n].replace(" ", "").rstrip(" ") if True else ""
        lines.append((seg, ln.naturalTextWidth(), y, ln.ascent(), ln.height()))
        y += h
    lay.endLayout()
    if not lines:
        return [], 0.0
    # the last line has no extra spacing beyond its own height
    last = lines[-1]
    total = last[2] + last[4]
    return lines, total


_RULE = re.compile(r"^\s*(?:-{3,}|_{3,}|\*{3,}|={3,})\s*$")
DIVIDER_W, DIVIDER_GAP = 0.25, 1.3          # mm: line thickness, space above and below


def layout_text_flow(text, font, width_u, wrap, line_spacing, rule_gap=DIVIDER_GAP * TU, rule_w=DIVIDER_W * TU):
    """Like layout_text_lines, but a line made only of --- (or ___, ***, ===) becomes a divider rule.
    Returns (lines, rules, total_height); rules are (y_top, thickness) pairs, lines use the usual tuple."""
    lines, rules, y, block = [], [], 0.0, []

    def flush():
        nonlocal y, block
        if not block: return
        ls_, th = layout_text_lines("\n".join(block), font, width_u, wrap, line_spacing)
        lines.extend((s, w, yy + y, a, h) for s, w, yy, a, h in ls_); y += th; block = []
    for ln in text.replace("\r\n", "\n").split("\n"):
        if _RULE.match(ln):
            flush()
            if y > 0: y += rule_gap
            rules.append((y, rule_w)); y += rule_w + rule_gap
        else:
            block.append(ln)
    flush()
    return lines, rules, y


# ---- automatic highlighting: numbers and names bold, colour words bold in their colour -------------

HIGHLIGHT_COLOURS = {"red": "#c0302b", "blue": "#2a63b8", "green": "#23804a", "purple": "#7b3fa0"}
HIGHLIGHT_COLOURS.update({school: HIGHLIGHT_COLOURS[c] for school, c in   # the game's Schools tint like their colour
                          (("crimson", "red"), ("azure", "blue"), ("midori", "green"), ("twilight", "purple"))})
_COLOUR_RE = re.compile(r"\b(?:\d+\s+)?(red|blue|green|purple|crimson|azure|midori|twilight)\b(?:\s+(?:cards?|students?)\b)?", re.I)
_NUMBER_RE = re.compile(r"[+\u2212]?\b\d+\b(?:\s+points?\b)?")


def highlight_spans(text, names=()):
    """(start, length, colour or None) for every part of `text` to set in bold."""
    spans = [(m.start(), len(m.group()), None) for m in _NUMBER_RE.finditer(text)]
    for n in names:
        spans += [(m.start(), len(m.group()), None) for m in re.finditer(r"(?<!\w)" + re.escape(n) + r"(?!\w)", text)]
    spans += [(m.start(), len(m.group()), HIGHLIGHT_COLOURS[m.group(1).lower()]) for m in _COLOUR_RE.finditer(text)]
    return spans                                          # later entries win, so a colour phrase keeps its colour


# small pixel symbol printed in front of each School name in highlighted text (same art as the cards' emblems)
_SCHOOL_ICONS = {
    "Crimson": ("#b3262d", ("......#.....", ".....##.....", ".....###....", "..#..####...", "..##.#####..", "..########..",
                            ".####.#####.", ".###..#####.", ".###...####.", ".##.....###.", "..##...###..", "...######...")),
    "Azure": ("#2a5db0", (".....##.....", ".....##.....", "....####....", "...######...", "...######...", "..########..",
                          ".##########.", ".#.########.", ".#.########.", ".##..######.", "..########..", "....####....")),
    "Midori": ("#2f8f4e", ("............", ".......####.", "....#######.", "...#####.##.", "..#####.###.", ".#####.####.",
                           ".####.#####.", ".###.#####..", ".##.#####...", "..#.###.....", ".#..........", "#...........")),
    "Twilight": ("#7a3fa8", ("....####....", "..####......", ".####.......", ".###........", "####........", "####........",
                             "####........", "#####.......", ".#####....#.", ".##########.", "..########..", "....####....")),
}
_SCHOOL_RE = re.compile(r"\b(Crimson|Azure|Midori|Twilight)\b")
_ICON_SLOT = "\u00a0" * 5                     # non-breaking, so the symbol stays with its name


def _draw_school_icon(p, school, cx, cy, size):
    colour, rows = _SCHOOL_ICONS[school]
    cell = size / 18.0; left, top = cx - size / 2, cy - size / 2
    disc, mark = QPainterPath(), QPainterPath()
    disc.setFillRule(Qt.WindingFill); mark.setFillRule(Qt.WindingFill)
    for y in range(18):
        for x in range(18):
            if (x + .5 - 9) ** 2 + (y + .5 - 9) ** 2 <= 9.1 ** 2:
                disc.addRect(QRectF(left + x * cell, top + y * cell, cell, cell))
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            if ch == "#":
                mark.addRect(QRectF(left + (x + 3) * cell, top + (y + 3) * cell, cell, cell))
    p.fillPath(disc, QColor(colour)); p.fillPath(mark, QColor("#ffffff"))


def layout_rich(text, font, width_u, line_spacing, names=(), align="left"):
    """One QTextLayout per paragraph: [(layout, y_top)], total height."""
    out, y = [], 0.0
    for para in text.replace("\r\n", "\n").split("\n"):
        para = _SCHOOL_RE.sub(lambda m: _ICON_SLOT + m.group(1), para)
        lay = QTextLayout(para, font)
        opt = QTextOption(); opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere); opt.setUseDesignMetrics(True)
        opt.setAlignment({"center": Qt.AlignHCenter, "right": Qt.AlignRight, "justify": Qt.AlignJustify}.get(align, Qt.AlignLeft))
        lay.setTextOption(opt)
        formats = []
        for start, length, colour in highlight_spans(para, names):
            fr = QTextLayout.FormatRange(); fr.start = start; fr.length = length
            fm = QTextCharFormat(); fm.setFontWeight(QFont.Bold)
            if colour: fm.setForeground(QColor(colour))
            fr.format = fm; formats.append(fr)
        lay.setFormats(formats)
        lay.beginLayout(); h = 0.0
        while True:
            ln = lay.createLine()
            if not ln.isValid(): break
            ln.setLineWidth(width_u); ln.setPosition(QPointF(0, h)); h += ln.height() * line_spacing
        lay.endLayout()
        if not para.strip(): h = QFontMetricsF(font).height() * 0.5
        out.append((lay, y)); y += h
    return out, y


def _draw_rich(p, l, ctx, text, size, color, W, H):
    pr = l.props; ls = float(pr.get("line_spacing", 1.0)); names = pr.get("highlight_names") or ()
    while True:
        blocks, th = layout_rich(text, make_font(pr, size), W, ls, names, pr.get("align", "left"))
        if not pr.get("autofit") or th <= H or size <= 4.0: break
        size *= 0.97
    if th > H + 1 and ctx.role == "print":
        ctx.warn("overflow", f"Text in '{l.name}' overflows its box ({th / TU:.1f} mm > {l.h:.1f} mm)", l)
    va = pr.get("valign", "top")
    y0 = 0.0 if va == "top" else (H - th) / 2 if va == "middle" else H - th
    p.setPen(color)
    cap = QFontMetricsF(make_font(pr, size)).capHeight()
    for lay, y in blocks:
        lay.draw(p, QPointF(0, y0 + y))
        for m in _SCHOOL_RE.finditer(lay.text()):
            start = m.start() - len(_ICON_SLOT)
            ln = lay.lineForTextPosition(m.start())
            a, b = ln.cursorToX(start)[0], ln.cursorToX(m.start())[0]
            _draw_school_icon(p, m.group(1), (a + b) / 2, y0 + y + ln.y() + ln.ascent() - cap / 2, min((b - a) * 0.92, cap * 1.45))


def _draw_text(p, l: Layer, ctx):
    pr = l.props
    text = text_content(l, ctx)
    if not text:
        return
    color = qcolor(pr.get("color"), "#000000")
    W, H = l.w * TU, l.h * TU
    size = float(pr.get("size_pt", 12))
    if size < 5 and ctx.role == "print":
        ctx.warn("small-text", f"'{l.name}': {size:.1f} pt text may be unreadable when printed", l)
    p.save()
    p.scale(1 / TU, 1 / TU)
    font = make_font(pr, size)
    # glyph / font availability
    fi = QFontMetricsF(font)
    from PySide6.QtGui import QFontInfo
    req = pr.get("font") or ""
    if req and QFontInfo(font).family().lower() != req.lower() and req.lower() not in [f.lower() for f in QFontDatabase.families()]:
        ctx.warn("missing-font", f"Font '{req}' is not installed; a substitute is used in '{l.name}'", l)
    missing = sorted({ch for ch in text if ch.strip() and not fi.inFontUcs4(ord(ch))})
    if missing:
        ctx.warn("glyph", f"'{l.name}': glyphs missing from '{req}' ({''.join(missing[:8])}) are drawn from a fallback font", l)
    if pr.get("highlight"):
        _draw_rich(p, l, ctx, text, size, color, W, H)
        p.restore(); return
    vertical = bool(pr.get("vertical"))
    curve = float(pr.get("curve", 0) or 0)
    if pr.get("autofit") and not vertical and not curve:
        while size > 4.0:
            lines, _, th = layout_text_flow(text, make_font(pr, size), W, pr.get("wrap", True), float(pr.get("line_spacing", 1.0)), *_rule_dims(pr))
            if th <= H and all(w <= W + 1 for _, w, *_ in lines):
                break
            size *= 0.97
        font = make_font(pr, size)
    if vertical:
        _draw_vertical(p, l, ctx, text, font, color, W, H)
    elif curve:
        _draw_curved(p, l, ctx, text, font, color, W, H, curve * TU)
    else:
        _draw_horizontal(p, l, ctx, text, font, color, W, H)
    p.restore()


def _paint_run(p, l, ctx, s, font, color, x, baseline):
    """Draw one string with optional shadow/outline. Fill uses real text (embedded fonts in PDF)."""
    pr = l.props
    if pr.get("shadow"):
        sc = qcolor(pr.get("shadow_color"), "#000000"); sc.setAlphaF(float(pr.get("shadow_opacity", 0.5)))
        p.setPen(sc); p.setFont(font)
        p.drawText(QPointF(x + float(pr.get("shadow_dx", 0.3)) * TU, baseline + float(pr.get("shadow_dy", 0.3)) * TU), s)
    ow = float(pr.get("outline_w", 0) or 0)
    if ow > 0:
        path = QPainterPath(); path.addText(QPointF(x, baseline), font, s)
        pen = QPen(qcolor(pr.get("outline_color"), "#ffffff"), ow * TU * 2); pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen); p.setBrush(Qt.NoBrush); p.drawPath(path)   # outline sits behind fill
    p.setPen(color); p.setFont(font)
    p.drawText(QPointF(x, baseline), s)


def _draw_horizontal(p, l, ctx, text, font, color, W, H):
    pr = l.props
    wrap = bool(pr.get("wrap", True))
    ls = float(pr.get("line_spacing", 1.0))
    lines, rules, th = layout_text_flow(text, font, W, wrap, ls, *_rule_dims(pr))
    if th > H + 1 and ctx.role == "print":
        ctx.warn("overflow", f"Text in '{l.name}' overflows its box ({th / TU:.1f} mm > {l.h:.1f} mm)", l)
    if not wrap and any(w > W + 1 for _, w, *_ in lines) and ctx.role == "print":
        ctx.warn("overflow", f"Text in '{l.name}' is wider than its box", l)
    va = pr.get("valign", "top")
    y0 = 0.0 if va == "top" else (H - th) / 2 if va == "middle" else H - th
    al = pr.get("align", "left")
    for seg, nw, y, asc, hh in lines:
        if not seg:
            continue
        x = 0.0 if al in ("left", "justify") else (W - nw) / 2 if al == "center" else W - nw
        _paint_run(p, l, ctx, seg, font, color, x, y0 + y + asc + (hh * ls - hh) / 2 * 0)
    for ry, rw in rules:
        p.fillRect(QRectF(0.0, y0 + ry, W, rw), color)


def _rule_dims(pr):
    return float(pr.get("divider_gap", DIVIDER_GAP)) * TU, max(0.05, float(pr.get("divider_w", DIVIDER_W))) * TU


def _is_wide(ch):
    o = ord(ch)
    return (0x2E80 <= o <= 0x9FFF) or (0xAC00 <= o <= 0xD7AF) or (0xFF00 <= o <= 0xFFEF) or (0x3000 <= o <= 0x303F)


def _draw_vertical(p, l, ctx, text, font, color, W, H):
    """Top-to-bottom stacked characters; new lines start new columns to the LEFT (CJK convention)."""
    pr = l.props
    fm = QFontMetricsF(font)
    cell = fm.height() * float(pr.get("line_spacing", 1.0))
    col_w = fm.height()
    columns = text.replace("\r\n", "\n").split("\n")
    total_w = col_w * len(columns)
    x_right = W - (W - total_w) / 2 if pr.get("align", "left") == "center" else (W if pr.get("align") != "left" else total_w)
    # columns right to left
    va = pr.get("valign", "top")
    for ci, col in enumerate(columns):
        cx = x_right - col_w * (ci + 0.5)
        chars = list(col)
        upright = pr.get("upright")   # an accent above a capital needs extra room in a stacked column
        extra = [max(0.0, -fm.tightBoundingRect(c).top() - fm.capHeight()) if upright and i else 0.0 for i, c in enumerate(chars)]
        col_h = cell * len(chars) + sum(extra)
        y = 0.0 if va == "top" else (H - col_h) / 2 if va == "middle" else H - col_h
        if col_h > H + 1 and ctx.role == "print":
            ctx.warn("overflow", f"Vertical text in '{l.name}' overflows its box", l)
        for ch, above in zip(chars, extra):
            y += above
            if ch.isspace():
                y += cell; continue
            cw = fm.horizontalAdvance(ch)
            p.save()
            if pr.get("upright"):  # letters stay readable, stacked one under another
                _paint_run(p, l, ctx, ch, font, color, cx - cw / 2, y + (cell + fm.capHeight()) / 2)
            elif _is_wide(ch):
                _paint_run(p, l, ctx, ch, font, color, cx - cw / 2, y + fm.ascent() * 0.88)
            else:  # rotate Latin glyphs 90 degrees clockwise
                p.translate(cx, y + cell / 2); p.rotate(90)
                _paint_run(p, l, ctx, ch, font, color, -cw / 2, fm.ascent() * 0.35)
            p.restore()
            y += cell


def _draw_curved(p, l, ctx, text, font, color, W, H, R):
    fm = QFontMetricsF(font)
    text = text.replace("\n", " ")
    widths = [fm.horizontalAdvance(ch) for ch in text]
    total = sum(widths)
    top = R > 0
    Rabs = abs(R)
    cx = W / 2
    # circle centre: below the box middle for a top arc, above for a bottom arc
    ccy = H / 2 + Rabs if top else H / 2 - Rabs
    s = -total / 2
    for ch, cw in zip(text, widths):
        mid = s + cw / 2
        th = mid / Rabs
        deg = math.degrees(th)
        p.save()
        if top:
            p.translate(cx + Rabs * math.sin(th), ccy - Rabs * math.cos(th)); p.rotate(deg)
        else:
            p.translate(cx + Rabs * math.sin(th), ccy + Rabs * math.cos(th)); p.rotate(-deg)
        if not ch.isspace():
            _paint_run(p, l, ctx, ch, font, color, -cw / 2, 0)
        p.restore()
        s += cw


# ------------------------------------------------------------------------ raster output

def render_to_image(design: Design, ctx: RenderContext, dpi: float, bleed=0.0, bleed_mode="none", round_corners=False) -> QImage:
    """Raster the card (trim + bleed) at `dpi`. Used for PNG export, thumbnails and previews."""
    ctx.px_per_mm = dpi / MM_PER_INCH
    w_mm, h_mm = design.width + 2 * bleed, design.height + 2 * bleed
    W, H = max(1, int(round(w_mm * ctx.px_per_mm))), max(1, int(round(h_mm * ctx.px_per_mm)))
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    img.setDotsPerMeterX(int(dpi / 0.0254)); img.setDotsPerMeterY(int(dpi / 0.0254))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True); p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.scale(W / w_mm, H / h_mm); p.translate(bleed, bleed)
    render_design(p, design, ctx, bleed=bleed, clip_to_card=True)
    p.end()
    if bleed > 0 and bleed_mode in ("mirror", "replicate"):
        img = extend_bleed_image(img, int(round(bleed * ctx.px_per_mm)), bleed_mode)
    if round_corners:
        img = apply_corner_mask(img, design, bleed, ctx.px_per_mm)
    return img


def qimage_to_np(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format_RGBA8888)
    ptr = img.constBits()
    arr = np.frombuffer(ptr, dtype=np.uint8, count=img.sizeInBytes()).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return arr[:, :img.width(), :].copy()


def np_to_qimage(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    h, w, c = arr.shape
    fmt = QImage.Format_RGBA8888 if c == 4 else QImage.Format_RGB888
    return QImage(arr.data, w, h, w * c, fmt).copy()


def extend_bleed_image(img: QImage, bleed_px: int, mode: str) -> QImage:
    """Fill the outer `bleed_px` ring from the trim edge pixels (non-destructive, conventional processing)."""
    import cv2
    if bleed_px <= 0:
        return img
    a = qimage_to_np(img)
    h, w = a.shape[:2]
    inner = a[bleed_px:h - bleed_px, bleed_px:w - bleed_px, :]
    flag = cv2.BORDER_REFLECT_101 if mode == "mirror" else cv2.BORDER_REPLICATE
    ext = cv2.copyMakeBorder(inner, bleed_px, bleed_px, bleed_px, bleed_px, flag)
    return np_to_qimage(ext)


def apply_corner_mask(img: QImage, design: Design, bleed: float, ppm: float) -> QImage:
    out = QImage(img.size(), QImage.Format_ARGB32_Premultiplied); out.fill(Qt.transparent)
    p = QPainter(out); p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath(); path.addRoundedRect(QRectF(bleed * ppm, bleed * ppm, design.width * ppm, design.height * ppm),
                                              design.radius * ppm, design.radius * ppm)
    p.setClipPath(path); p.drawImage(0, 0, img); p.end()
    return out


def design_warnings(design: Design, project, card=None, cache=None, min_dpi=200.0):
    """Render at low resolution just to collect warnings (missing fonts/glyphs, overflow, low dpi...)."""
    cache = cache or ImageCache(project)
    ctx = RenderContext(project, cache, px_per_mm=2.0, card=card, role="all", min_dpi=min_dpi)
    img = QImage(8, 8, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    # use real mm scale for exact estimates; a tiny raster is enough because only warnings are wanted
    p.scale(8 / max(design.width, 1), 8 / max(design.height, 1))
    render_design(p, design, ctx)
    p.end()
    return ctx.warnings
