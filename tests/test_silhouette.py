"""Silhouette Print & Cut workflow: orientation default, safe zones, bleed spacing, PNG/vector consistency, determinism."""
import hashlib
import os

import pytest
from PySide6.QtGui import QImage

from cps import cutexport as C, deck as D, silhouette as SI
from cps.geometry import Rect
from cps.layout import effective_spacing, layout_sheets, validate_layout
from cps.model import PrintSettings, ProjectData, from_dict, to_dict
from cps.project import Project

from .helpers import make_deck


def studio(**kw):
    s = PrintSettings(cut_mode="studio_pc", bleed=1.0, bleed_mode="replicate", duplex="auto")
    for k, v in kw.items(): setattr(s, k, v)
    return s


def plan(proj, n=10, qty=1, **kw):
    deck = make_deck(proj, n, qty)
    s = studio(**kw)
    return deck, s, layout_sheets(D.expand_instances(proj, deck), s)


def test_portrait_is_default_and_saved_projects_keep_their_value(tmp_path):
    assert PrintSettings().orientation == "portrait" and Project().settings.orientation == "portrait"
    p = Project(); p.settings.orientation = "landscape"; p.save(str(tmp_path / "a.cpsproj"))
    q = Project.open(str(tmp_path / "a.cpsproj")); assert q.settings.orientation == "landscape"
    old = to_dict(ProjectData()); old["print_settings"]["orientation"] = "auto"
    assert from_dict(ProjectData, old).print_settings.orientation == "auto"          # existing file: not overwritten
    del old["print_settings"]["orientation"]                                            # very old file without the field gets the new default
    assert from_dict(ProjectData, old).print_settings.orientation == "portrait"


@pytest.mark.parametrize("orient,wh", [("portrait", (210, 297)), ("landscape", (297, 210))])
def test_a4_orientations(orient, wh):
    proj = Project(); deck, s, L = plan(proj, 12, 1, orientation=orient)
    assert (L.sheet_w, L.sheet_h) == wh and L.orientation == orient and not validate_layout(L)


def test_cards_keep_exact_size_and_avoid_reserved_bands():
    proj = Project(); deck, s, L = plan(proj, 20, 1)
    zones = L.exclusions
    assert len(zones) == 6 and not validate_layout(L)
    b = s.bleed
    for sh in L.sheets:
        for pl in sh.placements:
            assert sorted((round(pl.w, 6), round(pl.h, 6))) == [63.5, 88.9]                # size untouched by bleed
            bleed_rect = Rect(pl.x - b, pl.y - b, pl.w + 2 * b, pl.h + 2 * b)
            assert not any(bleed_rect.intersects(z, 1e-6) for z in zones)
    assert SI.studio_warnings(L, s, proj) == []


def test_gutter_is_at_least_twice_the_bleed_and_bleeds_do_not_overlap():
    proj = Project(); deck, s, L = plan(proj, 12, 1, gutter=0.5, bleed=1.5)
    assert effective_spacing(s)[2] >= 3.0
    assert not [w for w in SI.studio_warnings(L, s, proj) if w[0] == "studio-bleed-overlap"]


def test_bleed_changes_spacing_not_card_size_and_margins_are_configurable():
    proj = Project()
    _, s0, L0 = plan(proj, 40, 1, bleed=0.0)
    _, s2, L2 = plan(proj, 40, 1, bleed=2.0)
    assert L2.cards_per_sheet <= L0.cards_per_sheet
    _, sw, Lw = plan(proj, 40, 1, bleed=0.0, pc_margin_y=5, pc_mark_len=10)
    assert Lw.cards_per_sheet >= L0.cards_per_sheet and abs(Lw.printable.h - 287) < 1e-9
    assert abs(L0.printable.w - (210 - 2 * 10.0)) < 1e-9 and abs(L0.printable.h - (297 - 2 * 10.0)) < 1e-9     # defaults: Studio minimum inset 10 mm


def test_manual_move_into_reserved_area_is_warned():
    proj = Project(); deck, s, L = plan(proj, 4, 1)
    pl = L.sheets[0].placements[0]; pl.y = 2.0
    w = SI.studio_warnings(L, s, proj)
    assert any(c in ("studio-cut-zone", "studio-bleed-zone", "studio-cut-outside-marks") for c, _ in w)


def _exported(tmp_path, proj, deck, s, L, dpi=100, name="out"):
    folder = tmp_path / name
    files = SI.export_silhouette_package(proj, deck, L, s, str(folder), dpi=dpi)
    return folder, files


