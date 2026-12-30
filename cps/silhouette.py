"""Silhouette Print & Cut workflow (Silhouette Studio prints its own registration marks).

One layout (cps.layout) drives everything: the clean artwork PNGs, the cards-only DXF/SVG cut paths and the import guide, so card positions are
identical in all files. Nothing but artwork is in the PNGs and nothing but card outlines is in the cut files.

What is NOT verified (see the guide text): how Silhouette Studio scales/positions imported files. The guide therefore gives exact sizes and
positions to type into Studio's Scale / Position panel instead of relying on automatic placement.
"""
from __future__ import annotations

import copy
import dataclasses
import os

from .cutexport import cards_bbox, sheet_dxf, sheet_svg
from .layout import LayoutResult, effective_spacing
from .model import PrintSettings
from .printexport import Cancelled, ExportContext, render_sheet_image
from .units import MM_PER_INCH

STUDIO_MODE = "studio_pc"
BLEED_CHOICES = [("Disabled", 0.0), ("0.5 mm", 0.5), ("1 mm", 1.0), ("1.5 mm", 1.5), ("2 mm", 2.0)]


def clean_settings(s: PrintSettings) -> PrintSettings:
    """Settings for artwork export: no marks, cut lines, crop marks, guillotine ticks, sheet labels or printer calibration."""
    c = copy.deepcopy(s)
    c.cut_mode = STUDIO_MODE; c.cut_lines = False; c.crop_marks = False; c.guillotine_guides = False; c.sheet_ids = False
    c.actual_size_reminder = False; c.studio_marks_in_print = False
    return c


def cut_sheet(sheet, s: PrintSettings):
    """The sheet whose card outlines become the cut file: the layout shifted by the cut offset (artwork/layout are never moved)."""
    dx, dy = getattr(s, "cut_offset_x", 0.0), getattr(s, "cut_offset_y", 0.0)
    if not dx and not dy:
        return sheet
    c = copy.copy(sheet)
    c.placements = [dataclasses.replace(p, x=p.x + dx, y=p.y + dy) for p in sheet.placements]
    return c


def has_back(sheet) -> bool:
    return any(p.inst.back is not None for p in sheet.placements)


def sheet_pixels(layout: LayoutResult, dpi):
    return (max(1, int(round(layout.sheet_w / MM_PER_INCH * dpi))), max(1, int(round(layout.sheet_h / MM_PER_INCH * dpi))))


def render_artwork(project, deck, layout, settings, sheet_index, side, dpi, ex=None):
    """Clean full-page RGB image of one sheet side (no marks / guides), with the physical size stored as DPI metadata."""
    from PySide6.QtGui import QImage
    cs = clean_settings(settings)
    ex = ex or ExportContext(project, deck, cs, dpi=dpi)
    ex.s = cs
    img = render_sheet_image(project, deck, layout, cs, sheet_index, side, dpi, None, ex)
    out = img.convertToFormat(QImage.Format_RGB32)
    out.setDotsPerMeterX(int(round(dpi / 0.0254))); out.setDotsPerMeterY(int(round(dpi / 0.0254)))
    return out


def save_png(img, fn, dpi):
    """Lossless PNG with the physical size (pHYs) stored. Pillow's zlib releases the GIL, so the UI stays responsive
    (QImage.save holds it for ~1 s per page and froze the window)."""
    from PIL import Image
    w, h = img.width(), img.height()
    pim = Image.frombuffer("RGB", (w, h), bytes(img.constBits()), "raw", "BGRX", img.bytesPerLine(), 1)
    pim.save(fn, "PNG", dpi=(dpi, dpi), compress_level=3)


def studio_warnings(layout: LayoutResult, s: PrintSettings, project=None):
    """Problems specific to the Studio workflow: trim or bleed inside a reserved band, bleeds overlapping, cut paths in restricted areas."""
    from .geometry import Rect
    out = []
    if s.cut_mode != STUDIO_MODE:
        return out
    b = max(0.0, s.bleed)
    W, H = layout.sheet_w, layout.sheet_h
    zones = layout.exclusions
    for sh in layout.sheets:
        rects = []
        for pl in sh.placements:
            trim = pl.rect; bl = Rect(trim.x - b, trim.y - b, trim.w + 2 * b, trim.h + 2 * b)
            rects.append((pl, bl))
            pr = layout.printable
            if not pr.contains(trim, 1e-6):
                out.append(("studio-cut-outside-marks", f"sheet {sh.index + 1}: the cut outline of card {pl.seq + 1} lies outside the rectangle between Studio's registration marks - Studio will NOT cut those lines"))
            elif any(trim.intersects(z, 1e-6) for z in zones):
                out.append(("studio-cut-zone", f"sheet {sh.index + 1}: the cut outline of card {pl.seq + 1} lies in Silhouette's reserved registration area"))
            elif any(bl.intersects(z, 1e-6) for z in zones):
                out.append(("studio-bleed-zone", f"sheet {sh.index + 1}: the bleed of card {pl.seq + 1} reaches into the reserved registration area"))
        for i, (a, ra) in enumerate(rects):
            for c, rc in rects[i + 1:]:
                if ra.intersects(rc, 1e-6):
                    out.append(("studio-bleed-overlap", f"sheet {sh.index + 1}: bleed of cards {a.seq + 1} and {c.seq + 1} overlaps"))
    return out


