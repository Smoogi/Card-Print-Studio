"""Printer calibration: sheet generation, manual correction maths and scanner-assisted analysis.

Honest limits: scanner geometry and paper placement are not perfect. The analysis assumes the sheet is
scanned cropped to the paper size (or placed against the scanner's corner reference) at a known dpi, and
reports residuals and repeat-to-repeat spread instead of claiming absolute accuracy.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .geometry import Affine
from .model import CalibrationProfile
from .printexport import calibration_affine

DOT_SMALL, DOT_MED, DOT_BIG = 3.0, 4.5, 6.0     # mm diameters; the sizes encode orientation
COLS, ROWS = 5, 7
EDGE = 25.0


class CalibrationError(Exception):
    pass


def nominal_points(W, H, cols=COLS, rows=ROWS, edge=EDGE):
    """Row-major nominal dot centres (mm). Grid is symmetric about the page centre so that the back-side
    dots land on the front-side dots physically after turning the sheet."""
    xs = np.linspace(edge, W - edge, cols)
    ys = np.linspace(edge, H - edge, rows)
    return np.array([(x, y) for y in ys for x in xs], dtype=float)


def dot_diameters(cols=COLS, rows=ROWS):
    d = np.full(cols * rows, DOT_SMALL)
    d[0] = DOT_BIG            # top-left
    d[cols - 1] = DOT_MED     # top-right
    return d


# ----------------------------------------------------------------------------- sheet drawing

def draw_calibration_sheet(p, W, H, side="F", title=""):
    """Paint the calibration page. `p` is a QPainter in mm units with the page's top-left origin."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QPen
    p.save()
    p.fillRect(QRectF(0, 0, W, H), Qt.white)
    p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0))
    for (x, y), d in zip(nominal_points(W, H), dot_diameters()):
        p.drawEllipse(QPointF(x, y), d / 2, d / 2)
    # rulers along top and left edges (millimetre ticks) for manual measurement
    pen = QPen(QColor(0, 0, 0), 0.12); p.setPen(pen)
    f = QFont("Segoe UI"); f.setPixelSize(250); f.setHintingPreference(QFont.PreferNoHinting)
    for mm in range(0, int(W) + 1):
        L = 4.0 if mm % 10 == 0 else 2.5 if mm % 5 == 0 else 1.2
        p.drawLine(QPointF(mm, 8), QPointF(mm, 8 + L))
    for mm in range(0, int(H) + 1):
        L = 4.0 if mm % 10 == 0 else 2.5 if mm % 5 == 0 else 1.2
        p.drawLine(QPointF(8, mm), QPointF(8 + L, mm))
    p.save(); p.scale(0.01, 0.01); p.setFont(f)
    for mm in range(10, int(W) - 5, 10):
        p.drawText(QPointF((mm + 0.6) * 100, 17 * 100), str(mm))
    for mm in range(10, int(H) - 5, 10):
        p.drawText(QPointF(14 * 100, (mm + 1.0) * 100), str(mm))
    f2 = QFont("Segoe UI"); f2.setPixelSize(400); f2.setBold(True); p.setFont(f2)
    p.drawText(QPointF((W / 2 - 25) * 100, (H / 2 - 22) * 100), "FRONT" if side == "F" else "BACK")
    f3 = QFont("Segoe UI"); f3.setPixelSize(220); p.setFont(f3)
    p.drawText(QPointF((W / 2 - 40) * 100, (H / 2 - 16) * 100), "Card Print Studio calibration - print at 100% / Actual size")
    p.drawText(QPointF((W / 2 - 40) * 100, (H / 2 - 12) * 100), title or "Large dot = top-left, medium dot = top-right of THIS side")
    p.restore()
    # 100 mm and 50 mm scale bars for ruler / caliper scale measurement
    p.setPen(QPen(QColor(0, 0, 0), 0.2))
    bar_y = H - 12
    p.drawLine(QPointF(EDGE, bar_y), QPointF(EDGE + 100, bar_y))
    for t in (0, 100):
        p.drawLine(QPointF(EDGE + t, bar_y - 2), QPointF(EDGE + t, bar_y + 2))
    # top arrow
    p.setBrush(QColor(0, 0, 0)); p.setPen(Qt.NoPen)
    from PySide6.QtGui import QPolygonF
    p.drawPolygon(QPolygonF([QPointF(W / 2, 3), QPointF(W / 2 - 2, 7), QPointF(W / 2 + 2, 7)]))
    p.restore()


