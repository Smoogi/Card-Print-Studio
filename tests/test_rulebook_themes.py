"""Themed rulebook engine: parsing, themes, layout/pagination, output consistency, persistence."""
import json
import os

import pytest
from PySide6.QtGui import QImage

from cps import rbparse as P
from cps import rbtheme as T
from cps import rulebook as R
from cps.model import Rulebook
from cps.project import Project
from cps.samples import RULEBOOK_DEMO_MD, add_rulebook_demo, build_sample_project


@pytest.fixture(scope="module")
def proj(qapp, tmp_path_factory):
    return build_sample_project(str(tmp_path_factory.mktemp("rbsample")))


def book(md, theme="classic", **kw):
    return Rulebook(name="T", markdown=md, theme=theme, page_size="A5", **kw)


def pages(proj, md, theme="classic", **kw):
    return R.build_pages(proj, book(md, theme, **kw))


# ------------------------------------------------------------------ compatibility
def test_default_theme_is_legacy_and_old_projects_load(tmp_path, qapp):
    rb = Rulebook()
    assert rb.theme == "legacy" and rb.theme_overrides == {} and rb.footer == "" and rb.bleed == 0.0
    p = Project(); p.data.rulebooks.append(Rulebook(name="old", markdown=R.STARTER))
    f = tmp_path / "a.cpsproj"; p.save(str(f))
    import zipfile
    with zipfile.ZipFile(f) as z:
        name = [n for n in z.namelist() if n.endswith(".json") and "project" in n][0]
        d = json.loads(z.read(name))
    for k in ("theme", "theme_overrides", "footer", "bleed"): d["rulebooks"][0].pop(k, None)     # what an old file contains
    d.pop("themes", None)
    from cps.model import ProjectData, from_dict
    pd = from_dict(ProjectData, d)
    assert pd.rulebooks[0].theme == "legacy" and pd.themes == {}


def test_legacy_theme_uses_old_engine_and_markdown_unchanged(proj):
    md = R.STARTER + "\n![](card:Guard|30)\n"
    rb = Rulebook(name="x", markdown=md); before = rb.markdown
    pg = R.build_pages(proj, rb)
    assert pg.engine is None and pg.count >= 2 and rb.markdown == before


def test_existing_markdown_features_work_in_new_engine(proj):
    pg = pages(proj, R.STARTER + "\n![](card:Guard|30)\n![](cardback:Guard|20)\n")
    assert pg.engine is not None and pg.count == 2 and not pg.warnings          # \pagebreak still splits pages


# ------------------------------------------------------------------ parser
def test_parse_callouts_and_nesting():
    w = []
    b = P.parse(":::example Title here\nText\n\n::::columns 40:60\n:::column\nA\n:::\n:::column\n:::tip\ninner\n:::\n:::\n::::\n:::\n", w)
    assert not w and len(b) == 1 and b[0].t == "callout" and b[0].title == "Title here" and b[0].opts["kind"] == "example"
    cols = [k for k in b[0].kids if k.t == "columns"][0]
    assert cols.aligns == [40.0, 60.0] and len(cols.cols) == 2 and any(k.t == "callout" for k in cols.cols[1].kids)


def test_parse_options_and_leaf_directives():
    b = P.parse('::table{widths="10 20" head_bg=#112233}\n| a | b |\n|---|---|\n| 1 | 2 |\n::separator{style=ornament}\n::page{bg=#eeeeee chrome=off}\n')
    assert b[0].t == "table" and b[0].opts["widths"] == "10 20" and b[0].opts["head_bg"] == "#112233"
    assert b[1].t == "separator" and b[1].opts["style"] == "ornament" and b[2].t == "page" and b[2].opts["chrome"] == "off"


def _walk(bs):
    for x in bs:
        yield x
        yield from _walk(x.kids)
        for c in x.cols: yield from _walk(c.kids)


def test_malformed_directives_never_drop_content():
    cases = [(":::tip\nunclosed text\n", "unclosed text", "not closed"), (":::mystery\nkeep me\n:::\n", "keep me", "unknown block"),
             ("before\n:::\nstray close\n", "stray close", "stray"), ("::::columns 30:70\n:::column\nonly one\n:::\n::::\n", "only one", "widths"),
             ("::::columns\nloose text\n::::\n", "loose text", "outside"), ("::nonsense{a=1}\nafter\n", "after", "unknown directive")]
    for md, text, warn in cases:
        w = []; b = P.parse(md, w)
        assert text in " ".join(x.text for x in _walk(b)), md
        assert any(warn in x for x in w), (md, w)


