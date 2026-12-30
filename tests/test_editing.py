import json, math, os
import numpy as np
import pytest
from PIL import Image
from PySide6.QtGui import QImage
from cps import editing as E
from cps.model import *
from cps.render import (ImageCache, RenderContext, render_to_image, qimage_to_np, fit_rect, image_dest, design_warnings)
from cps.project import Project
from .helpers import *


def rd(proj, d, dpi=100, card=None, role="print", bleed=0):
    ctx = RenderContext(proj, ImageCache(proj), card=card, role=role)
    img = render_to_image(d, ctx, dpi, bleed)
    return qimage_to_np(img), ctx


def blank(w=60, h=80, bg="#ffffff"):
    return Design(width=w, height=h, radius=0, background=bg)


def rect(x, y, w, h, color, **kw):
    return Layer.make("shape", x=x, y=y, w=w, h=h, props={"kind": "rect", "fill": color, "stroke_w": 0}, **kw)


def test_layer_matrix_and_hit_test():
    l = rect(10, 10, 20, 10, "#000", rotation=90)
    corners = E.layer_corners(l)
    xs = sorted(p[0] for p in corners); ys = sorted(p[1] for p in corners)
    assert abs(xs[0] - 15) < 1e-9 and abs(xs[-1] - 25) < 1e-9 and abs(ys[0] - 5) < 1e-9 and abs(ys[-1] - 25) < 1e-9
    assert E.hit_test([l], 20, 8) is l and E.hit_test([l], 12, 12) is None
    l.locked = True
    assert E.hit_test([l], 20, 8) is None


@pytest.mark.parametrize("fh,fv,rot", [(False, False, 30), (True, False, 25), (False, True, 40), (True, True, 10)])
def test_group_render_equals_ungroup_bake(proj, fh, fv, rot):
    d = blank(); a = rect(5, 5, 20, 10, "#ff0000", rotation=15); b = rect(30, 40, 15, 25, "#0000ff", flip_h=True, rotation=-20)
    d.layers = [a, b]
    g = E.group_layers(d, [a.id, b.id]); g.rotation = rot; g.flip_h = fh; g.flip_v = fv
    before, _ = rd(proj, d)
    E.ungroup(d, g.id)
    assert len(d.layers) == 2 and all(l.type != "group" for l in d.layers)
    after, _ = rd(proj, d)
    diff = np.abs(before.astype(int) - after.astype(int)).max()
    assert diff <= 40, diff                      # only anti-aliasing differences at the edges
    assert (np.abs(before.astype(int) - after.astype(int)).sum(axis=2) > 60).mean() < 0.002


def test_rotate_selection_and_group_children_follow(proj):
    d = blank(); a = rect(5, 5, 10, 10, "#ff0000"); b = rect(40, 60, 10, 10, "#00ff00")
    d.layers = [a, b]
    E.rotate_layers([a, b], 180)
    # point reflection about the union centre (27.5, 37.5): a centre (10,10)->(45,65)
    assert abs((a.x + 5) - 45) < 1e-9 and abs((a.y + 5) - 65) < 1e-9 and abs(a.rotation - 180) < 1e-9
    img, _ = rd(proj, d, 100); ppm = 100 / 25.4
    assert tuple(img[int(65 * ppm), int(45 * ppm)][:3]) == (255, 0, 0)
    # group rotation moves children with the group
    d2 = blank(); c1 = rect(5, 5, 10, 10, "#ff0000"); c2 = rect(40, 60, 10, 10, "#00ff00"); d2.layers = [c1, c2]
    g = E.group_layers(d2, [c1.id, c2.id]); E.rotate_layers([g], 90)
    i2, _ = rd(proj, d2)
    assert i2[:, :, :3].tolist() != rd(proj, blank())[0][:, :, :3].tolist()
    assert (i2[:, :, 0] == 255).sum() > 0


def test_z_order_and_reorder(proj):
    d = blank(); r = rect(0, 0, 60, 80, "#ff0000"); b = rect(0, 0, 60, 80, "#0000ff"); d.layers = [r, b]
    img, _ = rd(proj, d); assert tuple(img[50, 50][:3]) == (0, 0, 255)
    E.reorder(d, b.id, "back")
    img, _ = rd(proj, d); assert tuple(img[50, 50][:3]) == (255, 0, 0)
    E.reorder(d, b.id, "up"); assert d.layers[-1].id == b.id
    E.reorder(d, b.id, "down"); assert d.layers[0].id == b.id


