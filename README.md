# Card Print Studio 1.2.0

A new tool for creating, designing and manufacturing card games.

## Install on a new PC (Windows 10 or 11, 64-bit)
1. Open the [latest release](https://github.com/Smoogi/Card-Print-Studio/releases/latest) and download `Card-Print-Studio-X.Y.Z-windows.zip`.
2. Unzip it anywhere you like, for example your Documents folder.
3. Run `Card Print Studio.exe`. Nothing else needs installing.

Your card projects (`.cpsproj` files) are **not** stored in this repository. Back them up separately.

To build from source instead, install Python 3.14, clone this repository and run `.\build.ps1`.

Offline Windows desktop application for designing, organising, printing and cutting custom card decks
(board-game prototypes, double-sided cards on an inkjet, cut on a Silhouette Cameo or by hand).
It replaces a manual Word workflow. It is independent of Acrylic Studio (own exe, project format `.cpsproj`, settings).

## Run
* Packaged: `dist\Card Print Studio\Card Print Studio.exe`
* From source: `.venv\Scripts\python.exe run.py` (Python 3.14, PySide6, numpy, OpenCV, Pillow)
* Build: `.\build.ps1` (icon, PyInstaller one-folder build)
* Self test of the real GUI (also works for the packaged exe): `"Card Print Studio.exe" --selftest out_folder`
* Tests: `.venv\Scripts\python.exe -m pytest tests -q`

## New in 1.2.0
* **Box art:** a character for each side, the cards' shaded name plate, game info in a corner of your choice, and a design for the bottom of the box.
* **Dividers:** a folded one-piece style with end tabs, or two pieces glued back to back.

## New in 1.1.0
* **3D view** of cards (Deck manager): turn them, and stack, cascade or fan them.
* **Grid box** (Inserts): compartments in rows and columns, stacked decks and false bottoms, card or cardboard, three lid types with finger notches, card-style box art, 3D preview, printable templates.
* **Gallery** view of a deck.

## Workspaces
1. **Card Designer** - free-form canvas, layers, text (vector, any Unicode incl. Croatian/Japanese, embedded fonts), images, SVG, shapes, groups, mask groups, finishing-mask layers, rulers, guides, snapping, undo/redo, templates.
2. **Deck Manager** - card table with thumbnails, quantities, variants (alternate artwork), shared/group/individual backs, CSV import/export, bulk edit, versions, print history.
3. **Print & Cut Studio** - A4/A3/Letter/custom sheets, deterministic layout, bleed modes, duplex with mirrored backs and a flip preview, Cameo registration marks, SVG/DXF cut files, finishing masks, calibration, job packages, selective reprint of changed cards.
4. **Profiles** - materials, printers, plotters, calibrations; import/export; every starter profile is marked **unverified**.

## Samples (`samples/`)
`LoveLetter_Sample.cpsproj` (10 roles, values 0-9, 20 physical cards), `example_job/` (fronts/backs/duplex PDFs, SVG+DXF cut files, finishing masks, alignment test, instructions, manifest), `calibration/` (front/back calibration sheet), `profiles/starter_profiles.json`.

## Rulebooks
The Rulebook workspace (Ctrl+4) writes Markdown with themes (Classic, Modern, Japanese Minimalist, Print Friendly, custom, importable `.cpstheme` files), callout boxes, columns, card figures, styled tables, covers and backgrounds; output is a booklet/2-up/single-page PDF or print. See the User Guide, `samples/Rulebook_Demo.cpsproj` and `samples/rulebook_demo/`.

## Honest limits
Nothing here was validated on a real Epson L6270 or Silhouette Cameo 5 Alpha. Registration-mark geometry, printer margins/duplex limits and material settings are starter values from public documentation. Read `docs/FINAL_REPORT.md` before relying on it.
Docs: `docs/USER_GUIDE.md`, `docs/PROGRESS.md`, `docs/VALIDATION.md`, `docs/FINAL_REPORT.md`, `THIRD_PARTY_LICENSES.md`.
