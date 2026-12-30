"""Deterministic sheet layout engine. Front layout is authoritative: backs and cut paths derive from it."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .geometry import Rect, rotated_size
from .model import PlotterProfile, PrintSettings


@dataclass
class Placement:
    seq: int            # position in the job order (0-based)
    sheet: int          # 0-based sheet number
    slot: int
    inst: object
    x: float            # top-left of the placed TRIM rectangle on the sheet (after rotation)
    y: float
    w: float            # placed trim size (after rotation)
    h: float
    rot: int            # clockwise rotation of the card on the sheet: 0/90/180/270
    radius: float

    @property
    def rect(self): return Rect(self.x, self.y, self.w, self.h)


@dataclass
class Sheet:
    index: int
    placements: list = field(default_factory=list)


@dataclass
class LayoutResult:
    sheet_w: float
    sheet_h: float
    orientation: str
    sheets: list
    exclusions: list           # Rects the cards must avoid (registration marks)
    marks: list                # registration mark dicts (see registration_geometry)
    mark_length: float
    printable: Rect
    warnings: list = field(default_factory=list)
    cards_per_sheet: int = 0
    utilization: float = 0.0

    @property
    def total_sheets(self): return len(self.sheets)

    @property
    def total_cards(self): return sum(len(s.placements) for s in self.sheets)


def registration_geometry(plotter: PlotterProfile | None, W, H, length=None):
    """Return (marks, exclusion rects). A mark's corner point sits `inset` from both paper edges and its
    arms extend inward by `length`. Exclusion zones cover the corner squares only, not whole edge bands."""
    if plotter is None or plotter.registration == "none":
        return [], []
    L = plotter.mark_length if length is None else length
    t = plotter.mark_thickness
    ins = plotter.mark_inset
    corners = {"tl": (ins, ins, 1, 1), "tr": (W - ins, ins, -1, 1), "bl": (ins, H - ins, 1, -1), "br": (W - ins, H - ins, -1, -1)}
    use = ["tl", "tr", "bl", "br"] if plotter.registration == "four_L" else ["tl", "tr", "bl"]
    marks, excl = [], []
    for c in use:
        x, y, sx, sy = corners[c]
        kind = "square" if (plotter.registration == "three_L" and c == "tl") else "L"
        marks.append({"kind": kind, "corner": c, "x": x, "y": y, "sx": sx, "sy": sy, "length": L, "thickness": t})
        reach = ins + max(L, 5.0 if kind == "square" else L) + t / 2 + plotter.mark_clearance
        if c == "tl": ex = Rect(0, 0, reach, reach)
        elif c == "tr": ex = Rect(W - reach, 0, reach, reach)
        elif c == "bl": ex = Rect(0, H - reach, reach, reach)
        else: ex = Rect(W - reach, H - reach, reach, reach)
        excl.append(ex)
    return marks, excl


def effective_spacing(s: PrintSettings):
    """(margin_x, margin_y, gutter) the layout actually uses. Silhouette Print & Cut: the trim rectangle keeps the bleed inside the
    usable area (margin + bleed) and neighbouring bleeds never overlap (gutter >= 2 x bleed)."""
    if s.cut_mode == "studio_pc":
        b = max(0.0, s.bleed)
        # Studio only cuts lines INSIDE the rectangle spanned by its four registration marks (lines outside are greyed out and skipped),
        # so the trim outline keeps inside the marks (+0.5 mm safety). Bleed may extend past them: it is printed, not cut.
        return s.pc_margin_x + 0.5, s.pc_margin_y + b, max(s.gutter, 2 * b)
    return s.margin, s.margin, s.gutter


def studio_zones(W, H, s: PrintSettings):
    """Areas Silhouette Studio reserves when registration marks are on (hatched in Studio, measured in Studio 4 with the defaults
    inset 15.88 mm / arm 20 mm): a full-width band at the top and bottom, plus an (inset + arm) square in each corner."""
    mx, my = s.pc_margin_x, s.pc_margin_y
    cw, ch = mx + s.pc_mark_len, my + s.pc_mark_len
    return [Rect(0, 0, W, my), Rect(0, H - my, W, my),
            Rect(0, 0, cw, ch), Rect(W - cw, 0, cw, ch), Rect(0, H - ch, cw, ch), Rect(W - cw, H - ch, cw, ch)]


def _grid_candidates(W, H, cw, ch, gutter, margin, excl):
    """Best centred grid for cell size cw x ch: returns (score, cols, rows, slot positions). margin: number or (mx, my)."""
    mxx, myy = margin if isinstance(margin, tuple) else (margin, margin)
    uw, uh = W - 2 * mxx, H - 2 * myy
    margin = min(mxx, myy)
    maxc = int((uw + gutter + 1e-9) // (cw + gutter))
    maxr = int((uh + gutter + 1e-9) // (ch + gutter))
    best = None
    for cols in range(maxc, 0, -1):
        for rows in range(maxr, 0, -1):
            gw = cols * cw + (cols - 1) * gutter
            gh = rows * ch + (rows - 1) * gutter
            x0, y0 = (W - gw) / 2, (H - gh) / 2
            slots = []
            for r in range(rows):
                for c in range(cols):
                    rect = Rect(x0 + c * (cw + gutter), y0 + r * (ch + gutter), cw, ch)
                    if any(rect.intersects(e) for e in excl):
                        continue
                    slots.append((rect.x, rect.y))
            full = len(slots) == cols * rows
            score = (len(slots), full, -cols * rows)
            if best is None or score > best[0]:
                best = (score, cols, rows, slots)
    return best


def _mark_lengths(plotter, s):
    if plotter and plotter.registration != "none" and s.auto_mark_length:
        out, L = [], plotter.mark_length
        while L >= plotter.min_mark_length - 1e-9:
            out.append(L); L -= 0.5
        if not out or abs(out[-1] - plotter.min_mark_length) > 1e-9:
            out.append(plotter.min_mark_length)
        return out
    return [plotter.mark_length if plotter and plotter.registration != "none" else None]


def _with_studio(excl, W, H, s):
    """Planning obstacles: in Silhouette Print & Cut mode Studio's reserved areas grown by the bleed (a card's bleed must stay out too)."""
    if s.cut_mode != "studio_pc": return excl
    return list(excl) + [z.inflate(max(0.0, s.bleed)) for z in studio_zones(W, H, s)]


def _plan_grid(insts, W, H, s: PrintSettings, plotter, rot_try):
    i0 = insts[0]
    best = None
    for rot in rot_try:
        w, h = rotated_size(i0.w, i0.h, rot)
        for L in _mark_lengths(plotter, s):
            excl = _with_studio(registration_geometry(plotter, W, H, L)[1], W, H, s)
            mx, my, gut = effective_spacing(s)
            cand = _grid_candidates(W, H, w, h, gut, (mx, my), excl)
            if cand is None or not cand[3]:
                continue
            full = cand[0][1]
            score = (len(cand[3]), L or 0, -rot)
            if best is None or score > best[0]:
                best = (score, rot, L, cand, w, h)
            if full:
                break
    if best is None:
        return [], None, 0
    _, rot, L, cand, w, h = best
    return [(x, y, w, h, rot) for x, y in cand[3]], L, rot


def _pack_shelves(insts, W, H, s: PrintSettings, excl):
    """Shelf packing for mixed sizes: items ordered by height, then width (descending, stable)."""
    mx, my, gut = effective_spacing(s)
    items = [(i, inst, inst.w, inst.h, 0) for i, inst in enumerate(insts)]
    items.sort(key=lambda t: (-t[3], -t[2], t[0]))
    pages = []
    remaining = items
    while remaining:
        page, left = [], []
        y, x, shelf_h = my, mx, 0.0
        for it in remaining:
            i, inst, w, h, rot = it
            if (w > W - 2 * mx + 1e-9 or h > H - 2 * my + 1e-9):
                if s.allow_rotate and h <= W - 2 * mx + 1e-9 and w <= H - 2 * my + 1e-9:
                    w, h, rot = h, w, 90
                else:
                    raise ValueError(f"Card '{inst.name}' does not fit on the sheet")
            guard = 0
            while True:
                guard += 1
                if guard > 1000:
                    left.append(it); break
                if x + w > W - mx + 1e-9:
                    y += shelf_h + gut; x = mx; shelf_h = 0.0
                if y + h > H - my + 1e-9:
                    left.append(it); break
                rect = Rect(x, y, w, h)
                hit = next((e for e in excl if rect.intersects(e)), None)
                if hit:
                    x = hit.right + gut
                    continue
                page.append((i, inst, x, y, w, h, rot))
                x += w + gut
                shelf_h = max(shelf_h, h)
                break
        if not page:
            raise ValueError("A card does not fit on the sheet")
        remaining = left
        pages.append(page)
    out = []
    for page in pages:
        rows = {}
        for p in page:
            rows.setdefault(round(p[3], 6), []).append(p)
        miny = min(p[3] for p in page)
        maxy = max(p[3] + p[5] for p in page)
        dy = (H - (maxy - miny)) / 2 - miny
        new = []
        for _, row in rows.items():
            minx = min(p[2] for p in row)
            maxx = max(p[2] + p[4] for p in row)
            dx = (W - (maxx - minx)) / 2 - minx
            for (i, inst, x, yy, w, h, rot) in row:
                new.append((i, inst, x + dx, yy + dy, w, h, rot))
        # re-check exclusion after centring; shift is symmetric so rarely an issue - validate_layout reports it
        out.append(new)
    return out


def _printable(s: PrintSettings, W, H):
    if s.cut_mode == "studio_pc":
        return Rect(s.pc_margin_x, s.pc_margin_y, W - 2 * s.pc_margin_x, H - 2 * s.pc_margin_y)
    return Rect(s.margin, s.margin, W - 2 * s.margin, H - 2 * s.margin)


def layout_sheets(instances, settings: PrintSettings, plotter: PlotterProfile | None = None, manual_offsets=None) -> LayoutResult:
    """Place card instances onto sheets. Pure function: identical input -> identical output."""
    s = settings
    use_marks = s.cut_mode == "silhouette" and plotter is not None and plotter.registration != "none"
    pl = plotter if use_marks else None
    studio = s.cut_mode == "studio_pc"
    warnings = []
    short, long_ = min(s.sheet_w, s.sheet_h), max(s.sheet_w, s.sheet_h)
    options = {"portrait": (short, long_, "portrait"), "landscape": (long_, short, "landscape")}
    names = ["portrait", "landscape"] if s.orientation == "auto" else [s.orientation]
    if not instances:
        W, H, nm = options[names[0]]
        return LayoutResult(W, H, nm, [], studio_zones(W, H, s) if studio else [], [], 0.0, _printable(s, W, H))
    uniform = len({(round(i.w, 3), round(i.h, 3)) for i in instances}) == 1
    best = None
    for nm in names:
        W, H, _ = options[nm]
        if uniform and s.layout == "grid":
            slots, L, rot = _plan_grid(instances, W, H, s, pl, [0, 90] if s.allow_rotate else [0])
            if not slots:
                continue
            score = (len(slots), rot == 0, nm == "portrait")
            if best is None or score > best[0]:
                best = (score, W, H, nm, "grid", slots, L)
        else:
            L = pl.mark_length if pl else None
            excl = _with_studio(registration_geometry(pl, W, H, L)[1], W, H, s)
            try:
                pages = _pack_shelves(instances, W, H, s, excl)
            except ValueError:
                continue
            score = (-len(pages), nm == "portrait", True)
            if best is None or score > best[0]:
                best = (score, W, H, nm, "pack", pages, L)
    if best is None:
        raise ValueError("The cards do not fit on the selected sheet with the current margins and registration marks")
    _, W, H, name, kind, data, L = best
    marks, excl = registration_geometry(pl, W, H, L)
    if studio:
        excl = studio_zones(W, H, s)
    sheets = []
    if kind == "grid":
        per = len(data)
        for si in range(math.ceil(len(instances) / per)):
            sh = Sheet(si)
            for k, inst in enumerate(instances[si * per:(si + 1) * per]):
                x, y, w, h, rot = data[k]
                sh.placements.append(Placement(si * per + k, si, k, inst, x, y, w, h, rot, inst.radius))
            sheets.append(sh)
    else:
        for si, page in enumerate(data):
            sh = Sheet(si)
            for k, (i, inst, x, y, w, h, rot) in enumerate(page):
                sh.placements.append(Placement(i, si, k, inst, x, y, w, h, rot, inst.radius))
            sh.placements.sort(key=lambda p: p.seq)
            sheets.append(sh)
    if manual_offsets:
        for sh in sheets:
            for p in sh.placements:
                o = manual_offsets.get(p.inst.key)
                if o:
                    p.x += o[0]; p.y += o[1]
    area = sum(p.w * p.h for sh in sheets for p in sh.placements)
    res = LayoutResult(W, H, name, sheets, excl, marks, L or 0.0,
                       _printable(s, W, H), warnings,
                       cards_per_sheet=max(len(sh.placements) for sh in sheets),
                       utilization=area / (W * H * len(sheets)))
    if s.bleed > 0 and effective_spacing(s)[2] < 2 * s.bleed - 1e-9:
        warnings.append(("bleed-overlap", f"Gutter {s.gutter:g} mm is smaller than twice the bleed ({2 * s.bleed:g} mm): "
                                          "bleed zones of neighbouring cards overlap. Cut on the trim lines."))
    if pl and L is not None and L < pl.mark_length - 1e-9:
        warnings.append(("mark-shortened", f"Registration mark arms shortened to {L:g} mm to fit more cards."))
    return res


def validate_layout(res: LayoutResult, tol=1e-6):
    """Return a list of problems: overlaps, outside the sheet, inside registration exclusion zones."""
    probs = []
    sheet_rect = Rect(0, 0, res.sheet_w, res.sheet_h)
    for sh in res.sheets:
        ps = sh.placements
        for i, a in enumerate(ps):
            if not sheet_rect.contains(a.rect, tol):
                probs.append(f"sheet {sh.index + 1}: card {a.seq} outside the sheet")
            for e in res.exclusions:
                if a.rect.intersects(e, tol):
                    probs.append(f"sheet {sh.index + 1}: card {a.seq} intersects a registration exclusion zone")
            for b in ps[i + 1:]:
                if a.rect.intersects(b.rect, tol):
                    probs.append(f"sheet {sh.index + 1}: cards {a.seq} and {b.seq} overlap")
    return probs
