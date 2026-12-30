"""Grid boxes: compartments in rows and columns, a base, dividers and an optional lid, in several materials.

Three ways of building the same box:
* tabs   - one cross-shaped piece with glue tabs (card up to about 0.5 mm),
* bend   - one cross-shaped piece without tabs; fold lines are half-cut and the corners taped (cardboard),
* panels - floor and four walls cut separately and glued (any thickness; needs the smallest sheets).

Units are millimetres, y points down. The printed face of every piece is the OUTSIDE of the box.
"""
from __future__ import annotations

import math
import os
from dataclasses import asdict, dataclass, field, fields

from . import insertgen as G

# key: (label, thickness, construction)
MATERIALS = {"card250": ("250 g card (print, cut, fold)", 0.30, "tabs"),
             "card350": ("350 g card (print, cut, fold)", 0.45, "tabs"),
             "board1": ("Cardboard 1 mm (half-cut and bend)", 1.0, "bend"),
             "board15": ("Greyboard 1.5 mm (half-cut and bend)", 1.5, "bend"),
             "board2": ("Greyboard 2 mm (separate walls)", 2.0, "panels"),
             "custom": ("Custom thickness", 1.0, "bend")}
LID_STYLES = {"liftoff": "Lift-off lid", "hinged": "Hinged flap lid", "sleeve": "Slide-on sleeve"}
LID_FITS = {"custom": "Set depth", "half": "Halfway down", "full": "All the way to the bottom"}
LID_NOTCHES = {"none": "None", "long": "On the long sides", "short": "On the short sides"}
SIDES = ("front", "back", "left", "right")
INFO_CORNERS = {"none": "Not shown", "tl": "Top left", "tr": "Top right", "bl": "Bottom left", "br": "Bottom right"}
INFO_PLACES = {"top": "On top of the lid", "bottom": "On the bottom of the box"}
DIVIDERS = {"folded": "Folded, one piece with end tabs", "glued": "Two pieces glued back to back"}
CONSTRUCTIONS = {"tabs": "One piece with glue tabs", "bend": "One piece, half-cut and bend", "panels": "Separate floor and walls"}


@dataclass
class GridSpec:
    name: str = "Game box"
    rows: int = 1
    cols: int = 2
    cells: list = field(default_factory=list)       # row by row: {"decks": [{"label", "count"}, ...]}, top of the stack first
    risers: bool = False                             # false bottoms that bring shorter stacks up to the tallest
    sleeve_name: str = "Standard TCG sleeve (66 x 91)"
    card_w: float = 66.0
    card_h: float = 91.0
    card_mm: float = 0.5
    slack: float = 1.0
    wall_h: float = 0.0                              # 0 = from the tallest stack
    headroom: float = 3.0
    material: str = "card250"
    paper_t: float = 0.30
    construction: str = "tabs"
    lid: bool = True
    lid_depth: float = 18.0
    lid_play: float = 0.6
    lid_style: str = "liftoff"                       # liftoff | hinged | sleeve
    lid_fit: str = "custom"                          # custom (lid_depth) | half | full
    lid_notch: str = "none"                          # finger notches: none | long | short
    scoops: bool = True
    divider_style: str = "folded"                    # folded | glued (card only; thick board is a single piece)
    sheet_name: str = "A4"
    sheet_w: float = 210.0
    sheet_h: float = 297.0
    sheet_margin: float = 6.0
    title: str = ""
    colour: str = "#ffffff"
    ink: str = "#2b2d38"
    image: str = ""                                  # project asset drawn on the lid
    card_style: bool = False                         # checkerboard and pixel border, like the cards
    lid_card: str = ""                               # card whose character goes on the lid
    side_card: str = ""                              # older boxes: one character for all four sides
    front_card: str = ""                             # one character for each side
    back_card: str = ""
    left_card: str = ""
    right_card: str = ""
    info_corner: str = "none"                        # none | tl | tr | bl | br
    info_where: str = "top"                          # top (of the lid) | bottom (of the box)
    players: str = ""
    play_time: str = ""
    age: str = ""
    info_extra: str = ""
    bottom_title: bool = False                       # underside of the box
    bottom_card: str = ""
    bottom_text: str = ""
    fold_style: str = "score"

    def parts(self, i):
        """The decks stacked in compartment i as (label, count), top first."""
        c = self.cells[i] if i < len(self.cells) else {}
        raw = c.get("decks", [c])                    # a compartment saved with a single deck has no list
        out = [(str(d.get("label", "")), max(0, int(d.get("count", 0)))) for d in raw]
        return [(label, n) for label, n in out if label or n]

    def cell(self, i):
        parts = self.parts(i)
        return " + ".join(label for label, _ in parts if label), sum(n for _, n in parts)

    @staticmethod
    def from_dict(d: dict) -> "GridSpec":
        names = {f.name for f in fields(GridSpec)}
        s = GridSpec(**{k: v for k, v in (d or {}).items() if k in names})
        if s.side_card and not any(getattr(s, f"{side}_card") for side in SIDES):
            for side in SIDES: setattr(s, f"{side}_card", s.side_card)
        s.side_card = ""
        return s

    def to_dict(self): return asdict(self)


@dataclass
class Face:
    """A flat area of a piece that artwork can go on. `turn` makes text read upright on the finished box."""
    role: str                                        # floor | wall | lid_top | lid_side
    x: float
    y: float
    w: float
    h: float
    turn: int = 0
    side: str = ""                                   # front | back | left | right, for the lid's sides


@dataclass
class Piece(G.Part):
    faces: list = field(default_factory=list)
    copies: int = 1


@dataclass
class Box:
    spec: GridSpec
    pieces: list
    sheets: list                                     # pieces that fit the paper, packed (for cutting)
    oversize: list                                   # names of pieces larger than the paper
    dims: dict
    warnings: list
    steps: list


def _rect(x, y, w, h):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def _edges(x, y, w, h):
    q = _rect(x, y, w, h)
    return [(q[i], q[(i + 1) % 4]) for i in range(4)]


def _piece(name, label, cut, fold=(), faces=(), copies=1):
    xs = [p[0] for p in cut]; ys = [p[1] for p in cut]
    x0, y0 = min(xs), min(ys)
    mv = lambda p: (p[0] - x0, p[1] - y0)
    return Piece(name, [[mv(p) for p in cut]], [(mv(a), mv(b)) for a, b in fold], [], max(xs) - x0, max(ys) - y0, label,
                 [Face(f.role, f.x - x0, f.y - y0, f.w, f.h, f.turn, f.side) for f in faces], copies)


def _cross_faces(Fx, Fy, H, top, side):
    return [Face(top, 0, 0, Fx, Fy), Face(side, 0, Fy, Fx, H, 0, "front"), Face(side, 0, -H, Fx, H, 180, "back"),
            Face(side, -H, 0, H, Fy, 90, "left"), Face(side, Fx, 0, H, Fy, 270, "right")]


