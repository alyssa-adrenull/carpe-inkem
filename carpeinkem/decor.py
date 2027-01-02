"""Stickers and washi tape on the days of someone's own calendar, like in a paper planner.

Every sticker and pattern is drawn here, so none of it needs anyone's permission. They show on the Calendar page, the
person's screens and the month they print. A shared calendar never has them: each person decorates their own.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from math import cos, pi, sin

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from . import looks, palettes
from .looks import FINE, Pen

TABLES = """
    CREATE TABLE IF NOT EXISTS decor (day TEXT PRIMARY KEY,
        stickers TEXT NOT NULL DEFAULT '',  -- names from STICKERS, with spaces between
        tape TEXT NOT NULL DEFAULT '');  -- one of TAPES and one of palettes.HUES, with a space between, or empty
"""
MOST = 3  # stickers on a day


@dataclass(frozen=True)
class Day:
    """What's on one day."""
    stickers: tuple[str, ...] = ()
    tape: str = ""


# The stickers. Each is drawn on a 24 by 24 grid, and a color of None is the white of the sticker itself.

def _coffee(p):
    for x in (8, 12.5):
        p.line([(x, 1.5), (x + 1.3, 3.5), (x, 5.5), (x + 1, 7)], 1.3, "ink")
    p.oval(17.8, 13.5, 4.4, 4.2, "brown")
    p.oval(17.8, 13.5, 2.2, 2.1)
    p.shape([(3, 9), (17.5, 9), (16.6, 18), (14, 20), (6.5, 20), (3.9, 18)], "brown")
    p.line([(2.5, 22), (18, 22)], 1.8, "ink")
    p.heart(10.2, 14, 3)


def _book(p):
    p.shape([(1.5, 5), (12, 7), (22.5, 5), (22.5, 19), (12, 21.5), (1.5, 19)], "blue")
    p.shape([(3.5, 3.2), (11.3, 5.2), (11.3, 18.6), (3.5, 16.8)])
    p.shape([(20.5, 3.2), (12.7, 5.2), (12.7, 18.6), (20.5, 16.8)])
    for y in (7.5, 10.5, 13.5):
        p.line([(5.2, y - .4), (9.6, y + .7)], 1, "ink")
        p.line([(18.8, y - .4), (14.4, y + .7)], 1, "ink")


def _plane(p):
    p.shape([(22.8, 1.2), (1, 10), (8.6, 13.4)], "blue")
    p.shape([(22.8, 1.2), (8.6, 13.4), (9.8, 21.5), (13, 16.4)], "ink")
    p.shape([(22.8, 1.2), (11, 14.6), (18.2, 19.4)], "blue")
    p.line([(21, 3.4), (10.4, 14)], .8)


def _suitcase(p):
    p.line([(8.5, 7), (8.5, 3), (15.5, 3), (15.5, 7)], 1.8, "ink")
    p.shape([(2.5, 6.5), (21.5, 6.5), (22.5, 7.5), (22.5, 20), (21.5, 21), (2.5, 21), (1.5, 20), (1.5, 7.5)], "orange")
    for x in (6.2, 17.8):
        p.line([(x, 7.5), (x, 20)], 1.5)
    p.heart(12, 13.8, 3.4)


def _present(p):
    for s in (-1, 1):
        p.oval(12 + s * 3.9, 4.3, 3.6, 2.9, "red")
        p.oval(12 + s * 3.9, 4.3, 1.6, 1.1)
    p.shape([(1.8, 7), (22.2, 7), (22.2, 11.5), (1.8, 11.5)], "purple")
    p.shape([(3.2, 12.4), (20.8, 12.4), (20.8, 22.5), (3.2, 22.5)], "purple")
    p.shape([(10.2, 7), (13.8, 7), (13.8, 22.5), (10.2, 22.5)], "gold")