def test_package_png_and_vectors_share_one_coordinate_system(tmp_path, qapp):
    proj = Project(); deck, s, L = plan(proj, 9, 1)
    s.duplex = "none"; s.cut_offset_y = 0.0     # geometry test: the permanent 0.5 mm machine offset is tested separately
    folder, files = _exported(tmp_path, proj, deck, s, L, dpi=100)
    names = sorted(os.path.basename(f) for f in files)
    assert "sheet_001_front.png" in names and "sheet_001_cut.dxf" in names and "sheet_001_cut.svg" in names and "silhouette_import_guide.txt" in names
    img = QImage(str(folder / "sheet_001_front.png"))
    assert (img.width(), img.height()) == (round(210 / 25.4 * 100), round(297 / 25.4 * 100))
    assert abs(img.dotsPerMeterX() - 100 / 0.0254) < 2
    sh = L.sheets[0]
    # vectors == layout rectangles (trim outlines), nothing else
    svg = (folder / "sheet_001_cut.svg").read_text("utf-8")
    assert "registration" not in svg and "sheet-outline" not in svg and svg.count("<path") == 1
    assert 'width="595.2756pt"' in svg and 'viewBox="0 0 210 297"' in svg
    dxf = (folder / "sheet_001_cut.dxf").read_text("utf-8")
    layers = C.read_dxf(dxf, L.sheet_h, studio=True); assert list(layers) == ["CUT"]; segs = layers["CUT"]
    assert "REG_MARKS" not in dxf.split("ENTITIES")[1] and "SHEET" not in dxf.split("ENTITIES")[1]
    xs = [v for g in segs if hasattr(g, "x0") for v in (g.x0, g.x1)]; ys = [v for g in segs if hasattr(g, "y0") for v in (g.y0, g.y1)]
    bx, by, bw, bh = C.cards_bbox(L, sh, proj)
    assert abs(min(xs) - bx) < 1e-3 and abs(max(xs) - (bx + bw)) < 1e-3 and abs(min(ys) - by) < 1e-3 and abs(max(ys) - (by + bh)) < 1e-3
    # that bbox is exactly the placements' bbox -> PNG pixel positions of the cards match the vector positions
    px0 = min(p.x for p in sh.placements); px1 = max(p.x + p.w for p in sh.placements)
    assert abs(bx - px0) < 1e-3 and abs(bx + bw - px1) < 1e-3
    # the artwork has no marks/lines in the reserved band (white): sample the top band
    band = img.copy(0, 0, img.width(), int(s.pc_margin_y / 25.4 * 100) - 1)
    assert all(band.pixelColor(x, y).rgb() == 0xFFFFFFFF for x in range(0, band.width(), 7) for y in range(0, band.height(), 5))


def test_rounded_cut_paths_dedupe_and_dxf_units(tmp_path):
    proj = Project(); deck, s, L = plan(proj, 8, 1)
    sh = L.sheets[0]
    dxf = C.sheet_dxf(L, sh, proj, False, cards_only=True)
    assert "$INSUNITS\n70\n4\n" in dxf and "$MEASUREMENT\n70\n1\n" in dxf                    # DXF units = millimetres
    segs = C.contours_for_sheet(sh, proj)
    arcs = [g for g in segs if not hasattr(g, "x0")]
    assert len(arcs) == 4 * len(sh.placements)                                         # every corner is a real arc (radius 3 mm)
    assert all(abs(a.r - 3.0) < 1e-6 for a in arcs)
    keys = [tuple(round(v, 4) for v in (min((g.x0, g.y0), (g.x1, g.y1)) + max((g.x0, g.y0), (g.x1, g.y1)))) for g in segs if hasattr(g, "x0")]
    assert len(keys) == len(set(keys))                                                  # no duplicate / doubled lines


def test_multi_sheet_front_back_alignment_and_determinism(tmp_path, qapp):
    proj = Project(); deck, s, L = plan(proj, 20, 1)
    assert L.total_sheets >= 2
    a, fa = _exported(tmp_path, proj, deck, s, L, dpi=60, name="a")
    b, fb = _exported(tmp_path, proj, deck, s, L, dpi=60, name="b")
    for f in fa:
        g = f.replace(str(a), str(b)); assert hashlib.sha256(open(f, "rb").read()).hexdigest() == hashlib.sha256(open(g, "rb").read()).hexdigest(), f
    n = L.total_sheets
    for i in range(1, n + 1):
        for suffix in ("cut.dxf", "cut.svg", "front.png"):
            assert (a / f"sheet_{i:03d}_{suffix}").exists()
    from cps.duplex import back_placements
    sh = L.sheets[0]
    bps = back_placements(sh, L.sheet_w, L.sheet_h, s.flip, s.back_orientation, s.mirror_back_art)
    for bp in bps:                                              # every back sits exactly behind its front (mirror about the flip axis)
        fp = bp.front
        assert abs((bp.x + bp.w / 2) - (L.sheet_w - (fp.x + fp.w / 2))) < 1e-6 or abs((bp.y + bp.h / 2) - (L.sheet_h - (fp.y + fp.h / 2))) < 1e-6


