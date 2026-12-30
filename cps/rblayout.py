"""Themed rulebook layout engine.

Markdown blocks (rbparse) -> measured Items -> paginated pages -> painted with one QPainter code path, so the live preview, the booklet
imposition (rulebook.plan_sheets / paint_sheet) and the PDF/printer output all draw exactly the same pages.
All sizes here are layout pixels (300 dpi); themes and settings are in millimetres.

Pagination rules: headings stay with what follows (they move to the next page together with it); :::keep blocks stay whole; paragraphs/lists split by lines with widow/orphan control; table rows and figures are
never split; small callouts/columns/tables stay together, large ones break between their children; images are shrunk (with a warning)
when taller than a page; page backgrounds are painted separately and never influence layout.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt, QUrl
from PySide6.QtGui import (QAbstractTextDocumentLayout, QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPalette, QPen, QPolygonF,
                           QTextBlockFormat, QTextCharFormat, QTextCursor, QTextDocument)

from . import rbparse as P
from .rbtheme import CALLOUT_KINDS

LAYOUT_DPI = 300.0
PX_PER_MM = LAYOUT_DPI / 25.4
HTML_RE = re.compile(r"<(?=[A-Za-z/!?])")
BR_RE = re.compile(r"<br\s*/?>", re.I)
PAGEBREAK = object()
WEIGHT = {"light": QFont.Light, "normal": QFont.Normal, "medium": QFont.Medium, "semibold": QFont.DemiBold, "bold": QFont.Bold, "black": QFont.Black}


def mm(v): return float(v) * PX_PER_MM


def qcolor(s, fallback=None):
    """Colour string (#rgb, #rrggbb, Qt's #aarrggbb) -> QColor; None for empty."""
    if not s: return fallback
    c = QColor(str(s).strip())
    return c if c.isValid() else fallback


def _num(v, d):
    try: return float(v)
    except (TypeError, ValueError): return d


def _flag(v, d=False):
    if v is None: return d
    if isinstance(v, bool): return v
    return str(v).lower() not in ("0", "false", "no", "off", "")


# ------------------------------------------------------------------------------ context

class Ctx:
    def __init__(self, project, rb, theme, dev, find_card, render_card):
        self.project, self.rb, self.th, self.dev = project, rb, theme, dev
        self.warnings = []; self.keep = [dev]
        self._find, self._render = find_card, render_card
        self.card_cache = {}; self.img_cache = {}; self.res = 0
        self.cover = False; self.callout = []            # stack of (style name, colour override) while building callout content

    def warn(self, msg):
        if msg not in self.warnings: self.warnings.append(msg)

    def style(self, name):
        return self.th["styles"][name]

    def font(self, st, size_mult=1.0):
        f = QFont(st.get("font") or self.rb.font)
        f.setPointSizeF(max(2.0, self.rb.font_size * _num(st.get("size"), 1.0) * size_mult))
        f.setWeight(WEIGHT.get(st.get("weight", "normal"), QFont.Normal)); f.setItalic(bool(st.get("italic")))
        ls = _num(st.get("letter_spacing"), 0.0)
        if ls: f.setLetterSpacing(QFont.AbsoluteSpacing, mm(ls))
        if st.get("upper"): f.setCapitalization(QFont.AllUppercase)
        return f

    def pxfont(self, st, size_mult=1.0):
        """Font for QPainter.drawText in layout pixels (point sizes would be scaled by the painter's device dpi)."""
        f = self.font(st, size_mult); pt = f.pointSizeF(); f.setPixelSize(max(4, int(round(pt * LAYOUT_DPI / 72.0)))); return f

    def source_image(self, kind, ref):
        """QImage (natural size) of a card front/back or project asset, or None."""
        key = (kind, ref.strip().lower())
        if key in self.img_cache: return self.img_cache[key]
        img = None
        if kind == "asset":
            path = self.project.asset_path(ref.strip())
            img = QImage(str(path)) if path else None
        else:
            img = self._render(self, kind, ref)
        if img is not None and img.isNull(): img = None
        self.img_cache[key] = img
        return img

    def scaled(self, kind, ref, wmm, default_mm):
        img = self.source_image(kind, ref)
        if img is None:
            self.warn(f"image not found: {kind}:{ref}"); return None
        w = max(8, int(mm(wmm if wmm else default_mm)))
        return img.scaledToWidth(w, Qt.SmoothTransformation) if img.width() != w else img


# ------------------------------------------------------------------------------ items

class Item:
    w = 0.0; h = 0.0; before = 0.0; after = 0.0
    keep_next = False; atomic = False; small_together = True
    keep_whole = False; line = 0; label = ""; brk = ""; notes = ()

    def min_h(self, ctx): return min(self.h, 1e9)
    def split(self, avail, force=False): return None
    def fit_height(self, maxh): return None
    def paint(self, p, x, y): pass


class Spacer(Item):
    def __init__(self, w, h): self.w, self.h = w, h; self.atomic = True


class PageDirective(Item):
    def __init__(self, opts): self.opts = opts; self.w = self.h = 0.0; self.atomic = True


class TextItem(Item):
    """A QTextDocument (paragraph, list, heading, caption ...) that can be sliced between lines."""

    def __init__(self, ctx, md, style_name, width, *, style=None, plain=False, align=None, min_lines=2, splittable=True, mono=False, extra=None):
        st = dict(style or ctx.style(style_name))
        if align: st["align"] = align
        self.st = st; self.ctx = ctx; self.name = style_name; self.w = width; self.min_lines = max(1, int(ctx.th["layout"]["min_lines"]))
        self.indent = mm(_num(st.get("indent"), 0.0))
        self.pad = mm(_num(st.get("bg_pad"), 0.0)) if st.get("bg") else 0.0
        inner_w = max(10.0, width - self.indent - 2 * self.pad)
        self.doc = doc = QTextDocument(); doc.documentLayout().setPaintDevice(ctx.dev); ctx.keep.append(doc)
        doc.setDocumentMargin(0)
        f = ctx.font(st)
        if mono: f = QFont("Consolas"); f.setPointSizeF(ctx.rb.font_size * 0.9)
        doc.setDefaultFont(f); doc.setTextWidth(inner_w)
        if plain: doc.setPlainText(md)
        else: doc.setMarkdown(self._safe(ctx, doc, md))
        self._format(st, mono)
        doc.setTextWidth(inner_w)
        self.text_h = doc.size().height()
        self.rule = st.get("rule", "none") if st.get("rule") != "none" else "none"
        self.rule_h = (mm(_num(st.get("rule_w"), 0.3)) + mm(1.6) + (mm(2.2) if self.rule == "double" else mm(1.2) if self.rule == "ornament" else 0)) if self.rule != "none" else 0.0
        self.y0 = 0.0; self.y1 = self.text_h
        self.splittable = splittable and not self.pad and self.rule == "none"
        self.first = True; self.last = True
        self.keep_next = bool(extra and extra.get("keep_next"))
        self._lines = None
        self.before = mm(_num(st.get("before"), 0.0)); self.after = mm(_num(st.get("after"), 0.0))
        self._h()

    # ---- construction helpers
    @staticmethod
    def _safe(ctx, doc, md):
        md = BR_RE.sub("  \n", md or "")
        md = HTML_RE.sub("&lt;", md)

        def img(m):
            alt, ref, flags = m.group(1), m.group(2), m.group(3)
            info = P.parse_image(alt, ref, flags)
            if info is None:
                ctx.warn(f"image source not allowed (only card:, cardback:, asset:): {ref[:40]}")
                return "*[image blocked]*"
            im = ctx.scaled(info["kind"], info["ref"], info["width"], ctx.rb.card_width)
            if im is None: return f"*[missing {info['kind']}: {info['ref']}]*"
            ctx.res += 1; url = f"cps-img-{ctx.res}"
            doc.addResource(QTextDocument.ImageResource, QUrl(url), im)
            return f"![{info['alt']}]({url})"
        parts = re.split(r"(`[^`\n]*`)", md)                           # image references inside `code spans` are shown as typed
        return "".join(x if x.startswith("`") else P.IMG_ANY.sub(img, x) for x in parts)

    def _format(self, st, mono):
        doc = self.doc
        col = qcolor(st.get("color"), QColor("#16161a"))
        cur = QTextCursor(doc); cur.beginEditBlock()
        allc = QTextCursor(doc); allc.select(QTextCursor.Document)
        cf = QTextCharFormat(); cf.setForeground(col)
        if st.get("weight") not in (None, "normal") and not mono: cf.setFontWeight(WEIGHT.get(st["weight"], QFont.Normal))
        allc.mergeCharFormat(cf)
        al = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight, "justify": Qt.AlignJustify}.get(st.get("align", "left"), Qt.AlignLeft)
        b = doc.begin(); gap = mm(_num(st.get("after"), 0.0)) / (LAYOUT_DPI / 96.0) if self.name == "list" else 0.0   # Qt scales block margins from 96 dpi units
        while b.isValid():
            bf = b.blockFormat(); bf.setAlignment(al)
            bf.setLineHeight(max(0.8, _num(st.get("line_height"), 1.2)) * 100, QTextBlockFormat.ProportionalHeight.value)
            bf.setTopMargin(0); bf.setBottomMargin(gap if b.next().isValid() else 0)
            c = QTextCursor(b); c.setBlockFormat(bf)
            b = b.next()
        cur.endEditBlock()

    def _h(self):
        pad2 = 2 * self.pad
        self.h = (self.y1 - self.y0) + pad2 + (self.rule_h if self.last else 0.0)

    # ---- pagination
    def lines(self):
        if self._lines is None:
            out = []; b = self.doc.begin()
            while b.isValid():
                lay = b.layout()
                if lay is not None and lay.lineCount():
                    pos = lay.position().y()
                    for i in range(lay.lineCount()):
                        ln = lay.lineAt(i); out.append((pos + ln.y(), pos + ln.y() + ln.height()))
                b = b.next()
            if not out: out = [(0.0, self.text_h)]
            self._lines = out
        return self._lines

    def min_h(self, ctx):
        if not self.splittable: return self.h
        ls = [l for l in self.lines() if l[0] >= self.y0 - 0.5 and l[1] <= self.y1 + 0.5]
        if len(ls) < 2 * self.min_lines: return self.h                  # too short to split (widow/orphan control)
        k = min(len(ls), self.min_lines)
        if not ls: return self.h
        return (ls[k][0] if k < len(ls) else self.y1) - self.y0

    def split(self, avail, force=False):
        if not self.splittable: return None
        ls = [l for l in self.lines() if l[0] >= self.y0 - 0.5 and l[1] <= self.y1 + 0.5]
        n = len(ls); m = self.min_lines
        if n < 2 * m and not force: return None
        if n < 2: return None
        best = 0
        for k in range(1, n):
            if ls[k][0] - self.y0 <= avail + 0.01: best = k                    # the cut (next line's top) is what the head occupies
            else: break
        lo = 1 if force else m
        if best > n - (1 if force else m): best = n - (1 if force else m)
        if best < lo: return None
        cut = ls[best][0] if best < n else self.y1
        head = self._slice(self.y0, cut, first=self.first, last=False); rest = self._slice(cut, self.y1, first=False, last=self.last)
        return head, rest

    def _slice(self, y0, y1, first, last):
        c = object.__new__(TextItem); c.__dict__.update(self.__dict__)
        c.y0, c.y1, c.first, c.last = y0, y1, first, last
        if not first: c.before = 0.0
        if not last: c.after = 0.0
        c._h(); return c

    def paint(self, p, x, y):
        p.save()
        if self.pad and self.st.get("bg"):
            bg = qcolor(self.st["bg"])
            if bg: p.fillRect(QRectF(x, y, self.w, self.h - (self.rule_h if self.last else 0)), bg)
        p.setClipRect(QRectF(x, y, self.w, self.h + 0.5))
        top = y + self.pad
        p.translate(x + self.indent + self.pad, top - self.y0)
        clip = QRectF(0, self.y0, self.doc.textWidth(), self.y1 - self.y0)
        pc = QAbstractTextDocumentLayout.PaintContext(); pal = QPalette(); col = qcolor(self.st.get("color"), QColor("#16161a"))
        pal.setColor(QPalette.Text, col); pc.palette = pal; pc.clip = clip
        p.setClipRect(clip, Qt.IntersectClip); p.setPen(col)       # list bullets/numbers would otherwise take the app's (dark theme) text colour
        self.doc.documentLayout().draw(p, pc)
        p.restore()
        if self.rule != "none" and self.last:
            ry = y + self.h - self.rule_h + mm(1.6) * 0.6
            _paint_rule(p, self.rule, x + self.indent, ry, self.w - self.indent, self.st, self.st.get("align", "left"))


