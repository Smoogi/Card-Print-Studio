"""Print export: sheet drawing, PDF (vector text, lossless images), PNG sheets and card images.

All drawing happens with a QPainter whose unit is 1 mm and origin is the sheet's top-left corner.
"""
from __future__ import annotations

import os

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QColor, QFont, QImage, QPageLayout, QPageSize, QPainter, QPainterPath, QPdfWriter, QPen,
                           QTransform)

from . import __version__
from .deck import Instance
from .duplex import back_placements, page_sequence
from .geometry import Affine
from .layout import LayoutResult, Placement, registration_geometry
from .model import CalibrationProfile, Design, PrintSettings
from .render import ImageCache, RenderContext, extend_bleed_image, load_project_fonts, qimage_to_np, render_design, render_to_image
from .units import MM_PER_INCH

PDF_DPI = 1200


class Cancelled(Exception):
    pass


def calibration_affine(cal: CalibrationProfile | None, W, H) -> Affine:
    """Page-level correction: scale/shear about the page centre, rotate, then translate."""
    if cal is None:
        return Affine()
    c = Affine.translate(W / 2, H / 2)
    m = Affine(cal.sx, 0.0, cal.shear * cal.sy, cal.sy, 0.0, 0.0)
    return Affine.translate(cal.dx, cal.dy) @ c @ Affine.rotate(cal.rotation) @ m @ c.inverse()


def apply_affine(p: QPainter, a: Affine):
    p.setTransform(QTransform(a.a, a.b, a.c, a.d, a.e, a.f), True)


class ExportContext:
    """Shared state for one export: project, caches, cards, settings."""

    def __init__(self, project, deck, settings: PrintSettings, dpi=None, min_dpi=200.0):
        self.project, self.deck, self.s = project, deck, settings
        load_project_fonts(project)
        self.cache = ImageCache(project)
        self.dpi = dpi or settings.dpi
        self.render_ctx = RenderContext(project, self.cache, px_per_mm=self.dpi / MM_PER_INCH, role="print", min_dpi=min_dpi)
        self._cards = {}
        self._under = {}
        self.warnings = []

    def card(self, inst: Instance):
        if inst.card_id not in self._cards:
            self._cards[inst.card_id] = self.project.card(inst.card_id)[0]
        return self._cards[inst.card_id]

    def ctx_for(self, inst):
        self.render_ctx.card = self.card(inst)
        self.render_ctx.px_per_mm = self.dpi / MM_PER_INCH
        return self.render_ctx

    def bleed_for(self, design: Design):
        return max(0.0, self.s.bleed)

    def underlay(self, inst, design: Design, bleed):
        """Raster of the card extended into the bleed (mirror / replicate), cached per design+card."""
        key = (design.id, inst.card_id, bleed, self.s.bleed_mode)
        if key not in self._under:
            img = render_to_image(design, self.ctx_for(inst), self.dpi, bleed, self.s.bleed_mode)
            self._under[key] = img
            if len(self._under) > 24:
                self._under.pop(next(iter(self._under)))
        return self._under[key]


def _paint_card(p: QPainter, ex: ExportContext, inst: Instance, design: Design, x, y, w, h, rot, bleed, trim_only=False,
                mirror=False):
    """Paint one card whose placed trim rectangle is (x, y, w, h) with the given rotation."""
    if ex.s.blank_cards:      # "Print blank cards": layout, marks and cut lines stay, artwork is left out
        return
    ctx = ex.ctx_for(inst)
    p.save()
    cx, cy = x + w / 2, y + h / 2
    p.translate(cx, cy)
    if rot:
        p.rotate(rot)
    if mirror:
        p.scale(-1, 1)
    p.translate(-design.width / 2, -design.height / 2)
    trim = QRectF(0, 0, design.width, design.height)
    bl = QRectF(-bleed, -bleed, design.width + 2 * bleed, design.height + 2 * bleed)
    p.setClipRect(trim if trim_only else bl, Qt.IntersectClip)
    if bleed > 0 and ex.s.bleed_mode in ("mirror", "replicate") and not trim_only:
        img = ex.underlay(inst, design, bleed)
        ring = QPainterPath(); ring.addRect(bl); ring.addRect(trim); ring.setFillRule(Qt.OddEvenFill)
        p.save(); p.setClipPath(ring, Qt.IntersectClip)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawImage(bl, img); p.restore()
    render_design(p, design, ctx, bleed=bleed, clip_to_card=False)
    p.restore()


