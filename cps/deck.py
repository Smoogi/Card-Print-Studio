"""Deck operations: instances, back resolution, import/export, fingerprints, warnings."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

from .model import (Card, Deck, Design, Layer, Variant, SIZE_PRESETS, clone, new_id, to_dict, walk_layers)
from .units import effective_dpi

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"}


@dataclass
class Instance:
    key: str
    card_id: str
    variant_id: str
    copy_idx: int
    name: str
    front: str
    back: str | None          # design id, "" for blank, None for single-sided
    w: float
    h: float
    radius: float
    group: str = ""

    @property
    def single_sided(self): return self.back is None


def variants_of(card: Card):
    """Effective variants as (variant_id, front design id, quantity, label)."""
    if card.variants:
        return [(v.id, v.front or card.front, v.quantity, v.label) for v in card.variants]
    return [("", card.front, card.quantity, "")]


def card_total_quantity(card: Card) -> int:
    return sum(max(0, q) for _, _, q, _ in variants_of(card))


def resolve_back(deck: Deck, card: Card):
    """Back design id for a card: str design id, "" for blank back, None for single-sided."""
    m = card.back_mode
    if m == "none":
        return None
    if m == "blank":
        return ""
    if m == "design":
        return card.back or ""
    if card.group in deck.group_backs:
        return deck.group_backs[card.group] or ""
    return deck.global_back or ""


def combined_deck(project, home: Deck, only_ids) -> Deck:
    """The deck to print a selection from. If the selection stays inside `home`, that deck itself; otherwise a temporary deck
    holding the chosen cards of every deck (in deck order), each keeping the card back its own deck would give it."""
    if only_ids is None or set(only_ids) <= {c.id for c in home.cards}:
        return home
    picked, names = [], []
    for d in project.data.decks:
        for c in d.cards:
            if c.id not in only_ids: continue
            back = resolve_back(d, c)
            mode = "none" if back is None else "design" if back else "blank"
            picked.append(replace(c, back_mode=mode, back=back or ""))        # shallow copy: the project is not modified
            if d.name not in names: names.append(d.name)
    return Deck(id="k_selection", name="Selected cards (" + ", ".join(names) + ")", cards=picked)


def expand_instances(project, deck: Deck, only_ids=None, include_disabled=False, quantity_override=None):
    """Expand quantities into individual physical cards in deterministic deck order."""
    out = []
    for c in deck.cards:
        if not include_disabled and not c.enabled:
            continue
        if only_ids is not None and c.id not in only_ids:
            continue
        back = resolve_back(deck, c)
        for vid, front, qty, label in variants_of(c):
            if quantity_override is not None:
                qty = quantity_override.get((c.id, vid), qty)
            for i in range(max(0, int(qty))):
                nm = c.name + (f" [{label}]" if label else "")
                out.append(Instance(key=f"{c.id}:{vid}:{i}", card_id=c.id, variant_id=vid, copy_idx=i, name=nm, front=front,
                                    back=back, w=c.width, h=c.height, radius=c.radius, group=c.group))
    return out


def card_fingerprint(project, deck: Deck, card: Card, variant_id="") -> str:
    """Content hash used to detect cards modified since a previous print job."""
    front = {v[0]: v[1] for v in variants_of(card)}.get(variant_id, card.front)
    back = resolve_back(deck, card)
    payload = {
        "meta": {k: getattr(card, k) for k in ("name", "character", "role", "value", "effect", "flavor", "number", "group")},
        "custom": card.custom, "size": [card.width, card.height, card.radius],
        "front": to_dict(project.data.designs.get(front)) if front in project.data.designs else None,
        "back": (to_dict(project.data.designs.get(back)) if back in project.data.designs else back),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:20]


def changed_since(project, deck: Deck, job) -> set:
    """Card ids whose content differs from (or is absent in) the given print job record."""
    old = {(jc.card_id, jc.variant_id): jc.fingerprint for jc in job.cards}
    out = set()
    for c in deck.cards:
        for vid, *_ in variants_of(c):
            if old.get((c.id, vid)) != card_fingerprint(project, deck, c, vid):
                out.add(c.id)
    return out


# ---------------------------------------------------------------- creating cards

def make_image_design(project, path, width, height, radius, fit="fill", art_bleed=0.0) -> Design:
    h = project.add_asset_file(path)
    d = Design(name=Path(path).stem, width=width, height=height, radius=radius, kind="card", source=os.path.basename(path),
               art_bleed=art_bleed)
    d.layers.append(Layer.make("image", name=Path(path).stem, x=-art_bleed, y=-art_bleed, w=width + 2 * art_bleed,
                               h=height + 2 * art_bleed, props={"asset": h, "fit": fit}))
    project.data.designs[d.id] = d
    return d


def _natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def import_images(project, deck: Deck, paths, size="Poker", quantity=1, group="", fit="fill", progress=None, cancel=None,
                  art_bleed=0.0):
    """Import image files as cards (one logical card per file). Returns created cards."""
    w, h, r = SIZE_PRESETS.get(size, (63.5, 88.9, 3.0))
    created = []
    paths = sorted(paths, key=lambda p: _natural(os.path.basename(str(p))))
    for i, p in enumerate(paths):
        if cancel and cancel():
            break
        try:
            d = make_image_design(project, p, w, h, r, fit, art_bleed)
        except Exception as e:
            if progress: progress(i + 1, len(paths), f"Skipped {os.path.basename(str(p))}: {e}")
            continue
        c = Card(name=Path(p).stem, width=w, height=h, radius=r, size_name=size, front=d.id, quantity=quantity, group=group)
        deck.cards.append(c); created.append(c)
        if progress: progress(i + 1, len(paths), os.path.basename(str(p)))
    project.touch()
    return created


def collect_folder_images(folder, recursive=False):
    out = []
    if recursive:
        for root, _, files in os.walk(folder):
            out += [os.path.join(root, f) for f in files if os.path.splitext(f)[1].lower() in IMAGE_EXTS]
    else:
        out = [os.path.join(folder, f) for f in os.listdir(folder) if os.path.splitext(f)[1].lower() in IMAGE_EXTS]
    return out


def duplicate_design(project, did, suffix=" copy"):
    d = project.data.designs.get(did)
    if not d:
        return did
    nd = clone(d); nd.id = new_id("d_"); nd.name = d.name + suffix
    for l in walk_layers(nd.layers):
        l.id = new_id("l_")
    project.data.designs[nd.id] = nd
    return nd.id


def duplicate_card(project, deck: Deck, card: Card, duplicate_designs=True, name_suffix=" copy") -> Card:
    """Duplicate a card. With duplicate_designs the layers are copied so edits never affect the original."""
    nc = clone(card)
    nc.id = new_id("c_"); nc.name = card.name + name_suffix
    for v in nc.variants:
        v.id = new_id("v_")
    if duplicate_designs:
        nc.front = duplicate_design(project, card.front, name_suffix)
        for v in nc.variants:
            v.front = duplicate_design(project, v.front, name_suffix)
        if card.back_mode == "design" and card.back:
            nc.back = duplicate_design(project, card.back, name_suffix)
    deck.cards.insert(deck.cards.index(card) + 1, nc)
    project.touch()
    return nc


# ---------------------------------------------------------------- CSV

CSV_FIELDS = ["name", "quantity", "group", "value", "role", "character", "effect", "flavor", "number", "notes",
              "version", "enabled", "width", "height", "radius", "back_mode"]


def export_csv(project, deck: Deck, path):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id"] + CSV_FIELDS + ["variants"])
        for c in deck.cards:
            row = [c.id] + [card_total_quantity(c) if k == "quantity" else getattr(c, k) for k in CSV_FIELDS]
            row.append(";".join(f"{v.label}={v.quantity}" for v in c.variants))
            w.writerow(row)


def import_csv(project, deck: Deck, path, update_existing=True, create_missing=True):
    """Import card info/quantities. Rows match existing cards by id, else by name. Returns (updated, created, errors)."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        text = f.read()
    try:
        dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")
    except Exception:
        dialect = csv.excel
    rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    by_id = {c.id: c for c in deck.cards}
    by_name = {c.name.lower(): c for c in deck.cards}
    upd = cre = 0
    errors = []
    text_fields = ("name", "group", "value", "role", "character", "effect", "flavor", "number", "notes", "version", "back_mode")
    for n, row in enumerate(rows, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        name = row.get("name", "")
        if not name and not row.get("id"):
            errors.append(f"line {n}: no name")
            continue
        c = by_id.get(row.get("id", "")) or by_name.get(name.lower())
        is_new = c is None
        if is_new:
            if not create_missing:
                continue
            c = Card(name=name)
        elif not update_existing:
            continue
        try:
            for k in text_fields:
                if row.get(k, "") != "":
                    setattr(c, k, row[k])
            if row.get("quantity", "") != "":
                q = int(float(row["quantity"]))
                if q < 0:
                    raise ValueError("negative quantity")
                if c.variants:
                    c.variants[0].quantity = q
                else:
                    c.quantity = q
            for k in ("width", "height", "radius"):
                if row.get(k):
                    setattr(c, k, float(row[k]))
            if row.get("enabled", "") != "":
                c.enabled = row["enabled"].lower() in ("1", "true", "yes", "y", "x")
        except ValueError as e:
            errors.append(f"line {n}: {e}")
            continue
        if is_new:
            deck.cards.append(c); cre += 1
        else:
            upd += 1
    project.touch()
    return upd, cre, errors


# ---------------------------------------------------------------- statistics and warnings

def deck_stats(project, deck: Deck, sheets=0, cost_per_sheet=0.0):
    total = sum(card_total_quantity(c) for c in deck.cards if c.enabled)
    return {"logical": len(deck.cards), "enabled": sum(1 for c in deck.cards if c.enabled), "total_cards": total,
            "sheets": sheets, "cost": sheets * cost_per_sheet}


def deck_warnings(project, deck: Deck, min_dpi=200.0):
    """Deck-level consistency warnings."""
    from .render import image_dest
    out = []
    sizes = {}
    for c in deck.cards:
        if not c.enabled:
            continue
        sizes.setdefault((round(c.width, 2), round(c.height, 2), round(c.radius, 2)), []).append(c.name)
        if c.front not in project.data.designs and not c.variants:
            out.append(("no-front", f"Card '{c.name}' has no front design"))
        if c.back_mode == "design" and c.back and c.back not in project.data.designs:
            out.append(("no-back", f"Card '{c.name}' references a missing back design"))
    if len(sizes) > 1:
        desc = "; ".join(f"{k[0]}x{k[1]} mm ({len(v)} cards)" for k, v in sizes.items())
        out.append(("mixed-size", f"Deck contains different card sizes: {desc}. Cards that must be indistinguishable "
                                  "from the back should share one size."))
    backs = {}
    for c in deck.cards:
        if c.enabled and resolve_back(deck, c) is not None:
            backs.setdefault(resolve_back(deck, c), []).append(c.name)
    if len(backs) > 1:
        out.append(("mixed-backs", f"Deck uses {len(backs)} different back designs / blank backs: cards that must be "
                                   "indistinguishable should use the same back."))
    for c in deck.cards:
        d = project.data.designs.get(c.front)
        if not d or not c.enabled:
            continue
        for l in walk_layers(d.layers):
            if l.type == "image" and l.props.get("asset") in project.data.assets:
                info = project.data.assets[l.props["asset"]]
                (dx, dy, dw, dh), _ = image_dest(l, info.width, info.height)
                e = effective_dpi(info.width, dw)
                if e < min_dpi:
                    out.append(("low-dpi", f"'{c.name}': artwork '{l.name}' has {e:.0f} dpi at print size (< {min_dpi:.0f})"))
    return out
