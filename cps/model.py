"""Document, deck, print and profile models. Everything here is plain data (JSON-serialisable)."""
from __future__ import annotations

import copy
import dataclasses
import time
import typing
import uuid
from dataclasses import dataclass, field
from typing import Optional


def new_id(prefix: str = "") -> str:
    return prefix + uuid.uuid4().hex[:12]


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------- serialisation helpers

def to_dict(obj):
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_dict(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, (list, tuple)):
        return [to_dict(v) for v in obj]
    if isinstance(obj, dict):
        return {str(k): to_dict(v) for k, v in obj.items()}
    return obj


_hints_cache: dict = {}


def _hints(cls):
    if cls not in _hints_cache:
        _hints_cache[cls] = typing.get_type_hints(cls)
    return _hints_cache[cls]


def _conv(tp, val):
    if val is None:
        return None
    origin = typing.get_origin(tp)
    args = typing.get_args(tp)
    if origin is typing.Union:
        non_none = [a for a in args if a is not type(None)]
        return _conv(non_none[0], val) if non_none else val
    if origin in (list, typing.List):
        return [_conv(args[0], v) for v in val] if args else list(val)
    if origin in (dict, typing.Dict):
        return {k: _conv(args[1], v) for k, v in val.items()} if len(args) == 2 else dict(val)
    if dataclasses.is_dataclass(tp):
        return from_dict(tp, val)
    return val


def from_dict(cls, data):
    """Tolerant loader: unknown keys ignored, missing keys take dataclass defaults."""
    hints = _hints(cls)
    kwargs = {}
    for f in dataclasses.fields(cls):
        if f.name in data:
            kwargs[f.name] = _conv(hints[f.name], data[f.name])
    return cls(**kwargs)


def clone(obj):
    return from_dict(type(obj), copy.deepcopy(to_dict(obj)))


# ---------------------------------------------------------------- card sizes

SIZE_PRESETS = {
    "Standard TCG": (63.0, 88.0, 3.0),
    "Poker": (63.5, 88.9, 3.0),
    "Bridge": (57.0, 89.0, 3.0),
    "Mini European": (44.0, 68.0, 2.5),
    "Mini American": (41.0, 63.0, 2.5),
    "Tarot": (70.0, 120.0, 3.5),
}

CUSTOM_SIZE = "Custom"

SHEET_PRESETS = {
    "A4": (210.0, 297.0), "A3": (297.0, 420.0), "US Letter": (215.9, 279.4),
    "A5": (148.0, 210.0), "Custom": (210.0, 297.0),
}


# ---------------------------------------------------------------- layers / designs

LAYER_TYPES = ("image", "text", "shape", "svg", "group")


def default_props(ltype: str) -> dict:
    if ltype == "image":
        return {"asset": "", "fit": "fill", "crop": [0, 0, 0, 0], "offset": [0.0, 0.0], "zoom": 1.0,
                "placeholder": False, "clip_radius": 0.0}
    if ltype == "svg":
        return {"asset": "", "fit": "fit"}
    if ltype == "text":
        return {"text": "Text", "font": "Segoe UI", "size_pt": 12.0, "bold": False, "italic": False,
                "color": "#000000", "align": "left", "valign": "top", "letter_spacing": 0.0,
                "line_spacing": 1.0, "wrap": True, "outline_w": 0.0, "outline_color": "#ffffff",
                "shadow": False, "shadow_dx": 0.3, "shadow_dy": 0.3, "shadow_color": "#000000",
                "shadow_opacity": 0.5, "vertical": False, "curve": 0.0, "binding": "", "autofit": False}
    if ltype == "shape":
        return {"kind": "rect", "fill": "#cccccc", "stroke": "#000000", "stroke_w": 0.3, "radius": 0.0,
                "points": [[0, 0], [1, 0], [0.5, 1]]}
    return {}


@dataclass
class Layer:
    id: str = field(default_factory=lambda: new_id("l_"))
    type: str = "shape"
    name: str = ""
    x: float = 0.0
    y: float = 0.0
    w: float = 10.0
    h: float = 10.0
    rotation: float = 0.0
    flip_h: bool = False
    flip_v: bool = False
    opacity: float = 1.0
    visible: bool = True
    locked: bool = False
    role: str = "print"          # "print" or "finish" (physical finishing mask, never printed)
    mask_first_child: bool = False  # group: first child acts as alpha mask for the rest
    props: dict = field(default_factory=dict)
    children: list["Layer"] = field(default_factory=list)

    @staticmethod
    def make(ltype: str, **kw) -> "Layer":
        props = default_props(ltype)
        props.update(kw.pop("props", {}))
        l = Layer(type=ltype, props=props, **kw)
        if not l.name:
            l.name = ltype.capitalize()
        return l


