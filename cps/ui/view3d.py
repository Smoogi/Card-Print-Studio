"""3D view: turn cards around with the mouse and see how they stack.

Drawn with QPainter alone (no OpenGL), so it behaves the same on every machine. Cards are flat slabs lying in parallel
planes, which makes the drawing order exact: farthest plane first.
"""
from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QSlider, QVBoxLayout, QWidget)

from ..deck import resolve_back
from ..render import ImageCache, RenderContext, render_to_image

LAYOUTS = [("stack", "Neat stack"), ("down", "Cascade down"), ("right", "Cascade sideways"), ("fan", "Fan"),
           ("pile", "Loose pile"), ("row", "Side by side")]
ANGLES = {"Front": (0.0, 0.0), "Back": (180.0, 0.0), "Angled": (-28.0, -38.0), "Edge": (0.0, -86.0)}   # yaw, pitch
TEXTURE_PX_PER_MM = 10.0
PAD = 2                                 # transparent rim round each picture, which smooths the card's outline
CAMERA_MM = 600.0                       # viewing distance: smaller means stronger perspective


def arrange(n, mode, spacing, thickness, gap, width, height):
    """Centre and in-plane angle (x, y, z, degrees) of each card; the first card is at the bottom.
    `spacing` is the offset in mm (degrees for a fan), `gap` pulls the layers apart."""
    if n <= 0:
        return []
    step_z = thickness + gap
    rnd = random.Random(7)                              # the same loose pile every time
    out = []
    for i in range(n):
        x = y = turn = 0.0
        z = i * step_z
        if mode == "down":
            y = -i * spacing
        elif mode == "right":
            x = i * spacing
        elif mode == "fan":
            per = min(spacing, 120.0 / max(1, n - 1))
            turn = -(i - (n - 1) / 2) * per                              # first card to the left, the next lies on it
            reach = height * 0.9
            a = math.radians(turn)
            x, y = -reach * math.sin(a), reach * math.cos(a) - reach
        elif mode == "pile":
            x, y, turn = rnd.uniform(-6, 6), rnd.uniform(-6, 6), rnd.uniform(-14, 14)
        elif mode == "row":
            cols = max(1, min(n, math.ceil(math.sqrt(n * 2))))
            x, y, z = (i % cols) * (width + 6), -(i // cols) * (height + 6), 0.0
        out.append((x, y, z, turn))
    mid = lambda k: (min(c[k] for c in out) + max(c[k] for c in out)) / 2       # centre the whole arrangement
    mx, my, mz = mid(0), mid(1), mid(2)
    return [(x - mx, y - my, z - mz, t) for x, y, z, t in out]


class View:
    """Rotation and perspective. World units are mm: x right, y up, z out of the front of the cards."""

    def __init__(self, yaw, pitch, scale, center):
        self.cy, self.sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
        self.cp, self.sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
        self.scale, self.center = scale, center

    def rotate(self, x, y, z):
        x, z = x * self.cy + z * self.sy, -x * self.sy + z * self.cy            # turn about the upright axis
        y, z = y * self.cp - z * self.sp, y * self.sp + z * self.cp             # then tip towards the viewer
        return x, y, z

    def eye(self):
        """The camera's position in world coordinates."""
        y, z = CAMERA_MM * self.sp, CAMERA_MM * self.cp
        return -z * self.sy, y, z * self.cy

    def project(self, point):
        x, y, z = self.rotate(*point)
        f = CAMERA_MM / max(1.0, CAMERA_MM - z) * self.scale
        return QPointF(self.center.x() + x * f, self.center.y() - y * f)


def outline(w, h, r, steps=5):
    """Rounded rectangle round (0,0), anticlockwise seen from the front."""
    r = max(0.0, min(r, w / 2, h / 2))
    if r == 0:
        return [(w / 2, h / 2), (-w / 2, h / 2), (-w / 2, -h / 2), (w / 2, -h / 2)]
    pts = []
    for cx, cy, start in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180), (w / 2 - r, -h / 2 + r, 270)):
        for k in range(steps + 1):
            a = math.radians(start + 90 * k / steps)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


