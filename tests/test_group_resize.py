from PySide6.QtCore import QPointF, Qt

from cps import editing as E
from cps.model import Design, Layer


def _design():
    d = Design(width=63.5, height=88.9)
    d.layers = [Layer.make("shape", x=10, y=10, w=20, h=20, props={"kind": "ellipse", "stroke_w": 1.0}),
                Layer.make("text", x=15, y=15, w=10, h=10, props={"size_pt": 20})]
    return d, E.group_layers(d, [l.id for l in d.layers])


def test_resize_group_scales_contents():
    d, g = _design()
    E.set_layer_box(g, x=40, y=2, w=10, h=10)
    ring, text = g.children
    assert (ring.x, ring.y, ring.w, ring.h) == (40, 2, 10, 10)
    assert (text.x, text.y, text.w, text.h) == (42.5, 4.5, 5, 5)
    assert text.props["size_pt"] == 10 and ring.props["stroke_w"] == 0.5


def test_refit_repairs_shrunk_box_without_moving_contents():
    d, g = _design()
    g.rotation = 90
    g.x, g.y, g.w, g.h = 2, 40, 8, 8                      # box no longer matches what is inside
    before = [E.layer_matrix(g).apply(c.x + c.w / 2 - g.x, c.y + c.h / 2 - g.y) for c in g.children]
    E.refit_group(g)
    after = [E.layer_matrix(g).apply(c.x + c.w / 2 - g.x, c.y + c.h / 2 - g.y) for c in g.children]
    assert (g.w, g.h) == (20, 20)
    for a, b in zip(before, after):
        assert abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6


def test_dragging_a_group_handle_shrinks_the_items(qapp):
    from cps.ui.canvas import CanvasView as Canvas
    from cps.project import Project

    class Ev:
        def __init__(self, pos): self._p = pos
        def position(self): return self._p
        def button(self): return Qt.LeftButton
        def modifiers(self): return Qt.NoModifier

    d, g = _design()
    c = Canvas(); c.resize(600, 700)
    c.project = Project(); c.design = d
    c.zoom = 5.0; c.origin = QPointF(50, 50); c.tool = "select"
    c.select([g.id])
    c.mousePressEvent(Ev(c.to_px(10, 30)))                # bottom-left handle
    c.mouseMoveEvent(Ev(c.to_px(20, 20)))
    c.mouseReleaseEvent(Ev(c.to_px(20, 20)))
    ring = d.layers[0].children[0]
    assert abs(ring.w - 10) < 0.01 and abs(ring.h - 10) < 0.01
    assert abs(ring.x - 20) < 0.01 and abs(ring.y - 10) < 0.01
    c.project.close()
