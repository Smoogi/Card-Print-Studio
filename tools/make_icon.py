"""Draws the application icon: a card with a registration corner mark and a cut line."""
from pathlib import Path
from PIL import Image, ImageDraw

size = 1024
im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle([40, 40, 984, 984], radius=210, fill=(40, 44, 58, 255))
d.rounded_rectangle([250, 150, 774, 874], radius=60, fill=(245, 240, 225, 255), outline=(235, 40, 40, 255), width=18)
d.rounded_rectangle([290, 190, 734, 560], radius=30, fill=(70, 120, 190, 255))
d.ellipse([430, 260, 594, 424], fill=(250, 220, 150, 255)); d.polygon([(512, 424), (640, 560), (384, 560)], fill=(250, 220, 150, 255))
for y, w in ((620, 380), (680, 330), (740, 250)):
    d.rounded_rectangle([320, y, 320 + w, y + 28], radius=14, fill=(90, 90, 100, 255))
for (x, y, sx, sy) in ((110, 110, 1, 1), (914, 110, -1, 1), (110, 914, 1, -1), (914, 914, -1, -1)):
    d.line([(x, y), (x + 90 * sx, y)], fill=(255, 255, 255, 255), width=18); d.line([(x, y), (x, y + 90 * sy)], fill=(255, 255, 255, 255), width=18)
t = Path(__file__).resolve().parents[1] / "assets" / "icon.ico"
t.parent.mkdir(exist_ok=True)
im.save(t, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
print(t)
