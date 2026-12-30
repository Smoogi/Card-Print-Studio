"""Print & Cut Studio workspace: sheet layout, duplex preview, preflight and export."""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal, QVariantAnimation, QSize
from PySide6.QtGui import QAction, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap, QTransform, QFont
from PySide6.QtWidgets import (QMenu, QWidgetAction, QLineEdit, QTreeWidget, QTreeWidgetItem, QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                               QSplitter, QTabWidget, QToolButton, QVBoxLayout, QWidget, QSpinBox, QRadioButton, QButtonGroup, QTextEdit)

from .. import history, job
from ..deck import combined_deck
from ..duplex import back_placements, mirror_axis
from ..finishing import render_sheet_finish, preview_overlay
from ..layout import LayoutResult
from ..model import SHEET_PRESETS, PrintSettings
from ..printexport import ExportContext, render_sheet_image
from ..render import np_to_qimage, qimage_to_np
from .common import dspin, ispin, run_with_progress, FlowLayout, Section, compact
from .icons import icon as line_icon

VIEWS = ["Front", "Back", "Side by side", "See-through overlay", "Flip", "All sheets"]


class SheetPreview(QWidget):
    """Shows one sheet: front / back / side-by-side / see-through overlay / animated flip."""
    cardMoved = Signal(str, float, float)     # instance key, new dx, dy offsets (mm, total)
    sheetPicked = Signal(int)                 # a sheet clicked in the "All sheets" view

    def __init__(self):
        super().__init__()
        self.setMinimumSize(280, 320); self.setMouseTracking(True); self.setFocusPolicy(Qt.StrongFocus)
        self.layout_res: LayoutResult | None = None
        self.settings: PrintSettings | None = None
        self.img_f = self.img_b = self.img_fin = None
        self.sheet = 0; self.view = "Front"
        self.show_cut = True; self.show_printable = True; self.show_excl = True; self.show_bleed = True; self.show_finish = False
        self.flip_t = 1.0; self.flip_back_side = False
        self._anim = QVariantAnimation(self); self._anim.setDuration(900); self._anim.setStartValue(0.0); self._anim.setEndValue(1.0)
        self._anim.valueChanged.connect(self._flip_step)
        self.drag = None; self.sel_key = None; self.manual_offsets = {}
        self.axis = "x"
        self.msg = ""
        self.all_sheets = []; self._tiles = []      # [(caption, front, back)] for "All sheets"

    def set_data(self, layout, settings, img_f, img_b, img_fin=None):
        self.layout_res, self.settings, self.img_f, self.img_b, self.img_fin = layout, settings, img_f, img_b, img_fin
        if layout: self.axis = mirror_axis(layout.sheet_w, layout.sheet_h, settings.flip)
        self.update()

    def start_flip(self):
        if self.img_b is None: return
        self.view = "Flip"; self._anim.stop(); self._anim.start()

    def _flip_step(self, v):
        self.flip_t = v; self.update()

    def _scale_to(self, rect, w, h):
        s = min(rect.width() / w, rect.height() / h)
        return QRectF(rect.center().x() - w * s / 2, rect.center().y() - h * s / 2, w * s, h * s), s

    def _draw_sheet(self, p, target: QRectF, img, back=False, overlay=True):
        L = self.layout_res
        p.save()
        p.fillRect(target.translated(3, 3), QColor(0, 0, 0, 60))
        if img is not None:
            p.drawImage(target, img)
        else:
            p.fillRect(target, Qt.white)
        if self.show_finish and self.img_fin is not None and not back:
            p.drawImage(target, self.img_fin)
        p.setPen(QPen(QColor(100, 100, 100), 1)); p.setBrush(Qt.NoBrush); p.drawRect(target)
        sx, sy = target.width() / L.sheet_w, target.height() / L.sheet_h
        p.translate(target.topLeft()); p.scale(sx, sy)
        if overlay:
            if self.show_printable:
                pen = QPen(QColor(0, 160, 90), 0); pen.setStyle(Qt.DashLine); p.setPen(pen)
                p.drawRect(QRectF(L.printable.x, L.printable.y, L.printable.w, L.printable.h))
            if self.show_excl and not back:
                p.setPen(Qt.NoPen); p.setBrush(QColor(255, 0, 0, 40))
                for e in L.exclusions: p.drawRect(QRectF(e.x, e.y, e.w, e.h))
                if self.settings.cut_mode == "studio_pc":      # Studio's own registration marks (preview only, never exported)
                    st = self.settings; mx, my, ln = st.pc_margin_x, st.pc_margin_y, st.pc_mark_len
                    pen = QPen(QColor(20, 20, 20), 0.5); pen.setCapStyle(Qt.FlatCap); p.setPen(pen)
                    for cx, cy, dx, dy in ((mx, my, 1, 1), (L.sheet_w - mx, my, -1, 1), (mx, L.sheet_h - my, 1, -1), (L.sheet_w - mx, L.sheet_h - my, -1, -1)):
                        p.drawLine(QPointF(cx, cy), QPointF(cx + dx * ln, cy)); p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * ln))
            if self.show_bleed and self.settings.bleed > 0 and self.layout_res.sheets and not back:
                b = self.settings.bleed
                pen = QPen(QColor(40, 110, 255), 0); pen.setStyle(Qt.DashDotLine); p.setPen(pen); p.setBrush(Qt.NoBrush)
                for pl in L.sheets[min(self.sheet, len(L.sheets) - 1)].placements:
                    p.drawRoundedRect(QRectF(pl.x - b, pl.y - b, pl.w + 2 * b, pl.h + 2 * b), pl.radius + b, pl.radius + b)
            if self.show_cut and self.layout_res.sheets:
                pen = QPen(QColor(230, 20, 20), 0); p.setPen(pen); p.setBrush(Qt.NoBrush)
                sheet = L.sheets[min(self.sheet, len(L.sheets) - 1)]
                if not back:
                    for pl in sheet.placements:
                        p.drawRoundedRect(QRectF(pl.x, pl.y, pl.w, pl.h), pl.radius, pl.radius)
                else:
                    for bp in back_placements(sheet, L.sheet_w, L.sheet_h, self.settings.flip, self.settings.back_orientation):
                        p.drawRoundedRect(QRectF(bp.x, bp.y, bp.w, bp.h), bp.front.radius, bp.front.radius)
            if self.sel_key and not back:
                sheet = L.sheets[min(self.sheet, len(L.sheets) - 1)]
                for pl in sheet.placements:
                    if pl.inst.key == self.sel_key:
                        p.setPen(QPen(QColor(0, 120, 255), 0)); p.setBrush(QColor(0, 120, 255, 50)); p.drawRect(QRectF(pl.x, pl.y, pl.w, pl.h))
        p.restore()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.SmoothPixmapTransform, True); p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), self.palette().alternateBase())
        L = self.layout_res
        if L is None or self.img_f is None:
            p.setPen(self.palette().text().color()); p.drawText(self.rect(), Qt.AlignCenter, self.msg or "Nothing to print.\nEnable cards and set quantities in the Deck Manager.")
            return
        area = self.rect().adjusted(12, 12, -12, -12)
        v = self.view
        self._rects = []; self._tiles = []
        if v == "All sheets":
            self._paint_all_sheets(p, area); return
        if v == "Front":
            r, s = self._scale_to(area, L.sheet_w, L.sheet_h); self._draw_sheet(p, r, self.img_f); self._rects = [(r, s)]
        elif v == "Back":
            r, s = self._scale_to(area, L.sheet_w, L.sheet_h); self._draw_sheet(p, r, self.img_b, True)
        elif v == "Side by side":
            half = area.width() / 2 - 6
            for i, (img, back) in enumerate(((self.img_f, False), (self.img_b, True))):
                box = QRectF(area.x() + i * (half + 12), area.y(), half, area.height())
                r, s = self._scale_to(box, L.sheet_w, L.sheet_h); self._draw_sheet(p, r, img, back)
                if i == 0: self._rects = [(r, s)]
                p.setPen(self.palette().text().color()); p.drawText(r.x(), r.y() - 2, "FRONT" if i == 0 else "BACK (as seen after turning over, %s edge)" % self.settings.flip)
        elif v == "See-through overlay":
            r, s = self._scale_to(area, L.sheet_w, L.sheet_h)
            self._draw_sheet(p, r, self.img_f, overlay=False)
            if self.img_b is not None:
                # viewing the back through the paper: undo the turn-over mirror, then multiply
                tr = QImage(self.img_b.size(), QImage.Format_ARGB32_Premultiplied); tr.fill(Qt.transparent)
                q = QPainter(tr)
                mir = self.img_b.mirrored(self.axis == "x", self.axis == "y")
                q.drawImage(0, 0, mir); q.end()
                p.setCompositionMode(QPainter.CompositionMode_Multiply); p.setOpacity(0.55); p.drawImage(r, tr)
                p.setCompositionMode(QPainter.CompositionMode_SourceOver); p.setOpacity(1.0)
            self._rects = [(r, s)]
        else:   # Flip
            r, s = self._scale_to(area, L.sheet_w, L.sheet_h)
            t = self.flip_t
            ang = t * 180.0
            showing_back = ang > 90
            k = abs(__import__("math").cos(__import__("math").radians(ang)))
            p.save()
            c = r.center(); p.translate(c)
            if self.axis == "x": p.scale(max(k, 0.01), 1)
            else: p.scale(1, max(k, 0.01))
            p.translate(-c)
            self._draw_sheet(p, r, self.img_b if showing_back else self.img_f, showing_back)
            p.restore()
            p.setPen(self.palette().text().color())
            p.drawText(area.x(), area.bottom(), "Turning the sheet over about its %s edge: %s" % ("long" if self.settings.flip == "long" else "short", "BACK" if showing_back else "FRONT"))

    def _paint_all_sheets(self, p, area):
        """Every sheet at once, front and back next to each other, so nothing is hidden on an unseen side."""
        L = self.layout_res; n = len(self.all_sheets)
        if not n: return
        gap, head = 10, 34
        def scale(cols):
            rows = -(-n // cols)
            return min((area.width() - gap * (cols - 1)) / cols / (2 * L.sheet_w + 4), (area.height() - gap * (rows - 1)) / rows / (L.sheet_h + head * 2))
        cols = max(range(1, n + 1), key=lambda c: min((area.width() - gap * (c - 1)) / c / (2 * L.sheet_w + 4),
                                                     ((area.height() - gap * (-(-n // c) - 1)) / -(-n // c) - head) / L.sheet_h))
        rows = -(-n // cols); cw = (area.width() - gap * (cols - 1)) / cols; ch = (area.height() - gap * (rows - 1)) / rows
        s = max(0.05, min((cw - 4) / (2 * L.sheet_w), (ch - head) / L.sheet_h))
        for i, (caption, front, back) in enumerate(self.all_sheets):
            x = area.x() + (i % cols) * (cw + gap); y = area.y() + (i // cols) * (ch + gap)
            p.setPen(self.palette().text().color())
            p.drawText(QRectF(x, y, cw, head), Qt.AlignHCenter | Qt.TextWordWrap, f"Sheet {i + 1}: {caption}")
            left = x + (cw - (2 * L.sheet_w * s + 4)) / 2
            for k, img in enumerate((front, back)):
                r = QRectF(left + k * (L.sheet_w * s + 4), y + head, L.sheet_w * s, L.sheet_h * s)
                p.fillRect(r, Qt.white)
                if img is not None: p.drawImage(r, img)
                p.setPen(QPen(QColor(100, 100, 100), 1)); p.setBrush(Qt.NoBrush); p.drawRect(r)
            self._tiles.append((QRectF(x, y, cw, ch), i))

    # drag cards in front view for manual position adjustment
    def _to_mm(self, pos):
        if not getattr(self, "_rects", None): return None
        r, s = self._rects[0]
        return ((pos.x() - r.x()) / s, (pos.y() - r.y()) / s)

    def mousePressEvent(self, e):
        if self.view == "All sheets":
            for r, i in self._tiles:
                if r.contains(e.position()): self.sheetPicked.emit(i)
            return
        if self.view not in ("Front", "Side by side") or not self.layout_res or not self.layout_res.sheets: return
        m = self._to_mm(e.position())
        if not m: return
        sheet = self.layout_res.sheets[min(self.sheet, len(self.layout_res.sheets) - 1)]
        self.sel_key = None
        for pl in sheet.placements:
            if pl.x <= m[0] <= pl.x + pl.w and pl.y <= m[1] <= pl.y + pl.h:
                self.sel_key = pl.inst.key; self.drag = (m, self.manual_offsets.get(pl.inst.key, (0.0, 0.0)))
        self.update(); self.setFocus()

    def mouseMoveEvent(self, e):
        if self.drag and self.sel_key:
            m = self._to_mm(e.position())
            if m:
                dx = round((m[0] - self.drag[0][0]) * 2) / 2 + self.drag[1][0]; dy = round((m[1] - self.drag[0][1]) * 2) / 2 + self.drag[1][1]
                self.cardMoved.emit(self.sel_key, dx, dy)

    def mouseReleaseEvent(self, e): self.drag = None

    def keyPressEvent(self, e):
        d = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if d and self.sel_key:
            step = 1.0 if e.modifiers() & Qt.ShiftModifier else 0.1
            o = self.manual_offsets.get(self.sel_key, (0.0, 0.0))
            self.cardMoved.emit(self.sel_key, o[0] + d[0] * step, o[1] + d[1] * step)
        else:
            super().keyPressEvent(e)


class PrintStudio(QWidget):
    changed = Signal()

    def __init__(self, mainwin):
        super().__init__()
        self.mw = mainwin
        self.only_ids = None
        self.only_label = ""
        self.source = None                      # (throw-away project, deck) while printing rulebook pages
        self.layout_res = None; self.instances = []
        self._loading = False
        self.exctx = None
        lay = QHBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Horizontal); lay.addWidget(split)
        side = QWidget(); side.setMinimumWidth(260); side.setMaximumWidth(400); sv = QVBoxLayout(side); sv.setContentsMargins(0, 0, 0, 0); sv.setSpacing(0)
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.panel = QWidget(); sa.setWidget(self.panel); sv.addWidget(sa, 1)
        self.footer = QWidget(); sv.addWidget(self.footer); split.addWidget(side)
        self._build_panel()
        compact(side)
        mid = QWidget(); ml = QVBoxLayout(mid); ml.setContentsMargins(0, 0, 0, 0); ml.setSpacing(2)
        bar = FlowLayout(); bar.setContentsMargins(4, 2, 4, 0); ml.addLayout(bar)
        self.view_combo = QComboBox(); self.view_combo.addItems(VIEWS); self.view_combo.setToolTip("Which side of the sheet to show"); bar.addWidget(self.view_combo)
        self.prev_btn = QToolButton(); self.prev_btn.setText("◀"); self.next_btn = QToolButton(); self.next_btn.setText("▶")
        self.sheet_label = QLabel("Sheet 1/1"); bar.addWidget(self.prev_btn); bar.addWidget(self.sheet_label); bar.addWidget(self.next_btn)
        self.flip_btn = QPushButton("Flip sheet"); bar.addWidget(self.flip_btn)
        self.cb_cut = QCheckBox("Cut contours"); self.cb_cut.setChecked(True); self.cb_print = QCheckBox("Printable area"); self.cb_print.setChecked(True)
        self.cb_excl = QCheckBox("Registration marks / zones"); self.cb_excl.setChecked(True); self.cb_fin = QCheckBox("Finishing coverage")
        self.cb_bleed = QCheckBox("Bleed area"); self.cb_bleed.setChecked(True)
        self.reset_off = QPushButton("Reset manual positions")
        show = QMenu(self)
        for c in (self.cb_cut, self.cb_bleed, self.cb_print, self.cb_excl, self.cb_fin, self.reset_off):
            wa = QWidgetAction(show); wa.setDefaultWidget(c); show.addAction(wa); c.setStyleSheet("padding:3px 8px")
        sb = QToolButton(); sb.setText("Show"); sb.setIcon(line_icon("view")); sb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); sb.setPopupMode(QToolButton.InstantPopup); sb.setMenu(show)
        sb.setToolTip("What the preview overlays, and resetting cards you moved by hand"); bar.addWidget(sb)
        self.preview = SheetPreview(); ml.addWidget(self.preview, 1)
        split.addWidget(mid)
        right = QTabWidget(); right.setMaximumWidth(380); right.setMinimumWidth(190); split.addWidget(right)
        iw = QWidget(); il = QVBoxLayout(iw); self.info = QLabel(); self.info.setWordWrap(True); self.info.setAlignment(Qt.AlignTop)
        il.addWidget(self.info); self.pre_list = QListWidget(); self.pre_list.setWordWrap(True); self.pre_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.pre_list.setResizeMode(QListWidget.Adjust); il.addWidget(QLabel("Preflight checks:")); il.addWidget(self.pre_list, 1)
        right.addTab(iw, "Job")
        self.instr = QPlainTextEdit(); self.instr.setReadOnly(True); self.instr.setFont(QFont("Consolas", 8)); right.addTab(self.instr, "Instructions")
        split.setStretchFactor(1, 1); split.setSizes([290, 1000, 290])
        self.view_combo.currentTextChanged.connect(self._view_changed)
        self.prev_btn.clicked.connect(lambda: self._nav(-1)); self.next_btn.clicked.connect(lambda: self._nav(1))
        self.flip_btn.clicked.connect(self.preview.start_flip)
        for c, a in ((self.cb_cut, "show_cut"), (self.cb_print, "show_printable"), (self.cb_excl, "show_excl"), (self.cb_bleed, "show_bleed"), (self.cb_fin, "show_finish")):
            c.toggled.connect(lambda v, a=a: (setattr(self.preview, a, v), self._render_preview() if a == "show_finish" else self.preview.update()))
        self.preview.cardMoved.connect(self._card_moved); self.reset_off.clicked.connect(self._reset_offsets)
        self.preview.sheetPicked.connect(self._open_sheet)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(200); self.timer.timeout.connect(self.recompute)

    # ------------------------------------------------------------------ settings panel
    @property
    def project(self): return self.source[0] if self.source else self.mw.project

    def _open_sheet(self, i):
        self.preview.sheet = i; self.view_combo.setCurrentText("Side by side"); self._update_info(); self._render_preview()

    def set_rulebook_source(self, tmp, deck, label):
        """Print & cut a rulebook: `tmp` holds the page pieces and shares the real project's settings."""
        self._drop_source()
        self.only_ids = None; self.only_label = ""; self.source = (tmp, deck); self.exctx = None
        self.preview.manual_offsets = {}; self.preview.sheet = 0
        self.src_label.setText(label); self.src_clear.setText("Back to cards"); self.src_pick.setEnabled(False)
        self.view_combo.setCurrentText("All sheets"); self.schedule()

    def _drop_source(self):
        if not self.source: return
        old, self.source = self.source[0], None; self.exctx = None; old.close()
        self.src_clear.setText("Print all enabled"); self.src_pick.setEnabled(True); self.view_combo.setCurrentText("Front")

    @property
    def s(self): return self.project.settings

    def _build_panel(self):
        v = QVBoxLayout(self.panel); v.setContentsMargins(4, 4, 4, 4); v.setSpacing(4)
        def group(title):
            g = QGroupBox(title); f = QFormLayout(g); f.setContentsMargins(6, 6, 6, 4); f.setVerticalSpacing(3); v.addWidget(g); return f
        def section(title):                      # settings you set once: collapsed until opened
            w = QWidget(); f = QFormLayout(w); f.setContentsMargins(6, 2, 6, 4); f.setVerticalSpacing(3); later.append(Section(title, w, open_=False)); return f
        later = []
        f = group("Cards to print")
        self.src_label = QLabel("All enabled cards"); self.src_label.setWordWrap(True)
        self.src_clear = QPushButton("Print all enabled"); self.src_clear.clicked.connect(self.clear_selection)
        self.src_pick = QPushButton("Choose cards from all decks…"); self.src_pick.clicked.connect(self.choose_cards)
        self.src_hist = QPushButton("Print history / reprint changed…"); self.src_hist.clicked.connect(self.show_history)
        f.addRow(self.src_label); f.addRow(self.src_pick); f.addRow(self.src_clear); f.addRow(self.src_hist)
        basic = group("Settings")
        lay_f = section("Sheet layout")
        back_f = section("Back sides")
        cut_f = section("Cutting and registration marks")
        out_f = section("Printer, calibration and output")
        self.sheet_combo = QComboBox(); self.sheet_combo.addItems(list(SHEET_PRESETS))
        self.sw = dspin(20, 2000, 1, 1, " mm"); self.sh = dspin(20, 2000, 1, 1, " mm")
        self.orient = QComboBox(); self.orient.addItems(["auto", "portrait", "landscape"])
        self.margin = dspin(0, 100, 0.5, 2, " mm"); self.gutter = dspin(0, 50, 0.25, 2, " mm")
        self.layout_mode = QComboBox(); self.layout_mode.addItems(["grid", "pack"]); self.allow_rot = QCheckBox("Allow card rotation")
        for lab, w in (("Width", self.sw), ("Height", self.sh), ("Margin", self.margin), ("Gutter", self.gutter), ("Layout", self.layout_mode), ("", self.allow_rot)): lay_f.addRow(lab, w)
        self.bleed_combo = QComboBox(); self.bleed_combo.addItems(["Disabled", "0.5 mm", "1 mm", "1.5 mm", "2 mm", "Custom"]); self.bleed = dspin(0, 10, 0.25, 2, " mm")
        self.bleed_mode = QComboBox(); self.bleed_mode.addItems(["none", "included", "mirror", "replicate"])
        self.bleed_mode.setToolTip("none: only existing artwork shows in the bleed\nincluded: artwork already contains bleed\nmirror / replicate: conventional edge extension (no AI)")
        lay_f.addRow("Custom bleed", self.bleed); lay_f.addRow("Bleed source", self.bleed_mode)
        self.duplex = QComboBox(); self.duplex.addItems(["none", "auto", "manual"]); self.flip = QComboBox(); self.flip.addItems(["long", "short"])
        self.order = QComboBox(); self.order.addItems(["interleaved", "fronts_then_backs", "manual_refeed"]); self.rev = QCheckBox("Reverse back page order")
        self.back_or = QComboBox(); self.back_or.addItems(["physical_top", "page_upright"]); self.mirror_art = QCheckBox("Mirror back artwork (explicit)")
        for lab, w in (("Page order", self.order), ("", self.rev), ("Back orientation", self.back_or), ("", self.mirror_art)): back_f.addRow(lab, w)
        self.cut_mode = QComboBox()
        for lab, val in (("Silhouette Print & Cut (Studio marks)", "studio_pc"), ("Silhouette (marks printed by this app)", "silhouette"),
                         ("Crop marks", "crop_marks"), ("Guillotine", "guillotine"), ("None", "none")):
            self.cut_mode.addItem(lab, val)
        self.plotter = QComboBox(); self.cut_lines = QCheckBox("Print cut lines"); self.crop = QCheckBox("Crop marks"); self.guil = QCheckBox("Guillotine ticks")
        self.auto_len = QCheckBox("Shorten registration arms to fit"); self.sheet_ids = QCheckBox("Print sheet identifiers"); self.reminder = QCheckBox("Print '100% / Actual size' reminder")
        self.excl_lam = QCheckBox("Exclude registration areas from film")
        for lab, w in (("Plotter profile", self.plotter), ("", self.cut_lines), ("", self.crop), ("", self.guil), ("", self.auto_len),
                       ("", self.sheet_ids), ("", self.reminder), ("", self.excl_lam)): cut_f.addRow(lab, w)
        self.pc_x = dspin(0, 60, 0.5, 1, " mm"); self.pc_y = dspin(0, 80, 0.5, 1, " mm")
        self.pc_len = dspin(5, 60, 0.5, 1, " mm"); self.cut_dx = dspin(-5, 5, 0.05, 2, " mm"); self.cut_dy = dspin(-5, 5, 0.05, 2, " mm")
        self.pc_x.setToolTip("Studio's registration-mark inset from the left/right paper edge (set it to 10 mm in Studio too; its default is 15.88 mm, Print & Cut panel > More Settings).")
        self.pc_y.setToolTip("Studio's inset from the top/bottom edge. Studio reserves a full-width band this tall at the top and bottom (default 15.88 mm; the minimum Studio accepts is 10 mm).")
        self.pc_len.setToolTip("Studio's registration-mark arm length (default 20 mm). Each corner reserves (inset + arm) squared.")
        self.pc_marks = QCheckBox("Print Studio-style marks (File > Print / PDF)"); self.pc_marks.setChecked(True)
        self.pc_marks.setToolTip("Draws registration marks at the inset/length above when you print from THIS app. They must match Studio's marks exactly\n(same inset, length 20 mm, thickness 0.5 mm) and be printed at 100%. The Silhouette package PNGs never contain marks.")
        cut_f.addRow(self.pc_marks)
        self.blank = QCheckBox("Blank cards (no artwork)"); self.blank.setChecked(False)
        self.blank.setToolTip("Prints the sheet with the same layout, positions, registration marks and cut lines but WITHOUT any card artwork (front and back).\nFor printing empty cards. Applies to File > Print / PDF, previews and PNG sheets. Switch it off again for normal jobs.")
        self.cut_dx.setToolTip("Shifts ONLY the cut lines in the DXF/SVG (+ = right). Use to compensate a constant offset you measured on a test cut.")
        self.cut_dy.setToolTip("Shifts ONLY the cut lines in the DXF/SVG (+ = down). If the cut lands 0.5 mm too HIGH on the card, enter +0.50.\nDefault is +0.50 mm for every new job (this printer/cutter combination); change it only if you recalibrate.\nArtwork and layout never move.")
        cut_f.addRow("Cut offset X", self.cut_dx); cut_f.addRow("Cut offset Y", self.cut_dy)
        cut_f.addRow("Mark inset left/right", self.pc_x); cut_f.addRow("Mark inset top/bottom", self.pc_y); cut_f.addRow("Mark arm length", self.pc_len)
        self.pc_btn = QPushButton("Silhouette package…"); self.pc_btn.setToolTip("PNG artwork + DXF/SVG cut paths + import guide (no marks, no cut lines in the artwork)")
        self.pc_btn.clicked.connect(self.export_silhouette)
        self.material = QComboBox(); self.printer = QComboBox()
        self.cal_label = QLabel(); self.cal_btn = QPushButton("Calibration wizard…")
        for lab, w in (("Paper", self.sheet_combo), ("Orientation", self.orient), ("Bleed", self.bleed_combo), ("Duplex", self.duplex), ("Flip edge", self.flip),
                       ("Cut mode", self.cut_mode), ("Material", self.material)): basic.addRow(lab, w)
        basic.addRow(self.blank)
        out_f.addRow("Printer", self.printer); out_f.addRow("Calibration", self.cal_label); out_f.addRow(self.cal_btn)
        self.dpi = QComboBox(); self.dpi.setEditable(True); self.dpi.addItems(["300", "600", "1200"]); self.job_name = QLineEdit()
        self.fin_expand = dspin(-3, 3, 0.1, 2, " mm")
        out_f.addRow("Raster dpi", self.dpi); out_f.addRow("Job name", self.job_name); out_f.addRow("Finishing expand", self.fin_expand)
        self.sheet_sel = QLineEdit(); self.sheet_sel.setPlaceholderText("all   (e.g. 1-3, 5)")
        self.sheet_sel.setToolTip("Which sheets (pages) to print or export: 'all', a list like 1,3,5, or ranges like 2-4. Applies to Print…, the PDFs and the\nSilhouette package. Sheet numbers are the ones shown in the preview ('Sheet 2/4'). Not saved with the project.")
        self.sheet_cur = QPushButton("This sheet"); self.sheet_cur.setToolTip("Use only the sheet currently shown in the preview")
        self.sheet_cur.clicked.connect(lambda: self.sheet_sel.setText(str(self.preview.sheet + 1)))
        for sec in later: v.addWidget(sec)
        v.addStretch()
        fv = QVBoxLayout(self.footer); fv.setContentsMargins(6, 4, 6, 6); fv.setSpacing(4)
        _r = QHBoxLayout(); _r.addWidget(QLabel("Sheets")); _r.addWidget(self.sheet_sel, 1); _r.addWidget(self.sheet_cur); fv.addLayout(_r)
        pb = QPushButton("Print…"); pb.setToolTip("Open the printer dialog"); pb.clicked.connect(lambda: self.print_job("duplex"))
        pb.setStyleSheet("QPushButton{background:#2f6fd0;color:white;font-weight:bold;padding:7px;border-radius:4px}QPushButton:hover{background:#3a7fe4}"); fv.addWidget(pb)
        _b = QHBoxLayout(); fv.addLayout(_b)
        def menu_button(text, entries, tip):
            b = QPushButton(text); b.setToolTip(tip); m = QMenu(b)
            for t, fn in entries: m.addAction(t, fn)
            b.setMenu(m); return b
        _b.addWidget(menu_button("Export PDF", [("Both sides (duplex)…", lambda: self.export_one("duplex")), ("Fronts only…", lambda: self.export_one("fronts")),
                                                ("Backs only…", lambda: self.export_one("backs"))], "Save the sheets as PDF"))
        _b.addWidget(menu_button("More", [("Print fronts only…", lambda: self.print_job("fronts")), ("Print backs only…", lambda: self.print_job("backs")),
                                          ("Export job package…", self.export_package), ("Cut files…", self.export_cut), ("Finishing masks…", self.export_finish),
                                          ("Alignment test…", self.export_align)], "Single-side printing, packages, cut files and tests"))
        fv.addWidget(self.pc_btn)
        self.cal_btn.clicked.connect(self.mw.open_calibration_wizard)
        # change wiring
        for w in (self.sw, self.sh, self.margin, self.gutter, self.bleed, self.fin_expand, self.pc_x, self.pc_y, self.pc_len, self.cut_dx, self.cut_dy):
            w.valueChanged.connect(self._ui_changed)
        self.pc_marks.toggled.connect(self._ui_changed); self.blank.toggled.connect(self._ui_changed)
        for w in (self.orient, self.layout_mode, self.bleed_mode, self.duplex, self.flip, self.order, self.back_or, self.cut_mode, self.plotter, self.material, self.printer):
            w.currentTextChanged.connect(self._ui_changed)
        for w in (self.allow_rot, self.rev, self.mirror_art, self.cut_lines, self.crop, self.guil, self.auto_len, self.sheet_ids, self.reminder, self.excl_lam):
            w.toggled.connect(self._ui_changed)
        self.cut_mode.activated.connect(self._mode_chosen)
        self.job_name.editingFinished.connect(self._ui_changed); self.dpi.currentTextChanged.connect(self._ui_changed)
        self.sheet_combo.activated.connect(self._sheet_preset); self.bleed_combo.activated.connect(self._bleed_preset)

    def _mode_chosen(self, *_):
        """Choosing Silhouette Print & Cut applies the workflow defaults once (1 mm bleed, edge replication) without touching a bleed already set."""
        if self.cut_mode.currentData() == "studio_pc" and self.bleed.value() == 0:
            self._loading = True; self.bleed.setValue(1.0); self.bleed_combo.setCurrentText("1 mm")
            if self.bleed_mode.currentText() == "none": self.bleed_mode.setCurrentText("replicate")
            self._loading = False
        self._ui_changed()

    def _sheet_preset(self, *_):
        n = self.sheet_combo.currentText()
        if n != "Custom": self.sw.setValue(SHEET_PRESETS[n][0]); self.sh.setValue(SHEET_PRESETS[n][1])

    def _bleed_preset(self, *_):
        t = self.bleed_combo.currentText()
        if t != "Custom": self.bleed.setValue(0 if t == "Disabled" else float(t.split()[0]))

    def load_settings(self):
        s = self.s; self._loading = True
        self.sheet_combo.setCurrentText(s.sheet_name if s.sheet_name in SHEET_PRESETS else "Custom")
        self.sw.setValue(s.sheet_w); self.sh.setValue(s.sheet_h); self.orient.setCurrentText(s.orientation); self.margin.setValue(s.margin)
        self.gutter.setValue(s.gutter); self.layout_mode.setCurrentText(s.layout); self.allow_rot.setChecked(s.allow_rotate)
        self.bleed.setValue(s.bleed); self.bleed_mode.setCurrentText(s.bleed_mode)
        self.bleed_combo.setCurrentText({0: "Disabled", 0.5: "0.5 mm", 1: "1 mm", 1.5: "1.5 mm", 2: "2 mm"}.get(s.bleed, "Custom"))
        self.duplex.setCurrentText(s.duplex); self.flip.setCurrentText(s.flip); self.order.setCurrentText(s.page_order); self.rev.setChecked(s.reverse_backs)
        self.back_or.setCurrentText(s.back_orientation); self.mirror_art.setChecked(s.mirror_back_art)
        self.cut_mode.setCurrentIndex(max(0, self.cut_mode.findData(s.cut_mode))); self.pc_x.setValue(s.pc_margin_x); self.pc_y.setValue(s.pc_margin_y); self.pc_len.setValue(s.pc_mark_len); self.cut_dx.setValue(s.cut_offset_x); self.cut_dy.setValue(s.cut_offset_y); self.pc_marks.setChecked(bool(s.studio_marks_in_print)); self.blank.setChecked(bool(s.blank_cards))
        self.cut_lines.setChecked(s.cut_lines); self.crop.setChecked(s.crop_marks); self.guil.setChecked(s.guillotine_guides)
        self.auto_len.setChecked(s.auto_mark_length); self.sheet_ids.setChecked(s.sheet_ids); self.reminder.setChecked(s.actual_size_reminder)
        self.excl_lam.setChecked(s.exclude_reg_from_lamination)
        self.job_name.setText(s.job_name); self.dpi.setCurrentText(str(s.dpi))
        self.refresh_profiles()
        self._loading = False
        self.preview.manual_offsets = {k: tuple(v) for k, v in (s.manual_offsets or {}).items()}
        self.schedule()

    def refresh_profiles(self):
        d = self.project.data; s = self.s; was = self._loading; self._loading = True
        for cb, store, cur in ((self.plotter, d.plotters, s.plotter_id), (self.material, d.materials, s.material_id), (self.printer, d.printers, s.printer_id)):
            cb.clear()
            for k, v in store.items(): cb.addItem(v.name, k)
            i = cb.findData(cur); cb.setCurrentIndex(max(0, i))
        self.cal_label.setText(self._cal_text())
        self._loading = was

    def _cal_text(self):
        c = self.s.calibration
        return f"front dx {c.front.dx:+.2f} dy {c.front.dy:+.2f} | back dx {c.back.dx:+.2f} dy {c.back.dy:+.2f} rot {c.back.rotation:+.3f}°"

    def _ui_changed(self, *_):
        if self._loading: return
        s = self.s
        s.sheet_name = self.sheet_combo.currentText(); s.sheet_w, s.sheet_h = self.sw.value(), self.sh.value()
        if s.sheet_name != "Custom" and SHEET_PRESETS.get(s.sheet_name) != (s.sheet_w, s.sheet_h):
            s.sheet_name = "Custom"; self.sheet_combo.setCurrentText("Custom")
        s.orientation = self.orient.currentText(); s.margin = self.margin.value(); s.gutter = self.gutter.value(); s.layout = self.layout_mode.currentText()
        s.allow_rotate = self.allow_rot.isChecked(); s.bleed = self.bleed.value(); s.bleed_mode = self.bleed_mode.currentText()
        s.duplex = self.duplex.currentText(); s.flip = self.flip.currentText(); s.page_order = self.order.currentText(); s.reverse_backs = self.rev.isChecked()
        s.back_orientation = self.back_or.currentText(); s.mirror_back_art = self.mirror_art.isChecked()
        s.cut_mode = self.cut_mode.currentData() or "silhouette"; s.pc_margin_x = self.pc_x.value(); s.pc_margin_y = self.pc_y.value(); s.pc_mark_len = self.pc_len.value(); s.cut_offset_x = self.cut_dx.value(); s.cut_offset_y = self.cut_dy.value(); s.studio_marks_in_print = self.pc_marks.isChecked(); s.blank_cards = self.blank.isChecked(); s.cut_lines = self.cut_lines.isChecked(); s.crop_marks = self.crop.isChecked()
        s.guillotine_guides = self.guil.isChecked(); s.auto_mark_length = self.auto_len.isChecked(); s.sheet_ids = self.sheet_ids.isChecked()
        s.actual_size_reminder = self.reminder.isChecked(); s.exclude_reg_from_lamination = self.excl_lam.isChecked()
        s.job_name = self.job_name.text() or "Job"
        try: s.dpi = int(float(self.dpi.currentText()))
        except ValueError: pass
        s.plotter_id = self.plotter.currentData() or s.plotter_id; s.material_id = self.material.currentData() or s.material_id
        s.printer_id = self.printer.currentData() or s.printer_id
        self.mw.project.touch(); self.schedule(); self.changed.emit()

    # ------------------------------------------------------------------ selection / history
    def set_selection(self, ids, label):
        self.only_ids = set(ids) if ids is not None else None; self.only_label = label
        self.src_label.setText(label if ids is not None else "All enabled cards"); self.schedule()

    def clear_selection(self): self._drop_source(); self.set_selection(None, "")

    def print_deck(self):
        if self.source: return self.source[1]
        return combined_deck(self.project, self.mw.current_deck(), self.only_ids)

    def choose_cards(self):
        start = self.only_ids if self.only_ids is not None else set()
        dlg = CardPickerDialog(self.project, start, self)
        if dlg.exec() != QDialog.Accepted: return
        ids = dlg.selected()
        if ids: self.set_selection(ids, f"{len(ids)} chosen card(s)")
        else: self.clear_selection()

    def show_history(self):
        dlg = HistoryDialog(self.mw, self)
        dlg.exec()

    # ------------------------------------------------------------------ compute / preview
    def schedule(self): self.timer.start()

    def recompute(self):
        deck = self.print_deck()
        try:
            self.instances, self.layout_res = job.plan_job(self.project, deck, self.s, self.only_ids)
            self.preview.msg = "" if self.instances else "Nothing to print."
        except Exception as e:
            self.layout_res = None; self.instances = []; self.preview.msg = f"Layout error: {e}"
            self.info.setText(f"<b>Layout error</b><br>{e}"); self.preview.set_data(None, self.s, None, None); self.pre_list.clear(); return
        if not self.instances:
            self.preview.set_data(None, self.s, None, None); self.info.setText("Nothing to print."); self.pre_list.clear(); self.instr.setPlainText(""); return
        self.preview.sheet = min(self.preview.sheet, self.layout_res.total_sheets - 1)
        self._update_info()
        self._render_preview()

    def _update_info(self):
        L = self.layout_res; s = self.s
        sheet_area = L.sheet_w * L.sheet_h
        unused = 100 * (1 - L.utilization)
        mat = self.project.data.materials.get(s.material_id)
        cost = L.total_sheets * (mat.cost_per_sheet if mat else 0)
        has_back = any(p.inst.back is not None for sh in L.sheets for p in sh.placements)
        self.info.setText(
            f"<b>{len(self.instances)}</b> cards on <b>{L.total_sheets}</b> sheet(s) of {L.sheet_w:g} x {L.sheet_h:g} mm ({L.orientation})<br>"
            f"Cards per sheet: <b>{L.cards_per_sheet}</b> &nbsp; Paper used by cards: {100 * L.utilization:.0f}% &nbsp; unused: {unused:.0f}%<br>"
            f"Cut-sheets: {L.total_sheets} &nbsp; est. cost: {cost:.2f} {s.price_currency}<br>"
            f"Duplex mirror axis: <b>{mirror_axis(L.sheet_w, L.sheet_h, s.flip)}</b> ({'back included' if has_back else 'single-sided'})<br>"
            + (f"Registration marks: {len(L.marks)} &nbsp; arm length {L.mark_length:g} mm" if s.cut_mode != "studio_pc" else "Registration marks: printed by Silhouette Studio")
            + self._studio_info(L, s))
        self.pre_list.clear()
        for lvl, code, msg in job.preflight(self.project, self.print_deck(), L, s, self.only_ids):
            if self.source and code == "mixed-backs": continue          # every rulebook page has its own back by design
            it = QListWidgetItem(("⛔ " if lvl == "error" else "⚠ " if lvl == "warning" else "ℹ ") + msg); it.setToolTip(msg); self.pre_list.addItem(it)
        if not self.pre_list.count(): self.pre_list.addItem("✔ No problems found.")
        self.instr.setPlainText(job.printing_instructions(self.project, self.print_deck(), L, s, self.instances))
        self.sheet_label.setText(f"Sheet {self.preview.sheet + 1}/{L.total_sheets}")

    def _studio_info(self, L, s):
        if s.cut_mode != "studio_pc": return ""
        from ..silhouette import usable_area
        uw, uh, gut = usable_area(L, s)
        i0 = L.sheets[0].placements[0].inst if L.sheets and L.sheets[0].placements else None
        card = f"{i0.w:g} x {i0.h:g} mm" if i0 else "-"
        return (f"<br><b>Silhouette Print &amp; Cut</b> (Studio prints the marks)<br>Paper {L.sheet_w:g} x {L.sheet_h:g} mm &nbsp; card {card} &nbsp; "
                f"<b>max {L.cards_per_sheet} per sheet</b><br>Card spacing {gut:g} mm &nbsp; bleed {max(0, s.bleed):g} mm<br>"
                f"Reserved: {s.pc_margin_y:g} mm top/bottom bands + {s.pc_margin_x + s.pc_mark_len:g} x {s.pc_margin_y + s.pc_mark_len:g} mm corners &nbsp; usable width {uw:g} x height {uh:g} mm")

    def export_silhouette(self):
        if not self._check_ready(): return
        if self.s.cut_mode != "studio_pc":
            if QMessageBox.question(self, "Silhouette Print & Cut", "The cut mode is not 'Silhouette Print & Cut (Studio marks)'.\n"
                                    "Switch to it now (reserves the registration area, sets 1 mm bleed if none is set)?") != QMessageBox.Yes: return
            self.cut_mode.setCurrentIndex(self.cut_mode.findData("studio_pc")); self._mode_chosen(); self.recompute()
            if self.layout_res is None: return
        dlg = QDialog(self); dlg.setWindowTitle("Silhouette package"); fl = QFormLayout(dlg)
        dpi = QComboBox(); dpi.addItems(["300", "600"]); dpi.setEditable(True); dpi.setCurrentText("300" if self.s.dpi < 450 else "600")
        sides = QComboBox(); sides.addItems(["Fronts and backs", "Fronts only"])
        _d = self.print_deck(); _pj = self.project
        _real_back = bool(getattr(_d, "global_back", "") or getattr(_d, "group_backs", None) or any(getattr(c, "back_mode", "") == "design" for c in getattr(_d, "cards", [])))
        sides.setCurrentIndex(0 if _real_back else 1)      # no designed backs in the project -> fronts only by default
        fl.addRow("Artwork resolution (dpi)", dpi); fl.addRow("Sheets", sides)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject); fl.addRow(bb)
        if dlg.exec() != QDialog.Accepted: return
        try: d = int(float(dpi.currentText()))
        except ValueError: d = 300
        ok, sheets = self._sheet_choice()
        if not ok: return
        folder = QFileDialog.getExistingDirectory(self, "Folder for the Silhouette package")
        if not folder: return
        from ..silhouette import export_silhouette_package
        deck = self.print_deck(); proj = self.project; L = self.layout_res; s = self.s
        sd = ("F", "B") if sides.currentIndex() == 0 else ("F",)
        def work(progress, cancel):
            return export_silhouette_package(proj, deck, L, s, folder, d, sd, lambda i, n, m: progress(i / max(n, 1), m), cancel, sheets)
        def done(res, err):
            if err == "cancelled": return
            if err: QMessageBox.critical(self, "Export failed", err); return
            QMessageBox.information(self, "Silhouette package", f"{len(res)} files written to\n{folder}\n\nRead silhouette_import_guide.txt for the exact sizes and positions.")
        run_with_progress(self, "Exporting Silhouette package", work, done)

    def _render_preview(self):
        L = self.layout_res
        if not L: return
        if self.exctx is None or self.exctx.project is not self.project:
            self.exctx = ExportContext(self.project, self.print_deck(), self.s, dpi=60)
        self.exctx.deck = self.print_deck(); self.exctx.s = self.s; self.exctx._under.clear(); self.exctx._cards.clear()
        si = self.preview.sheet; cal = self.s.calibration
        try:
            f = render_sheet_image(self.project, self.print_deck(), L, self.s, si, "F", 70, None, self.exctx)
            has_back = any(p.inst.back is not None for p in L.sheets[si].placements)
            b = render_sheet_image(self.project, self.print_deck(), L, self.s, si, "B", 70, None, self.exctx) if has_back else None
            fin = None
            if self.cb_fin.isChecked():
                m = render_sheet_finish(self.project, self.print_deck(), L, self.s, si, "F", 70, self.fin_expand.value())
                import numpy as np
                rgba = np.zeros(m.shape + (4,), np.uint8); rgba[..., 0] = 255; rgba[..., 1] = 200; rgba[..., 3] = (m > 0) * 150
                fin = np_to_qimage(rgba)
            if self.preview.view == "All sheets":
                every = []
                for i, sheet in enumerate(L.sheets):
                    names = ";  ".join(pl.inst.name for pl in sheet.placements)
                    sides = [render_sheet_image(self.project, self.print_deck(), L, self.s, i, side, 45, None, self.exctx) for side in ("F", "B")
                             if side == "F" or any(pl.inst.back is not None for pl in sheet.placements)]
                    every.append((names, sides[0], sides[1] if len(sides) > 1 else None))
                self.preview.all_sheets = every
            self.preview.set_data(L, self.s, f, b, fin)
        except Exception as e:
            self.preview.msg = f"Preview error: {e}"; self.preview.set_data(None, self.s, None, None)
        self.sheet_label.setText(f"Sheet {si + 1}/{L.total_sheets}")

    def _nav(self, d):
        if not self.layout_res: return
        self.preview.sheet = (self.preview.sheet + d) % self.layout_res.total_sheets; self._render_preview()

    def _view_changed(self, t):
        self.preview.view = t; self.preview.update()
        if t == "Flip": self.preview.start_flip()
        if t == "All sheets": self._render_preview()

    def _card_moved(self, key, dx, dy):
        self.preview.manual_offsets[key] = (dx, dy); self.s.manual_offsets = {k: list(v) for k, v in self.preview.manual_offsets.items()}
        self.mw.project.touch(); self.schedule()

    def _reset_offsets(self):
        self.preview.manual_offsets = {}; self.s.manual_offsets = {}; self.schedule()

    # ------------------------------------------------------------------ exports
    def _check_ready(self):
        if not self.instances or not self.layout_res:
            QMessageBox.information(self, "Export", "Nothing to print."); return False
        errs = [m for l, c, m in job.preflight(self.project, self.print_deck(), self.layout_res, self.s, self.only_ids) if l == "error"]
        if errs:
            QMessageBox.critical(self, "Export blocked", "Fix these problems first:\n\n" + "\n".join(errs[:8])); return False
        return True

    def export_package(self):
        if not self._check_ready(): return
        base = QFileDialog.getExistingDirectory(self, "Choose a folder for the job")
        if not base: return
        dlg = JobOptionsDialog(self, self.s);
        if dlg.exec() != QDialog.Accepted: return
        o = dlg.options(); o.finishing_expand_mm = self.fin_expand.value(); o.png_dpi = self.s.dpi
        name = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in self.s.job_name).strip() or "job"
        folder = os.path.join(base, name)
        if os.path.exists(folder) and os.listdir(folder):
            if QMessageBox.question(self, "Folder exists", f"'{folder}' already contains files. Overwrite files of the same name?") != QMessageBox.Yes: return
        deck = self.print_deck(); proj = self.project; ids = self.only_ids

        def work(progress, cancel):
            return job.export_job(proj, deck, folder, proj.settings, o, ids, None, progress, cancel)

        def done(res, err):
            if err == "cancelled": QMessageBox.information(self, "Export", "Export cancelled."); return
            if err: QMessageBox.critical(self, "Export failed", err); return
            self.mw.statusBar().showMessage(f"Job exported to {folder}", 8000)
            self.mw.project_modified(); QMessageBox.information(self, "Export complete", f"{len(res['files'])} files written to\n{folder}")
        run_with_progress(self, "Exporting job", work, done)

    def _sheet_choice(self):
        """(ok, sheets): sheets = None for all, else sorted 0-based indices from the 'Sheets to print' field."""
        from ..duplex import parse_sheet_selection
        try:
            return True, parse_sheet_selection(self.sheet_sel.text(), self.layout_res.total_sheets if self.layout_res else 10**6)
        except ValueError as e:
            QMessageBox.warning(self, "Sheets to print", str(e)); return False, None

    def print_job(self, kind="duplex"):
        """Open the system print dialog and send the job to the chosen printer (Epson etc.)."""
        if not self._check_ready(): return
        ok, sheets = self._sheet_choice()
        if not ok: return
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPageSize
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        from PySide6.QtWidgets import QApplication, QProgressDialog
        from ..printexport import Cancelled, print_to_printer
        L = self.layout_res; s = self.s
        pr = QPrinter(QPrinter.HighResolution)
        from PySide6.QtCore import QSizeF
        pr.setPageSize(QPageSize(QSizeF(L.sheet_w, L.sheet_h), QPageSize.Millimeter))
        dlg = QPrintDialog(pr, self); dlg.setWindowTitle(f"Print {kind} - {s.job_name}")
        if kind == "duplex":
            dlg.setOption(QPrintDialog.PrintToFile, False)
        if dlg.exec() != QPrintDialog.Accepted: return
        prog = QProgressDialog("Sending to printer…", "Cancel", 0, 100, self); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(0)
        def pg(i, n, m):
            prog.setValue(int(100 * i / max(n, 1))); prog.setLabelText("Printing " + m); QApplication.processEvents()
        try:
            n, warn = print_to_printer(self.project, self.print_deck(), L, s, pr, kind, pg, prog.wasCanceled, s.calibration.front, s.calibration.back, sheets)
        except Cancelled:
            prog.close(); self.mw.statusBar().showMessage("Printing cancelled", 6000); return
        except Exception as e:
            prog.close(); QMessageBox.critical(self, "Printing failed", str(e)); return
        prog.close()
        self.mw.statusBar().showMessage(f"Sent {n} page(s) to {pr.printerName() or 'the printer'}", 8000)
        if kind == "duplex" and s.duplex != "none":
            QMessageBox.information(self, "Duplex printing", "If your printer does not print both sides automatically, print fronts and backs separately "
                                    "(Print fronts only / Print backs only) and flip the stack as shown in the manual duplex instructions.")

    def export_one(self, kind):
        if not self._check_ready(): return
        ok, sheets = self._sheet_choice()
        if not ok: return
        p, _ = QFileDialog.getSaveFileName(self, f"Export {kind} PDF", f"{kind.capitalize()}.pdf", "PDF (*.pdf)")
        if not p: return
        from ..printexport import export_pdf
        deck = self.print_deck(); proj = self.project; L = self.layout_res; s = self.s
        def work(progress, cancel):
            return export_pdf(proj, deck, L, s, p, kind, lambda i, n, m: progress(i / max(n, 1), m), cancel, s.calibration.front, s.calibration.back, sheets)
        def done(res, err):
            if err == "cancelled": return
            if err: QMessageBox.critical(self, "Export failed", err); return
            self.mw.statusBar().showMessage(f"{kind} PDF written: {res[0]} page(s) -> {p}", 8000)
        run_with_progress(self, f"Exporting {kind} PDF", work, done)

    def export_cut(self):
        if not self._check_ready(): return
        f = QFileDialog.getExistingDirectory(self, "Folder for cutting files")
        if not f: return
        from ..cutexport import write_cut_files
        fs = write_cut_files(self.layout_res, f, self.project, ("svg", "dxf"), self.s.contour_simplify, self.s.cut_mode == "silhouette", prefix="cut_cards_only", cards_only=True)
        n = len(fs)
        if QMessageBox.question(self, "Cut files", f"{n} card-outline file(s) written (cut_cards_only_*): only the cards, ready to cut.\n\n"
                                "Also write the reference version with registration marks and sheet outline (cut_sheet_*)?\nThose extra lines must be deleted in Silhouette Studio before cutting.") == QMessageBox.Yes:
            n += len(write_cut_files(self.layout_res, f, self.project, ("svg", "dxf"), self.s.contour_simplify, self.s.cut_mode == "silhouette"))
            QMessageBox.information(self, "Cut files", f"{n} file(s) written.")

    def export_finish(self):
        if not self._check_ready(): return
        f = QFileDialog.getExistingDirectory(self, "Folder for finishing masks")
        if not f: return
        from ..finishing import save_mask_png, save_mask_pdf, save_mask_svg
        n = 0
        for si in range(self.layout_res.total_sheets):
            for side in ("F", "B"):
                m = render_sheet_finish(self.project, self.print_deck(), self.layout_res, self.s, si, side, 300, self.fin_expand.value())
                if not m.any(): continue
                base = os.path.join(f, f"finish_sheet_{si + 1:03d}_{'front' if side == 'F' else 'back'}")
                save_mask_png(m, base + ".png", 300); save_mask_pdf(m, base + ".pdf", 300, self.layout_res.sheet_w, self.layout_res.sheet_h)
                save_mask_svg(m, base + ".svg", 300, self.layout_res.sheet_w, self.layout_res.sheet_h); n += 1
        QMessageBox.information(self, "Finishing masks", f"{n} mask set(s) written (PNG, PDF, SVG)." if n else "No finishing layers found on the selected cards.")

    def export_align(self):
        if not self.layout_res: return
        f = QFileDialog.getExistingDirectory(self, "Folder for the alignment test")
        pl = self.project.data.plotters.get(self.s.plotter_id)
        if f and pl is not None:
            job.export_alignment_test(self.layout_res, self.s, pl, f)
            QMessageBox.information(self, "Alignment test", "Print alignment_test.pdf at 100%, then import alignment_test.dxf in Silhouette Studio and run a test cut.")


class JobOptionsDialog(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent); self.setWindowTitle("Job package contents")
        v = QVBoxLayout(self); self.boxes = {}
        for key, label, on in (("fronts_pdf", "Fronts.pdf", True), ("backs_pdf", "Backs.pdf", True), ("duplex_pdf", "Duplex.pdf (interleaved / ordered)", True),
                               ("card_images", "Individual card images (PNG)", False), ("sheet_previews", "Sheet preview images", True),
                               ("cut_svg", "Cutting files: SVG", True), ("cut_dxf", "Cutting files: DXF (free Silhouette Studio compatible)", True),
                               ("finishing_masks", "Finishing masks (PNG/PDF/SVG) + lamination exclusion guide", True),
                               ("alignment_test", "Plotter alignment test sheet", False), ("instructions", "Printing instructions", True),
                               ("manifest", "Job manifest (JSON)", True), ("snapshot", "Record in print history", True)):
            cb = QCheckBox(label); cb.setChecked(on); v.addWidget(cb); self.boxes[key] = cb
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); v.addWidget(bb)

    def options(self):
        o = job.JobOptions()
        for k, cb in self.boxes.items(): setattr(o, k, cb.isChecked())
        return o


class CardPickerDialog(QDialog):
    """Tick cards from any deck (a whole deck can be ticked at once)."""

    def __init__(self, project, ids, parent=None):
        super().__init__(parent); self.setWindowTitle("Choose cards to print"); self.resize(460, 620)
        v = QVBoxLayout(self)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search name, number, group or role…"); v.addWidget(self.search)
        self.tree = QTreeWidget(); self.tree.setHeaderHidden(True); v.addWidget(self.tree, 1)
        for d in project.data.decks:
            top = QTreeWidgetItem(self.tree, [f"{d.name}  ({len(d.cards)})"])
            top.setFlags(top.flags() | Qt.ItemIsUserCheckable | Qt.ItemIsAutoTristate); top.setCheckState(0, Qt.Unchecked)
            for c in d.cards:
                label = "  ".join(x for x in (c.number, c.name, c.group or c.role) if x) + ("" if c.enabled else "  (disabled)")
                it = QTreeWidgetItem(top, [label]); it.setData(0, Qt.UserRole, c.id)
                if c.enabled: it.setFlags(it.flags() | Qt.ItemIsUserCheckable); it.setCheckState(0, Qt.Checked if c.id in ids else Qt.Unchecked)
                else: it.setFlags(it.flags() & ~(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable))     # no check box: ticking the deck skips it
        self.count = QLabel(); v.addWidget(self.count)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); v.addWidget(bb)
        none = bb.addButton("Untick all", QDialogButtonBox.ResetRole); none.clicked.connect(self.untick_all)
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        self.search.textChanged.connect(self._filter); self.tree.itemChanged.connect(lambda *_: self._count()); self._count()

    def _cards(self):
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for k in range(top.childCount()): yield top.child(k)

    def selected(self):
        return [it.data(0, Qt.UserRole) for it in self._cards() if it.checkState(0) == Qt.Checked]

    def untick_all(self):
        for it in self._cards(): it.setCheckState(0, Qt.Unchecked)

    def _count(self):
        self.count.setText(f"{len(self.selected())} card(s) ticked")

    def _filter(self, text):
        t = text.strip().lower()
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i); hit = False
            for k in range(top.childCount()):
                it = top.child(k); show = t in it.text(0).lower(); it.setHidden(not show); hit = hit or show
            top.setHidden(bool(t) and not hit)
            if t: top.setExpanded(True)


class HistoryDialog(QDialog):
    def __init__(self, mw, studio):
        super().__init__(mw); self.mw, self.studio = mw, studio; self.setWindowTitle("Print history"); self.resize(720, 460)
        v = QVBoxLayout(self); sp = QSplitter(Qt.Horizontal); v.addWidget(sp, 1)
        self.jobs = QListWidget(); sp.addWidget(self.jobs)
        for j in reversed(mw.project.data.print_history):
            it = QListWidgetItem(f"{j.when.replace('T', ' ')}  {j.name}  ({j.total_cards} cards, {j.sheets} sheets)"); it.setData(Qt.UserRole, j.id); self.jobs.addItem(it)
        self.detail = QPlainTextEdit(); self.detail.setReadOnly(True); sp.addWidget(self.detail)
        row = QHBoxLayout(); v.addLayout(row)
        b1 = QPushButton("Print only cards changed since this job"); b2 = QPushButton("Close"); row.addWidget(b1); row.addStretch(); row.addWidget(b2)
        b1.clicked.connect(self._reprint); b2.clicked.connect(self.accept); self.jobs.currentItemChanged.connect(self._show)

    def _job(self):
        it = self.jobs.currentItem(); return history.find_job(self.mw.project, it.data(Qt.UserRole)) if it else None

    def _show(self, *_):
        j = self._job()
        if not j: return
        deck = self.mw.current_deck(); lines = [f"{j.name}   {j.when}", f"{j.total_cards} cards, {j.sheets} sheets\n"]
        changed = history.changed_card_ids(self.mw.project, deck, j)
        by_id = {c.id: c for c in deck.cards}
        for jc in j.cards:
            c = by_id.get(jc.card_id)
            flag = "" if c is None else ("  *CHANGED*" if jc.card_id in changed else "")
            lines.append(f"{jc.quantity:3d} x {jc.name} v{jc.version}{flag}")
            if c is not None and jc.card_id in changed:
                for d in history.compare_card_to_job(self.mw.project, deck, c, j, jc.variant_id)[:6]: lines.append("        - " + d)
        new = [c.name for c in deck.cards if c.id in changed and not any(jc.card_id == c.id for jc in j.cards)]
        if new: lines.append("\nNew since this job: " + ", ".join(new))
        self.detail.setPlainText("\n".join(lines))

    def _reprint(self):
        j = self._job()
        if not j: return
        ids = history.changed_card_ids(self.mw.project, self.mw.current_deck(), j)
        if not ids: QMessageBox.information(self, "Reprint", "No cards have changed since this job."); return
        self.studio.set_selection(ids, f"{len(ids)} card(s) changed since '{j.name}'"); self.accept()
