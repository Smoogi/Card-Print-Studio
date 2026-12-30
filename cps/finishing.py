"""Physical finishing masks (foil / holographic film / selective coatings). Never alters the printed artwork.

Finishing layers are ordinary layers with role='finish'. They are rendered here as binary coverage masks
(black = film/foil present). A finishing layer may `follow` another layer: its mask is that layer's silhouette
(e.g. a foiled title that follows the printed title text).
"""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath

from .deck import Instance
from .duplex import back_placements
from .layout import LayoutResult
from .model import Design, Layer, walk_layers
from .render import ImageCache, RenderContext, qimage_to_np, render_design
from .units import MM_PER_INCH


def has_finish(design: Design) -> bool:
    return any(l.role == "finish" and l.visible for l in walk_layers(design.layers))


def expand_mask(mask: np.ndarray, expand_mm: float, dpi: float) -> np.ndarray:
    """Grow (positive) or shrink (negative) a binary mask by `expand_mm`."""
    import cv2
    r = int(round(abs(expand_mm) / MM_PER_INCH * dpi))
    if r == 0:
        return mask
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    return cv2.dilate(mask, k) if expand_mm > 0 else cv2.erode(mask, k)


def _alpha_of(img: QImage) -> np.ndarray:
    return qimage_to_np(img)[:, :, 3]


def render_card_finish(project, design: Design, card, dpi, expand_mm=0.0, cache=None, full_card=False) -> np.ndarray | None:
    """Mask (uint8 0/255) of the card's finishing coverage at `dpi`, trim-sized."""
    if not full_card and not has_finish(design):
        return None
    ppm = dpi / MM_PER_INCH
    W, H = max(1, round(design.width * ppm)), max(1, round(design.height * ppm))
    if full_card:
        mask = np.zeros((H, W), np.uint8)
        img = QImage(W, H, QImage.Format_ARGB32_Premultiplied); img.fill(0)
        p = QPainter(img); p.setRenderHint(QPainter.Antialiasing, True)
        path = QPainterPath(); path.addRoundedRect(QRectF(0, 0, W, H), design.radius * ppm, design.radius * ppm)
        p.fillPath(path, QColor(0, 0, 0)); p.end()
        mask = (_alpha_of(img) > 127).astype(np.uint8) * 255
    else:
        img = QImage(W, H, QImage.Format_ARGB32_Premultiplied); img.fill(0)
        p = QPainter(img); p.setRenderHint(QPainter.Antialiasing, True); p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.scale(W / design.width, H / design.height)
        ctx = RenderContext(project, cache or ImageCache(project), px_per_mm=ppm, card=card, role="finish")
        render_design(p, design, ctx, draw_background=False)
        p.end()
        mask = (_alpha_of(img) > 127).astype(np.uint8) * 255
    return expand_mask(mask, expand_mm, dpi)


def render_sheet_finish(project, deck, layout: LayoutResult, settings, sheet_index, side="F", dpi=300, expand_mm=0.0,
                        full_card=False) -> np.ndarray:
    """Sheet-sized mask with every card's finishing placed exactly where the card is printed (back mirrored for duplex)."""
    ppm = dpi / MM_PER_INCH
    W, H = round(layout.sheet_w * ppm), round(layout.sheet_h * ppm)
    img = QImage(W, H, QImage.Format_ARGB32_Premultiplied); img.fill(0)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing, True); p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.scale(W / layout.sheet_w, H / layout.sheet_h)
    cache = ImageCache(project)
    sheet = layout.sheets[sheet_index]
    if side == "F":
        items = [(pl.inst, pl.x, pl.y, pl.w, pl.h, pl.rot, pl.inst.front, False) for pl in sheet.placements]
    else:
        items = [(bp.front.inst, bp.x, bp.y, bp.w, bp.h, bp.rot, bp.front.inst.back, bp.mirror_art)
                 for bp in back_placements(sheet, layout.sheet_w, layout.sheet_h, settings.flip, settings.back_orientation,
                                           settings.mirror_back_art)]
    for inst, x, y, w, h, rot, did, mirror in items:
        d = project.data.designs.get(did) if did else None
        if d is None:
            continue
        card = project.card(inst.card_id)[0]
        if full_card:
            sub = render_card_finish(project, d, card, dpi, 0.0, cache, True)
            if sub is None:
                continue
            qi = QImage(sub.data, sub.shape[1], sub.shape[0], sub.shape[1], QImage.Format_Grayscale8)
            alpha = qi.convertToFormat(QImage.Format_ARGB32_Premultiplied)
            # use sub as alpha silhouette of black
            black = QImage(sub.shape[1], sub.shape[0], QImage.Format_ARGB32_Premultiplied); black.fill(QColor(0, 0, 0))
            q = QPainter(black); q.setCompositionMode(QPainter.CompositionMode_DestinationIn); q.drawImage(0, 0, alpha); q.end()
            p.save(); p.translate(x + w / 2, y + h / 2); p.rotate(rot)
            if mirror: p.scale(-1, 1)
            p.translate(-d.width / 2, -d.height / 2); p.drawImage(QRectF(0, 0, d.width, d.height), black); p.restore()
            continue
        if not has_finish(d):
            continue
        p.save(); p.translate(x + w / 2, y + h / 2); p.rotate(rot)
        if mirror: p.scale(-1, 1)
        p.translate(-d.width / 2, -d.height / 2)
        ctx = RenderContext(project, cache, px_per_mm=ppm, card=card, role="finish")
        render_design(p, d, ctx, draw_background=False)
        p.restore()
    p.end()
    mask = (_alpha_of(img) > 127).astype(np.uint8) * 255
    return expand_mask(mask, expand_mm, dpi)