def _music(p):
    p.line([(8.5, 18), (8.5, 4.6), (19.5, 2.4), (19.5, 15.8)], 2, "purple")
    p.shape([(8, 4), (20.5, 1.5), (20.5, 6.2), (8, 8.7)], "purple")
    p.oval(5.6, 18.6, 3.9, 3.1, "purple")
    p.oval(16.6, 16.4, 3.9, 3.1, "purple")


def _paw(p):
    for x, y, rx, ry in ((4, 10.5, 2.5, 3.2), (9, 5.2, 2.6, 3.5), (15, 5.2, 2.6, 3.5), (20, 10.5, 2.5, 3.2)):
        p.oval(x, y, rx, ry, "brown")
    p.oval(12, 15, 4.9, 4.4, "brown")
    p.oval(8.6, 18.2, 3.5, 3.2, "brown")
    p.oval(15.4, 18.2, 3.5, 3.2, "brown")


def _plant(p):
    p.line([(12, 15), (12, 7)], 1.6, "green")
    for s in (-1, 1):
        p.shape([(12, 12), (12 + s * 3, 6.2), (12 + s * 9.8, 3.8), (12 + s * 8.8, 9.6), (12 + s * 4, 12.6)], "green")
    p.shape([(12, 9), (9, 5), (12, .8), (15, 5)], "green")
    p.shape([(4.8, 13.6), (19.2, 13.6), (19.2, 16.8), (4.8, 16.8)], "orange")
    p.shape([(6, 17.8), (18, 17.8), (16.6, 23), (7.4, 23)], "orange")


def _sun(p):
    for i in range(12):
        a = pi * i / 6
        p.line([(12 + sin(a) * 8.4, 12 - cos(a) * 8.4), (12 + sin(a) * 10.6, 12 - cos(a) * 10.6)], 1.9, "orange")
    p.oval(12, 12, 6.8, 6.8, "gold")
    for x in (9.6, 14.4):
        p.oval(x, 10.8, .9, 1.1, "on-gold")
    p.line([(9.2, 13.8), (10.6, 15), (12, 15.4), (13.4, 15), (14.8, 13.8)], 1.1, "on-gold")


def _rain(p):
    for x, y, r in ((7, 9.6, 4.9), (13, 7, 5.9), (18.3, 10, 4.3)):
        p.oval(x, y, r, r, "blue")
    p.shape([(7, 8), (18, 8), (18, 14.4), (7, 14.4)], "blue")
    for x, y in ((6.6, 17.4), (12.4, 18.8), (18.2, 17.4)):
        p.line([(x, y), (x - 1.3, y + 3.4)], 1.9, "blue")


def _rainbow(p):
    for r, color in ((11.2, "red"), (8.8, "gold"), (6.4, "green"), (4, "blue")):
        p.oval(12, 15.6, r, r, color)
    p.oval(12, 15.6, 1.8, 1.8)
    p.shape([(0, 15.6), (24, 15.6), (24, 27), (0, 27)], "gone")
    for x in (4.2, 19.8):
        for dx, r in ((-1.9, 2.1), (1.9, 2.1), (0, 2.9)):
            p.oval(x + dx, 17.2 - (r > 2.5) * .7, r, r)
            p.oval(x + dx, 17.2 - (r > 2.5) * .7, r, r, "gray")


def _house(p):
    p.shape([(16.2, 3), (19, 3), (19, 9), (16.2, 9)], "brown")
    p.shape([(4, 11), (20, 11), (20, 22.5), (4, 22.5)], "gold")
    p.shape([(12, 1.6), (23, 11.8), (1, 11.8)], "red")
    p.shape([(9.8, 15), (14.2, 15), (14.2, 22.5), (9.8, 22.5)], "brown")
    p.oval(12, 8.4, 1.5, 1.5)


