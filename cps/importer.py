"""Data-driven deck import: CSV / JSON tables -> decks, cards, custom fields, generated card layouts and backs.

Every column is either mapped to a card field, kept as a *custom field* (usable in text layers as `custom:<column>`), or skipped.
Cards without artwork get a clean generated layout (bound to the card data) that can be edited like any other design.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
from dataclasses import dataclass, field

from .model import Card, Deck, Design, Layer, SIZE_PRESETS, new_id

FIELDS = ["(custom field)", "(skip)", "name", "quantity", "deck", "group", "role", "value", "number", "character", "effect", "flavor", "notes",
          "version", "kind", "image", "back_text", "back_title"]
CARD_TEXT_FIELDS = ("name", "group", "role", "value", "number", "character", "effect", "flavor", "notes", "version", "kind")

# column-name synonyms -> card field
SYNONYMS = {
    "name": "name", "title": "name", "card_name": "name", "quantity": "quantity", "qty": "quantity", "count": "quantity", "copies": "quantity",
    "deck": "deck", "deck_name": "deck", "group": "group", "color": "group", "colour": "group", "category": "role", "type": "role", "role": "role",
    "value": "value", "cost": "value", "number": "number", "card_id": "number", "id": "number", "character": "character", "effect": "effect",
    "text": "effect", "rules": "effect", "flavor": "flavor", "flavour": "flavor", "notes": "notes", "version": "version", "kind": "kind",
    "image": "image", "art": "image", "artwork": "image", "image_file": "image", "back_text": "back_text", "back_title": "back_title",
}

COLOR_HEX = {"red": "#b3262d", "blue": "#2a5db0", "green": "#2f8f4e", "purple": "#7a3fa8", "yellow": "#c9a21c", "orange": "#d9772b",
             "black": "#2b2b30", "white": "#d8d8d8", "pink": "#c9549a", "teal": "#1f8f8f", "brown": "#7a5236", "grey": "#6d6d75", "gray": "#6d6d75"}
PALETTE = ["#2a7f8f", "#b04a7c", "#c9772b", "#3f6fb5", "#7a4fb0", "#b5942a", "#4f9a5a", "#a8483e"]


@dataclass
class ImportOptions:
    mapping: dict = field(default_factory=dict)        # column -> field name from FIELDS (custom: "(custom field)")
    separate_decks: bool = True                        # use the `deck` column to create several decks
    generate_designs: bool = True                      # build a layout for cards without artwork
    generate_backs: bool = True                        # one back per deck (identical inside a deck, different between decks)
    art_folder: str = ""                               # optional: `image` column is matched against file names in this folder
    size: str = "Standard TCG"
    group_by: str = ""                                 # column used as card group (backs / filtering); "" = mapped group
    replace_deck_cards: bool = False                   # clear target decks first (asked for in the UI)


@dataclass
class ImportReport:
    decks: dict = field(default_factory=dict)          # deck name -> cards created
    cards: int = 0
    copies: int = 0
    designs: int = 0
    with_art: int = 0
    warnings: list = field(default_factory=list)


# ------------------------------------------------------------------------------ reading

def read_table(path):
    """Rows as list of dicts (strings) for .csv/.tsv/.txt or .json (list of objects or {"cards": [...]})."""
    path = str(path)
    if path.lower().endswith(".json"):
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
        if isinstance(data, dict):
            data = next((v for v in data.values() if isinstance(v, list)), [])
        rows = [{str(k): ("" if v is None else str(v)) for k, v in r.items()} for r in data if isinstance(r, dict)]
        cols = list(dict.fromkeys(k for r in rows for k in r))
        return cols, rows
    with open(path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    try:
        dialect = csv.Sniffer().sniff(text.split("\n", 1)[0], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rd = csv.DictReader(io.StringIO(text), dialect=dialect)
    rows = [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rd]
    return [c.strip() for c in (rd.fieldnames or [])], rows


def guess_mapping(columns):
    m = {}
    used = set()
    for c in columns:
        f = SYNONYMS.get(c.strip().lower().replace(" ", "_"))
        if f and f not in used:
            m[c] = f; used.add(f)
        else:
            m[c] = "(custom field)"
    return m


# ------------------------------------------------------------------------------ design generation

def _txt(name, x, y, w, h, text="", bind="", size=10, bold=False, italic=False, color="#ffffff", align="left", valign="top", fit=False, **kw):
    return Layer.make("text", name=name, x=x, y=y, w=w, h=h, props={"text": text, "binding": bind, "size_pt": size, "bold": bold, "italic": italic,
                      "color": color, "align": align, "valign": valign, "autofit": fit, "wrap": True, **kw})


def _box(name, x, y, w, h, fill="", stroke="", sw=0.3, kind="rect", rad=0.0, opacity=1.0):
    l = Layer.make("shape", name=name, x=x, y=y, w=w, h=h, props={"kind": kind, "fill": fill, "stroke": stroke, "stroke_w": sw, "radius": rad})
    l.opacity = opacity
    return l


def accent_for(card, key_fields=("group", "role")):
    g = (card.group or "").lower()
    if g in COLOR_HEX: return COLOR_HEX[g]
    key = card.role or card.group or card.kind or card.name
    return PALETTE[sum(map(ord, key)) % len(PALETTE)] if key else "#555560"


def _darken(hexc, f=0.35):
    h = hexc.lstrip("#"); r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % (int(r * f), int(g * f), int(b * f))


def generated_front(card: Card, accent: str, custom_keys) -> Design:
    """Clean prototype layout bound to the card's data (so editing a field updates the card everywhere)."""
    W, H, R = card.width, card.height, card.radius
    d = Design(name=f"{card.name} front", width=W, height=H, radius=R, background=_darken(accent, 0.28), kind="card")
    m = 3.0; iw = W - 2 * m
    d.layers.append(_box("Frame", m - 1, m - 1, iw + 2, H - 2 * m + 2, "", accent, 0.5, "round", 2.0))
    ck = {k.lower(): k for k in custom_keys}
    is_char = card.kind == "card" and not (ck.get("condition") or ck.get("timing")) and not card.effect
    if is_char:                                              # character / simple card: big id + name + symbol
        d.layers.append(_txt("Number", m + 1, m + 1, 20, 8, bind="number", size=14, bold=True, color="#ffffff"))
        d.layers.append(_box("Emblem", W / 2 - 14, H * 0.30, 28, 28, accent, "#ffffff", 0.8, "ellipse"))
        if ck.get("symbol"): d.layers.append(_txt("Symbol", m, H * 0.30 + 10, iw, 8, bind="custom:" + ck["symbol"], size=11, bold=True, align="center", valign="middle"))
        d.layers.append(_txt("Name", m, H - 28, iw, 12, bind="name", size=18, bold=True, align="center", valign="middle", fit=True))
        d.layers.append(_txt("Group", m, H - 15, iw, 6, bind="group", size=8, align="center", color="#e6e6e6"))
        return d
    # rules card: header band, timing, condition, effect, fallback
    d.layers.append(_box("Header band", m - 1, m - 1, iw + 2, 17, accent, "", 0, "round", 2.0))
    d.layers.append(_txt("Category", m + 1, m, iw - 14, 5.5, bind="role", size=7.5, bold=True, color="#ffffff"))
    d.layers.append(_txt("Number", W - m - 14, m, 13, 5.5, bind="number", size=7.5, align="right", color="#e0e0e6"))
    d.layers.append(_txt("Name", m + 1, m + 5.5, iw - 2, 10, bind="name", size=14, bold=True, color="#ffffff", valign="middle", fit=True))
    y = m + 19
    if ck.get("timing"):
        d.layers.append(_txt("Timing", m + 1, y, iw - 2, 5, bind="custom:" + ck["timing"], size=7.5, italic=True, color=accent if accent != "#555560" else "#bbbbbb")); y += 6
    if ck.get("condition"):
        d.layers.append(_txt("Condition label", m + 1, y, iw, 4, text="CONDITION", size=6.5, bold=True, color="#c9c9d1")); y += 4
        d.layers.append(_box("Condition box", m + 0.5, y, iw - 1, 17, "#ffffff", "", 0, "round", 1.5, 0.10))
        d.layers.append(_txt("Condition", m + 2, y + 0.5, iw - 4, 16, bind="custom:" + ck["condition"], size=9, color="#ffffff", valign="middle", fit=True)); y += 19
    foot = 9 if ck.get("fallback_points") else 0
    d.layers.append(_txt("Effect label", m + 1, y, iw, 4, text="EFFECT", size=6.5, bold=True, color="#c9c9d1")); y += 4
    eh = H - m - foot - y - 2
    d.layers.append(_txt("Effect", m + 1, y, iw - 2, eh, bind="effect", size=9.5, color="#ffffff", valign="top", fit=True))
    if foot:
        d.layers.append(_txt("Fallback label", m + 1, H - m - 7, iw - 14, 5, text="If unused / condition unmet:", size=6.5, italic=True, color="#c9c9d1", valign="middle"))
        d.layers.append(_txt("Fallback", W - m - 13, H - m - 7.5, 12, 6, bind="custom:" + ck["fallback_points"], size=10, bold=True, align="right", valign="middle", color="#ffffff"))
    return d


