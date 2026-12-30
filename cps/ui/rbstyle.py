"""Rulebook styling panel: edits a theme dictionary (rbtheme) through ordinary controls - no CSS, no syntax to remember."""
from __future__ import annotations

import copy

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFontComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget,
                               QVBoxLayout, QWidget)

from .. import rbtheme as T
from .common import ColorButton, dspin


def _get(d, path):
    for k in path:
        d = d.get(k, {}) if isinstance(d, dict) else {}
    return d


def _set(d, path, v):
    for k in path[:-1]: d = d.setdefault(k, {})
    d[path[-1]] = v


class _Field:
    def __init__(self, path, widget, kind, owner):
        self.path, self.w, self.kind, self.owner = path, widget, kind, owner

    def full_path(self):
        return [self.owner.sel.get(k[1:], k) if isinstance(k, str) and k.startswith("$") else k for k in self.path]

    def load(self, theme):
        v = _get(theme, self.full_path()); w = self.w
        if self.kind == "float": w.setValue(float(v or 0.0))
        elif self.kind == "color": w.setValue(v or "")
        elif self.kind == "bool": w.setChecked(bool(v))
        elif self.kind in ("text", "icon"): w.setText(str(v or ""))
        elif self.kind == "enum": w.setCurrentIndex(max(0, w.findData(v)))
        elif self.kind == "font": w.setEditText(str(v or ""))
        elif self.kind == "asset": w.setProperty("hash", v or ""); w.setText(("image " + str(v)[:8]) if v else "none")

    def read(self):
        w = self.w
        if self.kind == "float": return float(w.value())
        if self.kind == "color": return w.value()
        if self.kind == "bool": return w.isChecked()
        if self.kind in ("text", "icon"): return w.text()
        if self.kind == "enum": return w.currentData()
        if self.kind == "font": return w.currentText().strip()
        if self.kind == "asset": return w.property("hash") or ""