def test_guide_contains_exact_dimensions_and_is_deterministic():
    proj = Project(); deck, s, L = plan(proj, 8, 1)
    g1 = SI.import_guide(proj, L, s, 300, ("F", "B")); g2 = SI.import_guide(proj, L, s, 300, ("F", "B"))
    assert g1 == g2 and "210 x 297 mm" in g1 and "2480 x 3508 px" in g1 and "63.5 x 88.9 mm" in g1 and "As-is" in g1 and "Fit to Page" in g1 and "NOT been tested" in g1
    x, y, w, h = C.cards_bbox(L, L.sheets[0], proj)
    assert f"X = {x:.2f} mm" in g1


def test_63_x_88_card_stays_exactly_63_x_88():
    from cps.model import Card
    proj = Project(); deck = proj.deck()
    for i in range(6): deck.cards.append(Card(name=f"C{i}", width=63.0, height=88.0, radius=3.0))
    L = layout_sheets(D.expand_instances(proj, deck), studio())
    for sh in L.sheets:
        for pl in sh.placements: assert sorted((round(pl.w, 6), round(pl.h, 6))) == [63.0, 88.0]
        bx, by, bw, bh = C.cards_bbox(L, sh, proj)
        assert bw > 0 and bh > 0


def test_progress_callbacks_run_on_the_ui_thread(qapp):
    """Regression: finish/progress used to run on the worker thread and froze the app at 66% when a message box opened."""
    import threading, time
    from cps.ui.common import run_with_progress
    main = threading.get_ident(); seen = {}
    def work(progress, cancel):
        progress(0.5, "half"); return 42
    def done(res, err): seen["t"] = threading.get_ident(); seen["res"] = res
    run_with_progress(None, "t", work, done)
    end = time.time() + 10
    while "t" not in seen and time.time() < end:
        qapp.processEvents(); time.sleep(0.01)
    assert seen.get("res") == 42 and seen["t"] == main


def test_every_cut_outline_is_inside_the_registration_marks():
    """Studio greys out (does not cut) lines outside the rectangle between its marks."""
    for kw in ({}, {"pc_margin_x": 8.0, "pc_margin_y": 8.0}, {"orientation": "landscape"}):
        proj = Project(); deck, s, L = plan(proj, 30, 1, **kw)
        pr = L.printable
        for sh in L.sheets:
            for pl in sh.placements: assert pr.contains(pl.rect, 1e-6), (kw, pl.rect, pr)
        assert SI.studio_warnings(L, s, proj) == []
    proj = Project(); deck, s, L = plan(proj, 6, 1, pc_margin_x=7.0, pc_margin_y=15.88)
    assert L.cards_per_sheet >= 6          # smaller side inset (set the same in Studio) fits three across


def test_app_print_draws_studio_marks_but_package_artwork_never_does(qapp):
    from cps.printexport import render_sheet_image
    proj = Project(); deck, s, L = plan(proj, 6, 1)
    dpi = 100
    ex = None
    img = render_sheet_image(proj, deck, L, s, 0, "F", dpi, None, None)                      # app print path (marks on)
    mx, my = s.pc_margin_x, s.pc_margin_y
    def dark(im, x_mm, y_mm):
        return im.pixelColor(int(x_mm / 25.4 * dpi), int(y_mm / 25.4 * dpi)).lightness() < 80
    assert dark(img, mx + 10, my) and dark(img, mx, my + 10) and dark(img, 210 - mx - 10, 297 - my)
    art = SI.render_artwork(proj, deck, L, s, 0, "F", dpi)                                   # package artwork stays clean
    assert not dark(art, mx + 10, my) and not dark(art, mx, my + 10)


def test_sheet_selection_parsing_and_filtered_exports(tmp_path, qapp):
    from cps.duplex import parse_sheet_selection as P
    assert P("", 5) is None and P("all", 5) is None and P(" ALL ", 5) is None
    assert P("2", 5) == [1] and P("1-3, 5", 5) == [0, 1, 2, 4] and P("3-1", 5) == [0, 1, 2] and P("4-", 5) == [3, 4] and P("2;2,1", 5) == [0, 1]
    for bad in ("0", "6", "a", "1-9", "1,,x"):
        with pytest.raises(ValueError): P(bad, 5)
    proj = Project(); deck, s, L = plan(proj, 20, 1)
    assert L.total_sheets >= 3
    files = SI.export_silhouette_package(proj, deck, L, s, str(tmp_path / "p"), dpi=50, sides=("F",), sheets=[1])
    names = sorted(os.path.basename(f) for f in files)
    assert names == ["sheet_002_cut.dxf", "sheet_002_cut.svg", "sheet_002_front.png", "silhouette_import_guide.txt"]
    from cps.printexport import export_pdf
    full = export_pdf(proj, deck, L, s, str(tmp_path / "a.pdf"), "fronts")
    part = export_pdf(proj, deck, L, s, str(tmp_path / "b.pdf"), "fronts", sheets=[0, 2])
    assert full[0] == L.total_sheets and part[0] == 2


