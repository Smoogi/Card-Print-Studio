"""Cutting geometry export: SVG and DXF (R12) plus an independent DXF/SVG reader used for validation.

Coordinates in the files are millimetres. SVG keeps the sheet frame (origin top-left, Y down).
DXF uses the CAD convention (origin bottom-left, Y up): y_dxf = sheet_h - y.
Shared cut lines are emitted once. Registration marks and the sheet outline live on their own
layers so they can be used as alignment references and removed before cutting.
"""
from __future__ import annotations

import math
import os
import re

from .geometry import Arc, Line, dedupe_segments, merge_collinear, rounded_rect_segments
from .layout import LayoutResult


def contours_for_sheet(sheet, project=None, simplify=0.05):
    """Segments (Lines/Arcs) for every placement on a sheet; shared edges removed."""
    segs = []
    for pl in sheet.placements:
        d = project.data.designs.get(pl.inst.front) if project is not None else None
        if d is not None and d.contour_mode == "alpha":
            segs += alpha_contour_segments(project, d, pl, simplify)
        else:
            segs += rounded_rect_segments(pl.x, pl.y, pl.w, pl.h, pl.radius)
    return clean_segments(segs)


def clean_segments(segs):
    segs = dedupe_segments(segs)
    lines = [s for s in segs if isinstance(s, Line)]
    arcs = [s for s in segs if isinstance(s, Arc)]
    return merge_collinear(lines) + arcs


def alpha_contour_segments(project, design, pl, simplify_mm=0.05):
    """Custom contour traced from the artwork's alpha channel (outer silhouettes), transformed to the placement."""
    import cv2
    import numpy as np
    from PySide6.QtGui import QImage
    from .render import ImageCache, RenderContext, qimage_to_np, render_to_image
    ppm = 10.0
    ctx = RenderContext(project, ImageCache(project), role="print")
    img = render_to_image(design, ctx, ppm * 25.4)
    a = qimage_to_np(img)[:, :, 3]
    mask = (a > 127).astype(np.uint8)
    cs, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    segs = []
    for c in cs:
        if cv2.contourArea(c) < 4:
            continue
        c = cv2.approxPolyDP(c, max(0.5, simplify_mm * ppm), True)[:, 0, :].astype(float) / ppm
        pts = []
        for (x, y) in c:
            lx, ly = x - design.width / 2, y - design.height / 2          # centred on the card
            th = math.radians(pl.rot)
            rx = lx * math.cos(th) - ly * math.sin(th)
            ry = lx * math.sin(th) + ly * math.cos(th)
            pts.append((pl.x + pl.w / 2 + rx, pl.y + pl.h / 2 + ry))
        for i in range(len(pts)):
            x0, y0 = pts[i]; x1, y1 = pts[(i + 1) % len(pts)]
            segs.append(Line(x0, y0, x1, y1))
    return segs


# ------------------------------------------------------------------------------ SVG

def _f(v): return ("%.4f" % v).rstrip("0").rstrip(".") if abs(v) > 1e-9 else "0"


def segments_to_svg_path(segs):
    parts = []
    for s in segs:
        if isinstance(s, Line):
            parts.append(f"M{_f(s.x0)} {_f(s.y0)}L{_f(s.x1)} {_f(s.y1)}")
        else:
            x0, y0 = s.point(0); x1, y1 = s.point(1)
            large = 1 if abs(s.a1 - s.a0) > 180 else 0
            parts.append(f"M{_f(x0)} {_f(y0)}A{_f(s.r)} {_f(s.r)} 0 {large} 1 {_f(x1)} {_f(y1)}")
    return " ".join(parts)


def marks_to_lines(marks):
    """Registration mark centre-lines as Line segments (for CAD/SVG reference layers)."""
    out = []
    for m in marks:
        x, y, sx, sy, L = m["x"], m["y"], m["sx"], m["sy"], m["length"]
        if m["kind"] == "square":
            out += [Line(x - 2.5, y - 2.5, x + 2.5, y - 2.5), Line(x + 2.5, y - 2.5, x + 2.5, y + 2.5),
                    Line(x + 2.5, y + 2.5, x - 2.5, y + 2.5), Line(x - 2.5, y + 2.5, x - 2.5, y - 2.5)]
        else:
            out += [Line(x, y, x + sx * L, y), Line(x, y, x, y + sy * L)]
    return out