class Slab:
    """One card in the scene: size in mm plus a way to get its two pictures."""

    def __init__(self, card, width, height, radius, pictures):
        self.card, self.width, self.height, self.radius = card, width, height, radius
        self._pictures = pictures

    def picture(self, side):
        return self._pictures(side)


class Textures:
    def __init__(self, project):
        self.project = project
        self.cache = ImageCache(project, budget_bytes=256 * 1024 * 1024)
        self.done = {}

    def deck_of(self, card):
        return next((d for d in self.project.data.decks if any(c.id == card.id for c in d.cards)), None)

    def slab(self, card):
        d = self.project.data.designs.get(card.front)
        w, h, r = (d.width, d.height, d.radius) if d else (card.width, card.height, card.radius)
        return Slab(card, w, h, r, lambda side: self.get(card, side, w, h, r))

    def get(self, card, side, w, h, r):
        deck = self.deck_of(card)
        design_id = card.front if side == "front" else (resolve_back(deck, card) if deck else card.back)
        key = (card.id if side == "front" else "", design_id, w, h)     # cards sharing a back share its picture
        if key not in self.done:
            design = self.project.data.designs.get(design_id or "")
            img = None
            if design is not None:
                try:
                    ctx = RenderContext(self.project, self.cache, card=card, preview=False)
                    img = render_to_image(design, ctx, TEXTURE_PX_PER_MM * 25.4, 0.0, "none", round_corners=True)
                except Exception:                                       # a broken design shows as a blank card
                    img = None
            if img is None:
                img = QImage(int(w * TEXTURE_PX_PER_MM), int(h * TEXTURE_PX_PER_MM), QImage.Format_ARGB32_Premultiplied)
                img.fill(Qt.transparent)
                q = QPainter(img); q.setRenderHint(QPainter.Antialiasing); q.setPen(Qt.NoPen); q.setBrush(QColor("white"))
                q.drawRoundedRect(QRectF(img.rect()), r * TEXTURE_PX_PER_MM, r * TEXTURE_PX_PER_MM); q.end()
            full = QImage(img.width() + 2 * PAD, img.height() + 2 * PAD, QImage.Format_ARGB32_Premultiplied)
            full.fill(Qt.transparent)
            q = QPainter(full); q.drawImage(PAD, PAD, img); q.end()
            half = full.scaled(full.width() // 2, full.height() // 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self.done[key] = (full, half)
        return self.done[key]


def _quad(a, b, c, d):
    return QPolygonF([a, b, c, d])


def paint_scene(p, rect, slabs, places, thickness, yaw, pitch, zoom=1.0, pan=QPointF(0, 0), only_top=False):
    """Draw the slabs at `places` (from arrange) into `rect`. `only_top` skips faces hidden inside a neat stack."""
    if not slabs:
        return
    reach_x = max(abs(x) + s.width / 2 for s, (x, _, _, _) in zip(slabs, places))
    reach_y = max(abs(y) + s.height / 2 for s, (_, y, _, _) in zip(slabs, places))
    scale = 0.82 * min(rect.width() / (2 * reach_x), rect.height() / (2 * reach_y)) * zoom
    view = View(yaw, pitch, scale, rect.center() + pan)
    eye = view.eye()
    order = sorted(range(len(slabs)), key=lambda i: -abs(eye[2] - places[i][2]))
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    for i in order:
        slab, (cx, cy, cz, turn) = slabs[i], places[i]
        ca, sa = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        at = lambda u, v, dz, cx=cx, cy=cy, cz=cz, ca=ca, sa=sa: (cx + u * ca - v * sa, cy + u * sa + v * ca, cz + dz)
        t = thickness / 2
        pts = outline(slab.width, slab.height, slab.radius)

        # the rim: only the pieces that face the camera
        for k, (u0, v0) in enumerate(pts):
            u1, v1 = pts[(k + 1) % len(pts)]
            nu, nv = v1 - v0, -(u1 - u0)                                    # outward normal in the card's plane
            length = math.hypot(nu, nv) or 1.0
            nx, ny = (nu * ca - nv * sa) / length, (nu * sa + nv * ca) / length
            mx, my, _ = at((u0 + u1) / 2, (v0 + v1) / 2, 0)
            if nx * (eye[0] - mx) + ny * (eye[1] - my) <= 0:
                continue
            _, _, rz = view.rotate(nx, ny, 0)
            tone = int(150 + 85 * max(0.0, rz))
            colour = QColor(tone, tone - 3, tone - 9)
            p.setPen(QPen(colour, 0.6)); p.setBrush(colour)
            p.drawPolygon(_quad(view.project(at(u0, v0, t)), view.project(at(u1, v1, t)),
                                view.project(at(u1, v1, -t)), view.project(at(u0, v0, -t))))

        # the face turned to the camera
        if eye[2] > cz + t: side, dz = "front", t
        elif eye[2] < cz - t: side, dz = "back", -t
        else: continue
        if only_top and i != order[-1]:
            continue
        shape = QPainterPath()
        shape.addPolygon(QPolygonF([view.project(at(u, v, dz)) for u, v in pts])); shape.closeSubpath()
        w, h = slab.width / 2, slab.height / 2
        sign = 1 if side == "front" else -1                                  # the back reads mirrored, as a real one does
        corners = [at(-w * sign, h, dz), at(w * sign, h, dz), at(w * sign, -h, dz), at(-w * sign, -h, dz)]
        target = _quad(*[view.project(c) for c in corners])
        full, half = slab.picture(side)
        tall = math.hypot(target[3].x() - target[0].x(), target[3].y() - target[0].y())
        img, pad = (full, PAD) if tall > half.height() * 0.85 else (half, PAD / 2)
        source = _quad(QPointF(pad, pad), QPointF(img.width() - pad, pad),
                       QPointF(img.width() - pad, img.height() - pad), QPointF(pad, img.height() - pad))
        transform = QTransform()
        if QTransform.quadToQuad(source, target, transform):                 # fails only when seen exactly edge-on
            p.save(); p.setTransform(transform, True); p.drawImage(0, 0, img); p.restore()
        _, _, facing = view.rotate(0, 0, 1)
        p.fillPath(shape, QColor(0, 0, 0, int(70 * (1 - abs(facing)))))      # dim a card that turns away
        p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(0, 0, 0, 55), 1.0)); p.drawPath(shape)