def test_opacity_visibility_alpha_compositing(proj):
    d = blank(); d.layers = [rect(0, 0, 60, 80, "#ff0000", opacity=0.5)]
    img, _ = rd(proj, d); px = img[50, 50]
    assert abs(int(px[1]) - 128) <= 2 and px[0] == 255 and px[3] == 255
    d.layers[0].visible = False
    img, _ = rd(proj, d); assert tuple(img[50, 50][:3]) == (255, 255, 255)
    # transparent frame PNG over an opaque art layer keeps the art visible in the centre
    fr = Image.new("RGBA", (200, 280), (0, 0, 0, 0))
    from PIL import ImageDraw
    ImageDraw.Draw(fr).rectangle((0, 0, 199, 279), outline=(255, 0, 0, 255), width=20)
    fp = os.path.join(str(proj.workdir), "frame.png"); fr.save(fp)
    h = proj.add_asset_file(fp)
    d2 = blank(); d2.layers = [rect(0, 0, 60, 80, "#00ff00"), Layer.make("image", x=0, y=0, w=60, h=80, props={"asset": h, "fit": "stretch"})]
    img, _ = rd(proj, d2, 100)
    assert tuple(img[int(40 * 100 / 25.4), int(30 * 100 / 25.4)][:3]) == (0, 255, 0)          # centre = art
    assert tuple(img[5, 5][:3]) == (255, 0, 0)                                                  # frame border


def test_original_artwork_preserved_pixel_exact(proj, tmp_path):
    rng = np.random.default_rng(3)
    arr = (rng.random((140, 100, 3)) * 255).astype("uint8")
    fp = tmp_path / "art.png"; Image.fromarray(arr).save(fp)
    orig = fp.read_bytes()
    h = proj.add_asset_file(fp)
    dpi = 300; wmm, hmm = 100 / dpi * 25.4, 140 / dpi * 25.4
    d = Design(width=wmm, height=hmm, radius=0)
    d.layers = [Layer.make("image", x=0, y=0, w=wmm, h=hmm, props={"asset": h, "fit": "fit"})]
    img, _ = rd(proj, d, dpi)
    assert img.shape[:2] == (140, 100)
    assert np.abs(img[:, :, :3].astype(int) - arr.astype(int)).max() <= 1       # 1:1 mapping reproduces the source
    # asset bytes untouched after edits, save and load
    d.layers[0].props["crop"] = [0.1, 0.1, 0, 0]; d.layers[0].rotation = 10
    proj.data.designs[d.id] = d
    p = str(tmp_path / "p.cpsproj"); proj.save(p)
    q = Project.open(p)
    assert q.asset_path(h).read_bytes() == orig
    q.close()


def test_fit_modes_never_silently_stretch():
    # 2:1 image in a 1:1 box
    x, y, w, h = fit_rect(200, 100, 50, 50, "fit"); assert abs(w / h - 2) < 1e-9 and w == 50 and h == 25
    x, y, w, h = fit_rect(200, 100, 50, 50, "fill"); assert abs(w / h - 2) < 1e-9 and h == 50 and w == 100 and x == -25
    x, y, w, h = fit_rect(200, 100, 50, 50, "stretch"); assert (w, h) == (50, 50)
    x, y, w, h = fit_rect(200, 100, 50, 50, "fill", offset=(1.0, 0)); assert x == 0           # pan to one edge
    x, y, w, h = fit_rect(200, 100, 50, 50, "manual", zoom=2.0, offset=(0.1, 0)); assert w == 100 and abs(x - (-25 + 5)) < 1e-9


def test_low_dpi_warning(proj, tmp_path):
    fp = tmp_path / "small.png"; Image.new("RGB", (100, 140), (10, 10, 10)).save(fp)
    h = proj.add_asset_file(fp)
    d = Design(width=63.5, height=88.9); d.layers = [Layer.make("image", x=0, y=0, w=63.5, h=88.9, props={"asset": h})]
    w = design_warnings(d, proj)
    assert any(c == "low-dpi" for c, *_ in w)


