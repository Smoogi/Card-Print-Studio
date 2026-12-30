"""Rulebook workspace: Markdown editor + live page/sheet preview + themes/styling + print layout options (single pages, booklet, spreads) + PDF / printer output."""
from __future__ import annotations

import copy
import os
import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QShortcut, QKeySequence, QFont, QIcon, QPixmap, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFontComboBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton,
                               QScrollArea, QSpinBox, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from .. import cardrefs
from .. import rbtheme as T
from .. import rulebook as R
from .findbar import FindBar
from ..model import Rulebook
from .common import ColorButton, FlowLayout, Section, compact, dspin
from .rbstyle import StylePanel

COLUMN_LAYOUTS = [("Two columns (50 / 50)", "50:50", 2), ("Two columns (40 / 60)", "40:60", 2), ("Two columns (60 / 40)", "60:40", 2),
                  ("Three columns (equal)", "1:1:1", 3), ("Three columns (25 / 50 / 25)", "25:50:25", 3)]


class CardGroupDialog(QDialog):
    """Builds a figure: one or two groups of cards (fronts or backs) with an optional connector and caption."""

    def __init__(self, parent, names, width):
        super().__init__(parent); self.setWindowTitle("Insert card group / sequence"); v = QVBoxLayout(self)
        v.addWidget(QLabel("Pick cards (Ctrl-click for several). Group B is optional - a connector is drawn between the groups."))
        h = QHBoxLayout(); v.addLayout(h)
        self.a, self.b = QListWidget(), QListWidget()
        for lw, t in ((self.a, "Group A"), (self.b, "Group B (optional)")):
            col = QVBoxLayout(); col.addWidget(QLabel(t)); lw.addItems(names); lw.setSelectionMode(QAbstractItemView.ExtendedSelection); col.addWidget(lw); h.addLayout(col)
        f = QFormLayout(); v.addLayout(f)
        self.conn = QComboBox(); [self.conn.addItem(n, d) for n, d in (("Arrow  ->", "->"), ("Divider  |", "|"), ("Plus  +", "+"), ("Equals  =", "="), ("None (just a gap)", ""))]
        self.w = dspin(8, 120, 1, 0, " mm"); self.w.setValue(width * 0.7); self.cap = QLineEdit(); self.align = QComboBox(); self.align.addItems(["center", "left", "right"])
        self.back = QCheckBox("Show card backs instead of fronts"); self.names = QCheckBox("Write the card name under each card")
        self.steps = QCheckBox("Number the cards 1, 2, 3 ..."); self.border = QCheckBox("Border"); self.shadow = QCheckBox("Shadow"); self.fit = QCheckBox("Fit the whole row to the page width (scale all cards together)"); self.fit.setChecked(True)
        for a, b in (("Connector", self.conn), ("Card width", self.w), ("Caption", self.cap), ("Alignment", self.align)): f.addRow(a, b)
        for c in (self.back, self.names, self.steps, self.border, self.shadow, self.fit): f.addRow(c)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); v.addWidget(bb)

    def markdown(self):
        kind = "cardback" if self.back.isChecked() else "card"
        tok = lambda lw: " ".join(f"![{i.text()}]({kind}:{i.text()})" for i in lw.selectedItems())
        a, b = tok(self.a), tok(self.b)
        if not a and not b: return ""
        line = a if not b else f"{a} {self.conn.currentData()} {b}".replace("  ", " ")
        opts = [f"align={self.align.currentText()}", f"width={self.w.value():g}"]
        if self.names.isChecked(): opts.append("captions=alt")
        if self.fit.isChecked(): opts.append("fit")
        if self.steps.isChecked(): opts.append("steps")
        if self.border.isChecked(): opts.append("border")
        if self.shadow.isChecked(): opts.append("shadow")
        return f"\n:::figure{{{' '.join(opts)}}} {self.cap.text().strip()}\n{line}\n:::\n"


class MissingCardsDialog(QDialog):
    """One row per name the rulebook mentions that no card has: pick the card it should be."""

    def __init__(self, parent, missing, names):
        super().__init__(parent); self.setWindowTitle("Fix missing cards"); v = QVBoxLayout(self)
        v.addWidget(QLabel("The rulebook shows cards that no longer exist under these names.\nPick the card for each one, or leave it unchanged."))
        f = QFormLayout(); v.addLayout(f); self.rows = []
        for ref in missing:
            c = QComboBox(); c.addItem("(leave as it is)", "")
            for n in names: c.addItem(n, n)
            f.addRow(ref, c); self.rows.append((ref, c))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self.accept); bb.rejected.connect(self.reject); v.addWidget(bb)

    def mapping(self): return {ref: c.currentData() for ref, c in self.rows if c.currentData()}


