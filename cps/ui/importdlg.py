"""Import deck data (CSV / JSON): choose the file, map the columns, preview, create decks and cards."""
from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from .. import importer as I
from ..model import SIZE_PRESETS


class ImportDeckDialog(QDialog):
    def __init__(self, mw, path=None):
        super().__init__(mw)
        self.mw = mw; self.cols = []; self.rows = []; self.combos = {}; self.report = None
        self.setWindowTitle("Import deck data (CSV / JSON)"); self.resize(1100, 720)
        v = QVBoxLayout(self)
        top = QHBoxLayout(); v.addLayout(top)
        self.path = QLineEdit(); self.path.setReadOnly(True); top.addWidget(self.path, 1)
        b = QPushButton("Choose file…"); b.clicked.connect(self.choose); top.addWidget(b)
        self.info = QLabel("Every column is mapped to a card field, kept as a custom field (usable in text layers as custom:<column>) or skipped.")
        self.info.setWordWrap(True); v.addWidget(self.info)
        self.table = QTableWidget(); v.addWidget(self.table, 1)
        f = QFormLayout(); v.addLayout(f)
        self.size = QComboBox(); self.size.addItems(list(SIZE_PRESETS)); self.size.setCurrentText("Standard TCG"); f.addRow("Card size", self.size)
        self.sep = QCheckBox("Create one deck per value of the 'deck' column"); self.sep.setChecked(True); f.addRow(self.sep)
        self.gen = QCheckBox("Generate a card layout from the data (cards without artwork) - editable afterwards in the Designer"); self.gen.setChecked(True); f.addRow(self.gen)
        self.backs = QCheckBox("Generate one back per deck (identical within a deck, different between decks)"); self.backs.setChecked(True); f.addRow(self.backs)
        self.group_by = QComboBox(); f.addRow("Group cards by column", self.group_by)
        ar = QHBoxLayout(); self.art = QLineEdit(); self.art.setPlaceholderText("optional: folder with artwork; the 'image' column is matched to file names")
        ab = QPushButton("Browse…"); ab.clicked.connect(self.choose_art); ar.addWidget(self.art, 1); ar.addWidget(ab); f.addRow("Artwork folder", ar)
        self.replace = QCheckBox("Replace the cards already in the target deck(s) (cannot be undone - save first)"); f.addRow(self.replace)
        self.summary = QPlainTextEdit(); self.summary.setReadOnly(True); self.summary.setMaximumHeight(110); v.addWidget(self.summary)
        bb = QDialogButtonBox(QDialogButtonBox.Cancel); self.ok = bb.addButton("Import", QDialogButtonBox.AcceptRole)
        self.ok.clicked.connect(self.do_import); bb.rejected.connect(self.reject); v.addWidget(bb)
        self.ok.setEnabled(False)
        if path: self.load(path)

    def choose(self):
        p, _ = QFileDialog.getOpenFileName(self, "Deck data", "", "Deck data (*.csv *.tsv *.txt *.json)")
        if p: self.load(p)

    def choose_art(self):
        d = QFileDialog.getExistingDirectory(self, "Artwork folder")
        if d: self.art.setText(d)

    def load(self, path):
        try: self.cols, self.rows = I.read_table(path)
        except Exception as e: QMessageBox.critical(self, "Import", f"Could not read the file:\n{e}"); return
        if not self.rows: QMessageBox.information(self, "Import", "The file has no data rows."); return
        self.path.setText(path)
        guess = I.guess_mapping(self.cols)
        n = min(len(self.rows), 8)
        self.table.clear(); self.table.setColumnCount(len(self.cols)); self.table.setRowCount(n + 1)
        self.table.setHorizontalHeaderLabels(self.cols); self.combos = {}
        for j, c in enumerate(self.cols):
            cb = QComboBox(); cb.addItems(I.FIELDS); cb.setCurrentText(guess[c]); cb.currentTextChanged.connect(self.update_summary)
            self.table.setCellWidget(0, j, cb); self.combos[c] = cb
            for i in range(n):
                it = QTableWidgetItem(self.rows[i].get(c, "")); it.setFlags(it.flags() & ~Qt.ItemIsEditable); self.table.setItem(i + 1, j, it)
        self.table.setVerticalHeaderLabels(["maps to"] + [str(i + 1) for i in range(n)])
        self.table.resizeColumnsToContents()
        for j in range(len(self.cols)): self.table.setColumnWidth(j, min(max(self.table.columnWidth(j), 120), 260))
        self.group_by.clear(); self.group_by.addItem("(mapped group)", ""); [self.group_by.addItem(c, c) for c in self.cols]
        self.ok.setEnabled(True); self.update_summary()

    def mapping(self): return {c: cb.currentText() for c, cb in self.combos.items()}

    def update_summary(self, *_):
        m = self.mapping()
        if "name" not in m.values() and "number" not in m.values():
            self.summary.setPlainText("Map one column to 'name' (or 'number') - cards need a name."); self.ok.setEnabled(False); return
        self.ok.setEnabled(True)
        dcol = next((c for c, f in m.items() if f == "deck"), None)
        qcol = next((c for c, f in m.items() if f == "quantity"), None)
        decks = {}
        for r in self.rows:
            k = r.get(dcol, "") if (dcol and self.sep.isChecked()) else "(current deck)"
            try: q = int(float(r.get(qcol, "1") or 1)) if qcol else 1
            except ValueError: q = 1
            a = decks.setdefault(k or "(no deck)", [0, 0]); a[0] += 1; a[1] += q
        custom = [c for c, f in m.items() if f == "(custom field)"]
        self.summary.setPlainText(f"{len(self.rows)} rows -> " + ", ".join(f"{k}: {a[0]} cards / {a[1]} copies" for k, a in decks.items())
                                  + (f"\nCustom fields: {', '.join(custom)}" if custom else ""))

    def do_import(self):
        if self.replace.isChecked() and QMessageBox.question(self, "Replace cards", "Existing cards in the target deck(s) will be removed first.\nContinue?") != QMessageBox.Yes:
            return
        opt = I.ImportOptions(mapping=self.mapping(), separate_decks=self.sep.isChecked(), generate_designs=self.gen.isChecked(), generate_backs=self.backs.isChecked(),
                              art_folder=self.art.text(), size=self.size.currentText(), group_by=self.group_by.currentData() or "", replace_deck_cards=self.replace.isChecked())
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try: self.report = I.import_rows(self.mw.project, self.rows, opt)
        except Exception as e:
            QApplication.restoreOverrideCursor(); QMessageBox.critical(self, "Import failed", str(e)); return
        QApplication.restoreOverrideCursor()
        self.accept()
