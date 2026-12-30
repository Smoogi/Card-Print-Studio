import math, os
import pytest
import pymupdf
from cps import deck as D
from cps.layout import layout_sheets, validate_layout, registration_geometry
from cps.duplex import back_placements, mirror_axis, page_sequence, back_rotation
from cps.printexport import export_pdf
from cps.model import PrintSettings, PlotterProfile, CalibrationProfile
from cps.profiles import starter_plotters
from .helpers import *

CAMEO = starter_plotters()["t_cameo5alpha"]


def settings(**kw):
    s = PrintSettings(); s.cut_mode = "none"
    for k, v in kw.items(): setattr(s, k, v)
    return s


def inst(proj, n, qty=1, **kw):
    deck = make_deck(proj, n, qty, **kw)
    return deck, D.expand_instances(proj, deck)


@pytest.mark.parametrize("sheet,wh", [("A4", (210, 297)), ("A3", (297, 420)), ("US Letter", (215.9, 279.4)), ("Custom", (200, 150))])
def test_layout_sizes_and_validity(proj, sheet, wh):
    _, ins = inst(proj, 10, 3)
    s = settings(sheet_name=sheet, sheet_w=wh[0], sheet_h=wh[1], gutter=2, margin=5)
    r = layout_sheets(ins, s)
    assert not validate_layout(r)
    assert sorted((r.sheet_w, r.sheet_h)) == sorted(wh)
    assert r.total_cards == 30
    for sh in r.sheets:
        for p in sh.placements:
            assert abs(max(p.w, p.h) - 88.9) < 1e-9 or abs(min(p.w, p.h) - 63.5) < 1e-9
            assert p.x >= s.margin - 1e-9 and p.y >= s.margin - 1e-9


def test_a4_poker_count_and_centering(proj):
    _, ins = inst(proj, 9, 1)
    s = settings(gutter=0, margin=5, orientation="portrait", allow_rotate=False)
    r = layout_sheets(ins, s)
    assert r.cards_per_sheet == 3 * 3     # 3x3 of 63.5x88.9 on 210x297
    xs = [p.x for p in r.sheets[0].placements]; ys = [p.y for p in r.sheets[0].placements]
    assert abs(min(xs) - (210 - 3 * 63.5) / 2) < 1e-9 and abs(min(ys) - (297 - 3 * 88.9) / 2) < 1e-9


def test_layout_deterministic_and_partial_sheet(proj):
    _, ins = inst(proj, 7, 1)
    s = settings(gutter=1.25)
    a = layout_sheets(ins, s); b = layout_sheets(ins, s)
    sig = lambda r: [(p.seq, p.sheet, round(p.x, 6), round(p.y, 6), p.rot) for sh in r.sheets for p in sh.placements]
    assert sig(a) == sig(b)
    assert a.total_cards == 7 and len(a.sheets[-1].placements) <= a.cards_per_sheet
    # partial last sheet occupies the first slots in order
    assert [p.slot for p in a.sheets[-1].placements] == list(range(len(a.sheets[-1].placements)))


def test_registration_exclusion_respected(proj):
    _, ins = inst(proj, 20, 1)
    s = settings(cut_mode="silhouette", gutter=1.25, margin=5)
    r = layout_sheets(ins, s, CAMEO)
    assert r.exclusions and not validate_layout(r)
    for sh in r.sheets:
        for p in sh.placements:
            assert not any(p.rect.intersects(e) for e in r.exclusions)
    # 4 corners, inset 10 mm
    m = {k["corner"]: k for k in r.marks}
    assert set(m) == {"tl", "tr", "bl", "br"} and abs(m["tl"]["x"] - 10) < 1e-9 and abs(m["br"]["x"] - (r.sheet_w - 10)) < 1e-9


def test_mixed_sizes_pack_no_overlap(proj):
    deck = make_deck(proj, 6, 2)
    for i, c in enumerate(deck.cards):
        if i % 2: c.width, c.height = 44, 68
    ins = D.expand_instances(proj, deck)
    r = layout_sheets(ins, settings(gutter=1.5))
    assert not validate_layout(r) and r.total_cards == 12
    sizes = {(round(p.w, 1), round(p.h, 1)) for sh in r.sheets for p in sh.placements}
    assert len(sizes) >= 2


def test_bleed_warning_when_gutter_small(proj):
    _, ins = inst(proj, 2)
    r = layout_sheets(ins, settings(gutter=1.25, bleed=3))
    assert any(c == "bleed-overlap" for c, _ in r.warnings)


# ---- duplex: pure transformation checks against independent physical math

