import pytest

from cps import boxgen as B
from cps import insertgen as G
from cps.project import Project
from cps.samples import build_sample_project
from cps.ui.main_window import MainWindow


@pytest.fixture
def win(qapp, tmp_path):
    w = MainWindow(build_sample_project(str(tmp_path)))
    yield w
    w.project.dirty = False
    w.close()


def spec(**kw):
    base = dict(rows=2, cols=2, cells=[{"label": "A", "count": 30}, {"label": "B", "count": 30}, {"label": "C", "count": 20}, {}])
    base.update(kw)
    return B.GridSpec(**base)


@pytest.mark.parametrize("material", list(B.MATERIALS))
@pytest.mark.parametrize("construction", list(B.CONSTRUCTIONS))
def test_every_material_and_build_makes_clean_outlines(material, construction):
    box = B.design(spec(material=material, paper_t=B.MATERIALS[material][1], construction=construction))
    assert box.pieces
    for piece in box.pieces:
        for poly in piece.cut:
            assert G.polygon_is_simple(poly), piece.name
            assert all(-1e-6 <= x <= piece.w + 1e-6 and -1e-6 <= y <= piece.h + 1e-6 for x, y in poly)
    for sheet in box.sheets:
        for poly in sheet.cut():
            assert all(-1e-6 <= x <= 210 + 1e-6 and -1e-6 <= y <= 297 + 1e-6 for x, y in poly)


def test_size_follows_the_cards_and_the_grid():
    one, two = B.design(spec(rows=1, cols=1)), B.design(spec(rows=1, cols=2))
    assert two.dims["inner"][0] > 2 * one.dims["inner"][0] - 1
    assert one.dims["wall"] == 18                         # 30 cards of 0.5 mm plus 3 mm
    assert B.design(spec(rows=1, cols=1, wall_h=40)).dims["wall"] == 40
    errors = [t for lv, t in B.design(spec(wall_h=12)).warnings if lv == "error"]
    assert errors


def test_grid_has_interlocking_dividers():
    names = [p.name for p in B.design(spec(rows=3, cols=2)).pieces]
    assert names.count("Divider A1") == 1 and {"Divider B1", "Divider B2"} <= set(names)


def test_large_pieces_are_split_over_pages_and_left_out_of_cut_files(qapp, tmp_path):
    box = B.design(spec(rows=3, cols=3, cells=[{"label": "A", "count": 60}] * 9, material="board15", paper_t=1.5, construction="bend"))
    assert "Base" in box.oversize
    base = next(p for p in box.pieces if p.name == "Base")
    _, nx, ny, offsets = B.tiles(base, 190, 270)
    assert nx * ny == len(offsets) > 1
    assert all(it.part.name != "Base" for sh in box.sheets for it in sh.items)
    pages = B.export_template(box, tmp_path / "t.pdf")
    assert pages > len(offsets) and (tmp_path / "t.pdf").stat().st_size > 2000


def test_print_and_cut_stays_inside_the_registration_marks(qapp, tmp_path, win):
    settings = win.project.data.print_settings
    box = B.design(spec(rows=1, cols=2, colour="#f9dfec"))
    pages, skipped = B.mark_pages(box, settings)
    assert pages and len(pages) + len(skipped) == len(box.pieces)
    for _, sheet in pages:
        for poly in sheet.cut():
            for x, y in poly:
                assert settings.pc_margin_x <= x <= 210 - settings.pc_margin_x
                assert settings.pc_margin_y <= y <= 297 - settings.pc_margin_y
    files, _ = B.export_print_cut(box, tmp_path / "pc", settings)
    assert len(files) == len(pages) + 1
    assert len(B.export_cut_files(box, tmp_path / "cut")) == 2 * len(box.sheets)


def test_screen_builds_saves_and_reopens(win, tmp_path):
    g = win.inserts
    win.inserts.refresh()
    g.rows.setValue(2)
    deck = win.project.data.decks[0].name
    g.cell_widgets[0][0][0].setCurrentText(deck)
    g.material.setCurrentIndex(g.material.findData("board2"))
    assert g.construction.currentData() == "panels" and g.paper_t.value() == 2.0
    g.rebuild()
    g.view.resize(500, 400)
    assert not g.view.grab().isNull()
    path = str(tmp_path / "box.cpsproj")
    win.project.save(path)
    saved = Project.open(path).data.grid_box
    assert saved["rows"] == 2 and saved["material"] == "board2" and saved["cells"][0]["decks"][0]["label"] == deck


def test_lid_picture_is_kept_in_the_project(win):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QImage
    img = QImage(8, 8, QImage.Format_RGB32); img.fill(0x123456)
    buf = QBuffer(); buf.open(QIODevice.WriteOnly); img.save(buf, "PNG")
    key = win.project.add_asset_bytes(bytes(buf.data()), "lid.png", "image")
    g = win.inserts
    win.inserts.refresh(); g.set_image(key); g.rebuild()
    assert key not in win.project.unused_assets() and g.lid_image(key) is not None


