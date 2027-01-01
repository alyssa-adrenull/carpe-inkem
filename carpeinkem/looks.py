"""Dressing the calendar up: which holidays and birthdays it does that for, and the garland along the top."""
from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from math import cos, pi, sin

from PIL import Image, ImageDraw

from . import holidays
from .languages import USUAL, say
from .palettes import BLUE, GREEN, RED, RGB, YELLOW, contrast

# The names a holiday goes by in the lists of different countries, what hangs on the garland, what takes the place
# of confetti (a name from showers.py), the words, and how many days early the garland goes up. Only happy days belong here: a day
# of mourning or remembrance stays plain. {} is the holiday's name.
OCCASIONS = (
    (r"New Year's Eve", ("burst", "star"), "fireworks", "Happy New Year's Eve!", 0),
    (r"New Year's Day", ("burst", "star"), "fireworks", "Happy New Year!", 0),
    (r"(Chinese|Lunar|Korean|Vietnamese) New Year('s Day)?( \(Spring Festival\))?", ("lantern", "flower"), "lanterns", "Happy Lunar New Year!", 0),
    (r"Valentine's Day", ("heart", "flower"), "hearts", "Happy {}!", 0),
    (r"Saint Patrick's Day", ("shamrock", "star"), "shamrocks", "Happy St. Patrick's Day!", 0),
    (r"Nowruz( Day)?|Holi", ("flower", "star"), "flowers", "Happy {}!", 0),
    (r"((Catholic|Orthodox|Coptic|Gregorian|Julian) )?Easter( Sunday| Monday)?", ("egg", "flower"), "eggs", "Happy Easter!", 0),
    (r"(National )?Mother's Day", ("flower", "heart"), "flowers", "Happy Mother's Day!", 0),
    (r"(National )?Father's Day", ("tie", "star"), "ties", "Happy Father's Day!", 0),
    (r"Juneteenth( National Independence Day)?", ("star", "burst"), "fireworks", "Happy Juneteenth!", 0),
    (r"(Independence|National|National Independence|Republic|Canada) Day", ("burst", "star"), "fireworks", "Happy {}!", 0),
    (r"Eid al-(Fitr|Adha)( Holiday)?", ("moon", "lantern"), "stars", "Eid Mubarak!", 0),
    (r"Diwali|Deepavali", ("lamp", "burst"), "fireworks", "Happy {}!", 0),
    (r"Halloween", ("pumpkin", "bat"), "bats", "Happy {}!", 7),
    (r"Thanksgiving( Day)?", ("leaf", "pumpkin"), "leaves", "Happy Thanksgiving!", 0),
    (r"((Catholic|Orthodox|Coptic) )?Christmas( Day)?", ("tree", "bauble"), "snow", "Merry Christmas!", 7),
    (r"Christmas Eve|Second Day of Christmas", ("tree", "bauble"), "snow", "Merry Christmas!", 0),
)
BIG_DAYS = {  # by the kinds in store.BIG_DAYS
    "birthday": (("cake", "balloon"), "balloons", "Happy birthday"),
    "anniversary": (("heart", "star"), "hearts", "Happy anniversary"),
    "wedding": (("heart", "flower"), "flowers", "Happy wedding day"),
}


@dataclass(frozen=True)
class Dress:
    motifs: tuple[str, ...]
    greeting: str = ""  # empty in the days before
    showers: tuple[str, ...] = ()  # the same


def for_day(day: date, country: str, big_days: list[tuple[str, str]]) -> Dress | None:
    """How to dress up on this day, if at all. `big_days` are the ones today: a kind, and a name or nothing."""
    motifs, words, showers = [], [], []
    for kind, (hung, shower, greeting) in BIG_DAYS.items():
        found = [name for k, name in big_days if k == kind]
        if found:
            named = [n for n in found if n]
            names = f" {say('and')} ".join(filter(None, (", ".join(named[:-1]), *named[-1:])))
            motifs += hung
            showers.append(shower)
            words.append(say(f"{greeting}, {names}!" if names else f"{greeting}!"))
    coming = holidays.between(country, day, day + timedelta(1 + max(early for *_, early in OCCASIONS)), USUAL)
    for pattern, hung, shower, greeting, early in OCCASIONS:
        for e in coming:
            name = e.title.removesuffix(" (estimated)")
            if (e.first_day - day).days <= early and re.fullmatch(pattern, name):
                motifs += hung
                if e.first_day == day:
                    showers.append(shower)
                    words.append(say(greeting.format(name)))
                break
    return Dress(tuple(dict.fromkeys(motifs)), " ".join(dict.fromkeys(words)), tuple(dict.fromkeys(showers))) if motifs else None