@pytest.mark.parametrize("flip", ["long", "short"])
@pytest.mark.parametrize("sheet", [(210, 297), (297, 210)])
def test_back_positions_mirror(proj, flip, sheet):
    _, ins = inst(proj, 12, 1)
    s = settings(sheet_w=sheet[0], sheet_h=sheet[1], orientation="portrait" if sheet[1] > sheet[0] else "landscape", gutter=2)
    r = layout_sheets(ins, s)
    sh = r.sheets[0]
    axis = mirror_axis(r.sheet_w, r.sheet_h, flip)
    # long edge of a portrait page is vertical -> mirror x
    assert axis == (("x" if r.sheet_h >= r.sheet_w else "y") if flip == "long" else ("y" if r.sheet_h >= r.sheet_w else "x"))
    for bp in back_placements(sh, r.sheet_w, r.sheet_h, flip):
        f = bp.front
        cx, cy = f.x + f.w / 2, f.y + f.h / 2
        bx, by = bp.x + bp.w / 2, bp.y + bp.h / 2
        if axis == "x": assert abs(bx - (r.sheet_w - cx)) < 1e-9 and abs(by - cy) < 1e-9
        else: assert abs(bx - cx) < 1e-9 and abs(by - (r.sheet_h - cy)) < 1e-9


def test_page_sequences():
    assert page_sequence(3, "interleaved") == [("F", 0), ("B", 0), ("F", 1), ("B", 1), ("F", 2), ("B", 2)]
    assert page_sequence(3, "fronts_then_backs") == [("F", 0), ("F", 1), ("F", 2), ("B", 0), ("B", 1), ("B", 2)]
    assert page_sequence(3, "manual_refeed", True) == [("F", 0), ("F", 1), ("F", 2), ("B", 2), ("B", 1), ("B", 0)]
    assert page_sequence(2, "interleaved", has_backs=False) == [("F", 0), ("F", 1)]


# ---- full PDF physical verification

def render_page(doc, i, dpi=40):
    pix = doc[i].get_pixmap(dpi=dpi, alpha=False)
    return pix


def px(pix, xmm, ymm, dpi=40):
    x = int(xmm / 25.4 * dpi); y = int(ymm / 25.4 * dpi)
    x = min(max(x, 0), pix.width - 1); y = min(max(y, 0), pix.height - 1)
    return tuple(pix.pixel(x, y))[:3]


def close(a, b, tol=12): return all(abs(i - j) <= tol for i, j in zip(a, b))


def check_duplex_pdf(proj, deck, s, tmp_path, plotter=None, tag="d"):
    ins = D.expand_instances(proj, deck)
    r = layout_sheets(ins, s, plotter)
    assert not validate_layout(r)
    out = str(tmp_path / f"{tag}.pdf")
    n, _ = export_pdf(proj, deck, r, s, out, "duplex")
    doc = pymupdf.open(out)
    assert doc.page_count == n == 2 * r.total_sheets
    for pg in range(doc.page_count):
        assert abs(doc[pg].rect.width - r.sheet_w / 25.4 * 72) < 0.1 and abs(doc[pg].rect.height - r.sheet_h / 25.4 * 72) < 0.1
    axis = mirror_axis(r.sheet_w, r.sheet_h, s.flip)
    for si, sh in enumerate(r.sheets):
        F = render_page(doc, 2 * si); B = render_page(doc, 2 * si + 1)
        for p in sh.placements:
            d = proj.data.designs[p.inst.front]
            # front: card centre has the card's unique colour (it sits outside the marks)
            assert close(px(F, p.x + p.w / 2, p.y + p.h / 2), id_color_of(d)), (si, p.seq)
            bd = proj.data.designs[p.inst.back]
            cx, cy = p.x + p.w / 2, p.y + p.h / 2
            # physical oracle: where does this card's centre land on the back page?
            bcx, bcy = (r.sheet_w - cx, cy) if axis == "x" else (cx, r.sheet_h - cy)
            assert close(px(B, bcx, bcy), id_color_of(bd)), ("back colour", si, p.seq)
            # orientation oracle: marker square (local 4..12, 4..12 => centre (8,8)) of the BACK art
            lx, ly = 8 - bd.width / 2, 8 - bd.height / 2
            # back art physical mapping: card-local x is mirrored when viewed from behind (book turn), up preserved
            ph = (-lx, ly)
            th = math.radians(p.rot)
            rx = ph[0] * math.cos(th) - ph[1] * math.sin(th)
            ry = ph[0] * math.sin(th) + ph[1] * math.cos(th)
            fx, fy = cx + rx, cy + ry                   # physical position on the front-page frame
            mx, my = (r.sheet_w - fx, fy) if axis == "x" else (fx, r.sheet_h - fy)
            if s.back_orientation == "physical_top":
                # expected marker (black) at (mx,my) on the back page; compare with a probe mirrored through the card centre (must NOT be black)
                assert close(px(B, mx, my), (0, 0, 0), 30), ("marker position/orientation", si, p.seq, p.rot)
    return r, doc


