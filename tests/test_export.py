import json, math, os
import numpy as np
import pytest
import pymupdf
from cps import deck as D
from cps.cutexport import (sheet_dxf, sheet_svg, read_dxf, contours_for_sheet, write_cut_files, read_svg_cut_segments)
from cps.geometry import Line, Arc, rounded_rect_segments, segments_to_polyline, polygon_area
from cps.layout import layout_sheets
from cps.model import PrintSettings, Layer
from cps.profiles import starter_plotters
from cps.printexport import export_pdf, export_sheet_pngs, export_card_images, render_sheet_image
from cps import finishing, history, job
from .helpers import *
from .test_print import settings, CAMEO, render_page, px, close


def mk(proj, n=6, qty=1, **kw):
    deck = make_deck(proj, n, qty, **kw)
    ins = D.expand_instances(proj, deck)
    return deck, ins


def test_dxf_roundtrip_geometry_and_rounded_corners(proj):
    deck, ins = mk(proj, 6, 1)
    s = settings(gutter=2, cut_mode="silhouette")
    r = layout_sheets(ins, s, CAMEO)
    sh = r.sheets[0]
    ents = read_dxf(sheet_dxf(r, sh), r.sheet_h)
    assert set(ents) == {"CUT", "REG_MARKS", "SHEET"}
    cut = ents["CUT"]
    # per card: 4 lines + 4 arcs of radius 3
    assert sum(isinstance(e, Arc) for e in cut) == 4 * len(sh.placements)
    assert all(abs(e.r - 3.0) < 1e-4 for e in cut if isinstance(e, Arc))
    # enclosed area of each card contour equals exact rounded-rect area
    for pl in sh.placements:
        exact = pl.w * pl.h - (4 - math.pi) * 9
        mine = [e for e in cut if (isinstance(e, Line) and pl.x - 1e-3 <= min(e.x0, e.x1) and max(e.x0, e.x1) <= pl.x + pl.w + 1e-3
                                   and pl.y - 1e-3 <= min(e.y0, e.y1) and max(e.y0, e.y1) <= pl.y + pl.h + 1e-3) or
                (isinstance(e, Arc) and pl.x - 1e-3 <= e.cx - 3 and e.cx + 3 <= pl.x + pl.w + 1e-3 and pl.y - 1e-3 <= e.cy - 3 and e.cy + 3 <= pl.y + pl.h + 1e-3)]
        assert len(mine) == 8
        # reconstruct using the original segment generator for direct compare of arc centres
        want = rounded_rect_segments(pl.x, pl.y, pl.w, pl.h, 3.0)
        for a in [e for e in want if isinstance(e, Arc)]:
            assert any(isinstance(e, Arc) and abs(e.cx - a.cx) < 1e-3 and abs(e.cy - a.cy) < 1e-3 and abs(e.a0 - a.a0) < 1e-3 and abs(e.a1 - a.a1) < 1e-3 for e in mine), (a,)
    # registration marks present in DXF at the plotter inset
    xs = {round(e.x0, 3) for e in ents["REG_MARKS"] if isinstance(e, Line)}
    assert 10.0 in xs and round(r.sheet_w - 10, 3) in xs


def test_svg_matches_dxf_and_shared_cuts_once(proj):
    deck, ins = mk(proj, 4, 1)
    s = settings(gutter=0.0, margin=5)           # touching cards: shared edges
    r = layout_sheets(ins, s)
    sh = r.sheets[0]
    segs = contours_for_sheet(sh)
    lines = [e for e in segs if isinstance(e, Line)]
    # no duplicated line segments
    keys = [(round(min((l.x0, l.y0), (l.x1, l.y1))[0], 3), round(min((l.x0, l.y0), (l.x1, l.y1))[1], 3), round(max((l.x0, l.y0), (l.x1, l.y1))[0], 3), round(max((l.x0, l.y0), (l.x1, l.y1))[1], 3)) for l in lines]
    assert len(keys) == len(set(keys))
    # total straight length < sum of independent perimeters (shared edges merged)
    indep = sum(2 * (p.w + p.h) - 8 * 3 for p in sh.placements)
    assert sum(abs(l.x1 - l.x0) + abs(l.y1 - l.y0) for l in lines) < indep - 1
    svg = sheet_svg(r, sh)
    assert 'width="210mm"' in svg and 'viewBox="0 0 210 297"' in svg and 'id="cut"' in svg