def _paint_rule(p, kind, x, y, w, st, align="left"):
    col = qcolor(st.get("rule_color"), QColor("#888888")); lw = max(1.0, mm(_num(st.get("rule_w"), 0.3)))
    pen = QPen(col); pen.setWidthF(lw); pen.setCapStyle(Qt.FlatCap); p.save(); p.setPen(pen)
    if kind == "line": p.drawLine(QPointF(x, y), QPointF(x + w, y))
    elif kind == "double":
        p.drawLine(QPointF(x, y), QPointF(x + w, y)); p.drawLine(QPointF(x, y + mm(1.0) + lw), QPointF(x + w, y + mm(1.0) + lw))
    elif kind == "ornament":
        ow = min(w, mm(46)) if align != "justify" else w
        x0 = x + (w - ow) / 2 if align == "center" else x + w - ow if align == "right" else x
        cx = x0 + ow / 2; d = mm(1.5)
        if align == "left": cx = x0 + ow / 2
        p.drawLine(QPointF(x0, y + mm(0.6)), QPointF(cx - d * 2, y + mm(0.6))); p.drawLine(QPointF(cx + d * 2, y + mm(0.6)), QPointF(x0 + ow, y + mm(0.6)))
        p.setBrush(col); p.drawPolygon(QPolygonF([QPointF(cx, y + mm(0.6) - d), QPointF(cx + d, y + mm(0.6)), QPointF(cx, y + mm(0.6) + d), QPointF(cx - d, y + mm(0.6))]))
    p.restore()


class SeparatorItem(Item):
    def __init__(self, ctx, width, style=None):
        L = ctx.th["layout"]; self.style = style or L.get("separator", "line"); self.col = L.get("separator_color"); self.lw = L.get("separator_w", 0.3)
        gap = mm(_num(L.get("separator_gap"), 3.0)); self.w = width; self.atomic = True
        self.h = 0.0 if self.style == "none" else mm(2.0) + (mm(2.0) if self.style in ("ornament", "double") else 0.0)
        self.before = gap; self.after = gap

    def paint(self, p, x, y):
        if self.style == "none": return
        _paint_rule(p, self.style, x, y + mm(1.0), self.w, {"rule_color": self.col, "rule_w": self.lw}, "center")


class CodeItem(TextItem):
    pass


# ------------------------------------------------------------------------------ figures (image rows, card groups, sequences)

@dataclass
class _Entry:
    img: object            # QImage or None (placeholder)
    w: float
    h: float
    label: str = ""
    cap: object = None     # TextItem
    border: bool = False
    shadow: bool = False
    missing: str = ""
    highlight: bool = False
    group: int = 0