def walk_layers(layers):
    for l in layers:
        yield l
        if l.children:
            yield from walk_layers(l.children)


def find_layer(layers, lid):
    for l in walk_layers(layers):
        if l.id == lid:
            return l
    return None


@dataclass
class Design:
    id: str = field(default_factory=lambda: new_id("d_"))
    name: str = "Design"
    width: float = 63.5
    height: float = 88.9
    radius: float = 3.0
    background: str = "#ffffff"
    transparent_bg: bool = False
    layers: list[Layer] = field(default_factory=list)
    guides_h: list[float] = field(default_factory=list)
    guides_v: list[float] = field(default_factory=list)
    safe_margin: float = 3.0
    art_bleed: float = 0.0      # mm of bleed already contained around the trim box (imported art)
    kind: str = "card"          # card | back | template-frame ...
    contour_mode: str = "rect"  # rect | alpha (trace the artwork's alpha channel as the cut contour)
    source: str = ""            # original filename for imported images
    notes: str = ""


# ---------------------------------------------------------------- cards / decks

@dataclass
class Variant:
    id: str = field(default_factory=lambda: new_id("v_"))
    label: str = ""
    front: str = ""        # design id
    quantity: int = 1


@dataclass
class Card:
    id: str = field(default_factory=lambda: new_id("c_"))
    name: str = "Card"
    character: str = ""
    role: str = ""
    value: str = ""
    effect: str = ""
    flavor: str = ""
    number: str = ""
    custom: dict = field(default_factory=dict)
    group: str = ""
    notes: str = ""
    playtest_notes: str = ""
    balance_notes: str = ""
    version: str = "1"           # user-visible version identifier
    kind: str = "card"           # card | reference | rules
    quantity: int = 1
    enabled: bool = True
    width: float = 63.5
    height: float = 88.9
    radius: float = 3.0
    size_name: str = "Poker"
    front: str = ""              # design id
    back_mode: str = "inherit"   # inherit | design | blank | none
    back: str = ""               # design id used when back_mode == "design"
    variants: list[Variant] = field(default_factory=list)


@dataclass
class Deck:
    id: str = field(default_factory=lambda: new_id("k_"))
    name: str = "Deck"
    cards: list[Card] = field(default_factory=list)
    global_back: str = ""                     # design id ("" = blank back)
    group_backs: dict = field(default_factory=dict)   # group -> design id ("" = blank)
    notes: str = ""


# ---------------------------------------------------------------- profiles

@dataclass
class MaterialProfile:
    id: str = field(default_factory=lambda: new_id("m_"))
    name: str = "Material"
    manufacturer: str = ""
    paper_size: str = "A4"
    weight_gsm: float = 0.0
    thickness_mm: float = 0.0
    finish: str = "matte"                     # matte | satin | glossy
    coating: str = "single"                   # single | double
    opacity_notes: str = ""
    printer_media: str = ""
    print_quality: str = ""
    duplex: str = "manual"                    # manual | auto
    calibration_id: str = ""
    drying_time_s: int = 0
    lamination: str = "none"
    lamination_thickness_mm: float = 0.0      # per side
    blade_depth: str = ""
    cut_force: str = ""
    cut_speed: str = ""
    cut_passes: int = 0
    cost_per_sheet: float = 0.0
    verified: bool = False                    # True only once the user has recorded real-world success
    notes: str = ""


@dataclass
class PrinterProfile:
    id: str = field(default_factory=lambda: new_id("p_"))
    name: str = "Printer"
    paper_sizes: list[str] = field(default_factory=lambda: ["A4"])
    margin_top: float = 3.0
    margin_bottom: float = 3.0
    margin_left: float = 3.0
    margin_right: float = 3.0
    borderless_supported: bool = False
    auto_duplex_max_gsm: float = 0.0
    auto_duplex_sizes: list[str] = field(default_factory=list)
    manual_duplex_notes: str = ""
    feed_orientation: str = "portrait, short edge first"
    output_orientation: str = "printed side down"
    drying_time_s: int = 120
    recommended_driver: str = ""
    verified: bool = False
    notes: str = ""


