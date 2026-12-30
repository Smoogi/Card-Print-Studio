"""Shared UI helpers: theme, background task runner, small widgets."""
from __future__ import annotations

import threading
import traceback

from PySide6.QtCore import QObject, QSize, Qt, QThread, Signal, Slot, QTimer
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap, QImage
from PySide6.QtWidgets import (QApplication, QColorDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
                               QProgressDialog, QPushButton, QSizePolicy, QSpinBox, QToolButton, QWidget)

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QProxyStyle, QStyle

STYLE = """
* { font-size: 9pt; }
QToolButton, QPushButton { padding: 2px 6px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox { padding: 1px 3px; min-height: 18px; }
QTabBar::tab { padding: 3px 10px; }
QDockWidget::title { padding: 2px 4px; background: palette(midlight); }
QToolBar { spacing: 2px; padding: 1px; }
QHeaderView::section { padding: 1px 4px; }
QGroupBox { margin-top: 8px; padding-top: 6px; } QGroupBox::title { subcontrol-origin: margin; left: 6px; }
"""


class CheckStyle(QProxyStyle):
    """Fusion draws tick boxes that all but disappear on a dark background. Draw them with a clear border and a filled, white-ticked state."""

    def drawPrimitive(self, element, option, painter, widget=None):
        if element not in (QStyle.PE_IndicatorCheckBox, QStyle.PE_IndicatorItemViewItemCheck):
            return super().drawPrimitive(element, option, painter, widget)
        side = min(option.rect.width(), option.rect.height(), 16) - 2
        box = QRectF(0, 0, side, side); box.moveCenter(QRectF(option.rect).center())
        on = bool(option.state & QStyle.State_On); part = bool(option.state & QStyle.State_NoChange); enabled = bool(option.state & QStyle.State_Enabled)
        painter.save(); painter.setRenderHint(QPainter.Antialiasing)
        accent = QColor("#2f7fe0" if enabled else "#6b7a90")
        painter.setPen(QPen(accent if (on or part) else QColor("#9a9aa2" if enabled else "#6a6a70"), 1.4))
        painter.setBrush(accent if (on or part) else Qt.NoBrush)
        painter.drawRoundedRect(box, 3, 3)
        pen = QPen(QColor("white"), 2.0); pen.setCapStyle(Qt.RoundCap); pen.setJoinStyle(Qt.RoundJoin); painter.setPen(pen)
        x, y, w, h = box.x(), box.y(), box.width(), box.height()
        if part: painter.drawLine(QPointF(x + w * .25, y + h * .5), QPointF(x + w * .75, y + h * .5))
        elif on: painter.drawPolyline(QPolygonF([QPointF(x + w * .22, y + h * .52), QPointF(x + w * .43, y + h * .73), QPointF(x + w * .79, y + h * .30)]))
        painter.restore()


def apply_theme(app: QApplication, dark: bool):
    app.setStyle(CheckStyle("Fusion"))
    pal = QPalette()
    if dark:
        c = QColor
        pal.setColor(QPalette.Window, c(45, 45, 48)); pal.setColor(QPalette.WindowText, c(225, 225, 225))
        pal.setColor(QPalette.Base, c(30, 30, 32)); pal.setColor(QPalette.AlternateBase, c(40, 40, 43))
        pal.setColor(QPalette.Text, c(225, 225, 225)); pal.setColor(QPalette.Button, c(58, 58, 62))
        pal.setColor(QPalette.ButtonText, c(225, 225, 225)); pal.setColor(QPalette.Highlight, c(0, 120, 215))
        pal.setColor(QPalette.HighlightedText, c(255, 255, 255)); pal.setColor(QPalette.ToolTipBase, c(60, 60, 60))
        pal.setColor(QPalette.ToolTipText, c(230, 230, 230)); pal.setColor(QPalette.Midlight, c(65, 65, 70))
        pal.setColor(QPalette.Disabled, QPalette.Text, c(120, 120, 120)); pal.setColor(QPalette.Disabled, QPalette.ButtonText, c(120, 120, 120))
        pal.setColor(QPalette.PlaceholderText, c(130, 130, 130)); pal.setColor(QPalette.Link, c(90, 170, 255))
    else:
        pal = app.style().standardPalette()
    app.setPalette(pal)
    app.setStyleSheet(STYLE)
    f = QFont("Segoe UI", 9); app.setFont(f)


class Cancelled(Exception):
    pass