def bbox_dark(img, thr=128):
    m = (img[:, :, :3].sum(axis=2) < thr * 3) & (img[:, :, 3] > 0)
    ys, xs = np.where(m)
    return (xs.min(), ys.min(), xs.max() + 1, ys.max() + 1) if len(xs) else None


def text_layer(**kw):
    props = {"text": "Hello", "size_pt": 18, "color": "#000000", "font": "Segoe UI"}
    props.update(kw.pop("props", {}))
    return Layer.make("text", **kw, props=props)


def test_text_placement_alignment_and_rotation(proj):
    ppm = 200 / 25.4
    def box(l):
        d = blank(100, 100); d.layers = [l]
        img, ctx = rd(proj, d, 200); return bbox_dark(img), ctx
    bb, ctx = box(text_layer(x=20, y=30, w=60, h=20, props={"align": "left"}))
    x0, y0, x1, y1 = [v / ppm for v in bb]
    assert 19.5 <= x0 <= 23 and 29.5 <= y0 and y1 <= 50.5 and x1 < 80
    bc, _ = box(text_layer(x=20, y=30, w=60, h=20, props={"align": "center"}))
    assert abs(((bc[0] + bc[2]) / 2) / ppm - 50) < 1.0
    br, _ = box(text_layer(x=20, y=30, w=60, h=20, props={"align": "right"}))
    assert abs(br[2] / ppm - 80) < 2.0
    bm, _ = box(text_layer(x=20, y=30, w=60, h=20, props={"valign": "middle", "align": "center"}))
    assert abs(((bm[1] + bm[3]) / 2) / ppm - 40) < 3.0
    # rotation by 90 degrees about the box centre swaps the ink bbox aspect
    b0, _ = box(text_layer(x=20, y=40, w=60, h=20, props={"align": "center", "valign": "middle", "text": "HELLO"}))
    b90, _ = box(text_layer(x=20, y=40, w=60, h=20, rotation=90, props={"align": "center", "valign": "middle", "text": "HELLO"}))
    w0, h0 = b0[2] - b0[0], b0[3] - b0[1]; w9, h9 = b90[2] - b90[0], b90[3] - b90[1]
    assert abs(w0 - h9) <= 3 and abs(h0 - w9) <= 3
    assert abs((b0[0] + b0[2]) / 2 - (b90[0] + b90[2]) / 2) <= 8 and abs((b0[1] + b0[3]) / 2 - (b90[1] + b90[3]) / 2) <= 8


def test_unicode_rendering_croatian_japanese_vertical(proj):
    def ink(l, w=80, h=100):
        d = blank(w, h); d.layers = [l]; img, ctx = rd(proj, d, 150); return (img[:, :, :3].sum(axis=2) < 384).sum(), bbox_dark(img), ctx
    n_hr, _, c1 = ink(text_layer(x=5, y=5, w=70, h=20, props={"text": "Čćžšđ ČĆŽŠĐ"}))
    n_jp, _, c2 = ink(text_layer(x=5, y=5, w=70, h=20, props={"text": "日本語のテキスト"}))
    assert n_hr > 100 and n_jp > 100
    assert not any(c == "glyph" for c, *_ in c1.warnings + c2.warnings)
    n_v, bb, c3 = ink(text_layer(x=30, y=5, w=20, h=80, props={"text": "司祭の部屋", "vertical": True, "align": "center", "size_pt": 20}))
    ppm = 150 / 25.4
    assert n_v > 100 and (bb[3] - bb[1]) > (bb[2] - bb[0]) * 2             # tall narrow column of upright glyphs


def test_text_effects_and_warnings(proj):
    d = blank(80, 60); l = text_layer(x=5, y=5, w=70, h=40, props={"text": "Out", "size_pt": 40, "bold": True, "color": "#ffffff", "outline_w": 0.6, "outline_color": "#ff0000",
                                                                      "shadow": True, "shadow_dx": 2.0, "shadow_dy": 2.0, "shadow_color": "#0000ff", "shadow_opacity": 1.0})
    d.layers = [l]; img, ctx = rd(proj, d, 150)
    rgb = img[:, :, :3].reshape(-1, 3)
    assert ((rgb[:, 0] > 200) & (rgb[:, 1] < 60) & (rgb[:, 2] < 60)).any()     # red outline present
    assert ((rgb[:, 2] > 200) & (rgb[:, 0] < 60) & (rgb[:, 1] < 60)).any()     # blue shadow present
    d.layers = [text_layer(x=5, y=5, w=20, h=5, props={"text": "This text is much too long for its box", "size_pt": 14})]
    _, ctx = rd(proj, d, 100); assert any(c == "overflow" for c, *_ in ctx.warnings)
    d.layers = [text_layer(x=5, y=5, w=70, h=20, props={"text": "tiny", "size_pt": 3})]
    _, ctx = rd(proj, d, 100); assert any(c == "small-text" for c, *_ in ctx.warnings)
    d.layers = [text_layer(x=5, y=5, w=70, h=20, props={"text": "x", "font": "NoSuchFontFamilyXYZ"})]
    _, ctx = rd(proj, d, 100); assert any(c == "missing-font" for c, *_ in ctx.warnings)


