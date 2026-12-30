"""Non-destructive layer editing operations, undo history, snapping, templates and clipboard.

Everything operates on the plain data model so it is fully testable without a GUI.
"""
from __future__ import annotations

import copy
import json
import math
import os
import zipfile

from .geometry import Affine
from .model import (Design, Layer, Template, clone, find_layer, from_dict, new_id, to_dict, walk_layers, default_props)


class TemplateConflict(Exception):
    """Applying a template would overwrite an existing design: needs explicit confirmation."""


# ------------------------------------------------------------------ geometry

def layer_matrix(l: Layer) -> Affine:
    """Local (0..w, 0..h) -> parent coordinates (mm), matching render.layer_transform_apply."""
    cx, cy = l.x + l.w / 2, l.y + l.h / 2
    m = Affine.translate(cx, cy) @ Affine.rotate(l.rotation)
    if l.flip_h or l.flip_v:
        m = m @ Affine.scale(-1 if l.flip_h else 1, -1 if l.flip_v else 1)
    return m @ Affine.translate(-l.w / 2, -l.h / 2)


def layer_corners(l: Layer):
    m = layer_matrix(l)
    return [m.apply(0, 0), m.apply(l.w, 0), m.apply(l.w, l.h), m.apply(0, l.h)]


def layer_bounds(l: Layer):
    """Axis-aligned bounds (x0, y0, x1, y1) of the transformed layer."""
    pts = layer_corners(l)
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def union_bounds(layers):
    bs = [layer_bounds(l) for l in layers]
    return min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)


def hit_test(layers, x, y, include_locked=False):
    """Top-most layer containing the point, searching top to bottom."""
    for l in reversed(layers):
        if not l.visible or (l.locked and not include_locked):
            continue
        try:
            lx, ly = layer_matrix(l).inverse().apply(x, y)
        except ValueError:
            continue
        if 0 <= lx <= l.w and 0 <= ly <= l.h:
            return l
    return None


def _get_siblings(design: Design, lid):
    """(list containing layer, index)."""
    def rec(lst):
        for i, l in enumerate(lst):
            if l.id == lid:
                return lst, i
            if l.children:
                r = rec(l.children)
                if r:
                    return r
        return None
    return rec(design.layers)


# ------------------------------------------------------------------ basic operations

def add_layer(design: Design, layer: Layer, index=None):
    if index is None:
        design.layers.append(layer)
    else:
        design.layers.insert(index, layer)
    return layer


def remove_layers(design: Design, ids):
    for lid in ids:
        r = _get_siblings(design, lid)
        if r:
            r[0].pop(r[1])


def duplicate_layers(design: Design, ids, offset=(3.0, 3.0)):
    new = []
    for lid in ids:
        r = _get_siblings(design, lid)
        if not r:
            continue
        lst, i = r
        c = clone(lst[i]); _reid(c)
        c.name = lst[i].name + " copy"
        c.x += offset[0]; c.y += offset[1]
        _shift_children(c, offset)
        lst.insert(i + 1, c); new.append(c)
    return new


def _reid(l: Layer):
    l.id = new_id("l_")
    for c in l.children:
        _reid(c)


def _shift_children(l: Layer, off):
    for c in l.children:
        c.x += off[0]; c.y += off[1]
        _shift_children(c, off)


def reorder(design: Design, lid, where):
    """where: 'front' | 'back' | 'up' | 'down' (list order is bottom -> top)."""
    r = _get_siblings(design, lid)
    if not r:
        return
    lst, i = r
    l = lst.pop(i)
    j = {"front": len(lst), "back": 0, "up": min(i + 1, len(lst)), "down": max(i - 1, 0)}[where]
    lst.insert(j, l)


def move_to_index(design: Design, lid, index):
    r = _get_siblings(design, lid)
    if r:
        l = r[0].pop(r[1]); r[0].insert(max(0, min(index, len(r[0]))), l)


def flip_layers(layers, horizontal=True):
    """Mirror the selection about its own bounding box centre."""
    x0, y0, x1, y1 = union_bounds(layers)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    for l in layers:
        ox, oy = l.x, l.y
        lcx, lcy = l.x + l.w / 2, l.y + l.h / 2
        if horizontal:
            l.x = 2 * cx - lcx - l.w / 2; l.flip_h = not l.flip_h
        else:
            l.y = 2 * cy - lcy - l.h / 2; l.flip_v = not l.flip_v
        l.rotation = (-l.rotation) % 360
        _shift_children(l, (l.x - ox, l.y - oy))