def test_cut_offset_moves_only_the_cut_lines(tmp_path, qapp):
    proj = Project(); deck, s, L = plan(proj, 6, 1); s.duplex = "none"; s.cut_offset_y = 0.0   # baseline without the default offset
    a = SI.export_silhouette_package(proj, deck, L, s, str(tmp_path / "a"), dpi=50, sides=("F",))
    s.cut_offset_y = 0.5; s.cut_offset_x = -0.25
    b = SI.export_silhouette_package(proj, deck, L, s, str(tmp_path / "b"), dpi=50, sides=("F",))
    rd = lambda d, n: open(tmp_path / d / n, "rb").read()
    assert rd("a", "sheet_001_front.png") == rd("b", "sheet_001_front.png")            # artwork never moves
    sa = C.read_dxf(rd("a", "sheet_001_cut.dxf").decode(), L.sheet_h, studio=True)["CUT"]
    sb = C.read_dxf(rd("b", "sheet_001_cut.dxf").decode(), L.sheet_h, studio=True)["CUT"]
    la = [g for g in sa if hasattr(g, "x0")]; lb = [g for g in sb if hasattr(g, "x0")]
    assert len(la) == len(lb) and all(abs(q.x0 - p.x0 - (-0.25)) < 1e-3 and abs(q.y0 - p.y0 - 0.5) < 1e-3 for p, q in zip(la, lb))
    assert L.sheets[0].placements[0].y == plan(proj, 6, 1)[2].sheets[0].placements[0].y   # layout itself untouched
    g = open(tmp_path / "b" / "silhouette_import_guide.txt", encoding="utf-8").read()
    assert "shifted by X -0.25 mm, Y +0.5 mm" in g


def test_default_job_export_applies_the_half_millimetre_cut_offset(tmp_path, qapp):
    """A job created with untouched settings must shift the cut lines by +0.5 mm in Y relative to the layout rectangles."""
    proj = Project(); deck, s, L = plan(proj, 6, 1); s.duplex = "none"
    assert s.cut_offset_y == 0.5
    b = SI.export_silhouette_package(proj, deck, L, s, str(tmp_path / "d"), dpi=50, sides=("F",))
    base = Project(); deck0, s0, L0 = plan(base, 6, 1); s0.duplex = "none"; s0.cut_offset_y = 0.0
    SI.export_silhouette_package(base, deck0, L0, s0, str(tmp_path / "z"), dpi=50, sides=("F",))
    rd = lambda d: C.read_dxf(open(tmp_path / d / "sheet_001_cut.dxf", "rb").read().decode(), L.sheet_h, studio=True)["CUT"]
    lz = [g for g in rd("z") if hasattr(g, "y0")]; ld = [g for g in rd("d") if hasattr(g, "y0")]
    assert len(lz) == len(ld) and all(abs(q.y0 - p.y0 - 0.5) < 1e-3 and abs(q.x0 - p.x0) < 1e-3 for p, q in zip(lz, ld))


def test_cut_offset_y_defaults_to_half_a_millimetre():
    """The measured machine offset must apply to every new job without the user having to remember it."""
    from cps.model import PrintSettings
    s = PrintSettings()
    assert s.cut_offset_y == 0.5 and s.cut_offset_x == 0.0


def test_blank_cards_keep_layout_and_marks_but_drop_artwork(qapp):
    from cps.printexport import render_sheet_image
    proj = Project(); deck, s, L = plan(proj, 6, 1); s.duplex = "none"
    full = render_sheet_image(proj, deck, L, s, 0, "F", dpi=50)
    s.blank_cards = True
    blank = render_sheet_image(proj, deck, L, s, 0, "F", dpi=50)
    assert (full.width(), full.height()) == (blank.width(), blank.height())
    assert full != blank                                   # artwork gone
    pl = L.sheets[0].placements[0]; px = 50 / 25.4
    c = blank.pixelColor(int((pl.x + pl.w / 2) * px), int((pl.y + pl.h / 2) * px))
    assert (c.red(), c.green(), c.blue()) == (255, 255, 255)   # card interior is blank paper
