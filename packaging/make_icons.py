#!/usr/bin/env python3
"""Gera assets/diffmit.png e assets/diffmit.ico (mesmo desenho de assets/diffmit.svg). Requer Pillow."""
import os
from PIL import Image, ImageDraw

S = 4  # supersampling: desenha em 1024 px e reduz
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")


def bez(p0, p1, p2, p3, n=60):
    for i in range(n + 1):
        t = i / n
        yield tuple((1 - t) ** 3 * a + 3 * (1 - t) ** 2 * t * b + 3 * (1 - t) * t * t * c + t ** 3 * d
                    for a, b, c, d in zip(p0, p1, p2, p3))


def thick(d, pts, width, color):
    pts = [(x * S, y * S) for x, y in pts]
    r = width * S / 2
    d.line(pts, fill=color, width=int(width * S))
    for x, y in pts:
        d.ellipse((x - r, y - r, x + r, y + r), fill=color)


def circle(d, cx, cy, r, fill, outline=None, w=0):
    d.ellipse(((cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S), fill=fill,
              outline=outline, width=int(w * S))


img = Image.new("RGBA", (256 * S, 256 * S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8 * S, 8 * S, 248 * S, 248 * S), radius=48 * S, fill="#1e1e1e")
for x, y, w, c in ((150, 54, 70, "#f85149"), (150, 96, 70, "#2ea043"), (150, 138, 50, "#2ea043")):
    d.rounded_rectangle((x * S, y * S, (x + w) * S, (y + 20) * S), radius=6 * S, fill=c)
thick(d, [(76, 36), (76, 220)], 16, "#4fc1ff")
curve = list(bez((76, 80), (76, 110), (124, 104), (124, 134))) + list(bez((124, 134), (124, 164), (76, 158), (76, 188)))
thick(d, curve, 16, "#c586c0")
circle(d, 76, 64, 20, "#4fc1ff")
circle(d, 124, 134, 20, "#c586c0")
circle(d, 76, 192, 23, "#4fc1ff")
circle(d, 76, 192, 13, "#1e1e1e")

big = img.resize((256, 256), Image.LANCZOS)
big.save(os.path.join(ROOT, "diffmit.png"))
os.makedirs(os.path.join(ROOT, "sizes"), exist_ok=True)
for n in (16, 22, 24, 32, 48, 64, 128, 256, 512):  # tamanhos padrão do tema hicolor
    img.resize((n, n), Image.LANCZOS).save(os.path.join(ROOT, "sizes", f"diffmit-{n}.png"))
big.save(os.path.join(ROOT, "diffmit.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("ícones gerados em", os.path.abspath(ROOT))
