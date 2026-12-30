"""Gallery: the cards listed in the Deck manager, side by side as a grid."""
from __future__ import annotations

from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QListView, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSlider, QVBoxLayout)

from ..render import ImageCache, RenderContext, render_to_image

RENDER_H = 460                          # pictures are rendered once at this height and scaled down by the slider
BACKDROP = "#555555"


def card_image(project, cache, card, height_px, preview=True):
    """The card's front at `height_px`, or None when it has no design."""
    d = project.data.designs.get(card.front)
    if d is None:
        return None
    ctx = RenderContext(project, cache, card=card, preview=preview)
    return render_to_image(d, ctx, height_px / d.height * 25.4, 0.0, "none", round_corners=True)


def sheet_image(project, cards, columns=6, height_px=520, gap=16):
    """All `cards` in one picture, `columns` wide."""
    cache = ImageCache(project, budget_bytes=256 * 1024 * 1024)
    images = [i for i in (card_image(project, cache, c, height_px, preview=False) for c in cards) if i is not None]
    if not images:
        return None
    columns = max(1, min(columns, len(images)))
    cw, ch = max(i.width() for i in images), max(i.height() for i in images)
    rows = (len(images) + columns - 1) // columns
    out = QImage(columns * (cw + gap) + gap, rows * (ch + gap) + gap, QImage.Format_RGB32)
    out.fill(QColor(BACKDROP))
    p = QPainter(out)
    for n, img in enumerate(images):
        x = gap + (n % columns) * (cw + gap) + (cw - img.width()) // 2
        y = gap + (n // columns) * (ch + gap) + (ch - img.height()) // 2
        p.drawImage(x, y, img)
    p.end()
    return out


class Gallery(QDialog):
    def __init__(self, parent, project, cards, title="Gallery"):
        super().__init__(parent)
        self.project, self.cards = project, list(cards)
        self.picked = None                              # card id to open in the designer
        self.cache = ImageCache(project, budget_bytes=256 * 1024 * 1024)
        self.setWindowTitle(f"{title} ({len(self.cards)} cards)")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.resize(1200, 800)
        lay = QVBoxLayout(self)
        row = QHBoxLayout(); lay.addLayout(row)
        row.addWidget(QLabel("Size"))
        self.size_slider = QSlider(Qt.Horizontal); self.size_slider.setRange(120, RENDER_H); self.size_slider.setValue(260)
        self.size_slider.setFixedWidth(220); row.addWidget(self.size_slider)
        row.addWidget(QLabel("Double-click a card to edit it")); row.addStretch()
        save = QPushButton("Save as image…"); save.clicked.connect(lambda *_: self.save_dialog()); row.addWidget(save)
        self.list = QListWidget(); self.list.setViewMode(QListView.IconMode); self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static); self.list.setSpacing(6); self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.list.setStyleSheet(f"QListWidget {{ background: {BACKDROP}; }}")
        for c in self.cards:
            it = QListWidgetItem(); it.setData(Qt.UserRole, c.id); it.setToolTip(f"{c.number}  {c.name}".strip())
            self.list.addItem(it)
        lay.addWidget(self.list, 1)
        self.list.itemDoubleClicked.connect(self._open)
        self.size_slider.valueChanged.connect(self._resize_cards)
        self._resize_cards(self.size_slider.value())
        self._next = 0
        self.timer = QTimer(self); self.timer.timeout.connect(self.render_some); self.timer.start(0)

    def _resize_cards(self, h):
        ratio = 0.72
        if self.cards:
            d = self.project.data.designs.get(self.cards[0].front)
            if d: ratio = d.width / d.height
        size = QSize(int(h * ratio), h)
        self.list.setIconSize(size)
        for i in range(self.list.count()):
            self.list.item(i).setSizeHint(size + QSize(8, 8))
        self.list.doItemsLayout()

    def render_some(self, count=2):
        """Fill in a few pictures per timer tick, so the window opens at once."""
        for _ in range(count):
            if self._next >= len(self.cards):
                self.timer.stop(); return
            item, card = self.list.item(self._next), self.cards[self._next]
            self._next += 1
            try:
                img = card_image(self.project, self.cache, card, RENDER_H)
            except Exception:                           # one broken card must not empty the gallery
                img = None
            if img is None: item.setText(card.name)
            else: item.setIcon(QIcon(QPixmap.fromImage(img)))

    def _open(self, item):
        self.picked = item.data(Qt.UserRole); self.accept()

    def columns(self):
        """How many cards are in the first row on screen."""
        if not self.list.count(): return 1
        top = self.list.visualItemRect(self.list.item(0)).top()
        n = sum(1 for i in range(self.list.count()) if self.list.visualItemRect(self.list.item(i)).top() == top)
        return max(1, n)

    def save_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save gallery as image", "gallery.png", "PNG (*.png)")
        if not path: return
        img = sheet_image(self.project, self.cards, self.columns())
        if img is None or not img.save(path):
            QMessageBox.warning(self, "Gallery", "Could not save the image.")