def export_calibration_pdf(path, W=210.0, H=297.0, sides=("F", "B")):
    from PySide6.QtGui import QPainter
    from .printexport import _writer, patch_mediabox, PDF_DPI
    from .units import MM_PER_INCH
    w = _writer(path + ".part", W, H, "Calibration")
    p = QPainter(w)
    p.setRenderHint(QPainter.Antialiasing, True)
    for k, side in enumerate(sides):
        if k:
            w.newPage()
        p.resetTransform(); s = PDF_DPI / MM_PER_INCH; p.scale(s, s)
        draw_calibration_sheet(p, W, H, side)
    p.end()
    patch_mediabox(path + ".part", W, H)
    import os
    os.replace(path + ".part", path)


# ----------------------------------------------------------------------------- affine <-> parameters

def affine_to_profile(K: Affine, W, H, name="Calibration") -> CalibrationProfile:
    """Decompose K (page-frame transform about the origin) into the dx/dy/rot/sx/sy/shear parametrisation used by
    printexport.calibration_affine (scale/shear/rotation about the page centre, then translation)."""
    a, b, c, d = K.a, K.b, K.c, K.d
    sx = math.hypot(a, b)
    th = math.atan2(b, a)
    s12 = math.cos(th) * c + math.sin(th) * d
    sy = -math.sin(th) * c + math.cos(th) * d
    shear = s12 / sy if abs(sy) > 1e-12 else 0.0
    cx, cy = W / 2, H / 2
    dx = K.e - cx + a * cx + c * cy
    dy = K.f - cy + b * cx + d * cy
    return CalibrationProfile(name=name, dx=dx, dy=dy, rotation=math.degrees(th), sx=sx, sy=sy, shear=shear)


def profile_to_affine(cal: CalibrationProfile, W, H) -> Affine:
    return calibration_affine(cal, W, H)


def mirror_affine(W, H, axis):
    return Affine(-1, 0, 0, 1, W, 0) if axis == "x" else Affine(1, 0, 0, -1, 0, H)


def correction_from_displacement(A_d: Affine, W, H, axis="x") -> Affine:
    """A_d maps front-frame nominal positions to where the back print physically appears (front frame).
    Returns the correction to apply to the back page, expressed in the back page frame."""
    phi = mirror_affine(W, H, axis)
    return phi @ A_d.inverse() @ phi


def manual_correction(W, H, axis="x", dx=0.0, dy=0.0, rot_deg=0.0, sx=1.0, sy=1.0, name="Manual") -> CalibrationProfile:
    """The user measured how the BACK print sits relative to the FRONT print viewed through the paper:
    dx/dy in mm (positive = right/down in the front frame), rotation in degrees (clockwise positive),
    scale factors measured/nominal. Returns the correction to be applied to the back."""
    c = Affine.translate(W / 2, H / 2)
    A = Affine.translate(dx, dy) @ c @ Affine.rotate(rot_deg) @ Affine.scale(sx, sy) @ c.inverse()
    K = correction_from_displacement(A, W, H, axis)
    return affine_to_profile(K, W, H, name)


def scale_from_measurement(nominal_mm, measured_mm):
    return measured_mm / nominal_mm if nominal_mm else 1.0


# ----------------------------------------------------------------------------- scan analysis