def usable_area(layout: LayoutResult, s: PrintSettings):
    mx, my, gut = effective_spacing(s)
    p = layout.printable
    return p.w, p.h, gut


def import_guide(project, layout: LayoutResult, s: PrintSettings, dpi, sides, deck_name=""):
    W, H = layout.sheet_w, layout.sheet_h
    pw, ph = sheet_pixels(layout, dpi)
    uw, uh, gut = usable_area(layout, s)
    b = max(0.0, s.bleed)
    L = []
    a = L.append
    a("SILHOUETTE STUDIO IMPORT GUIDE - Card Print Studio, Silhouette Print & Cut")
    a("=" * 78)
    a("")
    a("STATUS OF THIS WORKFLOW")
    a("  * The files are generated from one layout, so the PNG and the cut paths agree with each other.")
    a("  * Checked in Silhouette Studio (software only, no cutting): a 300 dpi PNG from this app opens at exactly the page size at X=0, Y=0;")
    a("    the DXF opens RESCALED unless Studio's DXF import option is set to As-is (see 'IMPORTANT' below). A cut on a real Cameo 5 Alpha has")
    a("    NOT been tested. Do a dry run / test cut on scrap paper first.")
    a("")
    a("IMPORTANT - SET THIS ONCE IN SILHOUETTE STUDIO BEFORE OPENING THE DXF")
    a("  Edit > Preferences > Import > DXF > Open: the default is 'Fit to Page', which rescales every DXF to fill the page (a 100 mm square")
    a("  became 168 mm in testing). Change it to 'As-is' (original size and position). Otherwise cards will NOT be 63.5 mm; if you cannot")
    a("  change it, type the size and position from step 5 below after opening the file.")
    a("  With As-is the DXF opens at the exact size and at the X/Y listed in step 5 (verified in Silhouette Studio: 194.50 x 179.80 mm at X 7.75,")
    a("  Y 58.60 for the sample sheet), so no typing is needed.")
    a("")
    a("PAGE")
    a(f"  Paper: {W:g} x {H:g} mm ({layout.orientation}).  In Silhouette Studio > Page Setup choose the same size (select it from the list; do not")
    a("  type the size if the exact paper is listed) and orientation, and the cutting mat you actually use.")
    a(f"  Cards: {layout.sheets[0].placements[0].inst.w:g} x {layout.sheets[0].placements[0].inst.h:g} mm" if layout.sheets and layout.sheets[0].placements else "  Cards: -")
    a(f"  Bleed: {b:g} mm (artwork extends {b:g} mm beyond the cut line on every side; card size is unchanged).")
    a(f"  Spacing between cards: {gut:g} mm (at least twice the bleed, so neighbouring bleeds never overlap).")
    a(f"  Reserved by Studio's registration marks (nothing is placed there): a {s.pc_margin_y:g} mm band across the top and bottom, plus a")
    a(f"  {s.pc_margin_x + s.pc_mark_len:g} x {s.pc_margin_y + s.pc_mark_len:g} mm square in each corner; usable area {uw:g} x {uh:g} mm. (Values measured in Studio's Print & Cut panel")
    a("  with default marks: inset 15.88 mm, arm 20 mm.) If you change the marks in Studio, change the same values in Card Print Studio.")
    a("")
    a("FILES (one set per sheet)")
    a(f"  sheet_NNN_front.png / sheet_NNN_back.png : full-page artwork, {pw} x {ph} px at {dpi} dpi = {W:g} x {H:g} mm. No marks, no cut lines.")
    a("  sheet_NNN_cut.dxf / sheet_NNN_cut.svg    : card cut outlines only (rounded corners, shared edges drawn once). No marks, no page outline.")
    a("  DXF opens in every Silhouette Studio edition (File > Open). SVG needs Designer Edition or higher. Units are millimetres;")
    a("  the SVG is declared in points (1/72 in = Studio's SVG unit) so its physical size is also unambiguous.")
    a("")
    a("STEPS (per sheet)")
    a("  1. Page Setup: set the page size/orientation above, turn ON Registration Marks (Studio's own marks), pick your printer.")
    a(f"     Print & Cut panel > More Settings: set Left Inset and Right Inset to {s.pc_margin_x:g} mm, Top/Bottom Inset to {s.pc_margin_y:g} mm, Length {s.pc_mark_len:g} mm")
    a("     (the layout assumes exactly these). Studio only cuts lines INSIDE the rectangle between the marks; lines outside it are greyed out.")
    a("  2. File > Open the cut file (DXF). Do not double-click it in Explorer.")
    a("  3. Import the artwork PNG into the same document (File > Merge, or open it and copy/paste). Use Send to Back for the PNG.")
    a("  4. Select the PNG only. In the Scale panel type Width = %g mm and Height = %g mm (already its size at 300/600 dpi: 209.97 x 297.01 mm for A4, so a tiny correction may be offered)." % (W, H))
    a("     In the Transform > Position panel set the PNG's top-left corner to X = 0 mm, Y = 0 mm (page corner).")
    a("     (If your Studio version measures positions from the centre of the selection, use X = %.2f mm, Y = %.2f mm.)" % (W / 2, H / 2))
    if s.cut_offset_x or s.cut_offset_y:
        a(f"     (The cut lines in the files are shifted by X {s.cut_offset_x:+g} mm, Y {s.cut_offset_y:+g} mm on purpose, to compensate a printer/machine offset. The artwork is not shifted.)")
    a("  5. Select the cut lines only (all of them). Check their overall size and set it if different, then set the position:")
    for sh in layout.sheets:
        x, y, w, h = cards_bbox(layout, cut_sheet(sh, s), project, s.contour_simplify)
        a(f"       sheet {sh.index + 1:03d}: overall size {w:.2f} x {h:.2f} mm ({len(sh.placements)} cards); top-left corner X = {x:.2f} mm, Y = {y:.2f} mm;"
          f" centre X = {x + w / 2:.2f} mm, Y = {y + h / 2:.2f} mm")
    a("     Each card outline must measure exactly the card size above (check one card: select it and read its size).")
    a("  6. Send panel: the cut lines = Cut, the PNG = No Cut. Make sure only card outlines are set to cut.")
    a("  7. Print from Silhouette Studio with its registration marks, at 100% (no fit-to-page, no scaling in the printer driver).")
    a("  8. Load the printed sheet as Studio shows, choose your material settings, Send > Register, run a test cut.")
    if "B" in sides:
        a("")
        a("DOUBLE-SIDED")
        a("  The back PNG is laid out for the same sheet: its cards sit exactly behind the front cards (mirrored about the %s edge)." % ("long" if s.flip == "long" else "short"))
        a("  Print backs first (from any software at 100%, exact page size, no marks needed), then reload the sheet, print the front from")
        a("  Silhouette Studio and cut. Registration marks are only printed on the front.")
    a("")
    a("IF SIZES DO NOT MATCH IN STUDIO")
    a("  If a card reads smaller/larger than the size above after import, the import was rescaled (Studio can scale imports to fit the page or")
    a("  assume a different DPI/unit). Do not accept it: set the size by typing the numbers above. Preferences > Import > DXF > Open must be")
    a("  'As-is' (not 'Fit to Page'). SVG is not affected by that DXF option but is untested here.")
    return "\n".join(L) + "\n"