def tray(s: GridSpec, name, Fx, Fy, H, row_centres, scoops, is_lid):
    """The pieces of one open box with a floor Fx by Fy and walls H high."""
    t = s.paper_t
    top, side = ("lid_top", "lid_side") if is_lid else ("floor", "wall")
    label = "Lid" if is_lid else "Base"
    if s.construction == "tabs":
        proto = G.InsertSpec(sleeve_w=s.card_w, sleeve_h=s.card_h, slack=s.slack, paper_t=t, height=H, tab_w=min(12.0, H - 2),
                             notch_r=12.0 if scoops else 0.0, notch_ends="both" if scoops else "none")
        part = G.tray_part(proto, Fx, Fy, row_centres if scoops else [])
        faces = [Face(f.role, f.x + H, f.y + H, f.w, f.h, f.turn, f.side) for f in _cross_faces(Fx, Fy, H, top, side)]
        return [Piece(name, part.cut, part.fold, [], part.w, part.h, label, faces, 1)]
    if s.construction == "bend":
        cut = [(0, -H), (Fx, -H), (Fx, 0), (Fx + H, 0), (Fx + H, Fy), (Fx, Fy), (Fx, Fy + H), (0, Fy + H), (0, Fy), (-H, Fy), (-H, 0), (0, 0)]
        return [_piece(name, label, cut, _edges(0, 0, Fx, Fy), _cross_faces(Fx, Fy, H, top, side))]

    # separate panels: the walls stand on the floor, the long side walls cover the ends of the short ones
    floor_w, floor_l = Fx + 2 * t, Fy + 2 * t
    out = [_piece(name, f"{label} floor" if not is_lid else "Lid top", _rect(0, 0, floor_w, floor_l), (), [Face(top, 0, 0, floor_w, floor_l)])]
    flap = 10.0 if t < 0.6 else 0.0
    for wall, length, copies, turn_flaps in (("long wall", floor_l, 2, False), ("short wall", Fx, 2, True)):
        fold = []
        if flap:
            c = 3.0
            cut = [(0, 0), (length, 0)]
            if turn_flaps:                                   # end flaps glue the corners together
                cut += [(length + flap, c), (length + flap, H - c), (length, H)]
            else:
                cut += [(length, H)]
            cut += [(length - c, H + flap), (c, H + flap), (0, H)]
            if turn_flaps:
                cut += [(-flap, H - c), (-flap, c)]
                fold += [((0, 0), (0, H)), ((length, 0), (length, H))]
            fold.append(((0, H), (length, H)))
        else:
            cut = _rect(0, 0, length, H)
        piece_name = f"{label} {wall}"
        if is_lid:                                          # one piece per side, so each can have its own picture
            for where in (("left", "right") if wall == "long wall" else ("front", "back")):
                one = f"{piece_name} {where}"
                out.append(_piece(one, one.capitalize(), list(cut), list(fold), [Face(side, 0, 0, length, H, 0, where)], 1))
            continue
        out.append(_piece(piece_name, f"{piece_name.capitalize()} (cut {copies})", cut, fold, [Face(side, 0, 0, length, H)], copies))
    return out


def divider(s: GridSpec, name, length, height, slots, slot_w, from_top, foot, copies):
    """A wall between compartments. Slots half its height let the two directions lock into each other."""
    half = height / 2
    cut = [(0, 0)]
    if from_top:
        for x in slots:
            cut += [(x - slot_w / 2, 0), (x - slot_w / 2, half), (x + slot_w / 2, half), (x + slot_w / 2, 0)]
    cut += [(length, 0)]
    fold = []
    if foot:
        cut += [(length, height + 6 - 2), (length - 2, height + 6), (2, height + 6), (0, height + 6 - 2)]
        fold = [((0, height), (length, height))]
    else:
        cut += [(length, height)]
        if not from_top:
            for x in sorted(slots, reverse=True):
                cut += [(x + slot_w / 2, height), (x + slot_w / 2, half), (x - slot_w / 2, half), (x - slot_w / 2, height)]
        cut += [(0, height)]
    return _piece(name, f"{name} (cut {copies})", cut, fold, (), copies)


def folded_divider(s: GridSpec, name, length, height, slots, slot_w, from_top, foot):
    """One strip folded over along its top, with a tab at each end for the box walls and, if `foot`, a strip for the floor."""
    F, h, T, c, half = 6.0 if foot else 0.0, height, 8.0, 2.0, height / 2
    bottom = 2 * F + 2 * h
    notched = not from_top and bool(slots)                        # slots that open at the floor edge of both halves
    cut = [(0, c), (c, 0), (length - c, 0), (length, c)] if F else [(0, 0)]
    if notched and not F:
        for x in slots:
            cut += [(x - slot_w / 2, 0), (x - slot_w / 2, half), (x + slot_w / 2, half), (x + slot_w / 2, 0)]
    if not F: cut.append((length, 0))
    else: cut.append((length, F))
    for y in (F, F + h):                                          # end tabs, one on each half
        cut += [(length + T, y + c), (length + T, y + h - c), (length, y + h)]
    if F: cut += [(length, bottom - c), (length - c, bottom), (c, bottom), (0, bottom - c), (0, F + 2 * h)]
    else:
        if notched:
            for x in sorted(slots, reverse=True):
                cut += [(x + slot_w / 2, bottom), (x + slot_w / 2, bottom - half), (x - slot_w / 2, bottom - half), (x - slot_w / 2, bottom)]
        cut.append((0, bottom))
    for y in (F + h, F):
        cut += [(-T, y + h - c), (-T, y + c), (0, y)]
    if not F: cut.pop()                                           # the outline closes on its first point
    holes = [_rect(x - slot_w / 2, F + h - half, slot_w, height) for x in slots] if from_top else []

    fold, at = [((0, F), (0, F + 2 * h)), ((length, F), (length, F + 2 * h))], 0.0
    for x in (slots if from_top else []):                         # the top fold, broken at each slot
        fold.append(((at, F + h), (x - slot_w / 2, F + h))); at = x + slot_w / 2
    fold.append(((at, F + h), (length, F + h)))
    if F: fold += [((0, F), (length, F)), ((0, F + 2 * h), (length, F + 2 * h))]
    piece = _piece(name, name, cut, fold)
    piece.cut += [[(x + T, y) for x, y in hole] for hole in holes]           # _piece moved the outline right by the tab
    return [piece]


def riser(s: GridSpec, number, label, width, length, height):
    """A false bottom: a bridge with two folded legs, or a plate on two strips for separate-panel builds."""
    t = s.paper_t
    leg = height - t
    name = f"False bottom {number}"
    if s.construction == "panels":
        return [_piece(f"{name} top", f"{name} top ({label})", _rect(0, 0, width, length)),
                _piece(f"{name} support", f"{name} support (cut 2)", _rect(0, 0, leg, length), copies=2)]
    cut = [(-leg, 0), (width + leg, 0), (width + leg, length), (-leg, length)]
    return [_piece(name, f"{name} ({label})", cut, [((0, 0), (0, length)), ((width, 0), (width, length))])]