class _Worker(QObject):
    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.cancel_flag = threading.Event()

    def run(self):
        try:
            res = self.fn(lambda f, m="": self.progress.emit(float(f), str(m)), self.cancel_flag.is_set)
            self.done.emit(res)
        except BaseException as e:   # noqa: BLE001 - report everything to the UI
            from ..printexport import Cancelled as PC
            if isinstance(e, (PC, Cancelled)):
                self.failed.emit("__cancelled__")
            else:
                self.failed.emit("".join(traceback.format_exception_only(type(e), e)).strip() + "\n\n" + traceback.format_exc())


class _Relay(QObject):
    """Lives in the UI thread: worker signals are delivered here (queued), so dialogs/message boxes are never touched from the worker."""
    def __init__(self, prog, finish, fail, parent=None):
        super().__init__(parent)
        self._p, self._f, self._x = prog, finish, fail

    @Slot(float, str)
    def on_progress(self, f, m): self._p(f, m)

    @Slot(object)
    def on_done(self, res): self._f(res)

    @Slot(str)
    def on_failed(self, msg): self._x(msg)


def run_with_progress(parent, title, fn, on_done=None, modal=True):
    """Run fn(progress(frac, msg), is_cancelled) in a worker thread with a progress dialog and Cancel button.
    The UI stays responsive. Returns the QThread (kept alive via the dialog)."""
    dlg = QProgressDialog(title, "Cancel", 0, 1000, parent)
    dlg.setWindowTitle(title); dlg.setMinimumDuration(0); dlg.setWindowModality(Qt.WindowModal if modal else Qt.NonModal)
    dlg.setAutoClose(False); dlg.setAutoReset(False); dlg.setValue(0)
    th = QThread(parent)
    w = _Worker(fn)
    w.moveToThread(th)
    th.started.connect(w.run)
    dlg._keep = (th, w)

    def prog(f, m):
        dlg.setValue(int(max(0, min(1, f)) * 1000)); dlg.setLabelText(m or title)

    def finish(res):
        th.quit(); dlg.close()
        if on_done: on_done(res, None)

    def fail(msg):
        th.quit(); dlg.close()
        if msg == "__cancelled__":
            if on_done: on_done(None, "cancelled")
        else:
            if on_done: on_done(None, msg)
            else: QMessageBox.critical(parent, title, msg)

    relay = _Relay(prog, finish, fail, dlg)
    w.progress.connect(relay.on_progress, Qt.QueuedConnection); w.done.connect(relay.on_done, Qt.QueuedConnection)
    w.failed.connect(relay.on_failed, Qt.QueuedConnection)
    dlg.canceled.connect(w.cancel_flag.set)
    th.finished.connect(lambda: None)
    th.start()
    dlg.show()
    return th, w, dlg


def color_button(initial="#000000", allow_none=False, parent=None):
    return ColorButton(initial, allow_none, parent)


class ColorButton(QPushButton):
    changed = Signal(str)

    def __init__(self, color="#000000", allow_none=False, parent=None):
        super().__init__(parent)
        self._c = color; self.allow_none = allow_none
        self.setFixedWidth(46)
        self.clicked.connect(self._pick)
        self._paint()

    def value(self): return self._c

    def setValue(self, c, emit=False):
        self._c = c or ""; self._paint()
        if emit: self.changed.emit(self._c)

    def _paint(self):
        if self._c:
            self.setStyleSheet(f"background:{self._c}; border:1px solid #666;"); self.setText("")
        else:
            self.setStyleSheet(""); self.setText("none")

    def _pick(self):
        if self.allow_none and QApplication.keyboardModifiers() & Qt.ShiftModifier:
            self.setValue("", True); return
        col = QColorDialog.getColor(QColor(self._c or "#000000"), self, "Colour", QColorDialog.ShowAlphaChannel)
        if col.isValid():
            self.setValue(col.name(QColor.HexRgb) if col.alpha() == 255 else col.name(QColor.HexArgb), True)

    def contextMenuEvent(self, e):
        if self.allow_none:
            self.setValue("", True)


def dspin(lo=-9999, hi=9999, step=0.1, dec=2, suffix=""):
    s = QDoubleSpinBox(); s.setRange(lo, hi); s.setSingleStep(step); s.setDecimals(dec)
    if suffix: s.setSuffix(suffix)
    s.setKeyboardTracking(False)
    return s


def ispin(lo=0, hi=9999):
    s = QSpinBox(); s.setRange(lo, hi); s.setKeyboardTracking(False); return s


