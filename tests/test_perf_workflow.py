"""Performance, scale and end-to-end workflow tests."""
import os
import threading
import time

import numpy as np
import psutil
import pymupdf
import pytest
from PIL import Image

from cps import deck as D, history, job
from cps.model import PrintSettings
from cps.printexport import Cancelled, export_pdf
from cps.layout import layout_sheets
from cps.project import Project
from cps.profiles import starter_plotters
from .helpers import make_deck

CAMEO = starter_plotters()["t_cameo5alpha"]


def rss(): return psutil.Process().memory_info().rss / 1048576


def test_500_cards_layout_and_export_time(proj, tmp_path):
    deck = make_deck(proj, 500, 1)
    s = PrintSettings(); s.cut_mode = "silhouette"; s.duplex = "auto"
    t = time.time(); ins = D.expand_instances(proj, deck); r = layout_sheets(ins, s, CAMEO); t_layout = time.time() - t
    assert len(ins) == 500 and len(r.sheets) == 63 and t_layout < 3
    out = str(tmp_path / "big.pdf"); t = time.time()
    m0 = rss(); export_pdf(proj, deck, r, s, out, "duplex"); dt = time.time() - t
    assert pymupdf.open(out).page_count == 126
    print(f"500 cards: layout {t_layout:.2f}s, duplex PDF 126 pages {dt:.1f}s, rss +{rss() - m0:.0f} MB")
    assert dt < 120 and rss() - m0 < 1500


def test_large_images_are_pyramided_and_bounded(proj, tmp_path):
    # 40 distinct 24-megapixel-ish images must not exhaust memory (cache has a byte budget)
    from cps.render import ImageCache
    from cps.deck import make_image_design
    rng = np.random.default_rng(1)
    base = (rng.random((300, 200, 3)) * 255).astype(np.uint8)
    designs = []
    for i in range(12):
        arr = np.kron(base, np.ones((16, 16, 1), dtype=np.uint8))   # 4800 x 3200
        arr = (arr.astype(int) + i * 3).clip(0, 255).astype(np.uint8)
        p = tmp_path / f"a{i}.png"; Image.fromarray(arr).save(p, compress_level=1)
        designs.append(make_image_design(proj, str(p), 63.5, 88.9, 3.0))
    from cps.model import Card
    deck = proj.deck()
    for d in designs: deck.cards.append(Card(name=d.name, front=d.id))
    s = PrintSettings(); s.cut_mode = "none"; s.duplex = "none"
    r = layout_sheets(D.expand_instances(proj, deck), s)
    m0 = rss(); out = str(tmp_path / "hi.pdf"); export_pdf(proj, deck, r, s, out, "fronts")
    assert pymupdf.open(out).page_count == len(r.sheets)
    assert rss() - m0 < 1800


def test_repeated_load_save_no_leak(proj, tmp_path):
    make_deck(proj, 40, 1)
    p = str(tmp_path / "x.cpsproj"); proj.save(p)
    m0 = None
    for i in range(12):
        q = Project.open(p); q.save(str(tmp_path / "y.cpsproj")); q.close()
        if i == 2: m0 = rss()
    assert rss() - m0 < 150


def test_export_cancellation_is_prompt(proj, tmp_path):
    deck = make_deck(proj, 200, 1)
    s = PrintSettings(); s.cut_mode = "none"
    r = layout_sheets(D.expand_instances(proj, deck), s)
    flag = threading.Event(); out = str(tmp_path / "c.pdf")
    t = time.time()
    with pytest.raises(Cancelled):
        export_pdf(proj, deck, r, s, out, "fronts", progress=lambda i, n, m: flag.set() if i >= 2 else None, cancel=flag.is_set)
    assert time.time() - t < 10 and not os.path.exists(out)


def test_full_workflow(proj, tmp_path):
    """create -> import images -> quantities -> backs -> A4 layout -> duplex PDF -> cut files -> save/reopen -> selective reprint."""
    imgs = []
    for i in range(6):
        a = np.zeros((880, 635, 3), np.uint8); a[:, :] = (30 * i + 20, 200 - 20 * i, 90); a[40:140, 40:240] = 255
        p = tmp_path / f"c{i}.png"; Image.fromarray(a).save(p); imgs.append(str(p))
    deck = proj.deck()
    cards = D.import_images(proj, deck, imgs, size="Poker", quantity=2)
    assert len(cards) == 6
    back = tmp_path / "back.png"; Image.fromarray(np.full((880, 635, 3), (20, 20, 120), np.uint8)).save(back)
    d = D.make_image_design(proj, str(back), 63.5, 88.9, 3.0); deck.global_back = d.id
    s = proj.settings; s.cut_mode = "silhouette"; s.duplex = "manual"
    folder = tmp_path / "job"
    man = job.export_job(proj, deck, str(folder), s, job.JobOptions())
    files = {p.name for p in folder.rglob("*") if p.is_file()}
    assert any(f.endswith(".pdf") for f in files) and any(f.endswith(".svg") for f in files) and any(f.endswith(".dxf") for f in files)
    assert man is not None and len(proj.data.print_history) == 1
    # save and reopen keeps everything including history
    path = str(tmp_path / "w.cpsproj"); proj.save(path); q = Project.open(path)
    assert len(q.data.print_history) == 1 and len(q.deck().cards) == 6
    assert history.changed_card_ids(q, q.deck(), q.data.print_history[0]) == set()
    # edit one card: only that card is flagged for reprint
    c = q.deck().cards[3]; des = q.data.designs[c.front]; des.layers[0].props["fit"] = "fit"
    assert history.changed_card_ids(q, q.deck(), q.data.print_history[0]) == {c.id}
    folder2 = tmp_path / "job2"
    job.export_job(q, q.deck(), str(folder2), q.settings, job.JobOptions(), only_ids={c.id})
    assert len(q.data.print_history) == 2 and q.data.print_history[-1].total_cards == 2
    q.close()