def lid_depth_for(s: GridSpec, H):
    if s.lid_fit == "half": return round((H + s.paper_t) / 2, 1)
    if s.lid_fit == "full": return H + s.paper_t
    return s.lid_depth


def _notch(poly, axis, level, lo, hi, inward, radius, steps=16):
    """Cut a half circle into the straight edge of `poly` lying on x=level (axis 0) or y=level (axis 1) between lo and hi."""
    other, mid = 1 - axis, (lo + hi) / 2
    for i, a in enumerate(poly):
        b = poly[(i + 1) % len(poly)]
        if abs(a[axis] - level) > 1e-6 or abs(b[axis] - level) > 1e-6: continue
        if not min(a[other], b[other]) - 1e-6 <= mid - radius < mid + radius <= max(a[other], b[other]) + 1e-6: continue
        sign = 1 if b[other] > a[other] else -1
        arc = []
        for k in range(steps + 1):
            angle = math.pi * k / steps
            point = [0.0, 0.0]
            point[other] = mid - sign * radius * math.cos(angle)
            point[axis] = level + inward * radius * math.sin(angle)
            arc.append(tuple(point))
        poly[i + 1:i + 1] = arc
        return True
    return False


def add_notches(lid_pieces, which):
    """Finger notches in the free edge of the lid's long or short sides. Returns how many were cut."""
    sides = [(p, f) for p in lid_pieces for f in p.faces if f.role == "lid_side"]
    if which == "none" or not sides: return 0
    length = lambda f: f.h if f.turn in (90, 270) else f.w
    wanted = (max if which == "long" else min)(length(f) for _, f in sides)
    done = 0
    for piece, f in sides:
        if abs(length(f) - wanted) > 0.5: continue
        axis, level, inward = {0: (1, f.y + f.h, -1), 180: (1, f.y, 1), 90: (0, f.x, 1), 270: (0, f.x + f.w, -1)}[f.turn]
        lo, hi = (f.y, f.y + f.h) if axis == 0 else (f.x, f.x + f.w)
        deep = f.w if axis == 0 else f.h
        radius = min(11.0, deep - 4.0, length(f) / 2 - 5.0)
        if radius >= 4.0:
            done += _notch(piece.cut[0], axis, level, lo, hi, inward, radius)
    return done


def hinged_lid(s: GridSpec, outer, H, depth):
    """One strip: glued to the outside of the back wall, over the top, down the front, with a loose flap at each side."""
    p, t = s.lid_play, s.paper_t
    W, T, G_ = outer[0] + 2 * p, outer[1] + p + t, H + t
    c = min(3.0, depth / 3)
    cut = [(p, 0), (W - p, 0), (W - p, G_), (W, G_), (W + depth, G_ + c), (W + depth, G_ + T - c), (W, G_ + T), (W, G_ + T + depth),
           (0, G_ + T + depth), (0, G_ + T), (-depth, G_ + T - c), (-depth, G_ + c), (0, G_), (p, G_)]
    fold = [((p, G_), (W - p, G_)), ((0, G_ + T), (W, G_ + T)), ((0, G_), (0, G_ + T)), ((W, G_), (W, G_ + T))]
    faces = [Face("lid_top", 0, G_, W, T), Face("lid_side", 0, G_ + T, W, depth, 0, "front"),
             Face("lid_side", -depth, G_, depth, T, 90, "left"), Face("lid_side", W, G_, depth, T, 270, "right"),
             Face("lid_side", p, 0, W - 2 * p, G_, 180, "back")]
    return [_piece("Lid", "Hinged lid (bottom strip glues to the back wall)", cut, fold, faces)]


def sleeve(s: GridSpec, outer, H):
    """A tube that the open box slides into, lengthways."""
    p, t = s.lid_play, s.paper_t
    short, length = sorted(outer)
    a, b, flap = short + 2 * p + t, H + t + 2 * p + t, 12.0
    xs = [0, a, a + b, 2 * a + b, 2 * a + 2 * b]
    cut = [(0, 0), (xs[4], 0), (xs[4] + flap, 4), (xs[4] + flap, length - 4), (xs[4], length), (0, length)]
    fold = [((x, 0), (x, length)) for x in xs[1:]]
    faces = [Face("lid_top", 0, 0, a, length, 90), Face("lid_side", xs[1], 0, b, length, 270, "front" if outer[0] > outer[1] else "right"),
             Face("floor", xs[2], 0, a, length, 90), Face("lid_side", xs[3], 0, b, length, 90, "back" if outer[0] > outer[1] else "left")]
    pieces = [_piece("Sleeve", "Sleeve (glue the narrow flap inside)", cut, fold, faces)]
    if s.lid_notch != "none":                                    # thumb holes at both open ends of the top and underside
        piece = pieces[0]
        for f in (piece.faces[0], piece.faces[2]):
            radius = min(11.0, f.w / 2 - 5.0)
            _notch(piece.cut[0], 1, f.y, f.x, f.x + f.w, 1, radius)
            _notch(piece.cut[0], 1, f.y + f.h, f.x, f.x + f.w, -1, radius)
    return pieces, (a + t, b + t)


