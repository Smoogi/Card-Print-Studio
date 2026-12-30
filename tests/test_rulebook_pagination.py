"""Pagination and layout regressions found with a real 90 x 130 mm rulebook (tests/fixtures/rulebook_compact.md)."""
import os
import re

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPalette

from cps import rblayout as L
from cps import rulebook as R
from cps.model import Card, Deck, Rulebook
from cps.samples import build_sample_project

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "rulebook_compact.md")
SIZES = {"90x130": ("Custom", 90.0, 130.0, 6.0), "A6": ("A6", 105.0, 148.0, 8.0), "A5": ("A5", 148.0, 210.0, 12.0)}


@pytest.fixture(scope="module")
def proj(qapp, tmp_path_factory):
    p = build_sample_project(str(tmp_path_factory.mktemp("s")))
    md = open(FIXTURE, encoding="utf-8").read()
    names = sorted(set(re.findall(r"\(card:([^)|\"]+)", md)) | {"Guard", "King", "Spy"})           # stand-ins with the fixture's card names
    have = {c.name for d in p.data.decks for c in d.cards}; front = p.data.decks[0].cards[0].front
    p.data.decks.append(Deck(name="Fixture", cards=[Card(name=n, front=front) for n in names if n not in have]))
    return p


def book(md, theme="print", size="90x130", mode="booklet", **kw):
    ps, w, h, m = SIZES[size]
    return Rulebook(name="T", markdown=md, theme=theme, page_size=ps, page_w=w, page_h=h, margin=m, mode=mode, **kw)


def engine(proj, md, **kw): return R.build_pages(proj, book(md, **kw)).engine


def text_of(it): return it.doc.toPlainText() if isinstance(it, L.TextItem) else ""


def orphans(eng):
    """(page, heading) for every page that ends with a heading while more content follows."""
    return [(k + 1, pg.placed[-1][0].label) for k, pg in enumerate(eng.pages[:-1]) if pg.placed and pg.placed[-1][0].keep_next]


def page_of(eng, needle):
    for k, pg in enumerate(eng.pages):
        for it, _ in pg.placed:
            if needle in text_of(it) or needle in (it.label or ""): return k
    raise AssertionError(needle)


def filler(n): return "\n\n".join(f"Filler paragraph number {i} with a few words." for i in range(n))


@pytest.mark.parametrize("n", range(1, 16))
def test_heading_never_left_behind_by_short_paragraph(proj, n):
    md = filler(n) + "\n\n## Target heading\n\nThree short lines of text that the renderer refuses to split, so the heading has to move with them to the next page.\n"
    eng = engine(proj, md)
    assert not orphans(eng)
    assert page_of(eng, "Target heading") == page_of(eng, "refuses to split")


@pytest.mark.parametrize("follow", ["| a | b |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n| 5 | 6 |", "- one\n- two\n- three\n- four\n- five",
                                    ":::note\nBoxed text that is a couple of lines long for the test.\n:::", ":::figure{fit} Cap\n![](card:Guard|30) ![](card:King|30)\n:::",
                                    "::::columns\n:::column\nleft text\n:::\n:::column\nright text\n:::\n::::", "---\n\nAfter the separator comes text that is long enough to take two or three lines."])
def test_heading_chain_stays_with_following_block(proj, follow):
    for n in range(2, 14):
        eng = engine(proj, filler(n) + f"\n\n# Chapter\n\n## Section\n\n{follow}\n")
        assert not orphans(eng), (n, follow)
        a, b = page_of(eng, "Chapter"), page_of(eng, "Section")
        assert a == b, (n, follow)


def test_intro_line_stays_with_heading_and_table(proj):
    for n in range(2, 14):
        eng = engine(proj, filler(n) + "\n\n# Scoring\n\n## Points\n\nScore each color.\n\n| c | 1 | 2 |\n|---|---|---|\n| p | 1 | 3 |\n")
        k = page_of(eng, "Points")
        assert any(isinstance(it, L.TableItem) for it, _ in eng.pages[k].placed), n


def test_explicit_break_wins_and_warns(proj):
    eng = engine(proj, "# Alone\n\n\\pagebreak\n\nText after.\n")
    assert eng.count == 2 and any("separates heading 'Alone'" in w for w in eng.ctx.warnings)


def test_breaks_after_cover_or_full_page_add_no_blank_page(proj):
    eng = engine(proj, ":::cover\n# T\n:::\n\n\\pagebreak\n\nText.\n")
    assert eng.count == 2
    assert engine(proj, "a\n\n\\pagebreak\n\n\\pagebreak\n\nb\n").count == 3          # two deliberate breaks still make a blank page