def draw_registration_marks(p: QPainter, marks):
    p.save()
    p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0))
    for m in marks:
        x, y, sx, sy, L, t = m["x"], m["y"], m["sx"], m["sy"], m["length"], m["thickness"]
        if m["kind"] == "square":
            p.drawRect(QRectF(x - 2.5 - t / 2, y - 2.5 - t / 2, 5 + t, 5 + t))
        else:
            # arms from the corner point inward; thickness centred on the corner lines
            # horizontal arm
            hx0, hx1 = (x - t / 2, x + L) if sx > 0 else (x - L, x + t / 2)
            p.drawRect(QRectF(hx0, y - t / 2, hx1 - hx0, t))
            vy0, vy1 = (y - t / 2, y + L) if sy > 0 else (y - L, y + t / 2)
            p.drawRect(QRectF(x - t / 2, vy0, t, vy1 - vy0))
    p.restore()


def _rounded_path(x, y, w, h, r):
    path = QPainterPath(); path.addRoundedRect(QRectF(x, y, w, h), r, r)
    return path


def draw_cut_helpers(p: QPainter, layout: LayoutResult, sheet, s: PrintSettings):
    """Printed cutting aids for manual cutting: outlines, crop marks, guillotine ticks."""
    p.save()
    pen = QPen(QColor(0, 0, 0), 0.1); p.setPen(pen); p.setBrush(Qt.NoBrush)
    if s.cut_lines:
        pen = QPen(QColor(120, 120, 120), 0.1, Qt.DashLine); p.setPen(pen)
        for pl in sheet.placements:
            p.drawPath(_rounded_path(pl.x, pl.y, pl.w, pl.h, pl.radius))
    p.setPen(QPen(QColor(0, 0, 0), 0.15))
    if s.crop_marks:
        L, off = 2.5, 1.0
        for pl in sheet.placements:
            for (cx, cy, sx, sy) in ((pl.x, pl.y, -1, -1), (pl.x + pl.w, pl.y, 1, -1), (pl.x, pl.y + pl.h, -1, 1),
                                     (pl.x + pl.w, pl.y + pl.h, 1, 1)):
                p.drawLine(QPointF(cx + sx * off, cy), QPointF(cx + sx * (off + L), cy))
                p.drawLine(QPointF(cx, cy + sy * off), QPointF(cx, cy + sy * (off + L)))
    if s.guillotine_guides:
        xs = sorted({round(v, 3) for pl in sheet.placements for v in (pl.x, pl.x + pl.w)})
        ys = sorted({round(v, 3) for pl in sheet.placements for v in (pl.y, pl.y + pl.h)})
        t = min(4.0, max(1.5, s.margin - 1))
        for x in xs:
            p.drawLine(QPointF(x, 0.5), QPointF(x, 0.5 + t)); p.drawLine(QPointF(x, layout.sheet_h - 0.5), QPointF(x, layout.sheet_h - 0.5 - t))
        for y in ys:
            p.drawLine(QPointF(0.5, y), QPointF(0.5 + t, y)); p.drawLine(QPointF(layout.sheet_w - 0.5, y), QPointF(layout.sheet_w - 0.5 - t, y))
    p.restore()


def draw_sheet_label(p: QPainter, layout: LayoutResult, text, s: PrintSettings):
    """Small identifier line centred in the bottom margin (about 4.5 pt)."""
    p.save()
    f = QFont("Segoe UI"); f.setPixelSize(160); f.setHintingPreference(QFont.PreferNoHinting)
    p.scale(0.01, 0.01)
    p.setFont(f); p.setPen(QColor(90, 90, 90))
    from PySide6.QtGui import QFontMetricsF
    wpx = QFontMetricsF(f).horizontalAdvance(text)
    p.drawText(QPointF((layout.sheet_w * 100 - wpx) / 2, (layout.sheet_h - 2.0) * 100), text)
    p.restore()