class FigureItem(Item):
    def __init__(self, ctx, width, tokens, opts, caption="", scale=1.0, default_w=None):
        self.ctx = ctx; self.w = width; self.tokens = tokens; self.opts = opts; self.caption_text = caption; self.scale = scale; self.atomic = True
        self.default_w = default_w; self.keep_next = False
        im = ctx.th["image"]; self.im = im
        self.gap = mm(_num(opts.get("gap"), im["spacing"])) * scale; self.ggap = mm(_num(opts.get("group_gap"), im["group_gap"])) * scale
        self.align = opts.get("align", im["align"]) if opts.get("align", im["align"]) in ("left", "center", "right") else "center"
        self.valign = opts.get("valign", "bottom")
        self.before = mm(_num(opts.get("before"), im["before"])); self.after = mm(_num(opts.get("after"), im["after"]))
        self.fit = _flag(opts.get("fit"), bool(im.get("fit_row")))          # keep the whole row on one line: scale every card, gap and separator together
        self._build()
        for _ in range(6):
            if not self.fit or not self.lines: break
            lw = max(self.line_width(ln) for ln in self.lines)
            if lw <= self.w + 0.5: break
            self.scale *= self.w / lw * 0.998; self.gap = mm(_num(opts.get("gap"), im["spacing"])) * self.scale; self.ggap = mm(_num(opts.get("group_gap"), im["group_gap"])) * self.scale
            self._build()
        self._check_size(self.scale < 0.999)

    def _check_size(self, shrunk):
        minw = _num(self.opts.get("min"), self.im["min_width"])
        ws = [e[1].w for ln in self.lines for e in ln if e[0] == "img"]
        if shrunk and ws and minw > 0 and min(ws) < mm(minw) - 0.5:
            self.notes = (f"figure '{(self.caption_text or 'without caption')[:40]}' shrinks its pictures to {min(ws) / PX_PER_MM:.1f} mm (minimum {minw:g} mm)",)

    def _build(self):
        ctx, opts, im = self.ctx, self.opts, self.im
        border_all, shadow_all = _flag(opts.get("border"), im["border"]), _flag(opts.get("shadow"), im["shadow"])
        dw = _num(opts.get("width"), self.default_w or ctx.rb.card_width)
        items = []                                                       # ("img", _Entry) | ("sep", kind)
        step = 0; group = 0
        for t in self.tokens:
            if t[0] == "sep":
                if t[1] == "|": group += 1
                items.append(("sep", t[1])); continue
            info = t[1]
            wmm = (info["width"] if info["width"] else dw) * self.scale
            src = ctx.source_image(info["kind"], info["ref"]) if info else None
            f = info["flags"]
            if src is None:
                ctx.warn(f"image source not allowed (only card:, cardback:, asset:): {info['ref']}" if info["kind"] == "blocked" else f"image not found: {info['kind']}:{info['ref']}")
                ww = mm(wmm); hh = ww * 1.4
                e = _Entry(None, ww, hh, missing=f"{info['kind']}:{info['ref']}")
            else:
                ww = max(8, int(mm(wmm))); e = _Entry(src.scaledToWidth(ww, Qt.SmoothTransformation) if src.width() != ww else src, ww, 0)
                e.h = e.img.height()
            e.border = _flag(f.get("border"), border_all); e.shadow = _flag(f.get("shadow"), shadow_all)
            cap = info["caption"] or (info["alt"] if opts.get("captions") in ("alt", True, "on") else "")
            if cap: e.cap = TextItem(ctx, cap, "caption", e.w + 0.9 * self.gap, align="center")     # never wider than its own slot
            e.highlight = _flag(f.get("highlight"), False); e.group = group
            if _flag(opts.get("steps")) or "step" in f:
                step += 1; e.label = str(step if f.get("step") in (None, True) else f["step"])
            items.append(("img", e))
        # flow into lines (wrap when the row is too wide; a wide first image is scaled to fit)
        lines, cur, x = [], [], 0.0
        for kind, v in items:
            if kind == "sep":
                gap = self.ggap if v == "|" else self.gap
                cw = mm(5) * self.scale if v != "|" else 0.0
                if cur: cur.append(("sep", v, gap, cw)); x += gap * (2 if v != "|" else 1) + cw
                continue
            need = v.w + (self.gap if cur and cur[-1][0] == "img" else 0)
            if cur and not self.fit and x + need > self.w + 0.5:
                while cur and cur[-1][0] == "sep": cur.pop()
                lines.append(cur); cur, x = [], 0.0; need = v.w
            if v.w > self.w and not self.fit:
                k = self.w / v.w
                v.w = self.w; v.h *= k
                if v.img is not None: v.img = v.img.scaledToWidth(int(v.w), Qt.SmoothTransformation)
                ctx.warn("an image is wider than the page text area and was scaled down")
            if cur and cur[-1][0] == "img": x += self.gap
            cur.append(("img", v)); x += v.w
        while cur and cur[-1][0] == "sep": cur.pop()
        if cur: lines.append(cur)
        self.lines = lines
        self.line_h = [max([e[1].h + (e[1].cap.h + mm(1.0) if e[1].cap else 0) for e in ln if e[0] == "img"] or [0]) for ln in lines]
        self.cap_item = TextItem(ctx, self.caption_text, "caption", self.w, align="center") if self.caption_text else None
        names = [x.strip() for x in str(opts.get("groups") or "").split(";")] if isinstance(opts.get("groups"), str) else []
        self.group_caps = []                                             # per line: [(x0, width, TextItem)] relative to the line start
        for ln in lines:
            spans = {}; xx = 0.0; prev = None
            for e in ln:
                if e[0] == "img":
                    if prev == "img": xx += self.gap
                    g = e[1].group; a, b = spans.get(g, (xx, xx)); spans[g] = (min(a, xx), xx + e[1].w); xx += e[1].w
                else: xx += e[2] if e[1] == "|" else 2 * e[2] + e[3]
                prev = e[0]
            self.group_caps.append([(a - self.ggap * 0.4, b - a + self.ggap * 0.8, TextItem(ctx, names[g], "caption", b - a + self.ggap * 0.8, align="center"))
                                    for g, (a, b) in sorted(spans.items()) if g < len(names) and names[g]])
        self.group_h = [max([t.h for _, _, t in gc] or [-mm(1.0)]) + mm(1.0) for gc in self.group_caps]
        pad = mm(1.2)
        self.cap_gap = max(mm(_num(im["caption_gap"], 1.0)), self.cap_item.before) if self.cap_item else 0.0
        self.h = sum(self.line_h) + sum(self.group_h) + pad * max(0, len(lines) - 1) + (self.cap_item.h + self.cap_gap if self.cap_item else 0)
        self.h = max(self.h, 1.0)

    def line_width(self, ln):
        w = 0.0; prev = None
        for e in ln:
            if e[0] == "img":
                if prev == "img": w += self.gap                  # same rule as paint(): no extra gap after a separator
                w += e[1].w
            else: w += 2 * e[2] + e[3] if e[1] != "|" else e[2]     # must equal what paint() advances
            prev = e[0]
        return w

    def fit_height(self, maxh):
        if self.h <= maxh: return self
        k = max(0.2, (maxh - 1) / self.h * self.scale / self.scale) * 0.98
        n = FigureItem(self.ctx, self.w, self.tokens, self.opts, self.caption_text, self.scale * k, self.default_w)
        n.before, n.after = self.before, self.after; n.line = self.line
        n._check_size(True)
        self.ctx.warn("a figure was taller than the page and was scaled down")
        return n

    def paint(self, p, x, y):
        im = self.im; yy = y; p.save(); p.setRenderHint(QPainter.SmoothPixmapTransform)
        for ln, lh, gcaps, gh in zip(self.lines, self.line_h, self.group_caps, self.group_h):
            lw = self.line_width(ln)
            xx = x + (self.w - lw) / 2 if self.align == "center" else x + self.w - lw if self.align == "right" else x
            prev = None
            for e in ln:
                if e[0] == "img":
                    if prev == "img": xx += self.gap
                    v = e[1]; iy = yy + ((lh - v.h - (v.cap.h + mm(1.0) if v.cap else 0)) if self.valign == "bottom" else 0 if self.valign == "top" else (lh - v.h - (v.cap.h + mm(1.0) if v.cap else 0)) / 2)
                    self._paint_img(p, v, xx, iy); xx += v.w
                else:
                    kind, gap, cw = e[1], e[2], e[3]
                    if kind == "|":
                        xx += gap / 2; pen = QPen(qcolor(im["border_color"], QColor("#888888"))); pen.setWidthF(max(1.0, mm(0.25))); pen.setStyle(Qt.DashLine); p.setPen(pen)
                        p.drawLine(QPointF(xx, yy), QPointF(xx, yy + lh)); xx += gap / 2
                    else:
                        xx += gap; self._paint_sym(p, kind, xx, yy, cw, lh); xx += cw + gap
                prev = e[0]
            x0 = x + (self.w - lw) / 2 if self.align == "center" else x + self.w - lw if self.align == "right" else x
            for gx, gw, t in gcaps: t.paint(p, x0 + gx, yy + lh + mm(1.0))
            yy += lh + gh + mm(1.2)
        if self.cap_item:
            yy = y + sum(self.line_h) + sum(self.group_h) + mm(1.2) * max(0, len(self.lines) - 1) + self.cap_gap
            self.cap_item.paint(p, x, yy)
        p.restore()

    def _paint_img(self, p, v, x, y):
        r = QRectF(x, y, v.w, v.h)
        if v.shadow:
            off = mm(_num(self.im["shadow_offset"], 0.8)); sc = qcolor(self.im["shadow_color"], QColor(0, 0, 0, 60))
            p.setPen(Qt.NoPen); p.setBrush(sc); p.drawRoundedRect(r.translated(off, off), mm(2.0), mm(2.0)); p.setBrush(QColor(0, 0, 0)); p.setBrush(Qt.NoBrush)
        if v.img is None:
            pen = QPen(QColor("#999999")); pen.setStyle(Qt.DashLine); pen.setWidthF(max(1.0, mm(0.3))); p.setPen(pen); p.setBrush(QColor("#f4f4f4")); p.drawRect(r)
            f = QFont(self.ctx.rb.font); f.setPixelSize(int(self.ctx.rb.font_size * 0.7 * LAYOUT_DPI / 72.0)); p.setFont(f); p.setPen(QColor("#777777"))
            p.drawText(r.adjusted(mm(1), mm(1), -mm(1), -mm(1)), Qt.AlignCenter | Qt.TextWordWrap, "missing\n" + v.missing)
        else:
            p.drawImage(r, v.img)
        if v.border:
            pen = QPen(qcolor(self.im["border_color"], QColor("#888888"))); pen.setWidthF(max(1.0, mm(_num(self.im["border_w"], 0.25)))); p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, mm(2.0), mm(2.0))
        if v.highlight:
            pen = QPen(qcolor(self.im["highlight_color"], QColor("#e8a100"))); pen.setWidthF(mm(0.8)); p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(-mm(0.6), -mm(0.6), mm(0.6), mm(0.6)), mm(2.4), mm(2.4))
        if v.label:
            d = max(mm(3.0), min(mm(5.0), v.w * 0.34)); br = QRectF(x - mm(0.6), y - mm(0.6), d, d)
            p.setPen(Qt.NoPen); p.setBrush(qcolor(self.im["arrow_color"], QColor("#444444"))); p.drawEllipse(br)
            f = QFont("Segoe UI"); f.setBold(True); f.setPixelSize(max(6, int(d * 0.66))); p.setFont(f); p.setPen(QColor("#ffffff")); p.drawText(br, Qt.AlignCenter, v.label[:2])
            p.setBrush(Qt.NoBrush)
        if v.cap: v.cap.paint(p, x + (v.w - v.cap.w) / 2, y + v.h + mm(1.0))

    def _paint_sym(self, p, kind, x, y, w, lh):
        col = qcolor(self.im["arrow_color"], QColor("#666666")); pen = QPen(col); pen.setWidthF(max(1.5, mm(0.5))); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen); cy = y + lh / 2; s = w / 2
        if kind == "->":
            p.drawLine(QPointF(x, cy), QPointF(x + w, cy)); p.drawLine(QPointF(x + w - s * 0.9, cy - s * 0.9), QPointF(x + w, cy)); p.drawLine(QPointF(x + w - s * 0.9, cy + s * 0.9), QPointF(x + w, cy))
        elif kind == "+":
            p.drawLine(QPointF(x, cy), QPointF(x + w, cy)); p.drawLine(QPointF(x + s, cy - s), QPointF(x + s, cy + s))
        elif kind == "=":
            p.drawLine(QPointF(x, cy - s * 0.4), QPointF(x + w, cy - s * 0.4)); p.drawLine(QPointF(x, cy + s * 0.4), QPointF(x + w, cy + s * 0.4))


