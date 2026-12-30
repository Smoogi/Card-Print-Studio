"""Print & cut job planning, preflight checks and complete job-folder export."""
from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass, field

from . import __version__
from .cutexport import write_cut_files
from .deck import card_total_quantity, deck_warnings, expand_instances
from .duplex import back_placements, manual_duplex_instructions, mirror_axis
from .finishing import (has_finish, lamination_exclusion_rects, render_sheet_finish, save_mask_pdf, save_mask_png, save_mask_svg)
from .layout import LayoutResult, layout_sheets, validate_layout
from .model import PrintSettings, to_dict
from .printexport import Cancelled, export_card_images, export_pdf, export_sheet_pngs
from .render import design_warnings


@dataclass
class JobOptions:
    fronts_pdf: bool = True
    backs_pdf: bool = True
    duplex_pdf: bool = True
    card_images: bool = False
    sheet_previews: bool = True
    cut_svg: bool = True
    cut_dxf: bool = True
    finishing_masks: bool = True
    finishing_formats: tuple = ("png", "pdf", "svg")
    finishing_expand_mm: float = 0.0
    instructions: bool = True
    manifest: bool = True
    snapshot: bool = True
    alignment_test: bool = False
    png_dpi: int = 300
    preview_dpi: int = 100


def plan_job(project, deck, settings: PrintSettings | None = None, only_ids=None, quantity_override=None):
    """Instances + layout for the current settings (pure planning, no files written)."""
    s = settings or project.settings
    plotter = project.data.plotters.get(s.plotter_id)
    ins = expand_instances(project, deck, only_ids=only_ids, quantity_override=quantity_override)
    layout = layout_sheets(ins, s, plotter, s.manual_offsets or None)
    return ins, layout


def preflight(project, deck, layout: LayoutResult, settings: PrintSettings, only_ids=None):
    """List of (level, code, message). level in 'error' | 'warning' | 'info'."""
    out = []
    for prob in validate_layout(layout):
        out.append(("error", "layout", prob))
    for code, msg in layout.warnings:
        out.append(("warning", code, msg))
    for code, msg in deck_warnings(project, deck):
        out.append(("warning", code, msg))
    seen = set()
    for sh in layout.sheets:
        for pl in sh.placements:
            for did in (pl.inst.front, pl.inst.back):
                if did and did not in seen and did in project.data.designs:
                    seen.add(did)
                    card = project.card(pl.inst.card_id)[0]
                    for code, msg, _ in design_warnings(project.data.designs[did], project, card, min_dpi=200):
                        out.append(("warning", code, f"{project.data.designs[did].name}: {msg}"))
    s = settings
    pl = project.data.plotters.get(s.plotter_id)
    if s.cut_mode == "silhouette" and pl is not None and not pl.verified and pl.registration != "none":
        out.append(("warning", "plotter-unverified", f"Plotter profile '{pl.name}' has not been validated on real hardware. "
                    "Do a one-sheet alignment test before cutting a full job."))
    mat = project.data.materials.get(s.material_id)
    if mat is not None and not mat.verified:
        out.append(("info", "material-unverified", f"Material profile '{mat.name}' contains unverified starter values."))
    if mat is not None and s.duplex == "auto" and mat.duplex == "manual":
        out.append(("warning", "duplex-material", f"'{mat.name}' is marked for manual duplex; automatic duplex may jam or smear."))
    if mat is not None and mat.coating == "single" and any(pl_.inst.back is not None for sh in layout.sheets for pl_ in sh.placements):
        out.append(("warning", "single-coated", f"'{mat.name}' is coated on one side only: the back side may print poorly."))
    pr = project.data.printers.get(s.printer_id)
    if pr is not None and mat is not None and pr.auto_duplex_max_gsm and mat.weight_gsm > pr.auto_duplex_max_gsm and s.duplex == "auto":
        out.append(("warning", "duplex-weight", f"{mat.weight_gsm:g} g/m2 exceeds the printer's automatic duplex limit ({pr.auto_duplex_max_gsm:g})."))
    if pr is not None:
        need = max(pr.margin_left, pr.margin_right, pr.margin_top, pr.margin_bottom)
        if s.margin < need and not pr.borderless_supported:
            out.append(("warning", "printer-margin", f"Sheet margin {s.margin:g} mm is below the printer's unprintable margin ({need:g} mm)."))
        if layout.sheets:
            for sh in layout.sheets:
                for pl_ in sh.placements:
                    if (pl_.x - s.bleed < pr.margin_left - 1e-6 or pl_.y - s.bleed < pr.margin_top - 1e-6 or
                            pl_.x + pl_.w + s.bleed > layout.sheet_w - pr.margin_right + 1e-6 or
                            pl_.y + pl_.h + s.bleed > layout.sheet_h - pr.margin_bottom + 1e-6):
                        out.append(("warning", "printer-margin", "Some cards (with bleed) extend into the printer's unprintable margin."))
                        break
                else:
                    continue
                break
    if mat and s.exclude_reg_from_lamination and mat.lamination not in ("", "none") and s.cut_mode == "silhouette":
        out.append(("info", "lamination", "Keep reflective / holographic film off the registration-mark areas "
                    "(see the lamination exclusion guide); reflective surfaces can disturb the plotter's optical sensor."))
    if s.cut_mode == "studio_pc":
        from .silhouette import studio_warnings
        for code, msg in studio_warnings(layout, s, project):
            out.append(("warning", code, msg))
        if s.bleed <= 0:
            out.append(("info", "studio-no-bleed", "Bleed is disabled: tiny cutting inaccuracies can leave white edges. 1 mm is recommended."))
    if s.cut_mode == "silhouette" and (s.crop_marks or s.cut_lines):
        out.append(("info", "printed-guides", "Printed cut lines/crop marks are enabled: disable them when the plotter cuts the cards."))
    return out


