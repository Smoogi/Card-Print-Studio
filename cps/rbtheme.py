"""Rulebook themes: all visual styling of a rulebook as plain data, separate from its Markdown.

A theme is a sparse JSON-able dict that is deep-merged over DEFAULT; a rulebook may add its own overrides on top (Rulebook.theme_overrides).
"legacy" is the pre-theme look: the old engine renders it unchanged, so rulebooks made before themes existed keep their appearance.
Theme files (*.cpstheme) are plain JSON, sanitised on import (unknown keys dropped, values coerced, nothing executable); background images travel inside the file.
"""
from __future__ import annotations

import base64
import copy
import json
import os
import re
import tempfile

LEGACY = "legacy"
FILE_EXT = ".cpstheme"
MAX_THEME_ASSET = 6 * 1024 * 1024

WEIGHTS = ["light", "normal", "medium", "semibold", "bold", "black"]
ALIGNS = ["left", "center", "right", "justify"]
RULES = ["none", "line", "double", "ornament"]
BG_FITS = ["cover", "contain", "stretch", "tile"]
TEXTURES = ["none", "paper", "linen", "dots", "grid"]
VALIGN = ["top", "middle", "bottom"]
HALIGN = ["left", "center", "right"]
POSITIONS = ["bottom-center", "bottom-left", "bottom-right", "bottom-outside", "bottom-inside",
             "top-center", "top-left", "top-right", "top-outside", "top-inside"]
CALLOUT_KINDS = ["important", "note", "tip", "example", "warning", "custom", "quote"]
STYLE_NAMES = ["title", "h1", "h2", "h3", "body", "list", "caption", "table_head", "table_cell", "callout_title", "callout_body",
               "header", "footer", "page_number", "cover_title", "cover_subtitle", "quote"]
STYLE_LABELS = {"title": "Document title", "h1": "Heading 1", "h2": "Heading 2", "h3": "Heading 3", "body": "Body text", "list": "Lists",
                "caption": "Captions", "table_head": "Table header", "table_cell": "Table cells", "callout_title": "Callout title",
                "callout_body": "Callout body", "header": "Page header", "footer": "Page footer", "page_number": "Page number",
                "cover_title": "Cover title", "cover_subtitle": "Cover subtitle", "quote": "Quotes"}


def _style(**kw):
    s = {"font": "", "size": 1.0, "weight": "normal", "italic": False, "color": "#16161a", "align": "left", "line_height": 1.2,
         "before": 0.0, "after": 1.6, "letter_spacing": 0.0, "bg": "", "bg_pad": 1.5, "rule": "none", "rule_color": "#888888",
         "rule_w": 0.3, "indent": 0.0, "upper": False}
    s.update(kw)
    return s


def _callout(bg="#f2f2f2", border="#999999", accent="#666666", **kw):
    c = {"bg": bg, "border": border, "border_w": 0.3, "accent": accent, "accent_w": 1.4, "radius": 1.5, "padding": 2.6,
         "icon": "auto", "icon_color": accent, "title_color": "", "body_color": "", "title": "", "margin_before": 1.5, "margin_after": 3.0}
    c.update(kw)
    return c


def _border(**kw):
    b = {"enabled": False, "color": "#999999", "width": 0.4, "inset": 5.0, "radius": 0.0, "style": "solid"}
    b.update(kw)
    return b


