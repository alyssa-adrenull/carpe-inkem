"""What fills the page on a special day in place of plain confetti, such as balloons on a birthday and snow at Christmas.

Which day gets which is in looks.py, next to what hangs on the garland. web/_confetti.html moves it all.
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


DRAW = looks.DRAW | {"flake": _flake}
COLORS = looks.COLORS | {"ice": (126, 182, 228)}  # dark enough for white paper, and light enough for black
# The color in each drawing that the ones below can swap for another.
MAIN = {"balloon": "blue", "heart": "red", "flower": "pink", "lantern": "red", "shamrock": "green", "egg": "blue", "tie": "blue",
        "star": "gold", "moon": "gold", "bat": "purple", "leaf": "orange", "flake": "ice"}
# What someone can call it, how it moves (see _confetti.html), and the drawings in it, each with its color.
SHOWERS: dict[str, tuple[str, str, tuple[str, ...]]] = {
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
PICTURES = {picture for *_, pictures in SHOWERS.values() for picture in pictures}


@lru_cache(maxsize=len(PICTURES))
def file(picture: str) -> bytes:
    """One of PICTURES, as a PNG."""
    kind, color = picture.split("-")
    pen = looks.Pen(128, COLORS | {MAIN[kind]: COLORS[color]})
    DRAW[kind](pen)
    buffer = io.BytesIO()
    pen.image.resize((128, 128), Image.Resampling.LANCZOS).save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def for_page(names: tuple[str, ...], address) -> list[dict]:
    """What _confetti.html needs to show these. `address` gives the one for a picture."""
    return [{"move": move, "pictures": [address(p) for p in pictures]} for _, move, pictures in (SHOWERS[n] for n in names)]
