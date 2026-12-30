# Third-party components and licences

## Bundled in the packaged application
| Component | Licence | Note |
|---|---|---|
| Python 3.14 | PSF License | runtime |
| PySide6 / Qt 6 (Essentials: Core, Gui, Widgets, Svg) | LGPL-3.0 | dynamically linked, shipped as separate DLLs (one-folder build) so it can be replaced |
| NumPy | BSD-3-Clause | |
| OpenCV (opencv-python-headless) | Apache-2.0 | FFmpeg DLL removed from the bundle |
| Pillow | HPND | |

## Development / test only (NOT bundled)
| Component | Licence | Note |
|---|---|---|
| PyMuPDF | AGPL-3.0 | only used inside tests to rasterise PDFs and verify output; excluded from the build |
| pytest, psutil, PyInstaller | MIT / BSD / GPL-with-bootloader-exception | PyInstaller output may be distributed under any licence |
| reportlab, fonttools | BSD | installed in the dev environment, not used by the application |

## Research sources (no code copied)
* **silhouette-card-maker** (Alan-Cha) - MIT. Its published registration-mark specification (Cameo 5 Alpha four-L pattern, 10 mm inset, 5 mm arms, 1 mm lines, card gap/corner defaults) informed the *default, configurable* plotter profile. Attribution: (c) Alan-Cha, MIT.
* **kirigami** (mtgtoolkit) - MIT. Layout/cut-file ideas informed the design of the DXF/SVG cut export. Attribution: (c) mtgtoolkit, MIT.
All code in this repository was written for this project.

## Fonts
The application uses fonts installed in Windows (default Segoe UI), plus two fonts bundled in `assets/fonts` under the SIL Open Font License 1.1: Pixelify Sans (Copyright 2021 The Pixelify Sans Project Authors, `OFL.txt`) and Silkscreen (Copyright 2001 The Silkscreen Project Authors, `OFL-Silkscreen.txt`). Users may embed their own fonts in a project; they are responsible for the font licences.
