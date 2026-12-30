"""Ready-made templates that ship with the application and appear in every project's Templates list."""
from __future__ import annotations

from .model import Design, Layer, Template

ACCENT = "#a8483e"


def _shape(name, x, y, w, h, kind="round", fill="", stroke="", radius=0.0, stroke_w=0.3):
    return Layer.make("shape", name=name, x=x, y=y, w=w, h=h, props={"kind": kind, "fill": fill, "stroke": stroke, "radius": radius, "stroke_w": stroke_w})


def _text(name, x, y, w, h, text, size, color="#1c1c22", bold=False, align="left", valign="top", fit=False, font="Segoe UI", ls=1.0):
    return Layer.make("text", name=name, x=x, y=y, w=w, h=h, props={"text": text, "font": font, "size_pt": size, "bold": bold, "color": color, "align": align,
                                                                      "valign": valign, "autofit": fit, "wrap": True, "line_spacing": ls})


def turn_order_reference() -> Template:
    """Numbered turn steps with an optional-step tint, a row of mini cards and a note box (63 x 88 mm)."""
    L = []
    L.append(_shape("Frame", 2.0, 2.0, 59.0, 84.0, stroke=ACCENT, radius=2.0, stroke_w=0.5))
    L.append(_shape("Header band", 4.0, 4.0, 55.0, 7.0, fill=ACCENT, radius=1.8, stroke_w=0))
    L.append(_text("Header title", 4.0, 4.0, 55.0, 7.0, "TURN ORDER", 10.5, "#ffffff", True, "center", "middle"))
    steps = [("REACTION · OPTIONAL", "Activate a Reaction instead of step 2.", "#efe6d8", "#946a14"),
             ("TAKE A GROUP", "Take all cards from either group.", "#eeeeee", "#1c1c22"),
             ("REFILL THE ROW", "Slide cards left. Refill to 5 from the right.", "#eeeeee", "#1c1c22"),
             ("ABILITY / GAMBLE · OPTIONAL", "Only if no Reaction was used.", "#e3eadf", "#2f6b3f"),
             ("SPLIT THE ROW", "Take one of the middle 3 cards.\nPass clockwise.", "#eeeeee", "#1c1c22")]
    ys = [13.2, 24.0, 32.6, 41.2, 49.8]
    for n, ((title, desc, badge, col), y) in enumerate(zip(steps, ys), 1):
        L.append(_shape(f"Step {n} badge", 4.5, y, 4.8, 4.8, fill=badge, radius=1.2, stroke_w=0))
        L.append(_text(f"Step {n} number", 4.5, y, 4.8, 4.8, str(n), 7.5, "#1c1c22", True, "center", "middle"))
        L.append(_text(f"Step {n} title", 11.0, y, 47.5, 4.8, title, 7.0, col, True, "left", "middle", fit=True))
        if n < 5:
            L.append(_text(f"Step {n} text", 11.0, y + 4.8, 47.5, 3.4, desc, 6.0, "#333333", fit=True))
        if n == 1:
            L.append(_shape("Divider", 4.5, 22.6, 54.0, 0.25, "rect", fill="#dcdcdc", stroke_w=0))
    cy = 55.6
    for i in range(5):
        mid = 1 <= i <= 3
        x = 20.1 + i * 4.8
        L.append(_shape(f"Mini card {i + 1}", x, cy, 3.6, 5.0, fill="#f3d5d0" if mid else "#eeeeee", stroke=ACCENT if mid else "#bbbbbb", radius=0.8, stroke_w=0.2))
        if mid:
            L.append(_text(f"Mini card {i + 1} check", x, cy, 3.6, 5.0, "✓", 5.0, ACCENT, False, "center", "middle", font="Segoe UI Symbol"))
    L.append(_text("Step 5 text", 11.0, 61.2, 47.5, 5.8, steps[4][1], 6.0, "#333333", fit=True))
    L.append(_shape("Note box", 4.5, 68.4, 54.0, 13.8, fill="#f5e6e3", radius=1.2, stroke_w=0))
    L.append(_text("Note title", 6.0, 69.5, 51.0, 3.2, "ONE SPECIAL CARD PER TURN", 6.5, ACCENT, True, fit=True))
    L.append(_text("Note text", 6.0, 73.0, 51.0, 8.2, "Opening counts as the starter's first split. After 3 splits each, the starter performs steps 1–2 only, then score.", 6.0, "#1c1c22", fit=True))
    d = Design(name="Turn order reference", width=63.0, height=88.0, radius=3.0, background="#ffffff", kind="card", layers=L,
               notes="Edit the wording in each text layer; the step colours are the badge and title layers.")
    return Template(id="builtin:turn_order", name="Turn order reference (built in)", kind="card", design=d)