def move_layers(layers, dx, dy):
    for l in layers:
        l.x += dx; l.y += dy
        _shift_children(l, (dx, dy))


def rotate_layers(layers, deg, center=None):
    """Rotate the selection about `center` (default: union centre). Each layer orbits the centre and turns.
    Group children follow because the group's own rotation transforms them."""
    if center is None:
        x0, y0, x1, y1 = union_bounds(layers)
        center = ((x0 + x1) / 2, (y0 + y1) / 2)
    R = Affine.rotate(deg, *center)
    for l in layers:
        ox, oy = l.x, l.y
        cx, cy = R.apply(l.x + l.w / 2, l.y + l.h / 2)
        _set_center(l, cx, cy)
        _shift_children(l, (l.x - ox, l.y - oy))
        l.rotation = (l.rotation + deg) % 360


def _set_center(l, cx, cy):
    l.x, l.y = cx - l.w / 2, cy - l.h / 2


def scale_layers(layers, sx, sy, anchor):
    """Scale positions/sizes about `anchor` (works for rotated layers as a size/centre scale)."""
    ax, ay = anchor
    for l in layers:
        cx, cy = l.x + l.w / 2, l.y + l.h / 2
        ncx, ncy = ax + (cx - ax) * sx, ay + (cy - ay) * sy
        l.w *= abs(sx) if l.type != "text" or True else 1; l.h *= abs(sy)
        _set_center(l, ncx, ncy)
        if l.type == "text":
            l.props["size_pt"] = float(l.props.get("size_pt", 12)) * (abs(sx) + abs(sy)) / 2
        for c in l.children:
            scale_layers([c], sx, sy, anchor)


_STYLE_MM = ("stroke_w", "radius", "clip_radius", "outline_w", "shadow_dx", "shadow_dy", "letter_spacing", "divider_gap", "divider_w")


def refit_group(g: Layer):
    """Make a group's box hug its contents again without moving anything on the card."""
    if g.type != "group" or not g.children:
        return
    for c in g.children:
        refit_group(c)
    x0, y0, x1, y1 = union_bounds(g.children)
    ux, uy = (x0 + x1) / 2, (y0 + y1) / 2
    nx, ny = layer_matrix(g).apply(ux - g.x, uy - g.y)      # where the contents' centre is drawn now
    _shift_children(g, (nx - ux, ny - uy))                  # a rotated/flipped group pivots on its box centre
    g.w, g.h = x1 - x0, y1 - y0
    _set_center(g, nx, ny)


def resize_group(g: Layer, cx, cy, w, h):
    """Give a group a new centre and size, scaling everything inside it to match."""
    sx, sy = w / max(g.w, 1e-6), h / max(g.h, 1e-6)
    ox, oy = g.x + g.w / 2, g.y + g.h / 2
    s = (abs(sx) + abs(sy)) / 2

    def rec(c):
        ccx, ccy = c.x + c.w / 2, c.y + c.h / 2
        fx, fy = sx, sy
        if 45 < c.rotation % 180 < 135:                     # a child turned on its side swaps its own axes
            fx, fy = sy, sx
        c.w *= fx; c.h *= fy
        _set_center(c, cx + (ccx - ox) * sx, cy + (ccy - oy) * sy)
        if c.type == "text":
            c.props["size_pt"] = float(c.props.get("size_pt", 12)) * s
        for k in _STYLE_MM:
            if c.props.get(k):
                c.props[k] = float(c.props[k]) * s
        for k in c.children:
            rec(k)

    for c in g.children:
        rec(c)
    g.w, g.h = w, h
    _set_center(g, cx, cy)


def set_layer_box(l: Layer, x=None, y=None, w=None, h=None):
    if l.type == "group" and l.children:
        nx, ny = l.x if x is None else x, l.y if y is None else y
        _shift_children(l, (nx - l.x, ny - l.y)); l.x, l.y = nx, ny
        nw, nh = l.w if w is None else max(0.01, w), l.h if h is None else max(0.01, h)
        if abs(nw - l.w) > 1e-6 or abs(nh - l.h) > 1e-6:
            resize_group(l, nx + nw / 2, ny + nh / 2, nw, nh)
        return
    if w is not None: l.w = max(0.01, w)
    if h is not None: l.h = max(0.01, h)
    if x is not None: l.x = x
    if y is not None: l.y = y


# ------------------------------------------------------------------ groups