def figure_tokens(text):
    """Image tokens (and separators |, ->, +, =) of a figure/image row in reading order -> [("img", info) | ("sep", s)]"""
    toks = []
    for ln in text.split("\n"):
        pos = 0
        for m in P.IMG_ANY.finditer(ln):
            for word in ln[pos:m.start()].split():
                if word in P.SEPARATORS: toks.append(("sep", word))
            info = P.parse_image(m.group(1), m.group(2), m.group(3))
            toks.append(("img", info or {"alt": m.group(1), "kind": "blocked", "ref": m.group(2)[:30], "width": None, "caption": "", "flags": {}}))
            pos = m.end()
        for word in ln[pos:].split():
            if word in P.SEPARATORS: toks.append(("sep", word))
    return toks


# ------------------------------------------------------------------------------ flow splitting (callouts, columns, cover)

def flow_height(items):
    h, prev = 0.0, None
    for it in items:
        h += (max(prev.after, it.before) if prev is not None else 0.0) + it.h; prev = it
    return h


def split_flow(items, avail, ctx, force=False):
    """Take as many leading items as fit in `avail`; split the first non-fitting one when allowed. -> (head, rest) or None if nothing fits."""
    head, y, prev = [], 0.0, None
    for i, it in enumerate(items):
        gap = max(prev.after, it.before) if prev is not None else 0.0
        if y + gap + it.h <= avail + 0.01:
            head.append(it); y += gap + it.h; prev = it; continue
        sp = it.split(avail - y - gap, force and not head)
        if sp is not None:
            head.append(sp[0]); return head, [sp[1]] + list(items[i + 1:])
        if not head and force:
            head.append(it); return head, list(items[i + 1:])
        break
    n = len(head)
    while n and n < len(items) and head[n - 1].keep_next: n -= 1       # never end a part with a heading
    if n < len(head):
        head = head[:n]
    if not head: return None
    rest = list(items[len(head):])
    return (head, rest) if rest else (head, [])


def paint_flow(p, items, x, y):
    prev = None; yy = y
    for it in items:
        if prev is not None: yy += max(prev.after, it.before)
        it.paint(p, x, yy); yy += it.h; prev = it
    return yy


# ------------------------------------------------------------------------------ callouts

def _icon(p, kind, icon, x, y, s, col):
    p.save(); p.setPen(Qt.NoPen); p.setBrush(col)
    if icon == "star" or (icon == "auto" and kind == "tip"):
        pts = []
        for i in range(10):
            r = s / 2 * (1.0 if i % 2 == 0 else 0.45); a = -math.pi / 2 + i * math.pi / 5
            pts.append(QPointF(x + s / 2 + r * math.cos(a), y + s / 2 + r * math.sin(a)))
        p.drawPolygon(QPolygonF(pts))
    elif icon == "auto" and kind == "warning":
        p.drawPolygon(QPolygonF([QPointF(x + s / 2, y), QPointF(x + s, y + s * 0.92), QPointF(x, y + s * 0.92)]))
        _glyph(p, "!", x, y + s * 0.18, s, s * 0.74)
    elif icon == "auto" and kind == "example":
        p.drawEllipse(QRectF(x, y, s, s)); p.setBrush(QColor("#ffffff"))
        p.drawPolygon(QPolygonF([QPointF(x + s * 0.38, y + s * 0.28), QPointF(x + s * 0.72, y + s * 0.5), QPointF(x + s * 0.38, y + s * 0.72)]))
    else:
        p.drawEllipse(QRectF(x, y, s, s))
        _glyph(p, {"auto": {"important": "!", "note": "i", "custom": "•"}.get(kind, "i")}.get(icon, icon), x, y, s, s)
    p.restore()


def _glyph(p, ch, x, y, w, h):
    f = QFont("Segoe UI"); f.setPixelSize(max(6, int(h * 0.72))); f.setBold(True); p.setFont(f); p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(x, y, w, h), Qt.AlignCenter, ch)


class CalloutItem(Item):
    def __init__(self, ctx, width, kind, title, opts, children_fn):
        self.ctx = ctx; self.w = width; self.kind = kind; self.opts = opts; self.atomic = False
        cs = dict(ctx.th["callouts"].get(kind) or ctx.th["callouts"]["custom"])
        for k in ("bg", "border", "accent", "icon_color", "title_color", "body_color"):
            if opts.get(k) is not None and isinstance(opts.get(k), str): cs[k] = opts[k]
        for k, a in (("padding", "padding"), ("radius", "radius"), ("border_w", "border_w"), ("accent_w", "accent_w")):
            if k in opts: cs[a] = _num(opts[k], cs[a])
        if opts.get("icon") is not None: cs["icon"] = str(opts["icon"])
        self.cs = cs
        self.pad = mm(cs["padding"]); self.bw = mm(cs["border_w"]); self.aw = mm(cs["accent_w"]); self.rad = mm(cs["radius"])
        title = title if title else ("" if _flag(opts.get("notitle")) else str(cs.get("title", "")) if kind != "quote" else "")
        self.title_text = title
        icon = cs["icon"] if title else "none"
        self.icon = icon; self.icon_s = mm(4.2) if icon != "none" else 0.0
        self.inner_x = self.bw + self.aw + self.pad
        self.inner_w = max(20.0, width - self.inner_x - self.bw - self.pad)
        self.title_item = None
        if title:
            tst = dict(ctx.style("callout_title"))
            if cs.get("title_color"): tst["color"] = cs["title_color"]
            tw = self.inner_w - (self.icon_s + mm(1.6) if self.icon_s else 0)
            self.title_item = TextItem(ctx, title, "callout_title", tw, style=tst, plain=True, splittable=False)
        self.body_color = cs.get("body_color") or ""
        self.kids = children_fn(self.inner_w, cs)
        self.first = True; self.last = True
        self.before = mm(cs["margin_before"]); self.after = mm(cs["margin_after"])
        self._h()
        self.small_together = True

    def _clone(self, kids, first, last):
        c = object.__new__(CalloutItem); c.__dict__.update(self.__dict__)
        c.kids, c.first, c.last = kids, first, last
        if not first: c.before = 0.0
        if not last: c.after = 0.0
        c._h(); return c

    def _title_h(self):
        if not (self.title_item and self.first): return 0.0
        return max(self.title_item.h, self.icon_s) + mm(1.2)

    def _h(self):
        self.h = self.pad * (2 if self.first and self.last else 1) + (self.pad if not (self.first and self.last) else 0) + self._title_h() + flow_height(self.kids)
        self.h = max(self.h, self.pad * 2)

    def min_h(self, ctx):
        k = self.kids[0].min_h(ctx) if self.kids else 0
        return self.pad + self._title_h() + k

    def split(self, avail, force=False):
        room = avail - self.pad - self._title_h() - self.pad
        if room <= 0: return None
        r = split_flow(self.kids, room, self.ctx, force)
        if r is None or not r[1]: return None
        return self._clone(r[0], self.first, False), self._clone(r[1], False, self.last)

    def paint(self, p, x, y):
        cs = self.cs; h = self.h; w = self.w
        p.save()
        path = QPainterPath(); r = QRectF(x, y, w, h)
        round_top = self.first; round_bot = self.last
        rad = self.rad
        path.addRoundedRect(r, rad, rad) if rad > 0 and round_top and round_bot else path.addRect(r)
        bg = qcolor(cs.get("bg"))
        if bg: p.fillPath(path, bg)
        acc = qcolor(cs.get("accent"))
        if acc and self.aw > 0:
            p.save(); p.setClipPath(path); p.fillRect(QRectF(x, y, self.bw + self.aw, h), acc); p.restore()
        bc = qcolor(cs.get("border"))
        if bc and self.bw > 0:
            pen = QPen(bc); pen.setWidthF(self.bw); p.setPen(pen); p.setBrush(Qt.NoBrush)
            if rad > 0 and round_top and round_bot: p.drawRoundedRect(r.adjusted(self.bw / 2, self.bw / 2, -self.bw / 2, -self.bw / 2), rad, rad)
            else:
                rr = r.adjusted(self.bw / 2, 0, -self.bw / 2, 0); p.drawLine(rr.topLeft(), rr.bottomLeft()); p.drawLine(rr.topRight(), rr.bottomRight())
                if round_top: p.drawLine(rr.topLeft(), rr.topRight())
                if round_bot: p.drawLine(rr.bottomLeft(), rr.bottomRight())
        cx = x + self.inner_x; cy = y + self.pad
        if self.title_item and self.first:
            tx = cx
            if self.icon_s:
                _icon(p, self.kind, self.icon, cx, cy + (self.title_item.h - self.icon_s) / 2 if self.title_item.h > self.icon_s else cy, self.icon_s, qcolor(cs.get("icon_color"), acc or QColor("#666666")))
                tx = cx + self.icon_s + mm(1.6)
            self.title_item.paint(p, tx, cy + (self.icon_s - self.title_item.h) / 2 if self.icon_s > self.title_item.h else cy)
            cy += self._title_h()
        paint_flow(p, self.kids, cx, cy)
        p.restore()