class StylePanel(QWidget):
    """Emits changed() after any edit; `theme` is the complete (resolved) theme dict being edited."""
    changed = Signal()

    def __init__(self, project_getter):
        super().__init__()
        self.pg = project_getter; self.theme = copy.deepcopy(T.DEFAULT); self.sel = {}; self.fields = []; self._loading = False
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget(); v.addWidget(self.tabs)
        self._typography(); self._callouts(); self._media(); self._pages(); self._chrome()

    # ------------------------------------------------------------------ builders
    def _tab(self, title):
        w = QWidget(); f = QFormLayout(w); f.setLabelAlignment(Qt.AlignLeft); self.tabs.addTab(w, title); return f

    def _selector(self, form, label, key, choices, cb=None):
        c = QComboBox()
        for k, name in choices: c.addItem(name, k)
        self.sel[key] = choices[0][0]
        def pick():
            self.sel[key] = c.currentData(); self.refresh()
        c.currentIndexChanged.connect(pick); form.addRow(label, c); return c

    def _f(self, form, label, path, kind, **kw):
        if kind == "float":
            w = dspin(kw.get("lo", 0), kw.get("hi", 100), kw.get("step", 0.1), kw.get("dec", 2), kw.get("suffix", "")); w.valueChanged.connect(self._edited)
        elif kind == "color":
            w = ColorButton("", allow_none=True); w.changed.connect(self._edited)
        elif kind == "bool":
            w = QCheckBox(); w.toggled.connect(self._edited)
        elif kind in ("text", "icon"):
            w = QLineEdit(); w.editingFinished.connect(self._edited)
            if kind == "icon": w.setPlaceholderText("auto, none, or one character"); w.setMaxLength(8)
        elif kind == "enum":
            w = QComboBox()
            for val, name in kw["choices"]: w.addItem(name, val)
            w.currentIndexChanged.connect(self._edited)
        elif kind == "font":
            w = QFontComboBox(); w.setEditable(True); w.setCurrentText(""); w.lineEdit().setPlaceholderText("(rulebook font)"); w.currentTextChanged.connect(self._edited)
        elif kind == "asset":
            w = QPushButton("none"); w.clicked.connect(lambda: self._pick_asset(w))
        fld = _Field(path, w, kind, self); self.fields.append(fld)
        if kind == "asset":
            row = QWidget(); h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.addWidget(w, 1)
            x = QPushButton("Clear"); x.setMaximumWidth(48); x.clicked.connect(lambda: (w.setProperty("hash", ""), w.setText("none"), self._edited())); h.addWidget(x)
            form.addRow(label, row)
        else: form.addRow(label, w)
        if kw.get("tip"): w.setToolTip(kw["tip"])
        return fld

    def _typography(self):
        f = self._tab("Typography")
        self._selector(f, "Style", "style", [(k, T.STYLE_LABELS[k]) for k in T.STYLE_NAMES])
        P = ["styles", "$style"]
        self._f(f, "Font", P + ["font"], "font", tip="Empty = the rulebook font chosen under Page")
        self._f(f, "Size (× base size)", P + ["size"], "float", lo=0.3, hi=8, step=0.05)
        self._f(f, "Weight", P + ["weight"], "enum", choices=[(w, w.title()) for w in T.WEIGHTS])
        self._f(f, "Italic", P + ["italic"], "bool"); self._f(f, "Uppercase", P + ["upper"], "bool")
        self._f(f, "Colour", P + ["color"], "color")
        self._f(f, "Alignment", P + ["align"], "enum", choices=[(a, a.title()) for a in T.ALIGNS])
        self._f(f, "Line spacing", P + ["line_height"], "float", lo=0.8, hi=3, step=0.05)
        self._f(f, "Space before", P + ["before"], "float", lo=0, hi=60, suffix=" mm")
        self._f(f, "Space after", P + ["after"], "float", lo=0, hi=60, suffix=" mm")
        self._f(f, "Letter spacing", P + ["letter_spacing"], "float", lo=-1, hi=5, step=0.05, suffix=" mm")
        self._f(f, "Indent", P + ["indent"], "float", lo=0, hi=60, suffix=" mm")
        self._f(f, "Background", P + ["bg"], "color"); self._f(f, "Background padding", P + ["bg_pad"], "float", lo=0, hi=20, suffix=" mm")
        self._f(f, "Rule below", P + ["rule"], "enum", choices=[(r, r.title()) for r in T.RULES])
        self._f(f, "Rule colour", P + ["rule_color"], "color"); self._f(f, "Rule thickness", P + ["rule_w"], "float", lo=0.05, hi=3, suffix=" mm")

    def _callouts(self):
        f = self._tab("Callouts")
        self._selector(f, "Box", "callout", [(k, k.title()) for k in T.CALLOUT_KINDS])
        P = ["callouts", "$callout"]
        self._f(f, "Default title", P + ["title"], "text", tip="Shown when the box has no title of its own; empty = no title")
        self._f(f, "Background", P + ["bg"], "color"); self._f(f, "Border colour", P + ["border"], "color")
        self._f(f, "Border thickness", P + ["border_w"], "float", lo=0, hi=4, suffix=" mm")
        self._f(f, "Left accent colour", P + ["accent"], "color"); self._f(f, "Left accent width", P + ["accent_w"], "float", lo=0, hi=8, suffix=" mm")
        self._f(f, "Corner radius", P + ["radius"], "float", lo=0, hi=15, suffix=" mm"); self._f(f, "Padding", P + ["padding"], "float", lo=0, hi=20, suffix=" mm")
        self._f(f, "Icon", P + ["icon"], "icon"); self._f(f, "Icon colour", P + ["icon_color"], "color")
        self._f(f, "Space before box", P + ["margin_before"], "float", lo=0, hi=40, suffix=" mm"); self._f(f, "Space after box", P + ["margin_after"], "float", lo=0, hi=40, suffix=" mm")
        self._f(f, "Title colour", P + ["title_color"], "color"); self._f(f, "Body colour", P + ["body_color"], "color")
        f.addRow(QLabel("Title and body typography: Typography tab (Callout title / Callout body)."))

    def _media(self):
        f = self._tab("Images & tables")
        I = ["image"]
        self._f(f, "Image spacing", I + ["spacing"], "float", lo=0, hi=40, suffix=" mm"); self._f(f, "Group gap", I + ["group_gap"], "float", lo=0, hi=60, suffix=" mm")
        self._f(f, "Image alignment", I + ["align"], "enum", choices=[(a, a.title()) for a in T.HALIGN])
        self._f(f, "Image border", I + ["border"], "bool"); self._f(f, "Border colour", I + ["border_color"], "color"); self._f(f, "Border thickness", I + ["border_w"], "float", lo=0.05, hi=3, suffix=" mm")
        self._f(f, "Image shadow", I + ["shadow"], "bool"); self._f(f, "Shadow colour", I + ["shadow_color"], "color"); self._f(f, "Shadow offset", I + ["shadow_offset"], "float", lo=0, hi=6, suffix=" mm")
        self._f(f, "Fit picture rows to page width", I + ["fit_row"], "bool", tip="Rows of cards are scaled down, with their gaps and separators, to stay on one line (figure option: fit)")
        self._f(f, "Arrow colour", I + ["arrow_color"], "color"); self._f(f, "Caption gap", I + ["caption_gap"], "float", lo=0, hi=10, suffix=" mm")
        self._f(f, "Space before figure", I + ["before"], "float", lo=0, hi=40, suffix=" mm"); self._f(f, "Space after figure", I + ["after"], "float", lo=0, hi=40, suffix=" mm")
        self._f(f, "Warn if pictures shrink below", I + ["min_width"], "float", lo=0, hi=60, suffix=" mm", tip="0 = no warning")
        self._f(f, "Highlight colour", I + ["highlight_color"], "color")
        f.addRow(QLabel("Tables"))
        t = ["table"]
        self._f(f, "Space before table", t + ["before"], "float", lo=0, hi=40, suffix=" mm"); self._f(f, "Space after table", t + ["after"], "float", lo=0, hi=40, suffix=" mm")
        self._f(f, "Header background", t + ["head_bg"], "color"); self._f(f, "Header text", t + ["head_color"], "color")
        self._f(f, "Row background", t + ["row_bg"], "color"); self._f(f, "Alternate rows", t + ["alt_bg"], "color")
        self._f(f, "Border colour", t + ["border_color"], "color"); self._f(f, "Border thickness", t + ["border_w"], "float", lo=0, hi=3, suffix=" mm")
        self._f(f, "Cell padding", t + ["padding"], "float", lo=0, hi=10, suffix=" mm")
        self._f(f, "Horizontal align", t + ["halign"], "enum", choices=[(a, a.title()) for a in T.HALIGN]); self._f(f, "Vertical align", t + ["valign"], "enum", choices=[(a, a.title()) for a in T.VALIGN])
        self._f(f, "Repeat header on new page", t + ["repeat_header"], "bool"); self._f(f, "Outer border", t + ["outer_border"], "bool"); self._f(f, "Vertical lines", t + ["inner_vertical"], "bool")
        self._f(f, "Corner radius", t + ["radius"], "float", lo=0, hi=10, suffix=" mm")
        f.addRow(QLabel("Layout"))
        L = ["layout"]
        self._f(f, "Column gap", L + ["column_gap"], "float", lo=0, hi=40, suffix=" mm")
        self._f(f, "Space before columns", L + ["column_before"], "float", lo=0, hi=40, suffix=" mm"); self._f(f, "Space after columns", L + ["column_after"], "float", lo=0, hi=40, suffix=" mm")
        self._f(f, "Separator (---)", L + ["separator"], "enum", choices=[("line", "Line"), ("double", "Double line"), ("ornament", "Ornament"), ("none", "None")])
        self._f(f, "Separator colour", L + ["separator_color"], "color"); self._f(f, "Separator thickness", L + ["separator_w"], "float", lo=0.05, hi=3, suffix=" mm")
        self._f(f, "Keep boxes together up to", L + ["keep_fraction"], "float", lo=0.1, hi=1, step=0.05, tip="Callouts, columns and tables smaller than this fraction of the page move to the next page instead of splitting")
        self._f(f, "Min. lines at split", L + ["min_lines"], "float", lo=1, hi=5, step=1, dec=0, tip="Widow/orphan control for paragraphs")

    def _pages(self):
        f = self._tab("Pages & cover")
        for title, base, extra in (("Regular pages", ["page"], True), ("First page after the cover", ["page", "first"], False), ("Cover page", ["cover"], False)):
            f.addRow(QLabel(f"<b>{title}</b>"))
            self._f(f, "Background colour", base + ["bg_color"], "color")
            self._f(f, "Background image", base + ["bg_image"], "asset")
            self._f(f, "Texture", base + ["bg_texture"], "enum", choices=[("", "(inherit)")] + [(t, t.title()) for t in T.TEXTURES] if not extra else [(t, t.title()) for t in T.TEXTURES])
            self._f(f, "Opacity", base + ["bg_opacity"], "float", lo=0, hi=1, step=0.05)
            if base != ["page", "first"]: self._f(f, "Image fit", base + ["bg_fit"], "enum", choices=[(a, a.title()) for a in T.BG_FITS])
        self._f(f, "Cover content position", ["cover", "valign"], "enum", choices=[(a, a.title()) for a in T.VALIGN])
        self._f(f, "Cover inner margin", ["cover", "extra_margin"], "float", lo=0, hi=40, suffix=" mm")
        self._f(f, "Header/footer on cover", ["cover", "show_chrome"], "bool")
        self._f(f, "Extra page margin", ["layout", "extra_margin"], "float", lo=0, hi=30, suffix=" mm", tip="Added to the page margin of the Page section by this theme")
        for title, base in (("Page border", ["page", "border"]), ("Cover border", ["cover", "border"])):
            f.addRow(QLabel(f"<b>{title}</b>"))
            self._f(f, "Show", base + ["enabled"], "bool"); self._f(f, "Colour", base + ["color"], "color")
            self._f(f, "Thickness", base + ["width"], "float", lo=0.05, hi=5, suffix=" mm"); self._f(f, "Inset from edge", base + ["inset"], "float", lo=0, hi=40, suffix=" mm")
            self._f(f, "Corner radius", base + ["radius"], "float", lo=0, hi=20, suffix=" mm")
            self._f(f, "Line style", base + ["style"], "enum", choices=[("solid", "Single"), ("double", "Double")])

    def _chrome(self):
        f = self._tab("Header, footer, numbers")
        for zone in ("header", "footer"):
            f.addRow(QLabel(f"<b>{zone.title()}</b>  (use {{n}} {{total}} {{title}})"))
            for side in ("left", "center", "right"): self._f(f, side.title(), [zone, side], "text")
            self._f(f, "Rule line", [zone, "rule"], "bool"); self._f(f, "Rule colour", [zone, "rule_color"], "color")
        f.addRow(QLabel("<b>Page numbers</b>"))
        self._f(f, "Enabled", ["page_number", "enabled"], "bool")
        self._f(f, "Position", ["page_number", "position"], "enum", choices=[(p, p.replace("-", " ").title()) for p in T.POSITIONS])
        self._f(f, "Format", ["page_number", "format"], "text", tip="e.g. {n}  or  Page {n} of {total}")
        self._f(f, "Hide on cover", ["page_number", "skip_cover"], "bool")
        f.addRow(QLabel("Header and footer typography: Typography tab."))

    # ------------------------------------------------------------------ data flow
    def set_theme(self, theme):
        self.theme = copy.deepcopy(theme); self.refresh()

    def refresh(self):
        self._loading = True
        for fld in self.fields: fld.load(self.theme)
        self._loading = False

    def _edited(self, *_):
        if self._loading: return
        fld = self.sender_field()
        if fld is None:
            for f in self.fields: _set(self.theme, f.full_path(), f.read())
        else: _set(self.theme, fld.full_path(), fld.read())
        self.changed.emit()

    def sender_field(self):
        s = self.sender()
        for f in self.fields:
            if f.w is s: return f
            if f.kind == "font" and s is f.w.lineEdit(): return f
        return None

    def _pick_asset(self, btn):
        proj = self.pg()
        p, _ = QFileDialog.getOpenFileName(self, "Background image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not p: return
        h = proj.add_asset_file(p); btn.setProperty("hash", h); btn.setText("image " + h[:8]); self._edited()
