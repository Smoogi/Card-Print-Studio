import math, os, zipfile, json
import pytest
from cps.geometry import Affine, Rect, rounded_rect_segments, segments_to_polyline, polygon_area, Line, Arc, dedupe_segments, merge_collinear
from cps.model import *
from cps.project import Project, ProjectError
from cps.units import effective_dpi
from cps import deck as D
from .helpers import *


def test_affine_roundtrip():
    a = Affine.rotate(33, 10, 20) @ Affine.translate(5, -3) @ Affine.scale(1.2, 0.9)
    x, y = a.apply(3.3, 4.4)
    bx, by = a.inverse().apply(x, y)
    assert abs(bx - 3.3) < 1e-9 and abs(by - 4.4) < 1e-9


def test_rotate_90_clockwise_on_screen():
    x, y = Affine.rotate(90).apply(1, 0)
    assert abs(x) < 1e-9 and abs(y - 1) < 1e-9   # +x goes to +y (down) = clockwise


def test_rounded_rect_area_exact():
    w, h, r = 63.5, 88.9, 3.0
    pts = segments_to_polyline(rounded_rect_segments(0, 0, w, h, r), 0.5)
    exact = w * h - (4 - math.pi) * r * r
    assert abs(polygon_area(pts) - exact) < 0.05


def test_dedupe_and_merge_shared_edges():
    a = rounded_rect_segments(0, 0, 10, 10, 0) + rounded_rect_segments(10, 0, 10, 10, 0)
    lines = merge_collinear(dedupe_segments(a))
    # shared vertical edge appears once; top/bottom merge into 20 mm lines
    total = sum(abs(l.x1 - l.x0) + abs(l.y1 - l.y0) for l in lines)
    assert abs(total - (20 + 20 + 10 + 10 + 10)) < 1e-6


def test_effective_dpi():
    assert abs(effective_dpi(750, 63.5) - 300) < 0.5


def test_model_roundtrip_and_clone():
    p = ProjectData()
    d = Design(name="x"); l = Layer.make("text", props={"text": "Ž日本"}); d.layers.append(l)
    p.designs[d.id] = d
    q = from_dict(ProjectData, json.loads(json.dumps(to_dict(p))))
    assert q.designs[d.id].layers[0].props["text"] == "Ž日本"
    c = clone(d); c.layers[0].props["text"] = "z"
    assert d.layers[0].props["text"] == "Ž日本"


def test_project_save_load_dedupe_and_atomic(proj, tmp_path):
    from PIL import Image
    im = tmp_path / "a.png"; Image.new("RGB", (30, 40), (255, 0, 0)).save(im)
    im2 = tmp_path / "b.png"; im2.write_bytes(im.read_bytes())    # identical bytes, other name
    h1 = proj.add_asset_file(im); h2 = proj.add_asset_file(im2)
    assert h1 == h2 and len(proj.data.assets) == 1
    make_deck(proj, 3, qty=2)
    path = str(tmp_path / "p.cpsproj")
    proj.save(path); proj.save(path)
    assert os.path.exists(path + ".bak")
    q = Project.open(path)
    assert len(q.deck().cards) == 3 and h1 in q.data.assets and q.asset_path(h1).exists()
    # independent of original files
    os.remove(im); os.remove(im2)
    assert q.asset_path(h1).exists()
    q.close()


def test_project_future_version_refused(proj, tmp_path):
    path = str(tmp_path / "f.cpsproj")
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps({"format_version": 999}))
    with pytest.raises(ProjectError):
        Project.open(path)


def test_migration_keeps_original(proj, tmp_path, monkeypatch):
    import cps.project as P
    path = str(tmp_path / "m.cpsproj"); proj.save(path)
    orig = open(path, "rb").read()
    with zipfile.ZipFile(path) as z:
        raw = json.loads(z.read("project.json"))
    raw["format_version"] = 0
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("project.json", json.dumps(raw))
    monkeypatch.setitem(P.MIGRATIONS, 0, lambda r: r)
    q = Project.open(path)
    assert q.migrated_from == 0
    before = open(path, "rb").read()
    q.save()
    assert os.path.exists(path + ".v0.bak") and open(path + ".v0.bak", "rb").read() == before
    q.close()


def test_duplicate_project_independent(proj, tmp_path):
    make_deck(proj, 2)
    d = proj.duplicate()
    d.deck().cards[0].name = "changed"
    assert proj.deck().cards[0].name != "changed" and d.data.id != proj.data.id
    d.close()


