import math
import numpy as np
import pytest
from PySide6.QtGui import QImage, QPainter
from cps import calibration as C
from cps.geometry import Affine
from cps.model import CalibrationProfile
from cps.printexport import calibration_affine, apply_affine
from cps.render import qimage_to_np

W, H = 210.0, 297.0


def synth_scan(side, err: Affine, scanner: Affine, dpi=600, quarter=0, mirror=False, noise=0.0, drop=(), seed=0):
    """Render the calibration sheet as printed with `err` (page-frame error) and scanned with `scanner`."""
    img = QImage(int(W / 25.4 * dpi), int(H / 25.4 * dpi), QImage.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    p = QPainter(img); p.setRenderHint(QPainter.Antialiasing, True)
    s = dpi / 25.4; p.scale(s, s)
    full = scanner @ err
    p.setTransform(__import__("PySide6.QtGui", fromlist=["QTransform"]).QTransform(full.a, full.b, full.c, full.d, full.e, full.f), True)
    p.resetTransform(); p.scale(s, s)
    from PySide6.QtGui import QTransform
    p.setTransform(QTransform(full.a, full.b, full.c, full.d, full.e, full.f) * QTransform.fromScale(s, s))
    C.draw_calibration_sheet(p, W, H, side)
    p.end()
    a = qimage_to_np(img)[:, :, :3].mean(axis=2)
    if mirror: a = a[:, ::-1]
    a = np.rot90(a, quarter)
    if noise:
        rng = np.random.default_rng(seed); a = np.clip(a + rng.normal(0, noise, a.shape), 0, 255)
    return np.ascontiguousarray(a.astype(np.uint8))


def err_affine(dx=0.0, dy=0.0, rot=0.0, sx=1.0, sy=1.0, shear=0.0):
    return calibration_affine(CalibrationProfile(dx=dx, dy=dy, rotation=rot, sx=sx, sy=sy, shear=shear), W, H)


def test_affine_decomposition_roundtrip(qapp):
    cal = CalibrationProfile(dx=0.37, dy=-0.21, rotation=0.13, sx=1.0012, sy=0.9993, shear=0.0004)
    K = calibration_affine(cal, W, H)
    back = C.affine_to_profile(K, W, H)
    for f in ("dx", "dy", "rotation", "sx", "sy", "shear"):
        assert abs(getattr(back, f) - getattr(cal, f)) < 1e-9, f


@pytest.mark.parametrize("quarter,mirror", [(0, False), (1, False), (2, False), (3, False), (0, True), (2, True)])
def test_scan_orientation_and_offsets(qapp, quarter, mirror):
    err = err_affine(dx=0.40, dy=-0.25, rot=0.0)
    img = synth_scan("F", err, Affine(), quarter=quarter, mirror=mirror)
    # a mirrored scan is a user error we can recover from
    res = C.analyze_scan(img, 600, W, H, "F")
    assert res.matched >= 33 and res.rms_mm < 0.03
    assert mirror or res.quarter_turns == (-quarter) % 4
    est = C.affine_to_profile(res.affine, W, H)
    assert abs(est.dx - 0.40) < 0.03 and abs(est.dy + 0.25) < 0.03


def test_duplex_recovery_known_parameters(qapp):
    F = err_affine(0.0, 0.0, 0.0)
    B_err = err_affine(dx=-0.45, dy=0.30, rot=0.12, sx=1.0006, sy=0.9996)
    scanner = Affine.scale(1.0015, 0.9990)            # anisotropic scanner scale, common to both scans
    fs = C.analyze_scan(synth_scan("F", F, scanner, noise=4), 600, W, H, "F")
    bs = C.analyze_scan(synth_scan("B", B_err, scanner, quarter=0, noise=4, seed=1), 600, W, H, "B")
    est = C.estimate_duplex(fs, bs, "x")
    # apply the estimated correction to the true back error and compare physical positions to the front
    K = C.profile_to_affine(est.correction, W, H)
    phi = C.mirror_affine(W, H, "x")
    errs = []
    for n in C.nominal_points(W, H):
        back_pos = B_err.apply(*K.apply(*phi.apply(*n)))     # where the corrected back dot actually prints (back frame)
        phys = phi.apply(*back_pos)
        errs.append(math.hypot(phys[0] - F.apply(*n)[0], phys[1] - F.apply(*n)[1]))
    assert max(errs) < 0.1, max(errs)   # ~0.06 mm: scanner anisotropy leaves a small bias
    # uncorrected error is much larger
    base = [math.hypot(*(np.array(phi.apply(*B_err.apply(*phi.apply(*n)))) - np.array(n))) for n in C.nominal_points(W, H)]
    assert max(base) > 0.4
    assert est.rms_mm < 0.05 and est.confidence > 0.8


def test_missing_markers_and_wrong_sheet(qapp):
    img = synth_scan("F", err_affine(), Affine())
    blank = np.full_like(img, 255)
    with pytest.raises(C.CalibrationError):
        C.analyze_scan(blank, 600, W, H)
    # occlude orientation markers (top-left & top-right dots)
    occl = img.copy()
    for (x, y) in (C.nominal_points(W, H)[0], C.nominal_points(W, H)[C.COLS - 1]):
        px_, py_ = int(x / 25.4 * 600), int(y / 25.4 * 600)
        occl[py_ - 120:py_ + 120, px_ - 120:px_ + 120] = 255
    with pytest.raises(C.CalibrationError):
        C.analyze_scan(occl, 600, W, H)


def test_some_missing_dots_still_solves(qapp):
    img = synth_scan("F", err_affine(dx=0.2, dy=0.1), Affine())
    pts = C.nominal_points(W, H)
    for i in (5, 12, 20):
        px_, py_ = int(pts[i][0] / 25.4 * 600), int(pts[i][1] / 25.4 * 600)
        img[py_ - 60:py_ + 60, px_ - 60:px_ + 60] = 255
    res = C.analyze_scan(img, 600, W, H)
    assert res.matched == 32 and res.rms_mm < 0.03 and 0.8 < res.confidence <= 1.0


def test_manual_correction_inverts_displacement():
    # back lands 0.5 mm right and 0.3 mm down of the front (front frame) -> correction in back frame (x mirrored)
    prof = C.manual_correction(W, H, "x", dx=0.5, dy=0.3)
    assert abs(prof.dx - 0.5) < 1e-9 and abs(prof.dy + 0.3) < 1e-9
    prof = C.manual_correction(W, H, "y", dx=0.5, dy=0.3)
    assert abs(prof.dx + 0.5) < 1e-9 and abs(prof.dy - 0.3) < 1e-9


def test_repeat_summary_separates_systematic_and_random():
    rng = np.random.default_rng(1)
    sys_runs = [CalibrationProfile(dx=0.5 + rng.normal(0, 0.01), dy=-0.3 + rng.normal(0, 0.01)) for _ in range(6)]
    rnd_runs = [CalibrationProfile(dx=rng.normal(0, 0.4), dy=rng.normal(0, 0.4)) for _ in range(6)]
    a = C.summarize_repeats(sys_runs); b = C.summarize_repeats(rnd_runs)
    assert abs(a.mean.dx - 0.5) < 0.02 and a.random_mm < 0.05 and "systematic" in a.verdict
    assert b.random_mm > 0.3 and "Random" in b.verdict
    assert "Too few" in C.summarize_repeats(sys_runs[:2]).verdict