def group_layers(design: Design, ids, name="Group") -> Layer | None:
    items = []
    for lid in ids:
        r = _get_siblings(design, lid)
        if r:
            items.append(r)
    if not items:
        return None
    lst = items[0][0]
    if any(r[0] is not lst for r in items):
        return None          # only siblings can be grouped
    layers = [lst[i] for _, i in sorted(items, key=lambda r: r[1])]
    x0, y0, x1, y1 = union_bounds(layers)
    top = max(i for _, i in items)
    for l in layers:
        lst.remove(l)
    g = Layer.make("group", name=name, x=x0, y=y0, w=x1 - x0, h=y1 - y0)
    g.children = layers
    lst.insert(min(top - len(layers) + 1, len(lst)), g)
    return g


def ungroup(design: Design, gid):
    r = _get_siblings(design, gid)
    if not r or r[0][r[1]].type != "group":
        return []
    lst, i = r
    g = lst.pop(i)
    cx, cy = g.x + g.w / 2, g.y + g.h / 2
    M = Affine.translate(cx, cy) @ Affine.rotate(g.rotation) @ Affine.scale(-1 if g.flip_h else 1, -1 if g.flip_v else 1) @ Affine.translate(-cx, -cy)
    out = []
    for c in g.children:
        ccx, ccy = M.apply(c.x + c.w / 2, c.y + c.h / 2)
        Rg = Affine.rotate(g.rotation)
        Fg = Affine.scale(-1 if g.flip_h else 1, -1 if g.flip_v else 1)
        Rc = Affine.rotate(c.rotation)
        Fc = Affine.scale(-1 if c.flip_h else 1, -1 if c.flip_v else 1)
        L = Rg @ Fg @ Rc @ Fc
        det = L.a * L.d - L.b * L.c
        if det < 0:
            Lr = L @ Affine.scale(-1, 1)
            c.flip_h, c.flip_v = True, False
        else:
            Lr = L; c.flip_h = c.flip_v = False
        c.rotation = math.degrees(math.atan2(Lr.b, Lr.a)) % 360
        _set_center(c, ccx, ccy)
        c.opacity *= g.opacity
        out.append(c)
    for k, c in enumerate(out):
        lst.insert(i + k, c)
    return out


# ------------------------------------------------------------------ alignment & distribution

def align_layers(layers, mode, to=None):
    """mode: left|hcenter|right|top|vcenter|bottom. `to` = (x0,y0,x1,y1) reference (default: selection bounds)."""
    ref = to or union_bounds(layers)
    for l in layers:
        x0, y0, x1, y1 = layer_bounds(l)
        dx = dy = 0.0
        if mode == "left": dx = ref[0] - x0
        elif mode == "right": dx = ref[2] - x1
        elif mode == "hcenter": dx = (ref[0] + ref[2]) / 2 - (x0 + x1) / 2
        elif mode == "top": dy = ref[1] - y0
        elif mode == "bottom": dy = ref[3] - y1
        elif mode == "vcenter": dy = (ref[1] + ref[3]) / 2 - (y0 + y1) / 2
        move_layers([l], dx, dy)


def distribute_layers(layers, axis="h"):
    """Equal gaps between layers along an axis (needs >= 3)."""
    if len(layers) < 3:
        return
    i0, i1 = (0, 2) if axis == "h" else (1, 3)
    ordered = sorted(layers, key=lambda l: layer_bounds(l)[i0])
    first, last = layer_bounds(ordered[0]), layer_bounds(ordered[-1])
    total = last[i1] - first[i0]
    sizes = [layer_bounds(l)[i1] - layer_bounds(l)[i0] for l in ordered]
    gap = (total - sum(sizes)) / (len(ordered) - 1)
    pos = first[i0]
    for l, sz in zip(ordered, sizes):
        b = layer_bounds(l)
        d = pos - b[i0]
        move_layers([l], d if axis == "h" else 0, d if axis == "v" else 0)
        pos += sz + gap


# ------------------------------------------------------------------ snapping

def snap_rect(rect, targets_x, targets_y, threshold):
    """rect=(x0,y0,x1,y1); targets are candidate x / y lines. Returns (dx, dy, hit_x, hit_y) aligning
    the rect's left/centre/right (top/centre/bottom) with the nearest target within threshold."""
    def best(points, targets):
        b = None
        for p in points:
            for t in targets:
                d = t - p
                if abs(d) <= threshold and (b is None or abs(d) < abs(b[0])):
                    b = (d, t)
        return b
    x0, y0, x1, y1 = rect
    bx = best((x0, (x0 + x1) / 2, x1), targets_x)
    by = best((y0, (y0 + y1) / 2, y1), targets_y)
    return (bx[0] if bx else 0.0, by[0] if by else 0.0, bx[1] if bx else None, by[1] if by else None)