def test_directives_inside_code_fence_are_text():
    b = P.parse("```\n:::tip\nx\n:::\n```\n")
    assert len(b) == 1 and b[0].t == "code" and ":::tip" in b[0].text


def test_image_reference_parsing():
    i = P.parse_image("alt", 'card:Liz|35|border "A caption"', "{shadow}")
    assert i["kind"] == "card" and i["ref"] == "Liz" and i["width"] == 35 and i["caption"] == "A caption" and i["flags"]["shadow"] and i["flags"]["border"]
    assert P.parse_image("", "https://x/y.png", None) is None and P.parse_image("", "file:///c:/secret.png", None) is None


# ------------------------------------------------------------------ rendering
def test_callouts_columns_figures_tables_render_without_warnings(proj):
    md = RULEBOOK_DEMO_MD
    pg = pages(proj, md)
    assert pg.count == 8 and not pg.warnings
    for k in range(pg.count):
        img = R.render_page_image(pg, k, 40); assert not img.isNull()


def test_missing_images_and_cards_warn_and_continue(proj):
    pg = pages(proj, "text\n\n![](card:Nobody|30)\n\n![](asset:0123456789abcdef)\n\n![x](https://example.com/a.png)\n\n:::figure\n![](card:Nobody) ![](card:Guard)\n:::\n")
    w = " ".join(pg.warnings)
    assert "card:Nobody" in w and "asset:0123456789abcdef" in w and "not allowed" in w and pg.count >= 1


def test_theme_switch_changes_pixels_not_markdown(proj):
    rb = book(RULEBOOK_DEMO_MD); md = rb.markdown; imgs = {}
    for t in ("classic", "modern", "minimal", "print"):
        rb.theme = t; pg = R.build_pages(proj, rb); imgs[t] = R.render_page_image(pg, 1, 40); assert pg.count in (8, 9)
    assert rb.markdown == md and len({bytes(i.constBits()) for i in imgs.values()}) == 4


def test_table_styling_and_repeating_header(proj):
    rows = "\n".join(f"| Row {i} | {i} |" for i in range(80))
    md = f"::table{{widths=\"3 1\" head_bg=#112233 alt_bg=#ddeeff}}\n| Name | Value |\n|:--|--:|\n{rows}\n"
    rb = book(md); pg = R.build_pages(proj, rb); assert pg.count >= 3
    eng = pg.engine; t0 = eng.pages[0].placed[0][0]; t1 = eng.pages[1].placed[0][0]
    assert t0.t["head_bg"] == "#112233" and t0.t["alt_bg"] == "#ddeeff"
    assert t1._cur[0][2] and t1._cur[0][0][0].doc.toPlainText() == "Name"          # header repeated on the next page
    total = sum(len(p.placed[0][0]._cur) - (1 if i else 0) for i, p in enumerate(eng.pages) if p.placed)
    assert total == 81                                                              # no row lost or duplicated, none split


def test_headings_stay_with_following_content(proj):
    filler = "Filler line of text that fills the page.\n\n" * 30
    for n in range(24, 36):
        md = "\n\n".join(["Filler paragraph."] * n) + "\n\n## Heading kept with text\n\nThe paragraph after the heading continues here for a bit of length."
        eng = R.build_pages(proj, book(md)).engine
        for i, pg in enumerate(eng.pages):
            if pg.placed and pg.placed[-1][0].keep_next:
                pytest.fail(f"heading orphaned at the bottom of page {i + 1} (n={n})")


