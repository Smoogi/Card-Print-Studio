"""Material & Printer Profiles workspace: generic dataclass editor for materials, printers, plotters, calibrations."""
from __future__ import annotations

import dataclasses
import typing

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from .. import editing as E
from ..model import (CalibrationProfile, FrontBackCalibration, MaterialProfile, PlotterProfile, PrinterProfile, clone, new_id)
from .common import dspin, ispin

CHOICES = {
    "finish": ["matte", "satin", "glossy"], "coating": ["single", "double"], "duplex": ["manual", "auto"],
    "registration": ["four_L", "three_L", "none"],
}
HIDDEN = {"id"}
LABELS = {"weight_gsm": "Weight (g/m²)", "thickness_mm": "Thickness (mm)", "lamination_thickness_mm": "Lamination thickness per side (mm)",
          "drying_time_s": "Drying time (s)", "verified": "Verified on real hardware", "mark_inset": "Mark inset from edge (mm)",
          "mark_length": "Mark arm length (mm)", "mark_thickness": "Mark line thickness (mm)", "mark_clearance": "Keep-out around marks (mm)",
          "min_mark_length": "Minimum arm length (mm)", "auto_duplex_max_gsm": "Auto-duplex max weight (g/m², 0 = unknown)"}


class RecordEditor(QWidget):
    """Auto-generated form for a flat dataclass."""

    def __init__(self, on_change):
        super().__init__()
        self.on_change = on_change; self.obj = None; self.w = {}; self._loading = False
        self.form = QFormLayout(self)

    def set_object(self, obj):
        while self.form.rowCount(): self.form.removeRow(0)
        self.w = {}; self.obj = obj
        if obj is None: return
        hints = typing.get_type_hints(type(obj))
        for f in dataclasses.fields(obj):
            if f.name in HIDDEN: continue
            v = getattr(obj, f.name); t = hints[f.name]; label = LABELS.get(f.name, f.name.replace("_", " ").capitalize())
            if f.name in CHOICES:
                w = QComboBox(); w.addItems(CHOICES[f.name]); w.setCurrentText(str(v)); w.currentTextChanged.connect(lambda *_: self._edit())
            elif t is bool:
                w = QCheckBox(); w.setChecked(bool(v)); w.toggled.connect(lambda *_: self._edit())
            elif t is int:
                w = ispin(-100000, 100000); w.setValue(int(v)); w.valueChanged.connect(lambda *_: self._edit())
            elif t is float:
                w = dspin(-100000, 100000, 0.1, 3); w.setValue(float(v)); w.valueChanged.connect(lambda *_: self._edit())
            elif t is str and f.name in ("notes", "note", "manual_duplex_notes", "recommended_driver", "opacity_notes"):
                w = QPlainTextEdit(); w.setPlainText(v); w.setFixedHeight(70); w.textChanged.connect(self._edit)
            elif t is str:
                w = QLineEdit(v); w.editingFinished.connect(self._edit)
            elif typing.get_origin(t) is list:
                w = QLineEdit(", ".join(str(x) for x in v)); w.editingFinished.connect(self._edit)
            else:
                continue
            self.w[f.name] = (w, t); self.form.addRow(label, w)

    def _edit(self, *_):
        if self.obj is None: return
        for name, (w, t) in self.w.items():
            if isinstance(w, QComboBox): v = w.currentText()
            elif isinstance(w, QCheckBox): v = w.isChecked()
            elif hasattr(w, "value"): v = w.value()
            elif isinstance(w, QPlainTextEdit): v = w.toPlainText()
            elif typing.get_origin(t) is list: v = [s.strip() for s in w.text().split(",") if s.strip()]
            else: v = w.text()
            setattr(self.obj, name, v)
        self.on_change()