def generated_back(deck_name: str, accent: str, w, h, r) -> Design:
    d = Design(name=f"{deck_name} back", width=w, height=h, radius=r, background=_darken(accent, 0.3), kind="back")
    m = 3.0
    d.layers.append(_box("Frame", m, m, w - 2 * m, h - 2 * m, "", accent, 0.8, "round", 2.0))
    d.layers.append(_box("Emblem", w / 2 - 14, h / 2 - 14, 28, 28, accent, "#ffffff", 0.8, "ellipse"))
    d.layers.append(_txt("Deck name", m, h / 2 - 5, w - 2 * m, 10, text=deck_name.upper(), size=11, bold=True, align="center", valign="middle", fit=True))
    return d


def generated_text_back(card: Card, accent: str, title_key="back_title") -> Design:
    W, H, R = card.width, card.height, card.radius
    d = Design(name=f"{card.name} back", width=W, height=H, radius=R, background=_darken(accent, 0.28), kind="back")
    m = 3.0
    d.layers.append(_box("Frame", m - 1, m - 1, W - 2 * m + 2, H - 2 * m + 2, "", accent, 0.5, "round", 2.0))
    d.layers.append(_txt("Title", m + 1, m + 1, W - 2 * m - 2, 8, bind="custom:" + title_key, size=11, bold=True, align="center", valign="middle", fit=True))
    d.layers.append(_txt("Text", m + 1, m + 11, W - 2 * m - 2, H - 2 * m - 13, bind="custom:back_text", size=8.5, color="#ffffff", fit=True))
    return d