def test_curved_text_and_autofit(proj):
    d = blank(80, 60); d.layers = [text_layer(x=5, y=10, w=70, h=30, props={"text": "CURVED TEXT ARC", "curve": 40.0, "align": "center", "size_pt": 16})]
    img, _ = rd(proj, d, 150); bb = bbox_dark(img)
    ppm = 150 / 25.4
    assert (bb[3] - bb[1]) / ppm > 8       # arc makes ink taller than a single straight line of 16pt (~5.6 mm)
    d.layers = [text_layer(x=5, y=5, w=40, h=10, props={"text": "Long text that must shrink to fit", "size_pt": 30, "autofit": True})]
    img, ctx = rd(proj, d, 150)
    assert not any(c == "overflow" for c, *_ in ctx.warnings)


def test_metadata_binding(proj):
    deck = make_deck(proj, 1)
    c = deck.cards[0]; c.effect = "Draw 2 cards"
    d = proj.data.designs[c.front]
    d.layers.append(text_layer(x=5, y=30, w=50, h=20, props={"text": "static", "binding": "effect"}))
    img1, _ = rd(proj, d, 150, card=c)
    c.effect = "Draw 2 cards\nand discard 1 card"
    img2, _ = rd(proj, d, 150, card=c)
    assert not np.array_equal(img1, img2)
    img3, _ = rd(proj, d, 150, card=None)       # unbound render falls back to static text
    assert not np.array_equal(img1, img3)


def test_undo_redo_and_edits(proj):
    d = blank(); l = rect(5, 5, 10, 10, "#ff0000"); d.layers = [l]
    h = E.DesignHistory(d)
    l.x = 20; assert h.commit("move")
    E.add_layer(d, rect(0, 0, 5, 5, "#000")); h.commit("add")
    E.remove_layers(d, [l.id]); h.commit("delete")
    assert len(d.layers) == 1
    h.undo(); assert len(d.layers) == 2 and d.layers[0].x == 20
    h.undo(); assert len(d.layers) == 1 and d.layers[0].x == 20
    h.undo(); assert d.layers[0].x == 5
    assert not h.undo()
    h.redo(); h.redo(); h.redo(); assert len(d.layers) == 1 and not h.redo()
    assert not h.commit("noop")
    h.undo(); d.layers[0].x = 99; h.commit("branch"); assert not h.can_redo


def test_align_distribute_snap():
    a, b, c = rect(0, 0, 10, 10, "#000"), rect(30, 5, 10, 10, "#000"), rect(100, 0, 20, 10, "#000")
    E.align_layers([a, b, c], "top"); assert a.y == b.y == c.y == 0
    E.distribute_layers([a, b, c], "h")
    gaps = [b.x - (a.x + a.w), c.x - (b.x + b.w)]
    assert abs(gaps[0] - gaps[1]) < 1e-9
    E.align_layers([a], "hcenter", to=(0, 0, 100, 100)); assert abs(a.x + 5 - 50) < 1e-9
    dx, dy, hx, hy = E.snap_rect((29.0, 10.0, 39.0, 20.0), [0, 30, 63.5], [0, 44.45], 2.0)
    assert dx == 1.0 and dy == 0.0 and hx == 30 and hy is None
    d = Design(width=63.5, height=88.9); d.guides_v = [10.0]
    xs, ys = E.snap_targets(d)
    assert 10.0 in xs and 31.75 in xs and 44.45 in ys