def silhouette_instructions(layout: LayoutResult, settings: PrintSettings, plotter, files_hint=True):
    W, H = layout.sheet_w, layout.sheet_h
    reg = plotter.registration if plotter else "none"
    lines = [
        "SILHOUETTE PRINT & CUT WORKFLOW (Cameo 5 Alpha - UNVERIFIED on hardware by this application)",
        "",
        "This job was prepared for a plotter profile that has NOT been validated on a physical machine. Always run the",
        "alignment test sheet first and confirm that the cut lands on the printed card edges before cutting a full job.",
        "",
        "Files: Fronts.pdf (print), cut/cut_sheet_NNN.dxf (cut lines, works in the FREE Silhouette Studio Basic Edition),",
        "cut/cut_sheet_NNN.svg (same geometry; SVG import needs Silhouette Studio Designer Edition or higher - optional).",
        "RECOMMENDED: cut/cut_cards_only_sheet_NNN.dxf/.svg contain ONLY the card outlines (no marks, no sheet outline - nothing to delete).",
        "Open it, select everything, and set the selection's top-left position to the X/Y listed in cut/cut_cards_only_POSITIONS.txt, then",
        "skip step 5 below. The cut_sheet_NNN files are the reference version with marks and outline (steps 3-5).",
        "No native .studio3 project is generated: that format is proprietary and not validated here.",
        "",
        f"1. Print Fronts.pdf (or Duplex.pdf) at 100% / Actual size on {W:g} x {H:g} mm paper. Do not scale or fit to page.",
        "2. In Silhouette Studio open Page Setup: set the page size to a custom size of "
        f"{W:g} x {H:g} mm, choose the matching cutting mat / media, and turn ON Registration Marks "
        f"({'four corner marks' if reg == 'four_L' else 'three marks' if reg == 'three_L' else 'none'}).",
        f"   Expected marks (from the plotter profile): inset {plotter.mark_inset:g} mm from the paper edges, arms {layout.mark_length or plotter.mark_length:g} mm long,"
        f" {plotter.mark_thickness:g} mm thick." if plotter else "   (no registration marks configured)",
        "3. File > Open the DXF for the sheet you printed. It contains three layers: CUT (red lines to cut), REG_MARKS (reference",
        "   copy of the printed marks) and SHEET (the page outline).",
        "4. Select ALL imported lines and in the Transform/Position panel set X = 0 and Y = 0 (the page outline's top-left corner",
        "   becomes the page origin). Check that the REG_MARKS reference lines lie exactly over Studio's own marks. If they do not,",
        "   edit the plotter profile (inset / arm length) to match your Studio version and re-export.",
        "5. Delete the SHEET outline and the REG_MARKS reference lines. Keep only the CUT lines. Set the line colour of the cut",
        "   lines to Cut and everything else to No Cut.",
        "6. Load the printed sheet on the mat as shown by Studio, choose the material settings from your material profile",
        "   (blade depth/force/speed are NOT preset; use your own tested values) and start with Send > Register.",
        "7. Do a test cut on the first sheet and measure the result before cutting the rest.",
        "",
        "Laminated or holographic film: keep the film away from the registration marks, reflective films can prevent the optical",
        "sensor from reading them (see finishing/lamination_exclusion.*).",
    ]
    return "\n".join(lines)


