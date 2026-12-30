"""Rulebook engine: Markdown -> paginated pages -> printable sheets (single pages, saddle-stitch booklet, 2-up spreads) -> PDF / printer / preview.

Layout is done once at LAYOUT_DPI in a QTextDocument; pages are then painted at any scale, so preview, PDF and printer output are identical.
Markdown extras: `\\pagebreak` on its own line, `![alt](card:Name|width_mm)` (card front), `![alt](cardback:Name|width_mm)`, `![alt](asset:<hash>|width_mm)`.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt, QUrl
from PySide6.QtGui import (QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextBlockFormat, QTextCharFormat, QTextCursor,
                           QTextDocument)

from . import __version__
from .deck import resolve_back
from .model import Rulebook, SHEET_PRESETS
from . import rbtheme, rblayout
from .render import ImageCache, RenderContext, load_project_fonts, render_to_image
from .units import MM_PER_INCH

LAYOUT_DPI = 300.0
PX_PER_MM = LAYOUT_DPI / MM_PER_INCH
PAGE_SIZES = {"A5": (148.0, 210.0), "A6": (105.0, 148.0), "A4": (210.0, 297.0), "US Letter": (215.9, 279.4), "Half Letter": (139.7, 215.9),
              "Poker box insert": (90.0, 120.0), "Custom": (148.0, 210.0)}
BREAK_RE = re.compile(r"(?m)^[ \t]*(?:\\pagebreak|<pagebreak\s*/?>|\[pagebreak\])[ \t]*$")
IMG_RE = re.compile(r"!\[([^\]]*)\]\((card|cardback|asset):([^)]+)\)")


class _Dev(QImage):
    pass


def _layout_device():
    d = QImage(1, 1, QImage.Format_ARGB32)
    d.setDotsPerMeterX(int(LAYOUT_DPI / 0.0254)); d.setDotsPerMeterY(int(LAYOUT_DPI / 0.0254))
    return d


def page_mm(rb: Rulebook):
    return (rb.page_w, rb.page_h) if rb.page_size == "Custom" else PAGE_SIZES.get(rb.page_size, (rb.page_w, rb.page_h))


@dataclass
class Pages:
    rb: Rulebook
    docs: list = field(default_factory=list)       # (QTextDocument, page_count)
    keep: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    pw: float = 0.0                                # page size in layout px
    ph: float = 0.0
    engine: object = None                          # rblayout.EnginePages for themed rulebooks (None = legacy engine)
    bleed_px: float = 0.0

    @property
    def count(self): return self.engine.count if self.engine is not None else sum(n for _, n in self.docs)

    def locate(self, k):
        for d, n in self.docs:
            if k < n: return d, k
            k -= n
        return None, 0

    def paint_page(self, p: QPainter, k, number=None, total=None):
        """Paint rulebook page k (0-based) into the rect (0,0,pw,ph) in layout pixels."""
        if self.engine is not None:
            self.engine.bleed_px = self.bleed_px; return self.engine.paint_page(p, k, number, total)
        rb = self.rb; m = rb.margin * PX_PER_MM
        cw, ch = self.pw - 2 * m, self.ph - 2 * m
        d, i = self.locate(k)
        if d is not None:
            p.save(); p.setClipRect(QRectF(m, m, cw, ch)); p.translate(m, m - i * ch)
            d.drawContents(p, QRectF(0, i * ch, cw, ch)); p.restore()
        f = QFont(rb.font); f.setPixelSize(max(8, int(rb.font_size * 0.8 * LAYOUT_DPI / 72.0))); p.setFont(f); p.setPen(QColor("#555555"))
        fh = m * 0.6
        if rb.page_numbers and number is not None:
            p.drawText(QRectF(m, self.ph - m + (m - fh) / 2 - 2, cw, fh), Qt.AlignCenter, str(number))
        if rb.header:
            p.drawText(QRectF(m, (m - fh) / 2 + 2, cw, fh), Qt.AlignCenter, rb.header)


def _find_card(project, name):
    n = name.strip().lower()
    for dk in project.data.decks:
        for c in dk.cards:
            if c.name.lower() == n or (c.number and c.number.lower() == n):
                return c, dk
    return None, None


def _card_image(ctx, kind, ref):
    """Natural-size image of a card front/back from the current project data (so illustrations follow the Card Designer)."""
    card, dk = _find_card(ctx.project, ref)
    if card is None: return None
    did = card.front if kind == "card" else resolve_back(dk, card)
    d = ctx.project.data.designs.get(did) if did else None
    if d is None: return None
    if not hasattr(ctx, "_rcache"): ctx._rcache = ImageCache(ctx.project, budget_bytes=256 * 1024 * 1024)
    rc = RenderContext(ctx.project, ctx._rcache, px_per_mm=PX_PER_MM, card=card, preview=False, min_dpi=0)
    return render_to_image(d, rc, LAYOUT_DPI, 0.0, "none", round_corners=True)


def build_pages(project, rb: Rulebook) -> Pages:
    pw_mm, ph_mm = page_mm(rb)
    pg = Pages(rb, pw=pw_mm * PX_PER_MM, ph=ph_mm * PX_PER_MM)
    if getattr(rb, "theme", rbtheme.LEGACY) != rbtheme.LEGACY:
        load_project_fonts(project)
        th = rbtheme.resolved(rb, project)
        eng = rblayout.build_engine(project, rb, th, _find_card, _card_image, (pg.pw, pg.ph))
        pg.engine = eng; pg.warnings = eng.ctx.warnings; pg.keep.append(eng)
        return pg
    m = rb.margin * PX_PER_MM
    cw, ch = max(10, pg.pw - 2 * m), max(10, pg.ph - 2 * m)
    dev = _layout_device(); pg.keep.append(dev)
    load_project_fonts(project)
    cache = ImageCache(project, budget_bytes=256 * 1024 * 1024)
    counter = [0]
    for chunk in BREAK_RE.split(rb.markdown or " "):
        doc = QTextDocument(); doc.documentLayout().setPaintDevice(dev)
        doc.setDocumentMargin(0); doc.setPageSize(QSizeF(cw, ch))
        f = QFont(rb.font); f.setPointSizeF(rb.font_size); doc.setDefaultFont(f)

        def sub(mo):
            alt, kind, ref = mo.group(1), mo.group(2), mo.group(3)
            ref, _, w = ref.partition("|")
            try: wmm = float(w) if w.strip() else rb.card_width
            except ValueError: wmm = rb.card_width
            img = None
            if kind == "asset":
                path = project.asset_path(ref.strip())
                img = QImage(str(path)) if path else None
            else:
                card, dk = _find_card(project, ref)
                if card is not None:
                    did = card.front if kind == "card" else resolve_back(dk, card)
                    d = project.data.designs.get(did) if did else None
                    if d is not None:
                        ctx = RenderContext(project, cache, px_per_mm=PX_PER_MM, card=card, preview=False, min_dpi=0)
                        img = render_to_image(d, ctx, LAYOUT_DPI, 0.0, "none", round_corners=True)
            if img is None or img.isNull():
                pg.warnings.append(f"image not found: {kind}:{ref}")
                return f"*[missing {kind}: {ref}]*"
            wpx = max(8, int(wmm * PX_PER_MM))
            img = img.scaledToWidth(wpx, Qt.SmoothTransformation) if img.width() != wpx else img
            counter[0] += 1; url = f"cps-img-{counter[0]}"
            doc.addResource(QTextDocument.ImageResource, QUrl(url), img)
            return f"![{alt}]({url})"
        doc.setMarkdown(IMG_RE.sub(sub, chunk))
        _style(doc, rb)
        n = max(1, doc.pageCount())
        pg.docs.append((doc, n))
    return pg


def _style(doc: QTextDocument, rb: Rulebook):
    sizes = {1: 2.0, 2: 1.5, 3: 1.25, 4: 1.1, 5: 1.0, 6: 1.0}
    cur = QTextCursor(doc); cur.beginEditBlock()
    allc = QTextCursor(doc); allc.select(QTextCursor.Document)
    base = QTextCharFormat(); base.setForeground(QColor("#16161a")); allc.mergeCharFormat(base)    # paper is white: never inherit the app's light text colour
    b = doc.begin()
    while b.isValid():
        bf = b.blockFormat(); lvl = bf.headingLevel()
        c = QTextCursor(b)
        if lvl:
            cf = QTextCharFormat(); cf.setFontPointSize(rb.font_size * sizes.get(lvl, 1.0)); cf.setFontWeight(QFont.Bold); cf.setForeground(QColor(rb.heading_color))
            c.select(QTextCursor.BlockUnderCursor) if False else None
            c.setPosition(b.position()); c.setPosition(b.position() + max(0, b.length() - 1), QTextCursor.KeepAnchor); c.mergeCharFormat(cf)
            bf.setTopMargin(rb.font_size * (0.9 if lvl > 1 else 0.6)); bf.setBottomMargin(rb.font_size * 0.35)
        else:
            bf.setLineHeight(rb.line_height * 100, QTextBlockFormat.ProportionalHeight.value)
            if bf.bottomMargin() == 0: bf.setBottomMargin(rb.font_size * 0.45)
        c.setBlockFormat(bf)
        b = b.next()
    cur.endEditBlock()


# ------------------------------------------------------------------------------ imposition

@dataclass
class Sheet:
    side: str                       # 'F' | 'B'
    w: float                        # mm
    h: float
    slots: list                     # (page index or None, (x, y, w, h) mm)
    label: str = ""


def sheet_size(rb: Rulebook, pw, ph):
    two = rb.mode in ("booklet", "spreads")
    if rb.sheet == "auto":
        return (2 * pw, ph) if two else (pw, ph)
    w, h = (rb.sheet_w, rb.sheet_h) if rb.sheet == "Custom" else SHEET_PRESETS.get(rb.sheet, (210.0, 297.0))
    return (max(w, h), min(w, h)) if two else (min(w, h) if ph >= pw else max(w, h), max(w, h) if ph >= pw else min(w, h))


def plan_sheets(rb: Rulebook, n_pages: int) -> list[Sheet]:
    pw, ph = page_mm(rb); sw, sh = sheet_size(rb, pw, ph)
    out = []
    def one(side, idx, label):
        return Sheet(side, sw, sh, [(idx, (0, 0, sw, sh))], label)
    def two(side, a, b, label):
        return Sheet(side, sw, sh, [(a, (0, 0, sw / 2, sh)), (b, (sw / 2, 0, sw / 2, sh))], label)
    if rb.mode == "single":
        if rb.duplex_single:
            for s in range((n_pages + 1) // 2):
                out.append(one("F", 2 * s, f"sheet {s + 1} front"))
                b = 2 * s + 1
                out.append(one("B", b if b < n_pages else None, f"sheet {s + 1} back"))
        else:
            out = [one("F", k, f"page {k + 1}") for k in range(n_pages)]
    elif rb.mode == "spreads":
        for s in range((n_pages + 1) // 2):
            a, b = 2 * s, 2 * s + 1
            out.append(two("F", a, b if b < n_pages else None, f"spread {s + 1}"))
    else:  # booklet (saddle stitch): pad to a multiple of 4
        n = ((max(n_pages, 1) + 3) // 4) * 4
        pad = lambda i: i if i < n_pages else None
        for s in range(n // 4):
            out.append(two("F", pad(n - 1 - 2 * s), pad(2 * s), f"sheet {s + 1} front"))
            out.append(two("B", pad(2 * s + 1), pad(n - 2 - 2 * s), f"sheet {s + 1} back"))
    if rb.sides == "fronts": out = [s for s in out if s.side == "F"]
    elif rb.sides == "backs": out = [s for s in out if s.side == "B"]
    return out


def paint_sheet(p: QPainter, pages: Pages, sh: Sheet, px_per_mm: float, preview=False):
    """Paint one printed sheet; (0,0) = top-left corner of the sheet, units = device pixels."""
    rb = pages.rb; pw, ph = page_mm(rb)
    p.save()
    if preview:
        p.fillRect(QRectF(0, 0, sh.w * px_per_mm, sh.h * px_per_mm), Qt.white)
    if sh.side == "B" and rb.rotate_backs:
        p.translate(sh.w * px_per_mm, sh.h * px_per_mm); p.rotate(180)
    pages.bleed_px = 0.0
    if rb.bleed > 0 and rb.mode == "single" and len(sh.slots) == 1 and sh.w >= pw + 2 * rb.bleed and sh.h >= ph + 2 * rb.bleed and rb.sheet != "auto":
        pages.bleed_px = rb.bleed * PX_PER_MM
    for idx, (x, y, w, h) in sh.slots:
        s = min(w / pw, h / ph) if len(sh.slots) > 1 or rb.sheet != "auto" else 1.0
        if len(sh.slots) == 1 and rb.sheet != "auto": s = min(1.0, w / pw, h / ph)
        ox, oy = x + (w - pw * s) / 2, y + (h - ph * s) / 2
        p.save(); p.translate(ox * px_per_mm, oy * px_per_mm)
        k = px_per_mm * s / PX_PER_MM; p.scale(k, k)
        if preview:
            p.fillRect(QRectF(0, 0, pages.pw, pages.ph), Qt.white)
        if idx is not None:
            pages.paint_page(p, idx, idx + 1, pages.count)
        if preview:
            p.setPen(QColor("#c8c8c8")); p.drawRect(QRectF(0, 0, pages.pw, pages.ph))
        p.restore()
    if rb.fold_marks and len(sh.slots) == 2:
        from PySide6.QtGui import QPen
        pen = QPen(QColor("#888888")); pen.setWidthF(max(1.0, 0.15 * px_per_mm)); p.setPen(pen)
        cx = sh.w / 2 * px_per_mm; L = 4 * px_per_mm
        p.drawLine(cx, 0, cx, L); p.drawLine(cx, sh.h * px_per_mm - L, cx, sh.h * px_per_mm)
    p.restore()


def render_sheet_image(pages: Pages, sh: Sheet, dpi=100) -> QImage:
    ppm = dpi / MM_PER_INCH
    img = QImage(max(1, int(sh.w * ppm)), max(1, int(sh.h * ppm)), QImage.Format_ARGB32_Premultiplied); img.fill(Qt.white)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    paint_sheet(p, pages, sh, ppm, preview=True); p.end()
    return img


def render_page_image(pages: Pages, k, dpi=110) -> QImage:
    ppm = dpi / MM_PER_INCH
    pw, ph = page_mm(pages.rb)
    img = QImage(int(pw * ppm), int(ph * ppm), QImage.Format_ARGB32_Premultiplied); img.fill(Qt.white)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    kk = ppm / PX_PER_MM; p.scale(kk, kk); pages.paint_page(p, k, k + 1, pages.count); p.end()
    return img


# ------------------------------------------------------------------------------ output

class Cancelled(Exception):
    pass


def _paint_all(p, dev_newpage, dev_dpi, pages, sheets, progress, cancel):
    for i, sh in enumerate(sheets):
        if cancel and cancel(): raise Cancelled()
        if i > 0: dev_newpage(sh)
        p.resetTransform()
        paint_sheet(p, pages, sh, dev_dpi / MM_PER_INCH)
        if progress: progress(i + 1, len(sheets), f"sheet {i + 1}/{len(sheets)}")


def export_pdf(pages: Pages, path, progress=None, cancel=None):
    from .printexport import patch_mediabox
    sheets = plan_sheets(pages.rb, pages.count)
    if not sheets: raise ValueError("Nothing to output (check the 'Sides' option).")
    tmp = path + ".part"
    w = QPdfWriter(tmp); w.setResolution(600); w.setTitle(pages.rb.name); w.setCreator(f"Card Print Studio {__version__}")
    w.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)
    def setsize(sh): w.setPageSize(QPageSize(QSizeF(sh.w, sh.h), QPageSize.Millimeter))
    setsize(sheets[0])
    p = QPainter(w); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing); p.setRenderHint(QPainter.LosslessImageRendering)
    try:
        _paint_all(p, lambda sh: w.newPage(), 600, pages, sheets, progress, cancel)
    except BaseException:
        p.end()
        try: os.remove(tmp)
        except OSError: pass
        raise
    p.end()
    patch_mediabox(tmp, sheets[0].w, sheets[0].h)
    os.replace(tmp, path)
    return len(sheets)


# ------------------------------------------------------------------------------ sharing exports (reading order, exactly as in the preview)

def export_reading_pdf(pages: Pages, path, progress=None, cancel=None):
    """One PDF page per rulebook page in reading order (no imposition) - the file to send to other people."""
    from .printexport import patch_mediabox
    n = pages.count
    if n == 0: raise ValueError("The rulebook has no pages.")
    pw, ph = page_mm(pages.rb)
    tmp = path + ".part"
    w = QPdfWriter(tmp); w.setResolution(600); w.setTitle(pages.rb.name); w.setCreator(f"Card Print Studio {__version__}")
    w.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter); w.setPageSize(QPageSize(QSizeF(pw, ph), QPageSize.Millimeter))
    p = QPainter(w); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing); p.setRenderHint(QPainter.LosslessImageRendering)
    pages.bleed_px = 0.0
    try:
        for k in range(n):
            if cancel and cancel(): raise Cancelled()
            if k: w.newPage()
            p.resetTransform(); s = (600 / MM_PER_INCH) / PX_PER_MM; p.scale(s, s)
            pages.paint_page(p, k, k + 1, n)
            if progress: progress(k + 1, n, f"page {k + 1}/{n}")
    except BaseException:
        p.end()
        try: os.remove(tmp)
        except OSError: pass
        raise
    p.end(); patch_mediabox(tmp, pw, ph); os.replace(tmp, path)
    return n


def export_page_pngs(pages: Pages, folder, dpi=200, progress=None, cancel=None):
    """page_01.png ... in `folder`; returns the file names."""
    os.makedirs(folder, exist_ok=True); n = pages.count; out = []
    for k in range(n):
        if cancel and cancel(): raise Cancelled()
        fn = os.path.join(folder, f"page_{k + 1:02d}.png"); render_page_image(pages, k, dpi).save(fn); out.append(fn)
        if progress: progress(k + 1, n, f"page {k + 1}/{n}")
    return out


def export_overview_png(pages: Pages, path, dpi=110, columns=None, progress=None, cancel=None):
    """All pages in one image (a contact sheet, left to right), handy for chat or e-mail."""
    n = pages.count
    if n == 0: raise ValueError("The rulebook has no pages.")
    cols = columns or (min(n, 4) if n > 2 else n); rows = (n + cols - 1) // cols
    pw, ph = page_mm(pages.rb); ppm = dpi / MM_PER_INCH; w, h = int(pw * ppm), int(ph * ppm); gap = max(6, int(4 * ppm / 3))
    img = QImage(cols * w + (cols + 1) * gap, rows * h + (rows + 1) * gap, QImage.Format_RGB32); img.fill(QColor("#8a8a8a"))
    p = QPainter(img)
    for k in range(n):
        if cancel and cancel(): p.end(); raise Cancelled()
        p.drawImage(gap + (k % cols) * (w + gap), gap + (k // cols) * (h + gap), render_page_image(pages, k, dpi))
        if progress: progress(k + 1, n, f"page {k + 1}/{n}")
    p.end(); img.save(path)
    return n


def print_to_printer(pages: Pages, printer, progress=None, cancel=None):
    sheets = plan_sheets(pages.rb, pages.count)
    if not sheets: raise ValueError("Nothing to output (check the 'Sides' option).")
    printer.setPageSize(QPageSize(QSizeF(sheets[0].w, sheets[0].h), QPageSize.Millimeter))
    printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter); printer.setFullPage(True); printer.setDocName(pages.rb.name)
    p = QPainter()
    if not p.begin(printer): raise RuntimeError("The printer could not be opened (is it online?)")
    p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing); p.setRenderHint(QPainter.LosslessImageRendering)
    try:
        _paint_all(p, lambda sh: printer.newPage(), printer.resolution(), pages, sheets, progress, cancel)
    finally:
        p.end()
    return len(sheets)


MAX_MD_BYTES = 5 * 1024 * 1024


def read_markdown_file(path):
    """Text of a Markdown/plain-text file (UTF-8 with or without BOM, UTF-16, else Windows-1252), line endings normalised. Raises ValueError if unusable."""
    with open(path, "rb") as f:
        raw = f.read(MAX_MD_BYTES + 1)
    if len(raw) > MAX_MD_BYTES: raise ValueError("The file is larger than 5 MB - it does not look like a rulebook.")
    if b"\x00" in raw[:4096] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")): raise ValueError("This is not a text file.")
    for enc in (("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ()) + ("utf-8-sig", "cp1252"):
        try: txt = raw.decode(enc); break
        except UnicodeError: continue
    else: raise ValueError("The file's text encoding is not supported.")
    return txt.replace("\r\n", "\n").replace("\r", "\n")


STARTER = """# Rulebook

