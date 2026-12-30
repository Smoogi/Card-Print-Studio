"""Main window: four workspaces, menus, project lifecycle, autosave and crash recovery."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QInputDialog, QLabel, QMainWindow, QMessageBox, QStackedWidget, QToolBar,
                               QToolButton, QWidget)

from .. import APP_NAME, __version__, project as P
from .. import editing as E
from ..project import Project, ProjectError
from .calwizard import CalibrationWizard
from .common import apply_theme, install_wheel_guard, make_icon
from .deckmgr import DeckManager
from .designer import DesignerWorkspace
from .printstudio import PrintStudio
from .icons import icon as line_icon
from .. import cardrefs
from .profiles_ui import ProfilesWorkspace

WORKSPACES = ("Card Designer", "Deck Manager", "Print && Cut Studio", "Profiles", "Rulebook", "Inserts")     # page order inside the window (goto index)
NAV_ORDER = (0, 1, 2, 4, 5, 3)          # order on screen: the way a game gets made, with Profiles (settings) last
DECK_PAGES = (0, 1, 2)                  # pages where the deck picker means something


def resource_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) if base else Path(__file__).resolve().parents[2]


class MainWindow(QMainWindow):
    def __init__(self, project: Project | None = None, dark: bool | None = None):
        super().__init__()
        install_wheel_guard()
        self.settings = QSettings("CardPrintStudio", "CardPrintStudio")
        self.project = project or Project()
        self.deck_index = 0
        self.dark = self.settings.value("dark", True, bool) if dark is None else dark
        self.setWindowTitle(APP_NAME); self.resize(1480, 920)
        ico = resource_dir() / "assets" / "icon.ico"
        if ico.exists():
            from PySide6.QtGui import QIcon
            self.setWindowIcon(QIcon(str(ico)))
        self.stack = QStackedWidget(); self.setCentralWidget(self.stack)
        self._card_names = cardrefs.names_by_id(self.project)      # to notice renames (see sync_card_refs)
        self.designer = DesignerWorkspace(self); self.decks = DeckManager(self); self.print = PrintStudio(self); self.profiles = ProfilesWorkspace(self)
        from .rulebookws import RulebookWorkspace
        self.rulebook = RulebookWorkspace(self)
        from .insertws import InsertWorkspace
        self.inserts = InsertWorkspace(self)
        for w in (self.designer, self.decks, self.print, self.profiles, self.rulebook, self.inserts): self.stack.addWidget(w)
        self._build_toolbar(); self._build_menus()
        self.statusBar().showMessage("Ready")
        self.proj_label = QLabel(); self.statusBar().addPermanentWidget(self.proj_label)
        self.decks.deckEdited.connect(self.project_modified)
        self.decks.editRequested.connect(self.edit_card)
        self.decks.printSelectionRequested.connect(self.print_selection)
        self.decks.saveTemplateRequested.connect(self.save_card_template)
        self.decks.deckEdited.connect(self.sync_card_refs)
        self.decks.compareRequested.connect(lambda cid: (self.goto(2), self.print.show_history()))
        self.designer.designChanged.connect(self._design_changed)
        self.designer.projectEdited.connect(self._title)
        self.print.changed.connect(self._title)
        self.autosave_timer = QTimer(self); self.autosave_timer.setInterval(60_000); self.autosave_timer.timeout.connect(self.autosave)
        self.autosave_timer.start()
        self.set_project(self.project, first=True)
        self.goto(1)
        geo = self.settings.value("geometry")
        if geo: self.restoreGeometry(geo)

    # ------------------------------------------------------------------ project plumbing
    def current_deck(self):
        decks = self.project.data.decks
        self.deck_index = max(0, min(self.deck_index, len(decks) - 1))
        return decks[self.deck_index]

    def deck(self): return self.current_deck()

    def set_project(self, proj, first=False):
        old = self.project
        self.project = proj; self._card_names = cardrefs.names_by_id(proj)
        if not first and old is not proj:
            try: old.close()
            except Exception: pass
        self.deck_index = 0
        self.designer.project_changed(); self.decks.reload(); self.print.clear_selection(); self.print.load_settings(); self.profiles.refresh(); self.rulebook.refresh() if hasattr(self, "rulebook") else None; self.inserts.refresh() if hasattr(self, "inserts") else None
        self._fill_deck_combo(); self._title()

    def sync_card_refs(self):
        """Carry card renames into the rulebook text, whichever screen or import did the renaming."""
        n = cardrefs.sync_renames(self.project, self._card_names)
        self._card_names = cardrefs.names_by_id(self.project)
        if n: self.statusBar().showMessage(f"Updated {n} card reference(s) in the rulebook", 6000)

    def project_modified(self):
        self.project.touch(); self.print.schedule(); self._title()

    def _design_changed(self, did):
        self.decks.refresh_rows(); self.print.schedule(); self._title()

    def _title(self):
        p = self.project
        name = os.path.basename(p.path) if p.path else "(unsaved)"
        self.setWindowTitle(f"{'*' if p.dirty else ''}{p.data.name} — {name} — {APP_NAME}")
        self.proj_label.setText(("modified  " if p.dirty else "saved  ") + (p.path or ""))

    def autosave(self):
        if self.project.dirty:
            try: P.autosave(self.project)
            except Exception as e: self.statusBar().showMessage(f"Autosave failed: {e}", 5000)

    def maybe_save(self) -> bool:
        if not self.project.dirty: return True
        r = QMessageBox.question(self, APP_NAME, f"Save changes to '{self.project.data.name}'?", QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Cancel: return False
        if r == QMessageBox.Save: return self.save()
        return True

    # ------------------------------------------------------------------ file actions
    def new_project(self):
        if not self.maybe_save(): return
        n, ok = QInputDialog.getText(self, "New project", "Project name:", text="New card project")
        if not ok: return
        p = Project(); p.data.name = n; self._swap(p)

    def _swap(self, p):
        P.clear_autosave(self.project); self.set_project(p); self.goto(1)

    def open_project(self, path=None):
        if not self.maybe_save(): return
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, "Open project", "", "Card Print Studio project (*.cpsproj)")
        if not path: return
        try: p = Project.open(path)
        except ProjectError as e: QMessageBox.critical(self, "Open project", str(e)); return
        except Exception as e: QMessageBox.critical(self, "Open project", f"Could not open the project:\n{e}"); return
        P.add_recent(path); self._swap(p); self._build_recent()
        if p.migrated_from is not None:
            QMessageBox.information(self, "Project migrated", f"The project used format {p.migrated_from} and was upgraded. A backup copy (.v{p.migrated_from}.bak) is written when you save.")

    def save(self) -> bool:
        if not self.project.path: return self.save_as()
        return self._do_save(self.project.path)

    def save_as(self) -> bool:
        p, _ = QFileDialog.getSaveFileName(self, "Save project", self.project.data.name + ".cpsproj", "Card Print Studio project (*.cpsproj)")
        if not p: return False
        if not p.lower().endswith(".cpsproj"): p += ".cpsproj"
        return self._do_save(p)

    def _do_save(self, path):
        self.sync_card_refs()
        try: self.project.save(path)
        except Exception as e: QMessageBox.critical(self, "Save failed", str(e)); return False
        P.add_recent(path); P.clear_autosave(self.project); self._title(); self._build_recent()
        self.statusBar().showMessage(f"Saved {path}", 4000); return True

    def duplicate_project(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save a copy of the project", self.project.data.name + " copy.cpsproj", "Card Print Studio project (*.cpsproj)")
        if p:
            try: self.project.write_copy(p); self.statusBar().showMessage(f"Copy written: {p}", 4000)
            except Exception as e: QMessageBox.critical(self, "Save copy", str(e))

    def rename_project(self):
        n, ok = QInputDialog.getText(self, "Project name", "Name:", text=self.project.data.name)
        if ok and n: self.project.data.name = n; self.project.touch(); self._title()

    def project_info(self):
        d = self.project.data
        used = sum(i.size for i in d.assets.values())
        unused = self.project.unused_assets()
        QMessageBox.information(self, "Project", f"{d.name}\nformat {d.format_version}, app {d.app_version}\n"
                                f"{sum(len(k.cards) for k in d.decks)} cards in {len(d.decks)} deck(s), {len(d.designs)} designs, {len(d.assets)} assets "
                                f"({used / 1048576:.1f} MB, {len(unused)} unused)\n{len(d.print_history)} print job(s) recorded\n{self.project.path or '(not saved yet)'}")

    def recover(self, meta):
        try: p = Project.open(meta["file"])
        except Exception as e: QMessageBox.critical(self, "Recovery", str(e)); return
        p.path = meta.get("path") or None; p.dirty = True
        self.set_project(p); self.goto(1)
        for ext in (".cpsproj", ".json"): Path(meta["file"]).with_suffix(ext).unlink(missing_ok=True)

    def offer_recovery(self):
        for meta in P.pending_recoveries():
            if self.project.data.id == meta.get("id"): continue
            r = QMessageBox.question(self, "Recover unsaved work", f"An autosaved version of '{meta.get('name')}' ({meta.get('time')}) was found "
                                     "(the application may have closed unexpectedly).\n\nRecover it?", QMessageBox.Yes | QMessageBox.No)
            if r == QMessageBox.Yes: self.recover(meta); return
            Path(meta["file"]).with_suffix(".cpsproj").unlink(missing_ok=True); Path(meta["file"]).with_suffix(".json").unlink(missing_ok=True)

    def open_sample(self):
        if not self.maybe_save(): return
        from ..samples import build_sample_project
        from ..project import app_data_dir
        self.statusBar().showMessage("Building sample project…"); QApplication.setOverrideCursor(Qt.WaitCursor)
        try: p = build_sample_project(str(app_data_dir() / "sample_art"))
        finally: QApplication.restoreOverrideCursor()
        self._swap(p)

    # ------------------------------------------------------------------ navigation
    def goto(self, i):
        if i != self.stack.currentIndex(): self.statusBar().clearMessage()          # a message about the last screen is stale here
        for a in self.deck_tools: a.setVisible(i in DECK_PAGES)
        self.sync_card_refs()
        self.stack.setCurrentIndex(i)
        for k, a in enumerate(self.ws_actions): a.setChecked(k == i)
        if i == 1: self.decks.reload() if self._deck_dirty else self.decks.refresh_rows()
        elif i == 2: self.print.refresh_profiles(); self.print.schedule()
        elif i == 3: self.profiles.refresh()
        elif i == 4: self.rulebook.refresh()
        elif i == 5: self.inserts.refresh()
        elif i == 0: self.designer.refresh_templates()

    _deck_dirty = False

    def edit_card(self, card_id, side, variant_id):
        self.goto(0); self.designer.edit(card_id, side, variant_id)

    def print_selection(self, ids):
        self.print.set_selection(ids, f"{len(ids)} selected card(s)"); self.goto(2)

    def save_card_template(self, card_id):
        c, _ = self.project.card(card_id)
        d = self.project.data.designs.get(c.front) if c else None
        if not d: return
        n, ok = QInputDialog.getText(self, "Save template", "Template name:", text=d.name)
        if ok and n: E.make_template_from_design(self.project, d, n); self.designer.refresh_templates(); self._title()

    def open_calibration_wizard(self):
        CalibrationWizard(self).exec(); self.print.refresh_profiles(); self.print.schedule()

    # ------------------------------------------------------------------ deck selector
    def _fill_deck_combo(self):
        self.deck_combo.blockSignals(True); self.deck_combo.clear()
        for k in self.project.data.decks: self.deck_combo.addItem(k.name)
        self.deck_combo.setCurrentIndex(self.deck_index); self.deck_combo.blockSignals(False)

    def _deck_changed(self, i):
        if i < 0: return
        self.deck_index = i; self.decks.reload(); self.print.clear_selection(); self.print.schedule()

    def new_deck(self):
        from ..model import Deck
        n, ok = QInputDialog.getText(self, "New deck", "Deck name:", text=f"Deck {len(self.project.data.decks) + 1}")
        if ok and n:
            self.project.data.decks.append(Deck(name=n)); self.deck_index = len(self.project.data.decks) - 1; self.project.touch(); self._fill_deck_combo(); self._deck_changed(self.deck_index)

    def rename_deck(self):
        d = self.current_deck(); n, ok = QInputDialog.getText(self, "Rename deck", "Name:", text=d.name)
        if ok and n: d.name = n; self.project.touch(); self._fill_deck_combo(); self._title()

    # ------------------------------------------------------------------ chrome
    def _build_toolbar(self):
        tb = QToolBar("Workspaces"); tb.setMovable(False); tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon); tb.setIconSize(QSize(20, 20))
        self.addToolBar(Qt.TopToolBarArea, tb)
        self.ws_actions = []
        grp = QActionGroup(self); grp.setExclusive(True)
        short = ("Designer", "Decks", "Print && Cut", "Profiles", "Rulebook", "Inserts")
        icons = ("designer", "decks", "print", "profiles", "rulebook", "inserts")
        self.ws_actions = [None] * len(WORKSPACES)                 # indexed by page, whatever the order on screen
        for pos, i in enumerate(NAV_ORDER):
            a = QAction(line_icon(icons[i]), WORKSPACES[i], self); a.setIconText(short[i]); a.setCheckable(True); a.setShortcut(QKeySequence(f"Ctrl+{pos + 1}"))
            a.setToolTip(f"{WORKSPACES[i].replace('&&', '&')}  (Ctrl+{pos + 1})")
            a.triggered.connect(lambda _=False, i=i: self.goto(i))
            if i == 3: tb.addSeparator()
            grp.addAction(a); tb.addAction(a); self.ws_actions[i] = a
        self.deck_tools = [tb.addSeparator(), tb.addWidget(QLabel(" Deck: "))]
        self.deck_combo = QComboBox(); self.deck_combo.setMinimumWidth(160); self.deck_combo.currentIndexChanged.connect(self._deck_changed); self.deck_tools.append(tb.addWidget(self.deck_combo))
        b = QToolButton(); b.setText("+"); b.setToolTip("New deck"); b.clicked.connect(self.new_deck); self.deck_tools.append(tb.addWidget(b))
        b = QToolButton(); b.setText("✎"); b.setToolTip("Rename deck"); b.clicked.connect(self.rename_deck); self.deck_tools.append(tb.addWidget(b))

    def _build_menus(self):
        mb = self.menuBar()
        f = mb.addMenu("&File")
        def add(menu, text, fn, key=None):
            a = QAction(text, self); a.triggered.connect(lambda *_: fn())
            if key: a.setShortcut(QKeySequence(key))
            menu.addAction(a); return a
        add(f, "&New project…", self.new_project, "Ctrl+N"); add(f, "&Open…", self.open_project, "Ctrl+O")
        self.recent_menu = f.addMenu("Open &recent"); self._build_recent()
        self.reopen_act = QAction("Open my last project at start-up", self, checkable=True)
        self.reopen_act.setChecked(self.settings.value("reopen_last", True, bool))
        self.reopen_act.toggled.connect(lambda v: self.settings.setValue("reopen_last", v)); f.addAction(self.reopen_act)
        add(f, "Open &sample project (Love Letter style)", self.open_sample)
        f.addSeparator(); add(f, "&Print…", lambda: (self.goto(2), self.print.print_job("duplex")), "Ctrl+P")
        f.addSeparator(); add(f, "&Save", self.save, "Ctrl+S"); add(f, "Save &as…", self.save_as, "Ctrl+Shift+S"); add(f, "Save a &copy…", self.duplicate_project)
        add(f, "Rename project…", self.rename_project); add(f, "Project information", self.project_info)
        f.addSeparator(); add(f, "E&xit", self.close, "Alt+F4")
        e = mb.addMenu("&Edit")
        add(e, "&Undo (designer)", self.designer.undo); add(e, "&Redo (designer)", self.designer.redo)
        e.addSeparator(); add(e, "Import images into deck…", lambda: (self.goto(1), self.decks.import_images()), "Ctrl+I")
        add(e, "Remove unused assets", self.purge_assets)
        v = mb.addMenu("&View")
        for i in NAV_ORDER: add(v, WORKSPACES[i].replace("&", "&&"), lambda i=i: self.goto(i))
        v.addSeparator(); self.theme_act = add(v, "Toggle dark / light theme", self.toggle_theme, "Ctrl+T")
        t = mb.addMenu("&Templates")
        add(t, "Open template panel", lambda: (self.goto(0), self.designer.tabs.setCurrentIndex(3)))
        h = mb.addMenu("&Help")
        add(h, "User guide", self.open_guide); add(h, "Third-party licences", lambda: self.open_doc("THIRD_PARTY_LICENSES.md")); add(h, "Open crash reports folder", lambda: __import__("cps.crashreport", fromlist=["x"]).open_folder()); add(h, "About", self.about)

    def _build_recent(self):
        self.recent_menu.clear()
        for p in P.recent_projects():
            a = QAction(p, self); a.triggered.connect(lambda _=False, p=p: self.open_project(p)); self.recent_menu.addAction(a)
        if not self.recent_menu.actions(): self.recent_menu.addAction("(none)").setEnabled(False)

    def toggle_theme(self):
        self.dark = not self.dark; self.settings.setValue("dark", self.dark); apply_theme(QApplication.instance(), self.dark)
        self.designer.canvas.update(); self.print.preview.update()

    def purge_assets(self):
        un = self.project.unused_assets()
        if not un: QMessageBox.information(self, "Assets", "No unused assets."); return
        if QMessageBox.question(self, "Remove unused assets", f"{len(un)} asset(s) are not used by any design.\nRemove them from the project? (Your original files outside the project are not affected.)") != QMessageBox.Yes: return
        for h in un:
            info = self.project.data.assets.pop(h, None)
            if info: (self.project.workdir / "assets" / f"{h}.{info.ext}").unlink(missing_ok=True)
        self.project.touch(); self._title()

    def open_doc(self, name):
        for base in (resource_dir() / "docs", resource_dir()):
            p = base / name
            if p.exists():
                os.startfile(str(p)) if sys.platform == "win32" else None; return
        QMessageBox.information(self, "Help", f"{name} not found next to the application.")

    def open_guide(self): self.open_doc("USER_GUIDE.md")

    def about(self):
        QMessageBox.about(self, APP_NAME, f"<b>{APP_NAME}</b> {__version__}<br>Offline card design, print and cut preparation.<br><br>"
                          "Hardware profiles (Epson L6270, Silhouette Cameo 5 Alpha, materials) are starter values and are <b>not verified</b> on real devices "
                          "until you record successful runs.<br>See THIRD_PARTY_LICENSES.md.")

    def closeEvent(self, e):
        if not self.maybe_save(): e.ignore(); return
        self.settings.setValue("geometry", self.saveGeometry())
        P.clear_autosave(self.project)
        e.accept()