class CardView(QWidget):
    """The drag-to-turn canvas."""
    turned = Signal()

    def __init__(self, textures, parent=None):
        super().__init__(parent)
        self.textures = textures
        self.cards, self.slabs, self.places = [], [], []
        self.mode, self.spacing, self.gap, self.thickness = "stack", 12.0, 0.0, 0.4
        self.yaw, self.pitch = ANGLES["Angled"]
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self._drag = None
        self.setMinimumSize(480, 420)
        self.setCursor(Qt.OpenHandCursor)

    def set_cards(self, cards):
        self.cards = list(cards)
        self.slabs = [self.textures.slab(c) for c in self.cards]
        self.layout_cards()

    def layout_cards(self):
        w = max((s.width for s in self.slabs), default=63.0)
        h = max((s.height for s in self.slabs), default=88.0)
        self.places = arrange(len(self.slabs), self.mode, self.spacing, self.thickness, self.gap, w, h)
        self.update()

    def set_angle(self, yaw, pitch):
        self.yaw, self.pitch = (yaw + 180) % 360 - 180 if abs(yaw) != 180 else 180.0, max(-89.0, min(89.0, pitch))
        self.update(); self.turned.emit()

    def reset(self):
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.set_angle(*ANGLES["Angled"])

    def paint(self, p, rect):
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        g.setColorAt(0, QColor("#6a6d75")); g.setColorAt(1, QColor("#3a3c42"))
        p.fillRect(rect, g)
        sizes = {(s.width, s.height) for s in self.slabs}
        paint_scene(p, rect, self.slabs, self.places, self.thickness, self.yaw, self.pitch, self.zoom, self.pan,
                    only_top=self.mode == "stack" and self.gap == 0 and len(sizes) == 1)

    def paintEvent(self, _):
        p = QPainter(self)
        self.paint(p, QRectF(self.rect()))
        p.end()

    def picture(self):
        img = QImage(self.width() * 2, self.height() * 2, QImage.Format_RGB32)
        p = QPainter(img); p.scale(2, 2); self.paint(p, QRectF(self.rect())); p.end()
        return img

    def mousePressEvent(self, e):
        self._drag = (e.position(), e.button())
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if not self._drag: return
        last, button = self._drag
        d = e.position() - last
        self._drag = (e.position(), button)
        if button == Qt.LeftButton:
            self.set_angle(self.yaw + d.x() * 0.5, self.pitch + d.y() * 0.5)
        else:
            self.pan += d; self.update()

    def mouseReleaseEvent(self, _):
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, _):
        self.reset()

    def wheelEvent(self, e):
        self.zoom = max(0.3, min(6.0, self.zoom * (1.0015 ** e.angleDelta().y())))
        self.update()