@dataclass
class ScanResult:
    side: str
    W: float
    H: float
    dpi: float
    quarter_turns: int           # rotation applied to bring the scan upright (0..3, counter-clockwise numpy rot90 steps)
    mirrored: bool
    nominal: np.ndarray          # matched nominal points (mm)
    measured: np.ndarray         # measured points in the page frame (mm)
    affine: Affine               # nominal -> measured (least squares)
    rms_mm: float
    max_mm: float
    matched: int
    expected: int
    scale_check: float = 1.0     # measured/nominal marker distance relative to dpi scale (scanner scale error estimate)

    @property
    def confidence(self):
        frac = self.matched / self.expected
        return float(max(0.0, min(1.0, frac * math.exp(-self.rms_mm / 0.5))))


def detect_dots(gray: np.ndarray, dpi: float):
    """Detect dark discs. Returns list of (cx, cy, area_px) in pixel coordinates (sub-pixel centroids)."""
    import cv2
    g = gray.astype(np.uint8) if gray.dtype != np.uint8 else gray
    blur = cv2.GaussianBlur(g, (0, 0), 1.0)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n, lab, stats, cent = cv2.connectedComponentsWithStats(th, connectivity=8)
    ppm = dpi / 25.4
    a_small = math.pi * (DOT_SMALL * ppm / 2) ** 2
    a_big = math.pi * (DOT_BIG * ppm / 2) ** 2
    out = []
    inv = 255.0 - g.astype(np.float64)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 0.5 * a_small or area > 1.6 * a_big:
            continue
        if not (0.8 < w / h < 1.25):
            continue
        fill = area / (math.pi / 4 * w * h)
        if fill < 0.8 or fill > 1.2:
            continue
        pad = 3
        y0, y1, x0, x1 = max(0, y - pad), min(g.shape[0], y + h + pad), max(0, x - pad), min(g.shape[1], x + w + pad)
        win = inv[y0:y1, x0:x1]
        win = win - win.min()
        tot = win.sum()
        if tot <= 0:
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1]
        out.append(((win * (xx + 0.5)).sum() / tot, (win * (yy + 0.5)).sum() / tot, float(area)))   # continuous pixel coordinates
    return out


def _fit_affine(src: np.ndarray, dst: np.ndarray) -> Affine:
    A = np.hstack([src, np.ones((len(src), 1))])
    cx, *_ = np.linalg.lstsq(A, dst[:, 0], rcond=None)
    cy, *_ = np.linalg.lstsq(A, dst[:, 1], rcond=None)
    return Affine(cx[0], cy[0], cx[1], cy[1], cx[2], cy[2])


