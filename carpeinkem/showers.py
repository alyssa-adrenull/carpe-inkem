"""What fills the page when something is finished: confetti, or what someone picked in place of it on the Look page.

Special days have their own, such as balloons on a birthday and snow at Christmas. Which day gets which is in looks.py, next to
what hangs on the garland. web/_confetti.html moves it all. To add one, give it a line in SHOWERS, and a drawing if it needs one.
"""
from __future__ import annotations

import io
from functools import lru_cache
from math import cos, pi, sin

from PIL import Image

from . import looks


def _flake(p):
    for i in range(6):
        a = pi * i / 3
        at = lambda far, side=0.0: (12 + sin(a) * far + cos(a) * side, 12 - cos(a) * far + sin(a) * side)
        p.line([(12, 12), at(10.8)], 1.7, "ice")
        p.line([at(9.6, -2.9), at(6.6), at(9.6, 2.9)], 1.5, "ice")


def _paper(p):  # plain confetti, for its picture on the Look page
    for x, y, turn, color in ((6, 5, .5, "red"), (16, 4, -.7, "gold"), (11, 11.5, .2, "blue"), (19.5, 12, .9, "green"), (4.5, 15, -.4, "purple"), (13, 19.5, -1, "pink"), (20, 20, .3, "red")):
        c, s = cos(turn), sin(turn)
        p.shape([(x + a * c - b * s, y + a * s + b * c) for a, b in ((-2.8, -1.8), (2.8, -1.8), (2.8, 1.8), (-2.8, 1.8))], color)


def _petal(p):
    turns = [pi * i / 30 for i in range(60)]  # an egg, with a small notch at its wide end
    p.shape([(12 + 8.2 * sin(t) * (1 + .22 * cos(t)), 12 - 10.5 * cos(t) + 3.4 * max(0, 1 - abs(sin(t)) * 4) * (cos(t) > 0)) for t in turns], "pink")
    p.line([(12, 12), (12, 19)], .9, "white")


def _face(p, color):
    """The eyes, nose and mouth of a cat or a dog, around the middle of its head."""
    for x in (8.2, 15.8):
        p.oval(x, 12.2, 1.5, 1.9, "dark")
        p.oval(x + .5, 11.5, .5, .5, "white")
    p.shape([(10.5, 15), (13.5, 15), (12, 16.8)], color)
    p.line([(9.6, 18), (10.9, 18.6), (12, 17.2), (13.1, 18.6), (14.4, 18)], .8, "dark")


def _cat(p):
    for side in (1, -1):
        at = lambda x, y: (12 + side * x, y)
        p.shape([at(9.3, 1.5), at(1.5, 6.5), at(9.6, 13)], "orange")
        p.shape([at(7.9, 4.3), at(4.2, 6.9), at(8.2, 9.5)], "pink")
    p.oval(12, 14, 9.8, 8.8, "orange")
    for side in (1, -1):
        for y, up in ((15.2, -.7), (17.4, .5)):
            p.line([(12 + side * 6, y), (12 + side * 11.4, y + up)], .7, "dark")
    _face(p, "pink")


def _dog(p):
    p.oval(12, 13, 8.8, 9.2, "brown")
    p.oval(12, 17, 4.8, 4.4, "cream")
    for side in (1, -1):
        p.shape([(12 + side * x, y) for x, y in ((5, 4.5), (8.5, 4), (11.3, 9), (11.6, 15.5), (9.3, 17.6), (7.6, 14.5), (7.2, 9))], "bark")
    _face(p, "dark")


def _bubble(p):
    p.oval(12, 12, 10.5, 10.5, "ice")
    p.oval(12, 12, 9.2, 9.2)
    p.line([(5.6, 11), (6.6, 8), (9, 5.8)], 1.6, "ice")
    p.oval(16.5, 16.5, 1.2, 1.2, "pink")


def _butterfly(p):
    for side in (1, -1):
        at = lambda x, y: (12 + side * x, y)
        p.shape([at(x, y) for x, y in ((.5, 11), (3, 5.5), (7.5, 2.5), (11, 4), (10.8, 9), (8, 12.8), (.5, 13.5))], "blue")
        p.shape([at(x, y) for x, y in ((.5, 12.5), (7, 13.4), (9.2, 16.6), (7.6, 20.6), (4.4, 20.8), (1.6, 17.6))], "blue")
        p.oval(*at(7.6, 6.9), 1.7, 1.7, "white")
        p.oval(*at(5.9, 16.9), 1.3, 1.3, "white")
        p.line([at(.3, 7), at(1.6, 4), at(3.2, 2.6)], .7, "bark")
    p.line([(12, 7.5), (12, 18.5)], 1.8, "bark")


