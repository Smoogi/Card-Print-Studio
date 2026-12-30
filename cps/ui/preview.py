"""Large card preview: wheel zoom (under the cursor), drag to pan, double-click to fit, front/back and variant switching."""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QGraphicsPixmapItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)

from .. import deck as D
from ..render import ImageCache, RenderContext, load_project_fonts, render_to_image


class ZoomView(QGraphicsView):
    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self)); self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse); self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setBackgroundBrush(QColor(28, 28, 30)); self.setFrameShape(QGraphicsView.NoFrame)
        self.item = None; self._fit = True
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def set_pixmap(self, pm: QPixmap):
        self.scene().clear(); self.item = QGraphicsPixmapItem(pm); self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene().addItem(self.item); self.scene().setSceneRect(self.item.boundingRect().adjusted(-60, -60, 60, 60))
        self.fit()

    def fit(self):
        if self.item is None: return
        self.resetTransform(); self.fitInView(self.item, Qt.KeepAspectRatio); self._fit = True
        self.scale(0.96, 0.96)

    def actual(self, ppi_dpi):
        self.resetTransform(); self._fit = False

    def wheelEvent(self, e):
        f = 1.18 if e.angleDelta().y() > 0 else 1 / 1.18
        z = self.transform().m11() * f
        if 0.05 < z < 12:
            self._fit = False; self.scale(f, f)

    def mouseDoubleClickEvent(self, e): self.fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._fit: self.fit()


class CardPreview(QDialog):
    def __init__(self, parent, project, deck, card, variant=None, side="front", dpi=400):
        super().__init__(parent)
        self.project, self.deck, self.card, self.dpi = project, deck, card, dpi
        self.setWindowTitle(f"Preview - {card.name}"); self.resize(900, 1000)
        self.cache = ImageCache(project, budget_bytes=512 * 1024 * 1024); load_project_fonts(project)
        v = QVBoxLayout(self); v.setContentsMargins(4, 4, 4, 4)
        bar = QHBoxLayout(); v.addLayout(bar)
        self.side = QComboBox(); self.side.addItems(["Front", "Back"]); self.side.setCurrentIndex(0 if side == "front" else 1); bar.addWidget(self.side)
        self.var = QComboBox(); bar.addWidget(self.var)
        for c, vv in [(card, None)] if not card.variants else [(card, x) for x in card.variants]:
            self.var.addItem(vv.label if vv else "Card", vv.id if vv else "")
        if variant is not None: self.var.setCurrentIndex(max(0, self.var.findData(variant.id)))
        self.var.setVisible(bool(card.variants))
        for text, fn in (("Fit", lambda: self.view.fit()), ("100%", self.actual), ("Close", self.accept)):
            b = QPushButton(text); b.clicked.connect(fn); bar.addWidget(b)
        bar.addStretch(); self.info = QLabel(); bar.addWidget(self.info)
        self.view = ZoomView(); v.addWidget(self.view, 1)
        hint = QLabel("Mouse wheel: zoom · drag: move · double-click: fit · Esc: close"); hint.setAlignment(Qt.AlignCenter); v.addWidget(hint)
        self.side.currentIndexChanged.connect(self.render); self.var.currentIndexChanged.connect(self.render)
        QShortcut(QKeySequence(Qt.Key_Escape), self, self.accept)
        self.render()

    def actual(self):
        """1 screen pixel = 1 image pixel."""
        self.view.resetTransform(); self.view._fit = False

    def _design(self):
        if self.side.currentIndex() == 1:
            did = D.resolve_back(self.deck, self.card)
            return self.project.data.designs.get(did) if did else None
        vid = self.var.currentData()
        front = next((x.front for x in self.card.variants if x.id == vid), "") or self.card.front
        return self.project.data.designs.get(front)

    def render(self, *_):
        d = self._design()
        if d is None:
            self.view.scene().clear(); self.view.item = None
            self.info.setText("(no back design: blank or single-sided)" if self.side.currentIndex() else "(missing design)"); return
        ctx = RenderContext(self.project, self.cache, px_per_mm=self.dpi / 25.4, card=self.card, preview=False, min_dpi=0)
        img = render_to_image(d, ctx, self.dpi, 0.0, "none", round_corners=True)
        self.view.set_pixmap(QPixmap.fromImage(img))
        warn = f" · {len(ctx.warnings)} warning(s)" if ctx.warnings else ""
        self.info.setText(f"{d.name} · {d.width:g} × {d.height:g} mm · {img.width()}×{img.height()} px{warn}")