def test_keep_block(proj):
    body = ":::keep\n## Example\n\nAn explanation of the following figure.\n\n:::figure{fit} Arrangement\n![](card:Guard|22) ![](card:King|22)\n:::\n:::\n"
    for n in range(1, 14):
        eng = engine(proj, filler(n) + "\n\n" + body)
        pages = [pg for pg in eng.pages if any(isinstance(it, L.KeepItem) for it, _ in pg.placed)]
        assert len(pages) == 1 and not any("keep" in w for w in eng.ctx.warnings)
    eng = engine(proj, ":::keep\n" + filler(40) + "\n:::\n")
    assert eng.count > 1 and any("taller than one page and was split" in w for w in eng.ctx.warnings)


def test_section_breaks(proj):
    md = "# One\n\ntext\n\n# Two\n\n## Sub\n\ntext\n\n# Three {nobreak}\n\ntext\n\n## Four {pagebreak}\n\ntext\n"
    assert engine(proj, "# One\n\ntext\n\n# Two\n\ntext\n").count == 1                 # default: automatic flow
    eng = engine(proj, md, break_h1=True)
    assert [page_of(eng, x) for x in ("One", "Two", "Sub", "Three", "Four")] == [0, 1, 1, 1, 2]
    assert "{" not in "".join(text_of(it) for pg in eng.pages for it, _ in pg.placed)
    eng = engine(proj, "# One\n\n## Two\n\ntext\n", break_h1=True, break_h2=True)
    assert eng.count == 1                                                              # a break never splits two consecutive headings


def test_arrow_rows_are_measured_like_they_are_painted(proj):
    eng = engine(proj, ":::figure{fit gap=4}\n![](card:Guard|30) -> ![](card:King|30) -> ![](card:Spy|30)\n:::\n", size="A5")
    fig = eng.pages[0].placed[0][0]
    imgs = [e for e in fig.lines[0] if e[0] == "img"]; syms = [e for e in fig.lines[0] if e[0] == "sep"]
    assert abs(fig.line_width(fig.lines[0]) - (sum(e[1].w for e in imgs) + sum(2 * e[2] + e[3] for e in syms))) < 0.5
    assert fig.line_width(fig.lines[0]) <= fig.w + 0.5


def test_figure_extras_and_minimum_size_warning(proj):
    md = (":::figure{fit steps groups=\"Left group;Right group\"} Cap\n![](card:Guard|30){highlight} ![](card:King|30 \"the king\") | ![](card:Spy|30)\n:::\n")
    eng = engine(proj, md)
    fig = eng.pages[0].placed[0][0]
    ents = [e[1] for e in fig.lines[0] if e[0] == "img"]
    assert [e.label for e in ents] == ["1", "2", "3"] and ents[0].highlight and not ents[1].highlight and ents[1].cap
    assert len(fig.group_caps[0]) == 2 and fig.group_h[0] > 0
    R.render_page_image(R.build_pages(proj, book(md)), 0, 60)
    row = " ".join(["![](card:Guard|30)"] * 9)
    eng = engine(proj, f":::figure{{fit}} Many\n{row}\n:::\n")
    assert any("shrinks its pictures" in w and w.startswith("page 1") for w in eng.ctx.warnings) and eng.pages[0].notes
    assert not engine(proj, f":::figure{{fit min=0}} Many\n{row}\n:::\n").ctx.warnings


def test_caption_spacing_is_not_counted_twice(proj):
    fig = engine(proj, ":::figure Cap\n![](card:Guard|30)\n:::\n").pages[0].placed[0][0]
    assert abs(fig.h - (fig.line_h[0] + fig.cap_gap + fig.cap_item.h)) < 0.5


def test_list_markers_ignore_the_application_palette(qapp, proj):
    pg = R.build_pages(proj, book("1. first\n2. second\n"))
    light = R.render_page_image(pg, 0, 100)
    old = qapp.palette(); pal = QPalette(old); pal.setColor(QPalette.Text, QColor("#eeeeee")); qapp.setPalette(pal)
    try: dark = R.render_page_image(R.build_pages(proj, book("1. first\n2. second\n")), 0, 100)
    finally: qapp.setPalette(old)
    assert light == dark


def test_back_cover_and_booklet_info(proj):
    md = ":::backcover\n## Quick reference\n\nSummary.\n:::\n\n" + "\n\n\\pagebreak\n\n".join(f"page {i}" for i in range(1, 6)) + "\n"
    eng = engine(proj, md)                                                             # written first, printed last
    assert eng.count == 8 and eng.pages[-1].kind == "back" and [p.kind for p in eng.pages[5:7]] == ["blank", "blank"]
    assert eng.booklet_info() == {"content": 6, "pages": 8, "sheets": 2, "blanks": [6, 7]}
    sheets = R.plan_sheets(book(md), eng.count); assert sheets[0].slots[0][0] == 7          # outside of sheet 1: back cover left, front page right
    single = engine(proj, md, mode="single")
    assert single.count == 6 and single.pages[-1].kind == "back"
    seventeen = engine(proj, "\n\n\\pagebreak\n\n".join(["x"] * 17))
    assert seventeen.booklet_info() == {"content": 17, "pages": 20, "sheets": 5, "blanks": [18, 19, 20]}