def test_small_callouts_stay_together_large_ones_split(proj):
    small = ":::note\nshort\n:::\n"
    md = "\n\n".join(["Filler paragraph."] * 33) + "\n\n" + small
    eng = R.build_pages(proj, book(md)).engine
    boxes = [(i, it) for i, pg in enumerate(eng.pages) for it, _ in pg.placed if it.__class__.__name__ == "CalloutItem"]
    assert len(boxes) == 1
    big = ":::note Long\n" + ("A long paragraph inside the box that must break across pages. " * 220) + "\n:::\n"
    eng2 = R.build_pages(proj, book(big)).engine
    parts = [it for pg in eng2.pages for it, _ in pg.placed if it.__class__.__name__ == "CalloutItem"]
    assert len(parts) >= 2 and all(p.h <= eng2.ph for p in parts)


def test_oversized_image_is_scaled_to_the_page_with_warning(proj):
    pg = pages(proj, "![](card:Guard|400)\n")
    assert pg.count == 1 and any("scaled down" in w for w in pg.warnings)
    eng = pg.engine; it = eng.pages[0].placed[0][0]
    assert it.h <= eng.ph - 2 * eng.m + 1


def test_explicit_page_breaks_and_cover(proj):
    pg = pages(proj, ":::cover\n# T\n:::\n\n# One\n\n\\pagebreak\n\n# Two\n\n\\pagebreak\n\n# Three\n")
    assert pg.count == 4 and pg.engine.pages[0].kind == "cover" and pg.engine.pages[1].first_content


def test_columns_widths_and_gap(proj):
    pg = pages(proj, "::::columns 25:75 gap=10\n:::column\nA\n:::\n:::column\nB\n:::\n::::\n")
    c = pg.engine.pages[0].placed[0][0]
    assert abs(c.cw[0] / c.cw[1] - 1 / 3) < 0.01 and abs(c.gap - 10 * 300 / 25.4) < 1


def test_text_is_not_executed_or_loaded_from_files(proj):
    md = '<script>alert(1)</script>\n\n<img src="file:///C:/Windows/win.ini">\n\n![](file:///C:/secret.png)\n'
    pg = pages(proj, md)
    assert pg.count == 1 and any("not allowed" in w for w in pg.warnings)


# ------------------------------------------------------------------ themes
def test_theme_create_duplicate_edit_persist(tmp_path, proj):
    p = Project()
    nid = T.duplicate(p, "classic", "Mine")
    assert T.theme_data(p, nid)["name"] == "Mine" and not T.is_builtin(nid)
    p.data.themes[nid]["styles"]["h1"]["color"] = "#123456"
    rb = Rulebook(theme=nid); rb.theme_overrides = {"callouts": {"tip": {"bg": "#abcdef"}}}
    p.data.rulebooks.append(rb); f = tmp_path / "t.cpsproj"; p.save(str(f))
    q = Project.open(str(f)); r = q.data.rulebooks[0]
    th = T.resolved(r, q)
    assert th["styles"]["h1"]["color"] == "#123456" and th["callouts"]["tip"]["bg"] == "#abcdef" and th["styles"]["body"]["size"] == 1.0
    assert T.resolved(Rulebook(theme="classic"), q)["styles"]["h1"]["color"] != "#123456"        # the built-in is untouched


def test_four_builtin_themes_and_legacy_listed():
    ids = [t for t, _ in T.theme_choices(Project())]
    assert ids[:5] == ["legacy", "classic", "modern", "minimal", "print"]
    assert [T.builtin_name(i) for i in ids[1:5]] == ["Classic", "Modern", "Japanese Minimalist", "Print Friendly"]


def test_sanitize_drops_unknown_and_bad_values():
    d = T.sanitize({"evil": "x", "styles": {"h1": {"color": "red; background:url(x)", "size": "3", "weight": "huge", "font": "Arial", "bogus": 1}},
                    "page": {"bg_image": "../../etc/passwd", "bg_opacity": "0.5"}})
    assert "evil" not in d and d["styles"]["h1"] == {"size": 3.0, "font": "Arial"} and "bg_image" not in d["page"] and d["page"]["bg_opacity"] == 0.5


