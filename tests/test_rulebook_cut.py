"""Rulebook pages through Print & Cut, and the Deck Manager print checkboxes."""
import pytest
from PySide6.QtCore import Qt

from cps import job, rbcut
from cps import rulebook as R
from cps.model import Rulebook
from cps.samples import build_sample_project
from cps.ui.main_window import MainWindow


@pytest.fixture
def win(qapp, tmp_path):
    w = MainWindow(build_sample_project(str(tmp_path)))
    yield w
    w.project.dirty = False
    w.close()


def booklet(size=("Custom", 90.0, 130.0)):
    md = "# One\n\ntext\n\n\\pagebreak\n\n# Two\n\ntext\n\n\\pagebreak\n\n# Three\n\ntext\n"
    return Rulebook(name="B", markdown=md, page_size=size[0], page_w=size[1], page_h=size[2], margin=6, mode="booklet", theme="print")


def test_booklet_pieces_follow_saddle_stitch_order():
    assert rbcut.piece_pages(6, "booklet") == [("Fold 1: front blank + 1, back 2 + blank", [None, 0], [1, None]), ("Fold 2: front 6 + 3, back 4 + 5", [5, 2], [3, 4])]
    assert rbcut.piece_pages(3, "leaves") == [("Page 1, back 2", [0], [1]), ("Page 3, back blank", [2], [None])]


def test_print_and_cut_a_rulebook(win, tmp_path):
    rb = booklet(); win.project.data.rulebooks.append(rb)
    designs, assets = len(win.project.data.designs), len(win.project.data.assets)
    s = win.project.settings; s.cut_mode = "studio_pc"
    assert rbcut.pieces_per_sheet(win.project, rb, "booklet") >= 1 and rbcut.pieces_per_sheet(win.project, rb, "leaves") >= 2
    assert rbcut.pieces_per_sheet(win.project, booklet(("A5", 148, 210)), "booklet") == 0

    tmp, deck = rbcut.build_cut_project(win.project, R.build_pages(win.project, rb), "booklet")
    assert [(c.width, c.height, c.back_mode) for c in deck.cards] == [(180.0, 130.0, "design")]
    assert tmp.settings is s                                             # margins, offsets, cut mode are the user's own
    win.print.set_rulebook_source(tmp, deck, "Rulebook"); win.print.recompute()
    assert win.print.layout_res.total_sheets == 1 and win.print.instances[0].back
    pv = win.print.preview                                               # every sheet and side is visible without paging
    assert pv.view == "All sheets" and len(pv.all_sheets) == 1 and pv.all_sheets[0][2] is not None and "back" in pv.all_sheets[0][0]
    win.print._open_sheet(0); assert pv.view == "Side by side"
    assert not [m for lvl, _, m in job.preflight(win.print.project, deck, win.print.layout_res, s) if lvl == "error"]
    res = job.export_job(win.print.project, deck, str(tmp_path / "job"), s, job.JobOptions(card_images=False), None, None)
    assert any(f.endswith(".dxf") for f in res["files"]) and any("Duplex" in f for f in res["files"])
    assert (len(win.project.data.designs), len(win.project.data.assets)) == (designs, assets)   # nothing added to the project

    win.print.clear_selection()
    assert win.print.source is None and win.print.project is win.project and not tmp.workdir.exists()


def test_print_checkboxes_in_deck_manager(win):
    d = win.decks; win.goto(1); cards = win.current_deck().cards
    assert len(cards) > 2 and d.chk_all.checkState() == Qt.Checked
    d.chk_all.click()
    assert not any(c.enabled for c in cards) and d.chk_all.checkState() == Qt.Unchecked
    d.chk_all.click()
    assert all(c.enabled for c in cards)

    d.table.selectRow(0); first = d.selected_cards()[0]
    d.enable_only_selected()
    assert [c for c in cards if c.enabled] == [first] and d.chk_all.checkState() == Qt.PartiallyChecked
    d.invert_enabled()
    assert not first.enabled and sum(c.enabled for c in cards) == len(cards) - 1
    d.chk_all.click()                                                    # mixed -> tick everything
    assert all(c.enabled for c in cards)

    d.search.setText(first.name); shown = d.shown_cards()                # the filter limits what the master box touches
    d.chk_all.click()
    assert shown and not any(c.enabled for c in shown) and any(c.enabled for c in cards)