def design(s: GridSpec) -> Box:
    rows, cols, t = max(1, min(6, s.rows)), max(1, min(6, s.cols)), s.paper_t
    Wc, Lc = s.card_w + 2 * s.slack, s.card_h + 2 * s.slack
    thin = t < 0.6
    d = 2 * t + 0.3 if thin else t + 0.3                     # room taken by one divider (thin card is doubled)
    IW, IL = cols * Wc + (cols - 1) * d, rows * Lc + (rows - 1) * d
    stacks = [s.cell(i) for i in range(rows * cols)]
    tallest = max((c * s.card_mm for _, c in stacks), default=0.0)
    H = s.wall_h if s.wall_h > 0 else float(math.ceil(max(12.0, tallest + s.headroom)))

    if s.construction == "tabs":
        Fx, Fy = IW, IL + 2 * t                              # the glued tabs sit inside the end walls
        outer = (Fx + 2 * t, Fy + 2 * t)
    elif s.construction == "bend":
        Fx, Fy = IW + t, IL + t
        outer = (Fx + t, Fy + t)
    else:
        Fx, Fy = IW, IL
        outer = (IW + 2 * t, IL + 2 * t)
    centres = [r * (Lc + d) + Lc / 2 for r in range(rows)]
    pieces = tray(s, "Base", Fx, Fy, H, centres, s.scoops, False)

    hd = max(8.0, H - 3.0)
    dividers = 2 if thin else 1
    folded = thin and s.divider_style == "folded"

    def wall(name, length, slots, from_top, foot):
        if folded: return folded_divider(s, name, length, hd, slots, d, from_top, foot)[0]
        return divider(s, name, length, hd, slots, d, from_top, foot, dividers)

    for i in range(cols - 1):                                # walls running front to back
        slots = [r * (Lc + d) - d / 2 for r in range(1, rows)]
        pieces.append(wall(f"Divider A{i + 1}", IL - 0.6, slots, True, thin and rows == 1))
    for i in range(rows - 1):                                # walls running side to side
        slots = [c * (Wc + d) - d / 2 for c in range(1, cols)]
        pieces.append(wall(f"Divider B{i + 1}", IW - 0.6, slots, False, thin and cols == 1))

    raised = [0.0] * len(stacks)
    if s.risers:
        for i, (label, count) in enumerate(stacks):
            gap_mm = round(min(tallest, H) - count * s.card_mm, 2)
            if count and gap_mm >= 3.0:                      # less than this is not worth folding
                raised[i] = gap_mm
                pieces += riser(s, i + 1, label or f"compartment {i + 1}", Wc - 0.8, Lc - 0.8, gap_mm)

    lid_outer, depth, total_h = None, 0.0, H + t
    if s.lid and s.lid_style == "sleeve":
        made, (across, tall) = sleeve(s, outer, H)
        pieces += made
        lid_outer = (across, max(outer)) if outer[0] <= outer[1] else (max(outer), across)
        total_h = tall
    elif s.lid and s.lid_style == "hinged":
        depth = lid_depth_for(s, H)
        made = hinged_lid(s, outer, H, depth)
        if s.lid_notch != "none":                                        # one finger notch in the front flap
            piece = made[0]; f = piece.faces[1]
            _notch(piece.cut[0], 1, f.y + f.h, f.x, f.x + f.w, -1, min(11.0, f.h - 4.0))
        pieces += made
        lid_outer = (outer[0] + 2 * s.lid_play + 2 * t, outer[1] + s.lid_play + 2 * t)
        total_h = H + 2 * t
    elif s.lid:
        depth = lid_depth_for(s, H)
        iw, il = outer[0] + 2 * s.lid_play, outer[1] + 2 * s.lid_play
        if s.construction == "tabs":
            lx, ly = iw, il + 2 * t; lid_outer = (lx + 2 * t, ly + 2 * t)
        elif s.construction == "bend":
            lx, ly = iw + t, il + t; lid_outer = (lx + t, ly + t)
        else:
            lx, ly = iw, il; lid_outer = (iw + 2 * t, il + 2 * t)
        made = tray(s, "Lid", lx, ly, depth, [], False, True)
        if s.construction == "panels":                                   # the free edge is the top of each flat wall
            for piece in made:
                for f in piece.faces:
                    if f.role == "lid_side": f.turn = 180
        add_notches(made, s.lid_notch)
        pieces += made
        total_h = H + 2 * t

    warnings = []
    for i, (label, count) in enumerate(stacks):
        if count * s.card_mm > H - 1.0:
            warnings.append(("error", f"{label or f'Compartment {i + 1}'}: {count} cards are {count * s.card_mm:.1f} mm tall but the walls are {H:g} mm."))
    if s.lid and depth > H + t + 1e-6:
        warnings.append(("error", f"The lid skirt ({depth:g} mm) is deeper than the box is tall ({H + t:g} mm)."))
    if s.lid and s.lid_style == "liftoff" and s.lid_fit == "full" and s.lid_notch == "none":
        warnings.append(("warning", "A lid that reaches the bottom is hard to lift. Add finger notches."))
    if s.construction == "tabs" and t > 0.6:
        warnings.append(("warning", f"Glue tabs do not fold well in {t:g} mm board. Choose half-cut and bend, or separate walls."))

    copies = [(p, p.copies) for p in pieces]
    sheets, bad = G.pack(copies, s.sheet_w, s.sheet_h, s.sheet_margin, 3.0)
    oversize = sorted(set(bad) | {p.name for p in pieces if not _fits(p, s)})
    if oversize:
        hint = "" if s.construction == "panels" else " Choosing separate floor and walls makes smaller pieces."
        warnings.append(("warning", f"Larger than the {s.sheet_w:g} x {s.sheet_h:g} mm sheet: {', '.join(oversize)}. The template PDF splits them over several pages to tape together; "
                                    f"they are left out of the cut files.{hint}"))
    if s.material.startswith("board") or (s.material == "custom" and t >= 0.8):
        warnings.append(("info", "Thick board will probably not go through your printer. Print the template on paper and glue it to the board; cut thick board with a knife and steel ruler."))
    warnings.append(("info", "Sizes allow for the board thickness, but test with an offcut first: folding behaviour varies between boards."))

    dims = {"cell": (Wc, Lc), "gap": d, "inner": (IW, IL), "outer": outer, "lid_outer": lid_outer, "wall": H, "height": total_h,
            "rows": rows, "cols": cols, "stacks": stacks, "divider_h": hd, "floor": (Fx, Fy),
            "parts": [s.parts(i) for i in range(rows * cols)], "raised": raised, "lid_depth": depth, "divider_style": "folded" if folded else "glued"}
    return Box(s, pieces, sheets, oversize, dims, warnings, _steps(s, dims, thin))


def _fits(p, s):
    uw, uh = s.sheet_w - 2 * s.sheet_margin, s.sheet_h - 2 * s.sheet_margin
    return (p.w <= uw + 1e-9 and p.h <= uh + 1e-9) or (p.h <= uw + 1e-9 and p.w <= uh + 1e-9)