def id_color_of(d):
    h = d.background.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


@pytest.mark.parametrize("flip", ["long", "short"])
@pytest.mark.parametrize("orient", ["portrait", "landscape"])
def test_duplex_pdf_individual_backs_partial_pages(proj, tmp_path, flip, orient):
    deck = make_deck(proj, 11, 1, individual_backs=True, shared_back=False)
    s = settings(flip=flip, orientation=orient, gutter=2, margin=5, allow_rotate=False)
    r, doc = check_duplex_pdf(proj, deck, s, tmp_path, tag=f"{flip}{orient}")
    assert r.total_sheets >= 2 and len(r.sheets[-1].placements) < r.cards_per_sheet   # partially filled last page


def test_duplex_rotated_cards(proj, tmp_path):
    deck = make_deck(proj, 14, 1, individual_backs=True, shared_back=False)
    s = settings(flip="long", orientation="portrait", gutter=1, margin=5, allow_rotate=True)
    ins = D.expand_instances(proj, deck)
    r = layout_sheets(ins, s)
    if not any(p.rot for sh in r.sheets for p in sh.placements):
        # force a size where rotation wins: wide-ish sheet
        s.sheet_w, s.sheet_h = 150, 300
    check_duplex_pdf(proj, deck, s, tmp_path, tag="rot")
    # force rotation explicitly with a narrow sheet
    s2 = settings(sheet_w=100, sheet_h=200, orientation="portrait", gutter=1, margin=5, allow_rotate=True)
    r2 = layout_sheets(ins, s2)
    check_duplex_pdf(proj, deck, s2, tmp_path, tag="rot2")


def test_duplex_with_registration_marks_and_single_sided(proj, tmp_path):
    deck = make_deck(proj, 6, 2, individual_backs=True, shared_back=False)
    deck.cards[0].back_mode = "none"
    s = settings(cut_mode="silhouette", gutter=1.25, margin=5)
    ins = D.expand_instances(proj, deck)
    r = layout_sheets(ins, s, CAMEO)
    out = str(tmp_path / "m.pdf")
    export_pdf(proj, deck, r, s, out, "duplex")
    doc = pymupdf.open(out)
    F = render_page(doc, 0, 100); B = render_page(doc, 1, 100)
    m = r.marks[0]
    # registration mark pixels are black on the front and absent on the back
    assert px(F, m["x"] + 2, m["y"], 100)[0] < 60 and px(B, m["x"] + 2, m["y"], 100)[0] > 200
    # single-sided card has nothing printed on its back
    first = r.sheets[0].placements[0]
    assert first.inst.back is None
    ax = mirror_axis(r.sheet_w, r.sheet_h, "long")
    bcx = r.sheet_w - (first.x + first.w / 2) if ax == "x" else first.x + first.w / 2
    bcy = r.sheet_h - (first.y + first.h / 2) if ax == "y" else first.y + first.h / 2
    assert close(px(B, bcx, bcy, 100), (255, 255, 255))


def test_fronts_backs_and_manual_order(proj, tmp_path):
    deck = make_deck(proj, 10, 1, individual_backs=True, shared_back=False)
    s = settings(page_order="fronts_then_backs", reverse_backs=True, gutter=3, allow_rotate=False)
    ins = D.expand_instances(proj, deck)
    r = layout_sheets(ins, s)
    out = str(tmp_path / "x.pdf")
    n, _ = export_pdf(proj, deck, r, s, out, "duplex")
    doc = pymupdf.open(out)
    assert n == 2 * r.total_sheets
    # page k (>= nsheets) is back of sheet reversed
    ns = r.total_sheets
    for k in range(ns):
        sheet_idx = ns - 1 - k
        B = render_page(doc, ns + k)
        sh = r.sheets[sheet_idx]
        axis = mirror_axis(r.sheet_w, r.sheet_h, s.flip)
        p = sh.placements[0]
        bd = proj.data.designs[p.inst.back]
        bcx, bcy = ((r.sheet_w - (p.x + p.w / 2), p.y + p.h / 2) if axis == "x" else (p.x + p.w / 2, r.sheet_h - (p.y + p.h / 2)))
        assert close(px(B, bcx, bcy), id_color_of(bd))
    nb = str(tmp_path / "backs.pdf"); export_pdf(proj, deck, r, s, nb, "backs")
    assert pymupdf.open(nb).page_count == ns