# ------------------------------------------------------------------------------ import

def _find_art(folder, ref):
    if not folder or not ref: return None
    exts = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")
    want = os.path.splitext(os.path.basename(ref))[0].lower()
    for root, _, files in os.walk(folder):
        for fn in files:
            if fn.lower().endswith(exts) and (os.path.splitext(fn)[0].lower() == want or fn.lower() == ref.lower()):
                return os.path.join(root, fn)
    return None


def import_rows(project, rows, opt: ImportOptions, progress=None, cancel=None) -> ImportReport:
    from .deck import make_image_design
    rep = ImportReport()
    w, h, r = SIZE_PRESETS.get(opt.size, SIZE_PRESETS["Standard TCG"])
    inv = {}
    for col, f in opt.mapping.items():
        if f not in ("(skip)", "(custom field)"): inv.setdefault(f, col)
    decks: dict[str, Deck] = {}
    pristine = project.data.decks[0] if len(project.data.decks) == 1 and not project.data.decks[0].cards else None
    first_cards: dict[str, Card] = {}
    if not opt.separate_decks or "deck" not in inv:
        decks[""] = project.deck()
    if opt.replace_deck_cards:
        for dk in decks.values(): dk.cards.clear()
    custom_cols = [c for c, f in opt.mapping.items() if f == "(custom field)"]
    keys = [re.sub(r"\W+", "_", c.strip().lower()).strip("_") for c in custom_cols]
    colmap = dict(zip(custom_cols, keys))
    for n, row in enumerate(rows, start=2):
        if cancel and cancel(): break
        get = lambda f: row.get(inv[f], "").strip() if f in inv else ""
        name = get("name") or get("number")
        if not name:
            rep.warnings.append(f"row {n}: no name - skipped"); continue
        dname = get("deck") if (opt.separate_decks and "deck" in inv) else ""
        if dname not in decks:
            existing = next((k for k in project.data.decks if k.name.lower() == dname.lower()), None) if dname else None
            decks[dname] = existing or Deck(name=dname or "Imported")
            if existing is None and dname: project.data.decks.append(decks[dname])
            if opt.replace_deck_cards: decks[dname].cards.clear()
        dk = decks[dname]
        c = Card(name=name, width=w, height=h, radius=r, size_name=opt.size)
        for f in CARD_TEXT_FIELDS:
            if get(f): setattr(c, f, get(f))
        if opt.group_by and opt.group_by in row: c.group = row[opt.group_by].strip()
        try:
            q = get("quantity")
            c.quantity = max(0, int(float(q))) if q != "" else 1
        except ValueError:
            rep.warnings.append(f"row {n} ({name}): bad quantity '{get('quantity')}' - using 1"); c.quantity = 1
        c.custom = {colmap[col]: row.get(col, "") for col in custom_cols if row.get(col, "") != ""}
        if get("back_text"): c.custom["back_text"] = get("back_text"); c.custom["back_title"] = get("back_title") or c.name
        if get("kind") == "": c.kind = "reference" if get("role").lower() == "reference" else "card"
        # front design: artwork if given, else generated layout
        art = _find_art(opt.art_folder, get("image"))
        if get("image") and not art:
            rep.warnings.append(f"row {n} ({name}): image '{get('image')}' not found in the artwork folder - generated layout used")
        accent = accent_for(c)
        if art:
            d = make_image_design(project, art, w, h, r); d.name = name; rep.with_art += 1
        elif opt.generate_designs:
            d = generated_front(c, accent, c.custom.keys()); project.data.designs[d.id] = d
        else:
            d = None
        if d is not None:
            c.front = d.id; rep.designs += 1
        if get("back_text"):
            b = generated_text_back(c, accent); project.data.designs[b.id] = b; c.back_mode = "design"; c.back = b.id
        dk.cards.append(c)
        rep.cards += 1; rep.copies += c.quantity; rep.decks[dk.name] = rep.decks.get(dk.name, 0) + 1
        first_cards.setdefault(dk.name, c)
        if progress and n % 10 == 0: progress(n / (len(rows) + 1), f"{n - 1}/{len(rows)}")
    if opt.generate_backs:
        for dname, dk in decks.items():
            if not dk.cards or dk.global_back: continue
            acc = accent_for(dk.cards[0]) if dk.cards[0].group.lower() in COLOR_HEX else PALETTE[sum(map(ord, dk.name)) % len(PALETTE)]
            if len(decks) > 1: acc = PALETTE[sum(map(ord, dk.name)) % len(PALETTE)]
            b = generated_back(dk.name, acc, w, h, r); project.data.designs[b.id] = b; dk.global_back = b.id
    if pristine is not None and not pristine.cards and any(d is not pristine for d in decks.values()):
        project.data.decks.remove(pristine)            # the empty default deck of a new project is not needed any more
    project.touch()
    return rep