def _steps(s, dims, thin):
    out = ["Print the template at 100% (actual size) and check the 50 mm ruler on the page with a real ruler."]
    if s.material.startswith("board") or s.material == "custom":
        out.append("Glue each printed piece onto the board, printed side out, and let it dry flat under a weight.")
    out.append("Cut along the solid red lines. Several light passes with a sharp knife cut cleaner than one hard one.")
    if s.construction == "bend":
        out += [f"Along each blue dashed line cut only HALFWAY through the board (about {s.paper_t / 2:.1f} mm), on the printed side.",
                "Bend all four walls up, away from the cut. Close each corner with a strip of tape inside and outside."]
    elif s.construction == "tabs":
        out += ["Score the blue dashed lines on the printed side and fold the walls back, away from it.",
                "Glue each corner tab to the inside of the end wall next to it and hold until dry."]
    else:
        out += ["Fold any blue dashed flap lines." if thin else "Cut pieces marked (cut 2) twice.",
                "Glue the two short walls on top of the floor, then the long walls so that they cover the ends of the short ones." +
                (" The flaps go under the floor and inside the corners." if thin else "")]
    if dims["rows"] > 1 or dims["cols"] > 1:
        folded = dims["divider_style"] == "folded"
        if folded:
            out.append("Fold each divider over along its top line and glue the two halves together. Bend the end tabs out, one each way.")
        elif thin:
            out.append("Each divider is two pieces glued back to back.")
        if folded and dims["rows"] > 1 and dims["cols"] > 1:
            out.append("Slot the A and B dividers into each other, set the grid in the base and glue the end tabs to the walls.")
        elif folded:
            out.append("Bend the bottom strips out too. Glue them to the floor and the end tabs to the walls.")
        elif dims["rows"] > 1 and dims["cols"] > 1:
            out.append("Slot the A and B dividers into each other and drop the grid into the base.")
        else:
            out.append("Glue the dividers in place" + (" by their feet." if thin else " along the bottom edge."))
    if any(dims["raised"]):
        out.append("Fold the legs of each false bottom down and set it in its compartment before the cards." if s.construction != "panels"
                   else "Glue the two supports under the long edges of each false bottom top and set it in its compartment.")
    if s.lid and s.lid_style == "sleeve":
        out.append("Fold the sleeve into a tube, glue the narrow flap inside and slide the box in.")
    elif s.lid and s.lid_style == "hinged":
        out.append("Glue the bottom strip of the lid to the outside of the back wall, then fold the top over and the flaps down.")
    elif s.lid:
        out.append("Build the lid the same way and check that it slides over the base.")
    return out


# ------------------------------------------------------------------------------ drawing

def _text(p, x, y, w, h, text, size, colour, turn=0, bold=True, family="Silkscreen", wrap=False, align="centre"):
    """Text centred in a box given in mm, shrunk to fit; `turn` rotates it about the middle."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF
    if not text: return
    if turn in (90, 270): bw, bh = h, w
    else: bw, bh = w, h
    p.save(); p.translate(x + w / 2, y + h / 2); p.rotate(turn); p.scale(0.05, 0.05)
    f = QFont(family); f.setBold(bold)
    px = max(1, int(size * 20))
    f.setPixelSize(px)
    if not wrap:
        need = QFontMetricsF(f).horizontalAdvance(text)
        if need > bw * 18:
            f.setPixelSize(max(1, int(px * bw * 18 / need)))
    p.setFont(f); p.setPen(QColor(colour))
    p.drawText(QRectF(-bw * 10, -bh * 10, bw * 20, bh * 20), (Qt.TextWordWrap if wrap else 0) | (Qt.AlignLeft | Qt.AlignVCenter if align == "left" else Qt.AlignCenter), text)
    p.restore()


def _mix(a, b, amount):
    from PySide6.QtGui import QColor
    a, b = QColor(a), QColor(b)
    return QColor(*(round(getattr(a, k)() * (1 - amount) + getattr(b, k)() * amount) for k in ("red", "green", "blue")))


def _stepped(x, y, w, h, c):
    """A rectangle with pixel-art corners, as round the card names."""
    return [(x + 2 * c, y), (x + w - 2 * c, y), (x + w - 2 * c, y + c), (x + w - c, y + c), (x + w - c, y + 2 * c), (x + w, y + 2 * c),
            (x + w, y + h - 2 * c), (x + w - c, y + h - 2 * c), (x + w - c, y + h - c), (x + w - 2 * c, y + h - c), (x + w - 2 * c, y + h),
            (x + 2 * c, y + h), (x + 2 * c, y + h - c), (x + c, y + h - c), (x + c, y + h - 2 * c), (x, y + h - 2 * c),
            (x, y + 2 * c), (x + c, y + 2 * c), (x + c, y + c), (x + 2 * c, y + c)]


def _picture(p, image, x, y, w, h):
    """Fit a picture into the box with hard pixel edges."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter
    k = min(w / image.width(), h / image.height())
    iw, ih = image.width() * k, image.height() * k
    smooth = bool(p.renderHints() & QPainter.SmoothPixmapTransform)
    p.setRenderHint(QPainter.SmoothPixmapTransform, False)
    p.drawImage(QRectF(x + (w - iw) / 2, y + (h - ih) / 2, iw, ih), image)
    p.setRenderHint(QPainter.SmoothPixmapTransform, smooth)


def _has_notch(piece, f, s: GridSpec):
    """Whether this side of the lid has a finger notch cut into its free edge."""
    if s.lid_notch == "none" or s.lid_style == "sleeve": return False
    axis, level = {0: (1, f.y + f.h), 180: (1, f.y), 90: (0, f.x), 270: (0, f.x + f.w)}[f.turn]
    other = 1 - axis
    lo, hi = (f.y, f.y + f.h) if axis == 0 else (f.x, f.x + f.w)
    pts = piece.cut[0]                                      # a notch leaves arc points just inside the edge, within the face
    deep = f.w if axis == 0 else f.h
    return any(lo < q[other] < hi and 0.05 < abs(q[axis] - level) < min(11.5, deep - 0.5) for q in pts)


ICONS = {"players": ("..#....", ".###.#.", "..#.###", ".###.#.", "#####..", "#####..", "......."),
         "time": (".#####.", "#..#..#", "#..#..#", "#..##.#", "#.....#", "#.....#", ".#####."),
         "age": ("...#...", "..###..", "#######", ".#####.", "..###..", ".##.##.", ".#...#.")}


def _plate(p, x, y, w, h, c, s: GridSpec):
    """The nameplate of the cards: stepped corners with a darker edge along the bottom."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPolygonF
    p.setPen(Qt.NoPen); p.setBrush(_mix("#ffffff", s.ink, 0.10))
    p.drawPolygon(QPolygonF([QPointF(*q) for q in _stepped(x, y, w, h, c)]))
    shade = _mix("#ffffff", s.ink, 0.42)
    p.fillRect(QRectF(x + 2 * c, y + h - c, w - 4 * c, c), shade)
    for dx, dy in ((0, 3), (c, 2)):
        p.fillRect(QRectF(x + dx, y + h - dy * c if dx == 0 else y + h - 2 * c, c, c), shade)
        p.fillRect(QRectF(x + w - c - dx, y + h - dy * c if dx == 0 else y + h - 2 * c, c, c), shade)


def _title(p, x, y, w, h, title, size, s: GridSpec):
    """The game's name, on a card-style plate that fits it."""
    from PySide6.QtGui import QFont, QFontMetricsF
    if not title: return
    if s.card_style:
        f = QFont("Silkscreen"); f.setBold(True); f.setPixelSize(100)
        wide = QFontMetricsF(f).horizontalAdvance(title) / 100
        size = min(size, max(1.0, (w - 5) / wide), h * 0.62)
        c = min(1.0, h / 9)
        pw, ph = min(w, wide * size + 6 * c + 1), min(h, size * 1.9 + c)
        _plate(p, x + (w - pw) / 2, y + (h - ph) / 2, pw, ph, c, s)
        _text(p, x, y - c / 2, w, h, title, size, s.ink)
    else:
        _text(p, x, y, w, h, title, size, s.ink)