@dataclass
class PlotterProfile:
    id: str = field(default_factory=lambda: new_id("t_"))
    name: str = "Plotter"
    registration: str = "four_L"              # four_L | three_L | none
    mark_inset: float = 10.0
    mark_length: float = 5.0
    mark_thickness: float = 1.0
    mark_clearance: float = 2.0               # keep-out margin around marks
    min_mark_length: float = 3.0
    max_width: float = 0.0                    # 0 = unspecified
    max_height: float = 0.0
    verified: bool = False
    notes: str = ""


@dataclass
class CalibrationProfile:
    """Correction applied to a printed page (front or back). Cut dimensions are never altered."""
    id: str = field(default_factory=lambda: new_id("cal_"))
    name: str = "Calibration"
    dx: float = 0.0          # mm
    dy: float = 0.0          # mm
    rotation: float = 0.0    # degrees (about page centre)
    sx: float = 1.0
    sy: float = 1.0
    shear: float = 0.0       # affine skew (dimensionless, x += shear * y)
    samples: int = 0
    stddev_mm: float = 0.0
    note: str = ""
    separate_back: bool = True


@dataclass
class FrontBackCalibration:
    front: CalibrationProfile = field(default_factory=lambda: CalibrationProfile(name="Front"))
    back: CalibrationProfile = field(default_factory=lambda: CalibrationProfile(name="Back"))


# ---------------------------------------------------------------- print settings / history

@dataclass
class PrintSettings:
    sheet_name: str = "A4"
    sheet_w: float = 210.0
    sheet_h: float = 297.0
    orientation: str = "portrait"    # portrait | landscape | auto  (saved projects keep their stored value)
    margin: float = 5.0
    gutter: float = 1.25
    bleed: float = 0.0
    bleed_mode: str = "none"         # none | included | mirror | replicate
    layout: str = "grid"             # grid | pack
    allow_rotate: bool = True
    duplex: str = "auto"             # none | auto | manual
    flip: str = "long"               # long | short
    page_order: str = "interleaved"  # interleaved | fronts_then_backs | manual_refeed
    reverse_backs: bool = False
    mirror_back_art: bool = False    # explicit user request only
    cut_mode: str = "silhouette"     # none | silhouette (printed marks) | studio_pc (Silhouette Studio prints its own marks) | crop_marks | guillotine
    pc_margin_x: float = 10.0        # studio_pc: registration-mark inset from the left/right paper edge (mm). Studio's default is 15.88 - set Left/Right Inset to this value in Studio too
    pc_margin_y: float = 10.0       # studio_pc: inset from the top/bottom edge; the full-width top/bottom band reserved by Studio (mm)
    cut_offset_x: float = 0.0        # studio_pc: shift of the CUT LINES only (mm, +right) to compensate a constant printer/machine offset
    cut_offset_y: float = 0.5        # studio_pc: shift of the cut lines only (mm, +down). Artwork and layout never move. DEFAULT 0.5 mm = measured machine offset of the user's printer/cutter; it applies to every new job so it cannot be forgotten
    pc_mark_thickness: float = 0.5   # studio_pc: Studio default mark line thickness (mm)
    studio_marks_in_print: bool = True   # studio_pc: the app's own Print / PDF output draws Studio-style marks (the package PNGs never do)
    pc_mark_len: float = 20.0        # studio_pc: registration-mark arm length (Studio default); corner squares reserved = inset + arm
    blank_cards: bool = False        # print the sheet exactly as laid out (marks, cut lines, positions) but WITHOUT any card artwork, front and back
    plotter_id: str = ""
    material_id: str = ""
    printer_id: str = ""
    calibration: FrontBackCalibration = field(default_factory=FrontBackCalibration)
    dpi: int = 300
    crop_marks: bool = False
    cut_lines: bool = False
    guillotine_guides: bool = False
    sheet_ids: bool = True
    actual_size_reminder: bool = True
    exclude_reg_from_lamination: bool = True
    auto_mark_length: bool = True
    price_currency: str = "EUR"
    back_orientation: str = "physical_top"   # physical_top | page_upright
    manual_offsets: dict = field(default_factory=dict)   # instance key -> [dx, dy] mm
    contour_simplify: float = 0.05
    job_name: str = "Job"