## Overview
A short description of the game. **2-5 players**, 20 minutes.

## Components
- 68 Main Deck cards
- 48 Side Deck cards
- 5 Player Reference cards

## Setup
1. Shuffle the Main Deck.
2. Deal each player 3 cards.

\\pagebreak

## Turn structure
1. Optional reaction.
2. Take a group.
3. Refill the row.

> Tip: insert a card image with `![](card:CardName|35)` (width in mm).

## Scoring
| Cards in colour | 0 | 1 | 2 | 3 | 4+ |
|---|---|---|---|---|---|
| Points | 0 | 1 | 3 | 6 | 0 |
"""


STARTER_THEMED = """:::cover
# Game Title
## A short tagline for 2-5 players
Ages 10+ \u00b7 20 minutes
:::

# Overview
A short description of the game. **2-5 players**, 20 minutes.

:::tip
Callout boxes: important, note, tip, example, warning. Use the Callout button in the toolbar.
:::

## Components
- 68 Main Deck cards
- 48 Side Deck cards

## Setup
1. Shuffle the Main Deck.
2. Deal each player 3 cards.

\\pagebreak

# Turn structure
1. Optional reaction.
2. Take a group.
3. Refill the row.

:::example Taking a group
Insert real cards with the Card group button; they follow the Card Designer automatically.
:::

## Scoring
::table{widths="40 12 12 12 12 12"}
| Cards in colour | 0 | 1 | 2 | 3 | 4+ |
|---|:-:|:-:|:-:|:-:|:-:|
| Points | 0 | 1 | 3 | 6 | 0 |
"""
