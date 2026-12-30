"""Sample "Love Letter style" test project with ten original placeholder designs.

All artwork is procedurally generated here (no third-party or franchise material). The project doubles as an
integration test and a demonstration of the layout freedom of the designer.
"""
from __future__ import annotations

import math
import os
import random
import tempfile

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .deck import resolve_back
from .model import Card, Deck, Design, Layer, Variant
from .project import Project

W, H, R = 63.5, 88.9, 3.0
ART = (750, 1050)

ROLES = [  # value, role, name, effect (original paraphrase), flavor
    (0, "Spy", "Spy", "If you are the only player to play or discard a Spy this round, gain a token.", "Nobody saw me. That is the point."),
    (1, "Guard", "Guard", "Name a number (not 1). If another player holds it, they are out.", "Halt! Who goes there?"),
    (2, "Priest", "Priest", "Secretly look at another player's hand.", "Confession is good for the soul."),
    (3, "Baron", "Baron", "Compare hands with another player; the lower card is out.", "Strength settles every argument."),
    (4, "Handmaid", "Handmaid", "Until your next turn you cannot be chosen by other players' cards.", "Not a word to anyone."),
    (5, "Prince", "Prince", "Choose a player (including yourself) to discard their hand and draw a new card.", "A fresh start, whether you like it or not."),
    (6, "Chancellor", "Chancellor", "Draw two cards, keep one and return two to the bottom of the deck.", "Paperwork is power."),
    (7, "King", "King", "Trade hands with another player.", "What is yours is mine."),
    (8, "Countess", "Countess", "Discard me if you also hold the King or the Prince.", "Such charming company."),
    (9, "Princess", "Princess", "If you discard this card, you are out of the round.", "The jewel of the realm."),
]

PALETTES = {
    0: ((40, 48, 40), (150, 160, 120)), 1: ((30, 70, 120), (230, 200, 120)), 2: ((90, 60, 120), (240, 230, 250)),
    3: ((30, 70, 50), (190, 150, 90)), 4: ((120, 40, 70), (250, 200, 210)), 5: ((20, 15, 40), (150, 90, 200)),
    6: ((20, 50, 100), (120, 180, 255)), 7: ((120, 20, 25), (240, 190, 60)), 8: ((200, 120, 150), (255, 240, 235)),
    9: ((250, 245, 240), (190, 40, 60)),
}


def _gradient(size, c0, c1):
    w, h = size
    base = Image.new("RGB", size, c0)
    top = Image.new("RGB", size, c1)
    mask = Image.linear_gradient("L").resize(size)
    return Image.composite(top, base, mask)


def make_art(value, variant=0, size=ART):
    """Original placeholder illustration: gradient, rays, abstract figure; asymmetric on purpose."""
    rnd = random.Random(value * 100 + variant)
    c0, c1 = PALETTES[value]
    if variant:
        c0 = tuple((v + 40 * variant) % 256 for v in c0)
    img = _gradient(size, c0, c1).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    w, h = size
    for i in range(14):                      # rays
        a = rnd.random() * math.tau
        x = w * (0.3 + 0.4 * rnd.random())
        d.polygon([(x, h * 0.4), (x + math.cos(a) * w, h * 0.4 + math.sin(a) * w), (x + math.cos(a + 0.12) * w, h * 0.4 + math.sin(a + 0.12) * w)],
                  fill=(255, 255, 255, 18))
    for i in range(8):                       # floating shapes
        r = rnd.randint(20, 90); x, y = rnd.randint(0, w), rnd.randint(0, h)
        d.ellipse((x - r, y - r, x + r, y + r), fill=(255, 255, 255, 25 + 10 * (i % 3)))
    skin, cloth = (235, 205, 180, 255), tuple(255 - v for v in c0) + (255,)
    cx = int(w * (0.46 + 0.04 * (value % 3)))
    d.polygon([(cx - 280, h), (cx - 200, h * 0.66), (cx + 200, h * 0.66), (cx + 300, h)], fill=cloth)   # shoulders
    d.rectangle((cx - 40, h * 0.58, cx + 40, h * 0.68), fill=skin)                                       # neck
    d.ellipse((cx - 120, h * 0.34, cx + 120, h * 0.62), fill=skin)                                       # head
    hair = tuple(max(0, v - 90) for v in c1) + (255,)
    d.pieslice((cx - 135, h * 0.31, cx + 135, h * 0.58), 180, 360, fill=hair)                            # hair cap
    d.polygon([(cx + 100, h * 0.40), (cx + 190, h * 0.70), (cx + 120, h * 0.66)], fill=hair)             # one-sided lock
    d.ellipse((cx - 60, h * 0.47, cx - 35, h * 0.50), fill=(40, 40, 40, 255))
    d.ellipse((cx + 35, h * 0.47, cx + 60, h * 0.50), fill=(40, 40, 40, 255))
    f = _font(44)
    d.text((24, 20), f"PLACEHOLDER ART {value}.{variant}", fill=(255, 255, 255, 150), font=f)
    return img.filter(ImageFilter.GaussianBlur(0.6)).convert("RGB")