def _drop(p):
    p.oval(12, 15.3, 7.6, 7.6, "blue")
    p.shape([(12, 1), (14.6, 5.6), (18.2, 10.8), (19.3, 13.5), (4.7, 13.5), (5.8, 10.8), (9.4, 5.6)], "blue")
    p.line([(7.8, 15), (8.5, 17.8), (10.6, 19.6)], 1.3, "white")


DRAW = looks.DRAW | {"flake": _flake, "paper": _paper, "petal": _petal, "cat": _cat, "dog": _dog, "bubble": _bubble, "butterfly": _butterfly, "drop": _drop}
COLORS = looks.COLORS | {
    "ice": (126, 182, 228),  # dark enough for white paper, and light enough for black
    "gray": (134, 138, 150), "tan": (205, 160, 104), "cream": (246, 228, 200), "bark": (104, 70, 44), "dark": (38, 34, 40), "white": (255, 255, 255),
}
# The color in each drawing that the ones below can swap for another.
MAIN = {"balloon": "blue", "heart": "red", "flower": "pink", "lantern": "red", "shamrock": "green", "egg": "blue", "tie": "blue",
        "star": "gold", "moon": "gold", "bat": "purple", "leaf": "orange", "flake": "ice",
        "burst": "blue", "paper": "red", "petal": "pink", "cat": "orange", "dog": "brown", "bubble": "ice", "butterfly": "blue", "drop": "blue"}
CONFETTI = "confetti"  # what someone has until they pick something else, which needs no pictures
AMOUNTS = {"full": 1, "little": .35}  # how much of it falls, next to the usual
# What someone can call it, how it moves (see _confetti.html), and the drawings in it, each with its color.
SHOWERS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "twinkles": ("Stars", "fall", ("star-gold", "star-pink", "star-blue", "star-purple")),
    "petals": ("Petals", "drift", ("petal-pink", "petal-red", "petal-purple")),
    "cats": ("Cats", "fall", ("cat-orange", "cat-gray", "cat-tan")),
    "dogs": ("Dogs", "fall", ("dog-brown", "dog-tan", "dog-gray")),
    "butterflies": ("Butterflies", "fly", ("butterfly-blue", "butterfly-orange", "butterfly-purple", "butterfly-pink")),
    "bubbles": ("Bubbles", "rise", ("bubble-ice",)),
    "ink": ("Ink drops", "fall", ("drop-blue", "drop-purple", "drop-red", "drop-green")),
    "fireworks": ("Fireworks", "burst", ()),
    "hearts": ("Hearts", "fall", ("heart-red", "heart-pink")),
    "shamrocks": ("Shamrocks", "fall", ("shamrock-green",)),
    "eggs": ("Easter eggs", "fall", ("egg-blue", "egg-pink", "egg-purple", "egg-green", "egg-orange")),
    "flowers": ("Flowers", "fall", ("flower-pink", "flower-purple", "flower-red", "flower-blue")),
    "ties": ("Ties", "fall", ("tie-blue", "tie-red", "tie-green", "tie-purple", "star-gold")),
    "stars": ("Moons and stars", "fall", ("moon-gold", "star-gold", "star-blue")),
    "lanterns": ("Lanterns", "rise", ("lantern-red", "lantern-orange")),
    "bats": ("Bats", "fly", ("bat-purple", "bat-brown")),
    "leaves": ("Fall leaves", "fall", ("leaf-orange", "leaf-red", "leaf-gold", "leaf-brown")),
    "snow": ("Snow", "snow", ("flake-ice",)),
    "balloons": ("Balloons", "rise", ("balloon-red", "balloon-blue", "balloon-gold", "balloon-green", "balloon-purple", "balloon-pink")),
}
NAMES = (CONFETTI, *SHOWERS)  # all that can be picked
ICONS = {name: pictures[0] for name, (*_, pictures) in SHOWERS.items() if pictures} | {"fireworks": "burst-blue", CONFETTI: "paper-red"}
PICTURES = {picture for *_, pictures in SHOWERS.values() for picture in pictures} | set(ICONS.values())


@lru_cache(maxsize=len(PICTURES))
def file(picture: str) -> bytes:
    """One of PICTURES, as a PNG."""
    kind, color = picture.split("-")
    pen = looks.Pen(128, COLORS | {MAIN[kind]: COLORS[color]})
    DRAW[kind](pen)
    buffer = io.BytesIO()
    pen.image.resize((128, 128), Image.Resampling.LANCZOS).save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def for_page(names, address) -> list[dict]:
    """What _confetti.html needs to show these, which is nothing for confetti. `address` gives the one for a picture."""
    return [{"move": move, "pictures": [address(p) for p in pictures]} for _, move, pictures in (SHOWERS[n] for n in names if n in SHOWERS)]