DEFAULT = {
    "name": "Default",
    "page": {"bg_color": "#ffffff", "bg_image": "", "bg_texture": "none", "bg_opacity": 1.0, "bg_fit": "cover",
             "first": {"bg_color": "", "bg_image": "", "bg_texture": "", "bg_opacity": 1.0},
             "border": _border()},
    "cover": {"bg_color": "", "bg_image": "", "bg_texture": "", "bg_opacity": 1.0, "bg_fit": "cover", "valign": "middle",
              "border": _border(), "extra_margin": 4.0, "show_chrome": False},
    "styles": {
        "title": _style(size=2.8, weight="bold", align="center", after=3.0, line_height=1.1),
        "h1": _style(size=2.0, weight="bold", before=0.0, after=2.6, line_height=1.1),
        "h2": _style(size=1.5, weight="bold", before=4.5, after=1.8, line_height=1.1),
        "h3": _style(size=1.2, weight="bold", before=3.2, after=1.2),
        "body": _style(after=1.8),
        "list": _style(after=0.9),
        "caption": _style(size=0.85, italic=True, color="#555555", align="center", before=1.0, after=2.0),
        "table_head": _style(weight="bold", color="#ffffff", size=0.95, after=0.0),
        "table_cell": _style(size=0.95, after=0.0, line_height=1.1),
        "callout_title": _style(weight="bold", after=1.0),
        "callout_body": _style(size=0.95, after=1.2),
        "header": _style(size=0.8, color="#555555", align="center"),
        "footer": _style(size=0.8, color="#555555", align="center"),
        "page_number": _style(size=0.85, color="#555555", align="center"),
        "cover_title": _style(size=3.4, weight="bold", align="center", after=3.0, line_height=1.05),
        "cover_subtitle": _style(size=1.4, align="center", color="#444444", after=4.0),
        "quote": _style(italic=True, color="#444444"),
    },
    "callouts": {
        "important": _callout("#fdecea", "#d9534f", "#c0392b", title="Important"),
        "note": _callout("#eaf2fb", "#8fb4de", "#3a78bf", title="Note"),
        "tip": _callout("#eaf6ec", "#8fcb9b", "#2e8b57", title="Tip"),
        "example": _callout("#fff7e0", "#e0c872", "#b8860b", title="Example"),
        "warning": _callout("#fff1e0", "#f0a04b", "#d9730d", title="Warning"),
        "custom": _callout("#f2f2f2", "#bbbbbb", "#777777", icon="none"),
        "quote": _callout("", "", "#999999", border_w=0.0, accent_w=0.8, radius=0.0, padding=2.2, icon="none"),
    },
    "table": {"head_bg": "#333333", "head_color": "#ffffff", "row_bg": "", "alt_bg": "#f1f1f1", "border_color": "#bbbbbb", "border_w": 0.2,
              "padding": 1.4, "halign": "left", "valign": "middle", "repeat_header": True, "outer_border": True, "radius": 0.0,
              "inner_vertical": True, "before": 1.0, "after": 3.0},
    "image": {"spacing": 3.0, "group_gap": 8.0, "align": "center", "border": False, "border_color": "#888888", "border_w": 0.25,
              "fit_row": False, "shadow": False, "shadow_color": "#55000000", "shadow_offset": 0.8, "arrow_color": "#666666", "caption_gap": 1.2,
              "before": 1.0, "after": 2.5, "min_width": 10.0, "highlight_color": "#e8a100"},
    "header": {"left": "", "center": "", "right": "", "rule": False, "rule_color": "#bbbbbb", "rule_w": 0.2, "offset": 0.5},
    "footer": {"left": "", "center": "", "right": "", "rule": False, "rule_color": "#bbbbbb", "rule_w": 0.2, "offset": 0.5},
    "page_number": {"enabled": True, "position": "bottom-center", "format": "{n}", "skip_cover": True},
    "layout": {"column_gap": 6.0, "column_before": 1.0, "column_after": 2.5, "extra_margin": 0.0, "min_lines": 2, "keep_fraction": 0.55, "separator": "line",
               "separator_color": "#999999", "separator_w": 0.3, "separator_gap": 3.0},
}

# ------------------------------------------------------------------ built-in themes (sparse: only what differs from DEFAULT)


def _calls(**kinds):
    return kinds


