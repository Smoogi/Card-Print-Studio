"""Deck Manager workspace."""
from __future__ import annotations

import os

from PySide6.QtCore import (QItemSelectionModel, QAbstractTableModel, QModelIndex, QSortFilterProxyModel, QTimer, Qt, Signal, QSize, QMimeData)
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QRadioButton, QSplitter, QTabWidget, QTableView, QTableWidget, QTableWidgetItem, QToolButton,
                               QToolBar, QVBoxLayout, QWidget, QSpinBox, QScrollArea)

from .. import deck as D
from ..model import Card, Design, Layer, SIZE_PRESETS, CUSTOM_SIZE, Variant, new_id
from .common import dspin, ispin, run_with_progress, FlowLayout, compact
from .thumbs import ThumbCache

COLS = ["", "Card", "Name", "Qty", "Group", "Value", "Role", "Size (mm)", "Back", "Ver", "Notes"]


def size_label(c): return f"{c.width:g} x {c.height:g}"


class DeckModel(QAbstractTableModel):
    def __init__(self, win):
        super().__init__()
        self.win = win

    @property
    def project(self): return self.win.project

    @property
    def deck(self): return self.win.deck()

    rows = ()

    @staticmethod
    def _build_rows(deck):
        """One row per card, followed by one child row per variant (variants are shown grouped below their card)."""
        out = []
        if deck is not None:
            for c in deck.cards:
                out.append((c, None))
                out.extend((c, v) for v in c.variants)
        return out

    @staticmethod
    def _sig(rows):
        return tuple((c.id, v.id if v else "") for c, v in rows)

    def parent_row(self, card):
        for i, (c, v) in enumerate(self.rows):
            if v is None and c is card: return i
        return -1

    def reset_rows(self):
        self.beginResetModel(); self.rows = self._build_rows(self.deck); self.endResetModel()

    def rowCount(self, parent=QModelIndex()): return 0 if parent.isValid() else len(self.rows)

    def refresh(self):
        """Content changed. Never emit layoutChanged without layoutAboutToBeChanged (corrupts the sort proxy and crashes Qt):
        a changed row structure is a model reset, anything else a plain dataChanged over all cells."""
        new = self._build_rows(self.deck)
        if self._sig(new) != self._sig(self.rows):
            self.beginResetModel(); self.rows = new; self.endResetModel(); return True
        self.rows = new
        if new:
            self.dataChanged.emit(self.index(0, 0), self.index(len(new) - 1, self.columnCount() - 1))
        return False

    def columnCount(self, parent=QModelIndex()): return len(COLS)

    def headerData(self, s, o, role=Qt.DisplayRole):
        if o == Qt.Horizontal and role == Qt.DisplayRole: return COLS[s]

    def back_label(self, c):
        m = c.back_mode
        if m == "none": return "single-sided"
        if m == "blank": return "blank"
        if m == "design":
            d = self.project.data.designs.get(c.back); return f"own: {d.name}" if d else "own: (missing)"
        if c.group in self.deck.group_backs:
            did = self.deck.group_backs[c.group]; d = self.project.data.designs.get(did)
            return f"group: {d.name}" if d else "group: blank"
        d = self.project.data.designs.get(self.deck.global_back)
        return f"global: {d.name}" if d else "global: blank"

    def variant_data(self, c, v, col, role):
        if role == Qt.UserRole: return c
        if role == Qt.DecorationRole and col == 1:
            pm = self.win.thumbs.get(c, v.front or c.front)
            return QIcon(pm) if pm is not None and not pm.isNull() else None          # an icon is scaled to the row, a pixmap is cropped
        if role in (Qt.DisplayRole, Qt.EditRole):
            if col == 2: return ("\u21b3  " + (v.label or "variant")) if role == Qt.DisplayRole else v.label
            if col == 3: return v.quantity
            if col == 8:
                d = self.project.data.designs.get(v.front or c.front); return f"front: {d.name}" if d else ""
        if role == Qt.ForegroundRole: return QBrush(QColor(150, 175, 215))
        if role == Qt.BackgroundRole: return QBrush(QColor(110, 140, 200, 28))
        if role == Qt.TextAlignmentRole and col == 3: return int(Qt.AlignCenter)
        return None

    def data(self, idx, role=Qt.DisplayRole):
        if idx.row() >= len(self.rows): return None
        c, v = self.rows[idx.row()]; col = idx.column()
        if v is not None: return self.variant_data(c, v, col, role)
        if role == Qt.UserRole: return c
        if role == Qt.CheckStateRole and col == 0:
            return Qt.Checked if c.enabled else Qt.Unchecked
        if role == Qt.DecorationRole and col == 1:
            pm = self.win.thumbs.get(c)
            return QIcon(pm) if pm is not None and not pm.isNull() else None          # an icon is scaled to the row, a pixmap is cropped
        if role in (Qt.DisplayRole, Qt.EditRole):
            if col == 2: return c.name + (f"  [{len(c.variants)} variants]" if c.variants else "")
            if col == 3: return D.card_total_quantity(c) if role == Qt.DisplayRole else c.quantity
            if col == 4: return c.group
            if col == 5: return c.value
            if col == 6: return c.role
            if col == 7: return size_label(c)
            if col == 8: return self.back_label(c)
            if col == 9: return c.version
            if col == 10: return c.notes.replace("\n", " ")
        if role == Qt.ForegroundRole and not c.enabled:
            return QBrush(QColor(140, 140, 140))
        if role == Qt.TextAlignmentRole and col in (3,):
            return int(Qt.AlignCenter)
        return None

    def flags(self, idx):
        f = Qt.ItemIsSelectable | Qt.ItemIsEnabled
        col = idx.column()
        if idx.row() < len(self.rows) and self.rows[idx.row()][1] is not None:
            return f | (Qt.ItemIsEditable if col in (2, 3) else Qt.NoItemFlags)
        if col == 0: f |= Qt.ItemIsUserCheckable
        if col in (2, 3, 4, 5, 6, 9, 10): f |= Qt.ItemIsEditable
        return f

    def setData(self, idx, value, role=Qt.EditRole):
        c, v = self.rows[idx.row()]; col = idx.column()
        if v is not None:
            if role != Qt.EditRole: return False
            if col == 2: v.label = str(value)
            elif col == 3:
                try: v.quantity = max(0, int(value))
                except ValueError: return False
            else: return False
            self.project.touch(); self.dataChanged.emit(idx, idx); self.win.deckEdited.emit()
            return True
        if col == 0 and role == Qt.CheckStateRole:
            c.enabled = (value == Qt.Checked or value == 2)
        elif role == Qt.EditRole:
            if col == 2: c.name = str(value)
            elif col == 3:
                try: q = max(0, int(value))
                except ValueError: return False
                if c.variants:
                    c.variants[0].quantity = q
                else:
                    c.quantity = q
            elif col == 4: c.group = str(value)
            elif col == 5: c.value = str(value)
            elif col == 6: c.role = str(value)
            elif col == 9: c.version = str(value)
            elif col == 10: c.notes = str(value)
            else: return False
        else:
            return False
        self.project.touch(); self.dataChanged.emit(idx, idx); self.win.deckEdited.emit()
        return True


