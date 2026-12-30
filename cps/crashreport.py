"""Crash reporting: Python exceptions and hard crashes are written to report files; nothing is ever sent anywhere.

* Unhandled Python exceptions (also those raised inside Qt event handlers) are saved to `reports/` and the user is shown a
  non-fatal dialog (rate limited) with the report location.
* Hard crashes (access violations etc.) leave a `fault.log` with Python stacks (faulthandler); a lock file that is not
  removed on clean exit tells the next start that the previous session ended abnormally.
"""
from __future__ import annotations

import faulthandler
import os
import platform
import sys
import time
import traceback
from pathlib import Path

_state = {"dir": None, "fault": None, "last_dialog": 0.0, "count": 0, "context": lambda: ""}
MAX_REPORTS = 30


def reports_dir() -> Path:
    d = _state["dir"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def _env_text(version):
    try:
        from PySide6 import __version__ as pyside
        from PySide6.QtCore import qVersion
        qt = f"PySide6 {pyside}, Qt {qVersion()}"
    except Exception:
        qt = "Qt unknown"
    return (f"Card Print Studio {version}\nTime: {time.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Python {sys.version.split()[0]} ({'frozen' if getattr(sys, 'frozen', False) else 'source'}), {qt}\n"
            f"OS: {platform.platform()}\n")


def _prune():
    files = sorted(reports_dir().glob("crash_*.txt"), key=lambda p: p.stat().st_mtime)
    for p in files[:-MAX_REPORTS]:
        p.unlink(missing_ok=True)


def write_report(kind: str, body: str, version="") -> Path:
    name = f"crash_{time.strftime('%Y%m%d_%H%M%S')}_{_state['count']:02d}.txt"
    _state["count"] += 1
    p = reports_dir() / name
    ctx = ""
    try: ctx = _state["context"]()
    except Exception: pass
    p.write_text(f"{kind}\n{'=' * 60}\n{_env_text(version)}{ctx}\n{body}\n", "utf-8")
    _prune()
    return p


def install(data_dir, version, context=None):
    """Call once at start-up, before creating the main window. Returns the report of an abnormal previous exit, if any."""
    _state["dir"] = Path(data_dir) / "crash_reports"
    if context: _state["context"] = context
    d = reports_dir()
    lock = d / "session.lock"; fault = d / "fault.log"
    previous = None
    if lock.exists():
        txt = ""
        try: txt = fault.read_text("utf-8", "replace").strip()
        except Exception: pass
        body = ("The previous session did not exit normally (hard crash, power loss or the process was killed).\n\n"
                + (f"Python stacks at the time of the crash:\n{txt}" if txt else "No stack information was captured."))
        previous = write_report("PREVIOUS SESSION ENDED ABNORMALLY", body, version)
    lock.write_text(str(os.getpid()), "utf-8")
    _state["fault"] = open(fault, "w", buffering=1, encoding="utf-8")
    faulthandler.enable(_state["fault"], all_threads=True)
    if sys.stderr is None: sys.stderr = _state["fault"]
    if sys.stdout is None: sys.stdout = _state["fault"]

    def hook(t, v, tb):
        if issubclass(t, KeyboardInterrupt):
            return
        text = "".join(traceback.format_exception(t, v, tb))
        try:
            path = write_report(f"UNHANDLED EXCEPTION: {t.__name__}: {v}", text, version)
        except Exception:
            return
        try: sys.__stderr__ and sys.__stderr__.write(text)
        except Exception: pass
        _notify(path)
    sys.excepthook = hook
    return previous


def _notify(path: Path):
    """Show a non-blocking dialog, at most one every 10 s so an error loop cannot flood the screen."""
    now = time.time()
    if now - _state["last_dialog"] < 10:
        return
    _state["last_dialog"] = now
    try:
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is None:
            return
        QTimer.singleShot(0, lambda: show_dialog(path))
    except Exception:
        pass


def show_dialog(path: Path, previous=False):
    from PySide6.QtWidgets import QApplication, QMessageBox
    box = QMessageBox(QApplication.activeWindow())
    box.setIcon(QMessageBox.Warning if not previous else QMessageBox.Information)
    box.setWindowTitle("Card Print Studio - problem report")
    if previous:
        box.setText("The last session ended unexpectedly.")
        box.setInformativeText("A report was saved. If this keeps happening, send the report file to the developer. "
                               "Unsaved work may be recoverable from the autosave (offered at start-up).")
    else:
        box.setText("An unexpected error occurred. The application is still running.")
        box.setInformativeText("It is safest to save your work now (Ctrl+S). A report was saved; nothing was sent anywhere.")
    box.setDetailedText(Path(path).read_text("utf-8", "replace")[:6000])
    open_b = box.addButton("Open reports folder", QMessageBox.ActionRole)
    copy_b = box.addButton("Copy report", QMessageBox.ActionRole)
    box.addButton("Continue", QMessageBox.AcceptRole)
    box.exec()
    c = box.clickedButton()
    if c is open_b:
        open_folder()
    elif c is copy_b:
        QApplication.clipboard().setText(Path(path).read_text("utf-8", "replace"))


def open_folder():
    try: os.startfile(str(reports_dir()))
    except Exception: pass


def clean_exit():
    """Mark the session as ended normally."""
    try:
        faulthandler.disable()
        if _state["fault"]: _state["fault"].close()
        (reports_dir() / "session.lock").unlink(missing_ok=True)
    except Exception:
        pass