# ------------------------------------------------------------------------------ columns

class ColumnsItem(Item):
    def __init__(self, ctx, width, widths, gap, valign, cols):
        self.ctx = ctx; self.w = width; self.cw = widths; self.gap = gap; self.valign = valign; self.cols = cols
        self.before = mm(ctx.th["layout"]["column_before"]); self.after = mm(ctx.th["layout"]["column_after"])
        self.first = True; self._h()

    def _h(self): self.h = max([flow_height(c) for c in self.cols] or [0.0])

    def _clone(self, cols, first):
        c = object.__new__(ColumnsItem); c.__dict__.update(self.__dict__); c.cols = cols; c.first = first
        if not first: c.before = 0.0
        c._h(); return c

    def min_h(self, ctx): return max([c[0].min_h(ctx) for c in self.cols if c] or [0.0])

    def split(self, avail, force=False):
        heads, rests = [], []
        for c in self.cols:
            r = split_flow(c, avail, self.ctx, force) if c else ([], [])
            if r is None: heads.append([]); rests.append(list(c))
            else: heads.append(r[0]); rests.append(r[1])
        if not any(heads) or not any(rests): return None
        return self._clone(heads, self.first), self._clone(rests, False)

    def paint(self, p, x, y):
        xx = x
        for c, w in zip(self.cols, self.cw):
            ch = flow_height(c); off = {"top": 0.0, "middle": (self.h - ch) / 2, "bottom": self.h - ch}.get(self.valign, 0.0)
            paint_flow(p, c, xx, y + off); xx += w + self.gap


# ------------------------------------------------------------------------------ tables

class TableItem(Item):
    def __init__(self, ctx, width, block):
        self.ctx = ctx; self.w = width; self.atomic = False
        t = dict(ctx.th["table"]); o = block.opts
        for k in ("head_bg", "head_color", "row_bg", "alt_bg", "border_color"):
            if isinstance(o.get(k), str): t[k] = o[k]
        for k in ("border_w", "padding", "before", "after"):
            if k in o: t[k] = _num(o[k], t[k])
        for k in ("halign", "valign"):
            if o.get(k) in ("left", "center", "right", "top", "middle", "bottom"): t[k] = o[k]
        for k in ("repeat_header", "outer_border", "inner_vertical"):
            if k in o: t[k] = _flag(o[k], t[k])
        if "stripe" in o and not _flag(o["stripe"], True): t["alt_bg"] = ""
        self.t = t; self.pad = mm(t["padding"]); self.bw = mm(t["border_w"]); self.rad = mm(t["radius"])
        rows = block.rows; nc = len(rows[0]); self.nc = nc
        # column widths
        rel = None
        if o.get("widths"):
            try: rel = [float(v) for v in re.split(r"[,\s:]+", str(o["widths"]).strip()) if v]
            except ValueError: rel = None
            if rel and len(rel) != nc: ctx.warn(f"table widths has {len(rel)} values for {nc} columns - ignored"); rel = None
        hs, cs = ctx.style("table_head"), ctx.style("table_cell")
        if rel is None:
            nat = []
            for c in range(nc):
                wmax = 0.0; wmin = 0.0
                for r, row in enumerate(rows):
                    d = QTextDocument(); d.documentLayout().setPaintDevice(ctx.dev); ctx.keep.append(d); d.setDocumentMargin(0)
                    d.setDefaultFont(ctx.font(hs if r == 0 else cs)); d.setMarkdown(HTML_RE.sub("&lt;", row[c]) or " ")
                    wmax = max(wmax, d.idealWidth())
                    words = [wd for wd in re.split(r"\s+", re.sub(r"[*_`\[\]()!]", "", row[c])) if wd]
                    if words:
                        d.setPlainText(max(words, key=len)); wmin = max(wmin, d.idealWidth())
                nat.append((max(wmin, mm(6)), max(wmax, mm(6))))
            avail = width - 2 * self.pad * nc
            total = sum(n[1] for n in nat)
            if total <= avail: ws = [n[1] + (avail - total) * n[1] / total for n in nat]
            else:
                mins = [n[0] for n in nat]; extra = max(0.0, avail - sum(mins)); room = [n[1] - n[0] for n in nat]; tr = sum(room) or 1.0
                ws = [mins[i] + extra * room[i] / tr for i in range(nc)]
            self.colw = [w_ + 2 * self.pad for w_ in ws]
        else:
            tot = sum(rel); self.colw = [width * v / tot for v in rel]
        sc = width / sum(self.colw); self.colw = [c * sc for c in self.colw]
        self.rows = []                                    # (cells[TextItem], height, is_header)
        for r, row in enumerate(rows):
            cells = []; hh = 0.0
            for c in range(nc):
                al = (block.aligns[c] if block.aligns[c] else t["halign"])
                if r == 0:
                    st = dict(hs); st["color"] = t["head_color"] or hs["color"]
                else: st = dict(cs)
                st["before"] = 0.0; st["after"] = 0.0
                cells.append(TextItem(ctx, row[c] or " ", "table_cell", max(10.0, self.colw[c] - 2 * self.pad), style=st, align=al, splittable=False))
                hh = max(hh, cells[-1].h)
            self.rows.append((cells, hh + 2 * self.pad, r == 0))
        self.header = self.rows[0]; self.body = self.rows[1:]; self.has_header = True
        self._cur = list(self.rows); self.first = True; self.repeat = t["repeat_header"]
        self.before = mm(t["before"]); self.after = mm(t["after"])
        self._h()

    def _h(self): self.h = sum(r[1] for r in self._cur)

    def min_h(self, ctx): return sum(r[1] for r in self._cur[:2])

    def _clone(self, rows, first):
        c = object.__new__(TableItem); c.__dict__.update(self.__dict__); c._cur = rows; c.first = first
        if not first: c.before = 0.0
        c._h(); return c

    def split(self, avail, force=False):
        rows = self._cur; has_head = bool(rows and rows[0][2])
        used = 0.0; k = 0
        for i, r in enumerate(rows):
            if used + r[1] <= avail + 0.01: used += r[1]; k = i + 1
            else: break
        need = 2 if has_head else 1
        if k < need or k >= len(rows): return None
        head, rest = rows[:k], rows[k:]
        if self.repeat and has_head and rest and not rest[0][2]: rest = [self.header] + rest
        if len(rest) == (1 if (self.repeat and has_head) else 0): return None
        return self._clone(head, self.first), self._clone(rest, False)

    def paint(self, p, x, y):
        t = self.t; p.save()
        bc = qcolor(t["border_color"]); head_bg = qcolor(t["head_bg"]); alt = qcolor(t["alt_bg"]); rowbg = qcolor(t["row_bg"])
        yy = y; body_i = 0
        clip = QPainterPath(); clip.addRoundedRect(QRectF(x, y, self.w, self.h), self.rad, self.rad) if self.rad > 0 else clip.addRect(QRectF(x, y, self.w, self.h))
        p.setClipPath(clip)
        for cells, rh, is_head in self._cur:
            bg = head_bg if is_head else (alt if (body_i % 2 == 1 and alt) else rowbg)
            if not is_head: body_i += 1
            if bg: p.fillRect(QRectF(x, yy, self.w, rh), bg)
            xx = x
            for c, cell in enumerate(cells):
                va = self.t["valign"]; off = {"top": 0.0, "middle": (rh - 2 * self.pad - cell.h) / 2, "bottom": rh - 2 * self.pad - cell.h}.get(va, 0.0)
                cell.paint(p, xx + self.pad, yy + self.pad + off); xx += self.colw[c]
            yy += rh
        if bc and self.bw > 0:
            pen = QPen(bc); pen.setWidthF(max(1.0, self.bw)); p.setPen(pen)
            yy = y
            for i, (cells, rh, is_head) in enumerate(self._cur):
                yy += rh
                if i < len(self._cur) - 1 or t["outer_border"]: p.drawLine(QPointF(x, yy), QPointF(x + self.w, yy))
            if t["outer_border"]: p.drawLine(QPointF(x, y), QPointF(x + self.w, y))
            xx = x
            for c in range(self.nc + 1):
                if (t["inner_vertical"] and 0 < c < self.nc) or (t["outer_border"] and c in (0, self.nc)): p.drawLine(QPointF(xx, y), QPointF(xx, y + self.h))
                if c < self.nc: xx += self.colw[c]
        p.restore()


# ------------------------------------------------------------------------------ building items from blocks

def _fit_words(ctx, st, text, width):
    """Shrink a heading only as far as needed for its longest word to fit on one line."""
    words = re.sub(r"[*_`\[\]()!#]", "", text).split()
    if not words: return
    d = QTextDocument(); d.documentLayout().setPaintDevice(ctx.dev); ctx.keep.append(d); d.setDocumentMargin(0)
    room = width - mm(_num(st.get("indent"), 0.0)) - mm(1.0)
    for _ in range(8):                                    # letter spacing does not scale with the size, so narrow in steps
        d.setDefaultFont(ctx.font(st)); d.setPlainText(max(words, key=len)); w = d.idealWidth()
        if w <= room: return
        st["size"] = _num(st.get("size"), 1.0) * room / w * 0.96


def _body_style(ctx, base):
    """Style for paragraphs/lists: the theme's body/list style, or the callout body / quote style inside boxes."""
    if not ctx.callout: return dict(ctx.style(base))
    name, col = ctx.callout[-1]; st = dict(ctx.style(name))
    if base == "list": st["after"] = ctx.style("list")["after"]
    if col: st["color"] = col
    return st