class CardPicker(QDialog):
    """Pick any cards of the project; a search box and multiple selection."""

    def __init__(self, parent, project):
        super().__init__(parent)
        self.setWindowTitle("Add cards")
        self.resize(380, 560)
        lay = QVBoxLayout(self)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search name, number, group or deck…"); lay.addWidget(self.search)
        self.list = QListWidget(); self.list.setSelectionMode(QAbstractItemView.ExtendedSelection); lay.addWidget(self.list, 1)
        for d in project.data.decks:
            for c in d.cards:
                it = QListWidgetItem("  ·  ".join(x for x in (c.name, c.group, d.name) if x))
                it.setData(Qt.UserRole, c.id); it.setData(Qt.UserRole + 1, f"{c.name} {c.number} {c.group} {d.name}".lower())
                self.list.addItem(it)
        self.search.textChanged.connect(self._filter)
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept); box.rejected.connect(self.reject); lay.addWidget(box)

    def _filter(self, text):
        words = text.lower().split()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(not all(w in it.data(Qt.UserRole + 1) for w in words))

    def picked(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).isSelected() and not self.list.item(i).isHidden()]


class View3D(QDialog):
    def __init__(self, parent, project, cards, deck_cards=()):
        super().__init__(parent)
        self.project, self.deck_cards = project, list(deck_cards)
        self.setWindowTitle("3D view")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.resize(1150, 780)
        self.view = CardView(Textures(project))
        root = QHBoxLayout(self)

        side = QVBoxLayout(); root.addLayout(side)
        side.addWidget(QLabel("Cards (top of the list lies on top)"))
        self.list = QListWidget(); self.list.setFixedWidth(230); self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        side.addWidget(self.list, 1)
        self.count = QLabel(); side.addWidget(self.count)
        for row in ((("Add cards…", self.add_dialog), ("Whole deck", self.add_deck)),
                    (("Remove", self.remove_selected), ("Clear", self.clear)),
                    (("Move up", lambda: self.move(-1)), ("Move down", lambda: self.move(1)))):
            line = QHBoxLayout(); side.addLayout(line)
            for text, fn in row:
                line.addWidget(self._button(text, fn))

        main = QVBoxLayout(); root.addLayout(main, 1)
        top = QHBoxLayout(); main.addLayout(top)
        self.layout_box = QComboBox()
        for key, label in LAYOUTS: self.layout_box.addItem(label, key)
        top.addWidget(QLabel("Arrange")); top.addWidget(self.layout_box)
        self.spacing = QSlider(Qt.Horizontal); self.spacing.setRange(1, 70); self.spacing.setValue(int(self.view.spacing)); self.spacing.setFixedWidth(130)
        self.spacing_label = QLabel("Offset"); top.addWidget(self.spacing_label); top.addWidget(self.spacing)
        self.gap = QSlider(Qt.Horizontal); self.gap.setRange(0, 200); self.gap.setFixedWidth(110)
        self.gap.setToolTip("Pull the layers apart to look between them")
        top.addWidget(QLabel("Lift apart")); top.addWidget(self.gap)
        self.thickness = QDoubleSpinBox(); self.thickness.setRange(0.1, 2.0); self.thickness.setSingleStep(0.05)
        self.thickness.setValue(self.view.thickness); self.thickness.setSuffix(" mm")
        self.thickness.setToolTip("Thickness of one finished card (paper plus lamination). Measure ten and divide by ten.")
        top.addWidget(QLabel("Card thickness")); top.addWidget(self.thickness); top.addStretch()

        main.addWidget(self.view, 1)
        bottom = QHBoxLayout(); main.addLayout(bottom)
        for name, angle in ANGLES.items():
            bottom.addWidget(self._button(name, lambda a=angle: self.view.set_angle(*a)))
        self.spin = QCheckBox("Spin"); bottom.addWidget(self.spin)
        bottom.addWidget(QLabel("Drag to turn · right-drag to move · wheel to zoom")); bottom.addStretch()
        bottom.addWidget(self._button("Save picture…", self.save_dialog))

        self.timer = QTimer(self); self.timer.setInterval(30)
        self.timer.timeout.connect(lambda: self.view.set_angle(self.view.yaw + 1.2, self.view.pitch))
        self.spin.toggled.connect(lambda on: self.timer.start() if on else self.timer.stop())
        self.layout_box.currentIndexChanged.connect(self._controls)
        self.spacing.valueChanged.connect(self._controls)
        self.gap.valueChanged.connect(self._controls)
        self.thickness.valueChanged.connect(self._controls)

        self.cards = []                 # bottom first; the list widget shows them top first
        self.add_cards(cards)
        self._controls()

    def _button(self, text, fn):
        b = QPushButton(text); b.setAutoDefault(False); b.clicked.connect(lambda *_: fn())
        return b

    def _controls(self, *_):
        mode = self.layout_box.currentData()
        self.view.mode, self.view.spacing = mode, float(self.spacing.value())
        self.view.gap, self.view.thickness = self.gap.value() / 10.0, self.thickness.value()
        used = mode in ("down", "right", "fan")
        self.spacing.setEnabled(used); self.spacing_label.setEnabled(used)
        self.view.layout_cards()
        self._summary()

    def _summary(self):
        n = len(self.cards)
        self.count.setText(f"{n} card{'s' if n != 1 else ''} · stacked {n * self.thickness.value():.1f} mm high")

    def _refresh(self, selected=()):
        self.list.clear()
        for c in reversed(self.cards):
            self.list.addItem(f"{c.name}  ·  {c.group}" if c.group else c.name)
        for row in selected:
            self.list.item(row).setSelected(True)
        self.view.set_cards(self.cards)
        self._summary()

    def add_cards(self, cards):
        """New cards go on top of the pile. The same card may be added twice."""
        self.cards += list(cards)
        self._refresh()

    def add_dialog(self):
        dlg = CardPicker(self, self.project)
        if dlg.exec():
            byid = {c.id: c for d in self.project.data.decks for c in d.cards}
            self.add_cards([byid[i] for i in dlg.picked()])

    def add_deck(self):
        have = {c.id for c in self.cards}
        self.add_cards([c for c in self.deck_cards if c.id not in have])

    def _rows(self):
        return sorted(self.list.row(i) for i in self.list.selectedItems())

    def remove_selected(self):
        drop = {len(self.cards) - 1 - r for r in self._rows()}
        if not drop: return
        self.cards = [c for i, c in enumerate(self.cards) if i not in drop]
        self._refresh()

    def clear(self):
        self.cards = []
        self._refresh()

    def move(self, step):
        """step -1 = up the list (towards the top of the pile)."""
        shown = list(reversed(self.cards))
        rows = self._rows()
        if not rows or rows[0] + step < 0 or rows[-1] + step >= len(shown): return
        for r in (rows if step < 0 else reversed(rows)):
            shown[r], shown[r + step] = shown[r + step], shown[r]
        self.cards = shown[::-1]
        self._refresh([r + step for r in rows])

    def save_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save 3D picture", "cards-3d.png", "PNG (*.png)")
        if path and not self.view.picture().save(path):
            QMessageBox.warning(self, "3D view", "Could not save the picture.")
