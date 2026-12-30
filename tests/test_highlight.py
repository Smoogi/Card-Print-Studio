from cps.render import HIGHLIGHT_COLOURS, highlight_spans


def test_numbers_names_and_colour_phrases():
    t = "Have Rin or at least 2 green cards. Rinse."
    found = {(t[a:a + n], c) for a, n, c in highlight_spans(t, ["Rin"])}
    assert ("Rin", None) in found and ("2 green cards", HIGHLIGHT_COLOURS["green"]) in found
    assert sum(1 for s, _ in found if s == "Rin") == 1          # not inside "Rinse"


def test_school_names_tint_like_their_colour():
    t = "Exactly 4 Crimson Students. At least 1 Twilight Student."
    found = {(t[a:a + n], c) for a, n, c in highlight_spans(t)}
    assert ("4 Crimson Students", HIGHLIGHT_COLOURS["red"]) in found
    assert ("1 Twilight Student", HIGHLIGHT_COLOURS["purple"]) in found


def test_school_names_get_room_for_their_symbol(qapp_fonts=None):
    from cps.ui.app import _qapp
    from cps.render import layout_rich
    from PySide6.QtGui import QFont
    _qapp(True)
    blocks, _ = layout_rich("Exactly 4 Azure Students.", QFont("Lato", 20), 4000.0, 1.0)
    assert "\u00a0" * 5 + "Azure" in blocks[0][0].text()