def draw_front_sheet(p: QPainter, ex: ExportContext, layout: LayoutResult, sheet, label=None, cancel=None):
    s = ex.s
    p.fillRect(QRectF(0, 0, layout.sheet_w, layout.sheet_h), Qt.white)
    bleed = s.bleed
    overlap = bleed > 0 and s.gutter < 2 * bleed - 1e-9
    for pl in sheet.placements:
        if cancel and cancel(): raise Cancelled()
        d = ex.project.data.designs.get(pl.inst.front)
        if d:
            _paint_card(p, ex, pl.inst, d, pl.x, pl.y, pl.w, pl.h, pl.rot, bleed)
    if overlap:   # trim areas win where neighbouring bleeds overlap
        for pl in sheet.placements:
            d = ex.project.data.designs.get(pl.inst.front)
            if d:
                _paint_card(p, ex, pl.inst, d, pl.x, pl.y, pl.w, pl.h, pl.rot, bleed, trim_only=True)
    draw_cut_helpers(p, layout, sheet, s)
    if s.cut_mode == "silhouette":
        draw_registration_marks(p, layout.marks)
    elif s.cut_mode == "studio_pc" and getattr(s, "studio_marks_in_print", False):
        W, H, mx, my = layout.sheet_w, layout.sheet_h, s.pc_margin_x, s.pc_margin_y
        draw_registration_marks(p, [dict(kind="arm", x=x, y=y, sx=sx, sy=sy, length=s.pc_mark_len, thickness=s.pc_mark_thickness)
                                    for x, y, sx, sy in ((mx, my, 1, 1), (W - mx, my, -1, 1), (mx, H - my, 1, -1), (W - mx, H - my, -1, -1))])
    if label:
        draw_sheet_label(p, layout, label, s)


def draw_back_sheet(p: QPainter, ex: ExportContext, layout: LayoutResult, sheet, label=None, cancel=None):
    s = ex.s
    p.fillRect(QRectF(0, 0, layout.sheet_w, layout.sheet_h), Qt.white)
    bleed = s.bleed
    bps = back_placements(sheet, layout.sheet_w, layout.sheet_h, s.flip, s.back_orientation, s.mirror_back_art)
    overlap = bleed > 0 and s.gutter < 2 * bleed - 1e-9
    for bp in bps:
        if cancel and cancel(): raise Cancelled()
        inst = bp.front.inst
        if not inst.back:
            continue
        d = ex.project.data.designs.get(inst.back)
        if d:
            _paint_card(p, ex, inst, d, bp.x, bp.y, bp.w, bp.h, bp.rot, bleed, mirror=bp.mirror_art)
    if overlap:
        for bp in bps:
            inst = bp.front.inst
            d = ex.project.data.designs.get(inst.back) if inst.back else None
            if d:
                _paint_card(p, ex, inst, d, bp.x, bp.y, bp.w, bp.h, bp.rot, bleed, trim_only=True, mirror=bp.mirror_art)
    if label:
        draw_sheet_label(p, layout, label, s)


def sheet_label(s: PrintSettings, side, idx, total):
    note = "  |  PRINT AT 100% / ACTUAL SIZE - NOT 'FIT TO PAGE'" if s.actual_size_reminder else ""
    return f"{s.job_name}  |  Sheet {idx + 1}/{total}  {'FRONT' if side == 'F' else 'BACK'}{note}"


def patch_mediabox(path, W_mm, H_mm):
    """Qt rounds page sizes to whole points. Rewrite /MediaBox with the exact physical size using
    same-length numbers so the cross-reference table stays valid."""
    import re
    data = open(path, "rb").read()
    wpt, hpt = W_mm / MM_PER_INCH * 72, H_mm / MM_PER_INCH * 72

    def fit(v, length):
        ip = len(str(int(v)))
        dec = max(0, length - ip - 1)
        return ("%.*f" % (dec, v)).encode()

    def sub(m):
        a, b = m.group(1), m.group(2)
        return b"/MediaBox [0 0 " + fit(wpt, len(a)) + b" " + fit(hpt, len(b)) + b"]"
    new = re.sub(rb"/MediaBox \[0 0 (\d+\.\d+) (\d+\.\d+)\]", lambda m: b"/MediaBox [0 0 " + fit(wpt, len(m.group(1))) + b" " + fit(hpt, len(m.group(2))) + b"]", data)
    assert len(new) == len(data)
    with open(path, "wb") as f:
        f.write(new)