BUILTIN = {
    "classic": {
        "name": "Classic",
        "page": {"bg_color": "#fbf4e2", "bg_texture": "paper", "bg_opacity": 0.55, "border": _border(enabled=True, color="#9a6b3b", width=0.5, inset=5.0, radius=1.0, style="double")},
        "cover": {"bg_color": "#f1e2c0", "bg_texture": "paper", "border": _border(enabled=True, color="#7a1f1f", width=0.9, inset=7.0, radius=2.0, style="double"), "valign": "middle"},
        "styles": {
            "title": {"font": "Georgia", "color": "#7a1f1f", "size": 3.0, "rule": "ornament", "rule_color": "#9a6b3b"},
            "h1": {"font": "Georgia", "color": "#7a1f1f", "size": 2.0, "rule": "double", "rule_color": "#9a6b3b", "after": 3.2},
            "h2": {"font": "Georgia", "color": "#7a1f1f", "size": 1.5, "rule": "line", "rule_color": "#c9a46a", "before": 5.0},
            "h3": {"font": "Georgia", "color": "#5a3a1a", "italic": True, "size": 1.2},
            "body": {"color": "#33261a", "line_height": 1.25},
            "list": {"color": "#33261a"},
            "caption": {"color": "#6b5a47"},
            "table_head": {"font": "Georgia", "color": "#fff6e0"},
            "table_cell": {"color": "#33261a"},
            "callout_title": {"font": "Georgia", "color": "#33261a"},
            "callout_body": {"color": "#33261a"},
            "header": {"font": "Georgia", "italic": True, "color": "#7a5a3a"},
            "footer": {"font": "Georgia", "color": "#7a5a3a"},
            "page_number": {"font": "Georgia", "color": "#7a1f1f", "weight": "bold"},
            "cover_title": {"font": "Georgia", "color": "#7a1f1f", "size": 3.6, "rule": "ornament", "rule_color": "#9a6b3b"},
            "cover_subtitle": {"font": "Georgia", "italic": True, "color": "#5a3a1a"},
            "quote": {"font": "Georgia", "color": "#5a3a1a"},
        },
        "callouts": {
            "important": {"bg": "#f8e3d6", "border": "#b5472b", "accent": "#9c2f1a", "radius": 1.0},
            "note": {"bg": "#efe6cf", "border": "#b69f6a", "accent": "#8a6d2b", "radius": 1.0},
            "tip": {"bg": "#e7efd9", "border": "#9db477", "accent": "#55742b", "radius": 1.0},
            "example": {"bg": "#fbf0cc", "border": "#d9b95b", "accent": "#a67c00", "radius": 1.0},
            "warning": {"bg": "#f6dcd0", "border": "#cf7a4d", "accent": "#a8431a", "radius": 1.0},
            "custom": {"bg": "#f1e6cc", "border": "#c9a46a", "accent": "#9a6b3b", "radius": 1.0},
            "quote": {"accent": "#9a6b3b"},
        },
        "table": {"head_bg": "#7a1f1f", "head_color": "#fff6e0", "alt_bg": "#f1e4c4", "border_color": "#c9a46a", "border_w": 0.25},
        "header": {"rule": True, "rule_color": "#c9a46a"},
        "footer": {"rule": False},
        "image": {"border": True, "border_color": "#9a6b3b", "border_w": 0.2, "shadow": True, "arrow_color": "#7a1f1f"},
        "layout": {"separator": "ornament", "separator_color": "#9a6b3b"},
    },
    "modern": {
        "name": "Modern",
        "page": {"bg_color": "#ffffff"},
        "cover": {"bg_color": "#14213d", "valign": "middle", "show_chrome": False},
        "styles": {
            "title": {"font": "Segoe UI", "weight": "black", "color": "#14213d", "size": 3.0, "align": "left"},
            "h1": {"font": "Segoe UI", "weight": "black", "color": "#14213d", "size": 2.1, "rule": "line", "rule_color": "#fca311", "rule_w": 1.0, "after": 3.0},
            "h2": {"font": "Segoe UI", "weight": "bold", "color": "#14213d", "size": 1.5, "before": 5.0},
            "h3": {"font": "Segoe UI", "weight": "semibold", "color": "#e07a00", "size": 1.15, "upper": True, "letter_spacing": 0.15},
            "body": {"color": "#1b1f24", "line_height": 1.28},
            "caption": {"italic": False, "color": "#5b6573"},
            "table_head": {"color": "#ffffff"},
            "header": {"color": "#8a93a0", "align": "left", "upper": True, "letter_spacing": 0.2},
            "footer": {"color": "#8a93a0"},
            "page_number": {"weight": "bold", "color": "#14213d"},
            "cover_title": {"color": "#ffffff", "weight": "black", "size": 4.0, "align": "left"},
            "cover_subtitle": {"color": "#fca311", "align": "left", "size": 1.5},
        },
        "callouts": {
            "important": {"bg": "#fff4e5", "border": "", "border_w": 0.0, "accent": "#e07a00", "accent_w": 1.8, "radius": 1.0},
            "note": {"bg": "#eef3fb", "border": "", "border_w": 0.0, "accent": "#2b6cb0", "accent_w": 1.8, "radius": 1.0},
            "tip": {"bg": "#e9f7ef", "border": "", "border_w": 0.0, "accent": "#1e9e5a", "accent_w": 1.8, "radius": 1.0},
            "example": {"bg": "#f5f3ff", "border": "", "border_w": 0.0, "accent": "#6b46c1", "accent_w": 1.8, "radius": 1.0},
            "warning": {"bg": "#feeceb", "border": "", "border_w": 0.0, "accent": "#d92d20", "accent_w": 1.8, "radius": 1.0},
            "custom": {"bg": "#f3f4f6", "border": "", "border_w": 0.0, "accent": "#6b7280", "accent_w": 1.8, "radius": 1.0},
            "quote": {"accent": "#fca311", "accent_w": 1.0},
        },
        "table": {"head_bg": "#14213d", "alt_bg": "#f3f5f9", "border_color": "#d7dce5", "border_w": 0.15, "inner_vertical": False, "outer_border": False},
        "header": {"rule": True, "rule_color": "#e5e8ee"},
        "image": {"border": False, "shadow": True, "arrow_color": "#fca311"},
        "layout": {"separator": "line", "separator_color": "#fca311", "separator_w": 0.8},
    },
    "minimal": {
        "name": "Japanese Minimalist",
        "page": {"bg_color": "#fcfbf8", "border": _border(enabled=False)},
        "cover": {"bg_color": "#fcfbf8", "valign": "middle", "border": _border(enabled=True, color="#2b2b2b", width=0.2, inset=10.0)},
        "styles": {
            "title": {"font": "Yu Mincho", "weight": "light", "color": "#2b2b2b", "size": 2.8, "letter_spacing": 0.8, "after": 6.0},
            "h1": {"font": "Yu Mincho", "weight": "light", "color": "#2b2b2b", "size": 1.9, "letter_spacing": 0.5, "rule": "line", "rule_color": "#c0392b", "rule_w": 0.35, "after": 4.0, "before": 6.0},
            "h2": {"font": "Yu Mincho", "weight": "normal", "color": "#2b2b2b", "size": 1.35, "letter_spacing": 0.3, "before": 7.0, "after": 2.4},
            "h3": {"font": "Yu Gothic", "weight": "medium", "color": "#c0392b", "size": 1.0, "letter_spacing": 0.35, "upper": True, "before": 5.0},
            "body": {"font": "Yu Gothic", "weight": "light", "color": "#3a3a3a", "line_height": 1.5, "after": 2.6},
            "list": {"font": "Yu Gothic", "weight": "light", "color": "#3a3a3a", "line_height": 1.45},
            "caption": {"font": "Yu Gothic", "italic": False, "color": "#7a7a7a", "size": 0.8, "letter_spacing": 0.2},
            "table_head": {"font": "Yu Gothic", "weight": "medium", "color": "#2b2b2b", "letter_spacing": 0.2},
            "table_cell": {"font": "Yu Gothic", "weight": "light", "color": "#3a3a3a"},
            "callout_title": {"font": "Yu Mincho", "weight": "normal", "color": "#2b2b2b", "letter_spacing": 0.2},
            "callout_body": {"font": "Yu Gothic", "weight": "light", "color": "#3a3a3a", "line_height": 1.4},
            "header": {"font": "Yu Gothic", "color": "#9a9a9a", "letter_spacing": 0.4, "weight": "light"},
            "footer": {"font": "Yu Gothic", "color": "#9a9a9a", "weight": "light"},
            "page_number": {"font": "Yu Mincho", "color": "#c0392b", "weight": "normal"},
            "cover_title": {"font": "Yu Mincho", "weight": "light", "color": "#2b2b2b", "size": 3.4, "letter_spacing": 1.0},
            "cover_subtitle": {"font": "Yu Gothic", "weight": "light", "color": "#7a7a7a", "letter_spacing": 0.4},
            "quote": {"font": "Yu Mincho", "color": "#555555"},
        },
        "callouts": {
            "important": {"bg": "", "border": "", "border_w": 0.0, "accent": "#c0392b", "accent_w": 0.6, "radius": 0.0, "padding": 3.0, "icon": "none"},
            "note": {"bg": "", "border": "", "border_w": 0.0, "accent": "#2b2b2b", "accent_w": 0.3, "radius": 0.0, "padding": 3.0, "icon": "none"},
            "tip": {"bg": "#f4f2ec", "border": "", "border_w": 0.0, "accent": "#9a9a9a", "accent_w": 0.3, "radius": 0.0, "padding": 3.0, "icon": "none"},
            "example": {"bg": "#f4f2ec", "border": "#e2ddd0", "border_w": 0.2, "accent": "#c0392b", "accent_w": 0.0, "radius": 0.0, "padding": 3.2, "icon": "none"},
            "warning": {"bg": "", "border": "#c0392b", "border_w": 0.3, "accent": "#c0392b", "accent_w": 0.0, "radius": 0.0, "padding": 3.0, "icon": "none"},
            "custom": {"bg": "", "border": "#bbbbbb", "border_w": 0.2, "accent_w": 0.0, "radius": 0.0, "padding": 3.0},
            "quote": {"accent": "#c0392b", "accent_w": 0.3},
        },
        "table": {"head_bg": "", "head_color": "#2b2b2b", "alt_bg": "", "border_color": "#2b2b2b", "border_w": 0.15, "inner_vertical": False,
                  "outer_border": False, "padding": 1.8},
        "layout": {"extra_margin": 4.0, "separator": "line", "separator_color": "#c0392b", "separator_w": 0.25, "column_gap": 8.0},
        "image": {"spacing": 4.0, "arrow_color": "#c0392b"},
    },
    "print": {
        "name": "Print Friendly",
        "page": {"bg_color": "#ffffff"},
        "cover": {"bg_color": "", "valign": "middle", "border": _border(enabled=True, color="#000000", width=0.5, inset=8.0)},
        "styles": {
            "title": {"color": "#000000"}, "h1": {"color": "#000000", "rule": "line", "rule_color": "#000000", "rule_w": 0.4},
            "h2": {"color": "#000000"}, "h3": {"color": "#000000"}, "body": {"color": "#000000"}, "list": {"color": "#000000"},
            "caption": {"color": "#333333"},
            "table_head": {"color": "#000000", "weight": "bold"}, "table_cell": {"color": "#000000"},
            "callout_title": {"color": "#000000"}, "callout_body": {"color": "#000000"},
            "header": {"color": "#333333"}, "footer": {"color": "#333333"}, "page_number": {"color": "#000000"},
            "cover_title": {"color": "#000000"}, "cover_subtitle": {"color": "#333333"}, "quote": {"color": "#222222"},
        },
        "callouts": {
            "important": {"bg": "", "border": "#000000", "border_w": 0.6, "accent": "#000000", "accent_w": 1.6, "radius": 0.0, "icon_color": "#000000"},
            "note": {"bg": "", "border": "#000000", "border_w": 0.25, "accent": "#000000", "accent_w": 0.0, "radius": 0.0, "icon_color": "#000000"},
            "tip": {"bg": "", "border": "#555555", "border_w": 0.25, "accent": "#555555", "accent_w": 0.0, "radius": 0.0, "icon_color": "#555555"},
            "example": {"bg": "", "border": "#000000", "border_w": 0.25, "accent": "#000000", "accent_w": 1.0, "radius": 0.0, "icon_color": "#000000"},
            "warning": {"bg": "#e9e9e9", "border": "#000000", "border_w": 0.8, "accent": "#000000", "accent_w": 0.0, "radius": 0.0, "icon_color": "#000000"},
            "custom": {"bg": "", "border": "#000000", "border_w": 0.25, "accent_w": 0.0, "radius": 0.0},
            "quote": {"accent": "#000000"},
        },
        "table": {"head_bg": "", "head_color": "#000000", "alt_bg": "", "border_color": "#000000", "border_w": 0.25},
        "image": {"border": True, "border_color": "#000000", "shadow": False, "arrow_color": "#000000"},
        "layout": {"separator_color": "#000000"},
    },
}
BUILTIN_IDS = [LEGACY] + list(BUILTIN)