@pytest.mark.parametrize("theme", ["print", "classic", "minimal"])
@pytest.mark.parametrize("size", ["90x130", "A6", "A5"])
def test_compact_rulebook_fixture(proj, theme, size, tmp_path):
    fitz = pytest.importorskip("pymupdf")
    md = open(FIXTURE, encoding="utf-8").read()
    pages = R.build_pages(proj, book(md, theme, size)); eng = pages.engine
    assert not orphans(eng), orphans(eng)
    assert not any("not found" in w for w in eng.ctx.warnings)
    ch = eng.ph - 2 * eng.m
    for k, pg in enumerate(eng.pages):
        assert pg.placed or pg.kind == "blank", f"empty page {k + 1}"
        if pg.kind == "cover": continue
        for it, y in pg.placed: assert y + it.h <= ch + 1.5, (k + 1, type(it).__name__)
        tops = [y for _, y in pg.placed]; ends = [y + it.h for it, y in pg.placed]
        assert all(t >= e - 1.5 for t, e in zip(tops[1:], ends[:-1])), f"overlap on page {k + 1}"
    for k, pg in enumerate(eng.pages):                                                 # a table directly follows its heading / introduction
        for i, (it, _) in enumerate(pg.placed):
            if isinstance(it, L.TableItem) and it.first: assert i > 0 or k == 0 or not eng.pages[k - 1].placed[-1][0].keep_next
    out = tmp_path / "f.pdf"; R.export_reading_pdf(pages, str(out))
    doc = fitz.open(str(out)); assert len(doc) == pages.count
    import numpy as np
    for k in range(pages.count):                                                       # exported PDF matches the preview, page by page
        pm = doc[k].get_pixmap(dpi=50, colorspace=fitz.csGRAY)
        ref = R.render_page_image(pages, k, 50).convertToFormat(QImage.Format_Grayscale8)
        x = np.frombuffer(pm.samples, np.uint8).reshape(pm.h, pm.w).astype(float)
        yv = np.frombuffer(bytes(ref.constBits()), np.uint8).reshape(ref.height(), ref.bytesPerLine())[:, :ref.width()].astype(float)
        hh, ww = min(x.shape[0], yv.shape[0]) // 8 * 8, min(x.shape[1], yv.shape[1]) // 8 * 8
        blocks = lambda z: z[:hh, :ww].reshape(hh // 8, 8, ww // 8, 8).mean((1, 3))     # tolerant of the renderers' 1 px rounding
        assert np.abs(blocks(x) - blocks(yv)).mean() < 5.0, f"page {k + 1}"


def test_workspace_thumbnails_info_and_source_navigation(qapp, tmp_path):
    from cps.ui.main_window import MainWindow
    win = MainWindow(build_sample_project(str(tmp_path / "w"))); ws = win.rulebook
    try:
        md = "# A\n\ntext\n\n\\pagebreak\n\n# B\n\nmore\n"
        win.project.data.rulebooks.append(Rulebook(name="UI", markdown=md, theme="classic", page_size="A6", mode="booklet")); ws.refresh()
        assert "2 content pages → 4 booklet pages → 1 folded" in ws.booklet_lbl.text() and "3, 4" in ws.booklet_lbl.text()
        ws.view.setCurrentIndex(2); ws.show_preview()
        assert ws.thumbs.count() == 2 and "your page break" in ws.thumbs.item(1).text()
        ws.open_thumb(ws.thumbs.item(1))
        assert ws.view.currentIndex() == 0 and ws.idx.value() == 2 and ws.edit.textCursor().block().text() == "# B"
        ws.bh1.setChecked(True); assert ws.rb().break_h1
        ws.edit.setPlainText("text"); ws.ins_backcover(); assert ":::backcover" in ws.rb().markdown
    finally:
        win.project.dirty = False; win.close()


def test_page_frame_stays_outside_the_text_on_small_margins(proj):
    eng = engine(proj, "text", theme="classic")                      # 6 mm margin, frame inset 5 mm by default
    b = eng.ctx.th["page"]["border"]
    assert eng._inset(b) + b["width"] + 1.4 < 6.0 - 1.0
    assert engine(proj, "text", theme="classic", size="A5")._inset(b) == b["inset"]        # normal margins are unchanged


def test_long_heading_word_is_not_broken(proj):
    eng = engine(proj, ":::cover\n# Extraordinarily\n:::\n", theme="minimal")
    title = eng.pages[0].placed[0][0].kids[0]
    assert len(title.lines()) == 1