def build_items(ctx, blocks, width, cover=False):
    out = []
    th = ctx.th
    pending = []                                                     # (first new index, block) to stamp the source line
    for bi, b in enumerate(blocks):
        t = b.t
        while pending:
            k, ln = pending.pop()
            for x in out[k:]:
                if x is not PAGEBREAK and not x.line: x.line = ln
        pending.append((len(out), b.line))
        if t == "pagebreak": out.append(PAGEBREAK)
        elif t == "page": out.append(PageDirective(b.opts))
        elif t == "heading":
            lvl = min(b.level, 3) if not cover else 1
            name = ("cover_title" if b.level == 1 else "cover_subtitle") if cover else f"h{lvl}"
            st = dict(ctx.style(name))
            if b.level > 3 and not cover: st["size"] = 1.0; st["rule"] = "none"; st["before"] = st["before"] * 0.8
            _fit_words(ctx, st, b.text, width)
            it = TextItem(ctx, b.text, name, width, style=st, splittable=False, extra={"keep_next": not cover})
            it.label = b.text
            if not cover:
                rb = ctx.rb
                if b.opts.get("pagebreak") or (not b.opts.get("nobreak") and ((b.level == 1 and rb.break_h1) or (b.level == 2 and rb.break_h2))): it.brk = "section"
            out.append(it)
        elif t == "doctitle":
            out.append(TextItem(ctx, b.text, "title", width, splittable=False, extra={"keep_next": True}))
        elif t == "para":
            if cover:
                cs_ = ctx.style("cover_subtitle"); st = dict(ctx.style("body")); st.update(align=cs_["align"], color=cs_["color"], font=cs_.get("font") or st.get("font"))
                out.append(TextItem(ctx, b.text, "body", width, style=st))
            else:
                out.append(TextItem(ctx, b.text, "body", width, style=_body_style(ctx, "body")))
                nxt = blocks[bi + 1].t if bi + 1 < len(blocks) else ""
                if b.text.rstrip().endswith(":") and nxt in ("figure", "images", "table", "list"): out[-1].keep_next = True; out[-1].label = b.text[:40]
        elif t == "list":
            out.append(TextItem(ctx, b.text, "list", width, style=_body_style(ctx, "list")))
        elif t == "code":
            st = dict(ctx.style("body")); st.update(bg="#efefef", bg_pad=1.6, size=0.9, color="#222222", after=2.0)
            out.append(TextItem(ctx, b.text or " ", "body", width, style=st, plain=True, mono=True, splittable=False))
        elif t == "table":
            out.append(TableItem(ctx, width, b))
        elif t == "hr":
            out.append(SeparatorItem(ctx, width))
        elif t == "separator":
            out.append(SeparatorItem(ctx, width, b.opts.get("style")))
        elif t == "spacer":
            out.append(Spacer(width, mm(_num(b.opts.get("h"), 6.0))))
        elif t == "quote":
            def qkids(iw, cs, k=b.kids):
                ctx.callout.append(("quote", cs.get("body_color") or ""))
                try: items = build_items(ctx, k, iw)
                finally: ctx.callout.pop()
                return [x for x in items if x is not PAGEBREAK and not isinstance(x, PageDirective)]
            out.append(CalloutItem(ctx, width, "quote", "", {"notitle": True}, qkids))
        elif t == "callout":
            kind = b.opts.get("kind", "custom")
            if b.opts.get("plain"):
                out.extend(build_items(ctx, b.kids, width)); continue
            def kids(iw, cs, k=b.kids):
                ctx.callout.append(("callout_body", cs.get("body_color") or ""))
                try: items = build_items(ctx, k, iw)
                finally: ctx.callout.pop()
                return [x for x in items if x is not PAGEBREAK and not isinstance(x, PageDirective)]
            out.append(CalloutItem(ctx, width, kind, b.title, b.opts, kids))
        elif t == "columns":
            gap = mm(_num(b.opts.get("gap"), th["layout"]["column_gap"])); n = len(b.cols)
            avail = width - gap * (n - 1); tot = sum(b.aligns)
            ws = [avail * v / tot for v in b.aligns]
            cols = []
            for c, w_ in zip(b.cols, ws):
                its = build_items(ctx, c.kids, w_)
                if any(x is PAGEBREAK for x in its): ctx.warn("a page break inside a column is ignored")
                cols.append([x for x in its if x is not PAGEBREAK and not isinstance(x, PageDirective)])
            out.append(ColumnsItem(ctx, width, ws, gap, b.opts.get("valign", "top") if b.opts.get("valign") in ("top", "middle", "bottom") else "top", cols))
        elif t == "column":
            out.extend(build_items(ctx, b.kids, width))
        elif t == "figure":
            toks = figure_tokens(b.text)
            if not toks: ctx.warn(f"line {b.line}: figure without images"); continue
            out.append(FigureItem(ctx, width, toks, b.opts, b.title))
        elif t == "images":
            toks = figure_tokens(b.text)
            cap = ""
            imgs = [x for x in toks if x[0] == "img"]
            if len(imgs) == 1 and imgs[0][1].get("caption"):
                cap = imgs[0][1]["caption"]; imgs[0][1]["caption"] = ""
            out.append(FigureItem(ctx, width, toks, {}, cap))
        elif t == "cover":
            out.append(CoverItem(ctx, b, width))
        elif t in ("keep", "backcover"):
            kids_ = build_items(ctx, b.kids, width)
            if any(x is PAGEBREAK for x in kids_): ctx.warn(f"line {b.line}: a page break inside ':::{t}' is ignored")
            kids_ = [x for x in kids_ if x is not PAGEBREAK and not isinstance(x, PageDirective)]
            out.append(KeepItem(ctx, width, kids_, back=t == "backcover"))
        else:
            ctx.warn(f"line {b.line}: unsupported block '{t}' ignored")
    for k, ln in pending:
        for x in out[k:]:
            if x is not PAGEBREAK and not x.line: x.line = ln
    return out


class KeepItem(Item):
    """:::keep (content that stays on one page) and :::backcover (content reserved for the last page)."""
    keep_whole = True

    def __init__(self, ctx, width, kids, back=False):
        self.ctx = ctx; self.w = width; self.kids = kids; self.back = back
        self.before = kids[0].before if kids else 0.0; self.after = kids[-1].after if kids else 0.0
        self.line = kids[0].line if kids else 0
        self.h = flow_height(kids)

    def min_h(self, ctx): return self.h

    def split(self, avail, force=False):                               # only when nested in a box that itself has to split
        if not force: return None
        r = split_flow(self.kids, avail, self.ctx, True)
        if r is None or not r[1]: return None
        return KeepItem(self.ctx, self.w, r[0]), KeepItem(self.ctx, self.w, r[1])

    def paint(self, p, x, y): paint_flow(p, self.kids, x, y)


class CoverItem(Item):
    """The cover page: its own flow, styled by theme.cover, always alone on its page."""
    def __init__(self, ctx, block, width):
        self.ctx = ctx; self.w = width; self.opts = block.opts
        ctx.cover = True
        inner = width - 2 * mm(_num(ctx.th["cover"]["extra_margin"], 0.0))
        self.iw = inner
        self.kids = [x for x in build_items(ctx, block.kids, inner, cover=True) if x is not PAGEBREAK and not isinstance(x, PageDirective)]
        ctx.cover = False
        self.h = flow_height(self.kids); self.atomic = True
        self.valign = self.opts.get("valign") if self.opts.get("valign") in ("top", "middle", "bottom") else ctx.th["cover"]["valign"]

    def paint(self, p, x, y, avail_h=None):
        off = {"top": 0.0, "middle": max(0.0, ((avail_h or self.h) - self.h) / 2), "bottom": max(0.0, (avail_h or self.h) - self.h)}[self.valign]
        paint_flow(p, self.kids, x + (self.w - self.iw) / 2, y + off)


# ------------------------------------------------------------------------------ pagination

@dataclass
class PageLayout:
    kind: str = "regular"                         # cover | regular | blank (booklet padding) | back (reserved back cover)
    placed: list = field(default_factory=list)    # (item, y)
    overrides: dict = field(default_factory=dict)
    first_content: bool = False
    started: str = "auto"                         # why the page began: auto (ran out of room) | explicit | section | start
    notes: list = field(default_factory=list)     # layout warnings of this page


def _short_text(it):
    return isinstance(it, TextItem) and not it.keep_next and len(it.lines()) <= 3


def _trailing_lead(placed, nxt):
    """Index from which the page's last items belong to what follows (headings, separators, lead-in lines); len(placed) = none."""
    j = len(placed)
    while j:
        it = placed[j - 1][0]
        if it.keep_next or (isinstance(it, SeparatorItem) and j > 1 and placed[j - 2][0].keep_next): j -= 1
        elif (isinstance(nxt, (TableItem, FigureItem)) and _short_text(it) and j > 1 and placed[j - 2][0].keep_next): j -= 1     # heading + intro line + table
        else: break
    return j