def final_scoring_reference() -> Template:
    """Collection-points tiles, four coloured scoring boxes and a winner banner (63 x 88 mm); also fits a card back."""
    L = [_shape("Frame", 2.0, 2.0, 59.0, 84.0, stroke=ACCENT, radius=2.0, stroke_w=0.5),
         _shape("Header band", 4.0, 4.0, 55.0, 7.0, fill=ACCENT, radius=1.8, stroke_w=0),
         _text("Header title", 4.0, 4.0, 55.0, 7.0, "FINAL SCORING", 10.5, "#ffffff", True, "center", "middle"),
         _text("Collection heading", 4.5, 12.0, 54.0, 3.4, "COLLECTION POINTS · EACH COLOR", 6.5, "#1c1c22", True, "left", "middle", fit=True)]
    tiles = [("0 cards", "0", "PTS", "#f0f0f0", "#1c1c22", "#666666"), ("1 card", "1", "PTS", "#f0f0f0", "#1c1c22", "#666666"),
             ("2 cards", "3", "PTS", "#f0f0f0", "#1c1c22", "#666666"), ("3 cards", "6", "PTS", "#e3eddf", "#2f6b3f", "#4d7a58"),
             ("4+ cards", "0", "BUSTED", "#f5dcdc", "#b0302f", "#b0302f")]
    for i, (lab, pts, unit, fill, num, sub) in enumerate(tiles):
        x, y = 4.5 + i * 11.0, 16.2
        L.append(_shape(f"Tile {i + 1}", x, y, 10.0, 10.0, fill=fill, radius=1.0, stroke_w=0))
        L.append(_text(f"Tile {i + 1} label", x, y + 0.6, 10.0, 2.4, lab, 5.0, "#444444", False, "center", "middle", fit=True))
        L.append(_text(f"Tile {i + 1} points", x, y + 2.9, 10.0, 4.2, pts, 10.0, num, True, "center", "middle"))
        L.append(_text(f"Tile {i + 1} unit", x, y + 7.2, 10.0, 2.4, unit, 4.8, sub, False, "center", "middle", fit=True))
    L.append(_shape("Divider", 4.5, 27.4, 54.0, 0.25, "rect", fill="#dcdcdc", stroke_w=0))
    L.append(_text("Special heading", 4.5, 28.6, 54.0, 3.4, "SPECIAL CARD POINTS", 6.5, "#1c1c22", True, "left", "middle", fit=True))
    boxes = [("1. Rule Breakers", "Highest applicable score per color.\nResolve Second Chance last.", "#ece6f4", "#6b3f8f", 9.2),
             ("2. Objectives & Bonds", "Add the highest applicable reward from each completed card.", "#f5e3ea", "#a8456b", 9.2),
             ("3. Fallback Points", "+1 per unused Reaction, Ability or Gamble.\n+1 per unmet end-of-game card.", "#eeeeee", "#1c1c22", 9.2),
             ("4. Gamble Results", "Add all earned bonuses and penalties.", "#e3ede6", "#2f6b3f", 6.6)]
    y = 32.6
    for n, (title, text, fill, col, h) in enumerate(boxes, 1):
        L.append(_shape(f"Box {n}", 4.5, y, 54.0, h, fill=fill, radius=1.0, stroke_w=0))
        L.append(_text(f"Box {n} title", 6.0, y + 0.6, 51.0, 2.8, title, 6.5, col, True, "left", "middle", fit=True))
        L.append(_text(f"Box {n} text", 6.0, y + 3.3, 51.0, h - 3.6, text, 5.8, "#1c1c22", fit=True))
        y += h + 0.8
    L.append(_text("Fallback note", 4.5, y + 0.1, 54.0, 4.6, "Completed, activated and discarded cards award no fallback points.", 5.2, "#555555", fit=True))
    L.append(_shape("Winner box", 4.5, 76.0, 54.0, 8.2, fill=ACCENT, radius=1.2, stroke_w=0))
    L.append(_text("Winner title", 6.0, 76.8, 51.0, 3.6, "Highest total score wins.", 7.0, "#ffffff", True, "center", "middle", fit=True))
    L.append(_text("Winner text", 6.0, 80.5, 51.0, 3.2, "Tied players share the victory.", 6.0, "#ffffff", False, "center", "middle", fit=True))
    d = Design(name="Final scoring reference", width=63.0, height=88.0, radius=3.0, background="#ffffff", kind="card", layers=L,
               notes="Edit the wording in each text layer. Use as the back of a reference card via 'Add as a back design'.")
    return Template(id="builtin:final_scoring", name="Final scoring reference (built in)", kind="card", design=d)


def all_templates() -> dict[str, Template]:
    return {t.id: t for t in (turn_order_reference(), final_scoring_reference())}
