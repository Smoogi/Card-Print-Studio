import math, os
import pytest
from cps import insertgen as G
from cps.samples import build_sample_project
from cps.ui.main_window import MainWindow


@pytest.fixture
def win(qapp, tmp_path):
    w = MainWindow(build_sample_project(str(tmp_path)))
    yield w
    w.project.dirty = False
    w.close()


def test_default_fits_height_limit_and_one_sheet():
    d = G.design(G.InsertSpec())
    assert d.dims["height"] <= 45.0
    assert len(d.sheets) == 1
    assert not [w for w in d.warnings if w[0] == "error"]
    assert d.dims["max_cards_each"] >= 68


def test_polygons_are_simple_and_inside_sheet():
    s = G.InsertSpec()
    d = G.design(s)
    for sh in d.sheets:
        for poly in sh.cut():
            assert G.polygon_is_simple(poly)
            for x, y in poly:
                assert s.sheet_margin - 1e-6 <= x <= sh.w - s.sheet_margin + 1e-6
                assert s.sheet_margin - 1e-6 <= y <= sh.h - s.sheet_margin + 1e-6


def test_no_overlap_between_parts():
    d = G.design(G.InsertSpec(counts=[68, 58, 30], labels=["a", "b", "c"]))
    for sh in d.sheets:
        boxes = []
        for it in sh.items:
            w, h = it.size
            boxes.append((it.x, it.y, it.x + w, it.y + h))
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                assert a[2] <= b[0] + 1e-6 or b[2] <= a[0] + 1e-6 or a[3] <= b[1] + 1e-6 or b[3] <= a[1] + 1e-6


def test_tray_geometry_matches_dimensions():
    s = G.InsertSpec(notch_r=0)
    d = G.design(s)
    Wi, Li = s.sleeve_w + 2 * s.slack, s.sleeve_h + 2 * s.slack
    gap = 2 * s.paper_t + 0.4
    assert d.dims["tray_inner"] == pytest.approx((Li, 2 * Wi + gap))
    t = G.tray_part(s, Li, 2 * Wi + gap, [Wi / 2, 1.5 * Wi + gap])
    assert t.w == pytest.approx(Li + 2 * s.height)
    # with no scoops the net is a plain cross: area = floor + 4 walls + 4 tabs
    area = G.polygon_area(t.cut[0])
    floor = Li * (2 * Wi + gap)
    assert floor < area < floor + 2 * s.height * (Li + 2 * Wi + gap) + 4 * s.tab_w * s.height


def test_folds_lie_on_part_and_scoops_shrink_walls():
    s = G.InsertSpec()
    t = G.tray_part(s, 93, 137, [34, 103])
    xs = [p[0] for p in t.cut[0]]; ys = [p[1] for p in t.cut[0]]
    for a, b in t.fold:
        for x, y in (a, b):
            assert min(xs) - 1e-6 <= x <= max(xs) + 1e-6 and min(ys) - 1e-6 <= y <= max(ys) + 1e-6
    nonotch = G.tray_part(G.InsertSpec(notch_r=0), 93, 137, [34, 103])
    assert G.polygon_area(t.cut[0]) < G.polygon_area(nonotch.cut[0])


def test_height_limit_and_too_many_cards_warn():
    d = G.design(G.InsertSpec(height=48))
    assert any(l == "error" and "limit" in t for l, t in d.warnings)
    d = G.design(G.InsertSpec(counts=[100, 10], labels=["x", "y"]))
    assert any(l == "error" and "100 cards" in t for l, t in d.warnings)


def test_oversized_part_reported():
    d = G.design(G.InsertSpec(sheet_w=100, sheet_h=100))
    assert any(l == "error" and "larger than the sheet" in t for l, t in d.warnings)


def test_perforation_dashes_cover_line_evenly():
    segs = G.perforate(((0, 0), (100, 0)), 3.0, 1.2)
    assert segs[0][0] == (0, 0) and segs[-1][1][0] == pytest.approx(100)
    gaps = [segs[i + 1][0][0] - segs[i][1][0] for i in range(len(segs) - 1)]
    assert max(gaps) - min(gaps) < 1e-6 and 1.0 < gaps[0] < 1.5


