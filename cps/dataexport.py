"""Spreadsheet export/import of every deck: one worksheet per deck, one row per card, one column per text layer.

Writes/reads a plain .xlsx (Office Open XML) with the standard library only, so it opens in Excel, LibreOffice and Google Sheets.
Card fields keep the same names as the CSV inventory; text layers of each card's front design become 'layer:<name>' columns
(bound layers show the card field they are bound to, so editing either updates the card)."""
from __future__ import annotations

import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .deck import CSV_FIELDS, card_total_quantity
from .model import Card, walk_layers
from .render import binding_value

LAYER_PREFIX = "layer:"
CUSTOM_PREFIX = "custom:"
_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


# ------------------------------------------------------------------ minimal xlsx

def _col(n):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet_name(name, used):
    n = re.sub(r"[\[\]\:\*\?/\\]", "_", name or "Deck").strip("'") [:31] or "Deck"
    base, k = n, 2
    while n.lower() in used:
        suffix = f" ({k})"; n = base[:31 - len(suffix)] + suffix; k += 1
    used.add(n.lower())
    return n


def write_xlsx(path, sheets):
    """sheets: list of (name, rows) where rows is a list of lists of str/int/float/bool/None. First row is the header."""
    used = set(); names = []
    for name, _ in sheets:
        names.append(_sheet_name(name, used))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(len(sheets))) + '</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{escape(n, {chr(34): "&quot;"})}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names)) + '</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                             for i in range(len(sheets)))
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                   '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
                   '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
                   '<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
                   '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf></cellXfs></styleSheet>')
        for i, (_, rows) in enumerate(sheets):
            ncols = max((len(r) for r in rows), default=1)
            out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>',
                   "<cols>" + "".join(f'<col min="{c + 1}" max="{c + 1}" width="{_width(rows, c)}" customWidth="1"/>' for c in range(ncols)) + "</cols><sheetData>"]
            for r, row in enumerate(rows):
                cells = []
                for c, v in enumerate(row):
                    if v is None or v == "": continue
                    ref = f"{_col(c)}{r + 1}"; st = ' s="1"' if r == 0 else (' s="2"' if isinstance(v, str) and "\n" in v else "")
                    if isinstance(v, bool): cells.append(f'<c r="{ref}" t="b"{st}><v>{int(v)}</v></c>')
                    elif isinstance(v, (int, float)): cells.append(f'<c r="{ref}"{st}><v>{v!r}</v></c>')
                    else: cells.append(f'<c r="{ref}" t="inlineStr"{st}><is><t xml:space="preserve">{escape(_BAD.sub("", str(v)))}</t></is></c>')
                out.append(f'<row r="{r + 1}">' + "".join(cells) + "</row>")
            out.append("</sheetData></worksheet>")
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", "".join(out))


def _width(rows, c):
    m = max((len(str(r[c]).split("\n")[0]) for r in rows[:200] if c < len(r) and r[c] is not None), default=8)
    return min(60, max(8, m + 2))


def read_xlsx(path):
    """-> list of (sheet name, rows as list of lists of str). Handles shared and inline strings (what Excel/LibreOffice/we write)."""
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", _NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % _NS["m"])))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target = {r.get("Id"): r.get("Target") for r in rels}
        rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        out = []
        for sh in wb.find("m:sheets", _NS):
            t = target.get(sh.get(rid), "")
            t = t.lstrip("/") if t.startswith("/") else "xl/" + t
            root = ET.fromstring(z.read(t))
            rows = []
            for row in root.iter("{%s}row" % _NS["m"]):
                vals = {}
                for c in row.findall("m:c", _NS):
                    ref = c.get("r"); letters = re.match(r"[A-Z]+", ref).group(0)
                    idx = 0
                    for ch in letters: idx = idx * 26 + ord(ch) - 64
                    ty = c.get("t"); v = c.find("m:v", _NS)
                    if ty == "inlineStr": s = "".join(x.text or "" for x in c.iter("{%s}t" % _NS["m"]))
                    elif ty == "s" and v is not None: s = shared[int(v.text)]
                    elif v is not None and v.text is not None:
                        s = v.text
                        if ty == "b": s = "1" if s == "1" else "0"
                        elif ty is None or ty == "n":
                            try:
                                f = float(s); s = str(int(f)) if f == int(f) and abs(f) < 1e15 else s
                            except ValueError: pass
                    else: s = ""
                    vals[idx - 1] = s
                n = (max(vals) + 1) if vals else 0
                rows.append([vals.get(i, "") for i in range(n)])
            out.append((sh.get("name"), rows))
        return out


