import pytest

from cps import cardrefs
from cps.model import Rulebook
from cps.samples import build_sample_project
from cps.ui.main_window import MainWindow


@pytest.fixture
def win(qapp, tmp_path):
    w = MainWindow(build_sample_project(str(tmp_path)))
    yield w
    w.project.dirty = False
    w.close()


def two(win):
    cards = win.project.data.decks[0].cards
    a, b = cards[0], cards[1]
    a.name, b.name, a.number, b.number = "Ann", "Bo", "N1", "N2"
    win._card_names = cardrefs.names_by_id(win.project)
    rb = Rulebook(name="r", markdown="![Ann](card:Ann|15) -> ![](cardback:bo)\n![x](card:N1)")
    win.project.data.rulebooks.append(rb)
    return a, b, rb


def test_rename_in_deck_table_updates_rulebook(win):
    a, b, rb = two(win); win.goto(1)
    m = win.decks.model
    row = m.parent_row(a) if m.rows else -1
    assert row >= 0 and m.setData(m.index(row, 2), "Anna")
    assert rb.markdown == "![Anna](card:Anna|15) -> ![](cardback:bo)\n![x](card:N1)"
    assert "Updated 1" in win.statusBar().currentMessage()


def test_swapped_names_and_shared_names(win):
    a, b, rb = two(win)
    a.name, b.name = "Bo", "Ann"; win.sync_card_refs()
    assert "card:Bo|15" in rb.markdown and "cardback:Ann)" in rb.markdown
    for c in win.project.data.decks[0].cards[2:3]: c.name = "Bo"
    win._card_names = cardrefs.names_by_id(win.project)
    before = rb.markdown; a.name = "Zed"; win.sync_card_refs()
    assert rb.markdown == before                      # another card is still called Bo


def test_name_that_cannot_be_written_falls_back_to_the_number(win):
    a, b, rb = two(win)
    a.name = "Ann (old)"; win.sync_card_refs()
    assert "card:N1|15" in rb.markdown and not cardrefs.broken_refs(win.project, rb.markdown)


def test_fix_missing_cards(win):
    a, b, rb = two(win); rb.markdown = "![](card:Mio|15) ![](card:Mio) ![](card:Bo)"
    assert cardrefs.broken_refs(win.project, rb.markdown) == ["Mio"]
    ws = win.rulebook; win.goto(4); ws.combo.setCurrentIndex(ws.combo.count() - 1); ws.rebuild()
    assert not ws.fix_btn.isHidden()
    assert ws.apply_missing({"Mio": "Ann"}) == 2
    assert rb.markdown == "![](card:Ann|15) ![](card:Ann) ![](card:Bo)"
    ws.edit.undo(); assert "Mio" in ws.edit.toPlainText()