class ProfilesWorkspace(QWidget):
    changed = None

    KINDS = (("Materials", "materials", MaterialProfile), ("Printers", "printers", PrinterProfile), ("Plotters / cutters", "plotters", PlotterProfile),
             ("Calibrations", "calibrations", FrontBackCalibration))

    def __init__(self, mw):
        super().__init__()
        self.mw = mw
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0)
        info = QLabel("  Starter profiles are <b>unverified</b>: they come from documentation and community specifications, not from tests on your hardware. "
                      "After a successful real print/cut, tick <i>Verified</i> and adjust the values.")
        info.setWordWrap(True); v.addWidget(info)
        self.tabs = QTabWidget(); v.addWidget(self.tabs, 1)
        self.parts = {}
        for title, key, cls in self.KINDS: self._make_tab(title, key, cls)
        row = QHBoxLayout(); v.addLayout(row)
        b = QPushButton("Export all profiles…"); b.clicked.connect(self.export_all); row.addWidget(b)
        b = QPushButton("Import profiles…"); b.clicked.connect(self.import_all); row.addWidget(b)
        b = QPushButton("Restore missing starter profiles"); b.clicked.connect(self.restore_starters); row.addWidget(b); row.addStretch()

    def store(self, key): return getattr(self.mw.project.data, key)

    def _make_tab(self, title, key, cls):
        w = QSplitter(Qt.Horizontal); self.tabs.addTab(w, title)
        left = QWidget(); lv = QVBoxLayout(left); lst = QListWidget(); lv.addWidget(lst)
        row = QHBoxLayout(); lv.addLayout(row)
        for label, fn in (("New", lambda _=False, k=key: self.new(k)), ("Duplicate", lambda _=False, k=key: self.dup(k)), ("Delete", lambda _=False, k=key: self.delete(k))):
            b = QPushButton(label); b.clicked.connect(fn); row.addWidget(b)
        w.addWidget(left)
        sc = QScrollArea(); sc.setWidgetResizable(True)
        if key == "calibrations":
            holder = QWidget(); hv = QVBoxLayout(holder)
            name = QLineEdit(); hv.addWidget(QLabel("Name")); hv.addWidget(name)
            fe = RecordEditor(self._modified); be = RecordEditor(self._modified); hv.addWidget(QLabel("<b>Front correction</b>")); hv.addWidget(fe)
            hv.addWidget(QLabel("<b>Back correction</b>")); hv.addWidget(be)
            use = QPushButton("Use this calibration in the current print settings"); use.clicked.connect(self.use_calibration); hv.addWidget(use); hv.addStretch()
            sc.setWidget(holder); self.parts[key] = (lst, None, name, fe, be)
            name.editingFinished.connect(self._rename_cal)
        else:
            ed = RecordEditor(self._modified); sc.setWidget(ed); self.parts[key] = (lst, ed, None, None, None)
            if key == "materials":
                pass
        w.addWidget(sc); w.setSizes([240, 600])
        lst.currentItemChanged.connect(lambda cur, prev, k=key: self._select(k))

    def refresh(self):
        for title, key, cls in self.KINDS:
            lst = self.parts[key][0]; cur = lst.currentItem().data(Qt.UserRole) if lst.currentItem() else None
            lst.blockSignals(True); lst.clear()
            for k, o in self.store(key).items():
                label = (getattr(o, "name", None) or "Calibration " + k[-4:]) if key != "calibrations" else getattr(o, "_name", None) or self._cal_name(k, o)
                ver = "" if key == "calibrations" else ("  ✔" if getattr(o, "verified", False) else "  (unverified)")
                it = QListWidgetItem(label + ver); it.setData(Qt.UserRole, k); lst.addItem(it)
                if k == cur: lst.setCurrentItem(it)
            lst.blockSignals(False)
            if lst.currentItem() is None and lst.count(): lst.setCurrentRow(0)
            self._select(key)

    def _cal_name(self, k, o):
        return self.mw.project.data.__dict__.get("_calnames", {}).get(k) or (o.front.name if o.front.name not in ("Front", "") else "Calibration " + k[-4:])

    def _select(self, key):
        lst, ed, name, fe, be = self.parts[key]; it = lst.currentItem()
        o = self.store(key).get(it.data(Qt.UserRole)) if it else None
        if key == "calibrations":
            fe.set_object(o.front if o else None); be.set_object(o.back if o else None); name.setText(o.front.name if o else "")
        else: ed.set_object(o)

    def _modified(self):
        self.mw.project.touch(); self.mw.project_modified()

    def _rename_cal(self):
        lst, ed, name, fe, be = self.parts["calibrations"]; it = lst.currentItem()
        if it:
            o = self.store("calibrations")[it.data(Qt.UserRole)]; o.front.name = name.text() or "Calibration"; self._modified(); self.refresh()

    def new(self, key):
        cls = {k: c for _, k, c in self.KINDS}[key]; o = cls()
        if key == "calibrations": o.front.name = "New calibration"
        else: o.name = "New profile"
        self.store(key)[getattr(o, "id", None) or new_id("cal_")] = o; self._modified(); self.refresh()

    def dup(self, key):
        lst = self.parts[key][0]; it = lst.currentItem()
        if not it: return
        o = clone(self.store(key)[it.data(Qt.UserRole)]); nid = new_id(key[0] + "_")
        if hasattr(o, "id"): o.id = nid
        if key == "calibrations": o.front.name += " copy"
        else: o.name += " copy"; o.verified = False
        self.store(key)[nid] = o; self._modified(); self.refresh()

    def delete(self, key):
        lst = self.parts[key][0]; it = lst.currentItem()
        if not it: return
        k = it.data(Qt.UserRole)
        if QMessageBox.question(self, "Delete", "Delete this profile?") != QMessageBox.Yes: return
        self.store(key).pop(k, None); s = self.mw.project.data.print_settings
        for attr, kk in (("material_id", "materials"), ("printer_id", "printers"), ("plotter_id", "plotters")):
            if kk == key and getattr(s, attr) == k: setattr(s, attr, "")
        self._modified(); self.refresh()

    def use_calibration(self):
        lst = self.parts["calibrations"][0]; it = lst.currentItem()
        if it:
            self.mw.project.data.print_settings.calibration = clone(self.store("calibrations")[it.data(Qt.UserRole)]); self._modified()
            QMessageBox.information(self, "Calibration", "Applied to the print settings.")

    def export_all(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export profiles", "profiles.json", "JSON (*.json)")
        if p: E.export_profiles(self.mw.project, p)

    def import_all(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import profiles", "", "JSON (*.json)")
        if not p: return
        ow = QMessageBox.question(self, "Import", "Overwrite profiles that already exist with the same id?\n(No = keep existing, add only new ones.)") == QMessageBox.Yes
        try: n = E.import_profiles(self.mw.project, p, ow)
        except Exception as e: QMessageBox.critical(self, "Import failed", str(e)); return
        self._modified(); self.refresh(); QMessageBox.information(self, "Import", f"{n} profile(s) imported.")

    def restore_starters(self):
        from .. import profiles
        d = self.mw.project.data; n = 0
        for store, src in ((d.materials, profiles.starter_materials()), (d.printers, profiles.starter_printers()), (d.plotters, profiles.starter_plotters())):
            for k, v in src.items():
                if k not in store: store[k] = v; n += 1
        self._modified(); self.refresh(); QMessageBox.information(self, "Profiles", f"{n} starter profile(s) restored.")