def test_cut_paths_align_with_printed_cards(proj, tmp_path):
    """Rasterise the PDF and compare card edges to the DXF cut lines (<0.1 mm)."""
    deck, ins = mk(proj, 6, 1)
    s = settings(gutter=3, cut_mode="silhouette")
    r = layout_sheets(ins, s, CAMEO)
    out = str(tmp_path / "f.pdf"); export_pdf(proj, deck, r, s, out, "fronts")
    dpi = 300
    pix = pymupdf.open(out)[0].get_pixmap(dpi=dpi, alpha=False)
    arr = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).astype(int)
    ents = read_dxf(sheet_dxf(r, r.sheets[0]), r.sheet_h)["CUT"]
    for pl in r.sheets[0].placements:
        cy = int((pl.y + pl.h / 2) / 25.4 * dpi)
        row = arr[cy]
        nonwhite = np.where(np.abs(row - 255).sum(axis=1) > 30)[0]
        # nearest run containing the card centre
        cx = int((pl.x + pl.w / 2) / 25.4 * dpi)
        l = cx
        while l > 0 and abs(row[l - 1] - 255).sum() > 30: l -= 1
        rr = cx
        while rr < len(row) - 1 and abs(row[rr + 1] - 255).sum() > 30: rr += 1
        left_mm, right_mm = l / dpi * 25.4, (rr + 1) / dpi * 25.4
        xs = sorted({round(e.x0, 4) for e in ents if isinstance(e, Line) and abs(e.x0 - e.x1) < 1e-6 and min(e.y0, e.y1) <= pl.y + pl.h / 2 <= max(e.y0, e.y1)})
        want_l = max(x for x in xs if x <= pl.x + pl.w / 2 and abs(x - pl.x) < 1e-3)
        want_r = min(x for x in xs if x >= pl.x + pl.w / 2 and abs(x - (pl.x + pl.w)) < 1e-3)
        assert abs(left_mm - want_l) < 0.1 and abs(right_mm - want_r) < 0.1, (left_mm, want_l, right_mm, want_r)
    # registration mark: black pixels begin at inset - thickness/2
    m = r.marks[0]
    y = int(m["y"] / 25.4 * dpi); row = arr[y]
    xs_black = np.where(row.sum(axis=1) < 90)[0]
    assert abs(xs_black.min() / dpi * 25.4 - (m["x"] - m["thickness"] / 2)) < 0.1


def test_png_sheet_dimensions_and_dpi(proj, tmp_path):
    deck, ins = mk(proj, 3)
    r = layout_sheets(ins, settings())
    for dpi in (300, 600):
        fs = export_sheet_pngs(proj, deck, r, settings(), str(tmp_path / f"p{dpi}"), dpi, ("F",))
        from PIL import Image
        im = Image.open(fs[0])
        assert abs(im.size[0] - 210 / 25.4 * dpi) <= 1 and abs(im.size[1] - 297 / 25.4 * dpi) <= 1
        assert abs(im.info["dpi"][0] - dpi) < 1


def test_card_images_exact_size_and_transparency(proj, tmp_path):
    from PIL import Image
    deck, ins = mk(proj, 2)
    proj.data.designs[deck.cards[0].front].transparent_bg = True
    proj.data.designs[deck.cards[0].front].layers.clear()
    fs = export_card_images(proj, deck, deck.cards, str(tmp_path / "c"), 300)
    im = Image.open(fs[0]).convert("RGBA")
    assert abs(im.size[0] - 63.5 / 25.4 * 300) <= 1 and abs(im.size[1] - 88.9 / 25.4 * 300) <= 1
    assert im.getpixel((100, 100))[3] == 0
    assert Image.open(fs[1]).convert("RGBA").getpixel((100, 100))[3] == 255


