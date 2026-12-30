"""Printing a selection that spans several decks."""
from PySide6.QtCore import Qt

from cps import job
from cps.deck import combined_deck, resolve_back
from cps.samples import build_sample_project
from cps.model import Card, Deck


def two_decks(tmp_path):
    proj = build_sample_project(str(tmp_path / "s"))
    main = proj.data.decks[0]
    front = main.cards[0].front; back = main.cards[1].front
    side = Deck(name="Side", cards=[Card(name="Extra", front=front, quantity=1), Card(name="Off", front=front, enabled=False)], global_back=back)
    proj.data.decks.append(side)
    return proj, main, side


def test_selection_across_decks_keeps_each_decks_back(tmp_path):
    proj, main, side = two_decks(tmp_path)
    a, b = main.cards[0], side.cards[0]
    assert combined_deck(proj, main, None) is main and combined_deck(proj, main, {a.id}) is main
    d = combined_deck(proj, main, {a.id, b.id})
    assert d is not main and [c.id for c in d.cards] == [a.id, b.id]
    ins, layout = job.plan_job(proj, d, proj.settings, {a.id, b.id})
    backs = {i.card_id: i.back for i in ins}
    assert backs[a.id] == resolve_back(main, a) and backs[b.id] == side.global_back
    assert b.back_mode == "inherit" and len(main.cards) > 1 and len(side.cards) == 2           # project untouched
    m = job.export_job(proj, d, str(tmp_path / "out"), only_ids={a.id, b.id},
                       options=job.JobOptions(card_images=True, finishing_masks=False, snapshot=True))
    assert m["total_cards"] == len(ins) and "Side" in m["deck"]


def test_picker_and_print_studio(qapp, tmp_path):
    from cps.ui.main_window import MainWindow
    from cps.ui.printstudio import CardPickerDialog
    proj, main, side = two_decks(tmp_path)
    win = MainWindow(proj)
    try:
        dlg = CardPickerDialog(proj, {main.cards[0].id})
        assert dlg.selected() == [main.cards[0].id]
        dlg.tree.topLevelItem(1).setCheckState(0, Qt.Checked)                  # a whole deck; its disabled card stays out
        assert dlg.selected() == [main.cards[0].id, side.cards[0].id]
        dlg.search.setText("extra"); assert not dlg.tree.topLevelItem(1).isHidden() and dlg.tree.topLevelItem(0).isHidden()
        ps = win.print
        ps.set_selection(dlg.selected(), "2 chosen"); ps.recompute()
        assert len(ps.instances) >= 2 and {i.card_id for i in ps.instances} == set(dlg.selected())
        ps.clear_selection(); ps.recompute(); assert ps.print_deck() is win.current_deck()
    finally:
        win.project.dirty = False; win.close()