def two_stacks(**kw):
    cells = [{"decks": [{"label": "Main", "count": 68}]}, {"decks": [{"label": "Reference", "count": 4}, {"label": "Side", "count": 40}]}]
    return B.GridSpec(rows=1, cols=2, cells=cells, **kw)


def test_decks_share_one_stack():
    box = B.design(two_stacks())
    assert box.dims["stacks"][1] == ("Reference + Side", 44)
    assert box.dims["wall"] == 37 and box.dims["raised"] == [0, 0]


@pytest.mark.parametrize("construction", list(B.CONSTRUCTIONS))
def test_false_bottom_levels_the_shorter_stack(construction):
    box = B.design(two_stacks(risers=True, construction=construction))
    assert box.dims["raised"] == [0, pytest.approx(12.0)]        # 68 cards against 44, 0.5 mm each
    pieces = [p for p in box.pieces if p.name.startswith("False bottom 2")]
    assert len(pieces) == (2 if construction == "panels" else 1)
    for p in pieces:
        assert G.polygon_is_simple(p.cut[0])
    assert any("false bottom" in step.lower() for step in box.steps)


def test_single_deck_compartments_saved_earlier_still_load():
    assert B.GridSpec(cells=[{"label": "Main", "count": 68}]).cell(0) == ("Main", 68)


def test_screen_adds_and_removes_a_deck_in_a_stack(win):
    g = win.inserts
    win.inserts.refresh()
    name = win.project.data.decks[0].name
    g.add_deck(0)
    assert len(g.cell_widgets[0]) == 2
    g.cell_widgets[0][1][0].setCurrentText(name)
    g.risers.setChecked(True); g.rebuild()
    assert g.spec().parts(0)[-1][0] == name and g.spec().risers
    g.view.resize(500, 400)
    assert not g.view.grab().isNull()
    g.remove_deck(0, 1)
    assert len(g.cell_widgets[0]) == 1


@pytest.mark.parametrize("construction", list(B.CONSTRUCTIONS))
@pytest.mark.parametrize("style", list(B.LID_STYLES))
@pytest.mark.parametrize("notch", list(B.LID_NOTCHES))
def test_every_lid_type_has_clean_outlines(construction, style, notch):
    for fit in B.LID_FITS:
        box = B.design(spec(construction=construction, lid_style=style, lid_notch=notch, lid_fit=fit))
        for piece in box.pieces:
            assert G.polygon_is_simple(piece.cut[0]), (piece.name, fit)
        assert not [t for lv, t in box.warnings if lv == "error"]


def test_full_lid_reaches_the_bottom_and_notches_are_cut():
    plain = B.design(spec(lid_fit="full", construction="bend", paper_t=1.0))
    assert plain.dims["lid_depth"] == plain.dims["wall"] + 1.0
    assert any("notches" in t for _, t in plain.warnings)
    notched = B.design(spec(lid_fit="full", lid_notch="long", construction="bend", paper_t=1.0))
    lid = lambda box: next(p for p in box.pieces if p.name == "Lid")
    assert len(lid(notched).cut[0]) == len(lid(plain).cut[0]) + 2 * 17          # one half circle on each long side
    assert G.polygon_area(lid(notched).cut[0]) < G.polygon_area(lid(plain).cut[0])


def test_sleeve_and_hinged_lid_replace_the_lift_off_lid():
    assert [p.name for p in B.design(spec(lid_style="sleeve")).pieces][-1] == "Sleeve"
    hinged = B.design(spec(lid_style="hinged"))
    assert [p.name for p in hinged.pieces][-1] == "Lid" and any("back wall" in s for s in hinged.steps)


def test_my_card_size_and_measured_stack(win):
    g = win.inserts; g.refresh()
    from cps.ui.boxws import DECK_SIZE
    g.sleeve.setCurrentText("Custom"); g.sleeve.setCurrentText(DECK_SIZE)
    design = win.project.data.designs[win.project.data.decks[0].cards[0].front]
    assert g.card_w.value() == pytest.approx(design.width, abs=0.05)
    g.stack_n.setValue(40); g.stack_mm.setValue(14.0); g.use_measured()
    assert g.card_mm.value() == pytest.approx(0.35)


