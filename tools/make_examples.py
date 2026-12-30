"""Generate the sample project, example print/cut files, calibration sheets and profile exports into ./samples."""
import os, sys, shutil
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from PySide6.QtGui import QGuiApplication
app = QGuiApplication.instance() or QGuiApplication([])
from cps import job, calibration, editing
from cps.samples import build_sample_project


def main(out=None):
    out = out or os.path.join(ROOT, "samples")
    os.makedirs(out, exist_ok=True)
    proj = build_sample_project(os.path.join(out, "_art"))
    proj.save(os.path.join(out, "LoveLetter_Sample.cpsproj"))
    deck = proj.deck()
    ex = os.path.join(out, "example_job")
    shutil.rmtree(ex, ignore_errors=True)
    man = job.export_job(proj, deck, ex, proj.settings, job.JobOptions(card_images=False, alignment_test=True), job_name="LoveLetter-sample")
    # reprint example: only the cards that changed after tweaking one card
    cal = os.path.join(out, "calibration"); os.makedirs(cal, exist_ok=True)
    calibration.export_calibration_pdf(os.path.join(cal, "calibration_A4_front_back.pdf"))
    prof = os.path.join(out, "profiles"); os.makedirs(prof, exist_ok=True)
    editing.export_profiles(proj, os.path.join(prof, "starter_profiles.json"))
    shutil.rmtree(os.path.join(out, "_art"), ignore_errors=True)
    proj.close()
    return man


if __name__ == "__main__":
    m = main(sys.argv[1] if len(sys.argv) > 1 else None)
    print("cards", m["total_cards"], "sheets", m["total_sheets"], "per sheet", m["cards_per_sheet"], "util", m["utilization"])
    for lvl, code, msg in m["preflight"]:
        print(lvl, code, msg[:120])
