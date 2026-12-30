"""Inserts workspace: design a card-box insert (trays + dividers for sleeved stacks), preview the flat pattern, export cut files."""
from __future__ import annotations

import os

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from .. import insertgen as G
from ..deck import card_total_quantity
from .common import dspin, ispin, Section, compact


class PatternView(QWidget):
    """Draws one sheet 1:1 scaled to fit: cut (red), folds (blue dashed), glue guides (grey)."""

    def __init__(self):
        super().__init__(); self.sheet = None; self.spec = None; self.setMinimumSize(260, 320)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def show_sheet(self, sheet, spec): self.sheet, self.spec = sheet, spec; self.update()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing, True)
        dark = self.palette().window().color().lightness() < 128
        p.fillRect(self.rect(), QColor("#2b2b2b" if dark else "#e8e8e8"))
        if not self.sheet: return
        sh = self.sheet
        k = min((self.width() - 20) / sh.w, (self.height() - 20) / sh.h)
        ox, oy = (self.width() - sh.w * k) / 2, (self.height() - sh.h * k) / 2
        p.fillRect(QRectF(ox, oy, sh.w * k, sh.h * k), QColor("#ffffff"))
        P = lambda q: QPointF(ox + q[0] * k, oy + q[1] * k)
        for it in sh.items:                                              # light fill of each part
            path = QPainterPath()
            for poly in it.part.cut:
                pts = [P(it.tf(q)) for q in poly]; path.moveTo(pts[0]); [path.lineTo(q) for q in pts[1:]]; path.closeSubpath()
            p.fillPath(path, QColor("#fff3e0"))
        for name, segs in G.layers_of(sh, self.spec, True).items():
            col, w, st = {"CUT": ("#d00000", 1.4, Qt.SolidLine), "PERF": ("#d00000", 1.4, Qt.SolidLine), "SCORE": ("#0030d0", 1.2, Qt.DashLine), "GUIDE": ("#999999", 1.0, Qt.DotLine)}[name]
            pen = QPen(QColor(col), w); pen.setStyle(st); p.setPen(pen)
            for a, b in segs: p.drawLine(P(a), P(b))
        f = QFont(); f.setPointSizeF(8); p.setFont(f); p.setPen(QColor("#555555"))
        if not any(it.part.name in ("Tray", "Base", "Lid") for it in sh.items):
            p.setPen(QColor("#c00000"))
            p.drawText(QRectF(ox + 10, oy + sh.h * k * 0.55, sh.w * k - 20, 80), Qt.AlignCenter | Qt.TextWordWrap, "A main piece does not fit this sheet and is left out. See the report below.")
            p.setPen(QColor("#555555"))
        for it in sh.items:
            c = P(it.tf((it.part.w / 2, it.part.h / 2)))
            p.drawText(QRectF(c.x() - 80, c.y() - 8, 160, 16), Qt.AlignCenter, it.part.label)