def _car(p):
    p.shape([(6.3, 6), (16, 6), (19.3, 11.5), (3.4, 11.5)], "red")
    p.shape([(1.2, 11), (22, 11), (23, 13), (23, 17.8), (1.2, 17.8)], "red")
    p.shape([(7.3, 7.4), (11, 7.4), (11, 11), (5.6, 11)])
    p.shape([(12.4, 7.4), (15.3, 7.4), (17.3, 11), (12.4, 11)])
    for x in (6.5, 17.6):
        p.oval(x, 17.8, 3.3, 3.3, "ink")
        p.oval(x, 17.8, 1.2, 1.2)


def _pizza(p):
    p.shape([(1.6, 5.6), (22.4, 5.6), (12, 23.4)], "gold")
    p.line([(2.4, 4.4), (7, 2.9), (12, 2.4), (17, 2.9), (21.6, 4.4)], 3.2, "brown")
    for x, y in ((8, 9), (15.2, 9.4), (11.8, 15.2)):
        p.oval(x, y, 2.1, 2.1, "red")


def _icecream(p):
    p.shape([(5.8, 12.4), (18.2, 12.4), (12, 23.6)], "brown")
    p.line([(9, 13.5), (14, 19)], .8)
    p.line([(15, 13.5), (10, 19)], .8)
    p.oval(12, 7.6, 6.6, 6.2, "pink")
    for x in (7, 12, 17):
        p.oval(x, 12, 2.4, 2, "pink")
    p.oval(12, 1.9, 1.7, 1.7, "red")


def _dumbbell(p):
    p.line([(5, 12), (19, 12)], 2.6, "ink")
    for s in (-1, 1):
        x = 12 + s * 6
        p.shape([(x - 1.7, 4.6), (x + 1.7, 4.6), (x + 1.7, 19.4), (x - 1.7, 19.4)], "blue")
        x = 12 + s * 9.3
        p.shape([(x - 1.1, 7.4), (x + 1.1, 7.4), (x + 1.1, 16.6), (x - 1.1, 16.6)], "blue")


def _camera(p):
    p.shape([(7.6, 3.6), (16.4, 3.6), (17.8, 7), (6.2, 7)], "ink")
    p.shape([(2, 6.5), (22, 6.5), (23, 7.5), (23, 20), (22, 21), (2, 21), (1, 20), (1, 7.5)], "ink")
    p.oval(12, 13.8, 5.6, 5.6)
    p.oval(12, 13.8, 4.2, 4.2, "blue")
    p.oval(10.6, 12.4, 1.2, 1.2)
    p.oval(19.6, 9.6, 1.1, 1.1, "gold")


def _movie(p):
    p.shape([(1.6, 10.5), (22.4, 10.5), (22.4, 22), (1.6, 22)], "ink")
    p.shape([(1.2, 6.4), (21.4, 1.2), (22.4, 5), (2.2, 10.2)], "ink")
    for x in (4.2, 10, 15.8):
        p.shape([(x, 5.7), (x + 2.8, 5), (x + 2, 9), (x - .8, 9.7)])
    p.star(12, 16.5, 4.2, "gold")


def _check(p):
    p.oval(12, 12, 11, 11, "green")
    p.line([(6.6, 12.4), (10.4, 16.4), (17.6, 8)], 2.9)


def _alert(p):
    p.shape([(12, 1.2), (23.4, 22), (.6, 22)], "gold")
    p.line([(12, 9), (12, 14.6)], 2.6, "on-gold")
    p.oval(12, 18.6, 1.6, 1.6, "on-gold")


def _pill(p):
    a = -pi / 4
    along, across = (cos(a), sin(a)), (-sin(a), cos(a))

    def at(x, y):
        return 12 + along[0] * x + across[0] * y, 12 + along[1] * x + across[1] * y

    for x, color in ((-6, "red"), (6, "gold")):
        p.oval(*at(x, 0), 5, 5, color)
        p.shape([at(0, -5), at(x, -5), at(x, 5), at(0, 5)], color)
    p.line([at(0, -5), at(0, 5)], .9)
    p.line([at(-6.5, -2.2), at(-2.5, -2.2)], 1.3)