# What hangs on the garland. Each is drawn on a 24 by 24 grid, from the top middle down. None cuts a hole.

COLORS: dict[str, RGB] = {
    "red": (208, 49, 45), "green": (46, 139, 74), "gold": (226, 160, 28), "orange": (232, 118, 43), "purple": (128, 84, 184),
    "blue": (47, 111, 196), "pink": (229, 107, 154), "brown": (146, 98, 58),
}
SIX = {"red": RED, "green": GREEN, "gold": YELLOW, "orange": RED, "purple": BLUE, "blue": BLUE, "pink": RED}
PALE = ("gold", "orange", "pink")  # drawn in gray where there is some, and everything else in the color of the text
FINE = 8  # how much larger it's drawn, before it's scaled down


class Pen:
    def __init__(self, px: int, colors: dict[str, RGB]):
        self.n, self.colors = px * FINE / 24, colors
        self.image = Image.new("RGBA", (px * FINE, px * FINE))
        self.d = ImageDraw.Draw(self.image)

    def color(self, name):
        return (*self.colors[name], 255) if name else (0, 0, 0, 0)

    def oval(self, x, y, rx, ry, color=None):
        n = self.n
        self.d.ellipse(((x - rx) * n, (y - ry) * n, (x + rx) * n, (y + ry) * n), fill=self.color(color))

    def shape(self, points, color=None):
        self.d.polygon([(x * self.n, y * self.n) for x, y in points], fill=self.color(color))

    def line(self, points, width, color=None):
        self.d.line([(x * self.n, y * self.n) for x, y in points], fill=self.color(color), width=round(width * self.n), joint="curve")
        for x, y in points:
            self.oval(x, y, width / 2, width / 2, color)

    def star(self, x, y, r, color=None, points=5):
        self.shape([(x + sin(pi * i / points) * (r if i % 2 == 0 else r * .45), y - cos(pi * i / points) * (r if i % 2 == 0 else r * .45))
                    for i in range(points * 2)], color)

    def heart(self, x, y, r, color=None, turn=0.0):
        """Its point is at the bottom, or turned clockwise around x, y."""
        curve = [(16 * sin(t) ** 3, -(13 * cos(t) - 5 * cos(2 * t) - 2 * cos(3 * t) - cos(4 * t))) for t in (2 * pi * i / 40 for i in range(40))]
        self.shape([(x + (a * cos(turn) - b * sin(turn)) * r / 16, y + (a * sin(turn) + b * cos(turn)) * r / 16) for a, b in curve], color)


def _burst(p):
    for i in range(12):
        a, far = pi * i / 6, 10.5 if i % 2 else 8
        p.line([(12 + sin(a) * 4, 12 - cos(a) * 4), (12 + sin(a) * far, 12 - cos(a) * far)], 1.7, "blue" if i % 2 else "red")
    p.oval(12, 12, 1.8, 1.8, "gold")


def _lantern(p):
    p.line([(12, 0), (12, 3)], 1.2, "gold")
    p.oval(12, 11, 9.5, 7.5, "red")
    p.shape([(7.5, 2.8), (16.5, 2.8), (16.5, 5), (7.5, 5)], "gold")
    p.shape([(7.5, 17), (16.5, 17), (16.5, 19.2), (7.5, 19.2)], "gold")
    for x in (8.6, 15.4):
        p.line([(x, 7), (x + (x - 12) * .3, 11), (x, 15)], 1)
    for x in (10, 12, 14):
        p.line([(x, 19), (x, 23)], 1, "gold")


def _flower(p):
    for i in range(6):
        a = pi * i / 3
        p.oval(12 + sin(a) * 6, 12 - cos(a) * 6, 4.3, 4.3, "pink")
    p.oval(12, 12, 4.3, 4.3)
    p.oval(12, 12, 3.1, 3.1, "gold")


def _shamrock(p):
    p.line([(12, 12), (12.6, 18), (15, 22.5)], 1.9, "green")
    for x, y, turn in ((12, 6.8, 0), (6.6, 13.6, -1.9), (17.4, 13.6, 1.9)):
        p.heart(x, y, 5.4, "green", turn)


