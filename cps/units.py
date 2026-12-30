"""Unit helpers. Millimetres are the authoritative unit for all physical geometry."""
MM_PER_INCH = 25.4
PT_PER_INCH = 72.0


def mm_to_px(mm: float, dpi: float) -> float:
    return mm / MM_PER_INCH * dpi


def px_to_mm(px: float, dpi: float) -> float:
    return px / dpi * MM_PER_INCH


def mm_to_pt(mm: float) -> float:
    return mm / MM_PER_INCH * PT_PER_INCH


def pt_to_mm(pt: float) -> float:
    return pt / PT_PER_INCH * MM_PER_INCH


def effective_dpi(px_size: float, mm_size: float) -> float:
    """Effective print resolution of `px_size` pixels spread over `mm_size` millimetres."""
    return px_size / mm_size * MM_PER_INCH if mm_size > 0 else 0.0
