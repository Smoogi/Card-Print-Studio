"""Card Designer workspace: canvas + layers panel + properties + templates."""
from __future__ import annotations

import os

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QFont, QFontDatabase, QKeySequence, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QSplitter, QTabWidget, QToolBar, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import deck as D
from .. import editing as E
from ..model import Layer, SIZE_PRESETS, find_layer, walk_layers, new_id
from ..render import BINDABLE_FIELDS, ImageCache, binding_value, load_project_fonts
from .canvas import CanvasView
from .common import ColorButton, compact, dspin
from .icons import icon as make_line_icon

FIT_MODES = ["fill", "fit", "stretch", "manual"]


class DesignerWorkspace(QWidget):
    designChanged = Signal(str)       # design id (thumbnails must refresh)
    projectEdited = Signal()

    def __init__(self, mainwin):
        super().__init__()
        self.mw = mainwin
        self.design = None; self.card = None; self.hist = None; self.side = "front"; self.variant_id = ""
        self._updating = False
        self.cache = None
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(0)
        self.tb = QToolBar(); self.tb.setIconSize(QSize(22, 22)); self.tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); lay.addWidget(self.tb)
        body = QHBoxLayout(); body.setContentsMargins(0, 0, 0, 0); body.setSpacing(0); lay.addLayout(body, 1)
        self.tools = QToolBar(); self.tools.setOrientation(Qt.Vertical); self.tools.setIconSize(QSize(22, 22)); self.tools.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); body.addWidget(self.tools)
        split = QSplitter(Qt.Horizontal); body.addWidget(split, 1)
        self.canvas = CanvasView(); split.addWidget(self.canvas)
        self.tabs = QTabWidget(); split.addWidget(self.tabs); split.setStretchFactor(0, 4); split.setStretchFactor(1, 1)
        split.setSizes([900, 340])
        self.status = QLabel(" "); self.status.setContentsMargins(6, 1, 6, 1); lay.addWidget(self.status)
        self._build_toolbar(); self._build_layers(); self._build_props(); self._build_card(); self._build_templates()
        compact(self.tabs)
        c = self.canvas
        c.selectionChanged.connect(self._sel_changed); c.edited.connect(self.commit); c.previewChanged.connect(self._preview_changed)
        c.status.connect(self.status.setText); c.createRequested.connect(self._create_at); c.textEditRequested.connect(self._edit_text)
        c.imageActivated.connect(lambda _id: self.replace_image())
        self.setAcceptDrops(True)
        self._flush = QTimer(self); self._flush.setSingleShot(True); self._flush.setInterval(120); self._flush.timeout.connect(self._notify)
        self._set_enabled(False)

    # ------------------------------------------------------------------ toolbar
    def _act(self, text, fn, key=None, tip=None, checkable=False, icon=None, to=None, short=None):
        a = QAction(make_line_icon(icon or "?"), text, self)
        a.triggered.connect(fn)
        if key: a.setShortcut(QKeySequence(key)); a.setShortcutContext(Qt.WidgetWithChildrenShortcut)
        if short: a.setIconText(short)
        a.setToolTip((tip or text) + (f"  ({key})" if key and key not in (tip or "") else "")); a.setCheckable(checkable)
        (to if to is not None else self.tb).addAction(a); self.addAction(a); self._actions.append(a)
        return a

    def _menu_button(self, text, icon, tip, menu, parent_bar):
        b = QToolButton(); b.setText(text); b.setIcon(make_line_icon(icon)); b.setToolTip(tip); b.setMenu(menu)
        b.setPopupMode(QToolButton.InstantPopup); b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); b.setIconSize(QSize(22, 22))
        parent_bar.addWidget(b)
        return b

    def _build_toolbar(self):
        self.tool_actions = {}; self._actions = []
        # ---- left: the things you draw with
        for name, label, key, short in (("select", "Select", "V", "Select"), ("text", "Text", "T", "Text"), ("rect", "Rectangle", "R", "Box"),
                                        ("ellipse", "Ellipse", "E", "Ellipse"), ("line", "Line", "L", "Line")):
            a = self._act(label, lambda _=False, n=name: self.set_tool(n), key, f"{label} tool ({key})", True, name, self.tools, short)
            self.tool_actions[name] = a
        self.tool_actions["select"].setChecked(True)
        self.tools.addSeparator()
        ib = QToolButton(); ib.setText("Image"); ib.setIcon(make_line_icon("image")); ib.setToolButtonStyle(Qt.ToolButtonTextUnderIcon); ib.setIconSize(QSize(22, 22))
        ib.setToolTip("Add image layer (click = automatic placement, arrow = choose)")
        ib.setPopupMode(QToolButton.MenuButtonPopup); im = QMenu(ib)
        for label, mode in (("Automatic (frames/borders stretch to card, pictures cover)", "auto"), ("Cover card - fill space, centred, cropped", "cover"),
                            ("Contain - whole picture inside card, centred", "contain"), ("Stretch to card exactly (frames, borders, overlays)", "stretch"),
                            ("Free - 60% size, centred", "free")):
            im.addAction(label, lambda mode=mode: self.add_image(None, mode))
        ib.setMenu(im); ib.clicked.connect(lambda: self.add_image()); self.tools.addWidget(ib)
        self._act("SVG…", self.add_svg, None, "Add SVG layer", icon="svg", to=self.tools, short="SVG")
        # ---- top: what you do with the selection
        self.act_undo = self._act("Undo", self.undo, "Ctrl+Z", icon="undo"); self.act_redo = self._act("Redo", self.redo, "Ctrl+Y", icon="redo")
        self.tb.addSeparator()
        self._act("Duplicate", self.duplicate, "Ctrl+D", icon="duplicate"); self._act("Delete", self.delete, "Del", icon="delete")
        self.tb.addSeparator()
        self._act("Group", self.group, "Ctrl+G", icon="group"); self._act("Ungroup", self.ungroup, "Ctrl+Shift+G", icon="ungroup")
        self._act("Bring forward", lambda: self.reorder("up"), "Ctrl+]", icon="up", short="Forward")
        self._act("Send backward", lambda: self.reorder("down"), "Ctrl+[", icon="down", short="Backward")
        self.tb.addSeparator()
        m = QMenu(self)
        self._act("Copy", self.copy, "Ctrl+C", to=m); self._act("Paste", self.paste, "Ctrl+V", to=m)
        self._act("Select all", self.select_all, "Ctrl+A", "Select every layer (then drag, or use the arrow keys, to move the whole card; Shift+arrow moves 1 mm)", to=m)
        m.addSeparator()
        for label, mode in (("Align left", "left"), ("Align centre (h)", "hcenter"), ("Align right", "right"), ("Align top", "top"),
                            ("Align middle (v)", "vcenter"), ("Align bottom", "bottom")):
            m.addAction(label, lambda mode=mode: self.align(mode))
        m.addSeparator(); m.addAction("Distribute horizontally", lambda: self.distribute("h")); m.addAction("Distribute vertically", lambda: self.distribute("v"))
        m.addSeparator(); m.addAction("Flip horizontal", lambda: self.flip(True)); m.addAction("Flip vertical", lambda: self.flip(False))
        m.addAction("Rotate 90° clockwise", lambda: self.rotate90())
        m.addSeparator(); self._act("Mask group", self.make_mask_group, None, "Group the selection; the first (bottom) layer masks the rest", to=m)
        self._act("Import font…", self.add_font, None, "Import a font into the project", to=m)
        self._menu_button("Arrange", "arrange", "Copy, paste, align, flip, rotate, mask and fonts", m, self.tb)
        v = QMenu(self); v.setToolTipsVisible(True); self.view_actions = {}
        for label, attr in (("Grid", "show_grid"), ("Snap to grid", "snap_grid"), ("Snap to guides and objects", "snap_guides"), ("Bleed area", "show_bleed"),
                            ("Safe area", "show_safe"), ("Cut line", "show_cut")):
            a = v.addAction(label); a.setCheckable(True); a.setChecked(getattr(self.canvas, attr)); a.toggled.connect(lambda on, at=attr: self._view_flag(at, on))
            if attr == "snap_guides": a.toggled.connect(lambda on: (setattr(self.canvas, "snap_objects", on), setattr(self.canvas, "snap_edges", on)))
            self.view_actions[attr] = a
        v.addSeparator(); self._act("Clear guides", self.clear_guides, None, "Remove all guides", to=v)
        self._menu_button("View", "view", "What the canvas shows and snaps to", v, self.tb)
        self.tb.addSeparator()
        self._act("Fit", self.canvas.fit, "Ctrl+0", "Fit card in view", icon="fit")
        self._act("100%", self.zoom_actual, "Ctrl+Shift+0", "Zoom to actual (physical) size", icon="actual")

    def _view_flag(self, attr, v):
        setattr(self.canvas, attr, v); self.canvas.update()

    def set_tool(self, name):
        self.canvas.tool = name
        for n, a in self.tool_actions.items(): a.setChecked(n == name)
        self.canvas.setCursor(Qt.CrossCursor if name != "select" else Qt.ArrowCursor)

    def zoom_actual(self):
        dpi = self.canvas.screen().logicalDotsPerInchX() if self.canvas.screen() else 96
        self.canvas.set_zoom(dpi / 25.4)

    def clear_guides(self):
        if self.design: self.design.guides_h.clear(); self.design.guides_v.clear(); self.commit("clear guides")

    # ------------------------------------------------------------------ layers panel
    def _build_layers(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(2, 2, 2, 2)
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(["Layer", "👁", "🔒"]); self.tree.setColumnWidth(0, 190)
        self.tree.setColumnWidth(1, 30); self.tree.setColumnWidth(2, 30)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection); self.tree.setDragDropMode(QAbstractItemView.InternalMove)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu); self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemSelectionChanged.connect(self._tree_sel); self.tree.itemChanged.connect(self._tree_changed)
        self.tree.model().rowsMoved.connect(lambda *a: QTimer.singleShot(0, self._tree_reordered))
        self.tree.itemClicked.connect(self._tree_click)
        v.addWidget(self.tree)
        row = QHBoxLayout()
        for label, fn in (("+ Text", lambda: self._quick("text")), ("+ Rect", lambda: self._quick("rect")), ("Group", self.group), ("Delete", self.delete)):
            b = QPushButton(label); b.clicked.connect(fn); row.addWidget(b)
        v.addLayout(row)
        self.tabs.addTab(w, "Layers")

    def _icon(self, t):
        return {"text": "T", "image": "🖼", "shape": "▭", "svg": "SV", "group": "▣"}.get(t, "?")

    def rebuild_tree(self):
        self._updating = True
        self.tree.clear()
        def add(parent, layers):
            for l in reversed(layers):
                it = QTreeWidgetItem([f"{self._icon(l.type)}  {l.name or l.type}" + ("  [finish]" if l.role == "finish" else ""), "", ""])
                it.setData(0, Qt.UserRole, l.id); it.setFlags(it.flags() | Qt.ItemIsEditable)
                it.setText(1, "●" if l.visible else "○"); it.setText(2, "🔒" if l.locked else "")
                (parent.addChild(it) if parent else self.tree.addTopLevelItem(it))
                if l.children: add(it, l.children)
                it.setExpanded(True)
        if self.design: add(None, self.design.layers)
        self._select_tree(self.canvas.selected)
        self._updating = False

    def _select_tree(self, ids):
        self.tree.blockSignals(True); self.tree.clearSelection()
        it = QTreeWidgetItemIterator_all(self.tree)
        for item in it:
            if item.data(0, Qt.UserRole) in ids: item.setSelected(True)
        self.tree.blockSignals(False)

    def _tree_sel(self):
        if self._updating: return
        ids = [i.data(0, Qt.UserRole) for i in self.tree.selectedItems()]
        self.canvas.select(ids, emit=False); self._fill_props(); self.canvas.update()

    def _tree_click(self, item, col):
        l = find_layer(self.design.layers, item.data(0, Qt.UserRole)) if self.design else None
        if not l: return
        if col == 1: l.visible = not l.visible; self.commit("visibility")
        elif col == 2: l.locked = not l.locked; self.commit("lock")

    def _tree_changed(self, item, col):
        if self._updating or col != 0 or not self.design: return
        l = find_layer(self.design.layers, item.data(0, Qt.UserRole))
        if l:
            txt = item.text(0)
            for p in ("T  ", "🖼  ", "▭  ", "SV  ", "▣  "):
                if txt.startswith(p): txt = txt[len(p):]
            l.name = txt.replace("  [finish]", "").strip() or l.type; self.commit("rename layer")

    def _tree_reordered(self):
        """Rebuild the layer order from the tree after drag and drop (top of tree = top of z-order)."""
        if not self.design: return
        all_layers = {l.id: l for l in walk_layers(self.design.layers)}
        def build(parent_item):
            out = []
            n = parent_item.childCount() if parent_item else self.tree.topLevelItemCount()
            for i in range(n - 1, -1, -1):
                it = parent_item.child(i) if parent_item else self.tree.topLevelItem(i)
                l = all_layers.get(it.data(0, Qt.UserRole))
                if l is None: continue
                if l.type == "group": l.children = build(it)
                out.append(l)
            return out
        newtop = build(None)
        # Dropping into a non-group layer would orphan it; restore the structure when counts differ
        if len(list(walk_layers(newtop))) != len(all_layers): self.rebuild_tree(); return
        self.design.layers = newtop; self.commit("reorder layers")

    def _tree_menu(self, pos):
        m = QMenu(self)
        for label, fn in (("Duplicate", self.duplicate), ("Delete", self.delete), ("Group", self.group), ("Ungroup", self.ungroup),
                          ("Bring to front", lambda: self.reorder("front")), ("Send to back", lambda: self.reorder("back")),
                          ("Toggle 'finishing mask' role", self.toggle_finish), ("Save selection as template…", self.save_selection_template)):
            m.addAction(label, fn)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    # ------------------------------------------------------------------ properties panel
    def _build_props(self):
        sc = QScrollArea(); sc.setWidgetResizable(True)
        w = QWidget(); self.pv = QVBoxLayout(w); self.pv.setContentsMargins(4, 4, 4, 4)
        sc.setWidget(w); self.tabs.addTab(sc, "Properties")
        # common
        g = QGroupBox("Layer"); f = QFormLayout(g); self.pv.addWidget(g)
        self.p_name = QLineEdit(); f.addRow("Name", self.p_name)
        self.p_x, self.p_y, self.p_w, self.p_h = (dspin(-500, 500, 0.5, 2, " mm") for _ in range(4))
        self.p_rot = dspin(-360, 360, 1, 1, "°"); self.p_op = dspin(0, 100, 5, 0, " %")
        for lab, ww in (("X", self.p_x), ("Y", self.p_y), ("Width", self.p_w), ("Height", self.p_h), ("Rotation", self.p_rot), ("Opacity", self.p_op)):
            f.addRow(lab, ww)
        self.p_vis = QCheckBox("Visible"); self.p_lock = QCheckBox("Locked"); self.p_finish = QCheckBox("Finishing mask layer (not printed)")
        self.p_fh = QCheckBox("Flip horizontally"); self.p_fv = QCheckBox("Flip vertically")
        for c in (self.p_vis, self.p_lock, self.p_fh, self.p_fv, self.p_finish): f.addRow(c)
        for ww in (self.p_name,): ww.editingFinished.connect(self._apply_common)
        for ww in (self.p_x, self.p_y, self.p_w, self.p_h, self.p_rot, self.p_op): ww.valueChanged.connect(self._apply_common)
        for c in (self.p_vis, self.p_lock, self.p_fh, self.p_fv, self.p_finish): c.toggled.connect(self._apply_common)
        # text
        self.g_text = QGroupBox("Text"); t = QFormLayout(self.g_text); self.pv.addWidget(self.g_text)
        self.t_text = QPlainTextEdit(); self.t_text.setFixedHeight(70); t.addRow(self.t_text)
        self.t_rule = QPushButton("Insert divider line"); self.t_rule.setAutoDefault(False)
        self.t_rule.setToolTip("Adds a line on its own row (---). Any line of 3 or more - or _ draws as a full-width divider line, so a typed ________ no longer wraps.")
        self.t_rule.clicked.connect(self._insert_rule); t.addRow(self.t_rule)
        self.t_font = QComboBox(); self.t_font.setEditable(True); t.addRow("Font", self.t_font)
        self.t_size = dspin(1, 500, 0.5, 1, " pt"); t.addRow("Size", self.t_size)
        self.t_bold = QCheckBox("Bold"); self.t_italic = QCheckBox("Italic"); r = QHBoxLayout(); r.addWidget(self.t_bold); r.addWidget(self.t_italic); t.addRow(r)
        self.t_color = ColorButton("#000000"); t.addRow("Colour", self.t_color)
        self.t_align = QComboBox(); self.t_align.addItems(["left", "center", "right", "justify"]); t.addRow("Align", self.t_align)
        self.t_valign = QComboBox(); self.t_valign.addItems(["top", "middle", "bottom"]); t.addRow("Vertical align", self.t_valign)
        self.t_ls = dspin(-5, 50, 0.1, 2, " mm"); self.t_lh = dspin(0.3, 5, 0.05, 2); t.addRow("Letter spacing", self.t_ls); t.addRow("Line spacing", self.t_lh)
        self.t_wrap = QCheckBox("Wrap"); self.t_fit = QCheckBox("Shrink to fit box"); self.t_vert = QCheckBox("Vertical text")
        for c in (self.t_wrap, self.t_fit, self.t_vert): t.addRow(c)
        self.t_curve = dspin(-360, 360, 5, 0, "°"); t.addRow("Curve (arc)", self.t_curve)
        self.t_rw = dspin(0.05, 3, 0.05, 2, " mm"); self.t_rg = dspin(0, 10, 0.1, 1, " mm"); t.addRow("Divider thickness", self.t_rw); t.addRow("Divider spacing", self.t_rg)
        self.t_ow = dspin(0, 10, 0.05, 2, " mm"); self.t_oc = ColorButton("#ffffff"); t.addRow("Outline", self.t_ow); t.addRow("Outline colour", self.t_oc)
        self.t_sh = QCheckBox("Shadow"); self.t_shc = ColorButton("#000000"); self.t_shx = dspin(-10, 10, 0.1, 2); self.t_shy = dspin(-10, 10, 0.1, 2)
        t.addRow(self.t_sh); t.addRow("Shadow colour", self.t_shc); t.addRow("Shadow dx / dy", self._pair(self.t_shx, self.t_shy))
        self.t_bind = QComboBox(); self.t_bind.addItem("(none - literal text)", ""); [self.t_bind.addItem(f, f) for f in BINDABLE_FIELDS]
        t.addRow("Bind to metadata", self.t_bind)
        self.t_font.addItems(sorted(set(QFontDatabase.families())))
        for ww in (self.t_size, self.t_ls, self.t_lh, self.t_curve, self.t_ow, self.t_shx, self.t_shy, self.t_rw, self.t_rg): ww.valueChanged.connect(self._apply_text)
        for ww in (self.t_bold, self.t_italic, self.t_wrap, self.t_fit, self.t_vert, self.t_sh): ww.toggled.connect(self._apply_text)
        for ww in (self.t_align, self.t_valign, self.t_bind): ww.currentIndexChanged.connect(self._apply_text)
        self.t_font.currentTextChanged.connect(self._apply_text)
        for ww in (self.t_color, self.t_oc, self.t_shc): ww.changed.connect(lambda *_: self._apply_text())
        self.t_text.textChanged.connect(self._apply_text)
        # image
        self.g_img = QGroupBox("Image"); i = QFormLayout(self.g_img); self.pv.addWidget(self.g_img)
        self.i_info = QLabel(); self.i_info.setWordWrap(True); i.addRow(self.i_info)
        self.i_fit = QComboBox(); self.i_fit.addItems(FIT_MODES); i.addRow("Fit", self.i_fit)
        self.i_zoom = dspin(0.05, 20, 0.05, 2); self.i_ox = dspin(-500, 500, 0.5, 2, " mm"); self.i_oy = dspin(-500, 500, 0.5, 2, " mm")
        i.addRow("Zoom (manual)", self.i_zoom); i.addRow("Offset x/y (manual)", self._pair(self.i_ox, self.i_oy))
        self.i_rad = dspin(0, 100, 0.5, 1, " mm"); i.addRow("Corner clip", self.i_rad)
        self.i_ph = QCheckBox("Replaceable artwork placeholder"); i.addRow(self.i_ph)
        pr = QHBoxLayout()
        for label, mode in (("Cover card", "cover"), ("Contain", "contain"), ("Stretch to card", "stretch")):
            b = QPushButton(label); b.setToolTip("Resize this layer to the card and centre it"); b.clicked.connect(lambda _=False, m=mode: self._place_selected(m)); pr.addWidget(b)
        i.addRow(pr)
        rb = QPushButton("Replace image…"); rb.clicked.connect(self.replace_image); i.addRow(rb)
        for ww in (self.i_zoom, self.i_ox, self.i_oy, self.i_rad): ww.valueChanged.connect(self._apply_image)
        self.i_fit.currentIndexChanged.connect(self._apply_image); self.i_ph.toggled.connect(self._apply_image)
        # shape
        self.g_shape = QGroupBox("Shape"); s = QFormLayout(self.g_shape); self.pv.addWidget(self.g_shape)
        self.s_kind = QComboBox(); self.s_kind.addItems(["rect", "round", "ellipse", "line", "polygon"]); s.addRow("Kind", self.s_kind)
        self.s_fill = ColorButton("#cccccc", allow_none=True); self.s_stroke = ColorButton("#000000", allow_none=True)
        s.addRow("Fill", self.s_fill); s.addRow("Stroke", self.s_stroke)
        self.s_sw = dspin(0, 20, 0.1, 2, " mm"); self.s_rad = dspin(0, 100, 0.5, 1, " mm"); s.addRow("Stroke width", self.s_sw); s.addRow("Corner radius", self.s_rad)
        for ww in (self.s_sw, self.s_rad): ww.valueChanged.connect(self._apply_shape)
        self.s_kind.currentIndexChanged.connect(self._apply_shape)
        for ww in (self.s_fill, self.s_stroke): ww.changed.connect(lambda *_: self._apply_shape())
        # group
        self.g_group = QGroupBox("Group"); gl = QFormLayout(self.g_group); self.pv.addWidget(self.g_group)
        self.gr_mask = QCheckBox("First (bottom) child masks the others"); gl.addRow(self.gr_mask); self.gr_mask.toggled.connect(self._apply_group)
        # finishing follow
        self.g_fin = QGroupBox("Finishing mask"); fl = QFormLayout(self.g_fin); self.pv.addWidget(self.g_fin)
        self.f_follow = QComboBox(); fl.addRow("Follow layer silhouette", self.f_follow); self.f_follow.currentIndexChanged.connect(self._apply_follow)
        self.pv.addStretch()

    @staticmethod
    def _pair(a, b):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.addWidget(a); h.addWidget(b); return w

    def _single(self):
        s = self.canvas.sel_layers(); return s[0] if len(s) == 1 else None

    def _sel_changed(self):
        self._select_tree(self.canvas.selected); self._fill_props()

    def _fill_props(self):
        l = self._single(); self._updating = True
        multi = len(self.canvas.selected) > 1
        for g in (self.g_text, self.g_img, self.g_shape, self.g_group, self.g_fin): g.setVisible(False)
        self.pv.itemAt(0).widget().setEnabled(l is not None)
        if l is None:
            self._updating = False; return
        self.p_name.setText(l.name); self.p_x.setValue(l.x); self.p_y.setValue(l.y); self.p_w.setValue(l.w); self.p_h.setValue(l.h)
        self.p_rot.setValue(l.rotation); self.p_op.setValue(l.opacity * 100); self.p_vis.setChecked(l.visible); self.p_lock.setChecked(l.locked)
        self.p_fh.setChecked(l.flip_h); self.p_fv.setChecked(l.flip_v); self.p_finish.setChecked(l.role == "finish")
        p = l.props
        if l.type == "text":
            self.g_text.setVisible(True)
            bnd = p.get("binding", "")
            keys = sorted({k for dk in self.mw.project.data.decks for c in dk.cards for k in c.custom} | ({bnd[7:]} if bnd.startswith("custom:") else set()))
            for i in range(self.t_bind.count() - 1, 0, -1):
                if str(self.t_bind.itemData(i)).startswith("custom:"): self.t_bind.removeItem(i)
            for k in keys: self.t_bind.addItem(f"custom: {k}", "custom:" + k)
            shown = binding_value(self.card, bnd) if (bnd and self.card is not None) else None
            self.t_text.setPlainText(shown if shown is not None else p.get("text", "")); self.t_font.setCurrentText(p.get("font", "Segoe UI")); self.t_size.setValue(p.get("size_pt", 12))
            self.t_bold.setChecked(p.get("bold", False)); self.t_italic.setChecked(p.get("italic", False)); self.t_color.setValue(p.get("color", "#000000"))
            self.t_align.setCurrentText(p.get("align", "left")); self.t_valign.setCurrentText(p.get("valign", "top"))
            self.t_ls.setValue(p.get("letter_spacing", 0)); self.t_lh.setValue(p.get("line_spacing", 1)); self.t_wrap.setChecked(p.get("wrap", True))
            self.t_fit.setChecked(p.get("autofit", False)); self.t_vert.setChecked(p.get("vertical", False)); self.t_curve.setValue(p.get("curve", 0))
            self.t_rw.setValue(p.get("divider_w", 0.25)); self.t_rg.setValue(p.get("divider_gap", 1.3))
            self.t_ow.setValue(p.get("outline_w", 0)); self.t_oc.setValue(p.get("outline_color", "#ffffff")); self.t_sh.setChecked(p.get("shadow", False))
            self.t_shc.setValue(p.get("shadow_color", "#000000")); self.t_shx.setValue(p.get("shadow_dx", 0.3)); self.t_shy.setValue(p.get("shadow_dy", 0.3))
            self.t_bind.setCurrentIndex(max(0, self.t_bind.findData(p.get("binding", ""))))
        elif l.type == "image":
            self.g_img.setVisible(True)
            info = self.mw.project.data.assets.get(p.get("asset", ""))
            if info:
                dpi = info.width / (l.w / 25.4) if l.w > 0 else 0
                self.i_info.setText(f"{info.name}\n{info.width}×{info.height}px  ·  ≈{dpi:.0f} dpi at this size  ·  original file is never modified")
            else: self.i_info.setText("(missing asset)")
            self.i_fit.setCurrentText(p.get("fit", "fill")); self.i_zoom.setValue(p.get("zoom", 1.0)); off = p.get("offset", [0, 0])
            self.i_ox.setValue(off[0]); self.i_oy.setValue(off[1]); self.i_rad.setValue(p.get("clip_radius", 0)); self.i_ph.setChecked(p.get("placeholder", False))
        elif l.type == "shape":
            self.g_shape.setVisible(True)
            self.s_kind.setCurrentText(p.get("kind", "rect")); self.s_fill.setValue(p.get("fill", "")); self.s_stroke.setValue(p.get("stroke", ""))
            self.s_sw.setValue(p.get("stroke_w", 0)); self.s_rad.setValue(p.get("radius", 0))
        elif l.type == "group":
            self.g_group.setVisible(True); self.gr_mask.setChecked(l.mask_first_child)
        if l.role == "finish":
            self.g_fin.setVisible(True); self.f_follow.clear(); self.f_follow.addItem("(own shape)", "")
            for o in walk_layers(self.design.layers):
                if o.id != l.id and o.role == "print": self.f_follow.addItem(o.name or o.type, o.id)
            self.f_follow.setCurrentIndex(max(0, self.f_follow.findData(l.props.get("follow", ""))))
        self._updating = False

    def _preview_changed(self):
        l = self._single()
        if l and not self._updating:
            self._updating = True
            self.p_x.setValue(l.x); self.p_y.setValue(l.y); self.p_w.setValue(l.w); self.p_h.setValue(l.h); self.p_rot.setValue(l.rotation)
            self._updating = False

    def _apply_common(self, *_):
        l = self._single()
        if self._updating or not l: return
        l.name = self.p_name.text() or l.type
        E.set_layer_box(l, self.p_x.value(), self.p_y.value(), self.p_w.value(), self.p_h.value())
        l.rotation = self.p_rot.value(); l.opacity = self.p_op.value() / 100
        l.visible = self.p_vis.isChecked(); l.locked = self.p_lock.isChecked(); l.flip_h = self.p_fh.isChecked(); l.flip_v = self.p_fv.isChecked()
        l.role = "finish" if self.p_finish.isChecked() else "print"
        self.commit("edit layer", rebuild=self.sender() in (self.p_name, self.p_vis, self.p_lock, self.p_finish))

    def _insert_rule(self):
        """Put a divider on a line of its own at the cursor (new lines are added around it when needed)."""
        c = self.t_text.textCursor(); doc = self.t_text.toPlainText(); pos = c.position()
        before = "" if pos == 0 or doc[pos - 1] == "\n" else "\n"
        after = "" if pos >= len(doc) or doc[pos] == "\n" else "\n"
        c.insertText(f"{before}---{after}" + ("" if after else "\n")); self.t_text.setTextCursor(c); self.t_text.setFocus()

    def _apply_text(self, *_):
        l = self._single()
        if self._updating or not l or l.type != "text": return
        p = l.props
        bnd = self.t_bind.currentData() or ""
        txt = self.t_text.toPlainText()
        if bnd and bnd == p.get("binding", "") and self.card is not None and txt != (binding_value(self.card, bnd) or ""):
            # text of a data-bound layer = the card's own field: edit the card, keep the binding
            if bnd.startswith("custom:"): self.card.custom[bnd[7:]] = txt
            else: setattr(self.card, bnd, txt)
            txt = p.get("text", "")
        p.update(text=txt, font=self.t_font.currentText(), size_pt=self.t_size.value(), bold=self.t_bold.isChecked(),
                 italic=self.t_italic.isChecked(), color=self.t_color.value(), align=self.t_align.currentText(), valign=self.t_valign.currentText(),
                 letter_spacing=self.t_ls.value(), line_spacing=self.t_lh.value(), wrap=self.t_wrap.isChecked(), autofit=self.t_fit.isChecked(),
                 vertical=self.t_vert.isChecked(), curve=self.t_curve.value(), divider_w=self.t_rw.value(), divider_gap=self.t_rg.value(), outline_w=self.t_ow.value(), outline_color=self.t_oc.value(),
                 shadow=self.t_sh.isChecked(), shadow_color=self.t_shc.value(), shadow_dx=self.t_shx.value(), shadow_dy=self.t_shy.value(),
                 binding=self.t_bind.currentData() or "")
        self.commit("edit text", merge="text:" + l.id, rebuild=False)
        if bnd and self.card is not None: self.mw.project.touch(); self.mw.decks.refresh_rows() if hasattr(self.mw.decks, "refresh_rows") else None

    def _apply_image(self, *_):
        l = self._single()
        if self._updating or not l or l.type != "image": return
        l.props.update(fit=self.i_fit.currentText(), zoom=self.i_zoom.value(), offset=[self.i_ox.value(), self.i_oy.value()],
                       clip_radius=self.i_rad.value(), placeholder=self.i_ph.isChecked())
        self.commit("edit image", rebuild=False)

    def _apply_shape(self, *_):
        l = self._single()
        if self._updating or not l or l.type != "shape": return
        l.props.update(kind=self.s_kind.currentText(), fill=self.s_fill.value(), stroke=self.s_stroke.value(), stroke_w=self.s_sw.value(), radius=self.s_rad.value())
        self.commit("edit shape", rebuild=False)

    def _apply_group(self, *_):
        l = self._single()
        if self._updating or not l or l.type != "group": return
        l.mask_first_child = self.gr_mask.isChecked(); self.commit("mask group")

    def _apply_follow(self, *_):
        l = self._single()
        if self._updating or not l: return
        l.props["follow"] = self.f_follow.currentData() or ""; self.commit("finishing follow", rebuild=False)

    # ------------------------------------------------------------------ card / design tab
    def _build_card(self):
        w = QWidget(); f = QFormLayout(w); self.tabs.addTab(w, "Card")
        self.c_label = QLabel(); self.c_label.setWordWrap(True); f.addRow(self.c_label)
        self.c_size = QComboBox(); self.c_size.addItems(list(SIZE_PRESETS) + ["Custom"]); f.addRow("Preset", self.c_size)
        self.c_w, self.c_h = dspin(10, 500, 0.5, 2, " mm"), dspin(10, 500, 0.5, 2, " mm"); self.c_r = dspin(0, 30, 0.5, 2, " mm"); self.c_safe = dspin(0, 30, 0.5, 2, " mm")
        f.addRow("Width", self.c_w); f.addRow("Height", self.c_h); f.addRow("Corner radius", self.c_r); f.addRow("Safe margin", self.c_safe)
        self.c_scale = QCheckBox("Scale layers and guides when the card size changes"); self.c_scale.setChecked(True); f.addRow(self.c_scale)
        self.c_bg = ColorButton("#ffffff", allow_none=True); f.addRow("Background", self.c_bg)
        self.c_bleed = dspin(0, 10, 0.25, 2, " mm"); f.addRow("Preview bleed", self.c_bleed)
        self.c_contour = QComboBox(); self.c_contour.addItems(["rect", "alpha"]); f.addRow("Cut contour", self.c_contour)
        self.c_note = QLabel("Cut contour 'alpha' traces the artwork's transparency for the plotter instead of using the rounded rectangle.")
        self.c_note.setWordWrap(True); f.addRow(self.c_note)
        self.c_size.currentTextChanged.connect(self._preset)
        for ww in (self.c_w, self.c_h, self.c_r, self.c_safe, self.c_bleed): ww.valueChanged.connect(self._apply_card)
        self.c_bg.changed.connect(lambda *_: self._apply_card()); self.c_contour.currentIndexChanged.connect(self._apply_card)

    def _preset(self, name):
        if self._updating or name not in SIZE_PRESETS: return
        w, h, r = SIZE_PRESETS[name]
        self._updating = True; self.c_w.setValue(w); self.c_h.setValue(h); self.c_r.setValue(r); self._updating = False
        self._apply_card()

    def _apply_card(self, *_):
        d = self.design
        if self._updating or d is None: return
        ow, oh = d.width, d.height
        d.width, d.height, d.radius, d.safe_margin = self.c_w.value(), self.c_h.value(), self.c_r.value(), self.c_safe.value()
        if self.c_scale.isChecked() and (abs(ow - d.width) > 1e-6 or abs(oh - d.height) > 1e-6) and ow > 0 and oh > 0:
            self._rescale_content(ow, oh)
        d.background = self.c_bg.value() or "#ffffff"; d.transparent_bg = not bool(self.c_bg.value()); d.contour_mode = self.c_contour.currentText()
        self.canvas.bleed_mm = self.c_bleed.value()
        if self.card is not None and self.side == "front" and not self.variant_id or self.card is not None and self.side == "front":
            self.card.width, self.card.height, self.card.radius = d.width, d.height, d.radius
            self.card.size_name = next((n for n, v in SIZE_PRESETS.items() if abs(v[0] - d.width) < .01 and abs(v[1] - d.height) < .01), "Custom")
        self.commit("card properties", rebuild=False)

    def _rescale_content(self, ow, oh):
        """Card size changed: layers, guides keep their relative place. Layers that covered the whole old card (art, frames, backgrounds)
        end up covering the new card exactly; everything else scales proportionally (text size follows the mean scale)."""
        d = self.design; sx, sy = d.width / ow, d.height / oh
        bl = d.art_bleed
        cover = [l for l in d.layers if l.rotation % 360 == 0 and l.x <= 0.01 + bl and l.y <= 0.01 + bl and l.x + l.w >= ow - 0.01 - bl and l.y + l.h >= oh - 0.01 - bl]
        others = [l for l in d.layers if l not in cover]
        E.scale_layers(others, sx, sy, (0.0, 0.0))
        for l in cover:
            if l.type == "image": self.place_image(l, {"fill": "cover", "fit": "contain"}.get(l.props.get("fit"), "stretch"))
            else: l.x, l.y, l.w, l.h = -bl, -bl, d.width + 2 * bl, d.height + 2 * bl
        d.guides_v = [round(g * sx, 3) for g in d.guides_v]; d.guides_h = [round(g * sy, 3) for g in d.guides_h]
        self.canvas.select([]); self.rebuild_tree()

    def _fill_card(self):
        d = self.design; self._updating = True
        if d:
            self.c_w.setValue(d.width); self.c_h.setValue(d.height); self.c_r.setValue(d.radius); self.c_safe.setValue(d.safe_margin)
            self.c_bg.setValue("" if d.transparent_bg else d.background); self.c_contour.setCurrentText(d.contour_mode)
            self.c_bleed.setValue(self.canvas.bleed_mm)
            self.c_size.setCurrentText(next((n for n, v in SIZE_PRESETS.items() if abs(v[0] - d.width) < .01 and abs(v[1] - d.height) < .01), "Custom"))
        self._updating = False

    # ------------------------------------------------------------------ templates tab
    def _build_templates(self):
        w = QWidget(); v = QVBoxLayout(w); v.setContentsMargins(2, 2, 2, 2); self.tabs.addTab(w, "Templates")
        v.addWidget(QLabel("Templates keep layout, frames, text styling, masks and finishing layers.\nApplying never overwrites a design without asking."))
        self.tlist = QListWidget(); v.addWidget(self.tlist, 1)
        for label, fn in (("Save this design as template…", self.save_design_template), ("Save selected layers as template…", self.save_selection_template),
                          ("Apply to current card (layout)", self.apply_template_to_card), ("Add as a back design (for several cards)", self.add_template_as_back),
                          ("Insert layers into this design", self.insert_template),
                          ("New card from template…", self.new_card_from_template), ("Export…", self.export_template),
                          ("Import…", self.import_template), ("Delete", self.delete_template)):
            b = QPushButton(label); b.clicked.connect(fn); v.addWidget(b)
        self.refresh_templates()

    def refresh_templates(self):
        self.tlist.clear()
        from ..templates_builtin import all_templates
        for t in list(self.mw.project.data.templates.values()) + list(all_templates().values()):
            it = QListWidgetItem(f"{t.name}   [{t.kind}]"); it.setData(Qt.UserRole, t.id); self.tlist.addItem(it)

    def _cur_template(self):
        it = self.tlist.currentItem()
        if not it: return None
        from ..templates_builtin import all_templates
        tid = it.data(Qt.UserRole)
        return self.mw.project.data.templates.get(tid) or all_templates().get(tid)

    def save_design_template(self):
        if not self.design: return
        n, ok = QInputDialog.getText(self, "Save template", "Template name:", text=self.design.name)
        if ok and n:
            E.make_template_from_design(self.mw.project, self.design, n); self.refresh_templates(); self.projectEdited.emit()

    def save_selection_template(self):
        if not self.design or not self.canvas.selected: return
        n, ok = QInputDialog.getText(self, "Save template", "Template name:", text="Layer set")
        if ok and n:
            E.make_template_from_layers(self.mw.project, self.design, self.canvas.selected, n); self.refresh_templates(); self.projectEdited.emit()

    def add_template_as_back(self):
        """Put the template into the project as a back design; choose it for cards under Deck Manager > Back > Choose individual back."""
        t = self._cur_template()
        if not t or t.design is None: QMessageBox.information(self, "Template", "Select a card template first."); return
        d = E.create_card_design_from_template(self.mw.project, t, t.name.replace(" (built in)", "") + " (back)"); d.kind = "back"
        self.mw.project.touch(); self.projectEdited.emit()
        QMessageBox.information(self, "Back design added", f"'{d.name}' is now a design in this project.\n\nIn the Deck Manager select the cards, open the Back tab, "
                                "press “Choose individual back…” and pick it. Edit it later from any of those cards with “Edit back”.")

    def apply_template_to_card(self):
        t = self._cur_template()
        if not t or not self.card or t.design is None: QMessageBox.information(self, "Template", "Select a card template and edit a card first."); return
        if self.side == "back":                      # editing the back: the template becomes this card's own back
            if QMessageBox.question(self, "Use as back?", f"Give '{self.card.name}' its own back from this template?\n(Its current back is not changed for other cards.)") != QMessageBox.Yes: return
            d = E.create_card_design_from_template(self.mw.project, t, f"{self.card.name} back"); d.kind = "back"
            d.width, d.height, d.radius = self.card.width, self.card.height, self.card.radius
            self.card.back_mode, self.card.back = "design", d.id
            self.mw.project.touch(); self.projectEdited.emit(); self.edit(self.card.id, "back", ""); return
        try:
            E.apply_template_to_card(self.mw.project, self.card, t, confirm_overwrite=False)
        except E.TemplateConflict as e:
            if QMessageBox.question(self, "Overwrite design?", f"{e}.\n\nReplace this card's layout with the template (artwork is kept)?") != QMessageBox.Yes: return
            E.apply_template_to_card(self.mw.project, self.card, t, confirm_overwrite=True)
        self.projectEdited.emit(); self.edit(self.card.id, "front", "")

    def insert_template(self):
        t = self._cur_template()
        if not t or not self.design: return
        new = E.insert_template_layers(self.design, t); self.commit("insert template"); self.canvas.select([l.id for l in new])

    def new_card_from_template(self):
        t = self._cur_template()
        if not t or t.design is None: QMessageBox.information(self, "Template", "Select a card template."); return
        files, _ = QFileDialog.getOpenFileNames(self, "Choose artwork (optional, one card per image)", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        deck = self.mw.current_deck(); proj = self.mw.project
        from ..model import Card
        paths = files or [None]
        for p in paths:
            h = proj.add_asset_file(p) if p else None
            nm = os.path.splitext(os.path.basename(p))[0] if p else t.name
            d = E.create_card_design_from_template(proj, t, nm, h)
            deck.cards.append(Card(name=nm, width=d.width, height=d.height, radius=d.radius, front=d.id))
        proj.touch(); self.projectEdited.emit()
        QMessageBox.information(self, "Template", f"{len(paths)} card(s) created in the deck.")

    def export_template(self):
        t = self._cur_template()
        if not t: return
        p, _ = QFileDialog.getSaveFileName(self, "Export template", t.name + ".cpstpl", "Card Print Studio template (*.cpstpl)")
        if p: E.export_template(self.mw.project, t, p)

    def import_template(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import template", "", "Card Print Studio template (*.cpstpl)")
        if p:
            try: E.import_template(self.mw.project, p); self.refresh_templates(); self.projectEdited.emit()
            except Exception as e: QMessageBox.critical(self, "Import failed", str(e))

    def delete_template(self):
        t = self._cur_template()
        if t and t.id.startswith("builtin:"):
            QMessageBox.information(self, "Template", "Built-in templates cannot be deleted. Use “New card from template” or “Apply” and edit the copy."); return
        if t and QMessageBox.question(self, "Delete template", f"Delete template '{t.name}'?") == QMessageBox.Yes:
            self.mw.project.data.templates.pop(t.id, None); self.mw.project.touch(); self.refresh_templates(); self.projectEdited.emit()

    # ------------------------------------------------------------------ editing session
    def _set_enabled(self, on):
        self.tabs.setEnabled(True)
        for a in (*self.tb.actions(), *self.tools.actions(), *self._actions): a.setEnabled(on)

    def project_changed(self):
        """Called by the main window when a different project is loaded."""
        self.design = None; self.card = None; self.hist = None; self.cache = None
        self.canvas.set_design(None, self.mw.project, None); self.rebuild_tree(); self.refresh_templates(); self._set_enabled(False)
        self.c_label.setText("Nothing is being edited.")

    def edit(self, card_id, side="front", variant_id=""):
        proj = self.mw.project
        if card_id == "__global__":
            deck = self.mw.current_deck(); did = deck.global_back; card = None
            if not did or did not in proj.data.designs:
                d = self._new_blank(deck.cards[0] if deck.cards else None, "Global back", "back"); deck.global_back = d.id; did = d.id; proj.touch()
        else:
            card, deck = proj.card(card_id)
            if card is None: return
            if side == "back":
                did = D.resolve_back(deck, card)
                if not did or did not in proj.data.designs:
                    d = self._new_blank(card, f"{card.name} back", "back"); card.back = d.id; card.back_mode = "design"; did = d.id; proj.touch()
            else:
                did = card.front
                if not did or did not in proj.data.designs:        # card without a front (e.g. plain CSV import): start a blank one
                    d0 = self._new_blank(card, f"{card.name} front", "card"); card.front = d0.id; did = d0.id; proj.touch()
                if variant_id:
                    v = next((v for v in card.variants if v.id == variant_id), None)
                    if v is not None:
                        if not v.front: v.front = card.front
                        did = v.front
        d = proj.data.designs.get(did)
        if d is None: return
        self.card, self.design, self.side, self.variant_id = card, d, side, variant_id
        load_project_fonts(proj)
        if self.cache is None or self.cache.project is not proj:
            self.cache = ImageCache(proj, budget_bytes=512 * 1024 * 1024)
        self.hist = E.DesignHistory(d)
        self._set_enabled(True)
        self.canvas.card = card; self.canvas.set_design(d, proj, self.cache, card)
        self.canvas.bleed_mm = self.c_bleed.value() or 3.0
        self.c_bleed.blockSignals(True); self.c_bleed.setValue(self.canvas.bleed_mm); self.c_bleed.blockSignals(False)
        nm = card.name if card else "Global back"
        shared = sum(1 for dk in proj.data.decks for c in dk.cards for cid in ([c.front, c.back] + [v.front for v in c.variants]) if cid == d.id)
        self.c_label.setText(f"<b>{nm}</b> — {side}" + (f" (variant)" if variant_id else "") + f"<br>design: {d.name}" + (f"<br><span style='color:#d08000'>Shared by {shared} slots: edits affect all.</span>" if shared > 1 or card is None else ""))
        self._fill_card(); self.rebuild_tree(); self._fill_props(); self.canvas.fit(); self._update_undo()
        self.mw.statusBar().showMessage(f"Editing {nm} ({side})", 4000)

    def _new_blank(self, like, name, kind):
        from ..model import Design
        w, h, r = (like.width, like.height, like.radius) if like else (63.5, 88.9, 3.0)
        d = Design(name=name, width=w, height=h, radius=r, kind=kind); self.mw.project.data.designs[d.id] = d; return d

    def commit(self, label="edit", merge=None, rebuild=True):
        if not self.design: return
        if self.hist.commit(label):
            self.mw.project.bump(self.design.id); self.mw.project.touch()
            self._flush.start()
        if rebuild: self.rebuild_tree()
        self._update_undo(); self.canvas.update()

    def _notify(self):
        if self.design:
            self.designChanged.emit(self.design.id); self.projectEdited.emit()

    def _update_undo(self):
        self.act_undo.setEnabled(bool(self.hist and self.hist.can_undo)); self.act_redo.setEnabled(bool(self.hist and self.hist.can_redo))

    def undo(self):
        if self.hist and self.hist.undo(): self._after_undo()

    def redo(self):
        if self.hist and self.hist.redo(): self._after_undo()

    def _after_undo(self):
        ids = [i for i in self.canvas.selected if find_layer(self.design.layers, i)]
        self.canvas.selected = ids; self.mw.project.bump(self.design.id); self.mw.project.touch()
        self.rebuild_tree(); self._fill_props(); self._fill_card(); self._update_undo(); self.canvas.update(); self._flush.start()

    # ------------------------------------------------------------------ actions
    def sel(self): return self.canvas.sel_layers()

    def _create_at(self, tool, x, y, w, h):
        if not self.design: return
        self.set_tool("select")
        if tool == "text":
            l = Layer.make("text", x=x, y=y, w=max(w, 10), h=max(h, 6), props={"text": "Text", "size_pt": 14.0})
        else:
            l = Layer.make("shape", name=tool.capitalize(), x=x, y=y, w=w, h=(h if tool != "line" else max(h, 0.01)), props={"kind": tool})
            if tool == "line": l.props.update(stroke_w=0.5, fill="")
        E.add_layer(self.design, l); self.canvas.select([l.id]); self.commit("add " + tool)

    def _quick(self, tool):
        if not self.design: return
        self._create_at(tool, self.design.width * 0.2, self.design.height * 0.4, self.design.width * 0.6, 10 if tool == "text" else self.design.height * 0.2)

    @staticmethod
    def _has_alpha(path):
        from PIL import Image
        try:
            with Image.open(path) as im:
                if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
                    a = im.convert("RGBA").getchannel("A"); return a.getextrema()[0] < 250
        except Exception:
            pass
        return False

    def place_image(self, l, mode):
        """Position an image layer relative to the card: cover / contain / stretch (all centred on the card, bleed included)."""
        d = self.design; bl = d.art_bleed
        l.x, l.y, l.w, l.h = -bl, -bl, d.width + 2 * bl, d.height + 2 * bl
        l.rotation = 0.0; l.flip_h = l.flip_v = False
        l.props.update(fit={"cover": "fill", "contain": "fit", "stretch": "stretch"}[mode], zoom=1.0, offset=[0.0, 0.0])

    def add_image(self, path=None, mode="auto"):
        if not self.design: return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Add image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        if not path: return
        try: h = self.mw.project.add_asset_file(path, "image")
        except Exception as e: QMessageBox.critical(self, "Image", str(e)); return
        info = self.mw.project.data.assets[h]; d = self.design
        if mode == "auto":
            mode = "stretch" if (d.layers and self._has_alpha(path)) else "cover"
        l = Layer.make("image", name=os.path.splitext(os.path.basename(path))[0], props={"asset": h})
        if mode == "free":
            s = min(d.width / info.width, d.height / info.height) * 0.6
            l.w, l.h = info.width * s, info.height * s; l.x, l.y = (d.width - l.w) / 2, (d.height - l.h) / 2; l.props["fit"] = "stretch"
        else:
            self.place_image(l, mode)
        E.add_layer(d, l); self.canvas.select([l.id]); self.commit("add image")

    def _place_selected(self, mode):
        l = self._single()
        if l and l.type == "image" and self.design:
            self.place_image(l, mode); self.commit("place image"); self._fill_props()

    def add_svg(self):
        if not self.design: return
        p, _ = QFileDialog.getOpenFileName(self, "Add SVG", "", "SVG (*.svg)")
        if not p: return
        h = self.mw.project.add_asset_file(p, "svg"); d = self.design
        l = Layer.make("svg", name=os.path.basename(p), x=d.width * .2, y=d.height * .2, w=d.width * .6, h=d.width * .6, props={"asset": h, "fit": "fit"})
        E.add_layer(d, l); self.canvas.select([l.id]); self.commit("add svg")

    def add_font(self):
        p, _ = QFileDialog.getOpenFileName(self, "Import font", "", "Fonts (*.ttf *.otf)")
        if not p: return
        self.mw.project.add_asset_file(p, "font"); fams = load_project_fonts(self.mw.project)
        self.t_font.clear(); self.t_font.addItems(sorted(set(QFontDatabase.families())))
        self.mw.project.touch(); self.canvas.update()
        QMessageBox.information(self, "Font", "Font embedded in the project. Choose it by name in the text properties.")

    def replace_image(self):
        l = self._single()
        if not l or l.type != "image": return
        p, _ = QFileDialog.getOpenFileName(self, "Replace image (keeps layout)", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)")
        if p:
            l.props["asset"] = self.mw.project.add_asset_file(p, "image"); self.commit("replace image"); self._fill_props()

    def _edit_text(self, lid):
        self.tabs.setCurrentIndex(1); self.t_text.setFocus(); self.t_text.selectAll()

    def delete(self):
        if self.design and self.canvas.selected:
            E.remove_layers(self.design, [i for i in self.canvas.selected if not (find_layer(self.design.layers, i) or Layer()).locked]); self.canvas.select([]); self.commit("delete")

    def duplicate(self):
        if self.design and self.canvas.selected:
            new = E.duplicate_layers(self.design, self.canvas.selected); self.canvas.select([l.id for l in new]); self.commit("duplicate")

    def copy(self):
        if self.design and self.canvas.selected:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(E.copy_layers(self.design, self.canvas.selected))

    def paste(self):
        if not self.design: return
        from PySide6.QtWidgets import QApplication
        t = QApplication.clipboard().text()
        try: new = E.paste_layers(self.design, t)
        except Exception: return
        if new: self.canvas.select([l.id for l in new]); self.commit("paste")

    def select_all(self):
        if self.design: self.canvas.select([l.id for l in self.design.layers if not l.locked])

    def group(self):
        if self.design and len(self.canvas.selected) >= 1:
            g = E.group_layers(self.design, self.canvas.selected)
            if g: self.canvas.select([g.id]); self.commit("group")

    def make_mask_group(self):
        if self.design and len(self.canvas.selected) >= 2:
            g = E.group_layers(self.design, self.canvas.selected, "Masked group")
            if g: g.mask_first_child = True; self.canvas.select([g.id]); self.commit("mask group")

    def ungroup(self):
        for l in self.sel():
            if l.type == "group":
                kids = E.ungroup(self.design, l.id); self.canvas.select([k.id for k in kids] if kids else []); self.commit("ungroup")

    def reorder(self, where):
        for lid in (reversed(self.canvas.selected) if where in ("down", "back") else self.canvas.selected):
            E.reorder(self.design, lid, where)
        self.commit("reorder")

    def align(self, mode):
        s = self.sel()
        if not s: return
        E.align_layers(s, mode, (0, 0, self.design.width, self.design.height) if len(s) == 1 else None); self.commit("align")

    def distribute(self, axis):
        s = self.sel()
        if len(s) > 2: E.distribute_layers(s, axis); self.commit("distribute")

    def flip(self, horizontal):
        s = self.sel()
        if s: E.flip_layers(s, horizontal); self.commit("flip")

    def rotate90(self):
        s = self.sel()
        if s: E.rotate_layers(s, 90); self.commit("rotate")

    def toggle_finish(self):
        for l in self.sel(): l.role = "print" if l.role == "finish" else "finish"
        self.commit("finish role")

    # drag & drop images onto the canvas ---------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")): self.add_image(p)


def QTreeWidgetItemIterator_all(tree):
    out = []
    def rec(it):
        out.append(it)
        for i in range(it.childCount()): rec(it.child(i))
    for i in range(tree.topLevelItemCount()): rec(tree.topLevelItem(i))
    return out