def _tooth(p):
    p.oval(7.6, 7.6, 6, 6.2, "blue")
    p.oval(16.4, 7.6, 6, 6.2, "blue")
    p.shape([(1.7, 8), (22.3, 8), (20, 14.5), (18.4, 22.4), (15.8, 22.4), (14, 16), (12, 14.6), (10, 16), (8.2, 22.4), (5.6, 22.4), (4, 14.5)], "blue")
    p.oval(7.6, 8, 4.7, 4.9)
    p.oval(16.4, 8, 4.7, 4.9)
    p.shape([(3.2, 8.6), (20.8, 8.6), (18.6, 14.2), (17.3, 20), (15.4, 15), (12, 13), (8.6, 15), (6.7, 20), (5.4, 14.2)])
    p.line([(6, 6.6), (7.4, 5.2)], 1.3, "blue")


def _money(p):
    for y, color in ((18.5, "green"), (15.5, None), (14.3, "green")):
        p.shape([(1, y - 6), (23, y - 6), (23, y + 3.6), (1, y + 3.6)], color)
    p.shape([(1, 4.4), (23, 4.4), (23, 16.2), (1, 16.2)])
    p.shape([(1, 5), (23, 5), (23, 15.4), (1, 15.4)], "green")
    p.oval(12, 10.2, 3.7, 3.7)
    p.oval(12, 10.2, 2, 2, "green")
    for x in (4.2, 19.8):
        p.oval(x, 10.2, 1.1, 1.1)


def _basket(p):
    p.line([(1.5, 3.4), (5, 3.4), (8, 15.6), (19.2, 15.6)], 1.9, "ink")
    p.shape([(5.6, 5.6), (22.8, 5.6), (20, 13.8), (7.6, 13.8)], "green")
    for x in (10.4, 14.2, 18):
        p.line([(x, 7), (x, 12.4)], 1)
    for x in (9.6, 18):
        p.oval(x, 20, 2.2, 2.2, "ink")


def _wash(p):
    """Bubbles, for cleaning day."""
    for x, y, r in ((8.6, 14.4, 7.6), (18.2, 8, 4.8), (19.6, 18.6, 3.2), (9.6, 3.4, 2.4)):
        p.oval(x, y, r, r, "blue")
        p.oval(x, y, r - 1.5, r - 1.5)
        p.oval(x - r * .32, y - r * .36, r * .24, r * .24, "blue")


def _sleep(p):
    p.oval(10, 13, 9.4, 9.4, "purple")
    p.oval(14.4, 10.2, 7.8, 7.8, "gone")
    for x, y, s in ((12.4, 9.4, 4.6), (18.4, 2.6, 3.8)):
        p.line([(x, y), (x + s, y), (x, y + s), (x + s, y + s)], 1.6, "ink")


def _smile(p):
    p.oval(12, 12, 11, 11, "gold")
    for x in (8.2, 15.8):
        p.oval(x, 9.2, 1.5, 2, "on-gold")
    p.line([(6.4, 14), (8.6, 16.8), (12, 18), (15.4, 16.8), (17.6, 14)], 1.7, "on-gold")


def _cat(p):
    for s in (-1, 1):
        p.shape([(12 + s * 2, 7), (12 + s * 9.6, 1.4), (12 + s * 10, 12)], "orange")
    p.oval(12, 13.4, 10.4, 9, "orange")
    for s in (-1, 1):
        p.oval(12 + s * 4.3, 11.8, 1.3, 1.8, "on-orange")
        for y in (15.4, 17.6):
            p.line([(12 + s * 5.6, y), (12 + s * 10.2, y - .5 + (y - 15.4) * .5)], .8, "on-orange")
    p.shape([(10.6, 14.6), (13.4, 14.6), (12, 16.3)], "on-orange")
    p.line([(9.4, 18), (10.8, 18.6), (12, 17), (13.2, 18.6), (14.6, 18)], .9, "on-orange")