# ------------------------------------------------------------------ deck <-> rows

def _text_layers(project, card):
    """Ordered [(column key, layer)] of the text layers of the card's front design (duplicate names get ' #2', ' #3')."""
    d = project.data.designs.get(card.front)
    out, seen = [], {}
    if not d: return out
    for l in walk_layers(d.layers):
        if l.type != "text": continue
        n = seen[l.name] = seen.get(l.name, 0) + 1
        out.append((LAYER_PREFIX + (l.name or "Text") + ("" if n == 1 else f" #{n}"), l))
    return out


def _layer_value(card, layer):
    b = layer.props.get("binding", "")
    v = binding_value(card, b) if b else None
    return v if v is not None else str(layer.props.get("text", ""))


def deck_rows(project, deck):
    custom_keys = list(dict.fromkeys(k for c in deck.cards for k in c.custom))
    per_card = [_text_layers(project, c) for c in deck.cards]
    layer_cols = list(dict.fromkeys(k for pc in per_card for k, _ in pc))
    header = ["id"] + CSV_FIELDS + [CUSTOM_PREFIX + k for k in custom_keys] + ["variants"] + layer_cols
    rows = [header]
    for c, pc in zip(deck.cards, per_card):
        lv = {k: _layer_value(c, l) for k, l in pc}
        row = [c.id] + [card_total_quantity(c) if k == "quantity" else getattr(c, k) for k in CSV_FIELDS]
        row += [c.custom.get(k, "") for k in custom_keys]
        row.append(";".join(f"{v.label}={v.quantity}" for v in c.variants))
        row += [lv.get(k, "") for k in layer_cols]
        rows.append(row)
    return rows


def export_workbook(project, decks, path):
    """One worksheet per deck. Returns {deck name: number of cards}."""
    write_xlsx(path, [(d.name, deck_rows(project, d)) for d in decks])
    return {d.name: len(d.cards) for d in decks}


def _norm_bool(v): return str(v).strip().lower() in ("1", "true", "yes", "y", "x")


_FIELDS = ("name", "group", "value", "role", "character", "effect", "flavor", "number", "notes", "version", "back_mode")
_BOUND = ("name", "character", "role", "value", "effect", "flavor", "number", "group")


def _signature(project, c):
    return (tuple(getattr(c, k) for k in CSV_FIELDS), card_total_quantity(c), tuple(sorted(c.custom.items())),
            tuple((v.label, v.quantity) for v in c.variants), tuple(_layer_value(c, l) for _, l in _text_layers(project, c)))


def _new_card(project, deck, name, custom):
    """A card made from a new spreadsheet row: it gets the same generated layout as 'Import data'."""
    from .importer import accent_for, generated_front
    c = Card(name=name); c.custom.update(custom)
    d = generated_front(c, accent_for(c), list(c.custom))
    project.data.designs[d.id] = d; c.front = d.id
    return c