def _egg(p):
    p.oval(12, 13.5, 8, 9.5, "blue")
    p.oval(12, 10.5, 6.7, 8.5, "blue")
    p.line([(3, 11), (6, 8.6), (9, 11), (12, 8.6), (15, 11), (18, 8.6), (21, 11)], 1.5)
    for x in (7.5, 12, 16.5):
        p.oval(x, 16, 1.5, 1.5)


def _tie(p):
    p.shape([(8.5, 1), (15.5, 1), (13.8, 6), (10.2, 6)], "blue")
    p.shape([(10.2, 7), (13.8, 7), (17, 18.5), (12, 23.5), (7, 18.5)], "blue")
    for y in (12, 16.5):
        p.line([(6, y + 2), (18, y - 2)], 1.3)


def _moon(p):
    p.oval(11, 12, 10, 10, "gold")
    p.oval(15, 10.5, 8.6, 8.6)
    p.star(16.5, 11, 5, "gold")


def _lamp(p):
    p.shape([(12, 1), (15.2, 7), (14.4, 10.4), (12, 11.8), (9.6, 10.4), (8.8, 7)], "gold")
    p.shape([(1.5, 12.5), (22.5, 12.5), (19, 19), (15.5, 21), (8.5, 21), (5, 19)], "red")
    for x in (7.5, 12, 16.5):
        p.oval(x, 16.3, 1.2, 1.2)


def _pumpkin(p):
    p.line([(12, 6), (13.2, 2)], 2.6, "green")
    for x, r in ((6.7, 5.7), (17.3, 5.7), (12, 5.5)):
        p.oval(x, 13.5, r, 8.5, "orange")
    for x in (8, 16):
        p.shape([(x - 2.2, 13), (x + 2.2, 13), (x, 9.2)])
    p.shape([(5.5, 15), (9, 16.4), (10.5, 15.3), (12, 16.4), (13.5, 15.3), (15, 16.4), (18.5, 15), (16, 18.8), (12, 19.8), (8, 18.8)])


def _bat(p):
    half = [(12, 8.5), (13.2, 8), (14.6, 5), (15.2, 9), (18, 6), (23.7, 7), (22, 11), (21.6, 15.5), (18.5, 13.8), (16.5, 16.5), (14.3, 14.8), (12, 19)]
    p.shape(half + [(24 - x, y) for x, y in reversed(half)], "purple")
    for x in (10.9, 13.1):
        p.oval(x, 10.8, .65, .65)


def _leaf(p):
    half = [(12, 1), (14.6, 6), (17.5, 4.8), (17, 10), (22.5, 9), (20.6, 13.4), (22.2, 15.2), (15.5, 18.6), (12.8, 18.2)]
    p.line([(12, 15), (12, 23)], 1.6, "brown")
    p.shape(half + [(24 - x, y) for x, y in reversed(half)], "orange")
    p.line([(12, 7), (12, 19)], 1)
    p.line([(7.5, 11.5), (12, 15.5), (16.5, 11.5)], 1)


def _tree(p):
    p.shape([(10.4, 19), (13.6, 19), (13.6, 23.5), (10.4, 23.5)], "brown")
    for top, bottom, w in ((3.5, 10, 5), (7.5, 15, 7.2), (12, 20.3, 9.4)):
        p.shape([(12, top), (12 + w, bottom), (12 - w, bottom)], "green")
    p.star(12, 3.6, 3.6, "gold")
    for x, y in ((11, 9.5), (14, 13), (8.8, 14), (12, 17.4), (16.6, 18), (7, 18.3)):
        p.oval(x, y, 1, 1)


def _bauble(p):
    p.shape([(9.8, 2), (14.2, 2), (14.2, 6), (9.8, 6)], "gold")
    p.oval(12, 14, 9, 9, "red")
    p.line([(2, 12), (12, 14.4), (22, 12)], 1.4)
    p.line([(2, 16), (12, 18.4), (22, 16)], 1.4)


def _cake(p):
    p.shape([(12, 0), (13.6, 3.2), (12, 5), (10.4, 3.2)], "gold")
    p.line([(12, 6), (12, 10)], 1.8, "blue")
    p.shape([(5.5, 10), (18.5, 10), (18.5, 15.4), (5.5, 15.4)], "pink")
    p.shape([(2, 16.4), (22, 16.4), (22, 23), (2, 23)], "pink")
    p.line([(2, 19.6), (5.3, 18.4), (8.6, 19.6), (12, 18.4), (15.4, 19.6), (18.7, 18.4), (22, 19.6)], 1.2)


