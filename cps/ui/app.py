"""Application entry point and the packaged-exe GUI self test."""
from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path

from .. import APP_NAME, __version__


def load_bundled_fonts():
    """Make the fonts in assets/fonts usable in designs without installing them in Windows."""
    from PySide6.QtGui import QFontDatabase
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return [f for p in sorted((root / "assets" / "fonts").glob("*.[ot]tf"))
            for f in QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(str(p)))]


def _qapp(dark=True):
    from PySide6.QtWidgets import QApplication
    from .common import apply_theme
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME); app.setOrganizationName("CardPrintStudio")
    apply_theme(app, dark)
    load_bundled_fonts()
    return app


_ctx = {}


def _crash_context():
    """Non-personal state that helps reproduce a problem (no file contents, no user identity)."""
    w = _ctx.get("w")
    if w is None: return ""
    try:
        d = w.project.data
        ws = ("designer", "deck", "print", "profiles")[w.stack.currentIndex()]
        return (f"Workspace: {ws}\nProject: {d.name} (format {d.format_version}), {sum(len(k.cards) for k in d.decks)} cards, "
                f"{len(d.designs)} designs, {len(d.assets)} assets, dirty={w.project.dirty}\n"
                f"Editing: {getattr(w.designer.design, 'name', None)}\n")
    except Exception as e:
        return f"(context unavailable: {e})\n"


def startup_path(argv, reopen_last=True):
    """Project to open at start: the one given on the command line, else the most recently used one that still exists."""
    path = next((a for a in argv if a.lower().endswith(".cpsproj")), None)
    if path or not reopen_last: return path
    from ..project import recent_projects
    recent = recent_projects(1)
    return recent[0] if recent else None


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--selftest" in argv:
        i = argv.index("--selftest")
        out = argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("--") else "selftest_output"
        return selftest(out)
    from .main_window import MainWindow
    from PySide6.QtCore import QSettings, QTimer
    dark = QSettings("CardPrintStudio", "CardPrintStudio").value("dark", True, bool)
    app = _qapp(dark)
    from .. import crashreport
    from ..project import Project, add_recent, app_data_dir
    prev_report = crashreport.install(app_data_dir(), __version__, lambda: _crash_context())
    app.aboutToQuit.connect(crashreport.clean_exit)
    proj = None; path = startup_path(argv, QSettings("CardPrintStudio", "CardPrintStudio").value("reopen_last", True, bool))
    if path:
        try:
            proj = Project.open(path); add_recent(path)
        except Exception as e:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.critical(None, APP_NAME, f"Could not open {path}:\n{e}")
    w = MainWindow(proj, dark)
    _ctx["w"] = w
    if os.environ.get("CPS_TEST_CRASH") == "hard":      # used only to verify the crash reporter in the packaged exe
        QTimer.singleShot(1500, lambda: __import__("ctypes").string_at(0))
    elif os.environ.get("CPS_TEST_CRASH") == "exception":
        QTimer.singleShot(1500, lambda: 1 / 0)
    w.show()
    if prev_report:
        QTimer.singleShot(300, lambda: crashreport.show_dialog(prev_report, previous=True))
    if "--edit" in argv:
        name = argv[argv.index("--edit") + 1]
        c = next((c for c in w.current_deck().cards if c.name == name), None)
        if c: w.edit_card(c.id, "front", "")
    else:
        QTimer.singleShot(400, w.offer_recovery)
    return app.exec()


def selftest(outdir):
    """Drive the real GUI end to end: build the sample, visit every workspace, export, save/reopen. Writes screenshots + report.json."""
    out = Path(outdir).resolve(); out.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("CPS_DATA_DIR", str(out / "appdata"))
    report = {"app": APP_NAME, "version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "steps": [], "ok": True}
    t0 = time.time()

    def step(name, fn):
        t = time.time()
        try:
            res = fn(); report["steps"].append({"step": name, "ok": True, "seconds": round(time.time() - t, 2), "detail": res if isinstance(res, (str, int, float, dict, list)) else None})
        except Exception:
            report["ok"] = False; report["steps"].append({"step": name, "ok": False, "error": traceback.format_exc()})

    app = _qapp(True)
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from .main_window import MainWindow
    from ..samples import build_sample_project
    w = MainWindow(None, True); w.resize(1500, 940); w.show()

    def pump(ms=300):
        loop = QEventLoop(); QTimer.singleShot(ms, loop.quit); loop.exec(); app.processEvents()

    def shot(name):
        pump(500); w.grab().save(str(out / f"{name}.png"))

    def load_sample():
        p = build_sample_project(str(out / "sample_art")); w.set_project(p); w.goto(1); return f"{sum(len(d.cards) for d in p.data.decks)} cards"
    step("build + load sample project", load_sample)
    step("deck manager screenshot", lambda: shot("01_deck_manager"))

    def designer():
        deck = w.current_deck(); c = deck.cards[1]
        w.edit_card(c.id, "front", ""); pump(400)
        d = w.designer; assert d.design is not None and len(d.design.layers) > 0
        d.canvas.select([d.design.layers[-1].id]); shot("02_designer")
        n = len(d.design.layers); d._quick("text"); assert len(d.design.layers) == n + 1; d.undo(); assert len(d.design.layers) == n; d.redo(); d.undo()
        return f"{n} layers"
    step("designer edit/undo/redo", designer)

    def designer_back():
        w.edit_card("__global__", "back", ""); pump(300); shot("03_designer_back"); return w.designer.design.name
    step("designer global back", designer_back)

    def printing():
        w.goto(2); pump(1500); shot("04_print_studio")
        ps = w.print; assert ps.layout_res is not None and ps.layout_res.sheets
        for v in ("Back", "Side by side", "See-through"):
            ps.view_combo.setCurrentText(v); pump(500)
        shot("05_print_studio_seethrough")
        return f"{len(ps.layout_res.sheets)} sheets"
    step("print studio layout + views", printing)

    def exports():
        from .. import job
        deck = w.current_deck(); proj = w.project
        folder = out / "job"
        job.export_job(proj, deck, str(folder), proj.settings, job.JobOptions(card_images=False))
        n = sum(1 for _ in folder.rglob("*") if _.is_file())
        assert n > 5
        return f"{n} files in job folder"
    step("export job package", exports)

    def profiles():
        w.goto(3); pump(400); shot("06_profiles"); return len(w.project.data.materials)
    step("profiles workspace", profiles)

    def light():
        w.toggle_theme(); w.goto(1); pump(500); shot("07_light_theme"); w.toggle_theme(); return "ok"
    step("light theme", light)

    def saveopen():
        p = out / "roundtrip.cpsproj"; w.project.save(str(p)); from ..project import Project
        q = Project.open(str(p)); assert sum(len(d.cards) for d in q.data.decks) == sum(len(d.cards) for d in w.project.data.decks)
        w.project.dirty = False; return f"{p.stat().st_size // 1024} KB"
    step("save / reopen project", saveopen)

    def calwiz():
        from .calwizard import CalibrationWizard
        dlg = CalibrationWizard(w); dlg.show(); pump(300); dlg.grab().save(str(out / "08_calibration.png")); dlg.close(); return "ok"
    step("calibration wizard", calwiz)

    report["seconds"] = round(time.time() - t0, 1)
    (out / "selftest_report.json").write_text(json.dumps(report, indent=1), "utf-8")
    print(json.dumps({"ok": report["ok"], "steps": [(s["step"], s["ok"]) for s in report["steps"]]}, indent=1))
    w.project.dirty = False
    w.close()
    return 0 if report["ok"] else 1