def paginate(ctx, items, cw, ch, booklet=False):
    pages = []
    cur = PageLayout(started="start"); y = 0.0; prev = None; pending = {}
    kf = _num(ctx.th["layout"]["keep_fraction"], 0.55)
    back = [x for x in items if isinstance(x, KeepItem) and x.back]
    items = [x for x in items if not (isinstance(x, KeepItem) and x.back)]
    if back and items:
        last = max(i for i, x in enumerate(items) if x is not PAGEBREAK) if any(x is not PAGEBREAK for x in items) else -1
        while items and items[-1] is PAGEBREAK: items.pop()

    def newpage(why="auto", kind="regular"):
        nonlocal cur, y, prev
        pages.append(cur); cur = PageLayout(kind=kind, started=why); y = 0.0; prev = None

    def note(msg):
        full = f"page {len(pages) + 1}: {msg}"; ctx.warn(full); cur.notes.append(full)

    def place(it, gap):
        nonlocal y, prev, pending
        cur.placed.append((it, y + gap)); y += gap + it.h; prev = it
        for m in it.notes: note(m)
        if pending: cur.overrides.update(pending); pending = {}

    def heads_only():
        return bool(cur.placed) and _trailing_lead(cur.placed, None) == 0

    queue = list(items); i = 0; fresh = False                          # fresh = the empty current page was begun automatically
    while i < len(queue):
        it = queue[i]; i += 1
        if it is PAGEBREAK:
            if not cur.placed and fresh: fresh = False; cur.started = "explicit"; continue      # would only add a blank page
            if cur.placed and cur.placed[-1][0].keep_next:
                note(f"an explicit page break separates heading '{cur.placed[-1][0].label}' from its content")
            newpage("explicit"); fresh = False; continue
        if isinstance(it, PageDirective):
            pending.update(it.opts); continue
        if isinstance(it, CoverItem):
            if cur.placed or y > 0: newpage()
            cur.kind = "cover"; cur.placed.append((it, 0.0)); cur.overrides.update(pending); pending = {}
            if it.h > ch: note("the cover content is taller than the page and is clipped")
            newpage(); fresh = True; continue
        if isinstance(it, KeepItem) and it.h > ch + 0.5:
            note("a ':::keep' block is taller than one page and was split"); queue[i:i] = it.kids; continue
        if it.brk == "section" and cur.placed and not heads_only():
            newpage("section")
        elif it.brk == "section" and not cur.placed:
            cur.started = "section"
        while True:
            empty = not cur.placed
            gap = 0.0 if empty else max(prev.after if prev else 0.0, it.before)
            rem = ch - y - gap
            if it.h <= rem + 0.01:
                place(it, gap); fresh = False; break
            together = it.atomic or it.keep_whole or (it.h <= kf * ch)
            if empty and it.h > ch + 0.01:
                fit = it.fit_height(ch)
                if fit is not None and fit.h <= ch + 0.5:
                    it = fit; continue
            if not empty:
                sp = None if together else it.split(rem, False)
                if sp is None:
                    j = _trailing_lead(cur.placed, it)
                    if j == len(cur.placed):
                        newpage(); fresh = True; continue
                    if j > 0:                                          # headings move to the next page with their content
                        moved = [x for x, _ in cur.placed[j:]]; del cur.placed[j:]
                        newpage(); fresh = True
                        queue[i:i] = moved[1:] + [it]; it = moved[0]; continue
                    fit = it.fit_height(rem) if isinstance(it, FigureItem) else None     # page starts with the heading: keep them together
                    if fit is not None and fit.h <= rem + 0.5 and fit.scale >= 0.6 * it.scale:
                        it = fit; continue
                    sp = it.split(rem, True)
                    if sp is None:
                        note(f"heading '{cur.placed[-1][0].label}' could not be kept with the block that follows it (too large)")
                        newpage(); continue
            else:
                sp = it.split(rem, False) or it.split(rem, True)
                if sp is None:
                    note("an element does not fit on one page and was clipped"); place(it, gap); newpage(); fresh = True; break
            place(sp[0], gap); newpage(); fresh = True; it = sp[1]
    pages.append(cur)
    tail = [q for q in queue if not isinstance(q, PageDirective)]
    if len(pages) > 1 and not pages[-1].placed and not (tail and tail[-1] is PAGEBREAK):
        pages.pop()                                    # the empty page after a cover / full page is not wanted; an explicit trailing break keeps it
    if back:
        kids = [k for b_ in back for k in b_.kids]
        if booklet:
            while (len(pages) + 1) % 4: pages.append(PageLayout(kind="blank", started="auto"))
        pg = PageLayout(kind="back", started="section"); yy = 0.0; pv = None
        for k in kids:
            yy += max(pv.after, k.before) if pv is not None else 0.0
            pg.placed.append((k, yy)); yy += k.h; pv = k
        pages.append(pg)
        if yy > ch + 0.5:
            m = f"page {len(pages)}: the back cover content is taller than one page and is clipped"; ctx.warn(m); pg.notes.append(m)
    return pages


# ------------------------------------------------------------------------------ backgrounds, page chrome

_TEX = {}


def texture_tile(name):
    """A small seamless RGBA tile (deterministic) used as a paper/linen/dots/grid texture."""
    if name in _TEX: return _TEX[name]
    n = 256; rng = np.random.RandomState(11)
    a = np.zeros((n, n), np.float32); col = (110, 90, 60)
    if name == "paper":
        z = rng.rand(n, n).astype(np.float32); z = (z + np.roll(z, 1, 0) + np.roll(z, 1, 1) + np.roll(np.roll(z, 1, 0), 1, 1)) / 4
        a = np.clip((z - 0.35) * 2.2, 0, 1) ** 2 * 90
    elif name == "linen":
        x = np.arange(n); a = (np.sin(x * 2 * np.pi / 8)[None, :] * 0.5 + 0.5) * 22 + (np.sin(x * 2 * np.pi / 8)[:, None] * 0.5 + 0.5) * 22
        a = a + rng.rand(n, n) * 14; col = (90, 90, 90)
    elif name == "dots":
        yy, xx = np.mgrid[0:n, 0:n]; a = (((xx % 32) - 16) ** 2 + ((yy % 32) - 16) ** 2 < 6) * 70.0; col = (90, 90, 90)
    elif name == "grid":
        yy, xx = np.mgrid[0:n, 0:n]; a = ((xx % 32 == 0) | (yy % 32 == 0)) * 60.0; col = (90, 90, 90)
    arr = np.zeros((n, n, 4), np.uint8); arr[..., 0], arr[..., 1], arr[..., 2] = col[2], col[1], col[0]; arr[..., 3] = np.clip(a, 0, 255).astype(np.uint8)   # BGRA
    img = QImage(arr.data, n, n, n * 4, QImage.Format_ARGB32).copy()
    _TEX[name] = img
    return img


def _merge_bg(*cfgs):
    out = {}
    for i, c in enumerate(cfgs):
        active = i == 0 or any((c or {}).get(k) for k in ("bg_color", "bg_image", "bg_texture"))
        for k, v in (c or {}).items():
            if k in ("bg_color", "bg_image", "bg_texture", "bg_fit") and v in ("", None): continue
            if k in ("bg_opacity", "bg_fit") and not active: continue
            out[k] = v
    return out


