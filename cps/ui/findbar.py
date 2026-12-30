"""Find / replace bar for a plain-text editor."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor, QTextDocument
from PySide6.QtWidgets import QCheckBox, QGridLayout, QLabel, QLineEdit, QPushButton, QWidget


class FindBar(QWidget):
    found = Signal(int)                                   # 1-based line of the match that was just selected

    def __init__(self, edit, parent=None):
        super().__init__(parent)
        self.edit = edit
        g = QGridLayout(self); g.setContentsMargins(0, 0, 0, 0); g.setSpacing(3)
        self.text = QLineEdit(); self.text.setPlaceholderText("Find…"); self.text.setClearButtonEnabled(True)
        self.repl = QLineEdit(); self.repl.setPlaceholderText("Replace with…")
        self.case = QCheckBox("Match case"); self.count = QLabel(); self.count.setMinimumWidth(70)

        def button(label, tip, fn):
            b = QPushButton(label); b.setToolTip(tip); b.setAutoDefault(False); b.clicked.connect(lambda _=False: fn()); return b
        g.addWidget(self.text, 0, 0); g.addWidget(button("▲", "Previous (Shift+Enter)", lambda: self.find(True)), 0, 1)
        g.addWidget(button("▼", "Next (Enter)", self.find), 0, 2); g.addWidget(self.count, 0, 3); g.addWidget(self.case, 0, 4)
        g.addWidget(button("✕", "Close (Esc)", self.close_bar), 0, 5)
        g.addWidget(self.repl, 1, 0); g.addWidget(button("Replace", "Replace this match and go to the next", self.replace), 1, 1, 1, 2)
        g.addWidget(button("Replace all", "Replace every match (one Undo step)", self.replace_all), 1, 3)
        self.text.textChanged.connect(lambda *_: self.find(restart=True)); self.case.toggled.connect(lambda *_: self.find(restart=True))
        self.text.returnPressed.connect(self.find)
        QShortcut(QKeySequence("Shift+Return"), self.text, activated=lambda: self.find(True), context=Qt.WidgetShortcut)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.close_bar, context=Qt.WidgetWithChildrenShortcut)
        self.hide()

    def open_bar(self):
        sel = self.edit.textCursor().selectedText()
        self.show()
        if sel and "\u2029" not in sel: self.text.setText(sel)
        self.text.setFocus(); self.text.selectAll()
        if self.text.text(): self.find(restart=True)

    def close_bar(self):
        self.hide(); self.edit.setFocus()

    def _flags(self, backward=False):
        f = QTextDocument.FindFlags()
        if self.case.isChecked(): f |= QTextDocument.FindCaseSensitively
        if backward: f |= QTextDocument.FindBackward
        return f

    def matches(self):
        """Start positions of every match, in document order."""
        out, doc, pos, t = [], self.edit.document(), 0, self.text.text()
        while t:
            c = doc.find(t, pos, self._flags())
            if c.isNull(): break
            out.append(c.selectionStart()); pos = c.selectionEnd()
        return out

    def find(self, backward=False, restart=False):
        all_ = self.matches()
        if not all_:
            self.count.setText("no matches" if self.text.text() else ""); return False
        cur = self.edit.textCursor()
        if restart:                                       # stay where you are while typing
            start = next((p for p in all_ if p >= cur.selectionStart()), all_[0])
        elif backward:
            start = next((p for p in reversed(all_) if p < cur.selectionStart()), all_[-1])
        else:
            start = next((p for p in all_ if p >= cur.selectionEnd()), all_[0])
        c = self.edit.textCursor(); c.setPosition(start); c.setPosition(start + len(self.text.text()), QTextCursor.KeepAnchor)
        self.edit.setTextCursor(c); self.edit.centerCursor()
        self.count.setText(f"{all_.index(start) + 1} of {len(all_)}")
        self.found.emit(c.blockNumber() + 1)
        return True

    def _selected_is_match(self):
        sel, t = self.edit.textCursor().selectedText(), self.text.text()
        return bool(t) and (sel == t if self.case.isChecked() else sel.lower() == t.lower())

    def replace(self):
        if self._selected_is_match():
            self.edit.textCursor().insertText(self.repl.text())
        self.find()

    def replace_all(self):
        all_ = self.matches()
        if not all_: return 0
        n = len(self.text.text()); c = self.edit.textCursor(); c.beginEditBlock()
        for p in reversed(all_):
            c.setPosition(p); c.setPosition(p + n, QTextCursor.KeepAnchor); c.insertText(self.repl.text())
        c.endEditBlock()
        self.count.setText(f"{len(all_)} replaced")
        return len(all_)