@dataclass
class JobCard:
    card_id: str = ""
    variant_id: str = ""
    name: str = ""
    quantity: int = 0
    fingerprint: str = ""
    version: str = ""


@dataclass
class PrintJobRecord:
    id: str = field(default_factory=lambda: new_id("j_"))
    name: str = ""
    when: str = field(default_factory=now_iso)
    deck_id: str = ""
    note: str = ""
    sheets: int = 0
    total_cards: int = 0
    settings: dict = field(default_factory=dict)
    cards: list[JobCard] = field(default_factory=list)
    snapshot: dict = field(default_factory=dict)   # "card:variant" -> payload used for version comparison


@dataclass
class AssetInfo:
    name: str = ""
    ext: str = ""
    width: int = 0
    height: int = 0
    size: int = 0
    kind: str = "image"     # image | svg | font


@dataclass
class Template:
    id: str = field(default_factory=lambda: new_id("t_"))
    name: str = "Template"
    kind: str = "card"      # card | frame | text | group | background | back | finish | deck
    design: Optional[Design] = None
    layers: list[Layer] = field(default_factory=list)
    deck: Optional[Deck] = None


@dataclass
class Rulebook:
    id: str = field(default_factory=lambda: new_id("rb_"))
    name: str = "Rulebook"
    markdown: str = ""
    page_size: str = "A5"
    page_w: float = 148.0
    page_h: float = 210.0
    margin: float = 12.0
    font: str = "Segoe UI"
    font_size: float = 10.0
    line_height: float = 1.2
    heading_color: str = "#1a1a1f"
    page_numbers: bool = True
    header: str = ""
    card_width: float = 40.0
    mode: str = "booklet"            # single | booklet | spreads
    duplex_single: bool = True       # single mode: page 2 on the back of page 1
    sheet: str = "auto"              # auto | A4 | A3 | US Letter | Custom
    sheet_w: float = 297.0
    sheet_h: float = 210.0
    rotate_backs: bool = False       # long-edge flip drivers want the back rotated by 180 degrees
    fold_marks: bool = True
    sides: str = "all"               # all | fronts | backs
    theme: str = "legacy"            # rbtheme id: "legacy" = the original look (old engine); built-in ids or a project theme id
    theme_overrides: dict = field(default_factory=dict)   # this rulebook's own changes on top of the theme (sparse)
    footer: str = ""                 # footer text ({n} page, {total} pages, {title} rulebook name)
    break_h1: bool = False           # themed rulebooks: every H1 starts a new page
    break_h2: bool = False           # themed rulebooks: every H2 starts a new page
    bleed: float = 0.0               # mm of page background that is painted beyond the trim (single-page mode on a larger sheet)


@dataclass
class ProjectData:
    format_version: int = 1
    app_version: str = ""
    id: str = field(default_factory=lambda: new_id("p_"))
    name: str = "Untitled"
    created: str = field(default_factory=now_iso)
    modified: str = field(default_factory=now_iso)
    assets: dict[str, AssetInfo] = field(default_factory=dict)
    designs: dict[str, Design] = field(default_factory=dict)
    decks: list[Deck] = field(default_factory=list)
    templates: dict[str, Template] = field(default_factory=dict)
    materials: dict[str, MaterialProfile] = field(default_factory=dict)
    printers: dict[str, PrinterProfile] = field(default_factory=dict)
    plotters: dict[str, PlotterProfile] = field(default_factory=dict)
    calibrations: dict[str, FrontBackCalibration] = field(default_factory=dict)
    print_settings: PrintSettings = field(default_factory=PrintSettings)
    print_history: list[PrintJobRecord] = field(default_factory=list)
    rulebooks: list[Rulebook] = field(default_factory=list)
    themes: dict[str, dict] = field(default_factory=dict)      # custom rulebook themes (rbtheme)
    inserts: list[dict] = field(default_factory=list)          # card-box insert designs (insertgen.InsertSpec dicts)
    insert_box: dict = field(default_factory=dict)             # lidded box design (insertgen.BoxSpec dict)
    grid_box: dict = field(default_factory=dict)               # grid box design (boxgen.GridSpec dict)
    notes: str = ""