def _avocado(p):
    for r, color in ((0, "green"), (1.7, None), (2.5, "gold")):
        p.oval(12, 15.4, 8 - r, 7.9 - r, color)
        p.oval(12, 7, 4.9 - r, 6 - r, color)
        p.shape([(7.3 + r, 7), (16.7 - r, 7), (19.7 - r, 14), (4.3 + r, 14)], color)
    p.oval(12, 15.6, 3.3, 3.3, "brown")


STICKERS = {  # in the order of the tray, with what each is called
    "heart": "Heart", "star": "Star", "smile": "Smiley", "flower": "Flower", "sun": "Sun", "rainbow": "Rainbow", "rain": "Rain",
    "check": "Done", "alert": "Important", "coffee": "Coffee", "pizza": "Pizza", "icecream": "Ice cream", "avocado": "Avocado",
    "cake": "Cake", "present": "Present", "balloon": "Balloon", "burst": "Fireworks", "music": "Music", "movie": "Movie", "book": "Book",
    "camera": "Camera", "plane": "Trip", "suitcase": "Suitcase", "car": "Car", "house": "Home", "basket": "Shopping", "wash": "Cleaning",
    "plant": "Plant", "paw": "Paw", "cat": "Cat", "dumbbell": "Workout", "pill": "Medicine", "tooth": "Tooth", "money": "Payday",
    "sleep": "Rest", "moon": "Moon", "leaf": "Leaf", "pumpkin": "Pumpkin", "bat": "Bat", "tree": "Christmas tree", "bauble": "Ornament",
    "lantern": "Lantern", "lamp": "Oil lamp", "egg": "Easter egg", "shamrock": "Shamrock",
}
DRAW = looks.DRAW | {
    "coffee": _coffee, "book": _book, "plane": _plane, "suitcase": _suitcase, "present": _present, "music": _music, "paw": _paw,
    "plant": _plant, "sun": _sun, "rain": _rain, "rainbow": _rainbow, "house": _house, "car": _car, "pizza": _pizza, "icecream": _icecream,
    "dumbbell": _dumbbell, "camera": _camera, "movie": _movie, "check": _check, "alert": _alert, "pill": _pill, "tooth": _tooth,
    "money": _money, "basket": _basket, "wash": _wash, "sleep": _sleep, "smile": _smile, "cat": _cat, "avocado": _avocado,
}
EDGE = .07  # how wide the white edge around a sticker is, as a part of its size
TILTS = (-7, 6, -4)  # degrees, for the first, second and third on a day, so they look put on by hand


class _Pen(Pen):
    """Draws white where the garland has holes. "gone" takes away what's there."""

    def color(self, name):
        return (0, 0, 0, 0) if name == "gone" else (*self.colors[name], 255) if name else (255, 255, 255, 255)


def _moved(image: Image.Image, x: float, y: float) -> Image.Image:
    """Shifted, with nothing coming back in on the other side."""
    moved = Image.new(image.mode, image.size)
    moved.paste(image, (round(x), round(y)))
    return moved


