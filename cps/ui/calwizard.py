"""Printer calibration wizard: print the sheet, measure by hand or scan, average runs, apply."""
from __future__ import annotations

import os

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget, QMessageBox,
                               QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from .. import calibration as C
from ..duplex import mirror_axis
from ..model import CalibrationProfile, clone
from .common import dspin, ispin


class CalibrationWizard(QDialog):
    def __init__(self, mw):
        super().__init__(mw)
        self.mw = mw; self.s = mw.project.data.print_settings
        self.setWindowTitle("Printer calibration"); self.resize(720, 640)
        self.W, self.H = self.s.sheet_w, self.s.sheet_h
        self.axis = mirror_axis(self.W, self.H, self.s.flip)
        self.runs: list[CalibrationProfile] = []
        self.front_scan = None; self.back_scan = None
        v = QVBoxLayout(self)
        intro = QLabel("Calibration corrects the position of the <b>back</b> print relative to the front (and optionally both relative to the page). "
                       "It is applied to printing only, never to cut geometry. Results are estimates: repeat the run at least 3 times with the same paper and settings.")
        intro.setWordWrap(True); v.addWidget(intro)
        self.tabs = QTabWidget(); v.addWidget(self.tabs, 1)
        self._tab_print(); self._tab_manual(); self._tab_scan(); self._tab_result()
        row = QHBoxLayout(); v.addLayout(row)
        row.addStretch(); b = QPushButton("Close"); b.clicked.connect(self.accept); row.addWidget(b)

    # ---------------------------------------------------------------- 1. print
    def _tab_print(self):
        w = QWidget(); v = QVBoxLayout(w); self.tabs.addTab(w, "1  Print sheet")
        t = QPlainTextEdit(); t.setReadOnly(True)
        t.setPlainText(
            "1. Export the calibration PDF (page 1 = front, page 2 = back, both for your sheet size).\n"
            "2. Print it with exactly the settings you will use for cards: same paper, same driver quality, scale 100% / Actual size, no 'fit to page'.\n"
            f"3. Print page 1 on one side, then reload the sheet for the back as the job instructions describe (flip about the {'long' if self.s.flip == 'long' else 'short'} edge) and print page 2.\n"
            "   For manual duplex use the same reload method you will use for real jobs.\n"
            "4. Let the ink dry fully.\n"
            "5. Measure by hand (tab 2): hold both sides against a bright window and measure the offset between front and back dots with a ruler/calipers,\n"
            "   or scan both sides (tab 3) at 300-600 dpi, cropped exactly to the paper, flat-bed scanner lid closed.\n"
            "6. Repeat 3+ times; the Result tab averages the runs and separates systematic from random error.\n\n"
            "Dot sizes (6 / 4.5 mm for the top corners) tell the software the orientation, so a scan may be rotated or mirrored.")
        v.addWidget(t, 1)
        b = QPushButton("Export calibration PDF…"); b.clicked.connect(self.export_pdf); v.addWidget(b)

    def export_pdf(self):
        p, _ = QFileDialog.getSaveFileName(self, "Calibration PDF", f"calibration_{self.s.sheet_name}.pdf", "PDF (*.pdf)")
        if not p: return
        try: C.export_calibration_pdf(p, self.W, self.H); QMessageBox.information(self, "Calibration", f"Written:\n{p}")
        except Exception as e: QMessageBox.critical(self, "Calibration", str(e))

    # ---------------------------------------------------------------- 2. manual
    def _tab_manual(self):
        w = QWidget(); v = QVBoxLayout(w); self.tabs.addTab(w, "2  Manual measurement")
        v.addWidget(QLabel("Look at the BACK print through the paper from the FRONT. Enter where the back dots sit relative to the front dots."))
        f = QFormLayout(); v.addLayout(f)
        self.m_dx, self.m_dy = dspin(-10, 10, 0.05, 2, " mm"), dspin(-10, 10, 0.05, 2, " mm"); self.m_rot = dspin(-5, 5, 0.01, 3, "°")
        self.m_nx, self.m_mx = dspin(10, 1000, 0.1, 2, " mm"), dspin(10, 1000, 0.1, 2, " mm"); self.m_ny, self.m_my = dspin(10, 1000, 0.1, 2, " mm"), dspin(10, 1000, 0.1, 2, " mm")
        self.m_nx.setValue(self.W - 50); self.m_mx.setValue(self.W - 50); self.m_ny.setValue(self.H - 50); self.m_my.setValue(self.H - 50)
        f.addRow("Back offset right (+) / left (-)", self.m_dx); f.addRow("Back offset down (+) / up (-)", self.m_dy)
        f.addRow("Back rotation (clockwise +)", self.m_rot)
        f.addRow("Horizontal dot span: nominal", self.m_nx); f.addRow("Horizontal dot span: measured on back", self.m_mx)
        f.addRow("Vertical dot span: nominal", self.m_ny); f.addRow("Vertical dot span: measured on back", self.m_my)
        self.m_out = QLabel(); self.m_out.setWordWrap(True); v.addWidget(self.m_out)
        b = QPushButton("Add as calibration run"); b.clicked.connect(self.add_manual); v.addWidget(b); v.addStretch()

    def add_manual(self):
        sx = C.scale_from_measurement(self.m_nx.value(), self.m_mx.value()); sy = C.scale_from_measurement(self.m_ny.value(), self.m_my.value())
        p = C.manual_correction(self.W, self.H, self.axis, self.m_dx.value(), self.m_dy.value(), self.m_rot.value(), sx, sy, "Manual run")
        self.runs.append(p); self.m_out.setText(f"Correction: dx {p.dx:+.3f} mm, dy {p.dy:+.3f} mm, rot {p.rotation:+.3f}°, scale {p.sx:.5f}/{p.sy:.5f}"); self._refresh()

    # ---------------------------------------------------------------- 3. scan
    def _tab_scan(self):
        w = QWidget(); v = QVBoxLayout(w); self.tabs.addTab(w, "3  Scanner")
        v.addWidget(QLabel("Scan the printed FRONT and BACK pages (cropped to the paper, no auto-enhancement, same dpi). Any 90° rotation or mirroring is detected."))
        f = QFormLayout(); v.addLayout(f)
        self.sc_dpi = ispin(100, 1200); self.sc_dpi.setValue(300); f.addRow("Scan resolution (dpi)", self.sc_dpi)
        r1 = QHBoxLayout(); self.sc_f = QLabel("(none)"); b1 = QPushButton("Load front scan…"); b1.clicked.connect(lambda: self._load("F")); r1.addWidget(b1); r1.addWidget(self.sc_f, 1); v.addLayout(r1)
        r2 = QHBoxLayout(); self.sc_b = QLabel("(none)"); b2 = QPushButton("Load back scan…"); b2.clicked.connect(lambda: self._load("B")); r2.addWidget(b2); r2.addWidget(self.sc_b, 1); v.addLayout(r2)
        self.sc_norm = QComboBox(); self.sc_norm.addItems(["Remove common scanner scale error (recommended)", "Keep absolute scale"]); v.addWidget(self.sc_norm)
        self.sc_out = QPlainTextEdit(); self.sc_out.setReadOnly(True); v.addWidget(self.sc_out, 1)
        b = QPushButton("Analyse and add as run"); b.clicked.connect(self.analyse); v.addWidget(b)

    def _load(self, side):
        p, _ = QFileDialog.getOpenFileName(self, "Scan image", "", "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp)")
        if not p: return
        from PIL import Image
        try:
            im = Image.open(p); im.load()
        except Exception as e: QMessageBox.critical(self, "Scan", str(e)); return
        arr = np.array(im.convert("L"))
        if side == "F": self.front_scan = arr; self.sc_f.setText(f"{os.path.basename(p)}  {arr.shape[1]}×{arr.shape[0]}px")
        else: self.back_scan = arr; self.sc_b.setText(f"{os.path.basename(p)}  {arr.shape[1]}×{arr.shape[0]}px")

    def analyse(self):
        if self.front_scan is None or self.back_scan is None: QMessageBox.information(self, "Scan", "Load both scans first."); return
        try:
            dpi = self.sc_dpi.value()
            f = C.analyze_scan(self.front_scan, dpi, self.W, self.H, "F"); b = C.analyze_scan(self.back_scan, dpi, self.W, self.H, "B")
            est = C.estimate_duplex(f, b, self.axis, self.sc_norm.currentIndex() == 0)
        except C.CalibrationError as e: self.sc_out.setPlainText(f"Analysis failed:\n{e}"); return
        except Exception as e: self.sc_out.setPlainText(f"Analysis failed: {e}"); return
        p = est.correction; p.name = "Scanner run"; self.runs.append(p)
        self.sc_out.setPlainText(
            f"Front: {f.matched}/{f.expected} targets, RMS {f.rms_mm:.3f} mm, confidence {f.confidence:.2f}, turns {f.quarter_turns}, mirrored {f.mirrored}\n"
            f"Back:  {b.matched}/{b.expected} targets, RMS {b.rms_mm:.3f} mm, confidence {b.confidence:.2f}, turns {b.quarter_turns}, mirrored {b.mirrored}\n\n"
            f"Estimated back correction: dx {p.dx:+.3f} mm, dy {p.dy:+.3f} mm, rotation {p.rotation:+.3f}°, scale {p.sx:.5f}/{p.sy:.5f}\n"
            f"Residual after correction (RMS): {est.rms_mm:.3f} mm   confidence {est.confidence:.2f}\n\n" + "\n".join("• " + n for n in est.notes))
        self._refresh()

    # ---------------------------------------------------------------- 4. result
    def _tab_result(self):
        w = QWidget(); v = QVBoxLayout(w); self.tabs.addTab(w, "4  Result and apply")
        self.rlist = QListWidget(); v.addWidget(self.rlist, 1)
        row = QHBoxLayout(); v.addLayout(row)
        b = QPushButton("Remove selected run"); b.clicked.connect(self.remove_run); row.addWidget(b)
        b = QPushButton("Clear runs"); b.clicked.connect(lambda: (self.runs.clear(), self._refresh())); row.addWidget(b); row.addStretch()
        self.r_out = QPlainTextEdit(); self.r_out.setReadOnly(True); v.addWidget(self.r_out, 1)
        row2 = QHBoxLayout(); v.addLayout(row2)
        b = QPushButton("Apply averaged correction to BACK pages"); b.clicked.connect(self.apply); row2.addWidget(b)
        b = QPushButton("Reset calibration (identity)"); b.clicked.connect(self.reset); row2.addWidget(b)
        self.cur = QLabel(); v.addWidget(self.cur); self._refresh()

    def remove_run(self):
        i = self.rlist.currentRow()
        if i >= 0: self.runs.pop(i); self._refresh()

    def _refresh(self):
        self.rlist.clear()
        for i, p in enumerate(self.runs):
            self.rlist.addItem(f"Run {i + 1}: dx {p.dx:+.3f}  dy {p.dy:+.3f}  rot {p.rotation:+.3f}°  sx {p.sx:.5f}  sy {p.sy:.5f}")
        if self.runs:
            sm = C.summarize_repeats(self.runs, self.W, self.H); m = sm.mean
            self.r_out.setPlainText(f"{sm.n} run(s)\nAveraged: dx {m.dx:+.3f} mm, dy {m.dy:+.3f} mm, rot {m.rotation:+.3f}°, sx {m.sx:.5f}, sy {m.sy:.5f}\n"
                                    f"Spread between runs (std): dx {sm.std_dx:.3f} mm, dy {sm.std_dy:.3f} mm, rot {sm.std_rot:.3f}°\n"
                                    f"Systematic offset removed: {sm.systematic_mm:.3f} mm   Random feed variation: {sm.random_mm:.3f} mm\n"
                                    f"Expected remaining misalignment (~95%): {sm.remaining_error_mm:.2f} mm\n\n{sm.verdict}")
        else: self.r_out.setPlainText("No runs yet.")
        c = self.s.calibration.back
        self.cur.setText(f"Currently applied to back: dx {c.dx:+.3f} mm, dy {c.dy:+.3f} mm, rot {c.rotation:+.3f}°, scale {c.sx:.5f}/{c.sy:.5f}  ({c.samples} runs)")

    def apply(self):
        if not self.runs: return
        sm = C.summarize_repeats(self.runs, self.W, self.H)
        m = sm.mean; m.name = "Back correction"; m.stddev_mm = sm.random_mm
        self.s.calibration.back = m
        self.mw.project.touch(); self.mw.project_modified(); self._refresh()
        QMessageBox.information(self, "Calibration", "Applied to back pages of this project. Print the alignment test from Print & Cut Studio to verify.")

    def reset(self):
        self.s.calibration.back = CalibrationProfile(name="Back"); self.s.calibration.front = CalibrationProfile(name="Front")
        self.mw.project.touch(); self.mw.project_modified(); self._refresh()