def apply_rows(project, deck, rows, update_existing=True, create_missing=True):
    """Apply a header+rows table (as written by deck_rows) to a deck, so an edited export can be uploaded as it is.
    Cards match by id, then by name; rows that match nothing become new cards (with a generated layout).
    Cells are written as they are, including empty ones (an empty effect clears the effect); columns that are absent are left alone.
    Returns (updated, created, errors, unchanged)."""
    if not rows: return 0, 0, [], 0
    head = [str(h).strip() for h in rows[0]]
    by_id = {c.id: c for c in deck.cards}; by_name = {c.name.lower(): c for c in deck.cards}
    upd = cre = same = 0; errors = []
    for n, raw in enumerate(rows[1:], start=2):
        if not any(str(v).strip() for v in raw): continue
        row = {h: (raw[i] if i < len(raw) else "") for i, h in enumerate(head)}
        low = {h.lower(): v for h, v in row.items() if not h.lower().startswith((LAYER_PREFIX, CUSTOM_PREFIX))}
        custom = {h[len(CUSTOM_PREFIX):]: v for h, v in row.items() if h.lower().startswith(CUSTOM_PREFIX) and v != ""}
        name = low.get("name", "").strip()
        c = by_id.get(low.get("id", "").strip()) or (by_name.get(name.lower()) if name else None)
        new = c is None
        if new:
            if not create_missing: continue
            if not name: errors.append(f"{deck.name} row {n}: no name"); continue
            c = _new_card(project, deck, name, custom)
        elif not update_existing: continue
        before = None if new else _signature(project, c)
        try:
            for k in _FIELDS:
                if k not in low: continue
                if k in ("name", "version", "back_mode") and low[k].strip() == "": continue
                setattr(c, k, low[k] if k != "name" else low[k].strip())
            if "variants" in low and c.variants:
                for part in low["variants"].split(";"):
                    if "=" not in part: continue
                    lab, q = part.rsplit("=", 1)
                    for v in c.variants:
                        if v.label.strip().lower() == lab.strip().lower(): v.quantity = max(0, int(float(q)))
            if low.get("quantity", "") != "":
                q = int(float(low["quantity"]))
                if q < 0: raise ValueError("negative quantity")
                if c.variants:
                    diff = q - card_total_quantity(c)
                    if diff: c.variants[0].quantity = max(0, c.variants[0].quantity + diff)
                else: c.quantity = q
            for k in ("width", "height", "radius"):
                if low.get(k, "") != "": setattr(c, k, float(low[k]))
            if low.get("enabled", "") != "": c.enabled = _norm_bool(low["enabled"])
            for h, v in row.items():
                k = h[len(CUSTOM_PREFIX):]
                if h.lower().startswith(CUSTOM_PREFIX) and (v != "" or k in c.custom): c.custom[k] = v
            layers = dict(_text_layers(project, c))
            for h, v in row.items():
                if not h.lower().startswith(LAYER_PREFIX): continue
                l = layers.get(LAYER_PREFIX + h[len(LAYER_PREFIX):])
                if l is None or v == _layer_value(c, l): continue       # unchanged, or this card has no such layer
                b = l.props.get("binding", "")
                if b.startswith("custom:"): c.custom[b[7:]] = v
                elif b in _BOUND: setattr(c, b, v)
                elif not b: l.props["text"] = v
        except ValueError as e:
            errors.append(f"{deck.name} row {n}: {e}"); continue
        if new: deck.cards.append(c); cre += 1
        elif _signature(project, c) != before: upd += 1
        else: same += 1
    project.touch()
    return upd, cre, errors, same


def import_workbook(project, path, update_existing=True, create_missing=True):
    """Upload an (edited) export: each worksheet goes to the deck of the same name, and a worksheet with a new name becomes a new deck.
    Returns (updated, created, errors, {sheet: deck name}, new deck names, unchanged)."""
    from .model import Deck
    used = set(); by_sheet = {}
    for d in project.data.decks: by_sheet[_sheet_name(d.name, used).lower()] = d
    tu = tc = ts = 0; errs = []; matched = {}; made = []
    for name, rows in read_xlsx(path):
        d = by_sheet.get(name.strip().lower()) or next((x for x in project.data.decks if x.name.strip().lower() == name.strip().lower()), None)
        if d is None:
            if not create_missing or not rows: errs.append(f"sheet '{name}': no deck with this name - skipped"); continue
            d = Deck(name=name.strip()); project.data.decks.append(d); made.append(d.name); by_sheet[name.strip().lower()] = d
        matched[name] = d.name
        u, c, e, s = apply_rows(project, d, rows, update_existing, create_missing)
        tu += u; tc += c; ts += s; errs += e
    return tu, tc, errs, matched, made, ts
