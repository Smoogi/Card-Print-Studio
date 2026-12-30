"""Builds samples/Rulebook_Demo.cpsproj (the 8-page A5 demonstration rulebook) and example outputs (PDF per theme, page PNGs)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("CPS_DATA_DIR", os.path.join(ROOT, "scratch_demo_data"))

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])
from cps import rulebook as R
from cps.samples import add_rulebook_demo, build_sample_project

out = os.path.join(ROOT, "samples", "rulebook_demo"); os.makedirs(out, exist_ok=True)
proj = build_sample_project()
for tid in ("classic", "modern", "minimal", "print"):
    rb = add_rulebook_demo(proj, tid); rb.name = f"Demo ({tid})"
    pg = R.build_pages(proj, rb)
    assert pg.count == 8, (tid, pg.count)
    R.export_pdf(pg, os.path.join(out, f"demo_{tid}_booklet.pdf"))
    if tid == "classic":
        rb.mode = "single"; pg = R.build_pages(proj, rb)
        R.export_pdf(pg, os.path.join(out, "demo_classic_pages_duplex.pdf"))
        for k in range(pg.count): R.render_page_image(pg, k, 110).save(os.path.join(out, f"demo_classic_page{k + 1}.png"))
    print(tid, pg.count, "pages", pg.warnings)
proj.save(os.path.join(ROOT, "samples", "Rulebook_Demo.cpsproj"))