def printing_instructions(project, deck, layout, settings: PrintSettings, ins) -> str:
    pr = project.data.printers.get(settings.printer_id)
    mat = project.data.materials.get(settings.material_id)
    plot = project.data.plotters.get(settings.plotter_id)
    L = [f"JOB: {settings.job_name}", f"Created: {time.strftime('%Y-%m-%d %H:%M')} by Card Print Studio {__version__}", "",
         f"Cards: {len(ins)} on {layout.total_sheets} sheet(s) of {layout.sheet_w:g} x {layout.sheet_h:g} mm "
         f"({layout.orientation}), {layout.cards_per_sheet} per sheet, paper utilisation {100 * layout.utilization:.0f}%.",
         "ALWAYS print at 100% / Actual size - never 'Fit to page'.", ""]
    if mat:
        L += [f"Material: {mat.name} ({mat.weight_gsm:g} g/m2, {mat.finish}, {'UNVERIFIED' if not mat.verified else 'verified'})",
              f"  Printer media setting: {mat.printer_media or '-'}, quality: {mat.print_quality or '-'}, drying: {mat.drying_time_s} s"]
    if pr:
        L += [f"Printer: {pr.name} ({'UNVERIFIED' if not pr.verified else 'verified'})", f"  {pr.recommended_driver}"]
    L.append("")
    has_back = any(p.inst.back is not None for sh in layout.sheets for p in sh.placements)
    if has_back and settings.duplex == "manual":
        L.append(manual_duplex_instructions(settings, pr, mat, layout.total_sheets))
    elif has_back and settings.duplex == "auto":
        L += ["AUTOMATIC DUPLEX", "Print Duplex.pdf with the driver's two-sided option set to "
              f"'{'Long' if settings.flip == 'long' else 'Short'}-edge binding'. Pages alternate front/back.",
              "Check the first sheet against a light source before printing the rest."]
    else:
        L.append("SINGLE-SIDED: print Fronts.pdf.")
    cal_f, cal_b = settings.calibration.front, settings.calibration.back
    if any(abs(v) > 1e-9 for v in (cal_f.dx, cal_f.dy, cal_f.rotation, cal_b.dx, cal_b.dy, cal_b.rotation)) or cal_b.sx != 1 or cal_b.sy != 1:
        L += ["", f"Calibration applied: front dx={cal_f.dx:.3f} dy={cal_f.dy:.3f} rot={cal_f.rotation:.3f} deg; "
                  f"back dx={cal_b.dx:.3f} dy={cal_b.dy:.3f} rot={cal_b.rotation:.3f} deg sx={cal_b.sx:.5f} sy={cal_b.sy:.5f}"]
    L += ["", "MANUAL CUTTING SEQUENCE (guillotine / trimmer)"]
    xs = sorted({round(v, 2) for p in (layout.sheets[0].placements if layout.sheets else []) for v in (p.x, p.x + p.w)})
    L += [f"  1. Cut along the horizontal guide ticks first to separate rows, then along the vertical ones.",
          f"  2. Distinct vertical cut positions on sheet 1: {', '.join(f'{x:g}' for x in xs)} mm from the left edge."]
    if plot is not None and settings.cut_mode == "silhouette":
        L += ["", silhouette_instructions(layout, settings, plot)]
    if settings.cut_mode == "studio_pc":
        from .silhouette import import_guide
        L += ["", "SILHOUETTE PRINT & CUT (Silhouette Studio prints its own registration marks)",
              "Use 'Silhouette package...' to export PNG artwork, DXF/SVG cut paths and silhouette_import_guide.txt. The guide:", ""]
        L += ["  " + ln for ln in import_guide(project, layout, settings, settings.dpi, ("F", "B") if layout.sheets and any(p.inst.back for p in layout.sheets[0].placements) else ("F",)).splitlines()]
    return "\n".join(L)