def test_theme_export_import_roundtrip_with_background_image(tmp_path, proj):
    p = Project(); png = tmp_path / "bg.png"; img = QImage(16, 16, QImage.Format_RGB32); img.fill(0xff3366); img.save(str(png))
    h = p.add_asset_file(str(png)); nid = T.duplicate(p, "modern", "Shared look"); p.data.themes[nid]["page"] = {"bg_image": h, "bg_opacity": 0.4}
    f = tmp_path / "x.cpstheme"; T.export_theme(p, nid, str(f))
    assert json.loads(f.read_text())["assets"]
    q = Project(); nid2, warns = T.import_theme(q, str(f))
    d = q.data.themes[nid2]
    assert d["name"] == "Shared look" and not warns and d["page"]["bg_image"] in q.data.assets and d["page"]["bg_opacity"] == 0.4
    bad = tmp_path / "bad.cpstheme"; bad.write_text("{not json")
    with pytest.raises(ValueError): T.import_theme(q, str(bad))
    bad.write_text(json.dumps({"hello": 1}))
    with pytest.raises(ValueError): T.import_theme(q, str(bad))


def test_unused_assets_counts_rulebook_and_theme_images(proj, tmp_path):
    p = Project(); png = tmp_path / "a.png"; QImage(8, 8, QImage.Format_RGB32).save(str(png))
    h = p.add_asset_file(str(png)); assert h in p.unused_assets()
    p.data.themes["t_x"] = {"page": {"bg_image": h}}; assert h not in p.unused_assets()


# ------------------------------------------------------------------ output
def test_a5_booklet_double_sided_pdf_and_preview_consistency(proj, tmp_path):
    fitz = pytest.importorskip("pymupdf")
    rb = add_rulebook_demo(proj, "print"); rb.mode = "booklet"
    pg = R.build_pages(proj, rb); assert pg.count == 8
    sheets = R.plan_sheets(rb, pg.count); assert len(sheets) == 4 and [s.side for s in sheets] == ["F", "B", "F", "B"]
    out = tmp_path / "book.pdf"; n = R.export_pdf(pg, str(out)); assert n == 4
    doc = fitz.open(str(out)); assert len(doc) == 4
    assert abs(doc[0].rect.width / 72 * 25.4 - 296) < 1.5 and abs(doc[0].rect.height / 72 * 25.4 - 210) < 1.5
    # the PDF is rendered by the same painter code as the preview: compare a sheet raster with the preview image
    import numpy as np
    for i, sh in enumerate(sheets):                       # every printed side, including figures with shadows (translucent brushes must not leak into images)
        pm = doc[i].get_pixmap(dpi=60, colorspace=fitz.csGRAY)
        ref = R.render_sheet_image(pg, sh, 60).convertToFormat(QImage.Format_Grayscale8)
        a = np.frombuffer(pm.samples, np.uint8).reshape(pm.h, pm.w).astype(float)
        b = np.frombuffer(bytes(ref.constBits()), np.uint8).reshape(ref.height(), ref.bytesPerLine())[:, :ref.width()].astype(float)
        h, w = min(a.shape[0], b.shape[0]), min(a.shape[1], b.shape[1])
        assert np.abs(a[:h, :w] - b[:h, :w]).mean() < 4.0, f"sheet side {i}"
    rb.mode = "single"; rb.duplex_single = True; pg = R.build_pages(proj, rb)
    assert R.export_pdf(pg, str(tmp_path / "s.pdf")) == 8


def test_footer_placeholders_numbers_and_page_overrides(proj):
    rb = book(":::cover\n# C\n:::\n\n# A\n\n\\pagebreak\n\n::page{bg=#ff0000 chrome=off}\n# B\n", footer="{title} {n}/{total}")
    pg = R.build_pages(proj, rb); assert pg.count == 3
    imgs = [R.render_page_image(pg, k, 30) for k in range(3)]
    assert imgs[2].pixelColor(5, 5).red() > 200 and imgs[2].pixelColor(5, 5).green() < 80      # per-page background override


def test_theme_pagination_is_deterministic(proj):
    a = [len(p.placed) for p in R.build_pages(proj, book(RULEBOOK_DEMO_MD)).engine.pages]
    b = [len(p.placed) for p in R.build_pages(proj, book(RULEBOOK_DEMO_MD)).engine.pages]
    assert a == b