def analyze_scan(image, dpi: float, W=210.0, H=297.0, side="F") -> ScanResult:
    """image: HxW (gray) or HxWx3/4 array of a scanned calibration sheet (cropped to the paper).
    Handles any of the four 90-degree orientations and a mirrored scan."""
    img = np.asarray(image)
    if img.ndim == 3:
        img = img[:, :, :3].mean(axis=2)
    img = img.astype(np.uint8) if img.dtype != np.uint8 else img
    dots = detect_dots(img, dpi)
    if len(dots) < 8:
        raise CalibrationError(f"Only {len(dots)} calibration targets found (need at least 8). Check scan resolution, cropping and contrast.")
    areas = np.array([d[2] for d in dots])
    order = np.argsort(-areas)
    big, med = dots[order[0]], dots[order[1]]
    if areas[order[0]] < 1.35 * areas[order[1]] or areas[order[1]] < 1.2 * np.median(areas):
        raise CalibrationError("Orientation markers (large and medium dot) not found - is this the right calibration sheet?")
    nom = nominal_points(W, H)
    nA, nB = nom[0], nom[COLS - 1]
    ppm = dpi / 25.4
    pts_px = np.array([(d[0], d[1]) for d in dots])
    best = None
    for mirror in (False, True):
        for k in range(4):
            # image-space transform candidates: optional mirror (flip x) then rot90 k times
            T = _discrete_transform(img.shape, mirror, k)
            ptsT = np.array([T(x, y) for x, y in pts_px])
            bT = np.array(T(*big[:2])); mT = np.array(T(*med[:2]))
            nomv = nB - nA
            mv = (mT - bT) / ppm
            if np.linalg.norm(mv) < 1e-6:
                continue
            ang = math.atan2(mv[1], mv[0]) - math.atan2(nomv[1], nomv[0])
            ang = (ang + math.pi) % (2 * math.pi) - math.pi
            if abs(ang) > math.radians(10):
                continue
            # predict all points and match
            sim = _similarity_from_two(nA, nB, bT / ppm, mT / ppm)
            pred = np.array([sim.apply(*n) for n in nom])
            meas = ptsT / ppm
            matches = _match(pred, meas, tol=3.0)
            if len(matches) < 8:
                continue
            idx = np.array([m[0] for m in matches]); jdx = np.array([m[1] for m in matches])
            aff = _fit_affine(nom[idx], meas[jdx])
            # robust: drop outliers once
            for _ in range(2):
                res = np.array([np.hypot(*(np.array(aff.apply(*nom[i])) - meas[j])) for i, j in zip(idx, jdx)])
                keep = res < max(0.3, 3 * np.median(res))
                if keep.all() or keep.sum() < 6:
                    break
                idx, jdx = idx[keep], jdx[keep]
                aff = _fit_affine(nom[idx], meas[jdx])
            res = np.array([np.hypot(*(np.array(aff.apply(*nom[i])) - meas[j])) for i, j in zip(idx, jdx)])
            score = (len(idx), -float(np.sqrt((res ** 2).mean())))
            if best is None or score > best[0]:
                scale_check = (np.linalg.norm(mv) / np.linalg.norm(nomv))
                best = (score, T, mirror, k, idx, jdx, aff, res, meas, scale_check)
    if best is None:
        raise CalibrationError("Could not match the calibration pattern to the scan (wrong sheet, crop, or dpi?).")
    _, T, mirror, k, idx, jdx, aff, res, meas, scale_check = best
    return ScanResult(side, W, H, dpi, k, mirror, nom[idx], meas[jdx], aff, float(np.sqrt((res ** 2).mean())), float(res.max()),
                      len(idx), COLS * ROWS, scale_check)


def _discrete_transform(shape, mirror, k):
    """Return f(x, y) mapping source pixel coordinates to the coordinates after optional x-mirror then k * rot90 (CCW)."""
    h, w = shape[:2]

    def f(x, y):
        if mirror:
            x = w - x
        cw, ch = w, h
        for _ in range(k):          # numpy rot90 (counter-clockwise): new x = y, new y = cw - x (continuous coords)
            x, y = y, cw - x
            cw, ch = ch, cw
        return (x, y)
    return f


def _similarity_from_two(a0, a1, b0, b1) -> Affine:
    va, vb = np.array(a1) - np.array(a0), np.array(b1) - np.array(b0)
    s = np.linalg.norm(vb) / np.linalg.norm(va)
    th = math.atan2(vb[1], vb[0]) - math.atan2(va[1], va[0])
    R = Affine.translate(*b0) @ Affine.rotate(math.degrees(th)) @ Affine.scale(s) @ Affine.translate(-a0[0], -a0[1])
    return R


def _match(pred, meas, tol):
    from math import hypot
    used = set(); out = []
    for i, p in enumerate(pred):
        d = np.hypot(meas[:, 0] - p[0], meas[:, 1] - p[1])
        j = int(np.argmin(d))
        if d[j] < tol and j not in used:
            used.add(j); out.append((i, j))
    return out


@dataclass
class DuplexEstimate:
    correction: CalibrationProfile
    displacement: Affine
    rms_mm: float
    confidence: float
    notes: list = field(default_factory=list)


