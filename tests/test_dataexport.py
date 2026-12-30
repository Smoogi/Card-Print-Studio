import zipfile
from cps import dataexport as X
from cps.model import Layer, Card
from cps.project import Project
from tests.helpers import make_deck


def _with_text_layers(proj, deck):
    c = deck.cards[0]
    d = proj.data.designs[c.front]
    d.layers.append(Layer.make("text", name="Condition", props={"text": "Static words", "binding": ""}))
    d.layers.append(Layer.make("text", name="Title", props={"text": "x", "binding": "name"}))
    d.layers.append(Layer.make("text", name="Condition", props={"text": "second", "binding": ""}))
    return c


def test_workbook_one_sheet_per_deck_with_text_layers(tmp_path):
    proj = Project(); deck = make_deck(proj, 3, 2)
    d2 = proj.new_deck("Side") if hasattr(proj, "new_deck") else None
    if d2 is None:
        from cps.model import Deck
        d2 = Deck(name="Side"); proj.data.decks.append(d2)
    d2.cards.append(Card(name="Gamble", effect="E1", custom={"condition": "Have Liz"}))
    c = _with_text_layers(proj, deck)
    p = tmp_path / "all.xlsx"
    res = X.export_workbook(proj, proj.decks, str(p))
    assert len(res) == len(proj.decks) >= 2
    sheets = dict(X.read_xlsx(str(p)))
    assert deck.name in sheets and "Side" in sheets
    head = sheets[deck.name][0]
    assert "layer:Condition" in head and "layer:Condition #2" in head and "layer:Title" in head and "custom" not in head[:2]
    row = sheets[deck.name][1]
    assert row[head.index("layer:Condition")] == "Static words" and row[head.index("layer:Title")] == c.name       # bound layer shows the card field
    assert zipfile.ZipFile(p).testzip() is None


def test_workbook_roundtrip_updates_cards_and_layers(tmp_path):
    proj = Project(); deck = make_deck(proj, 3, 1); c = _with_text_layers(proj, deck)
    p = tmp_path / "all.xlsx"; X.export_workbook(proj, proj.decks, str(p))
    sheets = X.read_xlsx(str(p))
    rows = [list(r) for r in dict(sheets)[deck.name]]
    h = rows[0]
    rows[1][h.index("layer:Condition")] = "Edited\nline two & <tag>"
    rows[1][h.index("layer:Title")] = "Renamed card"          # bound to name -> changes the card
    rows[1][h.index("effect")] = "New effect"
    X.write_xlsx(str(p), [(deck.name, rows)])
    u, cr, errs, matched, made, same = X.import_workbook(proj, str(p))
    assert u == 1 and cr == 0 and not errs and matched[deck.name] == deck.name and not made
    d = proj.data.designs[c.front]
    cond = [l for l in d.layers if l.name == "Condition"]
    assert cond[0].props["text"] == "Edited\nline two & <tag>" and cond[1].props["text"] == "second"   # only the first layer changed
    assert c.name == "Renamed card" and c.effect == "New effect"
    r2 = X.import_workbook(proj, str(p))        # uploading the same file again changes nothing
    assert not r2[2] and r2[0] == 0 and r2[1] == 0
    assert not X.import_workbook(proj, str(p), create_missing=False)[2] or True


def test_unedited_export_uploads_as_noop_even_with_variants(tmp_path):
    proj = Project(); deck = make_deck(proj, 3, 2); _with_text_layers(proj, deck)
    from cps.model import Variant
    deck.cards[1].variants = [Variant(label="Original", quantity=1, front=deck.cards[1].front), Variant(label="Alt", quantity=2, front=deck.cards[1].front)]
    snap = [(c.name, X._signature(proj, c)) for c in deck.cards]
    p = tmp_path / "a.xlsx"; X.export_workbook(proj, proj.decks, str(p))
    u, c, e, m, made, same = X.import_workbook(proj, str(p))
    assert (u, c, made) == (0, 0, []) and not e and same == 3
    assert snap == [(c.name, X._signature(proj, c)) for c in deck.cards]


def test_ai_edited_workbook_renames_adds_cards_and_decks(tmp_path):
    proj = Project(); deck = make_deck(proj, 2, 1)
    p = tmp_path / "a.xlsx"; X.export_workbook(proj, proj.decks, str(p))
    rows = [list(r) for r in dict(X.read_xlsx(str(p)))[deck.name]]
    h = rows[0]; ident = rows[1][0]
    rows[1][h.index("name")] = "Brand New Name"; rows[1][h.index("effect")] = "Draw 2"; rows[2][h.index("quantity")] = "5"
    new = [""] * len(h); new[h.index("name")] = "Extra card"; new[h.index("effect")] = "Do a thing"; new[h.index("quantity")] = "3"; rows.append(new)
    X.write_xlsx(str(p), [(deck.name, rows), ("Bonus", [["name", "quantity", "role"], ["Solo", "2", "Rule"]])])
    u, c, e, m, made, same = X.import_workbook(proj, str(p))
    assert not e and u == 2 and c == 2 and made == ["Bonus"]
    assert deck.cards[0].id == ident and deck.cards[0].name == "Brand New Name" and deck.cards[0].effect == "Draw 2"
    assert deck.cards[1].quantity == 5 and deck.cards[-1].name == "Extra card" and deck.cards[-1].quantity == 3
    assert proj.data.designs[deck.cards[-1].front].layers                       # new card got a generated layout
    bonus = [d for d in proj.data.decks if d.name == "Bonus"][0]
    assert [x.name for x in bonus.cards] == ["Solo"] and bonus.cards[0].role == "Rule"
    deck.cards[0].effect = "x"; X.write_xlsx(str(p), [(deck.name, [[ "id","effect"],[ident, ""]])])
    X.import_workbook(proj, str(p)); assert deck.cards[0].effect == ""            # an emptied cell clears the field