def info_rows(s: GridSpec):
    rows = [("players", s.players), ("time", s.play_time), ("age", s.age), ("", s.info_extra)]
    return [(icon, text.strip()) for icon, text in rows if text.strip()]


def _info_size(s: GridSpec, fw, fh):
    rows = info_rows(s)
    if s.info_corner == "none" or not rows: return 0.0, 0.0
    return min(36.0, fw * 0.36), min(len(rows) * 5.4 + 3.6, fh * 0.6)


def _info(p, fw, fh, s: GridSpec):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor
    w, h = _info_size(s, fw, fh)
    if not w: return
    x = 4.0 if s.info_corner[1] == "l" else fw - 4.0 - w
    y = 4.0 if s.info_corner[0] == "t" else fh - 4.0 - h
    _plate(p, x, y, w, h, 0.9, s)
    rows = info_rows(s)
    line = (h - 3.6) / len(rows)
    for i, (icon, text) in enumerate(rows):
        top, left = y + 1.6 + i * line, x + 2.2
        if icon:
            cell = min(0.55, line / 8)
            for r, bits in enumerate(ICONS[icon]):
                for c, bit in enumerate(bits):
                    if bit == "#": p.fillRect(QRectF(left + c * cell, top + (line - 7 * cell) / 2 + r * cell, cell, cell), QColor(s.ink))
            left += 7 * cell + 1.6
        _text(p, left, top, x + w - 2.0 - left, line, text, min(3.4, line * 0.7), s.ink, align="left")


def _paragraph(p, x, y, w, h, text, s: GridSpec):
    """Free text, wrapped and made smaller until it fits."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QFont, QFontMetricsF
    size = 4.2
    while size > 1.6:
        f = QFont("Lato"); f.setPixelSize(int(size * 20))
        need = QFontMetricsF(f).boundingRect(QRectF(0, 0, w * 20, 1e6), Qt.TextWordWrap | Qt.AlignCenter, text)
        if need.height() <= h * 20 and need.width() <= w * 20: break
        size -= 0.2
    _text(p, x, y, w, h, text, size, s.ink, bold=False, family="Lato", wrap=True)


def has_bottom(s: GridSpec):
    return bool(s.bottom_title or s.bottom_card or s.bottom_text.strip() or (s.info_where == "bottom" and _info_size(s, 100, 100)[0]))


def is_bottom_face(piece, f, s: GridSpec):
    """Whether this is the underside people see: the sleeve's when there is one, otherwise the base's."""
    return f.role == "floor" and (piece.name == "Sleeve") == bool(s.lid and s.lid_style == "sleeve")


def decorated(piece, s: GridSpec):
    """Pieces whose printed face carries a design that a piece label would spoil."""
    return any(f.role == "lid_top" or (has_bottom(s) and is_bottom_face(piece, f, s)) for f in piece.faces)


def _top_face(p, fw, fh, s: GridSpec, picture, title):
    """The top of the lid: picture, name and game info, arranged so they stay out of each other's way."""
    bw, bh = _info_size(s, fw, fh) if s.info_where == "top" else (0.0, 0.0)
    low_info = bool(bw) and s.info_corner[0] == "b"                  # info in a bottom corner: the name moves up
    if picture is None:
        _title(p, fw * 0.08, fh * (0.12 if low_info and bh > fh * 0.34 else 0.36), fw * 0.84, fh * 0.28, title, min(13.0, fw * 0.1), s)
    else:
        room = max(fw * 0.3, fw - 2 * (bw + 6)) if bw else fw * 0.84
        room = min(room, fw * 0.84)
        _picture(p, picture, (fw - room) / 2, fh * (0.30 if low_info else 0.07), room, fh * 0.62)
        _title(p, fw * 0.08, fh * (0.07 if low_info else 0.73), fw * 0.84, fh * 0.19, title, min(13.0, fw * 0.1), s)
    if bw: _info(p, fw, fh, s)


def _bottom_face(p, fw, fh, s: GridSpec, picture, title):
    bw, bh = _info_size(s, fw, fh) if s.info_where == "bottom" else (0.0, 0.0)
    low_info = bool(bw) and s.info_corner[0] == "b"
    top, end = 6.0, fh - 6.0
    if s.bottom_title:
        band = fh * 0.17
        if low_info:
            _title(p, fw * 0.08, top, fw * 0.84, band, title, min(9.0, fw * 0.07), s); top += band + 2
        else:
            _title(p, fw * 0.08, end - band, fw * 0.84, band, title, min(9.0, fw * 0.07), s); end -= band + 2
    if bw:                                                          # keep the content clear of the info box
        if low_info: end = min(end, fh - bh - 6)
        else: top = max(top, bh + 6)
    left, right, height = 6.0, fw - 6.0, max(4.0, end - top)
    words = s.bottom_text.strip()
    if picture is not None:
        wide = (right - left) * (0.32 if words else 1.0)
        _picture(p, picture, left, top, wide, height); left += wide + 4
    if words:
        _paragraph(p, left, top, right - left, height, words, s)
    if bw: _info(p, fw, fh, s)