def lamination_guide_files(layout, folder, dpi=150):
    """Mask where film may be applied (black) vs must not (white = registration zones)."""
    import numpy as np
    from .units import MM_PER_INCH
    ppm = dpi / MM_PER_INCH
    W, H = round(layout.sheet_w * ppm), round(layout.sheet_h * ppm)
    mask = np.full((H, W), 255, np.uint8)
    for r in lamination_exclusion_rects(layout):
        mask[max(0, int(r.y * ppm)):int(r.bottom * ppm), max(0, int(r.x * ppm)):int(r.right * ppm)] = 0
    save_mask_png(mask, os.path.join(folder, "lamination_exclusion.png"), dpi)
    save_mask_svg(mask, os.path.join(folder, "lamination_exclusion.svg"), dpi, layout.sheet_w, layout.sheet_h)


def export_alignment_test(layout_like, settings, plotter, folder, project=None):
    """One-sheet test: registration marks + a single cut rectangle at the sheet centre, with matching PDF and DXF."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QPainter, QPen
    from .cutexport import sheet_dxf, sheet_svg
    from .layout import Placement, Sheet, LayoutResult, registration_geometry
    from .geometry import Rect
    from .printexport import PDF_DPI, _writer, draw_registration_marks, patch_mediabox
    from .units import MM_PER_INCH
    os.makedirs(folder, exist_ok=True)
    W, H = layout_like.sheet_w, layout_like.sheet_h
    marks, excl = registration_geometry(plotter, W, H)
    w, h = 63.5, 88.9
    pl = Placement(0, 0, 0, None, (W - w) / 2, (H - h) / 2, w, h, 0, 3.0)
    res = LayoutResult(W, H, layout_like.orientation, [Sheet(0, [pl])], excl, marks, plotter.mark_length if plotter else 0, Rect(0, 0, W, H))
    path = os.path.join(folder, "alignment_test.pdf")
    wr = _writer(path + ".part", W, H, "Alignment test")
    p = QPainter(wr); p.setRenderHint(QPainter.Antialiasing, True)
    s = PDF_DPI / MM_PER_INCH; p.scale(s, s)
    p.fillRect(QRectF(0, 0, W, H), QColor("white"))
    p.setPen(QPen(QColor(0, 0, 0), 0.2)); p.setBrush(QColor(235, 235, 235))
    p.drawRoundedRect(QRectF(pl.x, pl.y, w, h), 3.0, 3.0)
    cx, cy = W / 2, H / 2
    from PySide6.QtCore import QPointF
    p.drawLine(QPointF(cx - 10, cy), QPointF(cx + 10, cy)); p.drawLine(QPointF(cx, cy - 10), QPointF(cx, cy + 10))
    draw_registration_marks(p, marks)
    p.end()
    patch_mediabox(path + ".part", W, H)
    os.replace(path + ".part", path)
    with open(os.path.join(folder, "alignment_test.dxf"), "w", newline="\n") as f:
        f.write(sheet_dxf(res, res.sheets[0]))
    with open(os.path.join(folder, "alignment_test.svg"), "w", encoding="utf-8") as f:
        f.write(sheet_svg(res, res.sheets[0]))
    return path


def export_job(project, deck, folder, settings: PrintSettings | None = None, options: JobOptions | None = None, only_ids=None,
               quantity_override=None, progress=None, cancel=None, job_name=None):
    """Write a complete job folder. Only the requested file types are produced. Returns the manifest dict."""
    s = settings or project.settings
    o = options or JobOptions()
    if job_name:
        s.job_name = job_name
    os.makedirs(folder, exist_ok=True)
    ins, layout = plan_job(project, deck, s, only_ids, quantity_override)
    if not ins:
        raise ValueError("Nothing to print: no enabled cards with quantity > 0 are selected")
    plotter = project.data.plotters.get(s.plotter_id)
    cal_f, cal_b = s.calibration.front, s.calibration.back
    files = []
    steps = sum([o.fronts_pdf, o.backs_pdf, o.duplex_pdf, o.card_images, o.sheet_previews, o.cut_svg or o.cut_dxf,
                 o.finishing_masks]) or 1
    done = [0]

    def sub(label):
        def cb(i, n, msg=""):
            if progress:
                progress((done[0] + i / max(n, 1)) / steps, f"{label}: {msg}")
        return cb

    def finish_step():
        done[0] += 1

    has_back = any(p.inst.back is not None for sh in layout.sheets for p in sh.placements)
    warnings = []
    if o.fronts_pdf:
        _, w = export_pdf(project, deck, layout, s, os.path.join(folder, "Fronts.pdf"), "fronts", sub("Fronts"), cancel, cal_f, cal_b)
        warnings += w; files.append("Fronts.pdf"); finish_step()
    if o.backs_pdf and has_back:
        export_pdf(project, deck, layout, s, os.path.join(folder, "Backs.pdf"), "backs", sub("Backs"), cancel, cal_f, cal_b)
        files.append("Backs.pdf"); finish_step()
    if o.duplex_pdf and has_back:
        export_pdf(project, deck, layout, s, os.path.join(folder, "Duplex.pdf"), "duplex", sub("Duplex"), cancel, cal_f, cal_b)
        files.append("Duplex.pdf"); finish_step()
    if o.card_images:
        cards = [c for c in deck.cards if c.enabled and (only_ids is None or c.id in only_ids)]
        fs = export_card_images(project, deck, cards, os.path.join(folder, "cards"), o.png_dpi, s.bleed, s.bleed_mode,
                                sub("Card images"), cancel)
        files += [os.path.relpath(f, folder) for f in fs]; finish_step()
    if o.sheet_previews:
        fs = export_sheet_pngs(project, deck, layout, s, os.path.join(folder, "previews"), o.preview_dpi,
                               ("F", "B") if has_back else ("F",), sub("Previews"), cancel, cal_f, cal_b)
        files += [os.path.relpath(f, folder) for f in fs]; finish_step()
    if o.cut_svg or o.cut_dxf:
        fmts = tuple(f for f, on in (("svg", o.cut_svg), ("dxf", o.cut_dxf)) if on)
        fs = write_cut_files(layout, os.path.join(folder, "cut"), project, fmts, s.contour_simplify, s.cut_mode == "silhouette")
        fs += write_cut_files(layout, os.path.join(folder, "cut"), project, fmts, s.contour_simplify, False, prefix="cut_cards_only", cards_only=True)
        files += [os.path.relpath(f, folder) for f in fs]; finish_step()
    if o.alignment_test and plotter is not None and s.cut_mode == "silhouette":
        export_alignment_test(layout, s, plotter, os.path.join(folder, "alignment_test"))
        files += ["alignment_test/alignment_test.pdf", "alignment_test/alignment_test.dxf", "alignment_test/alignment_test.svg"]
    if o.finishing_masks:
        any_finish = any(has_finish(project.data.designs[d]) for sh in layout.sheets for p in sh.placements
                         for d in (p.inst.front, p.inst.back) if d and d in project.data.designs)
        if any_finish:
            fdir = os.path.join(folder, "finishing"); os.makedirs(fdir, exist_ok=True)
            for si in range(layout.total_sheets):
                for side in (("F", "B") if has_back else ("F",)):
                    if cancel and cancel(): raise Cancelled()
                    m = render_sheet_finish(project, deck, layout, s, si, side, 300, o.finishing_expand_mm)
                    if not m.any():
                        continue
                    base = f"finish_sheet_{si + 1:03d}_{'front' if side == 'F' else 'back'}"
                    if "png" in o.finishing_formats: save_mask_png(m, os.path.join(fdir, base + ".png"), 300); files.append(f"finishing/{base}.png")
                    if "pdf" in o.finishing_formats: save_mask_pdf(m, os.path.join(fdir, base + ".pdf"), 300, layout.sheet_w, layout.sheet_h); files.append(f"finishing/{base}.pdf")
                    if "svg" in o.finishing_formats: save_mask_svg(m, os.path.join(fdir, base + ".svg"), 300, layout.sheet_w, layout.sheet_h); files.append(f"finishing/{base}.svg")
        if s.exclude_reg_from_lamination and layout.exclusions:
            fdir = os.path.join(folder, "finishing"); os.makedirs(fdir, exist_ok=True)
            lamination_guide_files(layout, fdir)
            files += ["finishing/lamination_exclusion.png", "finishing/lamination_exclusion.svg"]
        finish_step()
    if o.instructions:
        with open(os.path.join(folder, "INSTRUCTIONS.txt"), "w", encoding="utf-8") as f:
            f.write(printing_instructions(project, deck, layout, s, ins))
        files.append("INSTRUCTIONS.txt")
    pf = preflight(project, deck, layout, s, only_ids)
    manifest = build_manifest(project, deck, layout, s, ins, files, pf)
    if o.manifest:
        with open(os.path.join(folder, "job_manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=1, ensure_ascii=False)
    if o.snapshot:
        from .history import snapshot_job
        rec = snapshot_job(project, deck, s.job_name, ins, layout.total_sheets, s)
        manifest["print_job_id"] = rec.id
    if progress:
        progress(1.0, "Done")
    return manifest


def _hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return h.hexdigest()


def build_manifest(project, deck, layout, s, ins, files, pf):
    cards = {}
    for i in ins:
        cards.setdefault(i.card_id, {"name": i.name, "quantity": 0})["quantity"] += 1
    sheets = []
    for sh in layout.sheets:
        sheets.append({"sheet": sh.index + 1, "cards": [
            {"seq": p.seq, "card": p.inst.name, "card_id": p.inst.card_id, "x_mm": round(p.x, 4), "y_mm": round(p.y, 4),
             "w_mm": round(p.w, 4), "h_mm": round(p.h, 4), "rotation": p.rot} for p in sh.placements]})
    return {
        "app": "Card Print Studio", "version": __version__, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "job_name": s.job_name, "project": project.data.name, "deck": deck.name,
        "sheet_mm": [layout.sheet_w, layout.sheet_h], "orientation": layout.orientation, "total_cards": len(ins),
        "total_sheets": layout.total_sheets, "cards_per_sheet": layout.cards_per_sheet, "utilization": round(layout.utilization, 4),
        "duplex_mirror_axis": mirror_axis(layout.sheet_w, layout.sheet_h, s.flip),
        "settings": to_dict(s),
        "material": to_dict(project.data.materials.get(s.material_id)) if s.material_id in project.data.materials else None,
        "printer": to_dict(project.data.printers.get(s.printer_id)) if s.printer_id in project.data.printers else None,
        "plotter": to_dict(project.data.plotters.get(s.plotter_id)) if s.plotter_id in project.data.plotters else None,
        "calibration": to_dict(s.calibration),
        "cards": list(cards.values()), "sheets": sheets, "files": files, "preflight": [list(x) for x in pf],
        "hardware_validation": "Plotter, printer and material values are unverified unless flagged verified=true in their profile.",
    }