def sheet_svg(layout: LayoutResult, sheet, project=None, include_marks=True, simplify=0.05, stroke="#ff0000", cards_only=False) -> str:
    """cards_only: only the card outlines - no registration marks and no sheet outline (nothing that must be deleted before cutting)."""
    if cards_only: include_marks = False
    W, H = layout.sheet_w, layout.sheet_h
    segs = contours_for_sheet(sheet, project, simplify)
    lines = [s for s in segs if isinstance(s, Line)]
    arcs = [s for s in segs if isinstance(s, Arc)]
    out = [f'<?xml version="1.0" encoding="UTF-8"?>',
           (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W * 72 / 25.4:.4f}pt" height="{H * 72 / 25.4:.4f}pt" viewBox="0 0 {_f(W)} {_f(H)}">' if cards_only
            else f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(W)}mm" height="{_f(H)}mm" viewBox="0 0 {_f(W)} {_f(H)}">'),
           ]
    if not cards_only:
        out.append(f'<g id="sheet-outline" fill="none" stroke="#0000ff" stroke-width="0.1"><rect x="0" y="0" width="{_f(W)}" height="{_f(H)}"/></g>')
    if include_marks and layout.marks:
        out.append('<g id="registration-marks" fill="none" stroke="#000000" stroke-width="%s">' % _f(layout.marks[0]["thickness"]))
        for ln in marks_to_lines(layout.marks):
            out.append(f'<path d="M{_f(ln.x0)} {_f(ln.y0)}L{_f(ln.x1)} {_f(ln.y1)}"/>')
        out.append("</g>")
    out.append(f'<g id="cut" fill="none" stroke="{stroke}" stroke-width="0.1">')
    out.append(f'<path d="{segments_to_svg_path(lines + arcs)}"/>')
    out.append("</g></svg>")
    return "\n".join(out)


# ------------------------------------------------------------------------------ DXF

def _dxf_arc_angles(a: Arc):
    s = (-a.a1) % 360.0
    e = (-a.a0) % 360.0
    return s, e


def sheet_dxf(layout: LayoutResult, sheet, project=None, include_marks=True, simplify=0.05, cards_only=False) -> str:
    if cards_only: include_marks = False
    """AutoCAD R12 ASCII DXF: layers CUT (cards), REG_MARKS, SHEET."""
    W, H = layout.sheet_w, layout.sheet_h
    # Cards-only (Silhouette Print & Cut) files use Studio's convention: with DXF import = As-is, Studio puts the DXF origin at the
    # TOP-left of the page and Y grows downward as -Y (measured in Studio), so a line y mm below the page top is written as -y.
    # The other exports keep the usual CAD convention (origin bottom-left, y up).
    yf = (lambda y: -y) if cards_only else (lambda y: H - y)
    o = []
    add = o.append

    def pair(code, val): add(f"{code}\n{val}")
    pair(0, "SECTION"); pair(2, "HEADER")
    pair(9, "$ACADVER"); pair(1, "AC1009")
    pair(9, "$INSUNITS"); pair(70, 4)
    pair(9, "$MEASUREMENT"); pair(70, 1)
    pair(0, "ENDSEC")
    pair(0, "SECTION"); pair(2, "TABLES")
    pair(0, "TABLE"); pair(2, "LAYER"); pair(70, 3)
    for name, color in (("CUT", 1), ("REG_MARKS", 7), ("SHEET", 5)):
        pair(0, "LAYER"); pair(2, name); pair(70, 0); pair(62, color); pair(6, "CONTINUOUS")
    pair(0, "ENDTAB"); pair(0, "ENDSEC")
    pair(0, "SECTION"); pair(2, "ENTITIES")

    def line(layer, x0, y0, x1, y1):
        pair(0, "LINE"); pair(8, layer)
        pair(10, "%.5f" % x0); pair(20, "%.5f" % yf(y0)); pair(30, "0.0")
        pair(11, "%.5f" % x1); pair(21, "%.5f" % yf(y1)); pair(31, "0.0")

    def arc(layer, a: Arc):
        s, e = _dxf_arc_angles(a)
        pair(0, "ARC"); pair(8, layer)
        pair(10, "%.5f" % a.cx); pair(20, "%.5f" % yf(a.cy)); pair(30, "0.0")
        pair(40, "%.5f" % a.r); pair(50, "%.5f" % s); pair(51, "%.5f" % e)

    for s in contours_for_sheet(sheet, project, simplify):
        if isinstance(s, Line): line("CUT", s.x0, s.y0, s.x1, s.y1)
        else: arc("CUT", s)
    if include_marks:
        for ln in marks_to_lines(layout.marks):
            line("REG_MARKS", ln.x0, ln.y0, ln.x1, ln.y1)
    if not cards_only:
        for (x0, y0, x1, y1) in ((0, 0, W, 0), (W, 0, W, H), (W, H, 0, H), (0, H, 0, 0)):
            line("SHEET", x0, y0, x1, y1)
    pair(0, "ENDSEC"); pair(0, "EOF")
    return "\n".join(o) + "\n"


# ------------------------------------------------------------------------------ readers (validation)