def _font(sz):
    for n in ("segoeui.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(n, sz)
        except OSError:
            pass
    return ImageFont.load_default()


def make_frame(kind, size=ART, color=(212, 175, 55)):
    """Transparent-centre PNG frame (imported-frame demonstration)."""
    w, h = size
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = color + (255,)
    if kind == "ornate":
        for k, wd in ((0, 18), (34, 6), (52, 3)):
            d.rounded_rectangle((k, k, w - 1 - k, h - 1 - k), radius=60 - k // 2, outline=c, width=wd)
        for (x, y) in ((70, 70), (w - 70, 70), (70, h - 70), (w - 70, h - 70)):
            d.ellipse((x - 38, y - 38, x + 38, y + 38), outline=c, width=8)
            d.ellipse((x - 14, y - 14, x + 14, y + 14), fill=c)
        d.rectangle((w // 2 - 120, 0, w // 2 + 120, 54), fill=c)
    elif kind == "plain":
        d.rectangle((0, 0, w - 1, h - 1), outline=c, width=30)
    return img


def _save(img, name, folder):
    p = os.path.join(folder, name)
    (img.save(p, "PNG") if name.endswith(".png") else img.save(p, "JPEG", quality=95))
    return p


# ----------------------------------------------------------------------------- designs

def L_text(text, x, y, w, h, **p):
    props = {"text": text, "size_pt": 10, "color": "#000000", "font": "Segoe UI", "align": "left", "valign": "top"}
    props.update(p)
    rot = props.pop("_rot", 0.0)
    name = props.pop("_name", "Text")
    return Layer.make("text", name=name, x=x, y=y, w=w, h=h, rotation=rot, props=props)


def L_rect(x, y, w, h, fill, stroke=None, sw=0.0, **kw):
    kind = kw.pop("kind", "rect"); rad = kw.pop("radius", 0.0); name = kw.pop("name", "Shape")
    return Layer.make("shape", name=name, x=x, y=y, w=w, h=h, **kw, props={"kind": kind, "fill": fill, "stroke": stroke or "", "stroke_w": sw, "radius": rad})


def L_img(asset, x, y, w, h, fit="fill", name="Image", **kw):
    return Layer.make("image", name=name, x=x, y=y, w=w, h=h, props={"asset": asset, "fit": fit}, **kw)


def build_design(proj, value, role, art, frame_gold, frame_plain, variant=0):
    """Return a Design with a visibly different identity per role."""
    d = Design(name=f"{role} front" + (f" #{variant + 1}" if variant else ""), width=W, height=H, radius=R)
    ly = d.layers
    name = role
    if role == "Princess":      # traditional playing card inspired
        d.background = "#fbf8f2"
        ly += [L_rect(2.5, 2.5, W - 5, H - 5, "", "#b01c33", 0.4, name="Border"),
               L_img(art, 9, 13, W - 18, H - 26, "fill", "Artwork"),
               L_rect(9, 13, W - 18, H - 26, "", "#b01c33", 0.35, name="Art frame")]
        ly += [L_text("9", 3.5, 3.0, 8, 7, size_pt=20, bold=True, color="#b01c33", align="center", binding="value", _name="Index TL"),
               L_text("♥", 3.5, 9.6, 8, 5, size_pt=13, color="#b01c33", align="center", _name="Suit TL"),
               L_text("9", W - 11.5, H - 10, 8, 7, size_pt=20, bold=True, color="#b01c33", align="center", binding="value", _rot=180, _name="Index BR"),
               L_text("♥", W - 11.5, H - 14.6, 8, 5, size_pt=13, color="#b01c33", align="center", _rot=180, _name="Suit BR"),
               L_text("PRINCESS", 12, H - 12.6, W - 24, 6, size_pt=11, bold=True, color="#b01c33", align="center", font="Georgia", binding="name", _name="Title")]
    elif role == "Prince":      # dark fairy tale
        d.background = "#150f26"
        circ = L_rect(6, 12, W - 12, H - 30, "#000000", kind="ellipse", name="Vignette mask")
        pic = L_img(art, 2, 8, W - 4, H - 22, "fill", "Artwork")
        g = Layer.make("group", name="Masked artwork", x=6, y=12, w=W - 12, h=H - 30); g.children = [circ, pic]; g.mask_first_child = True
        ly += [g, L_img(frame_gold, 0, 0, W, H, "stretch", "Ornate frame"),
               L_text("Prince", 6, 3.0, W - 12, 8, size_pt=17, color="#e8d9ff", align="center", font="Georgia", italic=True, binding="name",
                      shadow=True, shadow_color="#7a3cff", shadow_opacity=0.9, shadow_dx=0.25, shadow_dy=0.25, _name="Title"),
               L_text("5", W - 15, H - 17, 11, 11, size_pt=30, bold=True, color="#f1d77a", align="center", font="Georgia", binding="value", outline_w=0.15, outline_color="#2a1850", _name="Value"),
               L_text("A fresh start, whether you like it or not.", 7, H - 14, W - 24, 9, size_pt=8, italic=True, color="#cdbbff", binding="flavor", font="Georgia", _name="Flavor")]
        f = L_img(frame_gold, 0, 0, W, H, "stretch", "Holographic frame mask", role="finish"); f.props["follow"] = ly[1].id
        ly.append(f)
        v = L_rect(0, 0, 5, 5, "#000", name="Foil value", role="finish"); v.props["follow"] = ly[3].id
        ly.append(v)
    elif role == "King":        # medieval heraldic
        d.background = "#7e1a22"
        ly += [L_rect(3, 3, W - 6, H - 6, "#f2d98a", "#3c0b10", 0.5, kind="round", radius=2.0, name="Parchment"),
               L_rect(7, 7, W - 14, 15, "#7e1a22", "#3c0b10", 0.4, name="Banner"),
               L_text("THE KING", 7, 9.3, W - 14, 11, size_pt=16, bold=True, color="#f2d98a", align="center", font="Times New Roman", binding="name", _name="Banner text"),
               L_img(art, 10, 25, W - 20, 40, "fill", "Artwork"),
               L_rect(10, 25, W - 20, 40, "", "#3c0b10", 0.6, name="Art border"),
               L_rect(W / 2 - 9, 67, 18, 16, "#7e1a22", "#3c0b10", 0.5, kind="polygon", name="Shield"),
               L_text("VII", W / 2 - 9, 69.5, 18, 8, size_pt=15, bold=True, color="#f2d98a", align="center", font="Times New Roman", _name="Numeral"),
               L_text("7", 5, 5, 6, 6, size_pt=12, bold=True, color="#f2d98a", binding="value", _name="Corner")]
        ly[5].props["points"] = [[0, 0], [1, 0], [1, 0.55], [0.5, 1], [0, 0.55]]
    elif role == "Spy":         # classified document
        d.background = "#e9e2cf"
        ly += [L_rect(0, 0, W, 6, "#2b2b2b", name="Header bar"),
               L_text("EYES ONLY  //  CLASSIFIED  //  SPY-0", 2, 0.9, W - 4, 5, size_pt=7, color="#e9e2cf", font="Courier New", bold=True, _name="Header"),
               L_img(art, 6, 12, 33, 44, "fill", "Dossier photo"),
               L_rect(6, 12, 33, 44, "", "#444444", 0.4, name="Photo border"),
               L_text("NAME: ▇▇▇▇▇▇\nROLE: Spy\nVALUE: 0\nSTATUS: UNKNOWN", 41, 12, 20, 24, size_pt=6.5, font="Courier New", color="#222222", _name="File data"),
               L_rect(41, 22, 18, 3, "#111111", name="Redaction 1"), L_rect(41, 27, 14, 3, "#111111", name="Redaction 2"),
               L_text("If you are the only player to play or discard a Spy this round, gain a token.", 6, 60, W - 12, 18, size_pt=8.5, font="Courier New", color="#222222", binding="effect", _name="Effect"),
               L_text("TOP SECRET", 8, 40, 50, 14, size_pt=24, bold=True, color="#c0171d", font="Arial", align="center", valign="middle", opacity=0.8 if False else 1.0, _rot=-18, _name="Stamp"),
               L_text("DOC 000-0", 6, H - 8, 30, 5, size_pt=6, font="Courier New", color="#555555", _name="Doc no")]
        ly[-2].opacity = 0.75
    elif role == "Priest":      # vertical typography
        d.background = "#f1ecfa"
        ly += [L_img(art, 0, 0, W, H, "fill", "Artwork"), L_rect(W - 17, 0, 17, H, "#ffffff", name="Vertical band", opacity=0.82),
               L_text("司祭", W - 16, 5, 15, 50, size_pt=26, bold=True, color="#3b2368", vertical=True, align="center", font="Yu Gothic", _name="Vertical title"),
               L_text("PRIEST", W - 15, H - 30, 13, 26, size_pt=9, color="#3b2368", vertical=True, align="center", valign="bottom", letter_spacing=2, _name="Vertical latin"),
               L_text("2", 4, 4, 12, 12, size_pt=28, bold=True, color="#ffffff", binding="value", outline_w=0.3, outline_color="#3b2368", _name="Value")]
    elif role in ("Guard", "Handmaid"):   # full art
        d.background = "#000000"
        ly += [L_img(art, 0, 0, W, H, "fill", "Full art"),
               L_rect(0, H - 22, W, 22, "#000000", name="Text band", opacity=0.55),
               L_text(role, 4, H - 20, W - 8, 8, size_pt=14, bold=True, color="#ffffff", binding="name", _name="Title"),
               L_text("Name a number...", 4, H - 12, W - 8, 10, size_pt=7.5, color="#f0f0f0", binding="effect", _name="Effect"),
               L_text(str(value), W - 13, 3, 10, 10, size_pt=24, bold=True, color="#ffffff", align="right", binding="value", shadow=True, _name="Value")]
    elif role == "Baron":
        d.background = "#1e4632"
        ly += [L_rect(3, 3, W - 6, H - 6, "", "#be9b5a", 0.6, name="Rule"), L_img(art, 8, 20, W - 16, 42, "fill", "Artwork"),
               L_rect(W / 2 - 7, 5, 14, 14, "#be9b5a", kind="ellipse", name="Crest"),
               L_text("III", W / 2 - 7, 7, 14, 10, size_pt=14, bold=True, color="#1e4632", align="center", valign="middle", font="Georgia", _name="Crest numeral"),
               L_text("BARON", 6, 64, W - 12, 8, size_pt=15, bold=True, color="#be9b5a", align="center", font="Georgia", binding="name", _name="Title"),
               L_text("Compare hands with another player; the lower card is out.", 8, 73, W - 16, 12, size_pt=7.5, color="#e5d8b9", align="center", binding="effect", _name="Effect")]
    elif role == "Chancellor":
        d.background = "#0c2b55"
        ly += [L_rect(0, 0, W, H, "#0c2b55", name="Blueprint")]
        for i in range(1, 12):
            ly.append(L_rect(0, i * 7.4, W, 0.1, "#5f8fd0", name=f"Grid {i}", opacity=0.6))
        ly += [L_img(art, 6, 10, W - 12, 46, "fit", "Artwork"), L_rect(6, 10, W - 12, 46, "", "#9ec4ff", 0.35, name="Plate"),
               L_text("CHANCELLOR  /  6", 6, 60, W - 12, 7, size_pt=12, bold=True, color="#cfe3ff", font="Consolas", binding="name", _name="Title"),
               L_text("Draw two cards, keep one and return two to the bottom of the deck.", 6, 69, W - 12, 15, size_pt=8, color="#cfe3ff", font="Consolas", binding="effect", _name="Effect")]
    else:                        # Countess: pink floral minimal, curved text
        d.background = "#fbe8ee"
        ly += [L_img(art, 8, 8, W - 16, 52, "fill", "Artwork"), L_rect(8, 8, W - 16, 52, "", "#c75b7a", 0.5, kind="round", radius=6.0, name="Frame")]
        for i, (x, y) in enumerate(((4, 62), (W - 14, 62), (W / 2 - 5, 66))):
            ly.append(L_rect(x, y, 10, 10, "#e58fa8", kind="ellipse", name=f"Blossom {i + 1}", opacity=0.8))
        ly += [L_text("~ THE COUNTESS ~", 6, 60, W - 12, 16, size_pt=15, color="#a83c5c", align="center", curve=-28.0, font="Georgia", italic=True, _name="Curved title"),
               L_text("Discard me if you also hold the King or the Prince.", 8, 76, W - 16, 10, size_pt=7.5, color="#7a2d44", align="center", binding="effect", _name="Effect")]
    return d


def build_back(proj, asset_frame):
    d = Design(name="Shared back", width=W, height=H, radius=R, background="#14223d", kind="back")
    for i in range(-12, 14):
        d.layers.append(L_rect(i * 6 - 3, 0, 0.4, 120, "#2d4a80", name=f"Diag {i}", rotation=30, opacity=0.8))
    d.layers += [L_img(asset_frame, 0, 0, W, H, "stretch", "Frame"),
                 L_rect(W / 2 - 14, H / 2 - 14, 28, 28, "#14223d", "#d4af37", 0.5, kind="ellipse", name="Emblem"),
                 L_text("LETTER", W / 2 - 14, H / 2 - 3.2, 28, 7, size_pt=12, bold=True, color="#d4af37", align="center", font="Georgia", _name="Emblem text")]
    return d


QUANTITIES = {0: 2, 1: 5, 2: 2, 3: 2, 4: 2, 5: 2, 6: 2, 7: 1, 8: 1, 9: 1}


def build_sample_project(folder=None) -> Project:
    folder = folder or tempfile.mkdtemp(prefix="cps_sample_")
    os.makedirs(folder, exist_ok=True)
    proj = Project()
    proj.data.name = "Love Letter style sample"
    s = proj.settings
    s.job_name = "LoveLetter-sample"; s.cut_mode = "silhouette"; s.duplex = "manual"; s.flip = "long"; s.page_order = "fronts_then_backs"
    s.material_id = "m_navigator250"; s.gutter = 1.25
    frame_gold = proj.add_asset_file(_save(make_frame("ornate"), "frame_gold.png", folder))
    frame_back = proj.add_asset_file(_save(make_frame("plain", color=(212, 175, 55)), "frame_back.png", folder))
    deck = proj.deck(); deck.name = "Love Letter style deck"
    back = build_back(proj, frame_back); proj.data.designs[back.id] = back; deck.global_back = back.id
    for value, role, name, effect, flavor in ROLES:
        arts = [proj.add_asset_file(_save(make_art(value, v), f"art_{value}_{v}.jpg", folder)) for v in range(5 if role == "Guard" else 1)]
        d = build_design(proj, value, role, arts[0], frame_gold, frame_back)
        proj.data.designs[d.id] = d
        c = Card(name=name, role=role, character="Placeholder", value=str(value), effect=effect, flavor=flavor, number=str(value + 1),
                 group="Characters", width=W, height=H, radius=R, size_name="Poker", front=d.id, quantity=QUANTITIES[value])
        if role == "Guard":    # same logical card, five alternate illustrations
            c.variants = []
            for v in range(5):
                dv = build_design(proj, value, role, arts[v], frame_gold, frame_back, v)
                proj.data.designs[dv.id] = dv
                c.variants.append(Variant(label=f"Art {v + 1}", front=dv.id, quantity=1))
            c.front = c.variants[0].front
        deck.cards.append(c)
    proj.touch()
    return proj


# ---------------------------------------------------------------- rulebook demonstration (8 A5 pages)

RULEBOOK_DEMO_MD = r"""
:::cover
# Letter Courier
## A game of secrets and short notes for 2-4 players
![](card:Princess|38) ![](card:Spy|38) ![](card:King|38)

Ages 10+ · 20 minutes · 16 cards
:::

# Components
::::columns 35:65 gap=6 valign=middle

:::column
![](card:Guard|32)
:::

:::column
The game contains **16 character cards**. Each card has a value from 0 to 9 and a special effect.

- 2 Spy cards (0)
- 5 Guard cards (1)
- 2 each of Priest, Baron, Handmaid, Prince, Chancellor (2-6)
- 1 each of King, Countess, Princess (7-9)
:::

::::

::table{widths="30 20 50"}
| Card | Value | Quantity |
|:--|:-:|:--|
| Spy | 0 | 2 |
| Guard | 1 | 5 |
| Priest | 2 | 2 |
| Baron | 3 | 2 |
| Handmaid | 4 | 2 |
| Prince | 5 | 2 |

:::note
Keep the Princess hidden. Players who lose her are out of the round.
:::

\pagebreak

# Setup
:::figure{align=center gap=3 width=24 border shadow captions=alt} Shuffle the deck, put one card aside face down, then deal one card to each player
![](card:Priest) ![](card:Baron) ![](card:Handmaid) | ![](cardback:Priest)
:::

1. Shuffle all cards and place them face down as the draw pile.
2. Remove the top card without looking at it.
3. Each player draws one card. Keep it secret.

:::tip
In a game with two players, also reveal three cards face up from the top of the pile.
:::

\pagebreak

# Turn order
On your turn, **draw a card**, then **play one of your two cards** and follow its effect.

:::figure{align=center width=26 gap=3} Draw, choose, resolve
![](card:Prince) + ![](card:Countess) -> ![](card:Prince)
:::

## 1. Draw
Take the top card of the pile.

## 2. Play
Place a card in front of you and carry out its effect.

## 3. Pass
The player on your left goes next.

:::warning
If you hold the Countess together with the King or a Prince, you must play the Countess.
:::

\pagebreak

# Callout boxes
:::important
A colour with four or more cards is busted. Do not discard those cards.
:::

:::note Optional title
Notes carry additional clarification.
:::

:::tip
Try to remember which cards other players take.
:::

:::example Selecting a group
Pick **two** neighbouring cards:

![](card:Spy|22) ![](card:Guard|22)
:::

:::warning
You cannot activate another special card this turn.
:::

\pagebreak

# Card examples
## Characters at a glance
:::figure{align=center width=21 gap=2 captions=alt border}
![](card:Spy) ![](card:Guard) ![](card:Priest) ![](card:Baron) ![](card:Handmaid)
:::

::::columns 1:1 gap=8

:::column
### Front
![](card:Chancellor|34 "The Chancellor")
:::

:::column
### Back
![](cardback:Chancellor|34 "Shared card back")
:::

::::

\pagebreak

# Scoring
::::columns 50:50 gap=8
:::column
## End of round
The player with the highest value wins the round and takes **one token**.
:::
:::column
## End of game
Collect enough tokens to win:

::table{widths="1 1"}
| Players | Tokens |
|:--|:-:|
| 2 | 7 |
| 3 | 5 |
| 4 | 4 |
:::
::::

---

::table{widths="40 20 40"}
| Situation | Points | Notes |
|:--|:-:|:--|
| Last player standing | 1 | Immediate |
| Highest card at the end | 1 | Ties compare discards |
| Spy bonus | 1 | Only one Spy played |

\pagebreak

# Frequently asked questions
:::example Can I play the Princess?
Playing or discarding the Princess knocks you out of the round.
:::

:::example What happens when the pile is empty?
Compare the cards in hand. The highest value wins the round.
:::

:::example May I look at the removed card?
No. It stays face down until the round ends.
:::

::separator{style=ornament}

*Thank you for playing!*
"""


def add_rulebook_demo(proj, theme="classic"):
    """Adds the 8-page A5 demonstration rulebook (all new rulebook features) to a project."""
    from .model import Rulebook
    rb = Rulebook(name="Demo rulebook", markdown=RULEBOOK_DEMO_MD, theme=theme, page_size="A5", page_w=148.0, page_h=210.0, margin=14.0,
                  font="Segoe UI", font_size=10.0, header="Letter Courier", footer="", mode="booklet", card_width=34.0)
    proj.data.rulebooks.append(rb)
    return rb