def pil_to_pixmap(img) -> QPixmap:
    from ..render import np_to_qimage
    import numpy as np
    a = np.array(img.convert("RGBA"))
    return QPixmap.fromImage(np_to_qimage(a))


def make_icon(text: str, bg="#3a7bd5", fg="#ffffff", size=24) -> QIcon:
    pm = QPixmap(size, size); pm.fill(Qt.transparent)
    p = QPainter(pm); p.setRenderHint(QPainter.Antialiasing, True)
    p.setBrush(QColor(bg)); p.setPen(Qt.NoPen); p.drawRoundedRect(1, 1, size - 2, size - 2, 4, 4)
    p.setPen(QColor(fg)); f = QFont("Segoe UI", int(size * 0.34), QFont.Bold); p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, text); p.end()
    return QIcon(pm)


class _WheelGuard(QObject):
    """Mouse-wheel never changes a dropdown, number box or slider (too easy to change values by accident while scrolling a
    panel). The wheel event is handed to the parent instead, so the surrounding panel scrolls normally."""

    def eventFilter(self, obj, ev):
        from PySide6.QtCore import QEvent
        from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QSlider
        if ev.type() == QEvent.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox, QSlider)):
            p = obj.parentWidget()
            if p is not None:
                QApplication.sendEvent(p, ev)
            return True
        return False


_guard = None


def install_wheel_guard(app=None):
    global _guard
    app = app or QApplication.instance()
    if app is not None and _guard is None:
        _guard = _WheelGuard(app); app.installEventFilter(_guard)


# ---------------------------------------------------------------- layout helpers (narrow-window friendly)

from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QFormLayout, QLayout, QToolButton, QVBoxLayout


class FlowLayout(QLayout):
    """Lays widgets left to right and wraps to the next line, so a row of buttons never forces the window to be wide."""

    def __init__(self, parent=None, spacing=4):
        super().__init__(parent); self._items = []; self.setSpacing(spacing); self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item): self._items.append(item)
    def count(self): return len(self._items)
    def itemAt(self, i): return self._items[i] if 0 <= i < len(self._items) else None
    def takeAt(self, i): return self._items.pop(i) if 0 <= i < len(self._items) else None
    def expandingDirections(self): return Qt.Orientation(0)
    def hasHeightForWidth(self): return True
    def heightForWidth(self, w): return self._place(QRect(0, 0, w, 0), False)
    def setGeometry(self, r): super().setGeometry(r); self._place(r, True)
    def sizeHint(self): return self.minimumSize()

    def minimumSize(self):
        s = QSize()
        for it in self._items: s = s.expandedTo(it.minimumSize())
        return s

    def _place(self, rect, apply):
        x, y, line, sp = rect.x(), rect.y(), 0, self.spacing()
        for it in self._items:
            if it.widget() is not None and it.widget().isHidden(): continue
            h = it.sizeHint()
            if x + h.width() > rect.right() + 1 and line > 0: x, y, line = rect.x(), y + line + sp, 0
            if apply: it.setGeometry(QRect(QPoint(x, y), h))
            x += h.width() + sp; line = max(line, h.height())
        return y + line - rect.y()


class Section(QWidget):
    """A collapsible settings section."""

    def __init__(self, title, content, open_=True):
        super().__init__()
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 2); v.setSpacing(2)
        self.btn = QToolButton(); self.btn.setText(title); self.btn.setCheckable(True); self.btn.setChecked(open_); self.btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.btn.setArrowType(Qt.DownArrow if open_ else Qt.RightArrow); self.btn.setStyleSheet("QToolButton{font-weight:bold;border:none;text-align:left;padding:3px}")
        self.body = content; self.body.setVisible(open_)
        self.btn.toggled.connect(self._toggle); v.addWidget(self.btn); v.addWidget(self.body)

    def _toggle(self, on):
        self.btn.setArrowType(Qt.DownArrow if on else Qt.RightArrow); self.body.setVisible(on)


def compact(root):
    """Let a settings panel shrink: long form rows wrap, and combo boxes / labels stop demanding their full text width."""
    from PySide6.QtWidgets import QComboBox, QSizePolicy
    for f in root.findChildren(QFormLayout):
        f.setRowWrapPolicy(QFormLayout.WrapLongRows); f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    for c in root.findChildren(QComboBox):
        c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); c.setMinimumContentsLength(6)