def test_project_roundtrip_keeps_rulebook_and_themes(tmp_path, proj):
    p = Project(); add_rulebook_demo(p); nid = T.duplicate(p, "minimal"); p.data.rulebooks[0].theme = nid
    p.data.rulebooks[0].theme_overrides = {"layout": {"extra_margin": 2.0}}
    f = tmp_path / "r.cpsproj"; p.save(str(f)); q = Project.open(str(f)); r = q.data.rulebooks[0]
    assert r.theme == nid and r.markdown == p.data.rulebooks[0].markdown and r.theme_overrides == {"layout": {"extra_margin": 2.0}} and nid in q.data.themes


def test_workspace_theme_editing_undo_and_toolbar(qapp, tmp_path):
    from cps.ui.main_window import MainWindow
    win = MainWindow(build_sample_project(str(tmp_path / "s"))); ws = win.rulebook
    try:
        win.project.data.rulebooks.append(Rulebook(name="UI", markdown=R.STARTER_THEMED, theme="classic", page_size="A5")); ws.refresh()
        rb = ws.rb(); n0 = ws.pages.count
        ws.style.theme["styles"]["h1"]["color"] = "#00aa00"; ws.style.changed.emit()
        assert rb.theme_overrides["styles"]["h1"]["color"] == "#00aa00" and rb.theme == "classic"
        ws.undo_style(); assert rb.theme_overrides == {}
        ws.redo_style(); assert rb.theme_overrides
        ws.scope.setCurrentIndex(1); ws.style.theme["styles"]["h1"]["color"] = "#aa0000"; ws.style.changed.emit()
        assert not T.is_builtin(rb.theme) and win.project.data.themes[rb.theme]["styles"]["h1"]["color"] == "#aa0000" and rb.theme_overrides == {}
        ws.theme_combo.setCurrentIndex(ws.theme_combo.findData("modern")); ws.theme_picked()
        assert rb.theme == "modern" and ws.pages.engine is not None
        ws.theme_combo.setCurrentIndex(ws.theme_combo.findData("legacy")); ws.theme_picked()
        assert ws.pages.engine is None and rb.markdown == R.STARTER_THEMED                 # markdown never touched by switching themes
        ws.edit.setPlainText("# Title\n"); ws.ins_callout("warning"); ws.ins_columns("40:60", 2); ws.ins_cover()
        assert ":::warning" in rb.markdown and "::::columns 40:60" in rb.markdown and rb.markdown.startswith(":::cover")
        ws.edit.setPlainText(R.STARTER_THEMED)
        ws.theme_combo.setCurrentIndex(ws.theme_combo.findData("classic")); ws.theme_picked(); assert not ws.pages.warnings
    finally:
        win.project.dirty = False; win.close()


def test_markdown_file_import(qapp, tmp_path):
    from cps.ui.main_window import MainWindow
    f8 = tmp_path / "a.md"; f8.write_bytes("\ufeff# Hello\r\n\r\nCafé :::note\r\n".encode("utf-8"))
    f1252 = tmp_path / "b.md"; f1252.write_bytes("# Caf\xe9\r\n".encode("cp1252")); binf = tmp_path / "c.md"; binf.write_bytes(b"\x00\x01\x02" * 100)
    assert R.read_markdown_file(str(f8)) == "# Hello\n\nCafé :::note\n" and R.read_markdown_file(str(f1252)) == "# Café\n"
    with pytest.raises(ValueError): R.read_markdown_file(str(binf))
    win = MainWindow(build_sample_project(str(tmp_path / "s"))); ws = win.rulebook
    try:
        win.project.data.rulebooks.append(Rulebook(name="UI", markdown="old\n", theme="classic")); ws.refresh()
        ws.import_md(str(f8), "insert"); assert ws.rb().markdown.startswith("# Hello") and "old" in ws.rb().markdown
        ws.import_md(str(f1252), "replace"); assert ws.rb().markdown == "# Café\n"
        ws.edit.undo(); assert "Hello" in ws.rb().markdown or "old" in ws.rb().markdown          # one Ctrl+Z reverts the replace
        n = len(win.project.data.rulebooks); ws.import_md(str(f8), "new")
        assert len(win.project.data.rulebooks) == n + 1 and ws.rb().name == "a" and ws.rb().theme == "classic"
    finally:
        win.project.dirty = False; win.close()