def test_quantities_variants_and_backs(proj):
    deck = make_deck(proj, 3, qty=2)
    c = deck.cards[0]
    c.variants = [Variant(label="a", front=c.front, quantity=3), Variant(label="b", front=deck.cards[1].front, quantity=2)]
    deck.cards[1].enabled = False
    deck.cards[2].group = "special"
    sp = asym_design(proj, "sp", 50, back=True); deck.group_backs["special"] = sp.id
    inst = D.expand_instances(proj, deck)
    assert len(inst) == 3 + 2 + 2
    assert [i.name for i in inst[:3]] == ["Card 1 [a]"] * 3
    assert inst[-1].back == sp.id and inst[0].back == deck.global_back
    deck.cards[2].back_mode = "none"
    assert D.expand_instances(proj, deck)[-1].back is None
    deck.cards[2].back_mode = "blank"
    assert D.expand_instances(proj, deck)[-1].back == ""
    assert len(D.expand_instances(proj, deck, only_ids={deck.cards[2].id})) == 2


def test_csv_roundtrip(proj, tmp_path):
    deck = make_deck(proj, 3, qty=2)
    deck.cards[0].effect = "Draw, then ž; discard"
    f = tmp_path / "d.csv"; D.export_csv(proj, deck, f)
    deck.cards[0].effect = ""; deck.cards[1].quantity = 9
    upd, cre, err = D.import_csv(proj, deck, f)
    assert upd == 3 and cre == 0 and not err
    assert deck.cards[0].effect == "Draw, then ž; discard" and deck.cards[1].quantity == 2
    f2 = tmp_path / "n.csv"; f2.write_text("name;quantity;value\nNew;4;7\nBad;-1;1\n", "utf-8")
    upd, cre, err = D.import_csv(proj, deck, f2)
    assert cre == 1 and len(err) == 1 and deck.cards[-1].name == "New" and deck.cards[-1].quantity == 4


def test_duplicate_card_design_independent(proj):
    deck = make_deck(proj, 1)
    c = deck.cards[0]
    n = D.duplicate_card(proj, deck, c)
    proj.data.designs[n.front].layers[0].x = 99
    assert proj.data.designs[c.front].layers[0].x != 99 and n.front != c.front


def test_fingerprint_changes_only_when_content_changes(proj):
    deck = make_deck(proj, 2)
    c0, c1 = deck.cards
    f0, f1 = D.card_fingerprint(proj, deck, c0), D.card_fingerprint(proj, deck, c1)
    assert f0 == D.card_fingerprint(proj, deck, c0)
    proj.data.designs[c0.front].layers[0].x += 1
    assert D.card_fingerprint(proj, deck, c0) != f0 and D.card_fingerprint(proj, deck, c1) == f1
    c0.quantity = 50      # quantity is not content
    assert D.card_fingerprint(proj, deck, c0) != f0


def test_deck_warnings_mixed_backs_and_sizes(proj):
    deck = make_deck(proj, 2)
    deck.cards[1].width = 60
    deck.cards[1].back_mode = "design"; deck.cards[1].back = asym_design(proj, "other", 7, back=True).id
    codes = {c for c, _ in D.deck_warnings(proj, deck)}
    assert {"mixed-size", "mixed-backs"} <= codes


def test_import_playtest_csv_creates_decks_and_layouts(tmp_path):
    import csv
    from cps import importer as I
    from cps.project import Project
    p = tmp_path / "t.csv"
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["deck", "card_id", "name", "color", "category", "condition", "effect", "quantity", "image"])
        w.writerow(["Main", "R01", "Liz", "Red", "Character", "", "", 1, ""])
        w.writerow(["Side", "S01", "Čaroban 日本", "", "Gamble", "At least 2 red", "Draw 1", 2, "missing.png"])
        w.writerow(["Side", "S02", "", "", "", "", "", "x", ""])
    cols, rows = I.read_table(p)
    proj = Project()
    rep = I.import_rows(proj, rows, I.ImportOptions(mapping=I.guess_mapping(cols)))
    assert rep.cards == 3 and rep.copies == 4 and set(rep.decks) == {"Main", "Side"}
    assert len(rep.warnings) == 2                      # missing image, bad quantity
    assert all(d.global_back for d in proj.data.decks) and len({d.global_back for d in proj.data.decks}) == 2
    side = next(d for d in proj.data.decks if d.name == "Side")
    assert side.cards[0].custom.get("condition") == "At least 2 red" and side.cards[0].front in proj.data.designs
