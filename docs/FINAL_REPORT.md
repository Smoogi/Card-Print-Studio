# Final report - Card Print Studio 1.0.0

## Delivered
Source (`cps/`, ~8 k lines), packaged one-folder exe (`dist/Card Print Studio/`, ~213 MB), icon, `build.ps1`, README, user guide, sample project, example job (PDFs, SVG/DXF cut files, finishing masks, alignment test, instructions), calibration sheets, starter profiles, 97 tests, validation report, third-party licences.

## Functionality implemented
Designer (layers, text, images, SVG, shapes, groups, masks, finishing layers, guides/snap/undo, templates); Deck Manager (quantities, variants, shared/group/individual backs, CSV, bulk edit, revisions, print history, reprint of changed cards); Print & Cut (A4/A3/Letter/custom, deterministic grid/shelf layout, bleed modes, mixed sizes, duplex with verified mirroring, flip/see-through preview, manual duplex instructions, Cameo 5 Alpha four-L marks, SVG+DXF cut export, alpha contours, crop marks/guillotine guides, finishing masks PNG/PDF/SVG with expand/contract, lamination exclusion of mark areas); calibration (manual + scanner assisted, repeat statistics); profiles (starter, editable, import/export); project format with versioning, backups, autosave and crash recovery; background workers with cancellation.

## Performance
500-card deck: layout < 1 s, 126-page duplex PDF in seconds (solid test art); memory stays within image-cache budget; GUI sample self test about 15 s end to end.

## Known limitations
* No hardware validation (see `VALIDATION.md`). Starter profiles are labelled unverified in the UI and preflight.
* No native `.studio3` export (not claimed). DXF R12 and SVG only.
* Designer is a practical but compact editor: no path/pen tool, no gradients as native layers (use images/SVG), toolbar icons are simple glyphs, no multi-document windows.
* Text on a curve and vertical text are approximations of typographic features; no OpenType feature UI.
* Scanner calibration assumes a flat-bed scan cropped to the paper.
* Windows only; tested on Windows 10 LTSC.
* The sample uses procedurally generated placeholder art, not the Love Letter artwork.

## Hardware assumptions
A4 portrait paper path; Epson long/short-edge duplex conventions as documented by Epson (to be confirmed on the unit); Cameo 5 Alpha four L-marks 10 mm inset / 5 mm arms / 1 mm line.

## Dependencies and licences
See `THIRD_PARTY_LICENSES.md`. PyMuPDF (AGPL) is used only in tests and is not shipped. silhouette-card-maker and kirigami (MIT) were read for specification only; no code copied.

## Remaining known issues
None known that block use; items above are limitations rather than bugs. Do a one-sheet print + test cut before trusting any batch.