def _writer(path, W, H, title="Card Print Studio"):
    w = QPdfWriter(path)
    w.setResolution(PDF_DPI)
    w.setPageSize(QPageSize(QSizeF(W, H), QPageSize.Millimeter))
    w.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)
    w.setTitle(title); w.setCreator(f"Card Print Studio {__version__}")
    return w


def export_pdf(project, deck, layout: LayoutResult, settings: PrintSettings, path, kind="duplex", progress=None, cancel=None,
               cal_front: CalibrationProfile | None = None, cal_back: CalibrationProfile | None = None, sheets=None):
    """Write a PDF with exact physical sheet size. kind: 'fronts' | 'backs' | 'duplex'. Returns number of pages."""
    s = settings
    ex = ExportContext(project, deck, s)
    n = layout.total_sheets
    has_backs = any(pl.inst.back is not None for sh in layout.sheets for pl in sh.placements)
    if kind == "fronts":
        seq = [("F", i) for i in range(n)]
    elif kind == "backs":
        seq = page_sequence(n, "fronts_then_backs", s.reverse_backs, True)[n:]
    else:
        seq = page_sequence(n, s.page_order, s.reverse_backs, has_backs and s.duplex != "none")
    if sheets is not None:      # only these sheets (0-based), same order and numbering as the full job
        seq = [t for t in seq if t[1] in set(sheets)]
        if not seq: raise ValueError("No sheets selected")
    W, H = layout.sheet_w, layout.sheet_h
    tmp = path + ".part"
    w = _writer(tmp, W, H, f"{s.job_name} - {kind}")
    p = QPainter(w)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.LosslessImageRendering, True)   # never re-encode artwork as JPEG
    try:
        for k, (side, si) in enumerate(seq):
            if cancel and cancel():
                raise Cancelled()
            if k > 0:
                w.newPage()
            p.resetTransform()
            sc = PDF_DPI / MM_PER_INCH
            p.scale(sc, sc)
            apply_affine(p, calibration_affine(cal_front if side == "F" else cal_back, W, H))
            label = sheet_label(s, side, si, n) if s.sheet_ids else None
            if side == "F":
                draw_front_sheet(p, ex, layout, layout.sheets[si], label, cancel)
            else:
                draw_back_sheet(p, ex, layout, layout.sheets[si], label, cancel)
            if progress:
                progress(k + 1, len(seq), f"{kind}: page {k + 1}/{len(seq)}")
    except BaseException:
        p.end()
        try: os.remove(tmp)
        except OSError: pass
        raise
    p.end()
    patch_mediabox(tmp, W, H)
    os.replace(tmp, path)
    return len(seq), ex.render_ctx.warnings


def render_sheet_image(project, deck, layout, settings, sheet_index, side="F", dpi=100, cal=None, ex=None) -> QImage:
    """Raster of a sheet side (previews, PNG export)."""
    ex = ex or ExportContext(project, deck, settings, dpi=dpi)
    ex.dpi = dpi
    W, H = layout.sheet_w, layout.sheet_h
    img = QImage(max(1, int(round(W / MM_PER_INCH * dpi))), max(1, int(round(H / MM_PER_INCH * dpi))), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.white)
    img.setDotsPerMeterX(int(dpi / 0.0254)); img.setDotsPerMeterY(int(dpi / 0.0254))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True); p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.scale(img.width() / W, img.height() / H)
    apply_affine(p, calibration_affine(cal, W, H))
    if side == "F":
        draw_front_sheet(p, ex, layout, layout.sheets[sheet_index])
    else:
        draw_back_sheet(p, ex, layout, layout.sheets[sheet_index])
    p.end()
    return img


