"""Parametric card-box inserts: flat patterns (cut, fold and glue-guide lines) for paper or thin board.

The tray insert holds N stacks of sleeved cards lying flat side by side:

* one tray, cut from a single sheet as a cross-shaped net: floor, four walls, and four corner tabs that are
  glued to the inside of the long walls,
* (N-1) dividers, each made of two identical pieces glued back to back (every piece has a foot flap that is
  glued to the tray floor),
* an optional finger scoop in the long side walls at every stack.

Every fold is a "valley" fold when the sheet lies with its INSIDE face up, so all fold lines can be scored from
the same side (or perforated). Units are millimetres. Y points down (screen convention); the DXF writer converts.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field, fields

SLEEVE_PRESETS = {"Standard TCG sleeve (66 x 91)": (66.0, 91.0), "Japanese small sleeve (62 x 89)": (62.0, 89.0),
                  "Mini European sleeve (46 x 71)": (46.0, 71.0), "Custom": (66.0, 91.0)}
SHEET_PRESETS = {"A4": (210.0, 297.0), "A3": (297.0, 420.0), "US Letter": (215.9, 279.4), "Custom": (210.0, 297.0)}


@dataclass
class InsertSpec:
    name: str = "Card insert"
    sleeve_name: str = "Standard TCG sleeve (66 x 91)"
    sleeve_w: float = 66.0            # sleeved card, outside size
    sleeve_h: float = 91.0
    slack: float = 1.0                # free space per side around the sleeves
    labels: list = field(default_factory=lambda: ["Main deck", "Side deck"])
    counts: list = field(default_factory=lambda: [68, 58])
    card_mm: float = 0.5              # thickness of one sleeved card
    paper_t: float = 0.30             # thickness of the paper / board
    height: float = 44.0              # wall height
    max_height: float = 45.0          # the insert must not be taller than this
    divider_drop: float = 3.0         # dividers are this much lower than the walls
    foot: float = 6.0                 # divider foot flap glued to the floor
    tab_w: float = 12.0               # corner glue tab width
    notch_r: float = 16.0             # finger scoop radius (0 = none)
    notch_ends: str = "both"          # both long walls | one | none
    fold_style: str = "score"         # score | perforate
    perf_cut: float = 3.0
    perf_gap: float = 1.2
    sheet_name: str = "A4"
    sheet_w: float = 210.0
    sheet_h: float = 297.0
    sheet_margin: float = 6.0
    part_gap: float = 3.0

    @property
    def n(self): return max(1, min(6, len(self.counts)))

    @staticmethod
    def from_dict(d: dict) -> "InsertSpec":
        names = {f.name for f in fields(InsertSpec)}
        s = InsertSpec(**{k: v for k, v in (d or {}).items() if k in names})
        s.counts = [max(0, int(c)) for c in s.counts] or [0]
        s.labels = (list(s.labels) + [""] * len(s.counts))[:len(s.counts)]
        return s

    def to_dict(self): return asdict(self)


@dataclass
class Part:
    name: str
    cut: list                      # closed polylines [(x, y), ...]
    fold: list                     # segments ((x0, y0), (x1, y1))
    guide: list = field(default_factory=list)
    w: float = 0.0
    h: float = 0.0
    label: str = ""


@dataclass
class Placed:
    part: Part
    x: float
    y: float
    rot: int                       # 0 or 90 (degrees, clockwise on screen)

    def tf(self, p):
        x, y = p
        if self.rot: x, y = self.part.h - y, x
        return (x + self.x, y + self.y)

    @property
    def size(self): return (self.part.h, self.part.w) if self.rot else (self.part.w, self.part.h)


@dataclass
class Sheet:
    w: float
    h: float
    items: list = field(default_factory=list)

    def cut(self): return [[it.tf(p) for p in poly] for it in self.items for poly in it.part.cut]
    def fold(self): return [(it.tf(a), it.tf(b)) for it in self.items for a, b in it.part.fold]
    def guide(self): return [(it.tf(a), it.tf(b)) for it in self.items for a, b in it.part.guide]


@dataclass
class Design:
    spec: InsertSpec
    sheets: list
    dims: dict
    warnings: list                 # (level, text)  level: error | warning | info
    steps: list


def _bounds(polys, segs=()):
    xs = [p[0] for poly in polys for p in poly] + [p[0] for s in segs for p in s]
    ys = [p[1] for poly in polys for p in poly] + [p[1] for s in segs for p in s]
    return min(xs), min(ys), max(xs), max(ys)


def _normalise(name, cut, fold, guide=(), label=""):
    x0, y0, x1, y1 = _bounds(cut, list(fold) + list(guide))
    mv = lambda p: (p[0] - x0, p[1] - y0)
    return Part(name, [[mv(p) for p in poly] for poly in cut], [(mv(a), mv(b)) for a, b in fold],
                [(mv(a), mv(b)) for a, b in guide], x1 - x0, y1 - y0, label)


def _edge(x, y0, y1, step, inward, centres, r, seg=14):
    """Points along a vertical edge from y0 to y1 (exclusive of y0), with a semicircular scoop at every centre."""
    pts = []
    for yc in (sorted(centres) if step > 0 else sorted(centres, reverse=True)):
        for i in range(seg + 1):
            th = math.radians(-90 + 180 * i / seg)
            pts.append((x + inward * r * math.cos(th), yc + step * r * math.sin(th)))
    pts.append((x, y1))
    return pts


def tray_part(s: InsertSpec, Fx, Fy, centres) -> Part:
    H = s.height; tw = min(s.tab_w, H - 2.0)
    Wi = s.sleeve_w + 2 * s.slack
    r = min(s.notch_r, Wi / 2 - 4.0, H - 8.0)
    notch = r >= 4.0 and s.notch_ends != "none"
    cr = list(centres) if notch else []
    cl = (list(centres) if s.notch_ends == "both" else []) if notch else []
    pts = [(0, -H), (Fx, -H), (Fx, 0)]
    pts += [(Fx + 0.4, 0), (Fx + 1.6, -tw), (Fx + H - 2.6, -tw), (Fx + H - 0.8, 0), (Fx + H, 0)]
    pts += _edge(Fx + H, 0, Fy, +1, -1, cr, r)
    pts += [(Fx + H - 0.8, Fy), (Fx + H - 2.6, Fy + tw), (Fx + 1.6, Fy + tw), (Fx + 0.4, Fy), (Fx, Fy)]
    pts += [(Fx, Fy + H), (0, Fy + H), (0, Fy)]
    pts += [(-0.4, Fy), (-1.6, Fy + tw), (-(H - 2.6), Fy + tw), (-(H - 0.8), Fy), (-H, Fy)]
    pts += _edge(-H, Fy, 0, -1, +1, cl, r)
    pts += [(-(H - 0.8), 0), (-(H - 2.6), -tw), (-1.6, -tw), (-0.4, 0), (0, 0)]
    fold = [((0, 0), (Fx, 0)), ((0, Fy), (Fx, Fy)), ((0, 0), (0, Fy)), ((Fx, 0), (Fx, Fy)),
            ((Fx + 0.4, 0), (Fx + H - 0.8, 0)), ((Fx + 0.4, Fy), (Fx + H - 0.8, Fy)),
            ((-0.4, 0), (-(H - 0.8), 0)), ((-0.4, Fy), (-(H - 0.8), Fy))]
    guide = []
    n = len(centres)
    Dl = Fx - 0.6; xs = (Fx - Dl) / 2; d = 2 * s.paper_t + 0.4
    for k in range(n - 1):
        gc = (centres[k] + centres[k + 1]) / 2
        for ya, yb in ((gc - d / 2 - s.foot, gc - d / 2), (gc + d / 2, gc + d / 2 + s.foot)):
            q = [(xs, ya), (xs + Dl, ya), (xs + Dl, yb), (xs, yb)]
            guide += [(q[i], q[(i + 1) % 4]) for i in range(4)]
    return _normalise("Tray", [pts], fold, guide, "Tray (floor in the middle)")


def divider_part(s: InsertSpec, Dl) -> Part:
    dh = s.height - s.divider_drop; fl = s.foot; c = min(2.0, fl / 2)
    pts = [(0, 0), (Dl, 0), (Dl, dh + fl - c), (Dl - c, dh + fl), (c, dh + fl), (0, dh + fl - c)]
    return _normalise("Divider piece", [pts], [((0, dh), (Dl, dh))], (), "Divider piece (make 2 per divider)")


def perforate(seg, cut, gap):
    (x0, y0), (x1, y1) = seg
    L = math.hypot(x1 - x0, y1 - y0)
    if L <= cut: return [seg]
    n = max(1, round((L + gap) / (cut + gap)))
    c = (L - (n - 1) * gap) / n                       # equal dashes, equal gaps, dashes at both ends
    out = []; t = 0.0
    for _ in range(n):
        a, b = t / L, (t + c) / L
        out.append(((x0 + (x1 - x0) * a, y0 + (y1 - y0) * a), (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)))
        t += c + gap
    return out


def pack(items, W, H, margin, gap):
    """Shelf packing of (part, copies) with 90-degree rotation. Returns (sheets, unplaceable part names)."""
    uw, uh = W - 2 * margin, H - 2 * margin
    jobs = sorted([p for p, n in items for _ in range(n)], key=lambda p: -max(p.w, p.h) * min(p.w, p.h))
    sheets, state, bad = [], [], []
    for part in jobs:
        placed = False
        for si in range(len(sheets) + 1):
            if si == len(sheets):
                sheets.append(Sheet(W, H)); state.append({"shelves": [], "y": 0.0})
            st = state[si]
            for rot in (0, 90):
                ow, oh = (part.h, part.w) if rot else (part.w, part.h)
                for sh in st["shelves"]:
                    if oh <= sh["h"] + 1e-9 and sh["x"] + ow <= uw + 1e-9:
                        sheets[si].items.append(Placed(part, margin + sh["x"], margin + sh["y"], rot)); sh["x"] += ow + gap; placed = True; break
                if placed: break
            if not placed:
                for rot in (0, 90):
                    ow, oh = (part.h, part.w) if rot else (part.w, part.h)
                    if ow <= uw + 1e-9 and st["y"] + oh <= uh + 1e-9:
                        st["shelves"].append({"y": st["y"], "h": oh, "x": ow + gap}); sheets[si].items.append(Placed(part, margin, margin + st["y"], rot))
                        st["y"] += oh + gap; placed = True; break
            if placed: break
            if not sheets[si].items:                  # an empty sheet could not take it either
                sheets.pop(); state.pop(); bad.append(part.name); break
    return [s for s in sheets if s.items], bad


def design(s: InsertSpec) -> Design:
    n, t = s.n, s.paper_t
    Wi, Li = s.sleeve_w + 2 * s.slack, s.sleeve_h + 2 * s.slack
    d = 2 * t + 0.4                                    # gap between stacks = the folded divider
    Fx, Fy = Li, n * Wi + (n - 1) * d
    centres = [k * (Wi + d) + Wi / 2 for k in range(n)]
    Dl = Fx - 0.6
    parts = [(tray_part(s, Fx, Fy, centres), 1)]
    if n > 1: parts.append((divider_part(s, Dl), 2 * (n - 1)))
    if s.fold_style == "perforate":
        parts = [(Part(p.name, p.cut, [x for sg in p.fold for x in perforate(sg, s.perf_cut, s.perf_gap)], p.guide, p.w, p.h, p.label), c) for p, c in parts]
    sheets, bad = pack(parts, s.sheet_w, s.sheet_h, s.sheet_margin, s.part_gap)
    warn = []
    for nm in bad:
        warn.append(("error", f"“{nm}” is larger than the sheet ({s.sheet_w:g} x {s.sheet_h:g} mm with {s.sheet_margin:g} mm margins). Use a larger sheet, fewer stacks, or a lower wall height."))
    inner_depth = s.height - t
    for k, (c, lab) in enumerate(zip(s.counts, s.labels)):
        st = c * s.card_mm; name = lab or f"Stack {k + 1}"
        if st > inner_depth:
            warn.append(("error", f"{name}: {c} cards are {st:.1f} mm tall but the inside is only {inner_depth:.1f} mm deep. Fewer cards, thinner sleeves, or a taller wall."))
        elif inner_depth - st < 3.0:
            warn.append(("warning", f"{name}: only {inner_depth - st:.1f} mm of wall above {c} cards (about {st:.1f} mm). Cards may be hard to pick up and will not stay put if the box is shaken."))
    if s.height + t > s.max_height + 1e-9:
        warn.append(("error", f"Insert height {s.height + t:.1f} mm is over the {s.max_height:g} mm limit."))
    if s.slack < t + 0.5:
        warn.append(("warning", f"Slack of {s.slack:g} mm per side is tight: the corner tabs add {t:g} mm inside the short end walls. Use at least {t + 0.5:.1f} mm."))
    r = min(s.notch_r, Wi / 2 - 4.0, s.height - 8.0)
    if s.notch_r > 0 and s.notch_ends != "none" and r < s.notch_r:
        warn.append(("info", f"Finger scoop radius reduced from {s.notch_r:g} to {max(r, 0):.1f} mm to fit the stack width and wall height." if r >= 4 else "Finger scoops left out: the walls or stacks are too small for them."))
    if s.fold_style == "score":
        warn.append(("info", "Scoring: put the paper in with its INSIDE face up. Every fold is then a valley fold towards you."))
    warn.append(("info", "The 250 g paper settings (blade depth, force, passes) are starting points only. Cut a small test piece first; this has not been tested on your machine."))
    maxc = max(0, int((inner_depth - 3.0) // s.card_mm)) if s.card_mm > 0 else 0
    dims = {"inner": (Wi, Li), "stack_gap": d, "tray_inner": (Fx, Fy), "outer": (Fx + 2 * t, Fy + 2 * t), "height": s.height + t, "wall": s.height,
            "divider_len": Dl, "divider_h": s.height - s.divider_drop, "max_cards_each": maxc,
            "stacks": [(lab or f"Stack {k + 1}", c, c * s.card_mm) for k, (c, lab) in enumerate(zip(s.counts, s.labels))],
            "sheets": len(sheets), "net": (parts[0][0].w, parts[0][0].h)}
    steps = assembly_steps(s, dims)
    return Design(s, sheets, dims, warn, steps)


def assembly_steps(s: InsertSpec, dims) -> list:
    n = s.n; t = [f"Cut {dims['sheets']} sheet(s) of {s.sheet_name if s.sheet_name != 'Custom' else 'custom'} paper ({s.paper_t * 1000:.0f} µm, about 250 g/m²).",
                  "Fold every fold line as a valley fold, inside face up: the four walls up, then the four small corner tabs."]
    t += [f"Glue each corner tab (they sit on the two long walls) to the INSIDE of the short end wall next to it, then hold until dry. Square the box as it dries.",
          f"The tray is {dims['outer'][0]:.1f} x {dims['outer'][1]:.1f} x {dims['height']:.1f} mm outside."]
    if n > 1:
        t += [f"Dividers ({n - 1}): for each, take two divider pieces, fold the foot flap on each, and glue the two pieces back to back with the feet pointing opposite ways. Press flat.",
              "Glue the feet to the tray floor inside the grey guide rectangles (cut the sheet so guides are not cut; they are drawn only in the PDF/SVG). The divider stands in the 1 mm gap between two stacks."]
    t += [f"Drop in the sleeved cards: {', '.join(f'{lab} ({c})' for lab, c, _ in dims['stacks'])}."]
    return t


# ------------------------------------------------------------------------------ exports

def _f(v): return ("%.4f" % v).rstrip("0").rstrip(".") if abs(v) > 1e-9 else "0"


def layers_of(sheet: Sheet, spec: InsertSpec, guides=False):
    """{layer: [segment, ...]} for one sheet, segments ((x0, y0), (x1, y1))."""
    cut = []
    for poly in sheet.cut():
        cut += [(poly[i], poly[(i + 1) % len(poly)]) for i in range(len(poly))]
    out = {"CUT": cut}
    out["PERF" if spec.fold_style == "perforate" else "SCORE"] = sheet.fold()
    if guides: out["GUIDE"] = sheet.guide()
    return out


_DXF_COLOURS = {"CUT": 1, "PERF": 1, "SCORE": 5, "GUIDE": 8}


def sheet_dxf(sheet: Sheet, spec: InsertSpec, guides=False) -> str:
    """R12 ASCII DXF in the same convention as the card cut files: Silhouette Studio (DXF import 'As-is') puts the origin at the page's
    top-left and reads y downwards as negative values."""
    ls = layers_of(sheet, spec, guides)
    o = []
    pair = lambda c, v: o.append(f"{c}\n{v}")
    pair(0, "SECTION"); pair(2, "HEADER"); pair(9, "$ACADVER"); pair(1, "AC1009"); pair(9, "$INSUNITS"); pair(70, 4); pair(9, "$MEASUREMENT"); pair(70, 1); pair(0, "ENDSEC")
    pair(0, "SECTION"); pair(2, "TABLES"); pair(0, "TABLE"); pair(2, "LAYER"); pair(70, len(ls))
    for name in ls:
        pair(0, "LAYER"); pair(2, name); pair(70, 0); pair(62, _DXF_COLOURS[name]); pair(6, "CONTINUOUS")
    pair(0, "ENDTAB"); pair(0, "ENDSEC"); pair(0, "SECTION"); pair(2, "ENTITIES")
    for name, segs in ls.items():
        for (x0, y0), (x1, y1) in segs:
            pair(0, "LINE"); pair(8, name)
            pair(10, "%.5f" % x0); pair(20, "%.5f" % -y0); pair(30, "0.0"); pair(11, "%.5f" % x1); pair(21, "%.5f" % -y1); pair(31, "0.0")
    pair(0, "ENDSEC"); pair(0, "EOF")
    return "\n".join(o) + "\n"


def sheet_svg(sheet: Sheet, spec: InsertSpec, guides=True) -> str:
    ls = layers_of(sheet, spec, guides)
    style = {"CUT": ("#ff0000", ""), "SCORE": ("#0000ff", ' stroke-dasharray="3 1.5"'), "PERF": ("#ff0000", ""), "GUIDE": ("#999999", ' stroke-dasharray="1 1.5"')}
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(sheet.w)}mm" height="{_f(sheet.h)}mm" viewBox="0 0 {_f(sheet.w)} {_f(sheet.h)}">']
    for name, segs in ls.items():
        col, dash = style[name]
        out.append(f'<g id="{name.lower()}" fill="none" stroke="{col}" stroke-width="0.15"{dash}>')
        out.append('<path d="' + "".join(f"M{_f(a[0])} {_f(a[1])}L{_f(b[0])} {_f(b[1])}" for a, b in segs) + '"/>')
        out.append("</g>")
    out.append("</svg>")
    return "\n".join(out)


def export_files(des: Design, folder, formats=("dxf", "svg"), guides_in_dxf=False) -> list:
    import os
    os.makedirs(folder, exist_ok=True)
    base = "".join(c if c.isalnum() or c in "-_ " else "_" for c in des.spec.name).strip() or "insert"
    out = []
    for i, sh in enumerate(des.sheets, 1):
        if "dxf" in formats:
            p = os.path.join(folder, f"{base}_sheet{i}.dxf"); open(p, "w", newline="\n").write(sheet_dxf(sh, des.spec, guides_in_dxf)); out.append(p)
        if "svg" in formats:
            p = os.path.join(folder, f"{base}_sheet{i}.svg"); open(p, "w", encoding="utf-8", newline="\n").write(sheet_svg(sh, des.spec, True)); out.append(p)
    p = os.path.join(folder, f"{base}_instructions.txt")
    open(p, "w", encoding="utf-8").write(instructions_text(des)); out.append(p)
    return out


def instructions_text(des: Design) -> str:
    if isinstance(des.spec, BoxSpec): return box_instructions(des)
    s, dm = des.spec, des.dims
    L = [f"{s.name} - card insert for {s.n} stack(s) of sleeved cards", "",
         f"Sleeve {s.sleeve_w:g} x {s.sleeve_h:g} mm, slack {s.slack:g} mm per side. Inside of each stack space: {dm['inner'][0]:.1f} x {dm['inner'][1]:.1f} mm.",
         f"Tray outside: {dm['outer'][0]:.1f} x {dm['outer'][1]:.1f} x {dm['height']:.1f} mm (limit {s.max_height:g} mm). Flat pattern {dm['net'][0]:.0f} x {dm['net'][1]:.0f} mm.", ""]
    for lab, c, h in dm["stacks"]: L.append(f"  {lab}: {c} cards = about {h:.1f} mm of {dm['wall'] - s.paper_t:.1f} mm")
    L += ["", "SILHOUETTE STUDIO (not verified on hardware by this application)",
          "1. File > Open the sheet's .dxf (DXF import: As-is). Red lines (CUT) = cut." + (" Blue lines (SCORE) = scoring tool, or set them to a very light cut." if s.fold_style == "score" else " Red dashed lines (PERF) are the perforated folds: they cut with the same blade."),
          "2. Put the sheet on the mat with the INSIDE face up. Material: card stock about 250 g; start with the 'Cardstock, Plain' settings and test on a scrap.",
          "3. Do not cut the grey GUIDE lines (they are only in the SVG and PDF, as a gluing reference).", "", "ASSEMBLY"]
    L += [f"{i}. {t}" for i, t in enumerate(des.steps, 1)]
    L += ["", "CHECKS"] + [f"- [{lv}] {tx}" for lv, tx in des.warnings]
    return "\n".join(L) + "\n"


def export_pdf(des: Design, path):
    """One page per sheet at 1:1 scale (print on plain paper to check the pattern or cut by hand)."""
    import os
    from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
    from PySide6.QtGui import QColor, QFont, QPageSize, QPainter, QPdfWriter, QPen
    from .printexport import patch_mediabox
    tmp = str(path) + ".part"
    w = QPdfWriter(tmp); w.setResolution(600); w.setTitle(des.spec.name)
    first = des.sheets[0]
    w.setPageSize(QPageSize(QSizeF(first.w, first.h), QPageSize.Millimeter)); w.setPageMargins(QMarginsF(0, 0, 0, 0))
    p = QPainter(w); k = 600 / 25.4
    styles = {"CUT": ("#d00000", 0.25, Qt.SolidLine), "PERF": ("#d00000", 0.25, Qt.SolidLine), "SCORE": ("#0030d0", 0.2, Qt.DashLine), "GUIDE": ("#999999", 0.15, Qt.DotLine)}
    for i, sh in enumerate(des.sheets):
        if i: w.newPage()
        p.resetTransform(); p.scale(k, k)
        for name, segs in layers_of(sh, des.spec, True).items():
            col, width, st = styles[name]
            pen = QPen(QColor(col), width); pen.setStyle(st); p.setPen(pen)
            for (x0, y0), (x1, y1) in segs: p.drawLine(QPointF(x0, y0), QPointF(x1, y1))
        p.setPen(QColor("#555555")); f = QFont("Segoe UI"); f.setPixelSize(10); p.setFont(f)
        p.drawText(QRectF(6, sh.h - 5, sh.w - 12, 4), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{des.spec.name} - sheet {i + 1}/{len(des.sheets)} - print at 100% (actual size).  Red = cut, blue dashed = fold, grey dotted = glue guide")
        f2 = QFont("Segoe UI"); f2.setPixelSize(9); p.setFont(f2)
        for it in sh.items:
            cx, cy = it.tf((it.part.w / 2, it.part.h / 2))
            p.drawText(QRectF(cx - 40, cy - 3, 80, 6), Qt.AlignCenter, it.part.label)
    p.end(); patch_mediabox(tmp, first.w, first.h)
    os.replace(tmp, path)
    return len(des.sheets)


# ------------------------------------------------------------------------------ lidded box (base + slip-on lid)

@dataclass
class BoxSpec:
    """A two-piece box: a tray (base) and a lid that slips over it like a shoe box. Sized around whatever it must hold."""
    name: str = "Lidded box"
    content_w: float = 93.6           # what goes inside, outside size (e.g. the card tray insert)
    content_l: float = 137.6
    content_h: float = 44.3
    around: float = 0.6               # free space per side between contents and base walls
    lid_depth: float = 20.0           # how far the lid skirt reaches down over the base
    lid_play: float = 0.5             # free space per side between base outside and lid inside
    top_room: float = 1.0             # free space above the contents
    paper_t: float = 0.30
    tab_w: float = 12.0
    fold_style: str = "score"
    perf_cut: float = 3.0
    perf_gap: float = 1.2
    sheet_name: str = "A4"
    sheet_w: float = 210.0
    sheet_h: float = 297.0
    sheet_margin: float = 6.0
    part_gap: float = 3.0
    kind: str = "box"

    @property
    def n(self): return 1

    @staticmethod
    def from_dict(d: dict) -> "BoxSpec":
        names = {f.name for f in fields(BoxSpec)}
        return BoxSpec(**{k: v for k, v in (d or {}).items() if k in names})

    def to_dict(self): return asdict(self)


def box_design(b: BoxSpec) -> Design:
    from dataclasses import replace
    t = b.paper_t
    a, c = sorted((b.content_w, b.content_l))
    Fx, Fy = a + 2 * b.around, c + 2 * b.around + 2 * t          # tabs inside the short end walls take t at each end
    Hb = b.content_h + b.top_room + t                              # base wall height
    Hl = b.lid_depth
    Lx, Ly = Fx + 2 * t + 2 * b.lid_play, Fy + 2 * t + 2 * b.lid_play + 2 * t
    proto = InsertSpec(paper_t=t, tab_w=b.tab_w, notch_ends="none", notch_r=0.0)
    base = tray_part(replace(proto, height=Hb), Fx, Fy, [])
    lid = tray_part(replace(proto, height=Hl), Lx, Ly, [])
    base.label, lid.label = "Base", "Lid (the slip-on cover)"
    base.name, lid.name = "Base", "Lid"
    parts = [(base, 1), (lid, 1)]
    if b.fold_style == "perforate":
        parts = [(Part(p.name, p.cut, [x for sg in p.fold for x in perforate(sg, b.perf_cut, b.perf_gap)], p.guide, p.w, p.h, p.label), n) for p, n in parts]
    sheets, bad = pack(parts, b.sheet_w, b.sheet_h, b.sheet_margin, b.part_gap)
    warn = [("error", f"The {nm.lower()} pattern is larger than the sheet ({b.sheet_w:g} x {b.sheet_h:g} mm with {b.sheet_margin:g} mm margins). Use a larger sheet.") for nm in bad]
    total_h = Hb + t
    overlap = Hl - t
    if overlap > Hb:
        warn.append(("error", f"The lid skirt ({Hl:g} mm) is deeper than the base walls ({Hb:.1f} mm). Make the lid shallower."))
    elif overlap < 8:
        warn.append(("warning", f"The lid only overlaps the base by {overlap:.1f} mm. It may slip off sideways; 12 mm or more holds better."))
    if b.lid_play < t * 0.5:
        warn.append(("warning", f"A lid play of {b.lid_play:g} mm per side is very tight for {t:g} mm paper and the corner folds. 0.5 mm is a good start."))
    warn.append(("info", f"Closed, the box is {Lx + 2 * t:.1f} x {Ly:.1f} x {total_h:.1f} mm outside (measured on the lid)."))
    if b.fold_style == "score":
        warn.append(("info", "Scoring: put the paper in with its INSIDE face up. Every fold is then a valley fold towards you."))
    warn.append(("info", "The 250 g paper settings (blade depth, force, passes) are starting points only. Cut a small test piece first; this has not been tested on your machine."))
    dims = {"inner": (Fx, Fy - 2 * t), "outer": (Lx + 2 * t, Ly + 2 * t - 2 * t), "base_outer": (Fx + 2 * t, Fy + 2 * t), "base_h": Hb, "lid_h": Hl, "height": total_h,
            "lid_overlap": overlap, "sheets": len(sheets), "net": (base.w, base.h), "lid_net": (lid.w, lid.h), "stacks": []}
    steps = [f"Cut {len(sheets)} sheet(s) of {b.sheet_name if b.sheet_name != 'Custom' else 'custom'} paper (about 250 g/m2).",
             "Fold every fold line as a valley fold, inside face up: the four walls up, then the four small corner tabs.",
             "Base and lid are built the same way. For each: glue each corner tab (they sit on the two long walls) to the INSIDE of the short end wall next to it and hold until dry. Square the box as it dries.",
             "Dry-fit: the lid should slide over the base with a little play. If it is too tight, sand the base walls lightly or remake the lid with more lid play; if loose, use less.",
             f"Put the contents ({b.content_w:g} x {b.content_l:g} x {b.content_h:g} mm) into the base and slide the lid on."]
    return Design(b, sheets, dims, warn, steps)


def box_instructions(des: Design) -> str:
    b, dm = des.spec, des.dims
    L = [f"{b.name} - two-piece box (base + slip-on lid)", "",
         f"Holds {b.content_w:g} x {b.content_l:g} x {b.content_h:g} mm. Base inside {dm['inner'][0]:.1f} x {dm['inner'][1]:.1f} mm, walls {dm['base_h']:.1f} mm; lid skirt {dm['lid_h']:g} mm.",
         f"Closed height {dm['height']:.1f} mm. Flat patterns: base {dm['net'][0]:.0f} x {dm['net'][1]:.0f} mm, lid {dm['lid_net'][0]:.0f} x {dm['lid_net'][1]:.0f} mm.", "",
         "SILHOUETTE STUDIO (not verified on hardware by this application)",
         "1. File > Open the sheet's .dxf (DXF import: As-is). Red lines (CUT) = cut." + (" Blue lines (SCORE) = scoring tool, or set them to a very light cut." if b.fold_style == "score" else " Red dashed lines (PERF) are the perforated folds: they cut with the same blade."),
         "2. Put the sheet on the mat with the INSIDE face up. Material: card stock about 250 g; start with the 'Cardstock, Plain' settings and test on a scrap.", "", "ASSEMBLY"]
    L += [f"{i}. {t}" for i, t in enumerate(des.steps, 1)]
    L += ["", "CHECKS"] + [f"- [{lv}] {tx}" for lv, tx in des.warnings]
    return "\n".join(L) + "\n"


# ------------------------------------------------------------------------------ geometry checks (used by tests and the UI)

def polygon_is_simple(pts, eps=1e-9) -> bool:
    n = len(pts)

    def ccw(a, b, c): return (c[1] - a[1]) * (b[0] - a[0]) - (b[1] - a[1]) * (c[0] - a[0])

    def cross(a, b, c, d):
        d1, d2, d3, d4 = ccw(a, b, c), ccw(a, b, d), ccw(c, d, a), ccw(c, d, b)
        return d1 * d2 < -eps and d3 * d4 < -eps
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1: continue
            if cross(a, b, pts[j], pts[(j + 1) % n]): return False
    return True


def polygon_area(pts):
    return abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))) / 2