class InsertWorkspace(QWidget):
    def __init__(self, mw):
        super().__init__(); self.mw = mw; self.des = None; self._busy = False
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(150); self.timer.timeout.connect(self.rebuild)
        h = QHBoxLayout(self); h.setContentsMargins(0, 0, 0, 0); sp = QSplitter(); h.addWidget(sp)
        left = QWidget(); lv = QVBoxLayout(left)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setWidget(left); sc.setMinimumWidth(270); sc.setMaximumWidth(460); sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sp.addWidget(sc)
        mr = QHBoxLayout(); mr.addWidget(QLabel("Design:")); self.mode = QComboBox(); self.mode.addItem("Card tray insert", "tray"); self.mode.addItem("Lidded box", "box")
        mr.addWidget(self.mode, 1); lv.addLayout(mr)
        self.tray_w = QWidget(); tl = QVBoxLayout(self.tray_w); tl.setContentsMargins(0, 0, 0, 0); self._form(tl)
        self.box_w = QWidget(); bl = QVBoxLayout(self.box_w); bl.setContentsMargins(0, 0, 0, 0); self._box_form(bl)
        lv.addWidget(self.tray_w); lv.addWidget(self.box_w); lv.addStretch(1); self.box_w.setVisible(False)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.tray_adv = self._advanced(tl, (self.name, self.sw, self.sh_, self.slack, self.paper, self.drop, self.notch, self.notch_ends, self.pw, self.ph, self.margin))
        self.box_adv = self._advanced(bl, (self.bname, self.around, self.top_room, self.lid_play, self.bpaper, self.bpw, self.bph, self.bmargin))
        compact(left)
        right = QWidget(); rv = QVBoxLayout(right)
        top = QHBoxLayout(); rv.addLayout(top)
        top.addWidget(QLabel("Sheet:")); self.sheet_combo = QComboBox(); self.sheet_combo.currentIndexChanged.connect(self._show); top.addWidget(self.sheet_combo); top.addStretch(1)
        self.size_lbl = QLabel(); top.addWidget(self.size_lbl)
        self.view = PatternView(); rv.addWidget(self.view, 1)
        self.report = QPlainTextEdit(); self.report.setReadOnly(True); self.report.setMaximumHeight(190); rv.addWidget(self.report)
        bt = QHBoxLayout(); rv.addLayout(bt)
        for t, fn in (("Cut files…", self.export_cut), ("PDF…", self.export_pdf), ("Instructions…", self.export_text)):
            b = QPushButton(t); b.clicked.connect(fn); bt.addWidget(b)
        sp.addWidget(right); sp.setStretchFactor(1, 1)

    # ------------------------------------------------------------------ form
    def _form(self, lv):
        g = QGroupBox("Cards"); f = QFormLayout(g); lv.addWidget(g)
        self.name = QLineEdit(); f.addRow("Insert name", self.name)
        self.sleeve = QComboBox(); self.sleeve.addItems(list(G.SLEEVE_PRESETS)); f.addRow("Sleeves", self.sleeve)
        self.sw = dspin(20, 300, 0.5, 1, " mm"); self.sh_ = dspin(20, 300, 0.5, 1, " mm")
        f.addRow("Sleeve width (outside)", self.sw); f.addRow("Sleeve height (outside)", self.sh_)
        self.cardmm = dspin(0.1, 2, 0.05, 2, " mm"); f.addRow("Thickness per sleeved card", self.cardmm)
        self.cardmm.setToolTip("A 0.5 mm estimate is typical for a 100 micron sleeve + 300 micron card. Measure a stack of 20 and divide.")
        self.slack = dspin(0.5, 6, 0.25, 2, " mm"); f.addRow("Free space per side", self.slack)
        g2 = QGroupBox("Stacks"); v2 = QVBoxLayout(g2); lv.addWidget(g2)
        self.rows = []
        for i in range(4):
            r = QHBoxLayout(); e = QLineEdit(); e.setPlaceholderText(f"Stack {i + 1} name (empty = not used)" if i > 1 else f"Stack {i + 1} name"); c = ispin(0, 400); c.setSuffix(" cards")
            r.addWidget(e, 1); r.addWidget(c); v2.addLayout(r); self.rows.append((e, c))
        self.use_decks = QPushButton("Use my decks"); self.use_decks.clicked.connect(self.from_decks); v2.addWidget(self.use_decks)
        g3 = QGroupBox("Box and paper"); f3 = QFormLayout(g3); lv.addWidget(g3)
        self.height = dspin(15, 120, 0.5, 1, " mm"); self.maxh = dspin(15, 200, 0.5, 1, " mm"); self.paper = dspin(0.1, 2, 0.05, 2, " mm")
        f3.addRow("Wall height", self.height); f3.addRow("Maximum insert height", self.maxh); f3.addRow("Paper thickness (250 g ≈ 0.30)", self.paper)
        self.drop = dspin(0, 20, 0.5, 1, " mm"); f3.addRow("Dividers lower than walls by", self.drop)
        self.notch = dspin(0, 40, 1, 1, " mm"); f3.addRow("Finger scoop radius (0 = none)", self.notch)
        self.notch_ends = QComboBox(); self.notch_ends.addItem("Both long walls", "both"); self.notch_ends.addItem("One long wall", "one"); self.notch_ends.addItem("None", "none"); f3.addRow("Finger scoops in", self.notch_ends)
        self.fold = QComboBox(); self.fold.addItem("Score lines (scoring tool)", "score"); self.fold.addItem("Perforated (blade)", "perforate"); f3.addRow("Fold lines", self.fold)
        g4 = QGroupBox("Cutting sheet"); f4 = QFormLayout(g4); lv.addWidget(g4)
        self.sheet = QComboBox(); self.sheet.addItems(list(G.SHEET_PRESETS)); f4.addRow("Paper size", self.sheet)
        self.pw = dspin(50, 2000, 1, 1, " mm"); self.ph = dspin(50, 2000, 1, 1, " mm"); f4.addRow("Width", self.pw); f4.addRow("Height", self.ph)
        self.margin = dspin(0, 40, 0.5, 1, " mm"); f4.addRow("Unused margin", self.margin)
        lv.addStretch(1)
        for w in (self.name, *[e for e, _ in self.rows]): w.textChanged.connect(self._edited)
        for w in (self.sw, self.sh_, self.cardmm, self.slack, self.height, self.maxh, self.paper, self.drop, self.notch, self.pw, self.ph, self.margin, *[c for _, c in self.rows]):
            w.valueChanged.connect(self._edited)
        for w in (self.notch_ends, self.fold): w.currentIndexChanged.connect(self._edited)
        self.sleeve.currentIndexChanged.connect(self._sleeve_changed); self.sheet.currentIndexChanged.connect(self._sheet_changed)

    def _advanced(self, lv, widgets):
        """Move the rarely changed rows out of the groups into one collapsed section."""
        body = QWidget(); adv = QFormLayout(body); adv.setContentsMargins(6, 2, 6, 4)
        root = lv.parentWidget()
        for w in widgets:
            f = next(f for f in root.findChildren(QFormLayout) if f.indexOf(w) >= 0)
            row = f.takeRow(w)
            adv.addRow(row.labelItem.widget(), w)
        sec = Section("Advanced", body, open_=False)
        lv.insertWidget(lv.count() - 1 if lv.itemAt(lv.count() - 1).spacerItem() else lv.count(), sec)
        return sec

    def _box_form(self, lv):
        g = QGroupBox("Contents (outside size)"); f = QFormLayout(g); lv.addWidget(g)
        self.bw = dspin(20, 400, 0.5, 1, " mm"); self.bl = dspin(20, 400, 0.5, 1, " mm"); self.bh = dspin(5, 200, 0.5, 1, " mm")
        f.addRow("Width", self.bw); f.addRow("Length", self.bl); f.addRow("Height", self.bh)
        self.fit_tray = QPushButton("Fit to my tray"); self.fit_tray.clicked.connect(self.fit_to_tray); f.addRow(self.fit_tray)
        g2 = QGroupBox("Box"); f2 = QFormLayout(g2); lv.addWidget(g2)
        self.bname = QLineEdit(); f2.addRow("Name", self.bname)
        self.around = dspin(0, 6, 0.1, 2, " mm"); self.top_room = dspin(0, 20, 0.5, 1, " mm"); self.lid_d = dspin(6, 100, 0.5, 1, " mm"); self.lid_play = dspin(0.1, 3, 0.1, 2, " mm")
        f2.addRow("Free space around contents", self.around); f2.addRow("Free space above contents", self.top_room); f2.addRow("Lid skirt depth", self.lid_d); f2.addRow("Lid play per side", self.lid_play)
        self.bpaper = dspin(0.1, 2, 0.05, 2, " mm"); f2.addRow("Paper thickness (250 g ≈ 0.30)", self.bpaper)
        self.bfold = QComboBox(); self.bfold.addItem("Score lines (scoring tool)", "score"); self.bfold.addItem("Perforated (blade)", "perforate"); f2.addRow("Fold lines", self.bfold)
        g3 = QGroupBox("Cutting sheet"); f3 = QFormLayout(g3); lv.addWidget(g3)
        self.bsheet = QComboBox(); self.bsheet.addItems(list(G.SHEET_PRESETS)); f3.addRow("Paper size", self.bsheet)
        self.bpw = dspin(50, 2000, 1, 1, " mm"); self.bph = dspin(50, 2000, 1, 1, " mm"); f3.addRow("Width", self.bpw); f3.addRow("Height", self.bph)
        self.bmargin = dspin(0, 40, 0.5, 1, " mm"); f3.addRow("Unused margin", self.bmargin)
        self.bname.textChanged.connect(self._edited)
        for w in (self.bw, self.bl, self.bh, self.around, self.top_room, self.lid_d, self.lid_play, self.bpaper, self.bpw, self.bph, self.bmargin): w.valueChanged.connect(self._edited)
        self.bfold.currentIndexChanged.connect(self._edited); self.bsheet.currentIndexChanged.connect(self._bsheet_changed)

    def _bsheet_changed(self):
        if self._busy: return
        n = self.bsheet.currentText()
        if n == "Custom": self.box_adv.btn.setChecked(True)
        if n != "Custom":
            self._busy = True; self.bpw.setValue(G.SHEET_PRESETS[n][0]); self.bph.setValue(G.SHEET_PRESETS[n][1]); self._busy = False
        self._edited()

    def box_spec(self) -> G.BoxSpec:
        return G.BoxSpec(name=self.bname.text().strip() or "Lidded box", content_w=self.bw.value(), content_l=self.bl.value(), content_h=self.bh.value(), around=self.around.value(),
                         lid_depth=self.lid_d.value(), lid_play=self.lid_play.value(), top_room=self.top_room.value(), paper_t=self.bpaper.value(), fold_style=self.bfold.currentData(),
                         sheet_name=self.bsheet.currentText(), sheet_w=self.bpw.value(), sheet_h=self.bph.value(), sheet_margin=self.bmargin.value())

    def load_box(self, b: G.BoxSpec):
        self._busy = True
        self.bname.setText(b.name); self.bw.setValue(b.content_w); self.bl.setValue(b.content_l); self.bh.setValue(b.content_h); self.around.setValue(b.around)
        self.lid_d.setValue(b.lid_depth); self.lid_play.setValue(b.lid_play); self.top_room.setValue(b.top_room); self.bpaper.setValue(b.paper_t)
        self.bfold.setCurrentIndex(max(0, self.bfold.findData(b.fold_style))); self.bsheet.setCurrentText(b.sheet_name); self.bpw.setValue(b.sheet_w); self.bph.setValue(b.sheet_h); self.bmargin.setValue(b.sheet_margin)
        self._busy = False

    def fit_to_tray(self):
        try: dm = G.design(self.spec()).dims
        except Exception: return
        self._busy = True
        self.bw.setValue(round(dm["outer"][0], 1)); self.bl.setValue(round(dm["outer"][1], 1)); self.bh.setValue(round(dm["height"], 1)); self._busy = False
        self._edited()

    def _mode_changed(self):
        box = self.mode.currentData() == "box"
        self.tray_w.setVisible(not box); self.box_w.setVisible(box)
        if self._busy: return
        self.rebuild(save=False)

    def _sleeve_changed(self):
        if self._busy: return
        n = self.sleeve.currentText()
        if n == "Custom": self.tray_adv.btn.setChecked(True)
        if n != "Custom":
            self._busy = True; self.sw.setValue(G.SLEEVE_PRESETS[n][0]); self.sh_.setValue(G.SLEEVE_PRESETS[n][1]); self._busy = False
        self._edited()

    def _sheet_changed(self):
        if self._busy: return
        n = self.sheet.currentText()
        if n == "Custom": self.tray_adv.btn.setChecked(True)
        if n != "Custom":
            self._busy = True; self.pw.setValue(G.SHEET_PRESETS[n][0]); self.ph.setValue(G.SHEET_PRESETS[n][1]); self._busy = False
        self._edited()

    # ------------------------------------------------------------------ spec <-> widgets
    def spec(self) -> G.InsertSpec:
        labels, counts = [], []
        for i, (e, c) in enumerate(self.rows):
            if i < 2 or e.text().strip() or c.value():
                labels.append(e.text().strip()); counts.append(c.value())
        return G.InsertSpec(name=self.name.text().strip() or "Card insert", sleeve_name=self.sleeve.currentText(), sleeve_w=self.sw.value(), sleeve_h=self.sh_.value(),
                            slack=self.slack.value(), labels=labels, counts=counts, card_mm=self.cardmm.value(), paper_t=self.paper.value(), height=self.height.value(),
                            max_height=self.maxh.value(), divider_drop=self.drop.value(), notch_r=self.notch.value(), notch_ends=self.notch_ends.currentData(),
                            fold_style=self.fold.currentData(), sheet_name=self.sheet.currentText(), sheet_w=self.pw.value(), sheet_h=self.ph.value(), sheet_margin=self.margin.value())

    def load_spec(self, s: G.InsertSpec):
        self._busy = True
        self.name.setText(s.name); self.sleeve.setCurrentText(s.sleeve_name); self.sw.setValue(s.sleeve_w); self.sh_.setValue(s.sleeve_h); self.slack.setValue(s.slack)
        self.cardmm.setValue(s.card_mm); self.height.setValue(s.height); self.maxh.setValue(s.max_height); self.paper.setValue(s.paper_t); self.drop.setValue(s.divider_drop)
        self.notch.setValue(s.notch_r); self.notch_ends.setCurrentIndex(max(0, self.notch_ends.findData(s.notch_ends))); self.fold.setCurrentIndex(max(0, self.fold.findData(s.fold_style)))
        self.sheet.setCurrentText(s.sheet_name); self.pw.setValue(s.sheet_w); self.ph.setValue(s.sheet_h); self.margin.setValue(s.sheet_margin)
        for i, (e, c) in enumerate(self.rows):
            e.setText(s.labels[i] if i < len(s.labels) else ""); c.setValue(s.counts[i] if i < len(s.counts) else 0)
        self._busy = False

    def from_decks(self):
        decks = self.mw.project.data.decks
        # every card in the deck goes in the box, whether or not it is ticked for printing; the two biggest decks are the stacks
        picks = [(d.name, sum(card_total_quantity(c) for c in d.cards)) for d in decks]
        biggest = sorted(range(len(picks)), key=lambda i: -picks[i][1])[:2]
        picks = [picks[i] for i in sorted(biggest) if picks[i][1] > 0]
        self._busy = True
        for i, (e, c) in enumerate(self.rows):
            e.setText(picks[i][0] if i < len(picks) else ""); c.setValue(picks[i][1] if i < len(picks) else 0)
        self._busy = False; self._edited()

    # ------------------------------------------------------------------ project
    def refresh(self):
        data = self.mw.project.data.inserts
        self.load_spec(G.InsertSpec.from_dict(data[0]) if data else G.InsertSpec())
        if not data: self.from_decks_if_empty()
        bd = self.mw.project.data.insert_box
        if bd: self.load_box(G.BoxSpec.from_dict(bd))
        else:
            self.load_box(G.BoxSpec()); self.fit_to_tray_quiet()
        self.rebuild(save=False)

    def fit_to_tray_quiet(self):
        try: dm = G.design(self.spec()).dims
        except Exception: return
        self._busy = True; self.bw.setValue(round(dm["outer"][0], 1)); self.bl.setValue(round(dm["outer"][1], 1)); self.bh.setValue(round(dm["height"], 1)); self._busy = False

    def from_decks_if_empty(self):
        if self.mw.project.data.decks and any(d.cards for d in self.mw.project.data.decks): self.from_decks()

    def _edited(self, *_):
        if self._busy: return
        self.timer.start()

    def rebuild(self, save=True):
        try:
            if self.mode.currentData() == "box": spec = self.box_spec(); self.des = G.box_design(spec)
            else: spec = self.spec(); self.des = G.design(spec)
        except Exception as e:                                           # never crash the UI on odd values
            self.report.setPlainText(f"Cannot build this design: {e}"); self.des = None; return
        if save:
            d = self.mw.project.data
            if isinstance(spec, G.BoxSpec):
                if d.insert_box != spec.to_dict(): d.insert_box = spec.to_dict(); self.mw.project.touch(); self.mw._title()
            elif d.inserts[:1] != [spec.to_dict()]:
                d.inserts = [spec.to_dict()]; self.mw.project.touch(); self.mw._title()
        cur = self.sheet_combo.currentIndex()
        self.sheet_combo.blockSignals(True); self.sheet_combo.clear()
        for i in range(len(self.des.sheets)): self.sheet_combo.addItem(f"Sheet {i + 1} of {len(self.des.sheets)}")
        self.sheet_combo.setCurrentIndex(min(max(cur, 0), max(0, len(self.des.sheets) - 1))); self.sheet_combo.blockSignals(False)
        self._show(); self.report.setPlainText(self._report())

    def _show(self, *_):
        if not self.des or not self.des.sheets: self.view.show_sheet(None, None); return
        i = max(0, self.sheet_combo.currentIndex()); self.view.show_sheet(self.des.sheets[i], self.des.spec)
        dm = self.des.dims
        self.size_lbl.setText(f"Box {dm['outer'][0]:.1f} x {dm['outer'][1]:.1f} x {dm['height']:.1f} mm" if isinstance(self.des.spec, G.BoxSpec) else f"Tray {dm['outer'][0]:.1f} x {dm['outer'][1]:.1f} x {dm['height']:.1f} mm")

    def _report(self):
        d, dm = self.des, self.des.dims
        if isinstance(d.spec, G.BoxSpec):
            L = [f"Closed box: {dm['outer'][0]:.1f} x {dm['outer'][1]:.1f} mm, {dm['height']:.1f} mm high. Base inside {dm['inner'][0]:.1f} x {dm['inner'][1]:.1f} mm, base walls {dm['base_h']:.1f} mm, lid skirt {dm['lid_h']:g} mm (overlap {dm['lid_overlap']:.1f} mm).",
                 f"Flat patterns: base {dm['net'][0]:.0f} x {dm['net'][1]:.0f} mm, lid {dm['lid_net'][0]:.0f} x {dm['lid_net'][1]:.0f} mm, on {dm['sheets']} sheet(s).", ""]
            return "\n".join(L + [{"error": "PROBLEM: ", "warning": "Check: ", "info": "Note: "}[lv] + tx for lv, tx in d.warnings])
        L = [f"Outside size: {dm['outer'][0]:.1f} x {dm['outer'][1]:.1f} mm, {dm['height']:.1f} mm high (limit {d.spec.max_height:g}).",
             f"Each stack space: {dm['inner'][0]:.1f} x {dm['inner'][1]:.1f} mm. Flat pattern {dm['net'][0]:.0f} x {dm['net'][1]:.0f} mm on {dm['sheets']} sheet(s).", ""]
        L += [f"{lab}: {c} cards = {h:.1f} mm of {dm['wall'] - d.spec.paper_t:.1f} mm" for lab, c, h in dm["stacks"]]
        L += [f"(up to {dm['max_cards_each']} cards per stack would still leave 3 mm of wall)", ""]
        L += [{"error": "PROBLEM: ", "warning": "Check: ", "info": "Note: "}[lv] + tx for lv, tx in d.warnings]
        return "\n".join(L)

    # ------------------------------------------------------------------ export
    def _ready(self):
        self.rebuild(save=False)
        if not self.des or not self.des.sheets: QMessageBox.warning(self, "Inserts", "There is nothing to export yet."); return False
        errs = [t for lv, t in self.des.warnings if lv == "error"]
        if errs and QMessageBox.question(self, "Inserts", "This design has problems:\n\n" + "\n".join("• " + e for e in errs) + "\n\nExport anyway?") != QMessageBox.Yes: return False
        return True

    def _folder(self):
        return QFileDialog.getExistingDirectory(self, "Choose a folder for the insert files")

    def export_cut(self):
        if not self._ready(): return
        f = self._folder()
        if not f: return
        out = G.export_files(self.des, f); self.mw.statusBar().showMessage(f"Wrote {len(out)} files to {f}", 8000)
        QMessageBox.information(self, "Inserts", f"Wrote {len(out)} files to:\n{f}\n\nOpen the .dxf in Silhouette Studio (DXF import: As-is). The text file lists the cutting and gluing steps.")

    def export_pdf(self):
        if not self._ready(): return
        p, _ = QFileDialog.getSaveFileName(self, "Export PDF", f"{self.des.spec.name}.pdf", "PDF (*.pdf)")
        if p: G.export_pdf(self.des, p); self.mw.statusBar().showMessage(f"Saved {p}", 8000)

    def export_text(self):
        if not self._ready(): return
        p, _ = QFileDialog.getSaveFileName(self, "Save instructions", f"{self.des.spec.name} instructions.txt", "Text (*.txt)")
        if p: open(p, "w", encoding="utf-8").write(G.instructions_text(self.des))