@lru_cache(maxsize=512)
def sticker(name: str, px: int, palette: str = "full", tilt: int = 0) -> Image.Image:
    """A sticker with its white edge, `px` wide and high. It's the same on light and dark paper, since it brings its own white."""
    kind = palettes.PALETTES[palette]
    colors = dict(looks.colors_for(kind, palettes.WHITE, palettes.BLACK)) | {"ink": palettes.BLACK if kind.exact else (52, 46, 52)}
    colors["gray"] = (168, 176, 188) if not kind.exact else min(kind.colors, key=lambda c: abs(c[0] - 170)) if kind.smooth else palettes.BLACK
    for under in ("gold", "orange"):  # a face, say, which would vanish where its color is black too
        colors[f"on-{under}"] = palettes.WHITE if colors[under] == palettes.BLACK else colors["ink"]
    inner = round(px * (1 - 2 * EDGE - .06))
    pen = _Pen(inner, colors)
    DRAW[name](pen)
    size, big = px * FINE, Image.new("RGBA", (px * FINE, px * FINE))
    art = pen.image.rotate(-tilt, Image.Resampling.BICUBIC) if tilt else pen.image
    big.paste(art, ((size - art.width) // 2,) * 2)
    # The edge is the drawing's own shape, moved a little in every direction. At twice the final size, nobody can tell, and it's quick.
    shape = big.getchannel("A").resize((px * 2, px * 2), Image.Resampling.BOX)
    near = shape
    for i in range(40):
        near = ImageChops.lighter(near, _moved(shape, sin(pi * i / 20) * px * 2 * EDGE, cos(pi * i / 20) * px * 2 * EDGE))
    near = near.resize(big.size, Image.Resampling.BILINEAR)
    sheet = Image.new("RGBA", big.size, (255, 255, 255, 0))
    sheet.putalpha(near)
    sheet.alpha_composite(big)
    small = sheet.resize((px, px), Image.Resampling.LANCZOS)
    if not kind.exact:  # a soft shadow, so the white edge shows on white paper too
        shade = small.getchannel("A").filter(ImageFilter.GaussianBlur(px * .018)).point(lambda v: v * 120 // 255)
        under = Image.new("RGBA", small.size, (40, 34, 50, 0))
        under.putalpha(_moved(shade, 0, max(1, px * .012)))
        under.alpha_composite(small)
        small = under
    elif not kind.smooth:
        small.putalpha(small.getchannel("A").point(lambda v: 255 if v >= 128 else 0))
    return small


# Washi tape. A pattern is drawn on a piece that repeats along the tape, as high as the tape is wide.

def _dots(p):
    p.oval(6, 6.5, 3.4, 3.4, "on")
    p.oval(18, 17.5, 3.4, 3.4, "on")


def _stripes(p):
    for x in (-24, 0, 24):
        p.shape([(x, 24), (x + 12, 24), (x + 36, 0), (x + 24, 0)], "on")


def _gingham(p):
    for x, y in ((0, 0), (12, 12)):
        p.shape([(x, y), (x + 11.9, y), (x + 11.9, y + 11.9), (x, y + 11.9)], "on")


def _zigzag(p):
    for y in (4, 16):
        p.line([(-6, y + 12), (0, y + 6), (6, y), (12, y + 6), (18, y), (24, y + 6), (30, y)], 3.6, "on")


TAPES = {  # what each is called, and what draws it. Plain is one color all over.
    "plain": ("Plain", lambda p: p.shape([(-1, -1), (25, -1), (25, 25), (-1, 25)], "on")),
    "stripes": ("Stripes", _stripes), "dots": ("Dots", _dots), "gingham": ("Gingham", _gingham), "zigzag": ("Zigzag", _zigzag),
    "hearts": ("Hearts", lambda p: p.heart(12, 11, 8.6, "on")), "stars": ("Stars", lambda p: p.star(12, 13, 10.4, "on")),
}
TINT = .38  # how much of its color is under the pattern


@lru_cache(maxsize=256)
def pattern(name: str, wide: int, high: int) -> Image.Image:
    """One piece of a pattern, as a mask."""
    pen = Pen(high, {"on": palettes.BLACK})
    TAPES[name][1](pen)
    return pen.image.getchannel("A").resize((wide, high), Image.Resampling.LANCZOS)


def tape_colors(c, hue: str) -> tuple:
    """What a tape is made of on this canvas: under the pattern, the pattern, and a line along its edges, or None."""
    theme, paper = c.theme, c.paper
    if not c.palette.exact:
        color = palettes.fitted("full", theme, hue)
        return tuple(round(p + (h - p) * TINT) for p, h in zip(paper, color)), color, None
    if palettes.can_mix(c.palette_name):
        color = palettes.fitted(c.palette_name, theme, hue)
        return paper, color, color
    if c.palette.smooth:  # grays: as light or dark as the color would be
        r, g, b = palettes.fitted("full", theme, hue)
        gray = min(160, max(64, round(.3 * r + .59 * g + .11 * b)))
        gray = 255 - gray if theme.shade == "dark" and gray < 110 else gray
        return tuple(round(p + (gray - p) * TINT) for p in paper), (gray,) * 3, None
    return paper, c.ink, c.ink


def lay_tape(c, tape: str, x0: float, x1: float, y: float, high: int) -> None:
    """A strip of tape on a canvas, with its ends torn off."""
    name, hue = tape.split()
    under, color, edge = tape_colors(c, hue)
    wide = round(x1 - x0)
    if wide < high or high < 2:
        return
    count = max(1, round(wide / high))
    marks = Image.new("L", (wide, high))
    for i in range(count):
        a, b = round(wide * i / count), round(wide * (i + 1) / count)
        marks.paste(pattern(name, b - a, high), (a, 0))
    strip = Image.new("RGB", (wide, high), under)
    strip.paste(color, (0, 0), marks if c.palette.smooth else marks.point(lambda v: 255 if v >= 128 else 0))
    if edge and high >= 5:
        for at in (0, high - 1):
            strip.paste(edge, (0, at, wide, at + 1))
    k, cut = 4, Image.new("L", (wide * 4, high * 4), 255)
    pen, tear, teeth = ImageDraw.Draw(cut), high * k * .22, 3
    for end in (0, 1):
        points = [(tear if i % 2 else 0, high * k * i / (teeth * 2)) for i in range(teeth * 2 + 1)]
        outside = [(-1, -1), *points, (-1, high * k + 1)]
        pen.polygon([(wide * k - x, y) if end else (x, y) for x, y in outside], fill=0)
    cut = cut.resize((wide, high), Image.Resampling.BOX)
    c.image.paste(strip, (round(x0), round(y)), cut if c.palette.smooth else cut.point(lambda v: 255 if v >= 128 else 0))


@lru_cache(maxsize=2 * len(STICKERS) + len(TAPES))
def file(name: str, px: int = 160) -> bytes:
    """A sticker, or a tape's pattern as a mask, as the site's pages show it. Cards (cards.py) print bigger stickers."""
    buffer = io.BytesIO()
    if name in STICKERS:
        image = sticker(name, px)
        if px <= 160:  # fewer colors leave a faint haze, which shows on a big one
            image = image.quantize(128, method=Image.Quantize.FASTOCTREE)
    else:
        image = Image.new("LA", (48, 48))
        image.putalpha(pattern(name, 48, 48))
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def read(stickers: str, tape: str) -> Day:
    """What a page sent for a day. Raises ValueError if that isn't something there is."""
    names = tuple(stickers.split())
    name, _, hue = tape.partition(" ")
    if len(names) > MOST or len(set(names)) != len(names) or not set(names) <= STICKERS.keys():
        raise ValueError("stickers")
    if tape and not (name in TAPES and hue in palettes.HUES):
        raise ValueError("tape")
    return Day(names, tape)


class Decor:
    def __init__(self, db):
        self.db = db

    def any(self) -> bool:
        with self.db() as db:
            return db.execute("SELECT 1 FROM decor LIMIT 1").fetchone() is not None

    def between(self, first: date, last: date) -> dict[date, Day]:
        """The decorated days. One that only has something from a newer version of the site is skipped, not a problem."""
        with self.db() as db:
            rows = [tuple(r) for r in db.execute("SELECT day, stickers, tape FROM decor WHERE day BETWEEN ? AND ? ORDER BY day", (str(first), str(last)))]
        found = {}
        for day, stickers, tape in rows:
            try:
                found[date.fromisoformat(day)] = read(stickers, tape)
            except ValueError:
                continue
        return found

    def save(self, day: date, what: Day) -> None:
        with self.db() as db:
            if what == Day():
                db.execute("DELETE FROM decor WHERE day = ?", (str(day),))
            else:
                db.execute("INSERT OR REPLACE INTO decor VALUES (?, ?, ?)", (str(day), " ".join(what.stickers), what.tape))