def test_dxf_and_svg_roundtrip(tmp_path):
    from cps.cutexport import read_dxf
    d = G.design(G.InsertSpec())
    files = G.export_files(d, str(tmp_path))
    dxf = [f for f in files if f.endswith(".dxf")][0]
    ents = read_dxf(open(dxf).read(), d.sheets[0].h, studio=True)
    sh = d.sheets[0]
    n_cut = sum(len(poly) for poly in sh.cut())
    assert len(ents["CUT"]) == n_cut
    assert len(ents["SCORE"]) == len(sh.fold())
    assert "GUIDE" not in ents
    a = ents["CUT"][0]; b = sh.cut()[0]
    assert (a.x0, a.y0) == pytest.approx(b[0], abs=1e-4)
    svg = open([f for f in files if f.endswith(".svg")][0]).read()
    assert 'id="guide"' in svg and 'id="cut"' in svg
    assert os.path.exists([f for f in files if f.endswith(".txt")][0])


def test_pdf_page_size(qapp, tmp_path):
    d = G.design(G.InsertSpec())
    p = str(tmp_path / "i.pdf")
    assert G.export_pdf(d, p) == 1
    data = open(p, "rb").read()
    assert data.startswith(b"%PDF") and b"/MediaBox" in data


def test_workspace_saves_to_project(win):
    ws = win.inserts
    win.goto(5)
    ws.rows[0][1].setValue(70); ws.rebuild()
    assert win.project.data.inserts and win.project.data.inserts[0]["counts"][0] == 70
    # reopening the project restores the design
    ws.load_spec(G.InsertSpec()); ws.refresh()
    assert ws.rows[0][1].value() == 70 and ws.des.dims["stacks"][0][1] == 70
    win.project.dirty = False


def test_box_fits_tray_and_lid_slides_over_base():
    t = G.design(G.InsertSpec())
    b = G.BoxSpec(content_w=t.dims["outer"][0], content_l=t.dims["outer"][1], content_h=t.dims["height"])
    d = G.box_design(b)
    assert not [w for w in d.warnings if w[0] == "error"]
    assert d.dims["inner"][0] > t.dims["outer"][0] and d.dims["inner"][1] > t.dims["outer"][1]
    assert d.dims["base_h"] > t.dims["height"]
    base_outer = d.dims["base_outer"]; lid_outer = d.dims["outer"]
    assert lid_outer[0] > base_outer[0] and lid_outer[1] > base_outer[1]
    assert len(d.sheets) >= 1 and sum(len(s.items) for s in d.sheets) == 2
    for sh in d.sheets:
        for poly in sh.cut(): assert G.polygon_is_simple(poly)


def test_box_warnings_and_exports(tmp_path):
    d = G.box_design(G.BoxSpec(lid_depth=70))
    assert any(l == "error" and "deeper" in t for l, t in d.warnings)
    d = G.box_design(G.BoxSpec(fold_style="perforate"))
    files = G.export_files(d, str(tmp_path))
    assert any(f.endswith(".dxf") for f in files)
    txt = open([f for f in files if f.endswith(".txt")][0], encoding="utf-8").read()
    assert "two-piece box" in txt and "slip-on lid" in txt


def test_workspace_box_mode_saves(win):
    ws = win.inserts; win.goto(5)
    ws.mode.setCurrentIndex(1)
    assert ws.des and ws.des.spec.kind == "box"
    ws.lid_d.setValue(24); ws.rebuild()
    assert win.project.data.insert_box["lid_depth"] == 24
    ws.mode.setCurrentIndex(0); ws.load_box(G.BoxSpec()); ws.refresh()
    assert ws.bh.value() > 40
    win.project.dirty = False


def test_use_my_decks_counts_unticked_cards_and_takes_two_biggest(win):
    decks = win.project.data.decks
    total = sum(max(0, c.quantity) for c in decks[0].cards)
    for c in decks[0].cards: c.enabled = False
    ws = win.inserts; ws.from_decks()
    assert total in [r[1].value() for r in ws.rows[:2]]
    assert all(r[1].value() == 0 for r in ws.rows[2:])


def test_screen_order_deck_picker_and_stale_message(win):
    bar = [a.iconText() for a in win.ws_actions[0].associatedObjects()[0].actions() if a.isCheckable()]
    assert bar == ["Designer", "Decks", "Print && Cut", "Rulebook", "Inserts", "Profiles"]
    win.goto(1); assert all(a.isVisible() for a in win.deck_tools)
    win.statusBar().showMessage("old news"); win.goto(4)
    assert not any(a.isVisible() for a in win.deck_tools) and win.statusBar().currentMessage() == ""
    assert win.ws_actions[4].isChecked() and win.ws_actions[4].shortcut().toString() == "Ctrl+4"
    card = win.project.data.decks[0].cards[0]
    win.goto(1); win.edit_card(card.id, "front", "")
    assert win.stack.currentIndex() == 0 and "Editing" in win.statusBar().currentMessage()
