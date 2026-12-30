import pytest
from PySide6.QtCore import Qt

from cps.ui import gallery as G
from cps.ui.main_window import MainWindow
from cps.samples import build_sample_project


@pytest.fixture
def win(qapp, tmp_path):
    w = MainWindow(build_sample_project(str(tmp_path)))
    yield w
    w.project.dirty = False
    w.close()


def test_gallery_shows_the_listed_cards(win):
    cards = win.decks.shown_cards()
    g = G.Gallery(win, win.project, cards)
    g.render_some(len(cards) + 1)
    assert g.list.count() == len(cards) > 0
    assert all(not g.list.item(i).icon().isNull() for i in range(g.list.count()))
    g._open(g.list.item(0))
    assert g.picked == cards[0].id


def test_gallery_follows_the_deck_manager_filter(win, monkeypatch):
    seen = []
    monkeypatch.setattr(G.Gallery, "exec", lambda self: seen.extend(self.cards) or 0)
    win.decks.search.setText(win.decks.deck().cards[0].name)
    win.decks.show_gallery()
    assert seen and seen == win.decks.shown_cards()


def test_gallery_saves_one_picture(win):
    cards = win.decks.shown_cards()
    one = G.sheet_image(win.project, cards[:1], 6, 200)
    many = G.sheet_image(win.project, cards, 2, 200)
    assert many.width() > one.width() and many.height() >= one.height()
