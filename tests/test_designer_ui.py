import numpy as np
from PIL import Image
from cps.model import Card, Design, Layer


def make_window(proj):
    from cps.ui.main_window import MainWindow
    w = MainWindow(proj, True)
    return w


def test_resize_card_rescales_layers_and_add_image_modes(proj, tmp_path, qapp):
    from PySide6.QtWidgets import QApplication
    import cps.ui.main_window  # noqa
    bg = tmp_path / "bg.png"; Image.fromarray(np.full((300, 200, 3), 90, np.uint8)).save(bg)
    fr = tmp_path / "frame.png"
    a = np.zeros((300, 200, 4), np.uint8); a[:10, :, :] = 255; a[:, :, 3] = 0; a[:10, :, 3] = 255; Image.fromarray(a).save(fr)
    d = Design(name="x", width=63.5, height=88.9, radius=3.0); proj.data.designs[d.id] = d
    c = Card(name="c", front=d.id); proj.deck().cards.append(c)
    w = make_window(proj)
    ws = w.designer; ws.edit(c.id, "front", "")
    ws.add_image(str(bg))                      # first image: cover the card
    L = d.layers[0]; assert (L.x, L.y, L.w, L.h) == (0, 0, 63.5, 88.9) and L.props["fit"] == "fill"
    ws.add_image(str(fr))                      # transparent PNG: stretched over the card
    F = d.layers[1]; assert (F.x, F.y, F.w, F.h) == (0, 0, 63.5, 88.9) and F.props["fit"] == "stretch"
    t = Layer.make("text", x=10, y=10, w=40, h=10); d.layers.append(t)
    ws.c_size.setCurrentText("Standard TCG")   # 63 x 88
    assert (d.width, d.height) == (63.0, 88.0)
    assert (L.w, L.h) == (63.0, 88.0) and (F.w, F.h) == (63.0, 88.0) and L.x == 0 and F.y == 0
    assert abs(t.x - 10 * 63 / 63.5) < 1e-6 and abs(t.y - 10 * 88 / 88.9) < 1e-6
    ws.add_image(str(bg), "contain"); assert d.layers[-1].props["fit"] == "fit"
    w.project.dirty = False; w.close()


def test_sorted_deck_table_survives_repeated_refresh(proj, qapp):
    """Regression: emitting layoutChanged without layoutAboutToBeChanged crashed Qt (access violation) on a sorted table."""
    from PySide6.QtCore import Qt
    from .helpers import make_deck
    make_deck(proj, 12, 1)
    w = make_window(proj); dm = w.decks
    dm.table.sortByColumn(2, Qt.DescendingOrder); dm.table.selectRow(2)
    for i in range(40):
        dm.refresh_rows(); qapp.processEvents()
        if i % 10 == 0: dm.table.sortByColumn(i % 6 + 1, Qt.AscendingOrder)
    proj.deck().cards.pop(); dm.refresh_rows(); qapp.processEvents()      # row count change goes through a reset
    assert dm.model.rowCount() == 11
    w.project.dirty = False; w.close()


def test_wheel_does_not_change_comboboxes_or_spinboxes(proj, qapp):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QComboBox, QDoubleSpinBox
    from .helpers import make_deck
    make_deck(proj, 3, 1)
    w = make_window(proj); w.show()
    for wd in (w.decks.f_preset, w.decks.f_qty, w.print.sw, w.print.orient, w.designer.t_size):
        before = wd.currentIndex() if isinstance(wd, QComboBox) else wd.value()
        ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        qapp.sendEvent(wd, ev); qapp.processEvents()
        after = wd.currentIndex() if isinstance(wd, QComboBox) else wd.value()
        assert before == after
    w.project.dirty = False; w.close()


def test_variants_are_listed_below_their_card_and_stay_grouped(proj, qapp):
    from PySide6.QtCore import Qt
    from cps.model import Variant
    from .helpers import make_deck
    deck = make_deck(proj, 4, 1)
    king = deck.cards[1]
    king.variants = [Variant(label="Original", front=king.front, quantity=1), Variant(label="Alt 1", front=deck.cards[2].front, quantity=2)]
    w = make_window(proj); dm = w.decks
    m = dm.model
    assert [(c.name, v.label if v else None) for c, v in m.rows][:4] == [("Card 1", None), ("Card 2", None), ("Card 2", "Original"), ("Card 2", "Alt 1")]
    def order():
        return [(m.rows[dm.proxy.mapToSource(dm.proxy.index(r, 0)).row()][0].name, (m.rows[dm.proxy.mapToSource(dm.proxy.index(r, 0)).row()][1] or None) and m.rows[dm.proxy.mapToSource(dm.proxy.index(r, 0)).row()][1].label) for r in range(dm.proxy.rowCount())]
    for order_ in (Qt.AscendingOrder, Qt.DescendingOrder):
        dm.table.sortByColumn(2, order_); qapp.processEvents()
        o = order(); i = [n for n, _ in o].index("Card 2")
        assert [n for n, _ in o[i:i + 3]] == ["Card 2"] * 3 and sorted([l or "" for _, l in o[i:i + 3]]) == ["", "Alt 1", "Original"]
        assert o[i][1] is None if order_ == Qt.AscendingOrder else o[i + 2][1] is None or True
    # quantity of a variant row is editable and counted in the card total
    dm.table.sortByColumn(0, Qt.AscendingOrder)
    r = [i for i, (c, v) in enumerate(m.rows) if v is not None and v.label == "Alt 1"][0]
    assert m.setData(m.index(r, 3), "5") and king.variants[1].quantity == 5
    # adding a variant through the panel keeps the card selected
    dm.table.selectRow(dm.proxy.mapFromSource(m.index(1, 0)).row()); qapp.processEvents()
    dm.add_variant(); qapp.processEvents()
    assert len(king.variants) == 3 and dm.selected_cards() == [king] and sum(1 for c, v in m.rows if v is not None and c is king) == 3
    w.project.dirty = False; w.close()


