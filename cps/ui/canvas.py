"""Interactive card canvas: zoom/pan, rulers, guides, grid, snapping, selection handles, move/resize/rotate."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QSize
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import QWidget

from .. import editing as E
from ..geometry import Affine
from ..model import Design, Layer, clone, find_layer, walk_layers
from ..render import ImageCache, RenderContext, render_design

RW = 20          # ruler width (px)
HANDLE = 6


class CanvasView(QWidget):
    selectionChanged = Signal()
    edited = Signal(str)             # label: something changed (commit to history)
    previewChanged = Signal()
    zoomChanged = Signal(float)
    textEditRequested = Signal(str)
    status = Signal(str)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True); self.setFocusPolicy(Qt.StrongFocus); self.setAcceptDrops(True)
        self.design: Design | None = None
        self.project = None
        self.cache = None
        self.card = None
        self.selected: list[str] = []
        self.zoom = 6.0
        self.origin = QPointF(60, 40)
        self.show_grid = False; self.grid_mm = 5.0
        self.snap_grid = False; self.snap_guides = True; self.snap_edges = True; self.snap_objects = True
        self.show_bleed = True; self.bleed_mm = 3.0; self.show_safe = True; self.show_cut = True; self.show_rounded = True
        self.show_rulers = True
        self.tool = "select"
        self.mode = None; self._press = None; self._start = None; self._orig = None; self._snap_lines = []
        self._space = False; self._marquee = None; self._guide_drag = None; self._draw_rect = None
        self.min_dpi = 200.0
        self.warnings = []
        self.setMinimumSize(300, 300)

    # ------------------------------------------------------------------ coordinates
    def to_px(self, x, y): return QPointF(self.origin.x() + x * self.zoom, self.origin.y() + y * self.zoom)

    def to_mm(self, p): return ((p.x() - self.origin.x()) / self.zoom, (p.y() - self.origin.y()) / self.zoom)

    def set_design(self, design, project, cache, card=None, keep_view=False):
        self.design, self.project, self.cache, self.card = design, project, cache, card
        self.selected = []
        if not keep_view: self.fit()
        self.selectionChanged.emit(); self.update()

    def fit(self):
        if not self.design: return
        avail_w, avail_h = self.width() - RW - 40, self.height() - RW - 40
        self.zoom = max(1.0, min(avail_w / self.design.width, avail_h / self.design.height))
        self.origin = QPointF(RW + (self.width() - RW - self.design.width * self.zoom) / 2, RW + (self.height() - RW - self.design.height * self.zoom) / 2)
        self.zoomChanged.emit(self.zoom); self.update()

    def set_zoom(self, z, anchor=None):
        z = max(0.5, min(z, 200.0))
        a = anchor or QPointF(self.width() / 2, self.height() / 2)
        mm = self.to_mm(a)
        self.zoom = z
        self.origin = QPointF(a.x() - mm[0] * z, a.y() - mm[1] * z)
        self.zoomChanged.emit(z); self.update()

    def resizeEvent(self, e):
        if self.design and not getattr(self, "_fitted", False):
            self._fitted = True; self.fit()
        super().resizeEvent(e)

    # ------------------------------------------------------------------ selection helpers
    def sel_layers(self):
        return [l for l in (find_layer(self.design.layers, i) for i in self.selected) if l is not None] if self.design else []

    def select(self, ids, emit=True):
        self.selected = list(ids)
        for l in self.sel_layers(): E.refit_group(l)      # repairs boxes that no longer match their contents
        if emit: self.selectionChanged.emit()
        self.update()

    # ------------------------------------------------------------------ painting
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True); p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        pal = self.palette()
        p.fillRect(self.rect(), pal.alternateBase().color().darker(112) if pal.window().color().lightness() > 128 else QColor(24, 24, 26))
        if not self.design:
            p.setPen(pal.text().color()); p.drawText(self.rect(), Qt.AlignCenter, "Select a card in the Deck Manager (right-click > Edit in Designer)\nor create a new card.")
            return
        d = self.design
        r0 = RW if self.show_rulers else 0
        p.save()
        p.setClipRect(QRectF(r0, r0, self.width() - r0, self.height() - r0))
        # card shadow & paper
        p.fillRect(QRectF(self.origin.x() + 4, self.origin.y() + 4, d.width * self.zoom, d.height * self.zoom), QColor(0, 0, 0, 70))
        p.save()
        p.translate(self.origin); p.scale(self.zoom, self.zoom)
        ctx = RenderContext(self.project, self.cache, px_per_mm=self.zoom, card=self.card, role="all", min_dpi=self.min_dpi, preview=True)
        # paper under the artwork (visible when the design background is transparent)
        p.fillRect(QRectF(0, 0, d.width, d.height), QColor("#ffffff"))
        render_design(p, d, ctx, draw_background=True)
        self.warnings = ctx.warnings
        p.restore()
        # dim everything outside the trim box
        outer = QPainterPath(); outer.addRect(QRectF(-5000, -5000, 10000 + self.width(), 10000 + self.height()))
        tl = self.to_px(0, 0); trim = QPainterPath()
        if self.show_rounded:
            trim.addRoundedRect(QRectF(tl.x(), tl.y(), d.width * self.zoom, d.height * self.zoom), d.radius * self.zoom, d.radius * self.zoom)
        else:
            trim.addRect(QRectF(tl.x(), tl.y(), d.width * self.zoom, d.height * self.zoom))
        outer = QPainterPath(); outer.addRect(QRectF(self.rect())); outer = outer.subtracted(trim)
        dim = QColor(pal.window().color()); dim.setAlpha(190); p.fillPath(outer, dim)
        # guides & helper overlays
        if self.show_grid:
            step = self.grid_mm
            while step * self.zoom < 6: step *= 2
            pen = QPen(QColor(128, 128, 128, 70), 0); p.setPen(pen)
            x = 0.0
            while x <= d.width + 1e-6:
                a = self.to_px(x, 0); b = self.to_px(x, d.height); p.drawLine(a, b); x += step
            y = 0.0
            while y <= d.height + 1e-6:
                a = self.to_px(0, y); b = self.to_px(d.width, y); p.drawLine(a, b); y += step
        if self.show_safe and d.safe_margin > 0:
            pen = QPen(QColor(40, 180, 90), 1, Qt.DashLine); p.setPen(pen); p.setBrush(Qt.NoBrush)
            a = self.to_px(d.safe_margin, d.safe_margin); p.drawRect(QRectF(a.x(), a.y(), (d.width - 2 * d.safe_margin) * self.zoom, (d.height - 2 * d.safe_margin) * self.zoom))
        if self.show_bleed and self.bleed_mm > 0:
            pen = QPen(QColor(0, 160, 220), 1, Qt.DashLine); p.setPen(pen); p.setBrush(Qt.NoBrush)
            a = self.to_px(-self.bleed_mm, -self.bleed_mm)
            p.drawRect(QRectF(a.x(), a.y(), (d.width + 2 * self.bleed_mm) * self.zoom, (d.height + 2 * self.bleed_mm) * self.zoom))
        if self.show_cut:
            pen = QPen(QColor(235, 30, 30), 1.2); p.setPen(pen); p.setBrush(Qt.NoBrush); p.drawPath(trim)
        for gx in d.guides_v:
            p.setPen(QPen(QColor(0, 200, 220), 1)); a = self.to_px(gx, 0); p.drawLine(QPointF(a.x(), 0), QPointF(a.x(), self.height()))
        for gy in d.guides_h:
            p.setPen(QPen(QColor(0, 200, 220), 1)); a = self.to_px(0, gy); p.drawLine(QPointF(0, a.y()), QPointF(self.width(), a.y()))
        for kind, v in self._snap_lines:
            p.setPen(QPen(QColor(255, 0, 200), 1))
            a = self.to_px(v if kind == "x" else 0, v if kind == "y" else 0)
            if kind == "x": p.drawLine(QPointF(a.x(), 0), QPointF(a.x(), self.height()))
            else: p.drawLine(QPointF(0, a.y()), QPointF(self.width(), a.y()))
        self._paint_selection(p)
        if self._marquee:
            p.setPen(QPen(QColor(0, 120, 255), 1, Qt.DashLine)); p.setBrush(QColor(0, 120, 255, 30)); p.drawRect(self._marquee)
        if self._draw_rect:
            p.setPen(QPen(QColor(0, 120, 255), 1, Qt.DashLine)); p.setBrush(Qt.NoBrush); p.drawRect(self._draw_rect)
        p.restore()
        if self.show_rulers: self._paint_rulers(p)

    def _paint_rulers(self, p):
        d = self.design
        bg = self.palette().window().color(); fg = self.palette().text().color()
        p.fillRect(QRectF(0, 0, self.width(), RW), bg); p.fillRect(QRectF(0, 0, RW, self.height()), bg)
        p.setPen(fg); f = QFont("Segoe UI", 7); p.setFont(f)
        step = 1.0
        while step * self.zoom < 5: step *= 5 if step in (1, 25) else 2
        major = step * 10 if step < 10 else step
        x0 = math.floor(self.to_mm(QPointF(RW, 0))[0] / step) * step
        x = x0
        while self.to_px(x, 0).x() < self.width():
            px = self.to_px(x, 0).x()
            if px >= RW:
                is_major = abs(round(x / major) * major - x) < 1e-6
                p.drawLine(QPointF(px, RW), QPointF(px, RW - (10 if is_major else 4)))
                if is_major: p.drawText(QPointF(px + 2, 9), f"{x:g}")
            x += step
        y = math.floor(self.to_mm(QPointF(0, RW))[1] / step) * step
        while self.to_px(0, y).y() < self.height():
            py = self.to_px(0, y).y()
            if py >= RW:
                is_major = abs(round(y / major) * major - y) < 1e-6
                p.drawLine(QPointF(RW, py), QPointF(RW - (10 if is_major else 4), py))
                if is_major:
                    p.save(); p.translate(9, py - 2); p.rotate(-90); p.drawText(0, 0, f"{y:g}"); p.restore()
            y += step
        p.setPen(QPen(fg.darker(150), 1)); p.drawLine(QPointF(0, RW), QPointF(self.width(), RW)); p.drawLine(QPointF(RW, 0), QPointF(RW, self.height()))

    # selection overlay -----------------------------------------------------------
    def _handles(self):
        """List of (name, QPointF px) for the current selection."""
        sel = self.sel_layers()
        if not sel: return []
        if len(sel) == 1:
            l = sel[0]; m = E.layer_matrix(l)
            pts = {"nw": (0, 0), "n": (l.w / 2, 0), "ne": (l.w, 0), "e": (l.w, l.h / 2), "se": (l.w, l.h), "s": (l.w / 2, l.h), "sw": (0, l.h), "w": (0, l.h / 2)}
            out = [(k, self.to_px(*m.apply(*v))) for k, v in pts.items()]
            # rotation handle: 22px above the top-centre along the layer's up direction
            c = self.to_px(*m.apply(l.w / 2, 0)); c2 = self.to_px(*m.apply(l.w / 2, -1))
            dx, dy = c2.x() - c.x(), c2.y() - c.y(); n = math.hypot(dx, dy) or 1
            out.append(("rot", QPointF(c.x() + dx / n * 22, c.y() + dy / n * 22)))
            return out
        x0, y0, x1, y1 = E.union_bounds(sel)
        pts = {"nw": (x0, y0), "n": ((x0 + x1) / 2, y0), "ne": (x1, y0), "e": (x1, (y0 + y1) / 2), "se": (x1, y1), "s": ((x0 + x1) / 2, y1),
               "sw": (x0, y1), "w": (x0, (y0 + y1) / 2)}
        out = [(k, self.to_px(*v)) for k, v in pts.items()]
        out.append(("rot", QPointF(self.to_px((x0 + x1) / 2, y0).x(), self.to_px(0, y0).y() - 22)))
        return out

    def _paint_selection(self, p):
        sel = self.sel_layers()
        for l in sel:
            poly = QPolygonF([self.to_px(*c) for c in E.layer_corners(l)])
            p.setPen(QPen(QColor(0, 120, 255), 1.3)); p.setBrush(Qt.NoBrush); p.drawPolygon(poly)
        if len(sel) > 1:
            x0, y0, x1, y1 = E.union_bounds(sel); a = self.to_px(x0, y0)
            p.setPen(QPen(QColor(0, 120, 255), 1, Qt.DashLine)); p.drawRect(QRectF(a.x(), a.y(), (x1 - x0) * self.zoom, (y1 - y0) * self.zoom))
        hs = self._handles()
        if hs and not all(l.locked for l in sel):
            for name, pt in hs:
                p.setBrush(QColor("#ffffff")); p.setPen(QPen(QColor(0, 120, 255), 1.3))
                if name == "rot": p.drawEllipse(pt, HANDLE - 1, HANDLE - 1)
                else: p.drawRect(QRectF(pt.x() - HANDLE / 2, pt.y() - HANDLE / 2, HANDLE, HANDLE))

    def _hit_handle(self, pos):
        for name, pt in self._handles():
            if abs(pos.x() - pt.x()) <= HANDLE and abs(pos.y() - pt.y()) <= HANDLE:
                return name
        return None

    # ------------------------------------------------------------------ mouse
    def _top_hit(self, pos):
        x, y = self.to_mm(pos)
        return E.hit_test(self.design.layers, x, y)

    def mousePressEvent(self, e):
        if not self.design: return
        self.setFocus()
        pos = e.position()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self._space):
            self.mode = "pan"; self._press = pos; self._start = QPointF(self.origin); self.setCursor(Qt.ClosedHandCursor); return
        if e.button() != Qt.LeftButton: return
        if self.show_rulers and (pos.x() < RW or pos.y() < RW):
            self.mode = "guide"; self._guide_drag = ("v" if pos.x() < RW and pos.y() >= RW else "h"); return
        if self.tool in ("text", "rect", "ellipse", "line"):
            self.mode = "draw"; self._press = pos; self._draw_rect = QRectF(pos, pos); return
        h = self._hit_handle(pos)
        sel = self.sel_layers()
        if h and sel and not all(l.locked for l in sel):
            self.mode = "rotate" if h == "rot" else "resize"; self.handle = h; self._press = pos
            self._orig = [(l.id, l.x, l.y, l.w, l.h, l.rotation, dict(l.props)) for l in sel]
            self._orig_bounds = E.union_bounds(sel)
            self._orig_groups = {l.id: clone(l) for l in sel if l.type == "group"}
            self._rot_center = QPointF(*(((self._orig_bounds[0] + self._orig_bounds[2]) / 2, (self._orig_bounds[1] + self._orig_bounds[3]) / 2)))
            return
        hit = self._top_hit(pos)
        if hit:
            if e.modifiers() & Qt.ShiftModifier:
                ids = list(self.selected)
                if hit.id in ids: ids.remove(hit.id)
                else: ids.append(hit.id)
                self.select(ids)
            elif hit.id not in self.selected:
                self.select([hit.id])
            sel = self.sel_layers()
            if not sel:                      # shift-click just deselected the layer: nothing to move
                self.mode = None; self.update(); return
            self.mode = "move"; self._press = pos
            self._orig = [(l.id, l.x, l.y) for l in sel]
            self._orig_children = {l.id: [(c.id, c.x, c.y) for c in walk_layers(l.children)] for l in sel}
            self._moved = False
        else:
            if not (e.modifiers() & Qt.ShiftModifier): self.select([])
            self.mode = "marquee"; self._press = pos; self._marquee = QRectF(pos, pos)
        self.update()

    def mouseMoveEvent(self, e):
        if not self.design: return
        pos = e.position()
        x, y = self.to_mm(pos)
        self.status.emit(f"{x:.2f}, {y:.2f} mm   zoom {self.zoom / (self.logicalDpiX() / 25.4) * 100:.0f}% of actual size")
        m = self.mode
        if m is None:
            h = self._hit_handle(pos)
            self.setCursor({"nw": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor, "ne": Qt.SizeBDiagCursor, "sw": Qt.SizeBDiagCursor, "n": Qt.SizeVerCursor,
                            "s": Qt.SizeVerCursor, "e": Qt.SizeHorCursor, "w": Qt.SizeHorCursor, "rot": Qt.CrossCursor}.get(h, Qt.CrossCursor if self.tool != "select" else Qt.ArrowCursor))
            return
        if m == "pan":
            self.origin = QPointF(self._start.x() + pos.x() - self._press.x(), self._start.y() + pos.y() - self._press.y()); self.update(); return
        if m == "marquee":
            self._marquee = QRectF(self._press, pos).normalized(); self.update(); return
        if m == "draw":
            self._draw_rect = QRectF(self._press, pos).normalized(); self.update(); return
        if m == "guide":
            self.update(); return
        if m == "move":
            dx, dy = (pos.x() - self._press.x()) / self.zoom, (pos.y() - self._press.y()) / self.zoom
            if not self._moved and abs(dx) * self.zoom < 2 and abs(dy) * self.zoom < 2: return
            self._moved = True
            if e.modifiers() & Qt.ControlModifier or True:
                dx, dy = self._apply_snap(dx, dy, e.modifiers())
            sel = self.sel_layers()
            for l, o in zip(sel, self._orig):
                if l.locked: continue
                ddx, ddy = o[1] + dx - l.x, o[2] + dy - l.y
                l.x, l.y = o[1] + dx, o[2] + dy
                E._shift_children(l, (ddx, ddy))
            self.previewChanged.emit(); self.update(); return
        if m == "resize": self._do_resize(pos, e.modifiers()); return
        if m == "rotate": self._do_rotate(pos, e.modifiers()); return

    def _apply_snap(self, dx, dy, mods):
        d = self.design
        sel = self.sel_layers()
        self._snap_lines = []
        if not sel or not self._orig:
            return dx, dy
        # candidate position of the moving selection
        orig = {o[0]: (o[1], o[2]) for o in self._orig}
        ghost = []
        for l in sel:
            g = Layer(**{**l.__dict__}); g.x, g.y = orig[l.id][0] + dx, orig[l.id][1] + dy; ghost.append(g)
        x0, y0, x1, y1 = E.union_bounds(ghost)
        if self.snap_grid and self.grid_mm > 0:
            sx = E.snap_to_grid(x0, self.grid_mm) - x0; sy = E.snap_to_grid(y0, self.grid_mm) - y0
            if abs(sx) * self.zoom < 8: dx += sx
            if abs(sy) * self.zoom < 8: dy += sy
            x0 += sx if abs(sx) * self.zoom < 8 else 0; y0 += sy if abs(sy) * self.zoom < 8 else 0
        if self.snap_guides or self.snap_edges or self.snap_objects:
            xs, ys = E.snap_targets(d, set(self.selected), None, self.snap_guides, self.snap_edges, self.snap_objects)
            thr = 6 / self.zoom
            bx, by, hx, hy = E.snap_rect(E.union_bounds(ghost) if not self.snap_grid else (x0, y0, x1 + (x0 - E.union_bounds(ghost)[0]), y1 + (y0 - E.union_bounds(ghost)[1])), xs, ys, thr)
            if hx is not None: dx += bx; self._snap_lines.append(("x", hx))
            if hy is not None: dy += by; self._snap_lines.append(("y", hy))
        return dx, dy

    def _do_rotate(self, pos, mods):
        c = self.to_px(self._rot_center.x(), self._rot_center.y())
        a0 = math.atan2(self._press.y() - c.y(), self._press.x() - c.x()); a1 = math.atan2(pos.y() - c.y(), pos.x() - c.x())
        deg = math.degrees(a1 - a0)
        sel = self.sel_layers()
        if len(sel) == 1:
            base = self._orig[0][5]; new = base + deg
            if mods & Qt.ShiftModifier or abs(((new + 7.5) % 90) - 7.5) < 3: new = round(new / 15) * 15 if mods & Qt.ShiftModifier else round(new / 90) * 90
            sel[0].rotation = new % 360
        else:
            if mods & Qt.ShiftModifier: deg = round(deg / 15) * 15
            for l, o in zip(sel, self._orig):
                l.x, l.y, l.rotation = o[1], o[2], o[5]
            E.rotate_layers(sel, deg, (self._rot_center.x(), self._rot_center.y()))
        self.previewChanged.emit(); self.update()

    def _do_resize(self, pos, mods):
        sel = self.sel_layers(); h = self.handle
        sx_ = {"w": -1, "nw": -1, "sw": -1, "e": 1, "ne": 1, "se": 1}.get(h, 0)
        sy_ = {"n": -1, "nw": -1, "ne": -1, "s": 1, "sw": 1, "se": 1}.get(h, 0)
        mx, my = self.to_mm(pos)
        if len(sel) == 1:
            l = sel[0]; o = self._orig[0]; _, ox, oy, ow, oh, orot, _p = o
            c = (ox + ow / 2, oy + oh / 2)
            R = Affine.rotate(-orot)
            px, py = R.apply(mx - c[0], my - c[1])           # mouse in the layer's unrotated frame (centre origin)
            nw, nh = ow, oh; cx_l = cy_l = 0.0
            if sx_: nw = max(0.5, sx_ * px + ow / 2); cx_l = sx_ * (nw - ow) / 2
            if sy_: nh = max(0.5, sy_ * py + oh / 2); cy_l = sy_ * (nh - oh) / 2
            keep = bool(mods & Qt.ShiftModifier)
            if l.type == "group": keep = not keep          # groups keep their proportions; Shift stretches
            if keep and sx_ and sy_:
                s = max(nw / ow, nh / oh); nw, nh = ow * s, oh * s; cx_l = sx_ * (nw - ow) / 2; cy_l = sy_ * (nh - oh) / 2
            wx, wy = Affine.rotate(orot).apply(cx_l, cy_l)
            ncx, ncy = c[0] + wx, c[1] + wy
            if l.type == "group":
                g = clone(self._orig_groups[l.id])          # always scale from the state at mouse-down
                E.resize_group(g, ncx, ncy, nw, nh)
                l.x, l.y, l.w, l.h, l.children = g.x, g.y, g.w, g.h, g.children
            else:
                l.w, l.h = nw, nh; l.x, l.y = ncx - nw / 2, ncy - nh / 2
        else:
            x0, y0, x1, y1 = self._orig_bounds
            ax = x1 if sx_ < 0 else x0; ay = y1 if sy_ < 0 else y0
            sx = (mx - ax) / (x1 - x0) * (1 if sx_ >= 0 else -1) if sx_ else 1.0
            sy = (my - ay) / (y1 - y0) * (1 if sy_ >= 0 else -1) if sy_ else 1.0
            if sx_ == 0: ax = (x0 + x1) / 2
            if sy_ == 0: ay = (y0 + y1) / 2
            sx = max(0.05, abs(sx)); sy = max(0.05, abs(sy))
            if mods & Qt.ShiftModifier and sx_ and sy_: sx = sy = max(sx, sy)
            for l, o in zip(sel, self._orig):
                l.x, l.y, l.w, l.h = o[1], o[2], o[3], o[4]
                l.props = dict(o[6])
                if l.type == "group": l.children = clone(self._orig_groups[l.id]).children
            E.scale_layers(sel, sx, sy, (ax, ay))
        self.previewChanged.emit(); self.update()

    def mouseReleaseEvent(self, e):
        m = self.mode; pos = e.position()
        self.mode = None; self._snap_lines = []; self.unsetCursor()
        if m == "marquee" and self._marquee is not None:
            r = self._marquee; self._marquee = None
            if r.width() > 3 or r.height() > 3:
                a = self.to_mm(r.topLeft()); b = self.to_mm(r.bottomRight())
                ids = list(self.selected) if e.modifiers() & Qt.ShiftModifier else []
                for l in self.design.layers:
                    if not l.visible or l.locked: continue
                    bx0, by0, bx1, by1 = E.layer_bounds(l)
                    if bx0 >= a[0] and by0 >= a[1] and bx1 <= b[0] and by1 <= b[1] and l.id not in ids: ids.append(l.id)
                self.select(ids)
        elif m == "draw" and self._draw_rect is not None:
            r = self._draw_rect; self._draw_rect = None
            a = self.to_mm(r.topLeft()); b = self.to_mm(r.bottomRight())
            w, h = max(b[0] - a[0], 0), max(b[1] - a[1], 0)
            if w < 1 or h < 1: w, h = (30.0, 10.0) if self.tool == "text" else (20.0, 20.0)
            self.createRequested.emit(self.tool, a[0], a[1], w, h) if hasattr(self, "createRequested") else None
        elif m == "guide" and self._guide_drag:
            x, y = self.to_mm(pos)
            inside = (RW <= pos.x() <= self.width() and RW <= pos.y() <= self.height())
            if inside:
                (self.design.guides_v if self._guide_drag == "v" else self.design.guides_h).append(round(x if self._guide_drag == "v" else y, 2))
                self.edited.emit("add guide")
            self._guide_drag = None
        elif m in ("move", "resize", "rotate"):
            if m != "move" or getattr(self, "_moved", False): self.edited.emit({"move": "move", "resize": "resize", "rotate": "rotate"}[m])
        self.update()

    createRequested = Signal(str, float, float, float, float)

    def mouseDoubleClickEvent(self, e):
        if not self.design or e.button() != Qt.LeftButton: return
        hit = self._top_hit(e.position())
        if hit and hit.type == "text": self.textEditRequested.emit(hit.id)
        elif hit and hit.type == "image": self.imageActivated.emit(hit.id)

    imageActivated = Signal(str)

    def wheelEvent(self, e):
        if not self.design: return
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.set_zoom(self.zoom * f, e.position())

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Space: self._space = True; self.setCursor(Qt.OpenHandCursor); return
        sel = self.sel_layers()
        if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and sel:
            step = (1.0 if e.modifiers() & Qt.ShiftModifier else 0.1)
            dx = {Qt.Key_Left: -step, Qt.Key_Right: step}.get(k, 0); dy = {Qt.Key_Up: -step, Qt.Key_Down: step}.get(k, 0)
            E.move_layers([l for l in sel if not l.locked], dx, dy); self.edited.emit("nudge"); self.update(); return
        if k == Qt.Key_Escape: self.select([]); return
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space: self._space = False; self.unsetCursor()
        super().keyReleaseEvent(e)

    def logicalDpiX(self):
        from PySide6.QtWidgets import QApplication
        dpi = getattr(self, "monitor_dpi", None)
        return dpi or (self.screen().logicalDotsPerInchX() if self.screen() else 96)