def draw_art(p, piece: Piece, s: GridSpec, image=None, bleed=0.0):
    """Colour, pattern, title and pictures on the printed side of a piece, in piece coordinates (mm).
    `image` is the lid picture, or a dict with "picture", "lid", "bottom" and one character per side."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QPainterPath, QPen, QPolygonF
    art = image if isinstance(image, dict) else {"picture": image}
    have = lambda key: art.get(key) if art.get(key) is not None and not art[key].isNull() else None
    path = QPainterPath()
    for poly in piece.cut:
        path.addPolygon(QPolygonF([QPointF(*q) for q in poly])); path.closeSubpath()
    if s.colour.lower() != "#ffffff":
        if bleed:
            p.setPen(QPen(QColor(s.colour), 2 * bleed, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin)); p.drawPath(path)
        p.fillPath(path, QColor(s.colour))
    if s.card_style:
        cell, tint = 3.0, _mix(s.colour, s.ink, 0.07)
        p.save(); p.setClipPath(path, Qt.IntersectClip)
        for row in range(int(piece.h / cell) + 1):
            for col in range(row % 2, int(piece.w / cell) + 1, 2):
                p.fillRect(QRectF(col * cell, row * cell, cell, cell), tint)
        p.restore()
    title = s.title or s.name
    for f in piece.faces:
        bottom = has_bottom(s) and is_bottom_face(piece, f, s)
        if f.role not in ("lid_top", "lid_side") and not bottom: continue
        x, y, w, h = f.x, f.y, f.w, f.h
        if s.card_style and min(w, h) > 14:                               # pixel border round the face
            p.setPen(QPen(QColor(s.ink), 0.7, Qt.SolidLine, Qt.FlatCap, Qt.MiterJoin)); p.setBrush(Qt.NoBrush)
            p.drawPolygon(QPolygonF([QPointF(*q) for q in _stepped(x + 2.2, y + 2.2, w - 4.4, h - 4.4, 0.9)]))
        fw, fh = (h, w) if f.turn in (90, 270) else (w, h)                # upright frame of this face
        p.save(); p.translate(x + w / 2, y + h / 2); p.rotate(f.turn); p.translate(-fw / 2, -fh / 2)
        if f.role == "lid_top" or bottom:
            if s.lid_style == "sleeve" and s.lid_notch != "none" and s.lid:   # clear of the thumb holes
                p.translate(fw * 0.14, 0); fw *= 0.72
            if bottom: _bottom_face(p, fw, fh, s, have("bottom"), title)
            else: _top_face(p, fw, fh, s, have("picture") or have("lid"), title)
        else:
            picture, left, top, deep = have(f.side), 0.0, 0.0, fh
            notch = min(11.0, fh - 4.0, fw / 2 - 5.0) if _has_notch(piece, f, s) else 0.0
            if picture is not None and fh >= 9:
                tall = fh * 0.82
                wide = tall * picture.width() / picture.height()
                if wide < fw * 0.35:
                    _picture(p, picture, 4, (fh - tall) / 2, wide, tall)
                    left = wide + 6
            x0, wide = left, fw - left - (4 if left else 0)
            if notch and fh - notch - 1 >= 11:                            # deep sides: the name sits past the notch
                deep = fh - notch - 1
                top = fh - deep if f.turn == 180 and s.construction == "panels" else 0.0
            elif notch:                                                   # shallow sides: the name sits beside it
                x0 = fw / 2 + notch + 2; wide = fw - x0 - 4
            _title(p, x0, top, wide, deep, title, min(6.0, min(fw, deep) * 0.5), s)
        p.restore()


def face_image(piece, face, s: GridSpec, art, px=4.0, upright=True):
    """One face of a piece as a picture, cut out along the piece's outline (so notches are holes)."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPolygonF, QTransform
    img = QImage(max(1, int(face.w * px)), max(1, int(face.h * px)), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(px, px); p.translate(-face.x, -face.y)
    path = QPainterPath()
    for poly in piece.cut:
        path.addPolygon(QPolygonF([QPointF(*q) for q in poly])); path.closeSubpath()
    p.setClipPath(path)
    p.fillPath(path, QColor(s.colour))
    draw_art(p, piece, s, art)
    p.end()
    return img.transformed(QTransform().rotate(-face.turn)) if upright and face.turn else img


def draw_lines(p, piece: Piece, labels=True):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPen, QPolygonF
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor("#d00000"), 0.25))
    for poly in piece.cut:
        p.drawPolygon(QPolygonF([QPointF(*q) for q in poly]))
    pen = QPen(QColor("#0030d0"), 0.25); pen.setStyle(Qt.DashLine); p.setPen(pen)
    for a, b in piece.fold:
        p.drawLine(QPointF(*a), QPointF(*b))
    if labels:
        y = piece.h * (0.66 if any(f.role == "lid_top" for f in piece.faces) else 0.5)        # below a lid's title
        _text(p, 0, y - 8, piece.w, 8, piece.label, 3.2, "#555555", family="Segoe UI", bold=False)
        _text(p, 0, y, piece.w, 6, f"{piece.w:.1f} x {piece.h:.1f} mm flat", 2.6, "#777777", family="Segoe UI", bold=False)


def draw_sheet(p, sheet, s: GridSpec, image=None, art=True, lines=True, labels=True):
    for it in sheet.items:
        p.save(); p.translate(it.x, it.y)
        if it.rot:
            p.translate(it.part.h, 0); p.rotate(90)
        if art: draw_art(p, it.part, s, image)
        if lines: draw_lines(p, it.part, labels and not (art and decorated(it.part, s)))
        p.restore()


def tiles(piece, uw, uh, overlap=10.0):
    """Offsets of the pages a large piece is split over, turned if that needs fewer of them."""
    count = lambda size, room: 1 if size <= room else 1 + math.ceil((size - room) / (room - overlap))
    turned = count(piece.h, uw) * count(piece.w, uh) < count(piece.w, uw) * count(piece.h, uh)
    w, h = (piece.h, piece.w) if turned else (piece.w, piece.h)
    nx, ny = count(w, uw), count(h, uh)
    return turned, nx, ny, [(i * (uw - overlap), j * (uh - overlap)) for j in range(ny) for i in range(nx)]


# ------------------------------------------------------------------------------ exports

def _writer(path, s, title):
    from PySide6.QtCore import QMarginsF, QSizeF
    from PySide6.QtGui import QPageSize, QPainter, QPdfWriter
    w = QPdfWriter(str(path)); w.setResolution(600); w.setTitle(title)
    w.setPageSize(QPageSize(QSizeF(s.sheet_w, s.sheet_h), QPageSize.Millimeter)); w.setPageMargins(QMarginsF(0, 0, 0, 0))
    p = QPainter(w); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
    return w, p