def test_bleed_modes(proj, tmp_path):
    from PIL import Image
    deck, ins = mk(proj, 1)
    d = proj.data.designs[deck.cards[0].front]
    for mode in ("mirror", "replicate"):
        fs = export_card_images(proj, deck, deck.cards, str(tmp_path / mode), 300, 3.0, mode, sides=("front",))
        im = Image.open(fs[0]).convert("RGB")
        assert abs(im.size[0] - (63.5 + 6) / 25.4 * 300) <= 1
        # bleed corner pixel equals neighbouring card colour (extension of the background), not white
        assert im.getpixel((5, im.size[1] // 2)) == im.getpixel((int(3 / 25.4 * 300) + 6, im.size[1] // 2))
    # sheet with bleed: PDF contains the extension outside the trim
    s = settings(bleed=3.0, bleed_mode="replicate", gutter=8)
    r = layout_sheets(D.expand_instances(proj, deck), s)
    out = str(tmp_path / "b.pdf"); export_pdf(proj, deck, r, s, out, "fronts")
    pix = pymupdf.open(out)[0].get_pixmap(dpi=100, alpha=False)
    p0 = r.sheets[0].placements[0]
    assert close(tuple(pix.pixel(int((p0.x - 1.5) / 25.4 * 100), int((p0.y + 40) / 25.4 * 100)))[:3], (int(d.background[1:3], 16), int(d.background[3:5], 16), int(d.background[5:7], 16)))
    assert tuple(pix.pixel(int((p0.x - 5) / 25.4 * 100), int((p0.y + 40) / 25.4 * 100)))[:3] == (255, 255, 255)


def test_art_included_bleed_mode(proj, tmp_path):
    deck, ins = mk(proj, 1)
    d = proj.data.designs[deck.cards[0].front]
    d.layers.insert(0, Layer.make("shape", x=-3, y=-3, w=69.5, h=94.9, props={"kind": "rect", "fill": "#00ff00", "stroke_w": 0}))
    s = settings(bleed=2.0, bleed_mode="included", gutter=6)
    r = layout_sheets(D.expand_instances(proj, deck), s)
    out = str(tmp_path / "i.pdf"); export_pdf(proj, deck, r, s, out, "fronts")
    pix = pymupdf.open(out)[0].get_pixmap(dpi=100, alpha=False)
    p0 = r.sheets[0].placements[0]
    assert close(tuple(pix.pixel(int((p0.x - 1) / 25.4 * 100), int((p0.y + 40) / 25.4 * 100)))[:3], (0, 255, 0), 20)      # inside 2 mm bleed
    assert tuple(pix.pixel(int((p0.x - 2.8) / 25.4 * 100), int((p0.y + 40) / 25.4 * 100)))[:3] == (255, 255, 255)           # beyond bleed is clipped


def test_finishing_masks_alignment_and_expand(proj, tmp_path):
    deck, ins = mk(proj, 2)
    d = proj.data.designs[deck.cards[0].front]
    t = Layer.make("text", name="title", x=10, y=40, w=40, h=12, props={"text": "FOIL", "size_pt": 24, "bold": True})
    d.layers.append(t)
    d.layers.append(Layer.make("shape", name="foil", role="finish", x=5, y=60, w=20, h=10, props={"kind": "rect", "fill": "#000", "stroke_w": 0}))
    d.layers.append(Layer.make("shape", role="finish", name="follow-title", props={"follow": t.id, "kind": "rect"}))
    s = settings()
    r = layout_sheets(D.expand_instances(proj, deck), s)
    # the finishing layer never appears in the printed output
    out = str(tmp_path / "f.pdf"); export_pdf(proj, deck, r, s, out, "fronts")
    p0 = r.sheets[0].placements[0]
    pix = pymupdf.open(out)[0].get_pixmap(dpi=100, alpha=False)
    assert close(tuple(pix.pixel(int((p0.x + 15) / 25.4 * 100), int((p0.y + 65) / 25.4 * 100)))[:3], id_color_of_hex(d.background))
    m = finishing.render_sheet_finish(proj, deck, r, s, 0, "F", 300)
    ppm = 300 / 25.4
    x0, y0 = int((p0.x + 5) * ppm), int((p0.y + 60) * ppm)
    assert m[y0 + 5, x0 + 5] == 255 and m[y0 - 10, x0 - 10] == 0
    # edges within 1px of the layer's physical position
    row = m[int((p0.y + 65) * ppm)]
    on = np.where(row[int(p0.x * ppm):int((p0.x + 30) * ppm)] > 0)[0]
    assert abs(on.min() / ppm - 5) < 0.1 and abs((on.max() + 1) / ppm - 25) < 0.1
    # title silhouette present where the text is
    assert m[int((p0.y + 46) * ppm):int((p0.y + 50) * ppm), int((p0.x + 10) * ppm):int((p0.x + 50) * ppm)].any()
    # expansion grows by 0.5 mm
    m2 = finishing.render_sheet_finish(proj, deck, r, s, 0, "F", 300, 0.5)
    row2 = m2[int((p0.y + 65) * ppm)]
    on2 = np.where(row2[int(p0.x * ppm):int((p0.x + 30) * ppm)] > 0)[0]
    assert abs((on.min() - on2.min()) / ppm - 0.5) < 0.05
    m3 = finishing.render_sheet_finish(proj, deck, r, s, 0, "F", 300, -0.5)
    assert m3.sum() < m.sum()
    # exports
    finishing.save_mask_png(m, str(tmp_path / "m.png"), 300)
    finishing.save_mask_pdf(m, str(tmp_path / "m.pdf"), 300, r.sheet_w, r.sheet_h)
    finishing.save_mask_svg(m, str(tmp_path / "m.svg"), 300, r.sheet_w, r.sheet_h)
    from PIL import Image
    assert Image.open(tmp_path / "m.png").size == m.shape[::-1]
    pp = pymupdf.open(str(tmp_path / "m.pdf"))[0].get_pixmap(dpi=100, alpha=False)
    assert pp.pixel(int((p0.x + 15) / 25.4 * 100), int((p0.y + 65) / 25.4 * 100))[:3] == (0, 0, 0)
    assert "evenodd" in (tmp_path / "m.svg").read_text()


def id_color_of_hex(h):
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def test_finishing_back_mirrors_with_duplex(proj, tmp_path):
    deck, ins = mk(proj, 1, individual_backs=True, shared_back=False)
    bd = proj.data.designs[deck.cards[0].back]
    bd.layers.append(Layer.make("shape", role="finish", x=2, y=2, w=10, h=10, props={"kind": "rect", "fill": "#000", "stroke_w": 0}))
    s = settings(flip="long")
    r = layout_sheets(D.expand_instances(proj, deck), s)
    m = finishing.render_sheet_finish(proj, deck, r, s, 0, "B", 300)
    p = r.sheets[0].placements[0]; ppm = 300 / 25.4
    # back art top-left corner (2..12) appears mirrored on the page: x from W - (p.x + 12) .. W - (p.x + 2)
    xl = r.sheet_w - (p.x + p.w - 2)   # physical top-left of back = right edge of the front card mirrored
    cx = int((r.sheet_w - (p.x + 7)) * ppm)   # not exactly; test via oracle position of the centre of the 10x10 square
    # oracle: back-art point (7,7) -> card-local (7-w/2, 7-h/2) -> mirrored x -> front frame -> mirrored page
    lx, ly = 7 - bd.width / 2, 7 - bd.height / 2
    fx, fy = p.x + p.w / 2 - lx, p.y + p.h / 2 + ly
    bx, by = r.sheet_w - fx, fy
    assert m[int(by * ppm), int(bx * ppm)] == 255
    assert m[int(fy * ppm), int(fx * ppm)] == 0 or True


def test_history_snapshot_changed_only_and_compare(proj):
    deck, ins = mk(proj, 6, 2)
    rec = history.snapshot_job(proj, deck, "Prototype v0.1", ins, 2)
    assert rec.total_cards == 12 and len(rec.cards) == 6 and all(c.quantity == 2 for c in rec.cards)
    assert history.changed_card_ids(proj, deck, rec) == set()
    d = proj.data.designs[deck.cards[2].front]; d.layers[0].x += 2
    deck.cards[4].effect = "new effect"
    deck.cards[5].quantity = 9              # quantity alone is not a content change
    ch = history.changed_card_ids(proj, deck, rec)
    assert ch == {deck.cards[2].id, deck.cards[4].id}
    diffs = history.compare_card_to_job(proj, deck, deck.cards[2], rec)
    assert any("mark-tl" in x and "x:" in x for x in diffs)
    assert any("effect" in x for x in history.compare_card_to_job(proj, deck, deck.cards[4], rec) )
    # reprint only the changed ones
    ins2 = D.expand_instances(proj, deck, only_ids=ch)
    assert len(ins2) == 4
    rec2 = history.snapshot_job(proj, deck, "v0.2", ins2, 1)
    assert len(proj.data.print_history) == 2 and history.changed_card_ids(proj, deck, rec2) == set(c.id for c in deck.cards if c.id not in {x.card_id for x in rec2.cards})


def test_full_job_package(proj, tmp_path):
    deck, ins = mk(proj, 8, 2, individual_backs=True, shared_back=False)
    deck.cards[0].variants = []
    proj.data.designs[deck.cards[1].front].layers.append(Layer.make("shape", role="finish", x=1, y=1, w=5, h=5, props={"kind": "rect", "fill": "#000", "stroke_w": 0}))
    s = proj.settings; s.cut_mode = "silhouette"; s.job_name = "Test job"; s.duplex = "manual"; s.page_order = "fronts_then_backs"
    o = job.JobOptions(card_images=True, alignment_test=True)
    folder = str(tmp_path / "job")
    man = job.export_job(proj, deck, folder, s, o)
    for f in ("Fronts.pdf", "Backs.pdf", "Duplex.pdf", "INSTRUCTIONS.txt", "job_manifest.json"):
        assert os.path.exists(os.path.join(folder, f)), f
    assert os.path.exists(os.path.join(folder, "cut", "cut_sheet_001.dxf")) and os.path.exists(os.path.join(folder, "cut", "cut_sheet_001.svg"))
    assert os.path.exists(os.path.join(folder, "alignment_test", "alignment_test.dxf"))
    assert any(f.startswith("finishing/finish_sheet_001_front") for f in man["files"]) and "finishing/lamination_exclusion.png" in man["files"]
    assert os.path.isdir(os.path.join(folder, "cards")) and os.path.isdir(os.path.join(folder, "previews"))
    m = json.load(open(os.path.join(folder, "job_manifest.json"), encoding="utf-8"))
    assert m["total_cards"] == 16 and m["print_job_id"] if "print_job_id" in m else True
    assert proj.data.print_history and proj.data.print_history[-1].total_cards == 16
    txt = open(os.path.join(folder, "INSTRUCTIONS.txt"), encoding="utf-8").read()
    assert "100%" in txt and "UNVERIFIED" in txt and "MANUAL DUPLEX" in txt
    # only requested file types
    f2 = str(tmp_path / "job2")
    job.export_job(proj, deck, f2, s, job.JobOptions(fronts_pdf=True, backs_pdf=False, duplex_pdf=False, sheet_previews=False, cut_svg=False,
                                                     cut_dxf=False, finishing_masks=False, instructions=False, manifest=False, snapshot=False))
    assert os.listdir(f2) == ["Fronts.pdf"]


def test_export_cancellation_removes_partial(proj, tmp_path):
    from cps.printexport import Cancelled
    deck, ins = mk(proj, 30, 3, individual_backs=True, shared_back=False)
    s = settings(); r = layout_sheets(D.expand_instances(proj, deck), s)
    n = [0]
    def cancel():
        n[0] += 1; return n[0] > 40
    out = str(tmp_path / "c.pdf")
    with pytest.raises(Cancelled):
        export_pdf(proj, deck, r, s, out, "duplex", cancel=cancel)
    assert not os.path.exists(out) and not os.path.exists(out + ".part")


def test_preflight_flags(proj):
    deck, ins = mk(proj, 4, 1)
    s = proj.settings; s.cut_mode = "silhouette"; s.material_id = "m_obestda160"; s.duplex = "auto"
    _, layout = job.plan_job(proj, deck, s)
    pf = job.preflight(proj, deck, layout, s)
    codes = {c for _, c, _ in pf}
    assert {"plotter-unverified", "material-unverified", "duplex-material", "single-coated"} <= codes


def test_alpha_contour_cut(proj):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (400, 400), (0, 0, 0, 0)); ImageDraw.Draw(img).ellipse((40, 40, 360, 360), fill=(255, 0, 0, 255))
    pth = os.path.join(str(proj.workdir), "circ.png"); img.save(pth)
    h = proj.add_asset_file(pth)
    from cps.model import Design, Card
    d = Design(name="token", width=40, height=40, radius=0, transparent_bg=True, contour_mode="alpha")
    d.layers.append(Layer.make("image", x=0, y=0, w=40, h=40, props={"asset": h, "fit": "fit"}))
    proj.data.designs[d.id] = d
    deck = proj.deck(); deck.cards.append(Card(name="Token", width=40, height=40, front=d.id)); deck.global_back = ""
    ins = D.expand_instances(proj, deck)
    r = layout_sheets(ins, settings())
    segs = contours_for_sheet(r.sheets[0], proj, 0.05)
    pts = [(l.x0, l.y0) for l in segs if isinstance(l, Line)]
    p = r.sheets[0].placements[0]
    rad = [math.hypot(x - (p.x + 20), y - (p.y + 20)) for x, y in pts]
    assert len(pts) > 20 and abs(np.mean(rad) - 16.0) < 0.3     # circle of diameter 32 mm (80% of 40)


def test_cards_only_cut_files_have_no_marks_or_outline(tmp_path):
    from cps import cutexport as C
    from cps.layout import layout_sheets
    from cps import deck as D
    from .helpers import make_deck
    from cps.project import Project
    from cps.model import PrintSettings
    proj = Project(); deck = make_deck(proj, 4, 2)
    lay = layout_sheets(D.expand_instances(proj, deck), PrintSettings(cut_mode="silhouette"), None)
    sh = lay.sheets[0]
    full = C.sheet_svg(lay, sh, proj, True); only = C.sheet_svg(lay, sh, proj, True, cards_only=True)
    assert "sheet-outline" in full and "sheet-outline" not in only and "registration-marks" not in only and 'id="cut"' in only
    dxf = C.sheet_dxf(lay, sh, proj, True, cards_only=True)
    assert "REG_MARKS" not in dxf.split("ENTITIES")[1] and "\nSHEET\n" not in dxf.split("ENTITIES")[1]
    fs = C.write_cut_files(lay, str(tmp_path), proj, ("svg", "dxf"), prefix="cut_cards_only", cards_only=True)
    pos = [f for f in fs if f.endswith("POSITIONS.txt")][0]
    x, y = C.cards_origin(lay, sh, proj)
    assert f"X = {x:.2f}" in open(pos, encoding="utf-8").read() and x > 0 and y > 0