def test_clipboard_between_cards_and_flip(proj):
    d1, d2 = blank(), blank()
    l = rect(5, 5, 10, 10, "#f00"); d1.layers = [l]
    txt = E.copy_layers(d1, [l.id]); got = E.paste_layers(d2, txt)
    assert len(got) == 1 and got[0].id != l.id and got[0].x == 7
    E.flip_layers([got[0]], True); assert got[0].flip_h


def test_template_workflow(proj, tmp_path):
    deck = make_deck(proj, 3)
    src = proj.data.designs[deck.cards[0].front]
    art = tmp_path / "a.png"; Image.new("RGB", (60, 80), (200, 30, 30)).save(art)
    art2 = tmp_path / "b.png"; Image.new("RGB", (60, 80), (30, 30, 200)).save(art2)
    ha, hb = proj.add_asset_file(art), proj.add_asset_file(art2)
    src.layers.insert(0, Layer.make("image", name="art", x=5, y=5, w=50, h=60, props={"asset": ha}))
    src.layers.append(text_layer(x=5, y=70, w=50, h=10, props={"text": "Title"}))
    t = E.make_template_from_design(proj, src, "Heraldic")
    assert E.main_artwork_layer(t.design).props["placeholder"]
    # new card from template with other artwork keeps layout
    nd = E.create_card_design_from_template(proj, t, "Fresh", hb)
    assert E.main_artwork_layer(nd).props["asset"] == hb
    assert [ (l.x, l.y, l.w, l.h) for l in nd.layers ] == [ (l.x, l.y, l.w, l.h) for l in src.layers ]
    # applying to an independently designed card requires explicit confirmation
    target = deck.cards[1]
    before = json.dumps(to_dict(proj.data.designs[target.front]), sort_keys=True)
    with pytest.raises(E.TemplateConflict):
        E.apply_template_to_card(proj, target, t)
    assert json.dumps(to_dict(proj.data.designs[target.front]), sort_keys=True) == before
    d = E.apply_template_to_card(proj, target, t, confirm_overwrite=True)
    assert target.front == d.id and any(l.type == "text" for l in d.layers)
    # replace artwork without losing layout
    E.replace_artwork(d, ha); assert E.main_artwork_layer(d).props["asset"] == ha and len(d.layers) == len(src.layers)
    # layers -> reusable asset, insert elsewhere
    tl = E.make_template_from_layers(proj, src, [src.layers[-1].id], "title style")
    got = E.insert_template_layers(proj.data.designs[deck.cards[2].front], tl); assert got[0].props["text"] == "Title"
    # export / import with assets
    path = str(tmp_path / "t.cpstpl"); E.export_template(proj, t, path)
    p2 = Project(); t2 = E.import_template(p2, path)
    assert E.main_artwork_layer(t2.design).props["asset"] in p2.data.assets
    # profiles export/import
    pp = str(tmp_path / "profiles.json"); E.export_profiles(proj, pp)
    p3 = Project(); p3.data.materials.clear(); assert E.import_profiles(p3, pp) > 0 and "m_navigator250" in p3.data.materials
    p2.close(); p3.close()


def test_mask_group_clips_children(proj):
    d = blank(); circle = Layer.make("shape", x=10, y=10, w=40, h=40, props={"kind": "ellipse", "fill": "#000", "stroke_w": 0})
    fill = rect(0, 0, 60, 80, "#ff0000")
    d.layers = [fill, circle]
    g = E.group_layers(d, [circle.id, fill.id]); g.children = [circle, fill]; g.mask_first_child = True
    img, _ = rd(proj, d, 100); ppm = 100 / 25.4
    assert tuple(img[int(30 * ppm), int(30 * ppm)][:3]) == (255, 0, 0)         # inside mask
    assert tuple(img[int(70 * ppm), int(5 * ppm)][:3]) == (255, 255, 255)      # outside mask: clipped


def test_save_load_designs_equal(proj, tmp_path):
    deck = make_deck(proj, 4, 2)
    proj.data.designs[deck.cards[0].front].layers.append(text_layer(props={"text": "Zdravo ž 日本"}))
    path = str(tmp_path / "s.cpsproj"); proj.save(path)
    q = Project.open(path)
    assert to_dict(q.data.designs) == to_dict(proj.data.designs)
    assert to_dict(q.data.decks) == to_dict(proj.data.decks)
    q.close()