def export_silhouette_package(project, deck, layout: LayoutResult, settings: PrintSettings, folder, dpi=300, sides=("F", "B"),
                              progress=None, cancel=None, sheets=None):
    """Write sheet_NNN_front.png / _back.png / _cut.dxf / _cut.svg and silhouette_import_guide.txt. Returns the file list."""
    os.makedirs(folder, exist_ok=True)
    cs = clean_settings(settings)
    ex = ExportContext(project, deck, cs, dpi=dpi)
    out = []
    n = layout.total_sheets
    chosen = set(range(n)) if sheets is None else set(sheets)
    total = len(chosen) * 3
    k = 0
    for si, sh in enumerate(layout.sheets):
        if si not in chosen: continue
        base = os.path.join(folder, f"sheet_{si + 1:03d}")
        for side in sides:
            if cancel and cancel(): raise Cancelled()
            if side == "B" and not (has_back(sh) and settings.duplex != "none"):
                continue
            img = render_artwork(project, deck, layout, settings, si, side, dpi, ex)
            fn = f"{base}_{'front' if side == 'F' else 'back'}.png"
            save_png(img, fn, dpi); out.append(fn); k += 1
            if progress: progress(k, total, os.path.basename(fn))
        for fmt in ("dxf", "svg"):
            fn = f"{base}_cut.{fmt}"
            csh = cut_sheet(sh, settings)
            txt = (sheet_dxf(layout, csh, project, False, settings.contour_simplify, cards_only=True) if fmt == "dxf"
                   else sheet_svg(layout, csh, project, False, settings.contour_simplify, cards_only=True))
            with open(fn, "w", encoding="utf-8", newline="\n") as f:
                f.write(txt)
            out.append(fn)
        k += 1
        if progress: progress(k, total, os.path.basename(base) + "_cut")
    gf = os.path.join(folder, "silhouette_import_guide.txt")
    with open(gf, "w", encoding="utf-8", newline="\n") as f:
        f.write(import_guide(project, layout, settings, dpi, sides))
    out.append(gf)
    return out
