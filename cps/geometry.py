"""Geometry primitives: rectangles, 2D affine transforms, rounded-rectangle contours.

All coordinates are millimetres with the origin at the top-left and Y pointing down,
unless a function says otherwise.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self): return self.x + self.w
    @property
    def bottom(self): return self.y + self.h
    @property
    def cx(self): return self.x + self.w / 2
    @property
    def cy(self): return self.y + self.h / 2

    def intersects(self, o: "Rect", eps: float = 1e-6) -> bool:
        """True if the interiors overlap by more than eps (touching edges do not count)."""
        return (self.x < o.right - eps and o.x < self.right - eps and
                self.y < o.bottom - eps and o.y < self.bottom - eps)

    def contains(self, o: "Rect", eps: float = 1e-6) -> bool:
        return (o.x >= self.x - eps and o.y >= self.y - eps and
                o.right <= self.right + eps and o.bottom <= self.bottom + eps)

    def inflate(self, d: float) -> "Rect":
        return Rect(self.x - d, self.y - d, self.w + 2 * d, self.h + 2 * d)

    def as_tuple(self):
        return (self.x, self.y, self.w, self.h)


class Affine:
    """x' = a*x + c*y + e ; y' = b*x + d*y + f"""
    __slots__ = ("a", "b", "c", "d", "e", "f")

    def __init__(self, a=1.0, b=0.0, c=0.0, d=1.0, e=0.0, f=0.0):
        self.a, self.b, self.c, self.d, self.e, self.f = a, b, c, d, e, f

    def apply(self, x, y):
        return (self.a * x + self.c * y + self.e, self.b * x + self.d * y + self.f)

    def __matmul__(self, o: "Affine") -> "Affine":
        """(self @ o)(p) == self(o(p))"""
        return Affine(self.a * o.a + self.c * o.b, self.b * o.a + self.d * o.b,
                      self.a * o.c + self.c * o.d, self.b * o.c + self.d * o.d,
                      self.a * o.e + self.c * o.f + self.e, self.b * o.e + self.d * o.f + self.f)

    def det(self): return self.a * self.d - self.b * self.c

    def inverse(self) -> "Affine":
        det = self.det()
        if abs(det) < 1e-15:
            raise ValueError("singular transform")
        a, b, c, d = self.d / det, -self.b / det, -self.c / det, self.a / det
        return Affine(a, b, c, d, -(a * self.e + c * self.f), -(b * self.e + d * self.f))

    def as_tuple(self): return (self.a, self.b, self.c, self.d, self.e, self.f)

    @staticmethod
    def identity(): return Affine()
    @staticmethod
    def translate(tx, ty): return Affine(1, 0, 0, 1, tx, ty)
    @staticmethod
    def scale(sx, sy=None): return Affine(sx, 0, 0, sx if sy is None else sy, 0, 0)

    @staticmethod
    def rotate(deg, cx=0.0, cy=0.0):
        r = math.radians(deg)
        co, si = math.cos(r), math.sin(r)
        m = Affine(co, si, -si, co, 0, 0)  # y-down: positive = clockwise on screen
        return Affine.translate(cx, cy) @ m @ Affine.translate(-cx, -cy)

    def __repr__(self): return "Affine(%.6g,%.6g,%.6g,%.6g,%.6g,%.6g)" % self.as_tuple()


def norm_rot(deg: float) -> int:
    return int(round(deg)) % 360


def rotated_size(w: float, h: float, rot: int):
    return (h, w) if norm_rot(rot) in (90, 270) else (w, h)


# --- contours -------------------------------------------------------------------------

@dataclass(frozen=True)
class Line:
    x0: float; y0: float; x1: float; y1: float


@dataclass(frozen=True)
class Arc:
    """Circular arc, angles in degrees measured in the Y-down frame, clockwise positive
    on screen (i.e. angle 0 = +x, 90 = +y which is downward). Sweeps from a0 to a1 increasing."""
    cx: float; cy: float; r: float; a0: float; a1: float

    def point(self, t):
        a = math.radians(self.a0 + (self.a1 - self.a0) * t)
        return (self.cx + self.r * math.cos(a), self.cy + self.r * math.sin(a))


def rounded_rect_segments(x, y, w, h, r):
    """Clockwise (on screen) contour as Lines and quarter Arcs. r is clamped to half the short side."""
    r = max(0.0, min(r, w / 2, h / 2))
    if r < 1e-9:
        return [Line(x, y, x + w, y), Line(x + w, y, x + w, y + h),
                Line(x + w, y + h, x, y + h), Line(x, y + h, x, y)]
    segs = [Line(x + r, y, x + w - r, y), Arc(x + w - r, y + r, r, 270, 360),
            Line(x + w, y + r, x + w, y + h - r), Arc(x + w - r, y + h - r, r, 0, 90),
            Line(x + w - r, y + h, x + r, y + h), Arc(x + r, y + h - r, r, 90, 180),
            Line(x, y + h - r, x, y + r), Arc(x + r, y + r, r, 180, 270)]
    return segs


def segments_to_polyline(segs, arc_step_deg=3.0):
    pts = []
    for s in segs:
        if isinstance(s, Line):
            pts.append((s.x0, s.y0)); pts.append((s.x1, s.y1))
        else:
            n = max(2, int(math.ceil(abs(s.a1 - s.a0) / arc_step_deg)))
            for i in range(n + 1):
                pts.append(s.point(i / n))
    out = [pts[0]]
    for p in pts[1:]:
        if abs(p[0] - out[-1][0]) > 1e-9 or abs(p[1] - out[-1][1]) > 1e-9:
            out.append(p)
    return out


def polygon_area(pts):
    a = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]; x1, y1 = pts[(i + 1) % len(pts)]
        a += x0 * y1 - x1 * y0
    return abs(a) / 2


def dedupe_segments(segs, tol=1e-4):
    """Remove duplicate straight segments (same endpoints either direction) so shared
    cut lines are cut only once. Arcs are de-duplicated by exact centre/radius/angles."""
    seen = set(); out = []
    q = lambda v: round(v / tol)
    for s in segs:
        if isinstance(s, Line):
            a = (q(s.x0), q(s.y0)); b = (q(s.x1), q(s.y1))
            key = ("L",) + (a + b if a <= b else b + a)
        else:
            key = ("A", q(s.cx), q(s.cy), q(s.r), q(s.a0), q(s.a1))
        if key in seen:
            continue
        seen.add(key); out.append(s)
    return out


def merge_collinear(lines, tol=1e-4):
    """Merge overlapping/adjacent collinear axis-aligned Lines (split shared edges become one cut)."""
    horiz = {}; vert = {}; other = []
    for l in lines:
        if abs(l.y0 - l.y1) < tol:
            horiz.setdefault(round(l.y0 / tol), []).append((min(l.x0, l.x1), max(l.x0, l.x1), l.y0))
        elif abs(l.x0 - l.x1) < tol:
            vert.setdefault(round(l.x0 / tol), []).append((min(l.y0, l.y1), max(l.y0, l.y1), l.x0))
        else:
            other.append(l)
    out = []
    for key, items in sorted(horiz.items()):
        items.sort(); cur = list(items[0])
        for a, b, c in items[1:]:
            if a <= cur[1] + tol: cur[1] = max(cur[1], b)
            else: out.append(Line(cur[0], cur[2], cur[1], cur[2])); cur = [a, b, c]
        out.append(Line(cur[0], cur[2], cur[1], cur[2]))
    for key, items in sorted(vert.items()):
        items.sort(); cur = list(items[0])
        for a, b, c in items[1:]:
            if a <= cur[1] + tol: cur[1] = max(cur[1], b)
            else: out.append(Line(cur[2], cur[0], cur[2], cur[1])); cur = [a, b, c]
        out.append(Line(cur[2], cur[0], cur[2], cur[1]))
    return out + other