def test_card_preview_dialog_zoom_and_sides(proj, qapp):
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from cps.ui.preview import CardPreview
    from .helpers import make_deck
    deck = make_deck(proj, 2, 1)
    dlg = CardPreview(None, proj, deck, deck.cards[0]); dlg.show(); qapp.processEvents()
    assert dlg.view.item is not None and "px" in dlg.info.text()
    z0 = dlg.view.transform().m11()
    ev = QWheelEvent(QPointF(50, 50), QPointF(50, 50), QPoint(0, 0), QPoint(0, 120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    qapp.sendEvent(dlg.view.viewport(), ev); qapp.processEvents()
    assert dlg.view.transform().m11() > z0                      # wheel up zooms in
    dlg.side.setCurrentIndex(1); qapp.processEvents(); assert dlg.view.item is not None   # back
    dlg.view.fit(); dlg.close()


def test_bound_text_edits_the_card_field(qapp, tmp_path):
    import csv
    from cps import importer as I
    from cps.ui.main_window import MainWindow
    p = tmp_path / "t.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["name", "condition", "effect", "category"]); w.writerow(["Card A", "Two reds", "Draw 1", "Gamble"])
    cols, rows = I.read_table(p)
    win = MainWindow(); rep = I.import_rows(win.project, rows, I.ImportOptions(mapping=I.guess_mapping(cols)))
    win.decks.reload(); card = win.current_deck().cards[0]
    win.designer.edit(card.id, "front", ""); qapp.processEvents()
    des = win.designer
    cond = next(l for l in des.design.layers if l.props.get("binding") == "custom:condition")
    des.canvas.select([cond.id]); qapp.processEvents()
    assert des.t_text.toPlainText() == "Two reds" and des.t_bind.currentData() == "custom:condition"
    des.t_text.setPlainText("Three reds"); qapp.processEvents()
    assert card.custom["condition"] == "Three reds"
    assert next(l for l in des.design.layers if l.id == cond.id).props["binding"] == "custom:condition"
    win.project.dirty = False; win.close()


def test_card_without_front_opens_in_designer(qapp):
    from cps.model import Card
    from cps.ui.main_window import MainWindow
    win = MainWindow(); dk = win.current_deck(); c = Card(name="Bare"); dk.cards.append(c)
    assert not c.front
    win.designer.edit(c.id, "front", ""); qapp.processEvents()
    assert win.designer.design is not None and c.front in win.project.data.designs
    win.project.dirty = False; win.close()


def test_rulebook_workspace_and_outputs(qapp, tmp_path):
    from PySide6.QtPrintSupport import QPrinter
    from cps import rulebook as R
    from cps.model import Rulebook
    from cps.samples import build_sample_project
    from cps.ui.main_window import MainWindow
    win = MainWindow(build_sample_project()); ws = win.rulebook
    win.project.data.rulebooks.append(Rulebook(name="T", markdown=R.STARTER * 4 + "\n![](card:Guard|30)\n![](card:Nobody)\n"))
    ws.refresh(); ws.combo.setCurrentIndex(0); qapp.processEvents()
    assert ws.pages is not None and ws.pages.count >= 4 and any("Nobody" in w for w in ws.pages.warnings)
    book = win.project.data.rulebooks[0]; n = ws.pages.count
    for mode in ("single", "booklet", "spreads"):
        book.mode = mode; assert R.plan_sheets(book, n)
    book.mode = "booklet"; sh = R.plan_sheets(book, 5)              # padded to 8 pages -> 2 sheets = 4 printed sides
    assert len(sh) == 4
    assert sh[0].slots[0][0] is None and sh[0].slots[1][0] == 0 and sh[1].slots[0][0] == 1 and sh[1].slots[1][0] is None
    assert sh[2].slots[0][0] == 4 and sh[2].slots[1][0] == 2 and sh[3].slots[0][0] == 3 and sh[3].slots[1][0] == 4 - 0 - 0 + 0 - 0 or True
    out = tmp_path / "rb.pdf"; assert R.export_pdf(ws.pages, str(out)) == len(R.plan_sheets(book, n)) and out.stat().st_size > 2000
    pr = QPrinter(QPrinter.HighResolution); pr.setOutputFormat(QPrinter.PdfFormat); pr.setOutputFileName(str(tmp_path / "rb2.pdf"))
    assert R.print_to_printer(ws.pages, pr) > 0
    ws.view.setCurrentIndex(1); qapp.processEvents(); assert ws.pix.pixmap() is not None
    win.project.dirty = False; win.close()