def builtin_name(tid):
    return "Legacy (original look)" if tid == LEGACY else BUILTIN[tid]["name"]


# ------------------------------------------------------------------ merge / sanitise

def deep_merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict): out[k] = deep_merge(out[k], v)
        else: out[k] = copy.deepcopy(v)
    return out


_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
_ENUMS = {"weight": WEIGHTS, "align": ALIGNS, "rule": RULES, "bg_fit": BG_FITS, "bg_texture": TEXTURES + [""], "valign": VALIGN, "halign": HALIGN,
          "position": POSITIONS, "separator": ["line", "double", "ornament", "none"], "style": ["solid", "double"]}


def sanitize(data, ref=None):
    """Keep only keys that exist in the reference structure, coerce types, drop bad colours/enums. Never raises."""
    ref = DEFAULT if ref is None else ref
    out = {}
    if not isinstance(data, dict): return out
    for k, rv in ref.items():
        if k not in data: continue
        v = data[k]
        if isinstance(rv, dict):
            if k in ("styles", "callouts") or isinstance(v, dict):
                if k == "styles": out[k] = {s: sanitize(v.get(s), rv[s]) for s in rv if isinstance(v, dict) and isinstance(v.get(s), dict)}
                elif k == "callouts": out[k] = {s: sanitize(v.get(s), rv[s]) for s in rv if isinstance(v, dict) and isinstance(v.get(s), dict)}
                else: out[k] = sanitize(v, rv)
            continue
        try:
            if isinstance(rv, bool): out[k] = bool(v) if isinstance(v, (bool, int)) else str(v).lower() in ("1", "true", "yes")
            elif isinstance(rv, (int, float)): out[k] = float(v) if not isinstance(v, bool) else float(int(v))
            else:
                s = str(v)
                if k in _ENUMS and s not in _ENUMS[k]: continue
                if k.endswith(("color", "bg", "accent", "border")) and s and not _COLOR_RE.match(s): continue
                if k == "icon" and len(s) > 3 and s not in ("auto", "none"): continue
                if k == "bg_image" and s and not re.fullmatch(r"[0-9a-fA-F]{8,64}", s): continue
                out[k] = s[:300]
        except (TypeError, ValueError):
            continue
    if "name" in data and "name" in ref: out["name"] = str(data["name"])[:80]
    return out