def snap_targets(design: Design, exclude_ids=(), grid=None, use_guides=True, use_edges=True, use_objects=True):
    xs, ys = [], []
    if use_edges:
        xs += [0.0, design.width / 2, design.width]; ys += [0.0, design.height / 2, design.height]
        m = design.safe_margin
        xs += [m, design.width - m]; ys += [m, design.height - m]
    if use_guides:
        xs += list(design.guides_v); ys += list(design.guides_h)
    if use_objects:
        for l in walk_layers(design.layers):
            if l.id in exclude_ids or l.type == "group" and False:
                continue
            x0, y0, x1, y1 = layer_bounds(l)
            xs += [x0, (x0 + x1) / 2, x1]; ys += [y0, (y0 + y1) / 2, y1]
    return xs, ys


def snap_to_grid(v, grid):
    return round(v / grid) * grid if grid and grid > 0 else v


# ------------------------------------------------------------------ clipboard

def copy_layers(design: Design, ids) -> str:
    items = []
    for lid in ids:
        l = find_layer(design.layers, lid)
        if l:
            items.append(to_dict(l))
    return json.dumps({"cps_layers": items})


def paste_layers(design: Design, text: str, offset=(2.0, 2.0)):
    try:
        data = json.loads(text)["cps_layers"]
    except Exception:
        return []
    out = []
    for d in data:
        l = from_dict(Layer, d); _reid(l)
        l.x += offset[0]; l.y += offset[1]; _shift_children(l, offset)
        design.layers.append(l); out.append(l)
    return out


# ------------------------------------------------------------------ undo / redo

class DesignHistory:
    """Snapshot based undo/redo of a design's content. Edits never touch the original asset files."""

    def __init__(self, design: Design, limit=200):
        self.design = design; self.limit = limit
        self.stack = [self._snap()]; self.pos = 0; self.labels = ["initial"]

    def _snap(self):
        d = self.design
        return json.dumps({"layers": to_dict(d.layers), "w": d.width, "h": d.height, "r": d.radius, "bg": d.background,
                           "gv": d.guides_v, "gh": d.guides_h}, sort_keys=True)

    def _restore(self, s):
        o = json.loads(s); d = self.design
        d.layers = [from_dict(Layer, x) for x in o["layers"]]
        d.width, d.height, d.radius, d.background = o["w"], o["h"], o["r"], o["bg"]
        d.guides_v, d.guides_h = o["gv"], o["gh"]

    def commit(self, label="edit"):
        s = self._snap()
        if s == self.stack[self.pos]:
            return False
        del self.stack[self.pos + 1:]; del self.labels[self.pos + 1:]
        self.stack.append(s); self.labels.append(label); self.pos += 1
        if len(self.stack) > self.limit:
            self.stack.pop(0); self.labels.pop(0); self.pos -= 1
        return True

    @property
    def can_undo(self): return self.pos > 0
    @property
    def can_redo(self): return self.pos < len(self.stack) - 1

    def undo(self):
        if self.can_undo:
            self.pos -= 1; self._restore(self.stack[self.pos]); return True
        return False

    def redo(self):
        if self.can_redo:
            self.pos += 1; self._restore(self.stack[self.pos]); return True
        return False


# ------------------------------------------------------------------ templates & artwork

def design_has_content(d: Design | None) -> bool:
    return bool(d and d.layers)


def make_template_from_design(project, design: Design, name, kind="card", keep_artwork_as_placeholder=True) -> Template:
    """Convert a design into a reusable template. The main artwork image becomes a replaceable placeholder."""
    t = Template(name=name, kind=kind, design=clone(design))
    t.design.id = new_id("d_")
    for l in walk_layers(t.design.layers):
        l.id = new_id("l_") if False else l.id
    if keep_artwork_as_placeholder:
        art = main_artwork_layer(t.design)
        if art is not None:
            art.props["placeholder"] = True
    project.data.templates[t.id] = t
    project.touch()
    return t


def make_template_from_layers(project, design: Design, ids, name, kind="group") -> Template:
    layers = []
    for lid in ids:
        l = find_layer(design.layers, lid)
        if l:
            c = clone(l); _reid(c); layers.append(c)
    t = Template(name=name, kind=kind, layers=layers)
    project.data.templates[t.id] = t
    project.touch()
    return t


