"""Duplex transformations. The front layout is authoritative; back pages are derived from it.

Conventions
-----------
* Front page frame: the PDF front page as printed.
* Back page frame: the PDF back page as the *viewer sees it after turning the sheet over* about the
  chosen edge (this is also what a printer driver expects for long/short-edge duplex).
* Long-edge flip turns the sheet about its long edge; short-edge about its short edge.
* Back artwork is never mirrored (unless the user explicitly asks); only positions are mirrored.
* Back orientation 'physical_top': the back art's top edge lies on the same physical card edge as the
  front art's top edge. 'page_upright': back art is simply upright in the back page frame.
"""
from __future__ import annotations

from dataclasses import dataclass

from .geometry import Rect


def mirror_axis(sheet_w, sheet_h, flip):
    """'x' if back positions are the horizontal mirror (sheet turned about a vertical axis), else 'y'."""
    long_vertical = sheet_h >= sheet_w     # portrait: the long edges are the vertical ones
    if flip == "long":
        return "x" if long_vertical else "y"
    return "y" if long_vertical else "x"


@dataclass
class BackPlacement:
    front: object      # the front Placement
    x: float
    y: float
    w: float
    h: float
    rot: int
    mirror_art: bool = False

    @property
    def rect(self): return Rect(self.x, self.y, self.w, self.h)


def back_rotation(front_rot, axis, orientation="physical_top"):
    if orientation == "page_upright":
        return front_rot % 360
    return (-front_rot) % 360 if axis == "x" else (180 - front_rot) % 360


def back_placements(sheet, W, H, flip="long", orientation="physical_top", mirror_art=False):
    axis = mirror_axis(W, H, flip)
    out = []
    for p in sheet.placements:
        if axis == "x":
            x, y = W - p.x - p.w, p.y
        else:
            x, y = p.x, H - p.y - p.h
        out.append(BackPlacement(p, x, y, p.w, p.h, back_rotation(p.rot, axis, orientation), mirror_art))
    return out


def parse_sheet_selection(text, n_sheets):
    """'' / 'all' -> None (every sheet). '1-3, 5' -> [0, 1, 2, 4] (0-based, sorted, unique). Raises ValueError with a readable message."""
    t = (text or "").strip().lower()
    if t in ("", "all", "*"):
        return None
    out = set()
    for part in t.replace(";", ",").split(","):
        part = part.strip()
        if not part: continue
        try:
            if "-" in part:
                a, b = (x.strip() for x in part.split("-", 1))
                lo = int(a) if a else 1; hi = int(b) if b else n_sheets
            else:
                lo = hi = int(part)
        except ValueError:
            raise ValueError(f"'{part}' is not a sheet number or range (use e.g. 1-3, 5)")
        if lo > hi: lo, hi = hi, lo
        if lo < 1 or hi > n_sheets:
            raise ValueError(f"Sheet {lo if lo < 1 else hi} does not exist - this job has {n_sheets} sheet(s)")
        out.update(range(lo - 1, hi))
    if not out:
        return None
    return sorted(out)


def page_sequence(n_sheets, order="interleaved", reverse_backs=False, has_backs=True):
    """List of ('F'|'B', sheet_index) in print order."""
    F = [("F", i) for i in range(n_sheets)]
    B = [("B", i) for i in range(n_sheets)] if has_backs else []
    if order == "interleaved":
        out = []
        for i in range(n_sheets):
            out.append(("F", i))
            if has_backs:
                out.append(("B", i))
        return out
    if reverse_backs:
        B = B[::-1]
    return F + B


def manual_duplex_instructions(settings, printer=None, material=None, n_sheets=1):
    flip = settings.flip
    drying = (material.drying_time_s if material and material.drying_time_s else (printer.drying_time_s if printer else 0))
    pr = printer.name if printer else "your printer"
    lines = [
        "MANUAL DUPLEX PRINTING",
        "",
        "Always print at 100% / Actual Size. Do NOT use 'Fit to page', 'Shrink to fit' or borderless expansion.",
        "",
        f"1. Print Fronts.pdf (all {n_sheets} page(s)) on {pr}. Mark the top edge of the first sheet with a pencil.",
        f"2. Let the ink dry for at least {drying} seconds before handling." if drying else "2. Let the ink dry before handling.",
        "3. Without changing the order of the sheets, turn the stack over " +
        ("about its LONG edge (like turning the page of a book)" if flip == "long" else "about its SHORT edge (like a wall calendar)") + ",",
        "   and load it so that the printer prints on the blank side.",
        "   Printer feed hint: " + (printer.feed_orientation if printer else "see your printer manual") + ".",
        "4. Print Backs.pdf" + (" (pages are in reverse order because 'reverse backs' is enabled)." if settings.reverse_backs else "."),
        "5. Verify alignment against a light source (hold the sheet to a window): fronts and backs must coincide.",
        "",
        "Test with ONE sheet first: if the back appears rotated 180 degrees or mirrored, reload the sheet the other way",
        "or change the flip edge in Print & Cut settings, then re-export. Printers differ in how they feed and eject paper.",
    ]
    if printer and printer.manual_duplex_notes:
        lines += ["", "Printer notes: " + printer.manual_duplex_notes]
    return "\n".join(lines)