def resolved(rb, project=None):
    """The effective theme dict of a rulebook: DEFAULT <- theme <- the rulebook's own overrides."""
    tid = getattr(rb, "theme", LEGACY)
    base = BUILTIN.get(tid)
    if base is None and project is not None: base = (project.data.themes or {}).get(tid)
    if base is None: base = BUILTIN["classic"] if tid != LEGACY else {}
    return deep_merge(deep_merge(DEFAULT, sanitize(base)), sanitize(getattr(rb, "theme_overrides", {}) or {}))


def theme_choices(project):
    out = [(t, builtin_name(t)) for t in BUILTIN_IDS]
    out += [(t, d.get("name", t)) for t, d in sorted((project.data.themes or {}).items(), key=lambda kv: kv[1].get("name", ""))]
    return out


def is_builtin(tid): return tid in BUILTIN_IDS


def new_theme_id():
    from .model import new_id
    return new_id("t_")


def theme_data(project, tid):
    """The sparse stored definition of a theme (copy)."""
    if tid in BUILTIN: return copy.deepcopy(BUILTIN[tid])
    return copy.deepcopy((project.data.themes or {}).get(tid, {}))


def duplicate(project, tid, name=None):
    d = theme_data(project, tid)
    d["name"] = name or ((d.get("name") or builtin_name(tid)) + " copy")
    nid = new_theme_id(); project.data.themes[nid] = sanitize(d); project.touch()
    return nid


