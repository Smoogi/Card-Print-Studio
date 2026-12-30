"""Grid box screen: compartments, material, artwork, a 3D look at the filled box and the export buttons."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF, QTransform, QPen
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from .. import boxgen as B
from .. import insertgen as G
from ..deck import card_total_quantity, resolve_back
from .common import dspin, ispin, compact, Section
from .view3d import Textures, View


DECK_SIZE = "No sleeves (my cards)"


class BoxView(QWidget):
    """The finished box with its stacks, turned with the mouse. Far walls, then contents, then see-through near walls."""

    def __init__(self, project_getter):
        super().__init__()
        self.project_getter = project_getter
        self.box, self.art, self._lid = None, {}, None
        self.yaw, self.pitch, self.zoom = -30.0, 38.0, 1.0
        self.show_lid = False
        self.show_bottom = False
        self._drag = None
        self._textures = None
        self.setMinimumSize(360, 320)
        self.setCursor(Qt.OpenHandCursor)

    def show_box(self, box, art=None):
        self.box, self.art = box, art or {}
        self._textures, self._lid = None, None
        self.update()

    def bottom_image(self):
        """The underside of the finished box."""
        s = self.box.spec
        for piece in self.box.pieces:
            for f in piece.faces:
                if B.is_bottom_face(piece, f, s):
                    return B.face_image(piece, f, s, self.art, px=8.0)
        return None

    def lid_faces(self):
        """The printed faces of the lid as seen on the finished box: top, front (+z), back, left, right."""
        if self._lid is not None: return self._lid
        s, outer = self.box.spec, self.box.dims["outer"]
        out = {}
        for piece in self.box.pieces:
            for f in piece.faces:
                if f.role == "lid_top":
                    out["top"] = B.face_image(piece, f, s, self.art, upright=s.lid_style != "sleeve")
                elif f.role == "lid_side" and f.side:
                    out[f.side] = B.face_image(piece, f, s, self.art)
        if s.lid_style == "sleeve" and outer[0] > outer[1]:                  # the tube runs from side to side
            out["top"] = out["top"].transformed(QTransform().rotate(-90))
        for key, image in list(out.items()):
            shade = {"left": 34, "right": 34, "front": 16, "back": 16}.get(key)
            if shade:
                image = QImage(image)
                q = QPainter(image); q.setCompositionMode(QPainter.CompositionMode_SourceAtop); q.fillRect(image.rect(), QColor(0, 0, 0, shade)); q.end()
                out[key] = image
        self._lid = out
        return out

    def _draw_lid(self, p, view, at, eye, x0, z0, w, length, y0, y1):
        x1, z1 = x0 + w, z0 + length
        quads = {"back": ((0, 0, -1), [(x1, y1, z0), (x0, y1, z0), (x0, y0, z0), (x1, y0, z0)]),
                 "left": ((-1, 0, 0), [(x0, y1, z0), (x0, y1, z1), (x0, y0, z1), (x0, y0, z0)]),
                 "right": ((1, 0, 0), [(x1, y1, z1), (x1, y1, z0), (x1, y0, z0), (x1, y0, z1)]),
                 "front": ((0, 0, 1), [(x0, y1, z1), (x1, y1, z1), (x1, y0, z1), (x0, y0, z1)]),
                 "top": ((0, 1, 0), [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)])}
        for key, image in sorted(self.lid_faces().items(), key=lambda kv: kv[0] == "top"):
            normal, corners = quads[key]
            points = [at(*q) for q in corners]
            centre = [sum(q[i] for q in points) / 4 for i in range(3)]
            if sum(n * (e - c) for n, e, c in zip(normal, eye, centre)) <= 0: continue
            source = QPolygonF([QPointF(0, 0), QPointF(image.width(), 0), QPointF(image.width(), image.height()), QPointF(0, image.height())])
            tr = QTransform()
            if QTransform.quadToQuad(source, QPolygonF([view.project(q) for q in points]), tr):
                p.save(); p.setTransform(tr, True); p.drawImage(0, 0, image); p.restore()

    def mousePressEvent(self, e): self._drag = e.position()

    def mouseReleaseEvent(self, _): self._drag = None

    def mouseMoveEvent(self, e):
        if self._drag is None: return
        d = e.position() - self._drag; self._drag = e.position()
        self.yaw = (self.yaw + d.x() * 0.5) % 360
        self.pitch = max(8.0, min(89.0, self.pitch + d.y() * 0.5))
        self.update()

    def wheelEvent(self, e):
        self.zoom = max(0.4, min(4.0, self.zoom * (1.0015 ** e.angleDelta().y()))); self.update()

    def _top_picture(self, label):
        """The back of the first card of the deck named like the compartment, to put on its stack."""
        project = self.project_getter()
        deck = next((d for d in project.data.decks if d.name == label and d.cards), None)
        if deck is None: return None
        if self._textures is None: self._textures = Textures(project)
        card = deck.cards[0]
        d = project.data.designs.get(card.front)
        w, h, r = (d.width, d.height, d.radius) if d else (card.width, card.height, card.radius)
        side = "back" if resolve_back(deck, card) else "front"       # single-sided cards show their face
        return self._textures.get(card, side, w, h, r)[1]

    def paintEvent(self, _):
        p = QPainter(self)
        self.paint(p, QRectF(self.rect()))
        p.end()

    def paint(self, p, rect):
        p.fillRect(rect, QColor("#4a4d55"))
        if self.show_bottom and self.box is not None:
            image = self.bottom_image()
            if image is not None:
                k = 0.85 * min(rect.width() / image.width(), rect.height() / image.height()) * self.zoom
                w, h = image.width() * k, image.height() * k
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(QRectF(rect.center().x() - w / 2, rect.center().y() - h / 2, w, h), image)
            return
        if not self.box: return
        p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        s, dm = self.box.spec, self.box.dims
        (IW, IL), H = dm["inner"], dm["wall"]
        t = max(s.paper_t, 0.6)
        lift = H + 25 if self.show_lid and s.lid else 0
        reach = max(IW, IL, H + lift * 1.4)
        view = View(self.yaw, self.pitch, 0.66 * min(rect.width(), rect.height()) / reach * self.zoom, rect.center())
        eye = view.eye()
        # world: x across, y up, z towards the front; the box is centred on the origin
        at = lambda x, y, z: (x - IW / 2, y - (H + lift) / 2, z - IL / 2)

        def face(points, colour, picture=None, alpha=255, outline=True):
            screen = [view.project(at(*q)) for q in points]
            c = QColor(colour); c.setAlpha(alpha)
            p.setPen(QPen(QColor(0, 0, 0, 90), 1.0) if outline else Qt.NoPen); p.setBrush(c)
            p.drawPolygon(QPolygonF(screen))
            if picture is not None:
                source = QPolygonF([QPointF(2, 2), QPointF(picture.width() - 2, 2), QPointF(picture.width() - 2, picture.height() - 2), QPointF(2, picture.height() - 2)])
                tr = QTransform()
                if QTransform.quadToQuad(source, QPolygonF(screen), tr):
                    p.save(); p.setTransform(tr, True); p.drawImage(0, 0, picture); p.restore()

        def block(x, z, w, l, y0, y1, colour, picture=None):
            """A solid upright block: only the sides turned to the camera, then the top."""
            for nx, nz, a, b in ((-1, 0, (x, z), (x, z + l)), (1, 0, (x + w, z + l), (x + w, z)),
                                 (0, -1, (x + w, z), (x, z)), (0, 1, (x, z + l), (x + w, z + l))):
                mx, _, mz = at((a[0] + b[0]) / 2, 0, (a[1] + b[1]) / 2)
                if nx * (eye[0] - mx) + nz * (eye[2] - mz) > 0:
                    face([(a[0], y0, a[1]), (b[0], y0, b[1]), (b[0], y1, b[1]), (a[0], y1, a[1])], QColor(colour).darker(125 if nx else 112))
            face([(x, y1, z), (x + w, y1, z), (x + w, y1, z + l), (x, y1, z + l)], colour, picture)

        board = QColor(s.colour) if s.colour.lower() != "#ffffff" else QColor("#e8e2d6")
        face([(0, 0, 0), (IW, 0, 0), (IW, 0, IL), (0, 0, IL)], board.darker(108))
        walls = [((0, -1), [(0, 0, 0), (IW, 0, 0), (IW, H, 0), (0, H, 0)]), ((0, 1), [(0, 0, IL), (IW, 0, IL), (IW, H, IL), (0, H, IL)]),
                 ((-1, 0), [(0, 0, 0), (0, 0, IL), (0, H, IL), (0, H, 0)]), ((1, 0), [(IW, 0, 0), (IW, 0, IL), (IW, H, IL), (IW, H, 0)])]
        near, far = [], []
        for (nx, nz), pts in walls:
            mx, _, mz = at(sum(q[0] for q in pts) / 4, 0, sum(q[2] for q in pts) / 4)
            (near if nx * (eye[0] - mx) + nz * (eye[2] - mz) > 0 else far).append(pts)
        for pts in far:
            face(pts, board)

        (Wc, Lc), gap, hd = dm["cell"], dm["gap"], dm["divider_h"]
        things = []                                             # everything standing on the floor
        for r in range(dm["rows"]):
            for c in range(dm["cols"]):
                n = r * dm["cols"] + c
                level = dm["raised"][n]
                x, z = c * (Wc + gap) + s.slack, r * (Lc + gap) + s.slack
                stack = [(x, z, s.card_w, s.card_h, 0, level, "#c9b79c", None)] if level else []
                for label, count in reversed(dm["parts"][n]):                 # the last deck listed lies at the bottom
                    top = min(level + count * s.card_mm, H)
                    if top > level:
                        stack.append((x, z, s.card_w, s.card_h, level, top, "#f2efe8", label))
                        level = top
                if stack:
                    things.append(stack)
                if c:
                    things.append([(c * (Wc + gap) - gap / 2 - t / 2, r * (Lc + gap), t, Lc, 0, hd, board.name(), None)])
                if r:
                    things.append([(c * (Wc + gap), r * (Lc + gap) - gap / 2 - t / 2, Wc, t, 0, hd, board.name(), None)])
        depth = lambda o: view.rotate(*at(o[0][0] + o[0][2] / 2, 0, o[0][1] + o[0][3] / 2))[2]
        for thing in sorted(things, key=depth):
            for x, z, w, l, y0, y1, colour, label in thing:
                block(x, z, w, l, y0, y1, colour, self._top_picture(label) if label else None)
        for pts in near:
            face(pts, board, alpha=70)

        if lift:
            lw, ll = dm["lid_outer"]
            tall = dm["height"] if s.lid_style == "sleeve" else dm["lid_depth"]
            self._draw_lid(p, view, at, eye, (IW - lw) / 2, (IL - ll) / 2, lw, ll, lift, lift + tall)


class PieceView(QWidget):
    """One packed sheet of pieces (or one large piece on its own), scaled to the window."""

    def __init__(self):
        super().__init__()
        self.page = None
        self.setMinimumSize(300, 320)

    def show_page(self, width, height, sheet, piece, spec, image):
        self.page = (width, height, sheet, piece, spec, image); self.update()

    def clear(self):
        self.page = None; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#4a4d55"))
        if self.page:
            W, H, sheet, piece, spec, image = self.page
            k = min((self.width() - 20) / W, (self.height() - 20) / H)
            p.translate((self.width() - W * k) / 2, (self.height() - H * k) / 2); p.scale(k, k)
            p.fillRect(QRectF(0, 0, W, H), QColor("white"))
            if sheet is not None: B.draw_sheet(p, sheet, spec, image)
            else: B.draw_art(p, piece, spec, image); B.draw_lines(p, piece)
        p.end()


class GridBoxPanel(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw, self.box, self._busy, self._pages = mw, None, False, []
        self._image_key, self._image, self._art = None, None, {}
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(150); self.timer.timeout.connect(self.rebuild)
        h = QHBoxLayout(self); h.setContentsMargins(0, 0, 0, 0); sp = QSplitter(); h.addWidget(sp)
        left = QWidget(); lv = QVBoxLayout(left)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(left); sc.setMinimumWidth(330); sc.setMaximumWidth(480)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded); sp.addWidget(sc)

        def section(title, open_):
            body = QWidget(); form = QFormLayout(body); form.setContentsMargins(6, 2, 6, 6)
            lv.addWidget(Section(title, body, open_))
            return form

        f = section("Layout", True)
        self.name = QLineEdit(); f.addRow("Box name", self.name)
        self.rows = ispin(1, 4); self.cols = ispin(1, 4)
        f.addRow("Rows (front to back)", self.rows); f.addRow("Columns (side by side)", self.cols)
        self.cells_box = QWidget(); self.cells_grid = QGridLayout(self.cells_box); self.cells_grid.setContentsMargins(0, 0, 0, 0)
        f.addRow(self.cells_box)
        self.cell_widgets = []                                  # per compartment: [(deck combo, count spin), ...]
        self.risers = QCheckBox("False bottoms: raise shorter stacks"); f.addRow(self.risers)

        f = section("Cards", False)
        self.sleeve = QComboBox(); self.sleeve.addItems([DECK_SIZE, *G.SLEEVE_PRESETS]); f.addRow("Sleeves", self.sleeve)
        self.card_w = dspin(20, 300, 0.5, 1, " mm"); self.card_h = dspin(20, 300, 0.5, 1, " mm")
        f.addRow("Width (outside)", self.card_w); f.addRow("Height (outside)", self.card_h)
        self.card_mm = dspin(0.1, 2, 0.05, 2, " mm"); f.addRow("Thickness per card", self.card_mm)
        self.stack_n = ispin(1, 999); self.stack_n.setValue(20); self.stack_n.setSuffix(" cards")
        self.stack_mm = dspin(0, 500, 0.5, 1, " mm"); self.stack_mm.setSpecialValueText("height")
        line = QHBoxLayout(); line.addWidget(self.stack_n); line.addWidget(self.stack_mm)
        self.measure = QPushButton("Set"); self.measure.setFixedWidth(52); self.measure.clicked.connect(lambda *_: self.use_measured())
        self.measure.setToolTip("Measure a stack of cards with a ruler, enter both numbers and press Set"); line.addWidget(self.measure)
        f.addRow("Or measure a stack", line)
        self.slack = dspin(0.3, 6, 0.25, 2, " mm"); f.addRow("Free space per side", self.slack)

        f = section("Material and lid", True)
        self.material = QComboBox()
        for key, (label, _, _) in B.MATERIALS.items(): self.material.addItem(label, key)
        f.addRow("Material", self.material)
        self.paper_t = dspin(0.1, 4, 0.05, 2, " mm"); f.addRow("Thickness", self.paper_t)
        self.construction = QComboBox()
        for key, label in B.CONSTRUCTIONS.items(): self.construction.addItem(label, key)
        f.addRow("Built as", self.construction)
        self.wall_h = dspin(0, 150, 1, 1, " mm"); self.wall_h.setSpecialValueText("Automatic"); f.addRow("Wall height", self.wall_h)
        self.lid = QCheckBox("Make a lid"); f.addRow(self.lid)
        self.lid_style, self.lid_fit, self.lid_notch = QComboBox(), QComboBox(), QComboBox()
        for combo, choices in ((self.lid_style, B.LID_STYLES), (self.lid_fit, B.LID_FITS), (self.lid_notch, B.LID_NOTCHES)):
            for key, label in choices.items(): combo.addItem(label, key)
        f.addRow("Lid type", self.lid_style); f.addRow("Lid reaches", self.lid_fit)
        self.lid_depth = dspin(6, 160, 0.5, 1, " mm"); f.addRow("Lid skirt depth", self.lid_depth)
        f.addRow("Finger notches", self.lid_notch)
        self.lid_play = dspin(0.2, 3, 0.1, 2, " mm"); f.addRow("Lid play per side", self.lid_play)
        self.divider_style = QComboBox()
        for key, label in B.DIVIDERS.items(): self.divider_style.addItem(label, key)
        f.addRow("Dividers", self.divider_style)
        self.scoops = QCheckBox("Finger scoops (glue-tab build)"); f.addRow(self.scoops)

        f = section("Artwork", False)
        self.title = QLineEdit(); self.title.setPlaceholderText("Box name"); f.addRow("Title on lid", self.title)
        self.colour_btn = QPushButton(); self.colour_btn.setAutoDefault(False); f.addRow("Box colour", self.colour_btn)
        self.ink_btn = QPushButton(); f.addRow("Title colour", self.ink_btn)
        self.colour_btn.clicked.connect(lambda *_: self._pick_colour("colour")); self.ink_btn.clicked.connect(lambda *_: self._pick_colour("ink"))
        self.card_style = QCheckBox("Checkerboard and border, like my cards"); f.addRow(self.card_style)
        self.lid_card = QComboBox(); f.addRow("Character on the lid", self.lid_card)
        self.side_cards = {side: QComboBox() for side in B.SIDES}
        for side, combo in self.side_cards.items(): f.addRow(f"Character, {side} side", combo)
        row = QHBoxLayout()
        self.image_btn = QPushButton("Lid picture…"); self.image_btn.clicked.connect(lambda *_: self.choose_image()); row.addWidget(self.image_btn)
        clear = QPushButton("Remove"); clear.clicked.connect(lambda *_: self.set_image("")); row.addWidget(clear)
        f.addRow(row)

        f = section("Game info", False)
        self.info_corner, self.info_where = QComboBox(), QComboBox()
        for combo, choices in ((self.info_corner, B.INFO_CORNERS), (self.info_where, B.INFO_PLACES)):
            for key, label in choices.items(): combo.addItem(label, key)
        f.addRow("Corner", self.info_corner); f.addRow("Where", self.info_where)
        self.players, self.play_time, self.age, self.info_extra = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        for edit, label, hint in ((self.players, "Players", "2-4 players"), (self.play_time, "Play time", "30 min"),
                                  (self.age, "Age", "10+"), (self.info_extra, "Extra line", "optional")):
            edit.setPlaceholderText(hint); f.addRow(label, edit)

        f = section("Bottom of the box", False)
        self.bottom_title = QCheckBox("Show the game name"); f.addRow(self.bottom_title)
        self.bottom_card = QComboBox(); f.addRow("Character", self.bottom_card)
        self.bottom_text = QPlainTextEdit(); self.bottom_text.setPlaceholderText("What the game is about, what is in the box…")
        self.bottom_text.setMaximumHeight(110); f.addRow("Text", self.bottom_text)

        f = section("Paper", False)
        self.sheet = QComboBox(); self.sheet.addItems(list(G.SHEET_PRESETS)); f.addRow("Paper size", self.sheet)
        self.sheet_w = dspin(50, 2000, 1, 1, " mm"); self.sheet_h = dspin(50, 2000, 1, 1, " mm")
        f.addRow("Width", self.sheet_w); f.addRow("Height", self.sheet_h)
        lv.addStretch(1)
        compact(left)

        right = QWidget(); rv = QVBoxLayout(right)
        self.size_lbl = QLabel(); rv.addWidget(self.size_lbl)
        self.tabs = QTabWidget(); rv.addWidget(self.tabs, 1)
        three = QWidget(); tv = QVBoxLayout(three)
        self.view = BoxView(lambda: self.mw.project); tv.addWidget(self.view, 1)
        row = QHBoxLayout(); tv.addLayout(row)
        self.lid_on = QCheckBox("Show the lid"); self.lid_on.toggled.connect(self._show_lid); row.addWidget(self.lid_on)
        self.bottom_on = QCheckBox("Look underneath"); self.bottom_on.toggled.connect(self._show_bottom); row.addWidget(self.bottom_on)
        row.addWidget(QLabel("Drag to turn · wheel to zoom")); row.addStretch()
        self.tabs.addTab(three, "3D preview")
        flat = QWidget(); fv = QVBoxLayout(flat)
        self.page_combo = QComboBox(); fv.addWidget(self.page_combo); self.page_combo.currentIndexChanged.connect(self._show_page)
        self.pieces = PieceView(); fv.addWidget(self.pieces, 1)
        self.tabs.addTab(flat, "Flat pieces")
        self.report = QPlainTextEdit(); self.report.setReadOnly(True); self.report.setMaximumHeight(170); rv.addWidget(self.report)
        row = QHBoxLayout(); rv.addLayout(row)
        for text, fn, tip in (("Template PDF…", self.export_template, "Instructions plus every piece at actual size with cut and fold lines. Works for any material."),
                              ("Print && cut…", self.export_print_cut, "Artwork with Silhouette registration marks, plus matching DXF cut files (one piece per page)."),
                              ("Cut files…", self.export_cut, "DXF and SVG of the pieces, without artwork.")):
            b = QPushButton(text); b.setToolTip(tip); b.clicked.connect(lambda _=False, fn=fn: fn()); row.addWidget(b)
        sp.addWidget(right); sp.setStretchFactor(1, 1)

        for w in (self.name, self.title): w.textChanged.connect(self._edited)
        for w in (self.card_w, self.card_h, self.card_mm, self.slack, self.paper_t, self.wall_h, self.lid_depth, self.lid_play, self.sheet_w, self.sheet_h):
            w.valueChanged.connect(self._edited)
        for w in (self.lid, self.scoops, self.risers, self.card_style, self.bottom_title): w.toggled.connect(self._edited)
        for w in (self.players, self.play_time, self.age, self.info_extra): w.textChanged.connect(self._edited)
        self.bottom_text.textChanged.connect(self._edited)
        for w in (self.lid_style, self.lid_fit, self.lid_notch, self.divider_style, self.lid_card, self.bottom_card, self.info_corner, self.info_where, *self.side_cards.values()): w.currentIndexChanged.connect(self._edited)
        self.construction.currentIndexChanged.connect(self._edited)
        self.material.currentIndexChanged.connect(self._material_changed)
        self.sleeve.currentIndexChanged.connect(self._sleeve_changed)
        self.sheet.currentIndexChanged.connect(self._sheet_changed)
        self.rows.valueChanged.connect(self._grid_changed); self.cols.valueChanged.connect(self._grid_changed)
        self.colour, self.ink, self.image = "#ffffff", "#2b2d38", ""

    # ------------------------------------------------------------------ compartments
    def _decks(self):
        return [(d.name, sum(card_total_quantity(c) for c in d.cards)) for d in self.mw.project.data.decks if d.cards]

    def _build_cells(self, cells):
        while self.cells_grid.count():
            w = self.cells_grid.takeAt(0).widget()
            if w: w.hide(); w.deleteLater()
        self.cell_widgets = []
        for r in range(self.rows.value()):
            for c in range(self.cols.value()):
                i = r * self.cols.value() + c
                cell = cells[i] if i < len(cells) else {}
                decks = cell.get("decks", [cell]) or [{}]
                box = QGroupBox(f"Row {r + 1}, col {c + 1}"); v = QVBoxLayout(box); v.setContentsMargins(4, 4, 4, 4)
                rows = []
                for n, entry in enumerate(decks):
                    combo = QComboBox(); combo.setEditable(True); combo.setMinimumContentsLength(8)
                    combo.addItem("")
                    combo.addItems([name for name, _ in self._decks()])
                    combo.setCurrentText(entry.get("label", "")); combo.lineEdit().setPlaceholderText("Empty")
                    spin = ispin(0, 999); spin.setSuffix(" cards"); spin.setValue(entry.get("count", 0))
                    v.addWidget(combo)
                    line = QHBoxLayout(); v.addLayout(line); line.addWidget(spin, 1)
                    if len(decks) > 1:
                        drop = QPushButton("✕"); drop.setFixedWidth(28); drop.setToolTip("Take this deck out of the stack")
                        drop.clicked.connect(lambda _=False, i=i, n=n: self.remove_deck(i, n)); line.addWidget(drop)
                    combo.currentTextChanged.connect(lambda text, spin=spin: self._deck_picked(spin, text))
                    spin.valueChanged.connect(self._edited)
                    rows.append((combo, spin))
                add = QPushButton("+ Add deck"); add.setToolTip("Stack another deck in this compartment, under the ones above")
                add.clicked.connect(lambda _=False, i=i: self.add_deck(i)); v.addWidget(add)
                self.cells_grid.addWidget(box, r, c, Qt.AlignTop)
                self.cell_widgets.append(rows)

    def _rebuild_cells(self, cells):
        self._busy = True; self._build_cells(cells); self._busy = False
        self._edited()

    def add_deck(self, index):
        cells = self.cells(); cells[index]["decks"].append({"label": "", "count": 0})
        self._rebuild_cells(cells)

    def remove_deck(self, index, n):
        cells = self.cells(); del cells[index]["decks"][n]
        self._rebuild_cells(cells)

    def _deck_picked(self, picked, name):
        """Choosing a deck fills in its count, shared out between the places that hold the same deck."""
        if self._busy: return
        total = dict(self._decks()).get(name)
        if total is not None:
            same = [spin for rows in self.cell_widgets for combo, spin in rows if combo.currentText() == name]
            self._busy = True
            for n, spin in enumerate(same):
                spin.setValue(total // len(same) + (1 if n < total % len(same) else 0))
            self._busy = False
        self._edited()

    def cells(self):
        return [{"decks": [{"label": combo.currentText().strip(), "count": spin.value()} for combo, spin in rows]} for rows in self.cell_widgets]

    def _grid_changed(self, *_):
        if self._busy: return
        self._rebuild_cells(self.cells())

    # ------------------------------------------------------------------ spec <-> widgets
    def spec(self) -> B.GridSpec:
        return B.GridSpec(name=self.name.text().strip() or "Game box", rows=self.rows.value(), cols=self.cols.value(), cells=self.cells(),
                          sleeve_name=self.sleeve.currentText(), card_w=self.card_w.value(), card_h=self.card_h.value(), card_mm=self.card_mm.value(),
                          slack=self.slack.value(), wall_h=self.wall_h.value(), material=self.material.currentData(), paper_t=self.paper_t.value(),
                          construction=self.construction.currentData(), lid=self.lid.isChecked(), lid_depth=self.lid_depth.value(), lid_play=self.lid_play.value(),
                          scoops=self.scoops.isChecked(), sheet_name=self.sheet.currentText(), sheet_w=self.sheet_w.value(), sheet_h=self.sheet_h.value(),
                          title=self.title.text().strip(), colour=self.colour, ink=self.ink, image=self.image, risers=self.risers.isChecked(),
                          lid_style=self.lid_style.currentData(), lid_fit=self.lid_fit.currentData(), lid_notch=self.lid_notch.currentData(), card_style=self.card_style.isChecked(),
                          lid_card=self.lid_card.currentData() or "", bottom_card=self.bottom_card.currentData() or "",
                          **{f"{side}_card": combo.currentData() or "" for side, combo in self.side_cards.items()},
                          divider_style=self.divider_style.currentData(), info_corner=self.info_corner.currentData(), info_where=self.info_where.currentData(), players=self.players.text(), play_time=self.play_time.text(),
                          age=self.age.text(), info_extra=self.info_extra.text(), bottom_title=self.bottom_title.isChecked(), bottom_text=self.bottom_text.toPlainText())

    def load(self, s: B.GridSpec):
        self._busy = True
        self.name.setText(s.name); self.rows.setValue(s.rows); self.cols.setValue(s.cols); self._build_cells(s.cells)
        self.sleeve.setCurrentText(s.sleeve_name); self.card_w.setValue(s.card_w); self.card_h.setValue(s.card_h); self.card_mm.setValue(s.card_mm)
        self.slack.setValue(s.slack); self.wall_h.setValue(s.wall_h); self.material.setCurrentIndex(max(0, self.material.findData(s.material)))
        self.paper_t.setValue(s.paper_t); self.construction.setCurrentIndex(max(0, self.construction.findData(s.construction)))
        self.risers.setChecked(s.risers); self.card_style.setChecked(s.card_style)
        pictured = [(f"{c.name}  ·  {d.name}", c.id) for d in self.mw.project.data.decks for c in d.cards if self._art_asset(c)]
        for combo, key in ((self.info_corner, s.info_corner), (self.info_where, s.info_where), (self.divider_style, s.divider_style)):
            combo.setCurrentIndex(max(0, combo.findData(key)))
        for edit, value in ((self.players, s.players), (self.play_time, s.play_time), (self.age, s.age), (self.info_extra, s.info_extra)):
            edit.setText(value)
        self.bottom_title.setChecked(s.bottom_title); self.bottom_text.setPlainText(s.bottom_text)
        for combo, key in ((self.lid_card, s.lid_card), (self.bottom_card, s.bottom_card),
                           *((combo, getattr(s, f"{side}_card")) for side, combo in self.side_cards.items())):
            combo.clear(); combo.addItem("None", "")
            for label, cid in pictured: combo.addItem(label, cid)
            combo.setCurrentIndex(max(0, combo.findData(key)))
        for combo, key in ((self.lid_style, s.lid_style), (self.lid_fit, s.lid_fit), (self.lid_notch, s.lid_notch)):
            combo.setCurrentIndex(max(0, combo.findData(key)))
        self.lid.setChecked(s.lid); self.lid_depth.setValue(s.lid_depth); self.lid_play.setValue(s.lid_play); self.scoops.setChecked(s.scoops)
        self.sheet.setCurrentText(s.sheet_name); self.sheet_w.setValue(s.sheet_w); self.sheet_h.setValue(s.sheet_h); self.title.setText(s.title)
        self.colour, self.ink, self.image = s.colour, s.ink, s.image
        self._swatches()
        self._busy = False

    def default_spec(self):
        """One compartment per deck, side by side, biggest two decks first."""
        decks = self._decks()
        biggest = sorted(sorted(range(len(decks)), key=lambda i: -decks[i][1])[:2])
        cells = [{"label": decks[i][0], "count": decks[i][1]} for i in biggest]
        return B.GridSpec(name=f"{self.mw.project.data.name} box", cells=cells or [{}], cols=max(1, len(cells)))

    def refresh(self):
        data = self.mw.project.data.grid_box
        self.load(B.GridSpec.from_dict(data) if data else self.default_spec())
        self.rebuild(save=False)

    def _material_changed(self):
        if self._busy: return
        key = self.material.currentData()
        _, t, construction = B.MATERIALS[key]
        self._busy = True
        if key != "custom":
            self.paper_t.setValue(t); self.construction.setCurrentIndex(self.construction.findData(construction))
        self._busy = False
        self._edited()

    def _sleeve_changed(self):
        if self._busy: return
        name = self.sleeve.currentText()
        if name != "Custom":
            w, h = self.my_card_size() if name == DECK_SIZE else G.SLEEVE_PRESETS[name]
            self._busy = True; self.card_w.setValue(w); self.card_h.setValue(h); self._busy = False
        self._edited()

    def my_card_size(self):
        """The largest card among the decks in the box (or all decks while the box is empty)."""
        wanted = {d["label"] for cell in self.cells() for d in cell["decks"]}
        decks = [d for d in self.mw.project.data.decks if d.cards]
        cards = [c for d in decks if d.name in wanted for c in d.cards] or [c for d in decks for c in d.cards]
        designs = [self.mw.project.data.designs.get(c.front) for c in cards]
        sizes = [(d.width, d.height) for d in designs if d] or [(63.0, 88.0)]
        return max(w for w, _ in sizes), max(h for _, h in sizes)

    def use_measured(self):
        if self.stack_mm.value() > 0:
            self.card_mm.setValue(self.stack_mm.value() / self.stack_n.value())

    def _art_asset(self, card):
        design = self.mw.project.data.designs.get(card.front)
        layer = next((l for l in design.layers if l.type == "image" and l.props.get("asset")), None) if design else None
        return layer.props["asset"] if layer else ""

    def card_art(self, card_id):
        """A card's character picture, trimmed to what is drawn."""
        card = next((c for d in self.mw.project.data.decks for c in d.cards if c.id == card_id), None) if card_id else None
        key = self._art_asset(card) if card else ""
        if not key: return None
        if key not in self._art:
            try:
                img = QImage(str(self.mw.project.asset_path(key))).convertToFormat(QImage.Format_RGBA8888)
                alpha = np.frombuffer(img.constBits(), np.uint8, img.sizeInBytes()).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, :img.width(), 3]
                ys, xs = np.nonzero(alpha > 8)
                self._art[key] = img.copy(int(xs.min()), int(ys.min()), int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1) if len(xs) else img
            except Exception:
                self._art[key] = None
        return self._art[key]

    def art(self, spec):
        return {"picture": self.lid_image(spec.image), "lid": self.card_art(spec.lid_card), "bottom": self.card_art(spec.bottom_card),
                **{side: self.card_art(getattr(spec, f"{side}_card")) for side in B.SIDES}}

    def _sheet_changed(self):
        if self._busy: return
        name = self.sheet.currentText()
        if name != "Custom":
            self._busy = True; self.sheet_w.setValue(G.SHEET_PRESETS[name][0]); self.sheet_h.setValue(G.SHEET_PRESETS[name][1]); self._busy = False
        self._edited()

    def _show_bottom(self, on):
        self.view.show_bottom = on
        self.view.update()

    def _swatches(self):
        for button, colour in ((self.colour_btn, self.colour), (self.ink_btn, self.ink)):
            light = QColor(colour).lightness() > 140
            button.setText(colour); button.setStyleSheet(f"background: {colour}; color: {'black' if light else 'white'};")

    def _pick_colour(self, which):
        c = QColorDialog.getColor(QColor(getattr(self, which)), self, "Choose a colour")
        if not c.isValid(): return
        setattr(self, which, c.name()); self._swatches(); self._edited()

    def choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Picture for the lid", "", "Pictures (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not path: return
        data = Path(path).read_bytes()
        if QImage.fromData(data).isNull():
            QMessageBox.warning(self, "Grid box", "That file could not be read as a picture."); return
        self.set_image(self.mw.project.add_asset_bytes(data, Path(path).name, "image"))

    def set_image(self, key):
        self.image = key; self._edited()

    def lid_image(self, key):
        if not key: return None
        if key != self._image_key:
            try: img = QImage(str(self.mw.project.asset_path(key)))
            except Exception: img = QImage()
            self._image_key, self._image = key, (None if img.isNull() else img)
        return self._image

    # ------------------------------------------------------------------ build and show
    def _edited(self, *_):
        if self._busy: return
        self.timer.start()

    def rebuild(self, save=True):
        try:
            spec = self.spec(); self.box = B.design(spec)
        except Exception as e:                                          # never crash the UI on odd values
            self.report.setPlainText(f"Cannot build this box: {e}"); self.box = None; return
        if save and self.mw.project.data.grid_box != spec.to_dict():
            self.mw.project.data.grid_box = spec.to_dict(); self.mw.project.touch(); self.mw._title()
        box, dm = self.box, self.box.dims
        lid, style = spec.lid, spec.lid_style
        for w in (self.lid_style, self.lid_notch): w.setEnabled(lid)
        self.lid_fit.setEnabled(lid and style != "sleeve")
        self.lid_depth.setEnabled(lid and style != "sleeve" and spec.lid_fit == "custom")
        self.lid_play.setEnabled(lid)
        self.divider_style.setEnabled(spec.paper_t < 0.6 and spec.rows * spec.cols > 1)          # thick board is one layer
        for side, combo in self.side_cards.items():                          # a sleeve is open at two ends
            open_end = lid and style == "sleeve" and side in (("left", "right") if box.dims["outer"][0] > box.dims["outer"][1] else ("front", "back"))
            combo.setEnabled(lid and not open_end)
        self.view.show_box(box, self.art(spec))
        outer = dm["lid_outer"] or dm["outer"]
        self.size_lbl.setText(f"Box {outer[0]:.1f} x {outer[1]:.1f} x {dm['height']:.1f} mm  ·  walls {dm['wall']:g} mm  ·  {len(box.pieces)} different pieces")
        self._pages = [("sheet", sh, f"Sheet {i + 1} of {len(box.sheets)}") for i, sh in enumerate(box.sheets)]
        self._pages += [("piece", pc, f"{pc.name} (larger than the paper)") for pc in box.pieces if pc.name in box.oversize]
        cur = self.page_combo.currentIndex()
        self.page_combo.blockSignals(True); self.page_combo.clear(); self.page_combo.addItems([t for _, _, t in self._pages])
        self.page_combo.setCurrentIndex(min(max(cur, 0), max(0, len(self._pages) - 1))); self.page_combo.blockSignals(False)
        self._show_page()
        mark = {"error": "PROBLEM: ", "warning": "Check: ", "info": "Note: "}
        self.report.setPlainText("\n".join([mark[lv] + t for lv, t in box.warnings] + [""] + [f"{i}. {t}" for i, t in enumerate(box.steps, 1)]))

    def _show_page(self, *_):
        i = self.page_combo.currentIndex()
        if not self.box or not (0 <= i < len(self._pages)): self.pieces.clear(); return
        kind, item, _ = self._pages[i]
        s = self.box.spec; image = self.art(s)
        if kind == "sheet": self.pieces.show_page(s.sheet_w, s.sheet_h, item, None, s, image)
        else: self.pieces.show_page(item.w, item.h, None, item, s, image)

    def _show_lid(self, on):
        self.view.show_lid = on; self.view.update()

    # ------------------------------------------------------------------ export
    def _ready(self):
        self.rebuild(save=False)
        if not self.box: return False
        errors = [t for lv, t in self.box.warnings if lv == "error"]
        return not errors or QMessageBox.question(self, "Grid box", "This box has problems:\n\n" + "\n".join("• " + e for e in errors) + "\n\nExport anyway?") == QMessageBox.Yes

    def export_template(self):
        if not self._ready(): return
        path, _ = QFileDialog.getSaveFileName(self, "Save template", f"{self.box.spec.name} template.pdf", "PDF (*.pdf)")
        if not path: return
        pages = B.export_template(self.box, path, self.art(self.box.spec))
        QMessageBox.information(self, "Grid box", f"Saved {pages} pages to:\n{path}\n\nPrint at 100% (actual size) and check the 50 mm line on page 1.")

    def export_print_cut(self):
        if not self._ready(): return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for the print and cut files")
        if not folder: return
        files, skipped = B.export_print_cut(self.box, folder, self.mw.project.data.print_settings, self.art(self.box.spec))
        note = f"\n\nToo big to fit inside the registration marks, so left out: {', '.join(skipped)}. Use the template PDF for these." if skipped else ""
        if not files:
            QMessageBox.warning(self, "Grid box", "No piece fits inside the registration marks on this paper." + note); return
        QMessageBox.information(self, "Grid box", f"Wrote {len(files)} files to:\n{folder}\n\nPrint the PDF at 100%, then open the DXF for each page in Silhouette Studio "
                                                  f"(DXF import: As-is) with the same registration mark settings as your cards.{note}")

    def export_cut(self):
        if not self._ready(): return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for the cut files")
        if not folder: return
        files = B.export_cut_files(self.box, folder)
        self.mw.statusBar().showMessage(f"Wrote {len(files)} files to {folder}", 8000)