@pytest.mark.parametrize("style", list(B.LID_STYLES))
@pytest.mark.parametrize("construction", ["tabs", "panels"])
def test_card_style_art_reaches_the_3d_lid(win, style, construction):
    g = win.inserts; g.refresh()
    g.card_style.setChecked(True); g.lid_card.setCurrentIndex(1); g.side_cards['front'].setCurrentIndex(1); g.side_cards['left'].setCurrentIndex(2)
    g.lid_style.setCurrentIndex(g.lid_style.findData(style)); g.lid_notch.setCurrentIndex(g.lid_notch.findData("long"))
    g.construction.setCurrentIndex(g.construction.findData(construction)); g.rebuild()
    assert g.spec().card_style and g.card_art(g.spec().lid_card) is not None
    faces = g.view.lid_faces()
    assert "top" in faces and len(faces) >= 3
    g.view.show_lid = True; g.view.resize(500, 400)
    assert not g.view.grab().isNull()


@pytest.mark.parametrize("style", list(B.LID_STYLES))
@pytest.mark.parametrize("construction", list(B.CONSTRUCTIONS))
def test_every_lid_side_is_named_once(style, construction):
    box = B.design(spec(lid_style=style, construction=construction))
    sides = [f.side for p in box.pieces for f in p.faces if f.role == "lid_side"]
    assert len(sides) == len(set(sides)) == (2 if style == "sleeve" else 4)


def test_old_single_side_character_fills_all_four():
    s = B.GridSpec.from_dict({"side_card": "abc"})
    assert (s.front_card, s.back_card, s.left_card, s.right_card, s.side_card) == ("abc",) * 4 + ("",)


@pytest.mark.parametrize("corner", ["tl", "br"])
@pytest.mark.parametrize("where", list(B.INFO_PLACES))
def test_game_info_and_bottom_are_drawn_and_saved(win, corner, where):
    g = win.inserts; g.refresh()
    g.rebuild(); plain = g.view.bottom_image()
    g.info_corner.setCurrentIndex(g.info_corner.findData(corner)); g.info_where.setCurrentIndex(g.info_where.findData(where))
    g.players.setText("2-4 players"); g.play_time.setText("30 min"); g.age.setText("10+")
    g.bottom_text.setPlainText("A long description of the game. " * 8); g.bottom_title.setChecked(True)
    g.bottom_card.setCurrentIndex(1); g.rebuild()
    saved = B.GridSpec.from_dict(win.project.data.grid_box)
    assert (saved.info_corner, saved.info_where, saved.players, saved.bottom_title) == (corner, where, "2-4 players", True)
    assert B.has_bottom(saved) and g.view.bottom_image() != plain
    g.bottom_on.setChecked(True); g.view.resize(500, 400)
    assert not g.view.grab().isNull()
    g.load(B.GridSpec()); g.load(saved)
    assert g.spec().bottom_text == saved.bottom_text and g.spec().info_corner == corner


@pytest.mark.parametrize("depth", [14.0, 18.0, 37.0])
@pytest.mark.parametrize("construction", list(B.CONSTRUCTIONS))
def test_notched_sides_are_recognised(construction, depth):
    s = spec(construction=construction, lid_notch="long", lid_depth=depth)
    box = B.design(s)
    notched = [f.side for p in box.pieces for f in p.faces if f.role == "lid_side" and B._has_notch(p, f, s)]
    assert len(notched) == 2


@pytest.mark.parametrize("rows,cols", [(1, 2), (2, 1), (2, 2), (3, 3)])
@pytest.mark.parametrize("style", list(B.DIVIDERS))
def test_both_divider_styles(rows, cols, style):
    box = B.design(spec(rows=rows, cols=cols, divider_style=style))
    dividers = [p for p in box.pieces if p.name.startswith("Divider")]
    assert len(dividers) == rows + cols - 2
    for p in dividers:
        assert p.copies == (1 if style == "folded" else 2)
        for poly in p.cut:
            assert G.polygon_is_simple(poly)
            assert all(-1e-6 <= x <= p.w + 1e-6 and -1e-6 <= y <= p.h + 1e-6 for x, y in poly)
    assert any(("along its top" in line) == True for line in box.steps) == (style == "folded")


def test_folded_slots_let_the_two_directions_lock():
    box = B.design(spec(rows=2, cols=2, divider_style="folded"))
    a, b = (next(p for p in box.pieces if p.name == n) for n in ("Divider A1", "Divider B1"))
    h = box.dims["divider_h"]
    assert len(a.cut) == 2 and len(b.cut) == 1                     # A: a window over its top fold; B: notches at the floor
    ys = [y for _, y in a.cut[1]]
    assert (min(ys), max(ys)) == pytest.approx((h / 2, h * 1.5))
    assert a.h == b.h == pytest.approx(2 * h)


def test_thick_board_dividers_stay_single(win):
    box = B.design(spec(material="board2", paper_t=2.0, construction="panels", divider_style="folded"))
    assert {p.copies for p in box.pieces if p.name.startswith("Divider")} == {1} and box.dims["divider_style"] == "glued"