def export_template(box: Box, path, image=None) -> int:
    """The printable guide: an instruction page, then every piece at actual size with cut and fold lines. Returns the page count."""
    from PySide6.QtCore import QLineF, QRectF
    from PySide6.QtGui import QColor, QPen
    from .printexport import patch_mediabox
    s = box.spec
    tmp = str(path) + ".part"
    w, p = _writer(tmp, s, s.name)
    k = 600 / 25.4
    m = max(8.0, s.sheet_margin)
    uw, uh = s.sheet_w - 2 * m, s.sheet_h - 2 * m - 6

    def page(first=False):
        if not first: w.newPage()
        p.resetTransform(); p.scale(k, k)

    def footer(n, note):
        _text(p, m, s.sheet_h - m - 4, uw, 4, f"{s.name} - page {n} - print at 100% - {note}", 2.5, "#555555", family="Segoe UI", bold=False)

    page(True)
    _text(p, m, m, uw, 10, s.name, 6.5, "#000000", family="Segoe UI")
    o = box.dims["outer"]
    y = m + 14
    lines = [f"Material: {MATERIALS.get(s.material, MATERIALS['custom'])[0]}, {s.paper_t:g} mm.  Build: {CONSTRUCTIONS[s.construction].lower()}.",
             f"Base outside {o[0]:.1f} x {o[1]:.1f} mm, walls {box.dims['wall']:g} mm.  {box.dims['rows']} row(s) x {box.dims['cols']} column(s).",
             "Red solid line = cut.   Blue dashed line = fold."]
    lines += [f"{i}. {text}" for i, text in enumerate(box.steps, 1)]
    lines += ["", "Pieces:"] + [f"   {pc.name}: {pc.w:.1f} x {pc.h:.1f} mm" + (f"  (cut {pc.copies})" if pc.copies > 1 else "") for pc in box.pieces]
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QFont
    f = QFont("Segoe UI"); f.setPixelSize(64)
    p.save(); p.translate(m, y); p.scale(0.05, 0.05); p.setFont(f); p.setPen(QColor("#000000"))
    p.drawText(QRectF(0, 0, uw * 20, (s.sheet_h - y - m - 25) * 20), Qt.TextWordWrap, "\n\n".join(t for t in lines[:-len(box.pieces) - 2]) + "\n\n" + "\n".join(lines[-len(box.pieces) - 1:]))
    p.restore()
    ry = s.sheet_h - m - 14                                          # the 50 mm check ruler
    p.setPen(QPen(QColor("#000000"), 0.3)); p.drawLine(QLineF(m, ry, m + 50, ry))
    for x in range(0, 51, 10):
        p.drawLine(QLineF(m + x, ry - 2, m + x, ry + 2))
    _text(p, m, ry + 2, 50, 5, "this line must be exactly 50 mm", 2.5, "#000000", family="Segoe UI", bold=False)
    n = 1
    footer(n, "instructions")

    small = [(pc, pc.copies) for pc in box.pieces if pc.name not in box.oversize]
    packed, _ = G.pack(small, s.sheet_w, s.sheet_h - 6, m, 4.0)
    for sh in packed:
        page(); n += 1
        draw_sheet(p, sh, s, image)
        footer(n, "cut along the red lines")

    for pc in [x for x in box.pieces if x.name in box.oversize]:
        turned, nx, ny, offsets = tiles(pc, uw, uh)
        for index, (ox, oy) in enumerate(offsets):
            page(); n += 1
            p.save(); p.setClipRect(QRectF(m, m, uw, uh)); p.translate(m - ox, m - oy)
            if turned:
                p.translate(pc.h, 0); p.rotate(90)
            draw_art(p, pc, s, image); draw_lines(p, pc, not decorated(pc, s))
            p.restore()
            pen = QPen(QColor("#888888"), 0.2); pen.setStyle(Qt.DotLine); p.setPen(pen); p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(m, m, uw, uh))
            if index % nx: p.drawLine(QLineF(m + 10, m, m + 10, m + uh))           # tape the previous sheet up to here
            if index // nx: p.drawLine(QLineF(m, m + 10, m + uw, m + 10))
            footer(n, f"{pc.name}: part {index % nx + 1},{index // nx + 1} of {nx} x {ny} (10 mm overlap, match the dotted lines)")
    p.end()
    patch_mediabox(tmp, s.sheet_w, s.sheet_h)
    os.replace(tmp, path)
    return n


def mark_pages(box: Box, settings):
    """One piece per page, centred, for Silhouette print-and-cut. Returns (sheets, names of pieces outside the marks)."""
    from .layout import studio_zones
    s = box.spec
    zones = studio_zones(s.sheet_w, s.sheet_h, settings)
    mx, my = settings.pc_margin_x, settings.pc_margin_y
    pages, bad = [], []
    for pc in box.pieces:
        placed = None
        for rot in (0, 90):
            w, h = (pc.h, pc.w) if rot else (pc.w, pc.h)
            if w > s.sheet_w - 2 * mx - 1 or h > s.sheet_h - 2 * my:
                continue
            it = G.Placed(pc, (s.sheet_w - w) / 2, (s.sheet_h - h) / 2, rot)
            pts = [it.tf(q) for poly in pc.cut for q in poly]
            # walk the outline as well: an edge may cross a corner square although no vertex lies in it
            dense = [(a[0] + (b[0] - a[0]) * i / 40, a[1] + (b[1] - a[1]) * i / 40)
                     for a, b in zip(pts, pts[1:] + pts[:1]) for i in range(40)]
            if any(z.x < x < z.x + z.w and z.y < y < z.y + z.h for z in zones for x, y in dense):
                continue
            placed = it; break
        if placed is None:
            bad.append(pc.name)
        else:
            sheet = G.Sheet(s.sheet_w, s.sheet_h); sheet.items.append(placed)
            pages.append((pc, sheet))
    return pages, bad


def export_print_cut(box: Box, folder, settings, image=None):
    """PDF with artwork and registration marks, plus one DXF per page at the same positions. Returns (files, skipped pieces)."""
    from .printexport import draw_registration_marks, patch_mediabox
    s = box.spec
    pages, bad = mark_pages(box, settings)
    if not pages:
        return [], bad
    os.makedirs(folder, exist_ok=True)
    base = _safe(s.name)
    pdf = os.path.join(folder, f"{base}_print.pdf")
    w, p = _writer(pdf, s, s.name)
    mx, my = settings.pc_margin_x, settings.pc_margin_y
    out = [pdf]
    for n, (pc, sheet) in enumerate(pages, 1):
        if n > 1: w.newPage()
        p.resetTransform(); p.scale(600 / 25.4, 600 / 25.4)
        it = sheet.items[0]
        p.save(); p.translate(it.x, it.y)
        if it.rot:
            p.translate(pc.h, 0); p.rotate(90)
        draw_art(p, pc, s, image, bleed=1.0); p.restore()
        draw_registration_marks(p, [dict(kind="arm", x=x, y=y, sx=sx, sy=sy, length=settings.pc_mark_len, thickness=settings.pc_mark_thickness)
                                    for x, y, sx, sy in ((mx, my, 1, 1), (s.sheet_w - mx, my, -1, 1), (mx, s.sheet_h - my, 1, -1), (s.sheet_w - mx, s.sheet_h - my, -1, -1))])
        shifted = G.Sheet(s.sheet_w, s.sheet_h)
        shifted.items.append(G.Placed(pc, it.x + settings.cut_offset_x, it.y + settings.cut_offset_y, it.rot))
        times = f"_cut{pc.copies}x" if pc.copies > 1 else ""
        dxf = os.path.join(folder, f"{base}_page{n}_{_safe(pc.name)}{times}.dxf")
        open(dxf, "w", newline="\n").write(G.sheet_dxf(shifted, s)); out.append(dxf)
    p.end(); patch_mediabox(pdf, s.sheet_w, s.sheet_h)
    return out, bad


def export_cut_files(box: Box, folder):
    """Plain DXF and SVG of the packed pieces (no artwork, no registration marks)."""
    os.makedirs(folder, exist_ok=True)
    base, out = _safe(box.spec.name), []
    for i, sh in enumerate(box.sheets, 1):
        for ext, make in (("dxf", lambda: G.sheet_dxf(sh, box.spec)), ("svg", lambda: G.sheet_svg(sh, box.spec, False))):
            path = os.path.join(folder, f"{base}_sheet{i}.{ext}")
            open(path, "w", encoding="utf-8", newline="\n").write(make()); out.append(path)
    return out


def _safe(name):
    return "".join(c if c.isalnum() or c in "-_ " else "_" for c in name).strip() or "box"
