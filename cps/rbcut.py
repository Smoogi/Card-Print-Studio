"""Turn rulebook pages into cut-out, double-sided pieces for the card Print & Cut pipeline.

The pieces live in a throw-away project that shares the real project's print settings and hardware profiles, so
layout, registration marks, printing and cut files behave exactly as for cards, without adding anything to the
user's project.
"""
from __future__ import annotations

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen

from .job import plan_job
from .model import Card, Deck, Design, Layer
from .project import Project
from .rblayout import _merge_bg
from .rulebook import PX_PER_MM, page_mm
from .units import MM_PER_INCH

BOOKLET, LEAVES = "booklet", "leaves"


def _label(slots) -> str:
    return " + ".join("blank" if i is None else str(i + 1) for i in slots)


def piece_pages(n_pages: int, kind: str) -> list[tuple[str, list, list]]:
    """[(name, front page indexes left to right, back page indexes left to right)]; None = blank page."""
    pad = lambda i: i if i < n_pages else None
    out = []
    if kind == BOOKLET:                                   # folded saddle-stitch sheets, outermost first
        n = ((max(n_pages, 1) + 3) // 4) * 4
        for s in range(n // 4):
            front, back = [pad(n - 1 - 2 * s), pad(2 * s)], [pad(2 * s + 1), pad(n - 2 - 2 * s)]
            out.append((f"Fold {s + 1}: front {_label(front)}, back {_label(back)}", front, back))
    else:                                                 # loose double-sided pages
        for s in range((max(n_pages, 1) + 1) // 2):
            out.append((f"Page {_label([pad(2 * s)])}, back {_label([pad(2 * s + 1)])}", [pad(2 * s)], [pad(2 * s + 1)]))
    return out


def piece_size(rb, kind: str) -> tuple[float, float]:
    w, h = page_mm(rb)
    return (2 * w if kind == BOOKLET else w), h


def pieces_per_sheet(project: Project, rb, kind: str) -> int:
    """How many pieces fit one sheet with the current print settings (0 = the piece does not fit)."""
    w, h = piece_size(rb, kind)
    probe = Deck(name="probe", cards=[Card(name="p", width=w, height=h, radius=0.0, quantity=12, front="probe")])
    try:
        return plan_job(project, probe, project.settings)[1].cards_per_sheet
    except ValueError:
        return 0


def _render(pages, slots, rb, dpi) -> bytes:
    pw, ph = page_mm(rb); ppm = dpi / MM_PER_INCH
    img = QImage(int(round(pw * len(slots) * ppm)), int(round(ph * ppm)), QImage.Format_RGB32); img.fill(Qt.white)
    p = QPainter(img)
    for h in (QPainter.Antialiasing, QPainter.TextAntialiasing, QPainter.SmoothPixmapTransform): p.setRenderHint(h)
    k = ppm / PX_PER_MM
    for i, idx in enumerate(slots):
        p.save(); p.translate(i * pw * ppm, 0); p.scale(k, k)
        p.setClipRect(QRectF(0, 0, pages.pw, pages.ph)); pages.bleed_px = 0.0
        if idx is not None:
            pages.paint_page(p, idx, idx + 1, pages.count)
        elif pages.engine is not None:                    # padding page: same paper as the rest of the book
            pages.engine._paint_bg(p, _merge_bg(pages.engine.ctx.th["page"]), QRectF(0, 0, pages.pw, pages.ph))
        p.restore()
    if rb.fold_marks and len(slots) == 2:                 # same tick marks the booklet PDF has, at the fold on both edges
        pen = QPen(QColor("#555555")); pen.setWidthF(max(1.5, 0.25 * ppm)); p.setPen(pen)
        cx = pw * ppm; L = 4 * ppm
        p.drawLine(QPointF(cx, 0), QPointF(cx, L)); p.drawLine(QPointF(cx, img.height() - L), QPointF(cx, img.height()))
    p.end()
    data = QByteArray(); buf = QBuffer(data); buf.open(QIODevice.WriteOnly); img.save(buf, "PNG"); buf.close()
    return bytes(data)


def build_cut_project(project: Project, pages, kind: str, progress=None) -> tuple[Project, Deck]:
    rb = pages.rb; w, h = piece_size(rb, kind)
    tmp = Project()
    for name in ("materials", "printers", "plotters", "calibrations", "print_settings"):
        setattr(tmp.data, name, getattr(project.data, name))           # shared, so changes are saved with the real project
    tmp.data.name = project.data.name
    deck = Deck(name=f"Rulebook: {rb.name}")
    plan = piece_pages(pages.count, kind)
    for n, (name, front, back) in enumerate(plan):
        ids = []
        for side, slots in (("front", front), ("back", back)):
            asset = tmp.add_asset_bytes(_render(pages, slots, rb, max(150, project.settings.dpi)), f"{side}{n}.png")
            d = Design(name=f"{name} {side}", width=w, height=h, radius=0.0)
            d.layers.append(Layer.make("image", name=d.name, x=0, y=0, w=w, h=h, props={"asset": asset, "fit": "stretch"}))
            tmp.data.designs[d.id] = d; ids.append(d.id)
        deck.cards.append(Card(name=name, width=w, height=h, radius=0.0, size_name="Custom", front=ids[0], back_mode="design", back=ids[1]))
        if progress: progress(n + 1, len(plan))
    tmp.data.decks.append(deck)
    return tmp, deck
