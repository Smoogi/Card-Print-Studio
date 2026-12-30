"""Test fixtures: asymmetric, uniquely identifiable card artwork."""
from cps.model import Card, Design, Layer


def id_color(i):
    """Unique, well separated colour per card id (i < 200)."""
    r = 20 + (i * 53) % 200
    g = 20 + (i * 97) % 200
    b = 20 + (i * 151) % 200
    return "#%02x%02x%02x" % (r, g, b), (r, g, b)


def asym_design(proj, name, i, w=63.5, h=88.9, r=3.0, back=False):
    """Solid unique colour + black square near top-left + white square near top-right (asymmetric)."""
    hexc, _ = id_color(i + (100 if back else 0))
    d = Design(name=name, width=w, height=h, radius=r, background=hexc)
    d.layers.append(Layer.make("shape", name="mark-tl", x=4, y=4, w=8, h=8, props={"kind": "rect", "fill": "#000000", "stroke_w": 0}))
    d.layers.append(Layer.make("shape", name="mark-tr", x=w - 10, y=4, w=4, h=12, props={"kind": "rect", "fill": "#ffffff", "stroke_w": 0}))
    proj.data.designs[d.id] = d
    return d


def make_deck(proj, n, qty=1, w=63.5, h=88.9, r=3.0, individual_backs=False, shared_back=True):
    deck = proj.deck()
    back = asym_design(proj, "BACK", 0, w, h, r, back=True)
    if shared_back:
        deck.global_back = back.id
    for i in range(n):
        d = asym_design(proj, f"card{i}", i + 1, w, h, r)
        c = Card(name=f"Card {i + 1}", width=w, height=h, radius=r, front=d.id, quantity=qty)
        if individual_backs:
            bd = asym_design(proj, f"back{i}", i + 1, w, h, r, back=True)
            c.back_mode = "design"; c.back = bd.id
        deck.cards.append(c)
    return deck