def _balloon(p):
    p.line([(12, 17), (11, 20), (13, 23)], 1, "blue")
    p.oval(12, 9, 7.6, 8.8, "blue")
    p.shape([(12, 16.6), (14.2, 19.6), (9.8, 19.6)], "blue")
    p.line([(8, 8.6), (9.4, 5.2)], 1.5)


DRAW = {"burst": _burst, "star": lambda p: p.star(12, 12.8, 11, "gold"), "heart": lambda p: p.heart(12, 11.5, 10.5, "red"),
        "lantern": _lantern, "flower": _flower, "shamrock": _shamrock, "egg": _egg, "tie": _tie, "moon": _moon, "lamp": _lamp,
        "pumpkin": _pumpkin, "bat": _bat, "leaf": _leaf, "tree": _tree, "bauble": _bauble, "cake": _cake, "balloon": _balloon}


@lru_cache(maxsize=64)
def motif(kind: str, px: int, colors: tuple[tuple[str, RGB], ...], smooth: bool = True) -> Image.Image:
    pen = Pen(px, dict(colors))
    DRAW[kind](pen)
    small = pen.image.resize((px, px), Image.Resampling.LANCZOS)
    if not smooth:
        small.putalpha(small.getchannel("A").point(lambda v: 255 if v >= 128 else 0))
    return small


def colors_for(palette, paper: RGB, ink: RGB) -> tuple[tuple[str, RGB], ...]:
    """The motifs' colors, as this screen can show them on this paper."""
    if not palette.exact:
        def show(color):  # with some of the text's color in it, if it would hardly show up otherwise
            steps = (tuple(round(c + (i - c) * n / 10) for c, i in zip(color, ink)) for n in range(11))
            return next((c for c in steps if contrast(c, paper) >= 1.9), ink)
        return tuple((name, show(c)) for name, c in COLORS.items())
    if any(len(set(c)) > 1 for c in palette.colors):
        shown = {name: c for name, c in SIX.items() if c in palette.colors and c != paper}
    else:
        middle = min(palette.colors, key=lambda c: abs(c[0] - 136))
        shown = {name: middle for name in PALE} if len(palette.colors) > 2 else {}
    return tuple((name, shown.get(name, ink)) for name in COLORS)


HIGH, SPACE, SIZE = 32, 34, 21  # of the garland, between what hangs on it, and of each of those


def draw(c, dress: Dress) -> None:
    """The garland along the top of a canvas, HIGH units tall, with the greeting in the middle."""
    u, px, smooth = c.u, c.u(SIZE), c.palette.smooth
    colors = colors_for(c.palette, c.paper, c.ink)
    string = c.ink if c.palette.exact else c.theme.mix(.45)

    def garland(x0, x1, backward=False):
        n = max(1, round((x1 - x0) / u(SPACE)))
        step = (x1 - x0) / n
        for i in range(n):
            x, sag = x0 + i * step, u(5)
            c.draw.line([(x + step * t / 12, u(1) + sag * 4 * (t / 12) * (1 - t / 12)) for t in range(13)], fill=string, width=u(1))
            hung = dress.motifs[(n - 1 - i if backward else i) % len(dress.motifs)]
            one = motif(hung, px, colors, smooth)
            c.image.paste(one, (round(x + (step - px) / 2), u(6)), one)

    if not dress.greeting:
        garland(0, c.w)
        return
    most = c.w - 2 * u(SPACE + 12)
    size = c.size_for(dress.greeting, 16, most, 10)
    text = c.fit(dress.greeting, size, "bold", most)
    side = (c.w - c.width(text, size, "bold")) / 2 - u(12)
    garland(0, side)
    garland(c.w - side, c.w, True)
    c.text(c.w / 2, u(HIGH / 2 + 2), text, size, "bold", c.strong, "mm")


@lru_cache(maxsize=32)
def tile(motifs: tuple[str, ...], palette, paper: RGB, ink: RGB) -> str:
    """A piece of garland for a page to repeat, as an address for an image. It's drawn at three times its size."""
    k, colors = 3, colors_for(palette, paper, ink)
    image = Image.new("RGBA", (SPACE * k * len(motifs), HIGH * k))
    pen = ImageDraw.Draw(image)
    for i, kind in enumerate(motifs):
        x = i * SPACE * k
        pen.line([(x + SPACE * k * t / 12, k + 5 * k * 4 * (t / 12) * (1 - t / 12)) for t in range(13)], fill=(136, 136, 136, 255), width=k)
        one = motif(kind, SIZE * k, colors)
        image.alpha_composite(one, (x + (SPACE - SIZE) * k // 2, 6 * k))
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