def lamination_exclusion_rects(layout: LayoutResult):
    """Areas where reflective film must NOT be applied so the plotter's optical sensor can read the marks."""
    return list(layout.exclusions)


def mask_to_polygons(mask: np.ndarray, dpi: float, simplify_px=0.7):
    """Binary mask -> list of polygons (mm) for vector export. Holes are separate polygons (use even-odd fill)."""
    import cv2
    cs, _ = cv2.findContours((mask > 127).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    out = []
    for c in cs:
        if len(c) < 3:
            continue
        c = cv2.approxPolyDP(c, simplify_px, True)[:, 0, :].astype(float)
        out.append([((x + 0.5) / dpi * MM_PER_INCH, (y + 0.5) / dpi * MM_PER_INCH) for x, y in c])
    return out


def save_mask_png(mask, path, dpi):
    """Black-and-white PNG: black = finish present, white = none."""
    from PIL import Image
    im = Image.fromarray(255 - mask).convert("1")
    im.save(path, dpi=(dpi, dpi))


def save_mask_svg(mask, path, dpi, W_mm, H_mm):
    polys = mask_to_polygons(mask, dpi)
    d = " ".join("M" + " L".join(f"{x:.3f} {y:.3f}" for x, y in poly) + " Z" for poly in polys)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg" width="{W_mm:g}mm" height="{H_mm:g}mm" '
                f'viewBox="0 0 {W_mm:g} {H_mm:g}"><rect width="{W_mm:g}" height="{H_mm:g}" fill="#ffffff"/>'
                f'<path fill="#000000" fill-rule="evenodd" d="{d}"/></svg>')


def save_mask_pdf(mask, path, dpi, W_mm, H_mm):
    from .printexport import _writer, patch_mediabox, PDF_DPI
    w = _writer(path + ".part", W_mm, H_mm, "Finishing mask")
    p = QPainter(w); p.setRenderHint(QPainter.Antialiasing, True)
    s = PDF_DPI / MM_PER_INCH; p.scale(s, s)
    p.fillRect(QRectF(0, 0, W_mm, H_mm), Qt.white)
    path_ = QPainterPath(); path_.setFillRule(Qt.OddEvenFill)
    for poly in mask_to_polygons(mask, dpi):
        path_.moveTo(*poly[0])
        for pt in poly[1:]:
            path_.lineTo(*pt)
        path_.closeSubpath()
    p.fillPath(path_, QColor(0, 0, 0)); p.end()
    patch_mediabox(path + ".part", W_mm, H_mm)
    os.replace(path + ".part", path)


def preview_overlay(base: QImage, mask: np.ndarray, color=(255, 215, 0), alpha=0.55) -> QImage:
    """Visual preview of finishing coverage drawn OVER a copy of the print preview (artwork itself is untouched)."""
    from .render import np_to_qimage
    b = qimage_to_np(base).copy()
    import cv2
    m = cv2.resize(mask, (b.shape[1], b.shape[0]), interpolation=cv2.INTER_AREA).astype(np.float32) / 255 * alpha
    for i, c in enumerate(color):
        b[:, :, i] = (b[:, :, i] * (1 - m) + c * m).astype(np.uint8)
    return np_to_qimage(b)