def estimate_duplex(front: ScanResult, back: ScanResult, flip_axis="x", normalize_scanner_scale=True) -> DuplexEstimate:
    """Back-page correction K = Mb^-1 . phi . Mf . phi  (see module notes).

    Scanner scale error is common to both scans; with `normalize_scanner_scale` the geometric mean of the front and back
    scales (assumed equal printer scale on both sides) is divided out so only the front/back DIFFERENCE remains.
    Paper placement offsets between the two scans cannot be separated from print offsets: repeat the scan and average."""
    W, H = front.W, front.H
    phi = mirror_affine(W, H, flip_axis)
    Mf, Mb = front.affine, back.affine
    notes = []
    if normalize_scanner_scale:
        pf, pb = affine_to_profile(Mf, W, H), affine_to_profile(Mb, W, H)
        cx = math.sqrt(pf.sx * pb.sx); cy = math.sqrt(pf.sy * pb.sy)
        N = Affine.scale(1 / cx, 1 / cy)
        Mf, Mb = N @ Mf, N @ Mb
        if abs(cx - 1) > 0.003 or abs(cy - 1) > 0.003:
            notes.append(f"Common scanner/printer scale error removed: x {100 * (cx - 1):+.2f}%, y {100 * (cy - 1):+.2f}% (assumed to be the scanner).")
    K = Mb.inverse() @ phi @ Mf @ phi
    prof = affine_to_profile(K, W, H, "Scanner-estimated back correction")
    errs = []
    for n in nominal_points(W, H):
        fpos = np.array(Mf.apply(*n))
        bpos = Mb.apply(*K.apply(*phi.apply(*n)))               # back print after correction, back frame
        errs.append(math.hypot(*(np.array(phi.apply(*bpos)) - fpos)))
    rms = float(np.sqrt(np.mean(np.square(errs))))
    notes.append("Paper placement against the scanner reference corner adds an unmeasured error of a few tenths of a millimetre.")
    return DuplexEstimate(prof, phi @ K.inverse() @ phi, rms, min(front.confidence, back.confidence), notes)


@dataclass
class RepeatSummary:
    mean: CalibrationProfile
    n: int
    std_dx: float
    std_dy: float
    std_rot: float
    std_scale: float
    systematic_mm: float
    random_mm: float
    remaining_error_mm: float
    verdict: str


def summarize_repeats(profiles: list[CalibrationProfile], W=210.0, H=297.0) -> RepeatSummary:
    """Average several calibration runs. Systematic part = the mean correction magnitude; random part = the spread
    between runs (paper feed variation). The correction removes only the systematic part."""
    if not profiles:
        raise CalibrationError("No calibration runs")
    arr = lambda f: np.array([getattr(p, f) for p in profiles], dtype=float)
    mean = CalibrationProfile(name="Averaged calibration", dx=float(arr("dx").mean()), dy=float(arr("dy").mean()),
                              rotation=float(arr("rotation").mean()), sx=float(arr("sx").mean()), sy=float(arr("sy").mean()),
                              shear=float(arr("shear").mean()), samples=len(profiles))
    n = len(profiles)
    sd = lambda f: float(arr(f).std(ddof=1)) if n > 1 else 0.0
    # displacement spread at a card-sized lever arm (~45 mm from page centre) and at the page corner
    pts = np.array([(W / 2 - 60, H / 2 - 100), (W / 2 + 60, H / 2 + 100), (W / 2, H / 2)])
    pos = np.array([[calibration_affine(p, W, H).apply(*q) for q in pts] for p in profiles])   # n x 3 x 2
    rand = float(np.sqrt(pos.var(axis=0, ddof=1).sum(axis=1).mean())) if n > 1 else 0.0
    sysm = float(np.mean([math.hypot(*(np.array(calibration_affine(mean, W, H).apply(*q)) - q)) for q in pts]))
    mean.stddev_mm = rand
    remaining = 2 * rand           # ~95% of random feed variation remains after a systematic correction
    if n < 3:
        verdict = "Too few runs to separate systematic from random error - repeat the calibration at least 3 times."
    elif rand > sysm:
        verdict = "Random paper-feed variation dominates: correction will help little; expect residual misalignment."
    else:
        verdict = "Mostly systematic: the correction should remove most of the misalignment."
    return RepeatSummary(mean, n, sd("dx"), sd("dy"), sd("rotation"), sd("sx"), sysm, rand, remaining, verdict)