class RulebookWorkspace(QWidget):
    def __init__(self, mw):
        super().__init__()
        self.mw = mw; self.pages = None; self._busy = False; self._undo = []; self._redo = []; self._last_push = (0.0, "")
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(450); self.timer.timeout.connect(self.rebuild)
        v = QVBoxLayout(self); v.setContentsMargins(4, 4, 4, 4)
        top = FlowLayout(); v.addLayout(top)
        top.addWidget(QLabel("Rulebook:")); self.combo = QComboBox(); self.combo.setMinimumWidth(140); top.addWidget(self.combo)
        for t, fn in (("New", self.new_rb), ("Rename", self.rename_rb), ("Delete", self.delete_rb)):
            b = QPushButton(t); b.clicked.connect(fn); top.addWidget(b)
        self.undo_b = QPushButton("↶ Undo style"); self.redo_b = QPushButton("↷ Redo style")
        self.undo_b.setToolTip("Undo the last theme / styling change (text edits use the editor's own Ctrl+Z)"); self.undo_b.clicked.connect(self.undo_style); self.redo_b.clicked.connect(self.redo_style)
        top.addWidget(self.undo_b); top.addWidget(self.redo_b)
        self.info = QLabel(); top.addWidget(self.info)
        sp = QSplitter(); v.addWidget(sp, 1)
        # ---- editor
        left = QWidget(); lv = QVBoxLayout(left); lv.setContentsMargins(0, 0, 0, 0); sp.addWidget(left)
        self._toolbar(lv)
        self.edit = QPlainTextEdit(); self.edit.setFont(QFont("Consolas", 10)); self.edit.setTabChangesFocus(True)
        self.find_bar = FindBar(self.edit); lv.addWidget(self.find_bar); lv.addWidget(self.edit, 1)
        self.find_bar.found.connect(self.show_line)
        QShortcut(QKeySequence.Find, self, activated=self.find_bar.open_bar, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence("Ctrl+H"), self, activated=self.find_bar.open_bar, context=Qt.WidgetWithChildrenShortcut)
        hint = QLabel("Markdown. \\pagebreak = new page · ![](card:Name|35) = card image (width mm) · :::tip … ::: = callout · ::::columns 40:60 … :::: = columns · see the User Guide"); hint.setWordWrap(True); lv.addWidget(hint)
        # ---- preview
        mid = QWidget(); mv = QVBoxLayout(mid); mv.setContentsMargins(0, 0, 0, 0); sp.addWidget(mid)
        pb = FlowLayout(); mv.addLayout(pb)
        self.view = QComboBox(); self.view.addItems(["Pages (reading order)", "Printed sheets (as sent to printer)", "Overview (all pages)"]); pb.addWidget(self.view)
        self.prev = QPushButton("◀"); self.next = QPushButton("▶"); self.prev.setMaximumWidth(34); self.next.setMaximumWidth(34); self.idx = QSpinBox(); self.idx.setMinimum(1)
        self.lbl = QLabel(); [pb.addWidget(w) for w in (self.prev, self.idx, self.next, self.lbl)]
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True); self.pix = QLabel(); self.pix.setAlignment(Qt.AlignCenter); self.scroll.setWidget(self.pix)
        self.thumbs = QListWidget(); self.thumbs.setViewMode(QListView.IconMode); self.thumbs.setResizeMode(QListView.Adjust); self.thumbs.setMovement(QListView.Static)
        self.thumbs.setIconSize(QSize(110, 160)); self.thumbs.setSpacing(6); self.thumbs.itemClicked.connect(self.open_thumb)
        self.stack = QStackedWidget(); self.stack.addWidget(self.scroll); self.stack.addWidget(self.thumbs); mv.addWidget(self.stack, 1)
        self.pix.installEventFilter(self); self.pix.setMinimumSize(1, 1); self._page_pm = None; self.scroll.viewport().installEventFilter(self); self.pix.setToolTip("Double-click content to jump to its Markdown")
        self.booklet_lbl = QLabel(); self.booklet_lbl.setWordWrap(True); mv.addWidget(self.booklet_lbl)
        self.warn = QLabel(); self.warn.setWordWrap(True); self.warn.setStyleSheet("color:#d9a400"); mv.addWidget(self.warn)
        self.fix_btn = QPushButton("Fix missing cards…"); self.fix_btn.setToolTip("Choose which card each unknown name should show"); self.fix_btn.clicked.connect(self.fix_missing); self.fix_btn.setVisible(False); mv.addWidget(self.fix_btn)
        # ---- settings (collapsible sections)
        side = QWidget(); side.setMinimumWidth(260); sdv = QVBoxLayout(side); sdv.setContentsMargins(0, 0, 0, 0); sdv.setSpacing(2); sp.addWidget(side)
        right = QScrollArea(); right.setWidgetResizable(True); right.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); sdv.addWidget(right, 1)
        rw = QWidget(); rv = QVBoxLayout(rw); right.setWidget(rw)
        # theme
        tw = QWidget(); tf = QVBoxLayout(tw)
        self.theme_combo = QComboBox(); tf.addWidget(self.theme_combo)
        row = FlowLayout(); tf.addLayout(row)
        for t, tip, fn in (("Duplicate", "Copy the current theme as a new editable theme", self.theme_duplicate), ("Rename", "Rename a custom theme", self.theme_rename),
                           ("Delete", "Delete a custom theme", self.theme_delete)):
            b = QPushButton(t); b.setToolTip(tip); b.clicked.connect(fn); row.addWidget(b)
        row2 = FlowLayout(); tf.addLayout(row2)
        for t, tip, fn in (("Import…", "Load a .cpstheme file", self.theme_import), ("Export…", "Save the current theme as a standalone .cpstheme file", self.theme_export),
                           ("Reset changes", "Remove this rulebook's own style changes", self.theme_reset)):
            b = QPushButton(t); b.setToolTip(tip); b.clicked.connect(fn); row2.addWidget(b)
        self.scope = QComboBox(); self.scope.addItem("Edit: this rulebook only", "rulebook"); self.scope.addItem("Edit: the theme itself (every rulebook using it)", "theme"); tf.addWidget(self.scope)
        self.theme_note = QLabel(); self.theme_note.setWordWrap(True); tf.addWidget(self.theme_note)
        self.style = StylePanel(lambda: self.mw.project)
        # page
        g = QWidget(); f = QFormLayout(g)
        self.psize = QComboBox(); self.psize.addItems(list(R.PAGE_SIZES)); self.pw = dspin(40, 500, 1, 1, " mm"); self.ph = dspin(40, 700, 1, 1, " mm")
        self.margin = dspin(3, 40, 0.5, 1, " mm"); self.font = QFontComboBox(); self.fsize = dspin(5, 30, 0.5, 1, " pt"); self.lh = dspin(0.9, 2.5, 0.05, 2)
        self.hcol = ColorButton("#1a1a1f"); self.pnum = QCheckBox("Page numbers"); self.header = QLineEdit(); self.footer = QLineEdit(); self.cardw = dspin(10, 120, 1, 0, " mm")
        self.bleed = dspin(0, 10, 0.5, 1, " mm"); self.bleed.setToolTip("Single-page mode on a larger sheet: page backgrounds run this far past the page edge")
        self.footer.setPlaceholderText("{title}  {n} / {total}")
        self.lh_lbl, self.hc_lbl = QLabel("Line spacing"), QLabel("Heading colour")
        for a, b in (("Margin", self.margin), ("Font", self.font), ("Font size", self.fsize),
                     (self.lh_lbl, self.lh), (self.hc_lbl, self.hcol), ("Header text", self.header), ("Footer text", self.footer), ("Default card width", self.cardw), ("Background bleed", self.bleed)):
            f.addRow(a, b)
        f.addRow(self.pnum)
        self.bh1 = QCheckBox("Start every H1 on a new page"); self.bh2 = QCheckBox("Start every H2 on a new page")
        self.bh1.setToolTip("Override one heading with '# Title {nobreak}' or '{pagebreak}'"); f.addRow(self.bh1); f.addRow(self.bh2)
        fine = Section("Text and margins", g, open_=False)
        g2 = QWidget(); f2 = QFormLayout(g2)
        self.mode = QComboBox(); self.mode.addItem("Single pages", "single"); self.mode.addItem("Booklet (fold in half)", "booklet")
        self.mode.addItem("2-up spreads (no folding)", "spreads")
        self.dsingle = QCheckBox("Double-sided"); self.dsingle.setToolTip("Page 2 is printed on the back of page 1")
        self.sheet = QComboBox(); self.sheet.addItems(["auto", "A4", "A3", "US Letter", "Custom"]); self.sw = dspin(50, 1000, 1, 1, " mm"); self.sh = dspin(50, 1000, 1, 1, " mm")
        self.sides = QComboBox(); self.sides.addItem("Both sides, alternating", "all"); self.sides.addItem("Fronts only (first pass)", "fronts"); self.sides.addItem("Backs only (second pass)", "backs")
        self.rot = QCheckBox("Rotate backs 180°"); self.rot.setToolTip("For printers that flip on the other edge: use it if the backs come out upside down"); self.fold = QCheckBox("Fold marks")
        for a, b in (("Page size", self.psize), ("Width", self.pw), ("Height", self.ph), ("Layout", self.mode), (None, self.dsingle), ("Sheet", self.sheet)):
            f2.addRow(a, b) if a else f2.addRow(b)
        f2.addRow(self.fold)
        g3 = QWidget(); f3 = QFormLayout(g3)
        for a, b in (("Sheet width", self.sw), ("Sheet height", self.sh), ("Output", self.sides)): f3.addRow(a, b)
        f3.addRow(self.rot)
        self.note = QLabel(); self.note.setWordWrap(True); f2.addRow(self.note)
        pinned = QHBoxLayout(); pinned.setContentsMargins(4, 2, 4, 4); sdv.addLayout(pinned)
        for t, fn in (("Export PDF…", self.export_pdf), ("Print…", self.print_it), ("Print && cut…", self.print_cut)):
            b = QPushButton(t); b.clicked.connect(fn); pinned.addWidget(b)
            if t.startswith("Print &&"): b.setStyleSheet("QPushButton{background:#2f6fd0;color:white;font-weight:bold;padding:6px;border-radius:4px}QPushButton:hover{background:#3a7fe4}")
        self.fine_section, self.output_section = fine, Section("Sheet size and output", g3, open_=False)
        for sec in (Section("Page and print", g2), Section("Theme", tw, open_=False), Section("Styling", self.style, open_=False), self.fine_section, self.output_section): rv.addWidget(sec)
        rv.addStretch(); sp.setSizes([520, 480, 360]); compact(side)
        # ---- wiring
        self.combo.currentIndexChanged.connect(self.load)
        self.edit.textChanged.connect(self.changed)
        for w in (self.psize, self.mode, self.sheet, self.sides, self.view): w.currentIndexChanged.connect(self.changed)
        for w in (self.pw, self.ph, self.margin, self.fsize, self.lh, self.cardw, self.sw, self.sh, self.bleed): w.valueChanged.connect(self.changed)
        self.font.currentFontChanged.connect(self.changed); self.header.textChanged.connect(self.changed); self.footer.textChanged.connect(self.changed); self.hcol.changed.connect(self.changed)
        for w in (self.pnum, self.dsingle, self.rot, self.fold, self.bh1, self.bh2): w.toggled.connect(self.changed)
        self.theme_combo.activated.connect(self.theme_picked)
        self.sheet.activated.connect(lambda *_: self.sheet.currentText() == "Custom" and self.output_section.btn.setChecked(True))
        self.style.changed.connect(self.style_edited)
        self.idx.valueChanged.connect(self.show_preview)
        self.prev.clicked.connect(lambda: self.idx.setValue(self.idx.value() - 1)); self.next.clicked.connect(lambda: self.idx.setValue(self.idx.value() + 1))
        self.refresh()

    # ------------------------------------------------------------------ toolbar
    def _toolbar(self, lv):
        row = FlowLayout(); lv.addLayout(row)
        for t, tip, fn in (("H1", "Heading 1", lambda: self.line_prefix("# ")), ("H2", "Heading 2", lambda: self.line_prefix("## ")), ("H3", "Heading 3", lambda: self.line_prefix("### ")),
                           ("B", "Bold", lambda: self.wrap("**")), ("I", "Italic", lambda: self.wrap("*")), ("• List", "Bullet list", lambda: self.line_prefix("- ")),
                           ("1. List", "Numbered list", lambda: self.line_prefix("1. "))):
            b = QPushButton(t); b.setToolTip(tip); b.setMaximumWidth(56 if len(t) > 2 else 34); b.clicked.connect(fn); row.addWidget(b)
        ins = self._menu_button("Insert", "Callouts, columns, cards, tables, separators and page options", [
            ("Quote / note", lambda: self.line_prefix("> ")), ("Page break", lambda: self.insert("\n\\pagebreak\n"))])
        self.insert_menu = m = ins.menu(); m.addSeparator()
        def sub(title, items):
            sm = m.addMenu(title)
            for name, fn in items: sm.addAction(name, fn)
        sub("Callout box", [(k.title(), (lambda _=False, kk=k: self.ins_callout(kk))) for k in ("important", "note", "tip", "example", "warning", "custom")])
        sub("Columns", [(n, (lambda _=False, r=r, c=c: self.ins_columns(r, c))) for n, r, c in COLUMN_LAYOUTS])
        sub("Cards and pictures", [("Card group / sequence…", self.ins_card_group), ("Card image…", self.ins_card), ("Picture from file…", self.ins_image),
                                   ("Add caption to the image on this line…", self.ins_caption)])
        sub("Table", [("Styled table…", self.ins_table_styled), ("Simple table", self.ins_table)])
        sub("Separator", [("Theme separator  ---", lambda: self.insert("\n---\n")), ("Line", lambda: self.insert("\n::separator{style=line}\n")),
                          ("Double line", lambda: self.insert("\n::separator{style=double}\n")), ("Ornament", lambda: self.insert("\n::separator{style=ornament}\n")),
                          ("Blank space", lambda: self.insert("\n::spacer{h=8}\n"))])
        sub("Page and cover", [("Cover page", self.ins_cover), ("Back cover (last page)", self.ins_backcover), ("Page options (background, header off)", lambda: self.insert("\n::page{bg=#f4ead5 chrome=off}\n")),
                               ("Title line", lambda: self.insert("\n::title Title\n")), ("Keep selection together", self.ins_keep), ("Start this heading on a new page", self.ins_heading_break)])
        row.addWidget(ins)
        b = QPushButton("Find"); b.setToolTip("Search and replace in the rulebook text (Ctrl+F)"); b.clicked.connect(lambda _=False: self.find_bar.open_bar()); row.addWidget(b)
        row.addWidget(self._menu_button("File", "Bring a Markdown file in, or export the rulebook to send to others", [
            ("Import .md…", self.import_md), ("Share as PDF (reading order)…", self.share_pdf), ("Share as PNG, one image per page…", self.share_pngs),
            ("Share as PNG, all pages in one image…", self.share_overview)]))

    def _menu_button(self, text, tip, items):
        b = QPushButton(text); b.setToolTip(tip); m = QMenu(b)
        for name, fn in items: m.addAction(name, fn)
        b.setMenu(m); return b

    # ------------------------------------------------------------------ data
    @property
    def books(self): return self.mw.project.data.rulebooks

    def rb(self):
        i = self.combo.currentIndex()
        return self.books[i] if 0 <= i < len(self.books) else None

    def refresh(self):
        """Called when the workspace is shown or the project changed."""
        self.combo.blockSignals(True); self.combo.clear()
        for b in self.books: self.combo.addItem(b.name)
        self.combo.blockSignals(False)
        if self.books: self.combo.setCurrentIndex(max(0, min(self.combo.currentIndex(), len(self.books) - 1)))
        self.load()

    def load(self, *_):
        rb = self.rb(); self._busy = True
        en = rb is not None
        for w in (self.edit, self.psize, self.mode, self.sheet, self.sides): w.setEnabled(en)
        if rb:
            self.edit.setPlainText(rb.markdown); self.psize.setCurrentText(rb.page_size); self.pw.setValue(rb.page_w); self.ph.setValue(rb.page_h)
            self.margin.setValue(rb.margin); self.font.setCurrentFont(QFont(rb.font)); self.fsize.setValue(rb.font_size); self.lh.setValue(rb.line_height)
            self.hcol.setValue(rb.heading_color); self.pnum.setChecked(rb.page_numbers); self.header.setText(rb.header); self.footer.setText(rb.footer)
            self.cardw.setValue(rb.card_width); self.bleed.setValue(rb.bleed); self.bh1.setChecked(rb.break_h1); self.bh2.setChecked(rb.break_h2)
            self.mode.setCurrentIndex(max(0, self.mode.findData(rb.mode))); self.dsingle.setChecked(rb.duplex_single); self.sheet.setCurrentText(rb.sheet)
            self.sw.setValue(rb.sheet_w); self.sh.setValue(rb.sheet_h); self.sides.setCurrentIndex(max(0, self.sides.findData(rb.sides)))
            self.rot.setChecked(rb.rotate_backs); self.fold.setChecked(rb.fold_marks)
        else:
            self.edit.setPlainText(""); self.pix.setText("No rulebook yet - press New.")
        self._fill_themes()
        self._busy = False
        self._enable_fields()
        if rb: self.rebuild()

    def _fill_themes(self, reload=True):
        rb = self.rb(); self.theme_combo.blockSignals(True); self.theme_combo.clear()
        for tid, name in T.theme_choices(self.mw.project): self.theme_combo.addItem(name, tid)
        if rb: self.theme_combo.setCurrentIndex(max(0, self.theme_combo.findData(rb.theme)))
        self.theme_combo.blockSignals(False)
        if reload: self._load_style()

    def _load_style(self):
        rb = self.rb(); legacy = rb is None or rb.theme == T.LEGACY
        self.style.setEnabled(not legacy); self.scope.setEnabled(not legacy)
        for w in (self.lh, self.hcol, self.lh_lbl, self.hc_lbl): w.setEnabled(legacy)
        for w in (self.footer, self.bleed, self.bh1, self.bh2): w.setEnabled(not legacy)
        if rb is not None and not legacy: self.style.set_theme(T.resolved(rb, self.mw.project))
        n = []
        if rb is not None:
            if legacy: n.append("Legacy keeps the original look (no callouts/columns styling). Choose another theme to use the new layout features.")
            elif T.is_builtin(rb.theme): n.append("Built-in theme (read-only): editing it changes this rulebook only, or makes an editable copy.")
            if rb.theme_overrides: n.append("This rulebook has its own style changes on top of the theme.")
        self.theme_note.setText(" ".join(n))

    def _enable_fields(self):
        custom_p = self.psize.currentText() == "Custom"; self.pw.setEnabled(custom_p); self.ph.setEnabled(custom_p)
        single = self.mode.currentData() == "single"; self.dsingle.setEnabled(single)
        cs = self.sheet.currentText() == "Custom"; self.sw.setEnabled(cs); self.sh.setEnabled(cs)
        txt = {"single": "Each page is printed on its own sheet; with double-sided on, page 2 goes on the back of page 1.",
               "booklet": "Pages are imposed two per sheet in saddle-stitch order (padded to a multiple of 4). Print double-sided and fold the stack in half. Booklet sheets are landscape: turn the sheet like a book page. Many drivers (including Epson) call that LONG edge; if the backs come out upside down, switch the flip edge, or tick Rotate backs under Sheet size and output."
                          " For a printer without duplex: output 'Fronts only', reload the printed sheets, then 'Backs only'.",
               "spreads": "Two consecutive pages side by side in reading order (for ring binding or cutting); front side only."}[self.mode.currentData() or "booklet"]
        self.note.setText(txt)

    def changed(self, *_):
        if self._busy: return
        rb = self.rb()
        if rb is None: return
        rb.markdown = self.edit.toPlainText(); rb.page_size = self.psize.currentText(); rb.page_w = self.pw.value(); rb.page_h = self.ph.value()
        rb.margin = self.margin.value(); rb.font = self.font.currentFont().family(); rb.font_size = self.fsize.value(); rb.line_height = self.lh.value()
        rb.heading_color = self.hcol.value(); rb.page_numbers = self.pnum.isChecked(); rb.header = self.header.text(); rb.footer = self.footer.text(); rb.card_width = self.cardw.value()
        rb.bleed = self.bleed.value(); rb.break_h1 = self.bh1.isChecked(); rb.break_h2 = self.bh2.isChecked()
        rb.mode = self.mode.currentData(); rb.duplex_single = self.dsingle.isChecked(); rb.sheet = self.sheet.currentText(); rb.sheet_w = self.sw.value(); rb.sheet_h = self.sh.value()
        rb.sides = self.sides.currentData(); rb.rotate_backs = self.rot.isChecked(); rb.fold_marks = self.fold.isChecked()
        if rb.page_size != "Custom":
            rb.page_w, rb.page_h = R.page_mm(rb)
        self._enable_fields(); self.mw.project.touch(); self.mw._title(); self.timer.start()

    def rebuild(self):
        rb = self.rb()
        if rb is None: return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try: self.pages = R.build_pages(self.mw.project, rb)
        finally: QApplication.restoreOverrideCursor()
        self.show_preview()

    def _page_reason(self, k):
        eng = self.pages.engine
        if eng is None: return ""
        pg = eng.pages[k]
        if pg.kind in ("cover", "blank"): return {"cover": "cover", "blank": "blank (booklet padding)"}[pg.kind]
        if pg.kind == "back": return "back cover"
        return {"explicit": "your page break", "section": "section break", "auto": "automatic break", "start": "first page"}[pg.started]

    def show_preview(self, *_):
        rb = self.rb()
        if rb is None or self.pages is None: return
        view = self.view.currentIndex(); eng = self.pages.engine
        self.stack.setCurrentIndex(1 if view == 2 else 0)
        for w in (self.prev, self.idx, self.next): w.setEnabled(view != 2)
        if view == 2:
            self.lbl.setText(f"{self.pages.count} pages"); self._fill_thumbs()
        elif view == 0:
            n = self.pages.count; self.idx.setMaximum(max(1, n)); k = min(self.idx.value(), n) - 1
            img = R.render_page_image(self.pages, k, 100); why = self._page_reason(k)
            self.lbl.setText(f"page {k + 1} of {n}" + (f" · {why}" if why else "")); self._set_preview(img)
        else:
            sheets = R.plan_sheets(rb, self.pages.count); n = len(sheets); self.idx.setMaximum(max(1, n)); k = min(self.idx.value(), max(n, 1)) - 1
            if not sheets: self._page_pm = None; self.pix.setText("Nothing to print with these options."); return
            img = R.render_sheet_image(self.pages, sheets[k], 90); self.lbl.setText(f"{sheets[k].label} ({k + 1} of {n})"); self._set_preview(img)
        ws = list(dict.fromkeys(self.pages.warnings))
        self.info.setText(f"{self.pages.count} page(s) → {len(R.plan_sheets(rb, self.pages.count))} printed side(s)" + (f" · {len(ws)} warning(s)" if ws else ""))
        self.warn.setText("\n".join("⚠ " + w for w in ws[:6]) + (f"\n… and {len(ws) - 6} more" if len(ws) > 6 else "")); self.warn.setVisible(bool(ws))
        self.fix_btn.setVisible(bool(cardrefs.broken_refs(self.mw.project, rb.markdown)))
        self.booklet_lbl.setVisible(rb.mode == "booklet" and eng is not None)
        if rb.mode == "booklet" and eng is not None:
            i = eng.booklet_info()
            self.booklet_lbl.setText(f"{i['content']} content pages → {i['pages']} booklet pages → {i['sheets']} folded sheet(s). "
                                     + (f"Blank page(s) added: {', '.join(map(str, i['blanks']))}." if i["blanks"] else "No blank pages needed."))

    def _set_preview(self, img):
        self._page_pm = QPixmap.fromImage(img); self._fit_preview()

    def _fit_preview(self):
        """Show the page whole: shrink it to the space there is (never enlarge)."""
        pm = self._page_pm
        if pm is None: return
        room = self.scroll.viewport().size() - QSize(12, 12)
        if room.width() > 40 and room.height() > 40 and (pm.width() > room.width() or pm.height() > room.height()):
            pm = pm.scaled(room, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.pix.setPixmap(pm)

    def _fill_thumbs(self):
        self.thumbs.clear(); eng = self.pages.engine
        for k in range(self.pages.count):
            img = R.render_page_image(self.pages, k, 45)
            flagged = eng is not None and eng.pages[k].notes
            it = QListWidgetItem(QIcon(QPixmap.fromImage(img)), f"{k + 1}{' ⚠' if flagged else ''}\n{self._page_reason(k)}")
            it.setData(Qt.UserRole, k)
            if flagged: it.setToolTip("\n".join(eng.pages[k].notes))
            self.thumbs.addItem(it)

    def open_thumb(self, item):
        k = item.data(Qt.UserRole); self.view.setCurrentIndex(0); self.idx.setValue(k + 1); self.show_preview()
        if self.pages.engine is not None: self.goto_line(self.pages.engine.source_line(k, 0))

    def goto_line(self, line):
        if line <= 0: return
        blk = self.edit.document().findBlockByNumber(line - 1)
        if not blk.isValid(): return
        c = self.edit.textCursor(); c.setPosition(blk.position()); self.edit.setTextCursor(c); self.edit.centerCursor()

    def show_line(self, line):
        """Turn the page preview to the page that shows this Markdown line."""
        eng = getattr(self.pages, "engine", None) if self.pages is not None else None
        if eng is None or self.view.currentIndex() != 0: return
        page = None
        for k, pg in enumerate(eng.pages):
            if any(it.line and it.line <= line for it, _ in pg.placed): page = k
        if page is not None: self.idx.setValue(page + 1)

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Resize and getattr(self, "scroll", None) is not None and obj is self.scroll.viewport(): self._fit_preview()
        if obj is self.pix and ev.type() == QEvent.MouseButtonDblClick and self.view.currentIndex() == 0 and self.pages is not None and self.pages.engine is not None:
            pm = self.pix.pixmap()
            if pm is not None and not pm.isNull():
                y = ev.position().y() - (self.pix.height() - pm.height()) / 2
                if 0 <= y <= pm.height():
                    self.goto_line(self.pages.engine.source_line(self.idx.value() - 1, y / pm.height() * self.pages.ph)); self.edit.setFocus(); return True
        return super().eventFilter(obj, ev)

    # ------------------------------------------------------------------ style undo
    def _snap(self):
        rb = self.rb()
        return {"rb": rb.id if rb else "", "theme": rb.theme if rb else "", "ov": copy.deepcopy(rb.theme_overrides) if rb else {}, "themes": copy.deepcopy(self.mw.project.data.themes)}

    def _push(self, kind):
        now = time.time()
        if kind == self._last_push[1] and now - self._last_push[0] < 1.5: self._last_push = (now, kind); return
        self._undo.append(self._snap()); self._undo = self._undo[-60:]; self._redo.clear(); self._last_push = (now, kind)

    def _apply(self, s):
        rb = next((b for b in self.books if b.id == s["rb"]), None)
        if rb is None: return
        rb.theme, rb.theme_overrides = s["theme"], copy.deepcopy(s["ov"]); self.mw.project.data.themes = copy.deepcopy(s["themes"]); self.mw.project.touch()
        self._busy = True; self._fill_themes(); self._busy = False; self.rebuild()

    def undo_style(self):
        if not self._undo: self.mw.statusBar().showMessage("Nothing to undo in styling", 3000); return
        self._redo.append(self._snap()); self._apply(self._undo.pop()); self._last_push = (0.0, "")

    def redo_style(self):
        if not self._redo: return
        self._undo.append(self._snap()); self._apply(self._redo.pop()); self._last_push = (0.0, "")

    # ------------------------------------------------------------------ themes
    def theme_picked(self, *_):
        rb = self.rb()
        if rb is None: return
        tid = self.theme_combo.currentData()
        if tid == rb.theme: return
        self._push("theme"); rb.theme = tid; rb.theme_overrides = {}; self.mw.project.touch(); self._load_style(); self.rebuild()

    def _theme_base(self, rb):
        """The theme definition (sparse) of the rulebook's theme."""
        return T.theme_data(self.mw.project, rb.theme)

    def style_edited(self):
        rb = self.rb()
        if rb is None or rb.theme == T.LEGACY: return
        self._push("style"); proj = self.mw.project
        full = copy.deepcopy(self.style.theme)
        if self.scope.currentData() == "theme":
            if T.is_builtin(rb.theme):
                nid = T.duplicate(proj, rb.theme, T.builtin_name(rb.theme) + " (edited)"); rb.theme = nid
                self.mw.statusBar().showMessage("Made an editable copy of the built-in theme", 5000)
            name = proj.data.themes.get(rb.theme, {}).get("name", "Theme")
            d = T.diff(T.DEFAULT, full); d["name"] = name
            proj.data.themes[rb.theme] = T.sanitize(d); rb.theme_overrides = {}
        else:
            base = T.deep_merge(T.DEFAULT, T.sanitize(self._theme_base(rb)))
            rb.theme_overrides = T.sanitize(T.diff(base, full))
        proj.touch(); self.mw._title()
        self._busy = True; self._fill_themes(False); self._busy = False
        self.timer.start()

    def theme_duplicate(self):
        rb = self.rb()
        if rb is None: return
        if rb.theme == T.LEGACY: base = "classic"
        else: base = rb.theme
        self._push("dup"); nid = T.duplicate(self.mw.project, base)
        if rb.theme_overrides:                                      # keep what the rulebook looked like
            d = T.theme_data(self.mw.project, nid); self.mw.project.data.themes[nid] = T.sanitize(T.deep_merge(d, rb.theme_overrides))
        rb.theme, rb.theme_overrides = nid, {}
        self.mw.project.touch(); self._fill_themes(); self.rebuild()

    def theme_rename(self):
        rb = self.rb()
        if rb is None or T.is_builtin(rb.theme): QMessageBox.information(self, "Theme", "Built-in themes cannot be renamed - duplicate one first."); return
        d = self.mw.project.data.themes.get(rb.theme, {}); n, ok = QInputDialog.getText(self, "Rename theme", "Name:", text=d.get("name", ""))
        if ok and n.strip():
            self._push("rename"); d["name"] = n.strip()[:80]; self.mw.project.touch(); self._fill_themes()

    def theme_delete(self):
        rb = self.rb()
        if rb is None or T.is_builtin(rb.theme): QMessageBox.information(self, "Theme", "Built-in themes cannot be deleted."); return
        users = [b.name for b in self.books if b.theme == rb.theme]
        if QMessageBox.question(self, "Delete theme", f"Delete this theme? Rulebooks using it ({', '.join(users)}) switch to Classic.") != QMessageBox.Yes: return
        self._push("delete"); tid = rb.theme
        for b in self.books:
            if b.theme == tid: b.theme, b.theme_overrides = "classic", {}
        self.mw.project.data.themes.pop(tid, None); self.mw.project.touch(); self._fill_themes(); self.rebuild()

    def theme_reset(self):
        rb = self.rb()
        if rb is None or not rb.theme_overrides: return
        self._push("reset"); rb.theme_overrides = {}; self.mw.project.touch(); self._load_style(); self.rebuild()

    def theme_export(self):
        rb = self.rb()
        if rb is None or rb.theme == T.LEGACY: QMessageBox.information(self, "Theme", "The legacy look is not a theme file. Pick a theme first."); return
        tid = rb.theme
        if rb.theme_overrides:                                     # export what you see: bake the rulebook's changes into a copy
            tid = T.duplicate(self.mw.project, rb.theme); d = T.theme_data(self.mw.project, tid)
            self.mw.project.data.themes[tid] = T.sanitize(T.deep_merge(d, rb.theme_overrides))
        name = T.sanitize(T.theme_data(self.mw.project, tid)).get("name", "theme")
        p, _ = QFileDialog.getSaveFileName(self, "Export theme", f"{name}{T.FILE_EXT}", f"Card Print Studio theme (*{T.FILE_EXT})")
        try:
            if p: T.export_theme(self.mw.project, tid, p); self.mw.statusBar().showMessage(f"Theme written -> {p}", 6000)
        finally:
            if tid != rb.theme: self.mw.project.data.themes.pop(tid, None)

    def theme_import(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import theme", "", f"Card Print Studio theme (*{T.FILE_EXT});;JSON (*.json)")
        if not p: return
        try: nid, warns = T.import_theme(self.mw.project, p)
        except ValueError as e: QMessageBox.warning(self, "Import theme", str(e)); return
        rb = self.rb()
        self._push("import")
        if rb is not None: rb.theme, rb.theme_overrides = nid, {}
        self._fill_themes(); self.rebuild()
        if warns: QMessageBox.information(self, "Import theme", "Imported with notes:\n" + "\n".join(warns))

    # ------------------------------------------------------------------ rulebooks
    def new_rb(self):
        n, ok = QInputDialog.getText(self, "New rulebook", "Name:", text=f"Rulebook {len(self.books) + 1}")
        if not (ok and n): return
        rb = Rulebook(name=n, markdown=R.STARTER_THEMED, theme="classic"); self.books.append(rb); self.mw.project.touch(); self.refresh(); self.combo.setCurrentIndex(len(self.books) - 1)

    def rename_rb(self):
        rb = self.rb()
        if rb is None: return
        n, ok = QInputDialog.getText(self, "Rename", "Name:", text=rb.name)
        if ok and n: rb.name = n; self.mw.project.touch(); i = self.combo.currentIndex(); self.refresh(); self.combo.setCurrentIndex(i)

    def delete_rb(self):
        rb = self.rb()
        if rb is None: return
        if QMessageBox.question(self, "Delete rulebook", f"Delete '{rb.name}'? This cannot be undone.") != QMessageBox.Yes: return
        self.books.remove(rb); self.mw.project.touch(); self.refresh()

    # ------------------------------------------------------------------ Markdown import
    def import_md(self, path=None, how=None):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Import Markdown", "", "Markdown (*.md *.markdown *.txt);;All files (*)")
        if not path: return
        try: text = R.read_markdown_file(path)
        except (OSError, ValueError) as e: QMessageBox.warning(self, "Import Markdown", str(e)); return
        if how is None:
            box = QMessageBox(self); box.setWindowTitle("Import Markdown"); box.setText(f"{os.path.basename(path)}: {len(text.splitlines())} lines. What should happen with it?")
            bn = box.addButton("New rulebook", QMessageBox.AcceptRole); br = box.addButton("Replace this text", QMessageBox.DestructiveRole)
            bi = box.addButton("Insert at cursor", QMessageBox.ActionRole); box.addButton(QMessageBox.Cancel); box.exec(); c = box.clickedButton()
            how = "new" if c is bn else "replace" if c is br else "insert" if c is bi else None
        if how is None: return
        if how == "new" or self.rb() is None:
            rb = Rulebook(name=os.path.splitext(os.path.basename(path))[0][:60] or "Imported", markdown=text, theme="classic")
            self.books.append(rb); self.mw.project.touch(); self.refresh(); self.combo.setCurrentIndex(len(self.books) - 1)
        else:
            cur = self.edit.textCursor()                                  # through the cursor, so Ctrl+Z in the editor undoes the import
            if how == "replace": cur.select(cur.SelectionType.Document)
            cur.insertText(text); self.edit.setFocus()
        self.mw.statusBar().showMessage(f"Imported {os.path.basename(path)}", 5000)

    # ------------------------------------------------------------------ editor helpers
    def insert(self, text): self.edit.textCursor().insertText(text); self.edit.setFocus()

    def wrap(self, m):
        c = self.edit.textCursor(); c.insertText(f"{m}{c.selectedText() or 'text'}{m}"); self.edit.setFocus()

    def line_prefix(self, pre):
        c = self.edit.textCursor(); c.movePosition(c.MoveOperation.StartOfBlock); c.insertText(pre); self.edit.setFocus()

    def ins_table(self):
        self.insert("\n| Column A | Column B | Column C |\n|---|---|---|\n| | | |\n| | | |\n")

    def ins_table_styled(self):
        cols, ok = QInputDialog.getInt(self, "Styled table", "Columns:", 3, 2, 8)
        if not ok: return
        rows, ok = QInputDialog.getInt(self, "Styled table", "Body rows:", 3, 1, 30)
        if not ok: return
        w = " ".join(["1"] * cols)
        head = "| " + " | ".join(f"Column {chr(65 + i)}" for i in range(cols)) + " |"
        sep = "|" + "|".join([":--"] + [":-:"] * (cols - 1)) + "|"
        body = "\n".join("| " + " | ".join([""] * cols) + " |" for _ in range(rows))
        self.insert(f'\n::table{{widths="{w}"}}\n{head}\n{sep}\n{body}\n')

    def ins_callout(self, kind):
        c = self.edit.textCursor(); sel = c.selectedText().replace(" ", "\n")
        c.insertText(f"\n:::{kind}\n{sel or 'Text of the box.'}\n:::\n"); self.edit.setFocus()

    def ins_columns(self, ratio, n):
        cols = "\n".join(f":::column\nColumn {i + 1} text.\n:::\n" for i in range(n))
        self.insert(f"\n::::columns {ratio}\n\n{cols}\n::::\n")

    def ins_keep(self):
        c = self.edit.textCursor(); sel = c.selectedText().replace("\u2029", "\n")
        c.insertText(f"\n:::keep\n{sel or 'Content that must stay on one page.'}\n:::\n"); self.edit.setFocus()

    def ins_backcover(self):
        if ":::backcover" in self.edit.toPlainText(): QMessageBox.information(self, "Back cover", "This rulebook already has a back cover."); return
        c = self.edit.textCursor(); c.movePosition(QTextCursor.MoveOperation.End); c.insertText("\n\n:::backcover\n## Quick reference\n\nSummary for the last page.\n:::\n"); self.edit.setFocus()

    def ins_heading_break(self):
        c = self.edit.textCursor(); t = c.block().text()
        if not t.lstrip().startswith("#"): QMessageBox.information(self, "Heading", "Put the cursor on a heading line first."); return
        if "{pagebreak}" not in t: c.movePosition(QTextCursor.MoveOperation.EndOfBlock); c.insertText(" {pagebreak}"); self.edit.setFocus()

    def ins_cover(self):
        if ":::cover" in self.edit.toPlainText(): QMessageBox.information(self, "Cover", "This rulebook already has a cover."); return
        c = self.edit.textCursor(); c.setPosition(0); c.insertText(":::cover\n# Game Title\n## Subtitle\nAges 10+ · 2-5 players · 20 minutes\n:::\n\n"); self.edit.setFocus()

    def fix_missing(self):
        rb = self.rb()
        if rb is None: return
        missing = cardrefs.broken_refs(self.mw.project, self.edit.toPlainText())
        if not missing: return
        d = MissingCardsDialog(self, missing, self._names())
        if d.exec() == QDialog.Accepted: self.apply_missing(d.mapping())

    def apply_missing(self, mapping):
        """mapping: {unknown name: card name}. One editor step, so Ctrl+Z brings the old text back."""
        text, n = cardrefs.replace_refs(self.edit.toPlainText(), {k.strip().lower(): v for k, v in mapping.items()})
        if not n: return 0
        c = self.edit.textCursor(); c.beginEditBlock(); c.select(QTextCursor.Document); c.insertText(text); c.endEditBlock()
        self.mw.statusBar().showMessage(f"Updated {n} card reference(s)", 5000)
        return n

    def _names(self):
        return [c.name for d in self.mw.project.data.decks for c in d.cards]

    def ins_card(self):
        names = self._names()
        if not names: QMessageBox.information(self, "Card", "There are no cards yet."); return
        n, ok = QInputDialog.getItem(self, "Insert card image", "Card:", names, 0, False)
        if ok: self.insert(f"\n![{n}](card:{n}|{self.cardw.value():g})\n")

    def ins_card_group(self):
        names = self._names()
        if not names: QMessageBox.information(self, "Card", "There are no cards yet."); return
        d = CardGroupDialog(self, names, self.cardw.value())
        if d.exec() == QDialog.Accepted:
            md = d.markdown()
            if md: self.insert(md)

    def ins_caption(self):
        cur = self.edit.textCursor(); blk = cur.block(); txt = blk.text()
        cap, ok = QInputDialog.getText(self, "Image caption", "Caption:")
        if not ok or not cap.strip(): return
        cap = cap.replace('"', "'").strip()
        i = txt.rfind(")")
        if "![" in txt and i > 0:
            c = self.edit.textCursor(); c.setPosition(blk.position() + i); c.insertText(f' "{cap}"'); self.edit.setFocus()
        else: self.insert(f'\n![](card:Name|{self.cardw.value():g} "{cap}")\n')

    def ins_image(self):
        p, _ = QFileDialog.getOpenFileName(self, "Picture", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not p: return
        h = self.mw.project.add_asset_file(p); self.insert(f"\n![{p.split('/')[-1]}](asset:{h}|60)\n")

    # ------------------------------------------------------------------ output
    def _ready(self):
        if self.rb() is None: QMessageBox.information(self, "Rulebook", "Create a rulebook first."); return False
        self.rebuild(); return self.pages is not None

    def export_pdf(self):
        if not self._ready(): return
        p, _ = QFileDialog.getSaveFileName(self, "Export rulebook PDF", f"{self.rb().name}.pdf", "PDF (*.pdf)")
        if not p: return
        prog = QProgressDialog("Writing PDF…", "Cancel", 0, 100, self); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(0)
        def pg(i, n, m): prog.setValue(int(100 * i / max(n, 1))); QApplication.processEvents()
        try: n = R.export_pdf(self.pages, p, pg, prog.wasCanceled)
        except R.Cancelled: prog.close(); return
        except Exception as e: prog.close(); QMessageBox.critical(self, "Export failed", str(e)); return
        prog.close(); self.mw.statusBar().showMessage(f"Rulebook PDF written ({n} sheet side(s)) -> {p}", 8000)

    def _share(self, title, fn, filt, default, arg=None):
        if not self._ready(): return
        if arg == "folder":
            p = QFileDialog.getExistingDirectory(self, title)
        else:
            p, _ = QFileDialog.getSaveFileName(self, title, default, filt)
        if not p: return
        prog = QProgressDialog("Writing…", "Cancel", 0, 100, self); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(0)
        def pg(i, n, m): prog.setValue(int(100 * i / max(n, 1))); QApplication.processEvents()
        try: res = fn(p, pg, prog.wasCanceled)
        except R.Cancelled: prog.close(); return
        except Exception as e: prog.close(); QMessageBox.critical(self, "Export failed", str(e)); return
        prog.close(); self.mw.statusBar().showMessage(f"Written -> {p}", 8000); return res

    def share_pdf(self):
        self._share("Export rulebook PDF (reading order)", lambda p, pg, c: R.export_reading_pdf(self.pages, p, pg, c), "PDF (*.pdf)", f"{self.rb().name if self.rb() else 'rulebook'}.pdf")

    def share_pngs(self):
        if not self._ready(): return
        dpi, ok = QInputDialog.getInt(self, "PNG pages", "Resolution (dpi):", 200, 72, 600)
        if ok: self._share("Folder for the page images", lambda p, pg, c: R.export_page_pngs(self.pages, p, dpi, pg, c), "", "", "folder")

    def share_overview(self):
        self._share("Export overview image", lambda p, pg, c: R.export_overview_png(self.pages, p, 110, None, pg, c), "PNG (*.png)", f"{self.rb().name if self.rb() else 'rulebook'}_overview.png")

    def print_cut(self):
        """Hand the pages to the Print & Cut screen as double-sided pieces (registration marks, cut files, printing)."""
        if not self._ready(): return
        from .. import rbcut
        rb = self.rb(); proj = self.mw.project; choices = {}
        for kind, name in ((rbcut.BOOKLET, "Folded booklet sheets (two pages side by side, fold and staple)"),
                           (rbcut.LEAVES, "Single pages, printed both sides (bind along one edge)")):
            n = rbcut.pieces_per_sheet(proj, rb, kind)
            if n:
                w, h = rbcut.piece_size(rb, kind)
                choices[f"{name} - {w:g} x {h:g} mm, {n} per sheet"] = kind
        if not choices:
            w, h = rbcut.piece_size(rb, rbcut.LEAVES)
            QMessageBox.information(self, "Print & cut", f"A {w:g} x {h:g} mm page does not fit on the sheet with the current paper, margins and "
                                    "registration marks, so there is nothing to cut.\n\nUse a smaller page size, or “Print…” here to print whole sheets and trim by hand.")
            return
        names = list(choices)
        if rb.mode != "booklet": names.reverse()
        note = "" if rbcut.BOOKLET in choices.values() else "\n(Folded booklet sheets are too wide to cut from this paper.)"
        pick, ok = QInputDialog.getItem(self, "Print & cut", "Cut the rulebook as:" + note, names, 0, False)
        if ok: self.send_to_cut(choices[pick])

    def send_to_cut(self, kind):
        from .. import rbcut
        rb = self.rb()
        prog = QProgressDialog("Preparing pages…", None, 0, 100, self); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(300)
        def pg(i, n): prog.setValue(int(100 * i / max(n, 1))); QApplication.processEvents()
        try:
            tmp, deck = rbcut.build_cut_project(self.mw.project, self.pages, kind, pg)
        except Exception as e:
            prog.close(); QMessageBox.critical(self, "Print & cut", str(e)); return
        prog.close()
        what = "booklet sheet(s)" if kind == rbcut.BOOKLET else "double-sided page(s)"
        lines = [f"Rulebook: {rb.name}", f"{len(deck.cards)} {what}, one copy each.", "Print BOTH sides of the paper."]
        if kind == rbcut.BOOKLET:
            lines += ["Pages are out of order on purpose.", "Fold and stack, fold 1 outside."]
        self.mw.print.set_rulebook_source(tmp, deck, "\n".join(lines))
        self.mw.goto(2)

    def print_it(self):
        if not self._ready(): return
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        pr = QPrinter(QPrinter.HighResolution)
        if QPrintDialog(pr, self).exec() != QPrintDialog.Accepted: return
        prog = QProgressDialog("Sending to printer…", "Cancel", 0, 100, self); prog.setWindowModality(Qt.WindowModal); prog.setMinimumDuration(0)
        def pg(i, n, m): prog.setValue(int(100 * i / max(n, 1))); prog.setLabelText("Printing " + m); QApplication.processEvents()
        try: n = R.print_to_printer(self.pages, pr, pg, prog.wasCanceled)
        except R.Cancelled: prog.close(); return
        except Exception as e: prog.close(); QMessageBox.critical(self, "Printing failed", str(e)); return
        prog.close(); self.mw.statusBar().showMessage(f"Sent {n} sheet side(s) to {pr.printerName() or 'the printer'}", 8000)