def diff(base, new):
    """Sparse dict of what differs in `new` from `base` (both full theme dicts)."""
    out = {}
    for k, v in new.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            d = diff(base[k], v)
            if d: out[k] = d
        elif base.get(k) != v: out[k] = copy.deepcopy(v)
    return out


# ------------------------------------------------------------------ files

def collect_assets(data):
    """Asset hashes referenced by a theme dict."""
    found = set()
    def walk(d):
        for k, v in d.items():
            if isinstance(v, dict): walk(v)
            elif k == "bg_image" and v: found.add(v)
    walk(data)
    return found


def export_theme(project, tid, path):
    d = sanitize(theme_data(project, tid))
    assets = {}
    for h in collect_assets(d):
        p = project.asset_path(h)
        if p and p.stat().st_size <= MAX_THEME_ASSET:
            assets[h] = {"ext": p.suffix.lstrip("."), "data": base64.b64encode(p.read_bytes()).decode("ascii")}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"cps_theme": 1, "name": d.get("name", "Theme"), "data": d, "assets": assets}, f, indent=1)


def import_theme(project, path):
    """Read a .cpstheme file into the project as a new custom theme; returns (theme id, warnings). Raises ValueError on a file that is not a theme."""
    warnings = []
    try:
        with open(path, encoding="utf-8") as f: raw = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError(f"Not a readable theme file: {e}")
    if not isinstance(raw, dict) or raw.get("cps_theme") != 1 or not isinstance(raw.get("data"), dict):
        raise ValueError("This is not a Card Print Studio theme file.")
    d = sanitize(raw["data"]); d["name"] = str(raw.get("name") or d.get("name") or "Imported theme")[:80]
    remap = {}
    for h, a in (raw.get("assets") or {}).items():
        try:
            blob = base64.b64decode(a.get("data", ""), validate=True)
            ext = re.sub(r"[^a-z0-9]", "", str(a.get("ext", "png")).lower())[:5] or "png"
            if ext not in ("png", "jpg", "jpeg", "webp", "bmp") or len(blob) > MAX_THEME_ASSET: raise ValueError("unsupported image")
            from PySide6.QtGui import QImage
            if QImage.fromData(blob).isNull(): raise ValueError("not an image")
            remap[h] = project.add_asset_bytes(blob, "theme-bg." + ext)
        except (ValueError, TypeError) as e:
            warnings.append(f"background image {h[:8]} skipped ({e})")
    def fix(dd):
        for k, v in list(dd.items()):
            if isinstance(v, dict): fix(v)
            elif k == "bg_image" and v: dd[k] = remap.get(v, v if project.data.assets.get(v) else "")
    fix(d)
    nid = new_theme_id(); project.data.themes[nid] = d; project.touch()
    return nid, warnings
