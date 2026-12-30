"""Lazy, cached card thumbnails rendered at preview resolution."""
from __future__ import annotations

from collections import OrderedDict

from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtGui import QPixmap

from ..render import ImageCache, RenderContext, render_to_image


class ThumbCache(QObject):
    ready = Signal()

    def __init__(self, project, height_px=96, parent=None):
        super().__init__(parent)
        self.project = project
        self.h = height_px
        self.cache = ImageCache(project, budget_bytes=256 * 1024 * 1024)
        self._pix: OrderedDict = OrderedDict()
        self._queue: list = []
        self._queued = set()
        self.timer = QTimer(self); self.timer.setInterval(5); self.timer.timeout.connect(self._work)
        self.limit = 4000

    def set_project(self, project):
        self.project = project; self.cache = ImageCache(project, budget_bytes=256 * 1024 * 1024)
        self._pix.clear(); self._queue.clear(); self._queued.clear()

    def get(self, card, design_id=None, back=False):
        did = design_id or card.front
        d = self.project.data.designs.get(did)
        if d is None:
            return None
        key = self.project.thumb_key(card, did) + (self.h,)
        if key in self._pix:
            self._pix.move_to_end(key)
            return self._pix[key]
        if key not in self._queued:
            self._queued.add(key); self._queue.append((key, card, did))
            if not self.timer.isActive():
                self.timer.start()
        return None

    def _work(self):
        n = 0
        while self._queue and n < 3:
            key, card, did = self._queue.pop(0)
            self._queued.discard(key)
            d = self.project.data.designs.get(did)
            if d is None:
                continue
            try:
                ctx = RenderContext(self.project, self.cache, card=card, preview=True)
                dpi = self.h / d.height * 25.4
                img = render_to_image(d, ctx, dpi, 0.0, "none", round_corners=True)
                self._pix[key] = QPixmap.fromImage(img)
            except Exception:
                self._pix[key] = QPixmap()
            n += 1
        while len(self._pix) > self.limit:
            self._pix.popitem(last=False)
        self.ready.emit()
        if not self._queue:
            self.timer.stop()