def test_sharing_exports_match_the_preview(proj, tmp_path):
    fitz = pytest.importorskip("pymupdf")
    rb = add_rulebook_demo(proj, "print"); rb.mode = "booklet"; pg = R.build_pages(proj, rb)
    pdf = tmp_path / "share.pdf"; assert R.export_reading_pdf(pg, str(pdf)) == 8          # reading order, never imposed, whatever the print mode
    d = fitz.open(str(pdf)); assert len(d) == 8 and abs(d[0].rect.width / 72 * 25.4 - 148) < 1 and abs(d[0].rect.height / 72 * 25.4 - 210) < 1
    import numpy as np
    pm = d[2].get_pixmap(dpi=60, colorspace=fitz.csGRAY); ref = R.render_page_image(pg, 2, 60).convertToFormat(QImage.Format_Grayscale8)
    a = np.frombuffer(pm.samples, np.uint8).reshape(pm.h, pm.w).astype(float)
    b = np.frombuffer(bytes(ref.constBits()), np.uint8).reshape(ref.height(), ref.bytesPerLine())[:, :ref.width()].astype(float)
    assert np.abs(a[:min(a.shape[0], b.shape[0]), :min(a.shape[1], b.shape[1])] - b[:min(a.shape[0], b.shape[0]), :min(a.shape[1], b.shape[1])]).mean() < 4.0
    files = R.export_page_pngs(pg, str(tmp_path / "pngs"), 72); assert len(files) == 8 and os.path.basename(files[0]) == "page_01.png"
    ov = tmp_path / "ov.png"; R.export_overview_png(pg, str(ov), 40); im = QImage(str(ov)); assert im.width() > 4 * 40 * 148 / 25.4 and im.height() > 2 * 40 * 210 / 25.4
    with pytest.raises(R.Cancelled): R.export_reading_pdf(pg, str(tmp_path / "c.pdf"), cancel=lambda: True)
    assert not (tmp_path / "c.pdf.part").exists() and not (tmp_path / "c.pdf").exists()


def test_figure_fit_to_width_keeps_one_row_with_separators(proj):
    cards = " ".join(f"![](card:{n}|30)" for n in ("Spy", "Guard", "Priest", "Baron")) + " | " + " ".join(f"![](card:{n}|30)" for n in ("Handmaid", "Prince", "King"))
    def fig(opts):
        eng = R.build_pages(proj, book(f":::figure{{{opts}}} Seven cards\n{cards}\n:::\n")).engine
        return eng, eng.pages[0].placed[0][0]
    eng, wrap = fig("align=left")
    assert len(wrap.lines) > 1                                               # default: wraps card by card
    eng, fit = fig("fit")
    avail = eng.pw - 2 * eng.m
    assert len(fit.lines) == 1 and fit.line_width(fit.lines[0]) <= avail + 1 and fit.line_width(fit.lines[0]) > avail * 0.9
    imgs = [e[1] for e in fit.lines[0] if e[0] == "img"]; seps = [e for e in fit.lines[0] if e[0] == "sep"]
    assert len(imgs) == 7 and len(seps) == 1 and seps[0][1] == "|"           # every card and the group separator kept
    assert len({e.w for e in imgs}) == 1 and imgs[0].w < 30 * 300 / 25.4     # all cards scaled by the same factor
    assert abs(imgs[0].h / imgs[0].w - 88.9 / 63.5) < 0.05                   # proportions preserved
    # a row that already fits is not enlarged or changed
    e2 = R.build_pages(proj, book(":::figure{fit width=20}\n![](card:Spy) ![](card:Guard)\n:::\n")).engine; f2 = e2.pages[0].placed[0][0]
    assert abs(f2.lines[0][0][1].w - 20 * 300 / 25.4) < 1
    # with arrows between pictures and the theme-wide default
    rb = book(f"![](card:Spy|40) -> ![](card:Guard|40) -> ![](card:Priest|40) -> ![](card:Baron|40)\n"); rb.theme_overrides = {"image": {"fit_row": True}}
    f3 = R.build_pages(proj, rb).engine.pages[0].placed[0][0]
    assert len(f3.lines) == 1 and sum(1 for e in f3.lines[0] if e[0] == "sep") == 3
    f4 = R.build_pages(proj, book(f":::figure{{fit=off}}\n{cards}\n:::\n")).engine.pages[0].placed[0][0]; assert len(f4.lines) > 1