def main_artwork_layer(design: Design) -> Layer | None:
    """The replaceable artwork: first placeholder image layer, else the largest print image layer."""
    imgs = [l for l in walk_layers(design.layers) if l.type == "image" and l.role == "print"]
    for l in imgs:
        if l.props.get("placeholder"):
            return l
    return max(imgs, key=lambda l: l.w * l.h, default=None)


def replace_artwork(design: Design, asset_hash: str, keep_placeholder_flag=False):
    """Swap the artwork while keeping the entire layout. Original asset stays in the project."""
    art = main_artwork_layer(design)
    if art is None:
        return None
    art.props["asset"] = asset_hash
    if not keep_placeholder_flag:
        art.props["placeholder"] = False
    return art


def create_card_design_from_template(project, template: Template, name=None, artwork_hash=None) -> Design:
    src = template.design if template.design is not None else Design(name=template.name)
    d = clone(src); d.id = new_id("d_"); d.name = name or template.name
    for l in walk_layers(d.layers):
        pass
    for l in d.layers:
        _reid(l)
    if artwork_hash:
        replace_artwork(d, artwork_hash)
    project.data.designs[d.id] = d
    project.touch()
    return d


def apply_template_to_card(project, card, template: Template, confirm_overwrite=False, keep_artwork=True):
    """Apply a template's layout to a card. Refuses to overwrite an existing design unless confirmed."""
    cur = project.data.designs.get(card.front)
    if design_has_content(cur) and not confirm_overwrite:
        raise TemplateConflict(f"Card '{card.name}' already has a design; confirmation required")
    art_hash = None
    if cur is not None and keep_artwork:
        a = main_artwork_layer(cur)
        art_hash = a.props.get("asset") if a else None
    d = create_card_design_from_template(project, template, cur.name if cur else card.name, art_hash or None)
    d.width, d.height, d.radius = card.width, card.height, card.radius
    card.front = d.id
    return d


def insert_template_layers(design: Design, template: Template):
    """Add a layer-set template (group / text layout / decorative / finishing mask) to a design."""
    src = template.layers or (template.design.layers if template.design else [])
    out = []
    for l in src:
        c = clone(l); _reid(c); design.layers.append(c); out.append(c)
    return out


# ------------------------------------------------------------------ template / profile import & export

def export_template(project, template: Template, path):
    """Self-contained .cpstpl (zip): template.json + the assets it references."""
    hashes = set()
    def scan(layers):
        for l in layers:
            if l.props.get("asset"): hashes.add(l.props["asset"])
            scan(l.children)
    scan(template.layers)
    if template.design: scan(template.design.layers)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("template.json", json.dumps({"format": 1, "template": to_dict(template),
                                                "assets": {h: to_dict(project.data.assets[h]) for h in hashes if h in project.data.assets}},
                                               ensure_ascii=False, indent=1), compress_type=zipfile.ZIP_DEFLATED)
        for h in hashes:
            p = project.asset_path(h)
            if p:
                z.write(p, f"assets/{p.name}", compress_type=zipfile.ZIP_STORED)


def import_template(project, path) -> Template:
    from .model import AssetInfo
    with zipfile.ZipFile(path) as z:
        obj = json.loads(z.read("template.json").decode("utf-8"))
        t = from_dict(Template, obj["template"])
        for h, info in obj.get("assets", {}).items():
            ai = from_dict(AssetInfo, info)
            if h not in project.data.assets:
                data = z.read(f"assets/{h}.{ai.ext}")
                project.add_asset_bytes(data, f"{h}.{ai.ext}", ai.kind)
    t.id = new_id("t_")
    project.data.templates[t.id] = t
    project.touch()
    return t


def export_profiles(project, path):
    from .model import to_dict as td
    d = {"format": 1, "materials": td(project.data.materials), "printers": td(project.data.printers),
         "plotters": td(project.data.plotters), "calibrations": td(project.data.calibrations)}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)


def import_profiles(project, path, overwrite=False):
    from .model import MaterialProfile, PrinterProfile, PlotterProfile, FrontBackCalibration
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    n = 0
    for key, cls, store in (("materials", MaterialProfile, project.data.materials), ("printers", PrinterProfile, project.data.printers),
                            ("plotters", PlotterProfile, project.data.plotters), ("calibrations", FrontBackCalibration, project.data.calibrations)):
        for k, v in d.get(key, {}).items():
            if k in store and not overwrite:
                continue
            store[k] = from_dict(cls, v); n += 1
    project.touch()
    return n
