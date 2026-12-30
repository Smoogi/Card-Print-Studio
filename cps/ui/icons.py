"""Small line icons drawn with QPainter (no image files), in a mid blue that reads on both the dark and the light theme."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

COLOUR = "#5a9ae6"
OFF = "#77777d"


def _poly(p, *pts): p.drawPolyline(QPolygonF([QPointF(*q) for q in pts]))


def _fill(p, *pts):
    b = p.brush(); p.setBrush(p.pen().color()); p.drawPolygon(QPolygonF([QPointF(*q) for q in pts])); p.setBrush(b)


def _letter(p, s, size):
    f = QFont("Segoe UI"); f.setPixelSize(size); f.setBold(True); p.setFont(f); p.drawText(QRectF(0, 0, 24, 24), Qt.AlignCenter, s)


def _draw(p: QPainter, name: str):
    R = p.drawRect; L = lambda a, b, c, d: p.drawLine(QPointF(a, b), QPointF(c, d))
    if name == "select": _fill(p, (6, 3), (6, 19), (10, 15), (13, 21), (16, 20), (13, 14), (18, 14))
    elif name == "text": L(5, 5, 19, 5); L(12, 5, 12, 20); L(5, 5, 5, 8); L(19, 5, 19, 8)
    elif name == "rect": R(QRectF(4, 6, 16, 12))
    elif name == "ellipse": p.drawEllipse(QRectF(4, 4, 16, 16))
    elif name == "line": L(5, 19, 19, 5)
    elif name == "image": R(QRectF(3, 5, 18, 14)); p.drawEllipse(QRectF(6, 8, 3, 3)); _poly(p, (4, 18), (10, 12), (13, 15), (16, 11), (20, 16))
    elif name == "svg": _poly(p, (8, 7), (3, 12), (8, 17)); _poly(p, (16, 7), (21, 12), (16, 17)); L(14, 5, 10, 19)
    elif name in ("undo", "redo"):
        if name == "redo": p.translate(24, 0); p.scale(-1, 1)
        path = QPainterPath(QPointF(6, 10)); path.cubicTo(11, 5, 20, 8, 19, 18); p.drawPath(path); _fill(p, (3, 12), (6, 5), (11, 11))
    elif name == "duplicate": R(QRectF(4, 4, 12, 12)); R(QRectF(8, 8, 12, 12))
    elif name == "delete": L(5, 7, 19, 7); _poly(p, (7, 7), (8, 20), (16, 20), (17, 7)); _poly(p, (9, 7), (10, 4), (14, 4), (15, 7)); L(10, 10, 10.4, 17); L(14, 10, 13.6, 17)
    elif name == "group": R(QRectF(6, 6, 7, 7)); R(QRectF(11, 11, 7, 7)); [R(QRectF(x, y, 2, 2)) for x in (2, 20) for y in (2, 20)]
    elif name == "ungroup": R(QRectF(3, 3, 8, 8)); R(QRectF(13, 13, 8, 8))
    elif name == "up": p.drawRect(QRectF(4, 14, 16, 6)); L(12, 11, 12, 5); _fill(p, (8, 8), (12, 3), (16, 8))
    elif name == "down": p.drawRect(QRectF(4, 4, 16, 6)); L(12, 13, 12, 19); _fill(p, (8, 16), (12, 21), (16, 16))
    elif name == "arrange": L(4, 3, 4, 21); R(QRectF(7, 5, 13, 5)); R(QRectF(7, 14, 8, 5))
    elif name == "view":
        path = QPainterPath(QPointF(2, 12)); path.quadTo(12, 2, 22, 12); path.quadTo(12, 22, 2, 12); p.drawPath(path); p.drawEllipse(QRectF(9, 9, 6, 6))
    elif name == "fit": [_poly(p, *q) for q in (((4, 9), (4, 4), (9, 4)), ((15, 4), (20, 4), (20, 9)), ((20, 15), (20, 20), (15, 20)), ((9, 20), (4, 20), (4, 15)))]
    elif name == "actual": _letter(p, "1:1", 13)
    elif name == "designer": _poly(p, (4, 20), (5, 15), (16, 4), (20, 8), (9, 19), (4, 20)); L(14, 6, 18, 10)
    elif name == "decks": R(QRectF(8, 7, 11, 14)); _poly(p, (5, 17), (5, 3), (15, 3), (15, 5))
    elif name == "print": R(QRectF(3, 9, 18, 8)); _poly(p, (7, 9), (7, 3), (17, 3), (17, 9)); R(QRectF(7, 14, 10, 7))
    elif name == "profiles":
        for y, x in ((6, 15), (12, 8), (18, 13)): L(3, y, 21, y); b = p.brush(); p.setBrush(p.pen().color()); p.drawEllipse(QPointF(x, y), 2.6, 2.6); p.setBrush(b)
    elif name == "rulebook": _poly(p, (12, 6), (8, 4), (3, 5), (3, 19), (8, 18), (12, 20), (16, 18), (21, 19), (21, 5), (16, 4), (12, 6), (12, 20))
    elif name == "inserts": _poly(p, (3, 8), (12, 4), (21, 8), (21, 17), (12, 21), (3, 17), (3, 8), (12, 12), (21, 8)); L(12, 12, 12, 21)
    else: _letter(p, name[:1].upper(), 16)


def _pixmap(name, size, colour):
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing); p.scale(size / 24, size / 24)
    pen = QPen(QColor(colour), 1.8); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin); p.setPen(pen)
    _draw(p, name); p.end()
    return pm


def icon(name: str, size: int = 44) -> QIcon:
    ic = QIcon(_pixmap(name, size, COLOUR)); ic.addPixmap(_pixmap(name, size, OFF), QIcon.Disabled)
    return ic