def export_sheet_pngs(project, deck, layout, settings, folder, dpi=300, sides=("F", "B"), progress=None, cancel=None,
                      cal_front=None, cal_back=None):
    os.makedirs(folder, exist_ok=True)
    ex = ExportContext(project, deck, settings, dpi=dpi)
    out = []
    total = layout.total_sheets * len(sides)
    k = 0
    for si in range(layout.total_sheets):
        for side in sides:
            if cancel and cancel(): raise Cancelled()
            img = render_sheet_image(project, deck, layout, settings, si, side, dpi, cal_front if side == "F" else cal_back, ex)
            fn = os.path.join(folder, f"sheet_{si + 1:03d}_{'front' if side == 'F' else 'back'}.png")
            img.save(fn, "PNG"); out.append(fn); k += 1
            if progress: progress(k, total, os.path.basename(fn))
    return out


def export_card_images(project, deck, instances_or_cards, folder, dpi=300, bleed=0.0, bleed_mode="none", progress=None, cancel=None,
                       sides=("front", "back")):
    """One PNG per logical card (front and back), at exact physical size."""
    from .deck import resolve_back
    os.makedirs(folder, exist_ok=True)
    cache = ImageCache(project)
    out = []
    cards = instances_or_cards
    for i, c in enumerate(cards):
        if cancel and cancel(): raise Cancelled()
        ctx = RenderContext(project, cache, card=c)
        for side in sides:
            did = c.front if side == "front" else resolve_back(deck, c)
            d = project.data.designs.get(did) if did else None
            if d is None:
                continue
            img = render_to_image(d, ctx, dpi, bleed, bleed_mode, round_corners=False)
            safe = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in c.name).strip() or c.id
            fn = os.path.join(folder, f"{i + 1:03d}_{safe}_{side}.png")
            img.save(fn, "PNG"); out.append(fn)
        if progress: progress(i + 1, len(cards), c.name)
    return out


def print_to_printer(project, deck, layout: LayoutResult, settings: PrintSettings, printer, kind="duplex", progress=None, cancel=None,
                     cal_front: CalibrationProfile | None = None, cal_back: CalibrationProfile | None = None, sheets=None):
    """Send the job straight to a QPrinter (already configured by the print dialog). Page size = sheet size, no margins,
    same drawing code and calibration as the PDF export. Returns (pages, warnings)."""
    s = settings
    ex = ExportContext(project, deck, s)
    n = layout.total_sheets
    has_backs = any(pl.inst.back is not None for sh in layout.sheets for pl in sh.placements)
    if kind == "fronts":
        seq = [("F", i) for i in range(n)]
    elif kind == "backs":
        seq = page_sequence(n, "fronts_then_backs", s.reverse_backs, True)[n:]
    else:
        seq = page_sequence(n, s.page_order, s.reverse_backs, has_backs and s.duplex != "none")
    if sheets is not None:      # only these sheets (0-based), same order and numbering as the full job
        seq = [t for t in seq if t[1] in set(sheets)]
        if not seq: raise ValueError("No sheets selected")
    W, H = layout.sheet_w, layout.sheet_h
    printer.setPageSize(QPageSize(QSizeF(W, H), QPageSize.Millimeter))
    printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)
    printer.setFullPage(True)
    printer.setDocName(f"{s.job_name} - {kind}")
    p = QPainter()
    if not p.begin(printer):
        raise RuntimeError("The printer could not be opened (is it online?)")
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.LosslessImageRendering, True)
    try:
        for k, (side, si) in enumerate(seq):
            if cancel and cancel():
                printer.abort(); raise Cancelled()
            if k > 0:
                printer.newPage()
            p.resetTransform()
            res = printer.resolution()
            sc = res / MM_PER_INCH
            p.scale(sc, sc)
            apply_affine(p, calibration_affine(cal_front if side == "F" else cal_back, W, H))
            label = sheet_label(s, side, si, n) if s.sheet_ids else None
            if side == "F":
                draw_front_sheet(p, ex, layout, layout.sheets[si], label, cancel)
            else:
                draw_back_sheet(p, ex, layout, layout.sheets[si], label, cancel)
            if progress:
                progress(k + 1, len(seq), f"page {k + 1}/{len(seq)}")
    finally:
        p.end()
    return len(seq), ex.render_ctx.warnings