class FilterProxy(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.text = ""; self.group = ""; self.show_disabled = True

    def set_filters(self, text, group, show_disabled):
        self.text, self.group, self.show_disabled = text.lower(), group, show_disabled
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        c = self.sourceModel().rows[row][0]
        if not self.show_disabled and not c.enabled: return False
        if self.group and c.group != self.group: return False
        if self.text:
            hay = " ".join([c.name, c.group, c.value, c.role, c.character, c.effect, c.notes, c.number]).lower()
            if self.text not in hay: return False
        return True

    def lessThan(self, a, b):
        m = self.sourceModel()
        (ca, va), (cb, vb) = m.rows[a.row()], m.rows[b.row()]
        col = a.column()
        if ca is cb:                       # a card and its variants always stay together, parent first, variants in order
            key = lambda v: -1 if v is None else ca.variants.index(v)
            r = key(va) < key(vb)
            return (not r and key(va) != key(vb)) if self.sortOrder() == Qt.DescendingOrder else r
        a, b = m.index(m.parent_row(ca), col), m.index(m.parent_row(cb), col)      # compare the cards, not the variant rows
        if col == 3: return D.card_total_quantity(ca) < D.card_total_quantity(cb)
        if col == 5:
            try: return float(ca.value) < float(cb.value)
            except ValueError: pass
        return str(a.data(Qt.DisplayRole)).lower() < str(b.data(Qt.DisplayRole)).lower()


class DesignPicker(QDialog):
    """Pick one of the project's designs (e.g. a card back) or import an image."""

    def __init__(self, win, title="Choose design", kinds=None):
        super().__init__(win)
        self.win = win; self.setWindowTitle(title); self.choice = None
        lay = QVBoxLayout(self)
        self.list = QListWidget(); self.list.setViewMode(QListWidget.IconMode); self.list.setIconSize(QSize(70, 98))
        self.list.setResizeMode(QListWidget.Adjust); self.list.setMinimumSize(520, 340); self.list.setSpacing(6)
        proj = win.project
        from ..render import ImageCache, RenderContext, render_to_image
        cache = ImageCache(proj)
        for d in proj.data.designs.values():
            if kinds and d.kind not in kinds: continue
            it = QListWidgetItem(d.name); it.setData(Qt.UserRole, d.id)
            try:
                img = render_to_image(d, RenderContext(proj, cache, preview=True), 25.4 * 98 / d.height, round_corners=True)
                it.setIcon(QIcon(QPixmap.fromImage(img)))
            except Exception:
                pass
            self.list.addItem(it)
        lay.addWidget(self.list)
        row = QHBoxLayout()
        b1 = QPushButton("Import image as new design…"); b2 = QPushButton("New blank design")
        b1.clicked.connect(self._import); b2.clicked.connect(self._blank)
        row.addWidget(b1); row.addWidget(b2); row.addStretch(); lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        lay.addWidget(bb); self.list.itemDoubleClicked.connect(lambda *_: self._ok())

    def _ok(self):
        it = self.list.currentItem()
        if it: self.choice = it.data(Qt.UserRole); self.accept()

    def _import(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        if p:
            card = getattr(self, "like", None)
            w, h, r = (card.width, card.height, card.radius) if card else (63.5, 88.9, 3.0)
            d = D.make_image_design(self.win.project, p, w, h, r); d.kind = "back"; d.name = os.path.splitext(os.path.basename(p))[0] + " (back)"
            self.choice = d.id; self.accept()

    def _blank(self):
        card = getattr(self, "like", None)
        w, h, r = (card.width, card.height, card.radius) if card else (63.5, 88.9, 3.0)
        d = Design(name="New back", width=w, height=h, radius=r, kind="back", background="#2a3a6a")
        self.win.project.data.designs[d.id] = d; self.choice = d.id; self.accept()


class DeckManager(QWidget):
    deckEdited = Signal()
    editRequested = Signal(str, str, str)       # card id, side ('front'|'back'), variant id
    printSelectionRequested = Signal(list)
    saveTemplateRequested = Signal(str)
    compareRequested = Signal(str)

    def __init__(self, mainwin):
        super().__init__()
        self.mw = mainwin
        self.thumbs = ThumbCache(mainwin.project, 96, self)
        self.thumbs.ready.connect(lambda: self.table.viewport().update())
        self.model = DeckModel(self)
        self.proxy = FilterProxy(); self.proxy.setSourceModel(self.model)
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.top = FlowLayout(); self.top.setContentsMargins(6, 4, 6, 2); lay.addLayout(self.top)
        self._actions()
        split = QSplitter(Qt.Horizontal); lay.addWidget(split, 1)
        self.table = QTableView(); self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows); self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSortingEnabled(True); self._set_rows(self.mw.settings.value("large_rows", False, bool))
        self.table.verticalHeader().hide(); self.table.setAlternatingRowColors(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu); self.table.customContextMenuRequested.connect(self._ctx)
        self.table.doubleClicked.connect(self._double_clicked)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed | QAbstractItemView.AnyKeyPressed)
        h = self.table.horizontalHeader(); h.setStretchLastSection(True)
        for i, w in enumerate((26, 66, 190, 44, 90, 50, 90, 80, 150, 40, 150)):
            self.table.setColumnWidth(i, w)
        self.table.selectionModel().selectionChanged.connect(self._sel_changed)
        # print column: a master checkbox for every card in view, plus bulk actions for the highlighted rows
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0); ll.setSpacing(2)
        bar = FlowLayout(); bar.setContentsMargins(6, 3, 6, 0)
        self.chk_all = QCheckBox("Print: all shown cards"); self.chk_all.setTristate(True)
        self.chk_all.setToolTip("Tick or untick every card in the list (only those matching the search and group filter)")
        self.chk_all.clicked.connect(self._toggle_all)
        bar.addWidget(self.chk_all)
        for text, fn, tip in (("Tick selected", lambda: self.set_enabled(self.selected_cards(), True), "Print the highlighted cards"),
                              ("Untick selected", lambda: self.set_enabled(self.selected_cards(), False), "Do not print the highlighted cards"),
                              ("Only selected", self.enable_only_selected, "Tick the highlighted cards and untick every other card in the deck"),
                              ("Invert", self.invert_enabled, "Swap ticked and unticked for every shown card"),
                              ("Highlight all", self.table.selectAll, "Highlight every shown row (Ctrl+A)"),
                              ("Delete ticked…", self.delete_ticked, "Delete every ticked card shown in the list (asks first)")):
            b = QPushButton(text); b.setToolTip(tip); b.clicked.connect(lambda _=False, f=fn: f()); bar.addWidget(b)
        QShortcut(QKeySequence.Delete, self.table, activated=self.delete_selected, context=Qt.WidgetShortcut)
        ll.addLayout(bar); ll.addWidget(self.table, 1)
        split.addWidget(left)
        self.side = self._build_side(); compact(self.side); self.side.setMinimumWidth(250); split.addWidget(self.side); split.setStretchFactor(0, 3); split.setStretchFactor(1, 1)
        self.status = QLabel(); self.status.setContentsMargins(6, 2, 6, 2); lay.addWidget(self.status)
        self._stat_timer = QTimer(self); self._stat_timer.setSingleShot(True); self._stat_timer.setInterval(250)
        self._stat_timer.timeout.connect(self._update_stats)
        self.deckEdited.connect(lambda: self._stat_timer.start())
        self.deckEdited.connect(self._sync_all_box)
        QShortcut(QKeySequence(Qt.Key_Space), self.table, activated=self.toggle_selected, context=Qt.WidgetShortcut)
        self._current = None
        self._loading = False

    # ------------------------------------------------------------------ helpers
    @property
    def project(self): return self.mw.project

    def deck(self): return self.mw.current_deck()

    def reload(self):
        self.thumbs.set_project(self.mw.project)
        self.model.reset_rows()
        groups = sorted({c.group for c in self.deck().cards if c.group})
        cur = self.group_filter.currentText()
        self.group_filter.blockSignals(True); self.group_filter.clear(); self.group_filter.addItem("")
        self.group_filter.addItems(groups); self.group_filter.setCurrentText(cur if cur in groups else ""); self.group_filter.blockSignals(False)
        self._update_stats(); self._fill_deck_tab(); self._sync_all_box()
        self._sel_changed()

    def refresh_rows(self):
        keep = [c.id for c in self.selected_cards()]
        if self.model.refresh() and keep:                       # structure changed (variant added/removed): keep the selection
            sm = self.table.selectionModel(); sm.blockSignals(True)
            for r, (c, v) in enumerate(self.model.rows):
                if v is None and c.id in keep:
                    ix = self.proxy.mapFromSource(self.model.index(r, 0))
                    if ix.isValid(): self.table.selectionModel().select(ix, QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
            sm.blockSignals(False)
        self.table.viewport().update(); self._update_stats()

    def selected_cards(self):
        rows = sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})
        out, seen = [], set()
        for r in rows:
            if r < len(self.model.rows):
                c = self.model.rows[r][0]
                if c.id not in seen: seen.add(c.id); out.append(c)
        return out

    def shown_cards(self):
        """Cards currently listed (search and group filter applied)."""
        out, seen = [], set()
        for r in range(self.proxy.rowCount()):
            c = self.model.rows[self.proxy.mapToSource(self.proxy.index(r, 0)).row()][0]
            if c.id not in seen: seen.add(c.id); out.append(c)
        return out

    def set_enabled(self, cards, value):
        changed = [c for c in cards if c.enabled != value]
        if not changed: self._sync_all_box(); return
        for c in changed: c.enabled = value
        self._after_enable()

    def _after_enable(self):
        self.project.touch(); self.refresh_rows(); self.proxy.invalidate()
        self.deckEdited.emit(); self._sync_all_box(); self._sel_changed()

    def _toggle_all(self, *_):
        cards = self.shown_cards()
        self.set_enabled(cards, not all(c.enabled for c in cards))        # mixed or empty -> tick all; all ticked -> untick all

    def toggle_selected(self):
        cards = self.selected_cards()
        if cards: self.set_enabled(cards, not all(c.enabled for c in cards))

    def enable_only_selected(self):
        keep = {c.id for c in self.selected_cards()}
        if not keep: return
        for c in self.deck().cards: c.enabled = c.id in keep
        self._after_enable()

    def invert_enabled(self):
        cards = self.shown_cards()
        for c in cards: c.enabled = not c.enabled
        if cards: self._after_enable()

    def _sync_all_box(self):
        cards = self.shown_cards(); n = sum(1 for c in cards if c.enabled)
        self.chk_all.blockSignals(True)
        self.chk_all.setCheckState(Qt.Unchecked if not n else (Qt.Checked if n == len(cards) else Qt.PartiallyChecked))
        self.chk_all.setText(f"Print: all shown cards ({n}/{len(cards)})")
        self.chk_all.blockSignals(False)

    def selected_variant(self):
        """Variant of the single selected variant row, if a variant row (not a card row) is the current one."""
        ix = self.table.currentIndex()
        if not ix.isValid() or not self.table.selectionModel().isRowSelected(ix.row(), ix.parent()): return None
        r = self.proxy.mapToSource(ix).row()
        return self.model.rows[r][1] if r < len(self.model.rows) else None

    def _act(self, text, fn, tip=None, menu=None):
        a = QAction(text, self); a.triggered.connect(lambda *_: fn())
        if tip: a.setToolTip(tip)
        if menu is not None: menu.addAction(a)
        else:
            b = QToolButton(); b.setDefaultAction(a); b.setAutoRaise(True); self.top.addWidget(b)
        return a

    def _menu(self, text, tip):
        b = QToolButton(); b.setText(text); b.setToolTip(tip); b.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(b); m.setToolTipsVisible(True); b.setMenu(m); self.top.addWidget(b)
        return m

    def _actions(self):
        self.search = QLineEdit(); self.search.setPlaceholderText("Search…"); self.search.setClearButtonEnabled(True); self.search.setFixedWidth(170)
        self.group_filter = QComboBox(); self.group_filter.setMinimumWidth(100); self.group_filter.setToolTip("Filter by group")
        for w in (self.search, self.group_filter): self.top.addWidget(w)
        self._act("New card", self.new_card)
        self._act("Duplicate", lambda: self.duplicate(True), tip="Duplicate selected cards including independent design copies")
        self._act("Delete", self.delete_selected)
        self._act("Set qty…", self.bulk_quantity)
        self._act("Set group…", self.bulk_group)
        self._act("Gallery…", self.show_gallery, "See the listed cards side by side as a grid (follows the search and group filter)")
        self._act("3D view…", self.show_3d, "Turn the selected cards around and see how they stack")
        m = self.import_menu = self._menu("Import", "Bring cards in from pictures or tables")
        self._act("Images…", self.import_images, "Import one or more image files as cards", m)
        self._act("Folder of images…", self.import_folder, "Import every image of a folder", m)
        m.addSeparator()
        self._act("Data table (CSV/JSON)…", self.import_data, "Creates decks and cards, maps columns, generates layouts and backs", m)
        self._act("CSV into this deck…", self.csv_import, None, m)
        self._act("Workbook (.xlsx)…", self.import_workbook, "An edited workbook from Export > All decks: each sheet updates the deck of the same name, new rows become new cards, new sheets become new decks", m)
        m = self.export_menu = self._menu("Export", "Save the card list as a table")
        self._act("This deck as CSV…", self.csv_export, None, m)
        self._act("All decks as workbook (.xlsx)…", self.export_workbook, "One Excel workbook: every deck on its own sheet, one row per card, plus a column for every text layer so the card text can be edited in a spreadsheet", m)
        self.show_disabled = QCheckBox("Show disabled"); self.show_disabled.setChecked(True); self.top.addWidget(self.show_disabled)
        self.large_rows = QCheckBox("Large pictures"); self.large_rows.setChecked(self.mw.settings.value("large_rows", False, bool)); self.top.addWidget(self.large_rows)
        self.large_rows.toggled.connect(self._rows_toggled)
        self.search.textChanged.connect(self._filter); self.group_filter.currentTextChanged.connect(self._filter); self.show_disabled.toggled.connect(self._filter)

    def _set_rows(self, large):
        w, h = (60, 84) if large else (29, 40)
        self.table.setIconSize(QSize(w, h)); vh = self.table.verticalHeader(); vh.setMinimumSectionSize(20); vh.setDefaultSectionSize(h + 4)

    def _rows_toggled(self, on):
        self.mw.settings.setValue("large_rows", on); self._set_rows(on)

    def _filter(self, *_):
        self.proxy.set_filters(self.search.text(), self.group_filter.currentText(), self.show_disabled.isChecked())
        self._sync_all_box()

    # ------------------------------------------------------------------ side panel
    def _build_side(self):
        tabs = QTabWidget()
        # --- card tab
        w = QWidget(); f = QFormLayout(w); f.setContentsMargins(6, 6, 6, 6)
        self.f_name = QLineEdit(); self.f_char = QLineEdit(); self.f_role = QLineEdit(); self.f_value = QLineEdit(); self.f_number = QLineEdit()
        self.f_group = QComboBox(); self.f_group.setEditable(True)
        self.f_effect = QPlainTextEdit(); self.f_effect.setMaximumHeight(60); self.f_flavor = QPlainTextEdit(); self.f_flavor.setMaximumHeight(44)
        self.f_notes = QPlainTextEdit(); self.f_notes.setMaximumHeight(44)
        self.f_play = QPlainTextEdit(); self.f_play.setMaximumHeight(44); self.f_bal = QPlainTextEdit(); self.f_bal.setMaximumHeight(44)
        self.f_ver = QLineEdit(); self.f_kind = QComboBox(); self.f_kind.addItems(["card", "reference", "rules"])
        self.f_qty = ispin(0, 9999); self.f_enabled = QCheckBox("Enabled for printing")
        self.f_preset = QComboBox(); self.f_preset.addItems(list(SIZE_PRESETS) + [CUSTOM_SIZE])
        self.f_w = dspin(5, 500, 0.5, 2, " mm"); self.f_h = dspin(5, 500, 0.5, 2, " mm"); self.f_r = dspin(0, 50, 0.25, 2, " mm")
        for lab, wd in (("Name", self.f_name), ("Character", self.f_char), ("Role", self.f_role), ("Value", self.f_value), ("Number", self.f_number),
                        ("Group", self.f_group), ("Quantity", self.f_qty), ("", self.f_enabled), ("Kind", self.f_kind), ("Effect", self.f_effect),
                        ("Flavor", self.f_flavor), ("Notes", self.f_notes), ("Playtest", self.f_play), ("Balance", self.f_bal), ("Version", self.f_ver),
                        ("Size preset", self.f_preset), ("Width", self.f_w), ("Height", self.f_h), ("Corner radius", self.f_r)):
            f.addRow(lab, wd)
        btn = QHBoxLayout()
        for t, s in (("Edit front", "front"), ("Edit back", "back")):
            b = QPushButton(t); b.clicked.connect(lambda _=False, s=s: self._edit_selected(s)); btn.addWidget(b)
        f.addRow(btn)
        sa = QScrollArea(); sa.setWidgetResizable(True); sa.setWidget(w); tabs.addTab(sa, "Card")
        for wd, key in ((self.f_name, "name"), (self.f_char, "character"), (self.f_role, "role"), (self.f_value, "value"), (self.f_number, "number"),
                        (self.f_ver, "version")):
            wd.editingFinished.connect(lambda wd=wd, key=key: self._set_attr(key, wd.text()))
        for wd, key in ((self.f_effect, "effect"), (self.f_flavor, "flavor"), (self.f_notes, "notes"), (self.f_play, "playtest_notes"), (self.f_bal, "balance_notes")):
            wd.textChanged.connect(lambda wd=wd, key=key: self._set_attr(key, wd.toPlainText()))
        self.f_group.currentTextChanged.connect(lambda t: self._set_attr("group", t))
        self.f_kind.currentTextChanged.connect(lambda t: self._set_attr("kind", t))
        self.f_qty.valueChanged.connect(self._set_qty); self.f_enabled.toggled.connect(lambda v: self._set_attr("enabled", v))
        self.f_preset.activated.connect(self._preset)
        for wd, key in ((self.f_w, "width"), (self.f_h, "height"), (self.f_r, "radius")):
            wd.valueChanged.connect(lambda v, key=key: self._set_size(key, v))
        # --- variants tab
        vw = QWidget(); vl = QVBoxLayout(vw)
        vl.addWidget(QLabel("Alternate artwork: the card keeps one logical identity; each variant has its own front and quantity."))
        self.var_table = QTableWidget(0, 3); self.var_table.setHorizontalHeaderLabels(["Label", "Qty", "Front design"])
        self.var_table.horizontalHeader().setStretchLastSection(True); vl.addWidget(self.var_table)
        r = QHBoxLayout()
        for t, fn in (("Add variant (copy front)", self.add_variant), ("Add variant from image…", self.add_variant_image), ("Remove", self.remove_variant),
                      ("Edit variant", self.edit_variant)):
            b = QPushButton(t); b.clicked.connect(fn); r.addWidget(b)
        vl.addLayout(r); tabs.addTab(vw, "Variants")
        self.var_table.itemChanged.connect(self._var_item_changed)
        # --- back tab
        bw = QWidget(); bl = QVBoxLayout(bw)
        self.back_group = [QRadioButton("Inherit (group back or global back)"), QRadioButton("Individual back design"),
                           QRadioButton("Blank back"), QRadioButton("Single-sided (no back)")]
        for i, rb in enumerate(self.back_group):
            bl.addWidget(rb); rb.toggled.connect(lambda v, i=i: v and self._back_mode(i))
        self.back_name = QLabel(""); bl.addWidget(self.back_name)
        b = QPushButton("Choose individual back…"); b.clicked.connect(self.choose_individual_back); bl.addWidget(b)
        b2 = QPushButton("Make back independent (copy layers)"); b2.clicked.connect(self.copy_back_independent); bl.addWidget(b2)
        bl.addStretch(); tabs.addTab(bw, "Back")
        # --- deck tab
        dw = QWidget(); dl = QVBoxLayout(dw)
        self.global_back_label = QLabel(); dl.addWidget(self.global_back_label)
        b3 = QPushButton("Choose global back…"); b3.clicked.connect(self.choose_global_back); dl.addWidget(b3)
        b3b = QPushButton("Edit global back"); b3b.clicked.connect(lambda: self.editRequested.emit("__global__", "back", "")); dl.addWidget(b3b)
        dl.addWidget(QLabel("Group backs:"))
        self.gb_table = QTableWidget(0, 2); self.gb_table.setHorizontalHeaderLabels(["Group", "Back design"]); self.gb_table.horizontalHeader().setStretchLastSection(True)
        dl.addWidget(self.gb_table); b4 = QPushButton("Set back for selected group row…"); b4.clicked.connect(self.choose_group_back); dl.addWidget(b4)
        dl.addWidget(QLabel("Deck checks:")); self.warn_list = QListWidget(); dl.addWidget(self.warn_list, 1); tabs.addTab(dw, "Deck")
        return tabs

    # ------------------------------------------------------------------ selection / editing
    def _sel_changed(self, *_):
        cards = self.selected_cards()
        self._loading = True
        en = bool(cards)
        for wd in (self.f_name, self.f_char, self.f_role, self.f_value, self.f_number, self.f_group, self.f_effect, self.f_flavor, self.f_notes,
                   self.f_play, self.f_bal, self.f_ver, self.f_kind, self.f_qty, self.f_enabled, self.f_preset, self.f_w, self.f_h, self.f_r):
            wd.setEnabled(en)
        self._current = cards[0] if cards else None
        if cards:
            c = cards[0]
            self.f_name.setText(c.name); self.f_char.setText(c.character); self.f_role.setText(c.role); self.f_value.setText(c.value)
            self.f_number.setText(c.number); self.f_ver.setText(c.version)
            self.f_group.blockSignals(True); self.f_group.clear(); self.f_group.addItems(sorted({x.group for x in self.deck().cards if x.group}))
            self.f_group.setCurrentText(c.group); self.f_group.blockSignals(False)
            for wd, v in ((self.f_effect, c.effect), (self.f_flavor, c.flavor), (self.f_notes, c.notes), (self.f_play, c.playtest_notes), (self.f_bal, c.balance_notes)):
                wd.setPlainText(v)
            self.f_kind.setCurrentText(c.kind); self.f_qty.setValue(c.variants[0].quantity if c.variants else c.quantity)
            self.f_qty.setEnabled(not len(c.variants) > 1); self.f_enabled.setChecked(c.enabled)
            self.f_preset.setCurrentText(c.size_name if c.size_name in SIZE_PRESETS else CUSTOM_SIZE)
            self.f_w.setValue(c.width); self.f_h.setValue(c.height); self.f_r.setValue(c.radius)
            idx = {"inherit": 0, "design": 1, "blank": 2, "none": 3}[c.back_mode]
            for i, rb in enumerate(self.back_group):
                rb.blockSignals(True); rb.setChecked(i == idx); rb.blockSignals(False)
            self.back_name.setText("Back: " + self.model.back_label(c))
            self._fill_variants(c)
            v = self.selected_variant()
            if v is not None and v in c.variants:       # a variant row was clicked: show that variant in the side panel
                self.side.setCurrentIndex(1); self.var_table.selectRow(c.variants.index(v))
        else:
            self.var_table.setRowCount(0)
        self._loading = False

    def _set_attr(self, key, val):
        if self._loading or not self.selected_cards(): return
        for c in self.selected_cards():
            if getattr(c, key) != val: setattr(c, key, val)
        self.project.touch(); self.refresh_rows()
        self.deckEdited.emit()

    def _set_qty(self, v):
        if self._loading: return
        for c in self.selected_cards():
            if c.variants: c.variants[0].quantity = v
            else: c.quantity = v
        self.project.touch(); self.refresh_rows(); self.deckEdited.emit()

    def _preset(self, *_):
        name = self.f_preset.currentText()
        if name in SIZE_PRESETS and self.selected_cards():
            w, h, r = SIZE_PRESETS[name]
            for c in self.selected_cards():
                c.size_name, c.width, c.height, c.radius = name, w, h, r
                self._resize_designs(c)
            self._sel_changed(); self.refresh_rows(); self.project.touch(); self.deckEdited.emit()

    def _set_size(self, key, v):
        if self._loading: return
        for c in self.selected_cards():
            setattr(c, key, v); c.size_name = CUSTOM_SIZE if (c.width, c.height, c.radius) not in SIZE_PRESETS.values() else c.size_name
            self._resize_designs(c)
        self.project.touch(); self.refresh_rows(); self.deckEdited.emit()

    def _resize_designs(self, c):
        """Keep design canvases in sync with the physical card size. Layers are never rescaled silently."""
        dids = [c.front] + [v.front for v in c.variants] + ([c.back] if c.back_mode == "design" else [])
        for did in dids:
            d = self.project.data.designs.get(did)
            if d:
                d.width, d.height, d.radius = c.width, c.height, c.radius; self.project.bump(did)

    # ------------------------------------------------------------------ cards
    def new_card(self):
        deck = self.deck()
        name, ok = QInputDialog.getText(self, "New card", "Name:", text=f"Card {len(deck.cards) + 1}")
        if not ok: return
        w, h, r = SIZE_PRESETS["Poker"]
        d = Design(name=name, width=w, height=h, radius=r, background="#ffffff")
        self.project.data.designs[d.id] = d
        c = Card(name=name, width=w, height=h, radius=r, front=d.id); deck.cards.append(c)
        self.project.touch(); self.reload(); self.deckEdited.emit()
        self.editRequested.emit(c.id, "front", "")

    def import_images(self, paths=None):
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, "Import card images", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        if paths: self._do_import(paths)

    def import_folder(self):
        f = QFileDialog.getExistingDirectory(self, "Import folder of card images")
        if f:
            rec = QMessageBox.question(self, "Subfolders", "Include subfolders?") == QMessageBox.Yes
            self._do_import(D.collect_folder_images(f, rec))

    def _do_import(self, paths):
        if not paths:
            QMessageBox.information(self, "Import", "No images found."); return
        dlg = QDialog(self); dlg.setWindowTitle(f"Import {len(paths)} image(s)"); f = QFormLayout(dlg)
        size = QComboBox(); size.addItems(list(SIZE_PRESETS)); size.setCurrentText("Poker")
        qty = ispin(0, 999); qty.setValue(1)
        fit = QComboBox(); fit.addItems(["fill (crop to card)", "fit (letterbox)", "stretch (explicit)"])
        group = QLineEdit()
        bleed = dspin(0, 10, 0.5, 2, " mm"); bleed.setToolTip("Bleed already contained in the artwork around the trim size")
        for lab, w in (("Card size", size), ("Copies of each", qty), ("Artwork fit", fit), ("Group", group), ("Bleed in artwork", bleed)):
            f.addRow(lab, w)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel); bb.accepted.connect(dlg.accept); bb.rejected.connect(dlg.reject); f.addRow(bb)
        if dlg.exec() != QDialog.Accepted: return
        mode = ["fill", "fit", "stretch"][fit.currentIndex()]
        deck = self.deck(); sz = size.currentText(); q = qty.value(); g = group.text(); bl = bleed.value()

        def work(progress, cancel):
            return D.import_images(self.project, deck, paths, sz, q, g, mode,
                                   lambda i, n, m: progress(i / n, m), cancel, art_bleed=bl)

        def done(res, err):
            if err and err != "cancelled": QMessageBox.critical(self, "Import", err)
            self.reload(); self.deckEdited.emit()
        run_with_progress(self, "Importing images", work, done)

    def duplicate(self, designs=True):
        sel = self.selected_cards()
        for c in sel: D.duplicate_card(self.project, self.deck(), c, designs)
        self.reload(); self.deckEdited.emit()

    def delete_selected(self):
        self._delete(self.selected_cards(), "highlighted")

    def delete_ticked(self):
        self._delete([c for c in self.shown_cards() if c.enabled], "ticked")

    def _delete(self, cards, which):
        if not cards: return
        names = ", ".join(c.name for c in cards[:4]) + (f" and {len(cards) - 4} more" if len(cards) > 4 else "")
        msg = f"Delete {len(cards)} {which} card(s) from the deck?\n\n{names}\n\nThis cannot be undone here. Designs stay in the project."
        if QMessageBox.question(self, "Delete cards", msg, QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes: return
        ids = {c.id for c in cards}
        self.deck().cards[:] = [c for c in self.deck().cards if c.id not in ids]
        self.project.touch(); self.reload(); self.deckEdited.emit()

    def bulk_quantity(self):
        sel = self.selected_cards()
        if not sel: return
        v, ok = QInputDialog.getInt(self, "Set quantity", f"Copies for {len(sel)} selected card(s):", D.card_total_quantity(sel[0]), 0, 9999)
        if ok:
            for c in sel:
                if c.variants: c.variants[0].quantity = v
                else: c.quantity = v
            self.project.touch(); self.refresh_rows(); self.deckEdited.emit()

    def bulk_group(self):
        sel = self.selected_cards()
        if not sel: return
        v, ok = QInputDialog.getText(self, "Set group", "Group name:", text=sel[0].group)
        if ok:
            for c in sel: c.group = v
            self.project.touch(); self.reload(); self.deckEdited.emit()

    def import_data(self, path=None):
        from .importdlg import ImportDeckDialog
        dlg = ImportDeckDialog(self.mw, path)
        if dlg.exec() != QDialog.Accepted or dlg.report is None: return
        r = dlg.report
        names = list(r.decks)
        if names:
            ix = next((i for i, k in enumerate(self.project.data.decks) if k.name == names[0]), self.mw.deck_index)
            self.mw.deck_index = ix; self.mw._fill_deck_combo()
        self.reload(); self.deckEdited.emit()
        QMessageBox.information(self, "Import complete", f"{r.cards} cards ({r.copies} copies) in " + ", ".join(f"{k}: {n}" for k, n in r.decks.items())
                                + (f"\n\nWarnings:\n" + "\n".join(r.warnings[:15]) if r.warnings else ""))

    def csv_import(self):
        self.import_data(); return

    def _csv_import_plain(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import CSV", "", "CSV (*.csv *.txt)")
        if not p: return
        try:
            u, c, e = D.import_csv(self.project, self.deck(), p)
        except Exception as ex:
            QMessageBox.critical(self, "CSV import", str(ex)); return
        QMessageBox.information(self, "CSV import", f"Updated {u}, created {c}." + (f"\n\nProblems:\n" + "\n".join(e[:15]) if e else ""))
        self.reload(); self.deckEdited.emit()

    def export_workbook(self):
        from .. import dataexport as X
        p, _ = QFileDialog.getSaveFileName(self, "Export all decks", "decks.xlsx", "Excel workbook (*.xlsx)")
        if not p: return
        try:
            res = X.export_workbook(self.project, self.project.decks, p)
        except Exception as ex:
            QMessageBox.critical(self, "Export all decks", str(ex)); return
        QMessageBox.information(self, "Export all decks", f"{len(res)} deck(s) written, one sheet each:\n\n" + "\n".join(f"{k}: {v} card(s)" for k, v in res.items())
                                + "\n\nColumns 'layer:<name>' hold the text of each text layer. Edit them and use 'Import workbook…' to update the cards.")

    def import_workbook(self):
        from .. import dataexport as X
        p, _ = QFileDialog.getOpenFileName(self, "Import workbook", "", "Excel workbook (*.xlsx)")
        if not p: return
        try:
            u, c, e, m, made, same = X.import_workbook(self.project, p)
        except Exception as ex:
            QMessageBox.critical(self, "Import workbook", str(ex)); return
        msg = f"{u} card(s) updated, {c} created, {same} unchanged." + (f"\nNew deck(s): {', '.join(made)}" if made else "")
        QMessageBox.information(self, "Import workbook", msg + ("\n\nProblems:\n" + "\n".join(e[:15]) if e else ""))
        try: self.window()._fill_deck_combo()
        except Exception: pass
        self.reload(); self.deckEdited.emit()

    def csv_export(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export deck inventory", "deck.csv", "CSV (*.csv)")
        if p: D.export_csv(self.project, self.deck(), p)

    # ------------------------------------------------------------------ variants
    def _fill_variants(self, c):
        self.var_table.blockSignals(True); self.var_table.setRowCount(len(c.variants))
        for i, v in enumerate(c.variants):
            d = self.project.data.designs.get(v.front)
            self.var_table.setItem(i, 0, QTableWidgetItem(v.label)); self.var_table.setItem(i, 1, QTableWidgetItem(str(v.quantity)))
            it = QTableWidgetItem(d.name if d else "?"); it.setFlags(it.flags() & ~Qt.ItemIsEditable); self.var_table.setItem(i, 2, it)
        self.var_table.blockSignals(False)

    def _var_item_changed(self, it):
        c = self._current
        if not c or self._loading: return
        v = c.variants[it.row()]
        if it.column() == 0: v.label = it.text()
        elif it.column() == 1:
            try: v.quantity = max(0, int(it.text()))
            except ValueError: pass
        self.project.touch(); self.refresh_rows(); self.deckEdited.emit()

    def _ensure_variants(self, c):
        if not c.variants:
            c.variants = [Variant(label="Original", front=c.front, quantity=c.quantity)]

    def add_variant(self):
        c = self._current
        if not c: return
        self._ensure_variants(c)
        did = D.duplicate_design(self.project, c.variants[-1].front, " alt")
        c.variants.append(Variant(label=f"Alt {len(c.variants)}", front=did, quantity=1))
        self.project.touch(); self._sel_changed(); self.refresh_rows(); self.deckEdited.emit()

    def add_variant_image(self):
        c = self._current
        if not c: return
        p, _ = QFileDialog.getOpenFileName(self, "Alternate artwork", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        if not p: return
        self._ensure_variants(c)
        base = self.project.data.designs.get(c.variants[0].front)
        did = D.duplicate_design(self.project, c.variants[0].front, " alt")
        from .. import editing
        h = self.project.add_asset_file(p)
        editing.replace_artwork(self.project.data.designs[did], h)       # keeps the whole layout, swaps only the artwork
        c.variants.append(Variant(label=os.path.splitext(os.path.basename(p))[0], front=did, quantity=1))
        self.project.touch(); self._sel_changed(); self.refresh_rows(); self.deckEdited.emit()

    def remove_variant(self):
        c = self._current; r = self.var_table.currentRow()
        if not c or r < 0 or len(c.variants) <= 1: return
        c.variants.pop(r); self.project.touch(); self._sel_changed(); self.refresh_rows(); self.deckEdited.emit()

    def edit_variant(self):
        c = self._current; r = self.var_table.currentRow()
        if c and 0 <= r < len(c.variants): self.editRequested.emit(c.id, "front", c.variants[r].id)

    # ------------------------------------------------------------------ backs
    def _back_mode(self, i):
        if self._loading: return
        mode = ["inherit", "design", "blank", "none"][i]
        for c in self.selected_cards(): c.back_mode = mode
        if mode == "design" and self._current and not self._current.back: self.choose_individual_back()
        self.project.touch(); self._sel_changed(); self.refresh_rows(); self.deckEdited.emit()

    def _pick_design(self, title, like=None):
        dlg = DesignPicker(self.mw, title, None); dlg.like = like
        return dlg.choice if dlg.exec() == QDialog.Accepted else None

    def choose_individual_back(self):
        c = self._current
        if not c: return
        did = self._pick_design("Individual back", c)
        if did:
            for x in self.selected_cards(): x.back_mode, x.back = "design", did
            self.project.touch(); self._sel_changed(); self.refresh_rows(); self.deckEdited.emit()

    def copy_back_independent(self):
        for c in self.selected_cards():
            if c.back_mode != "design" or not c.back:
                b = D.resolve_back(self.deck(), c)
                if not b: continue
                c.back_mode, c.back = "design", b
            c.back = D.duplicate_design(self.project, c.back, " (own)")
        self.project.touch(); self._sel_changed(); self.refresh_rows(); self.deckEdited.emit()

    def choose_global_back(self):
        did = self._pick_design("Global back", self._current)
        if did: self.deck().global_back = did; self.project.touch(); self.reload(); self.deckEdited.emit()

    def choose_group_back(self):
        r = self.gb_table.currentRow()
        if r < 0: return
        g = self.gb_table.item(r, 0).text()
        did = self._pick_design(f"Back for group '{g}'", self._current)
        if did is not None:
            self.deck().group_backs[g] = did; self.project.touch(); self.reload(); self.deckEdited.emit()

    def _fill_deck_tab(self):
        deck = self.deck(); d = self.project.data.designs.get(deck.global_back)
        self.global_back_label.setText("Global back: " + (d.name if d else "blank"))
        groups = sorted({c.group for c in deck.cards if c.group})
        self.gb_table.setRowCount(len(groups))
        for i, g in enumerate(groups):
            self.gb_table.setItem(i, 0, QTableWidgetItem(g))
            did = deck.group_backs.get(g); dd = self.project.data.designs.get(did) if did else None
            self.gb_table.setItem(i, 1, QTableWidgetItem(dd.name if dd else ("(global)" if g not in deck.group_backs else "blank")))
        self.warn_list.clear()
        for code, msg in D.deck_warnings(self.project, deck):
            self.warn_list.addItem(f"⚠ {msg}")
        if not self.warn_list.count(): self.warn_list.addItem("No deck issues found.")

    # ------------------------------------------------------------------ statistics
    def _update_stats(self):
        from ..job import plan_job
        deck = self.deck(); s = self.project.settings
        try:
            ins, layout = plan_job(self.project, deck, s)
            sheets = layout.total_sheets; per = layout.cards_per_sheet
        except Exception as e:
            ins, sheets, per = D.expand_instances(self.project, deck), 0, 0
        mat = self.project.data.materials.get(s.material_id)
        cost = sheets * (mat.cost_per_sheet if mat else 0)
        st = D.deck_stats(self.project, deck, sheets, mat.cost_per_sheet if mat else 0)
        self.status.setText(f"{st['logical']} logical cards ({st['enabled']} enabled)   |   {len(ins)} physical cards to print   |   "
                            f"~{sheets} sheet(s) of {per} cards   |   est. material cost {cost:.2f} {s.price_currency}")
        self._fill_deck_tab()

    # ------------------------------------------------------------------ misc
    EDITABLE_COLS = (2, 3, 4, 5, 6, 9, 10)

    def show_gallery(self):
        from .gallery import Gallery
        group = self.group_filter.currentText()
        g = Gallery(self, self.project, self.shown_cards(), f"{self.deck().name} {group}".strip())
        g.exec()
        if g.picked: self.editRequested.emit(g.picked, "front", "")

    def show_3d(self):
        from .view3d import View3D
        shown = self.shown_cards()
        start = self.selected_cards() or ([self._current] if self._current else shown[:1])
        View3D(self, self.project, start, shown).exec()

    def _double_clicked(self, ix):
        """Double-click on a cell that is not an editor (picture, size, back...) opens the large preview."""
        if ix.column() not in self.EDITABLE_COLS and ix.column() != 0:
            self.preview_card()

    def preview_card(self, side="front"):
        from .preview import CardPreview
        c = self._current
        if not c: return
        v = self.selected_variant()
        CardPreview(self.mw, self.project, self.deck(), c, v, side).exec()

    def _edit_selected(self, side):
        c = self._current
        if c:
            v = self.selected_variant() if side == "front" else None
            self.editRequested.emit(c.id, side, v.id if v else "")

    def _ctx(self, pos):
        sel = self.selected_cards()
        if not sel: return
        m = QMenu(self)
        m.addAction("Preview (large, zoomable)", lambda: self.preview_card("front"))
        m.addAction("Preview back", lambda: self.preview_card("back"))
        m.addAction("3D view (turn and stack)", self.show_3d)
        m.addSeparator()
        m.addAction("Edit front in Designer", lambda: self._edit_selected("front"))
        m.addAction("Edit back in Designer", lambda: self._edit_selected("back"))
        m.addSeparator()
        m.addAction("Duplicate (independent design copy)", lambda: self.duplicate(True))
        m.addAction("Duplicate card (share design)", lambda: self.duplicate(False))
        m.addAction("Set quantity…", self.bulk_quantity); m.addAction("Set group…", self.bulk_group)
        m.addAction("Enable for printing", lambda: self._set_attr("enabled", True)); m.addAction("Disable for printing", lambda: self._set_attr("enabled", False))
        m.addSeparator()
        m.addAction("Print only selected cards…", lambda: self.printSelectionRequested.emit([c.id for c in sel]))
        m.addAction("Compare with last print…", lambda: self.compareRequested.emit(sel[0].id))
        m.addAction("Save front as template…", lambda: self.saveTemplateRequested.emit(sel[0].id))
        m.addSeparator(); m.addAction("Delete", self.delete_selected)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()

    def dropEvent(self, e):
        paths = []
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if os.path.isdir(p): paths += D.collect_folder_images(p, True)
            elif os.path.splitext(p)[1].lower() in D.IMAGE_EXTS: paths.append(p)
            elif p.lower().endswith(".csv"):
                try: D.import_csv(self.project, self.deck(), p)
                except Exception: pass
        if paths: self._do_import(paths)
        else: self.reload()