class EnginePages:
    def __init__(self, ctx, pages, pw, ph, margin_px):
        self.ctx, self.pages, self.pw, self.ph, self.m = ctx, pages, pw, ph, margin_px
        self.bleed_px = 0.0; self._bgimg = {}; self._ov = {}
        first = next((i for i, pg in enumerate(pages) if pg.kind == "regular"), -1)
        if first >= 0: pages[first].first_content = True

    @property
    def count(self): return len(self.pages)

    def _bg_image(self, h):
        if h not in self._bgimg:
            h2 = h.split(":", 1)[-1]
            path = self.ctx.project.asset_path(h2); self._bgimg[h] = QImage(str(path)) if path else None
            if self._bgimg[h] is not None and self._bgimg[h].isNull(): self._bgimg[h] = None
        return self._bgimg[h]

    def _overlay(self, cfg, w, h):
        """Texture + background picture (with opacity) rendered once into an off-screen image: painting opacity directly onto a PDF painter is avoided
        because it can leak into later drawing in some print engines."""
        key = (cfg.get("bg_texture") or "none", cfg.get("bg_image") or "", cfg.get("bg_fit"), round(_num(cfg.get("bg_opacity"), 1.0), 3), w, h)
        if key in self._ov: return self._ov[key]
        tex, h_img, fit, op = key[0], key[1], key[2], key[3]
        sc = 0.5                                         # backgrounds are soft: half resolution (150 dpi) keeps the PDF small
        img = QImage(max(1, int(w * sc)), max(1, int(h * sc)), QImage.Format_ARGB32_Premultiplied); img.fill(Qt.transparent)
        q = QPainter(img); q.setRenderHint(QPainter.SmoothPixmapTransform); q.scale(sc, sc); q.setOpacity(max(0.0, min(1.0, op)))
        drawn = False
        if tex != "none":
            from PySide6.QtGui import QPixmap
            tile = texture_tile(tex); k = mm(25) / tile.width()
            q.save(); q.scale(k, k); q.drawTiledPixmap(QRectF(0, 0, w / k, h / k).toRect(), QPixmap.fromImage(tile)); q.restore(); drawn = True
        if h_img:
            src = self._bg_image(h_img)
            if src is None: self.ctx.warn(f"background image missing: {h_img[:10]}")
            else:
                drawn = True
                if fit == "stretch": q.drawImage(QRectF(0, 0, w, h), src)
                elif fit == "tile":
                    from PySide6.QtGui import QPixmap
                    k = (LAYOUT_DPI / 150.0); q.save(); q.scale(k, k); q.drawTiledPixmap(QRectF(0, 0, w / k, h / k).toRect(), QPixmap.fromImage(src)); q.restore()
                else:
                    sx, sy = w / src.width(), h / src.height(); k = max(sx, sy) if fit == "cover" else min(sx, sy)
                    tw, th_ = src.width() * k, src.height() * k
                    q.drawImage(QRectF((w - tw) / 2, (h - th_) / 2, tw, th_), src)
        q.end()
        self._ov[key] = img if drawn else None
        return self._ov[key]

    def _paint_bg(self, p, cfg, rect):
        col = qcolor(cfg.get("bg_color"))
        if col and col.name().lower() != "#ffffff": p.fillRect(rect, col)
        if (cfg.get("bg_texture") or "none") != "none" or cfg.get("bg_image"):
            ov = self._overlay(cfg, max(1, int(round(rect.width()))), max(1, int(round(rect.height()))))
            if ov is not None: p.drawImage(rect, ov)

    def _inset(self, b):
        """Frame inset in mm, pulled towards the page edge when the margin is too small for the frame plus a page number."""
        need = _num(b.get("width"), 0.4) + (1.4 if b.get("style") == "double" else 0.0) + 0.8 + 2.3
        return max(1.0, min(_num(b.get("inset"), 5.0), self.m / PX_PER_MM - need))

    def _paint_border(self, p, b, rect_trim):
        if not b or not b.get("enabled"): return
        col = qcolor(b.get("color"), QColor("#999999")); w = max(1.0, mm(_num(b.get("width"), 0.4))); ins = mm(self._inset(b)); rad = mm(_num(b.get("radius"), 0.0))
        pen = QPen(col); pen.setWidthF(w); p.save(); p.setPen(pen); p.setBrush(Qt.NoBrush)
        r = rect_trim.adjusted(ins, ins, -ins, -ins); p.drawRoundedRect(r, rad, rad)
        if b.get("style") == "double":
            g = mm(1.1) + w; p.drawRoundedRect(r.adjusted(g, g, -g, -g), max(0.0, rad - g), max(0.0, rad - g))
        p.restore()

    def _zone_text(self, text, k, number, total):
        return (text or "").replace("{n}", str(number if number is not None else k + 1)).replace("{total}", str(total or self.count)).replace("{title}", self.ctx.rb.name)

    def paint_page(self, p, k, number=None, total=None):
        ctx = self.ctx; th = ctx.th; rb = ctx.rb
        if not (0 <= k < len(self.pages)): return
        pg = self.pages[k]; ov = pg.overrides; cover = pg.kind == "cover"
        trim = QRectF(0, 0, self.pw, self.ph); b = self.bleed_px
        # background (never affects layout)
        base = th["page"]
        cfg = _merge_bg(base, th["cover"]) if cover else (_merge_bg(base, th["page"]["first"]) if pg.first_content else _merge_bg(base))
        if cover and not (th["cover"].get("bg_color") or th["cover"].get("bg_image") or th["cover"].get("bg_texture")): cfg = _merge_bg(base)
        if ov.get("bg"): cfg["bg_color"] = ov["bg"]
        if ov.get("image"): cfg["bg_image"] = str(ov["image"]); cfg["bg_fit"] = ov.get("fit", cfg.get("bg_fit", "cover"))
        if ov.get("texture"): cfg["bg_texture"] = ov["texture"]
        if "opacity" in ov: cfg["bg_opacity"] = _num(ov["opacity"], 1.0)
        self._paint_bg(p, cfg, trim.adjusted(-b, -b, b, b))
        bord = th["cover"]["border"] if cover else th["page"]["border"]
        if "border" in ov: bord = dict(bord, enabled=_flag(ov["border"]))
        self._paint_border(p, bord, trim)
        m = self.m; cw, ch = self.pw - 2 * m, self.ph - 2 * m
        for it, y in pg.placed:
            if isinstance(it, CoverItem): it.paint(p, m, m, ch)
            else:
                p.save(); p.setClipRect(QRectF(m - mm(2), m, cw + mm(4), ch + 0.5))
                it.paint(p, m, m + y); p.restore()
        # header / footer / page number
        chrome = ((not cover) or th["cover"].get("show_chrome")) and pg.kind != "blank"
        if "chrome" in ov: chrome = _flag(ov["chrome"], chrome)
        if not chrome: return
        recto = (k % 2 == 0)
        edge = 0.0                                        # keep header/footer clear of a decorative border
        if bord and bord.get("enabled"):
            edge = mm(self._inset(bord) + _num(bord.get("width"), 0.0) + (1.4 if bord.get("style") == "double" else 0.0)) + mm(0.8)
        band = max(mm(2.0), m - edge); fh = min(m * 0.6, band)
        fits = edge < m - mm(2.0)
        ytop_h = edge + (band - fh) / 2 if fits else (m - fh) / 2
        ytop_f = self.ph - m + (band - fh) / 2 if fits else self.ph - m + (m - fh) / 2
        for zone, ytop in (("header", ytop_h), ("footer", ytop_f)):
            z = th[zone]; st = ctx.style(zone)
            texts = {"left": z.get("left", ""), "center": z.get("center", ""), "right": z.get("right", "")}
            if zone == "header" and rb.header: texts["center"] = rb.header
            if zone == "footer" and rb.footer: texts["center"] = rb.footer
            if (zone == "header" and "header" in ov and not _flag(ov["header"], True)) or (zone == "footer" and "footer" in ov and not _flag(ov["footer"], True)): continue
            for side, txt in texts.items():
                if txt: self._text(p, self._zone_text(txt, k, number, total), st, QRectF(m, ytop, cw, fh), side)
            if z.get("rule") and any(texts.values()):
                pen = QPen(qcolor(z.get("rule_color"), QColor("#bbbbbb"))); pen.setWidthF(max(1.0, mm(_num(z.get("rule_w"), 0.2)))); p.save(); p.setPen(pen)
                ry = m - mm(0.9) if zone == "header" else self.ph - m + mm(0.9); p.drawLine(QPointF(m, ry), QPointF(m + cw, ry)); p.restore()
        pn = th["page_number"]
        show = rb.page_numbers and pn.get("enabled", True) and not (cover and pn.get("skip_cover", True))
        if any("{n}" in t for z in ("header", "footer") for t in (th[z].get("left", ""), th[z].get("center", ""), th[z].get("right", ""), rb.header if z == "header" else rb.footer)):
            show = False                                   # the header/footer already shows the page number
        if "number" in ov: show = _flag(ov["number"], show)
        if show and number is not None:
            pos = ov.get("number_position") or pn.get("position", "bottom-center"); v, _, hz = pos.partition("-")
            side = {"left": "left", "right": "right", "center": "center", "outside": "right" if recto else "left", "inside": "left" if recto else "right"}.get(hz, "center")
            ytop = ytop_h if v == "top" else ytop_f
            self._text(p, self._zone_text(pn.get("format", "{n}") or "{n}", k, number, total), ctx.style("page_number"), QRectF(m, ytop, cw, fh), side)

    # ---- editor helpers
    def source_line(self, k, y_px):
        """Markdown line of the content at height y_px (layout pixels) of page k, or 0."""
        if not (0 <= k < len(self.pages)): return 0
        best = 0
        for it, y in self.pages[k].placed:
            if isinstance(it, CoverItem): return it.line
            if self.m + y <= y_px: best = it.line
        return best or (self.pages[k].placed[0][0].line if self.pages[k].placed else 0)

    def booklet_info(self):
        n = self.count; total = ((max(n, 1) + 3) // 4) * 4
        blanks = [i + 1 for i, pg in enumerate(self.pages) if pg.kind == "blank"] + list(range(n + 1, total + 1))
        return {"content": n - sum(1 for pg in self.pages if pg.kind == "blank"), "pages": total, "sheets": total // 4, "blanks": blanks}

    def _text(self, p, text, st, rect, side):
        p.save(); f = self.ctx.pxfont(st); p.setFont(f); p.setPen(qcolor(st.get("color"), QColor("#555555")))
        fl = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}[side] | Qt.AlignVCenter | Qt.TextSingleLine
        if st.get("upper"): text = text.upper()
        p.drawText(rect, fl, text); p.restore()


def build_engine(project, rb, theme, find_card, render_card, page_mm_px):
    """Markdown -> EnginePages (with .warnings on the context)."""
    pw, ph = page_mm_px
    dev = QImage(1, 1, QImage.Format_ARGB32); dev.setDotsPerMeterX(int(LAYOUT_DPI / 0.0254)); dev.setDotsPerMeterY(int(LAYOUT_DPI / 0.0254))
    ctx = Ctx(project, rb, theme, dev, find_card, render_card)
    m = (rb.margin + _num(theme["layout"]["extra_margin"], 0.0)) * PX_PER_MM
    cw, ch = max(10.0, pw - 2 * m), max(10.0, ph - 2 * m)
    blocks = P.parse(rb.markdown or "", ctx.warnings)
    items = build_items(ctx, blocks, cw)
    pages = paginate(ctx, items, cw, ch, booklet=rb.mode == "booklet")
    return EnginePages(ctx, pages, pw, ph, m)