def test_find_and_replace_in_the_rulebook(win):
    rb = booklet(); rb.markdown = "# One\n\nMio draws.\n\n\\pagebreak\n\n# Two\n\nmio scores. MIO wins.\n"
    win.project.data.rulebooks.append(rb); win.goto(4); w = win.rulebook; w.refresh(); w.combo.setCurrentIndex(w.combo.count() - 1); w.rebuild()
    bar = w.find_bar; bar.open_bar(); bar.text.setText("mio")
    assert bar.count.text() == "1 of 3" and w.idx.value() == 1
    assert bar.find() and bar.count.text() == "2 of 3" and w.idx.value() == 2         # the preview follows the match
    assert bar.find(True) and bar.count.text() == "1 of 3" and w.idx.value() == 1
    bar.case.setChecked(True); assert len(bar.matches()) == 1
    bar.case.setChecked(False); bar.repl.setText("Noa")
    assert bar.replace_all() == 3 and w.edit.toPlainText().count("Noa") == 3 and "mio" not in w.edit.toPlainText().lower()
    w.edit.undo(); assert w.edit.toPlainText().count("Noa") == 0                      # one undo step
    bar.text.setText("zzz"); assert bar.count.text() == "no matches"


def test_startup_reopens_the_last_project(tmp_path, monkeypatch):
    from cps import project as P
    from cps.ui.app import startup_path
    monkeypatch.setenv("CPS_DATA_DIR", str(tmp_path / "data"))
    a, b = tmp_path / "a.cpsproj", tmp_path / "b.cpsproj"; a.write_bytes(b""); b.write_bytes(b"")
    assert startup_path([]) is None
    P.add_recent(str(a)); P.add_recent(str(b))
    assert startup_path([]) == str(b)
    assert startup_path([str(a)]) == str(a)                      # an explicit file wins
    assert startup_path([], reopen_last=False) is None
    b.unlink(); assert startup_path([]) == str(a)                # deleted or moved: the one before


def test_divider_lines_in_card_text(qapp):
    from PySide6.QtGui import QFont
    from cps.render import layout_text_flow, layout_text_lines
    f = QFont("Segoe UI"); f.setPixelSize(300)
    plain, th0 = layout_text_lines("SETUP:\nDraw 3 cards", f, 6000.0, True, 1.0)
    for rule in ("---", "__________", "_" * 60, "***"):                       # a typed row of underscores no longer wraps
        lines, rules, th = layout_text_flow(f"SETUP:\n{rule}\nDraw 3 cards", f, 6000.0, True, 1.0)
        assert len(rules) == 1 and len(lines) == 2 and lines[0][0] == "SETUP:"
        assert lines[0][2] < rules[0][0] < lines[1][2] and th > th0
    lines, rules, _ = layout_text_flow("a - b\n--\n- item", f, 6000.0, True, 1.0)   # ordinary dashes stay text
    assert not rules and len(lines) == 3
    assert layout_text_flow("---\nx", f, 6000.0, True, 1.0)[1][0][0] == 0.0          # no gap above a leading divider


def test_builtin_turn_order_template(win):
    from cps import editing as E
    from cps.model import Card
    from cps.render import ImageCache, RenderContext, design_warnings, render_to_image
    d = win.designer; d.refresh_templates()
    items = [d.tlist.item(i) for i in range(d.tlist.count())]
    row = next(i for i, it in enumerate(items) if it.data(Qt.UserRole) == "builtin:turn_order"); d.tlist.setCurrentRow(row)
    t = d._cur_template(); assert t.design.width == 63 and len(t.design.layers) > 30
    assert "builtin:turn_order" not in win.project.data.templates                # nothing is added to the project until used
    card = Card(name="Ref", width=63, height=88); win.current_deck().cards.append(card)
    design = E.apply_template_to_card(win.project, card, t); assert card.front == design.id
    img = render_to_image(design, RenderContext(win.project, ImageCache(win.project)), 100)
    assert (img.width(), img.height()) == (248, 346)
    assert not [w for w in design_warnings(design, win.project, card) if w[0] in ("overflow", "missing-font")]


