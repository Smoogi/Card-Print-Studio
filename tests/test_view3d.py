import pytest
from PySide6.QtCore import QPointF

from cps.ui import view3d as V
from cps.ui.main_window import MainWindow
from cps.samples import build_sample_project


@pytest.fixture
def win(qapp, tmp_path):
    w = MainWindow(build_sample_project(str(tmp_path)))
    yield w
    w.project.dirty = False
    w.close()


def test_stack_rises_by_the_card_thickness():
    places = V.arrange(10, "stack", 12, 0.4, 0.0, 63, 88)
    zs = [z for _, _, z, _ in places]
    assert zs == sorted(zs) and zs[-1] - zs[0] == pytest.approx(9 * 0.4)
    assert all((x, y, t) == (0, 0, 0) for x, y, _, t in places)


@pytest.mark.parametrize("mode", [k for k, _ in V.LAYOUTS])
def test_every_arrangement_is_centred(mode):
    places = V.arrange(7, mode, 12, 0.4, 0.0, 63, 88)
    assert len(places) == 7
    for k in range(3):
        assert min(p[k] for p in places) == pytest.approx(-max(p[k] for p in places))


def test_front_and_back_views_look_from_opposite_sides():
    centre = QPointF(100, 100)
    front, back = V.View(0, 0, 2.0, centre), V.View(180, 0, 2.0, centre)
    assert front.eye()[2] > 0 > back.eye()[2]
    assert front.project((10, 0, 0)).x() > 100 > back.project((10, 0, 0)).x()
    assert front.project((0, 10, 0)).y() < 100


def test_dialog_adds_reorders_and_removes(win):
    cards = win.decks.shown_cards()
    dlg = V.View3D(win, win.project, cards[:2], cards)
    dlg.add_deck()
    assert [c.id for c in dlg.cards] == [c.id for c in cards]
    dlg.list.item(0).setSelected(True)                  # the top of the pile
    dlg.move(1)
    assert dlg.cards[-2].id == cards[-1].id
    dlg.remove_selected()
    assert len(dlg.cards) == len(cards) - 1
    dlg.clear()
    assert dlg.cards == [] and not dlg.view.picture().isNull()


def test_front_and_back_are_drawn(win):
    card = win.decks.shown_cards()[0]
    dlg = V.View3D(win, win.project, [card])
    dlg.view.resize(500, 500)
    dlg.view.set_angle(0, 0); front = dlg.view.picture()
    dlg.view.set_angle(180, 0); back = dlg.view.picture()
    dlg.view.set_angle(0, -86); edge = dlg.view.picture()
    assert front != back and front != edge


def test_button_opens_the_view_with_the_selection(win, monkeypatch):
    seen = []
    monkeypatch.setattr(V.View3D, "exec", lambda self: seen.extend(self.cards) or 0)
    win.decks.table.selectRow(0)
    win.decks.show_3d()
    assert seen == win.decks.selected_cards() != []