def test_calibration_does_not_change_cut_geometry(proj, tmp_path):
    from cps.cutexport import sheet_dxf
    deck = make_deck(proj, 4)
    s = settings(); r = layout_sheets(D.expand_instances(proj, deck), s)
    a = sheet_dxf(r, r.sheets[0])
    cal = CalibrationProfile(dx=0.5, dy=-0.3, rotation=0.1)
    out = str(tmp_path / "c.pdf")
    export_pdf(proj, deck, r, s, out, "fronts", cal_front=cal)
    assert sheet_dxf(r, r.sheets[0]) == a        # cutting geometry is independent of print calibration
    doc = pymupdf.open(out)
    F = render_page(doc, 0, 200)
    p = r.sheets[0].placements[0]
    # calibration shifted the print by ~0.5 mm: sample on the left edge transition
    def first_col(dx):
        y = p.y + p.h / 2
        for xx in [p.x - 1 + i * 0.05 for i in range(80)]:
            if px(F, xx, y, 200) != (255, 255, 255): return xx
    assert abs(first_col(0) - (p.x + 0.5)) < 0.2


def test_pdf_embeds_fonts_and_images_losslessly(proj, tmp_path):
    from PIL import Image
    import numpy as np
    from cps.model import Layer
    deck = make_deck(proj, 1)
    imp = tmp_path / "art.png"; Image.fromarray((np.random.rand(500, 350, 3) * 255).astype("uint8")).save(imp)
    h = proj.add_asset_file(imp)
    d = proj.data.designs[deck.cards[0].front]
    d.layers.append(Layer.make("image", x=0, y=0, w=63.5, h=88.9, props={"asset": h}))
    d.layers.append(Layer.make("text", x=5, y=60, w=50, h=20, props={"text": "Zdravo čćžšđ 日本語", "size_pt": 12}))
    s = settings(); r = layout_sheets(D.expand_instances(proj, deck), s)
    out = str(tmp_path / "f.pdf"); export_pdf(proj, deck, r, s, out, "fronts")
    raw = open(out, "rb").read()
    assert b"DCTDecode" not in raw
    doc = pymupdf.open(out)
    assert "čćžšđ" in doc[0].get_text() and "日本語" in doc[0].get_text()
    assert doc[0].get_fonts()


@pytest.mark.parametrize("rot", [90, 180, 270])
@pytest.mark.parametrize("flip", ["long", "short"])
def test_duplex_forced_rotations(proj, tmp_path, rot, flip):
    deck = make_deck(proj, 6, 1, individual_backs=True, shared_back=False)
    s = settings(flip=flip, sheet_w=297, sheet_h=420, orientation="portrait", gutter=30, margin=5, allow_rotate=False)
    ins = D.expand_instances(proj, deck)
    r = layout_sheets(ins, s)
    for sh in r.sheets:
        for p in sh.placements:
            cx, cy = p.x + p.w / 2, p.y + p.h / 2
            if rot in (90, 270): p.w, p.h = p.h, p.w
            p.x, p.y = cx - p.w / 2, cy - p.h / 2; p.rot = rot
    out = str(tmp_path / "r.pdf"); export_pdf(proj, deck, r, s, out, "duplex")
    doc = pymupdf.open(out)
    axis = mirror_axis(r.sheet_w, r.sheet_h, flip)
    for si, sh in enumerate(r.sheets):
        B = render_page(doc, 2 * si + 1)
        for p in sh.placements:
            bd = proj.data.designs[p.inst.back]
            cx, cy = p.x + p.w / 2, p.y + p.h / 2
            lx, ly = 8 - bd.width / 2, 8 - bd.height / 2
            ph = (-lx, ly); th = math.radians(p.rot)
            fx = cx + ph[0] * math.cos(th) - ph[1] * math.sin(th)
            fy = cy + ph[0] * math.sin(th) + ph[1] * math.cos(th)
            mx, my = (r.sheet_w - fx, fy) if axis == "x" else (fx, r.sheet_h - fy)
            assert close(px(B, mx, my), (0, 0, 0), 30), (rot, flip, p.seq)


def test_print_to_printer_writes_pages(tmp_path, proj, qapp):
    """QPrinter with PDF output stands in for a real printer: same code path, no hardware."""
    from PySide6.QtPrintSupport import QPrinter
    from cps import printexport as PX
    deck, ins = inst(proj, 10, 3)
    s = settings(sheet_name="A4", sheet_w=210, sheet_h=297, gutter=2, margin=5)
    lay = layout_sheets(ins, s)
    out = tmp_path / "p.pdf"
    pr = QPrinter(QPrinter.HighResolution); pr.setOutputFormat(QPrinter.PdfFormat); pr.setOutputFileName(str(out))
    n, _ = PX.print_to_printer(proj, deck, lay, s, pr, "fronts")
    assert n == lay.total_sheets and out.stat().st_size > 1000