def test_select_all_and_move_the_whole_card(win):
    from cps import editing as E
    from cps.model import Card
    from cps.templates_builtin import turn_order_reference
    card = Card(name="Ref", width=63, height=88); win.current_deck().cards.append(card)
    E.apply_template_to_card(win.project, card, turn_order_reference()); win.designer.edit(card.id, "front", "")
    d = win.designer; d.select_all(); assert len(d.canvas.selected) == len(d.design.layers) > 30
    top = [l.y for l in d.design.layers]
    E.move_layers([l for l in d.design.layers if l.id in d.canvas.selected], 0, -1.0)      # the whole card moves as one
    assert all(abs(l.y - (y - 1.0)) < 1e-9 for l, y in zip(d.design.layers, top))
    note = next(l for l in d.design.layers if l.name == "Note box")
    assert note.y + note.h <= 84.5 and "starter's first split" in next(l for l in d.design.layers if l.name == "Note text").props["text"]


def test_final_scoring_template_as_a_back(win, monkeypatch):
    from cps.model import Card
    from cps.render import ImageCache, RenderContext, design_warnings, render_to_image
    from cps.templates_builtin import all_templates
    t = all_templates()["builtin:final_scoring"]
    assert t.design.height == 88 and max(l.y + l.h for l in t.design.layers if l.name != "Frame") <= 85           # inside the frame
    d = win.designer; d.refresh_templates()
    d.tlist.setCurrentRow(next(i for i in range(d.tlist.count()) if d.tlist.item(i).data(Qt.UserRole) == "builtin:final_scoring"))
    n = len(win.project.data.designs)
    import cps.ui.designer as ui
    monkeypatch.setattr(ui.QMessageBox, "information", staticmethod(lambda *a, **k: None))
    d.add_template_as_back()
    new = [x for x in win.project.data.designs.values() if x.kind == "back" and x.name.startswith("Final scoring")]
    assert len(win.project.data.designs) == n + 1 and len(new) == 1
    assert not [w for w in design_warnings(new[0], win.project, None) if w[0] in ("overflow", "missing-font")]
    card = Card(name="Ref2", width=63, height=88); win.current_deck().cards.append(card)
    monkeypatch.setattr(ui.QMessageBox, "question", staticmethod(lambda *a, **k: ui.QMessageBox.Yes))
    d.edit(card.id, "back", ""); d.tlist.setCurrentRow(d.tlist.currentRow()); d.apply_template_to_card()
    assert card.back_mode == "design" and win.project.data.designs[card.back].layers and card.back != new[0].id


def test_cut_pieces_carry_fold_marks(win):
    from PySide6.QtGui import QImage
    rb = booklet(); win.project.data.rulebooks.append(rb); pages = R.build_pages(win.project, rb)
    def dark_at_fold(fold_marks):
        rb.fold_marks = fold_marks
        im = QImage.fromData(rbcut._render(pages, [None, 0], rb, 150))
        x = im.width() // 2
        return sum(1 for y in range(0, 10) if im.pixelColor(x, y).lightness() < 200)
    assert dark_at_fold(True) >= 5 and dark_at_fold(False) == 0


def test_rulebook_insert_menu_and_settings_layout(win):
    ws = win.rulebook; win.project.data.rulebooks.append(booklet()); win.goto(4)
    ws.combo.setCurrentIndex(ws.combo.count() - 1)
    acts = {a.text(): a for a in ws.insert_menu.actions() if a.text()}
    assert {"Quote / note", "Page break", "Callout box", "Columns", "Cards and pictures", "Table", "Separator", "Page and cover"} <= set(acts)
    acts["Page break"].trigger(); assert "\\pagebreak" in ws.edit.toPlainText()
    before = ws.edit.toPlainText()
    acts["Callout box"].menu().actions()[1].trigger(); assert ":::note" in ws.edit.toPlainText() and ws.edit.toPlainText() != before
    assert not ws.fine_section.btn.isChecked() and not ws.output_section.btn.isChecked()


def test_bulk_delete_highlighted_and_ticked(win, monkeypatch):
    from cps.ui import deckmgr as dm
    monkeypatch.setattr(dm.QMessageBox, "question", staticmethod(lambda *a, **k: dm.QMessageBox.Yes))
    d = win.decks; win.goto(1); cards = win.current_deck().cards
    total = len(cards); assert total > 4
    d.table.selectAll(); d.table.clearSelection()
    for c in cards: c.enabled = False
    cards[0].enabled = cards[1].enabled = True; d._after_enable()
    d.delete_ticked(); assert len(win.current_deck().cards) == total - 2
    d.table.selectAll(); d.delete_selected(); assert win.current_deck().cards == []