def read_dxf(text: str, sheet_h: float, studio: bool = False):
    """Parse our DXF back into {layer: [Line/Arc]} in sheet coordinates (Y down)."""
    toks = text.replace("\r", "").split("\n")
    pairs = [(toks[i].strip(), toks[i + 1].strip()) for i in range(0, len(toks) - 1, 2)]
    ents = {}
    cur = None
    in_entities = False
    for code, val in pairs + [("0", "END")]:
        if code == "0":
            if cur and cur["type"] in ("LINE", "ARC"):
                g = cur["g"]
                if cur["type"] == "LINE":
                    seg = Line(g[10], (-g[20] if studio else sheet_h - g[20]), g[11], (-g[21] if studio else sheet_h - g[21]))
                else:
                    # DXF CCW start/end -> our clockwise-on-screen a0..a1 = -end .. -start
                    a0, a1 = (-g[51]) % 360, (-g[50]) % 360
                    if a1 <= a0: a1 += 360
                    seg = Arc(g[10], (-g[20] if studio else sheet_h - g[20]), g[40], a0, a1)
                ents.setdefault(cur["layer"], []).append(seg)
            cur = None
            if val == "SECTION": pass
            if val in ("LINE", "ARC") and in_entities:
                cur = {"type": val, "layer": "", "g": {}}
            continue
        if code == "2" and val == "ENTITIES": in_entities = True
        if val == "ENDSEC": in_entities = False
        if cur is not None:
            if code == "8": cur["layer"] = val
            else:
                try: cur["g"][int(code)] = float(val)
                except ValueError: pass
    return ents


_num = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


def read_svg_cut_segments(text: str):
    """Parse the 'cut' group of our SVG back into Lines/Arcs (Y down)."""
    m = re.search(r'<g id="cut"[^>]*>\s*<path d="([^"]*)"', text)
    d = m.group(1) if m else ""
    segs = []
    for sub in d.split("M")[1:]:
        nums = [float(x) for x in re.findall(_num, sub)]
        if "L" in sub:
            segs.append(Line(*nums[:4]))
        elif "A" in sub:
            x0, y0, r, _r, _rot, large, sweep, x1, y1 = nums[:9]
            # clockwise sweep (sweep=1) in y-down; reconstruct centre
            segs.append(("A", x0, y0, r, large, x1, y1))
    return segs


def cards_origin(layout: LayoutResult, sheet, project=None, simplify=0.05):
    """Top-left corner (mm from the sheet's top-left) of the card outlines: where to place a cards-only file in the cutting software."""
    segs = contours_for_sheet(sheet, project, simplify)
    xs = [v for s_ in segs if isinstance(s_, Line) for v in (s_.x0, s_.x1)]
    ys = [v for s_ in segs if isinstance(s_, Line) for v in (s_.y0, s_.y1)]
    return (min(xs), min(ys)) if xs else (0.0, 0.0)


def cards_bbox(layout: LayoutResult, sheet, project=None, simplify=0.05):
    """(x, y, w, h) in mm of the card cut outlines on the sheet (from the sheet's top-left corner)."""
    segs = contours_for_sheet(sheet, project, simplify)
    pts = [(s_.x0, s_.y0) for s_ in segs if isinstance(s_, Line)] + [(s_.x1, s_.y1) for s_ in segs if isinstance(s_, Line)]
    if not pts:
        return (0.0, 0.0, 0.0, 0.0)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def write_cut_files(layout: LayoutResult, folder: str, project=None, formats=("svg", "dxf"), simplify=0.05, include_marks=True,
                    prefix="cut", cards_only=False):
    os.makedirs(folder, exist_ok=True)
    out = []
    for sh in layout.sheets:
        for fmt in formats:
            fn = os.path.join(folder, f"{prefix}_sheet_{sh.index + 1:03d}.{fmt}")
            txt = (sheet_svg(layout, sh, project, include_marks, simplify, cards_only=cards_only) if fmt == "svg"
                   else sheet_dxf(layout, sh, project, include_marks, simplify, cards_only=cards_only))
            with open(fn, "w", encoding="utf-8", newline="\n") as f:
                f.write(txt)
            out.append(fn)
    if cards_only:
        fn = os.path.join(folder, f"{prefix}_POSITIONS.txt")
        with open(fn, "w", encoding="utf-8", newline="\n") as f:
            f.write(f"Cards-only cut files: sheet {layout.sheet_w:g} x {layout.sheet_h:g} mm.\n"
                    "These files contain NO registration marks and NO sheet outline. After opening one in Silhouette Studio, select everything and\n"
                    "set the position of the selection's top-left corner (Transform > Position, reference point top-left) to:\n\n")
            for sh in layout.sheets:
                x, y = cards_origin(layout, sh, project, simplify)
                f.write(f"  sheet {sh.index + 1:03d}:  X = {x:.2f} mm   Y = {y:.2f} mm   (measured from the top-left corner of the page)\n")
            f.write("\nIf Studio shows inches, convert: mm / 25.4. Make sure the page size in Page Setup equals the sheet size above and that\n"
                    "Studio's own registration marks are on, then use Send > Register as usual.\n")
        out.append(fn)
    return out
