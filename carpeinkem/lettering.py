"""The fonts people can pick for the site, their screens and what they print."""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

FILES = Path(__file__).parent / "fonts"
WEIGHTS = {"regular": (400, "Regular"), "semibold": (600, "SemiBold"), "bold": (700, "Bold")}


@dataclass(frozen=True)
class Font:
    name: str  # on the Look page
    about: str
    family: str  # in CSS, and how its files start
    kind: str = "ttf"

    def file(self, weight: str) -> str:
        return f"{self.family}-{WEIGHTS[weight][1]}.{self.kind}"

    @property
    def files(self) -> list[tuple[int, str]]:
        """Each weight as CSS counts it, with its file for web pages: the same one, packed to about a third of the size."""
        return [(number, Path(self.file(weight)).stem + ".woff2") for weight, (number, _) in WEIGHTS.items()]


# fonts/build.py makes the files, all as big as Inter's. What a font has no letter for is written in Inter.
FONTS = {
    "inter": Font("Inter", "Clean and simple", "Inter", "otf"),
    "nunito": Font("Nunito", "Round and friendly", "Nunito"),
    "atkinson": Font("Atkinson Hyperlegible", "Made to be easy to read", "Atkinson"),
    "literata": Font("Literata", "Like a good book", "Literata"),
    "fraunces": Font("Fraunces", "Old-fashioned, with curls", "Fraunces"),
    "playpen": Font("Playpen Sans", "Neat handwriting", "Playpen"),
    "caveat": Font("Caveat", "Quick handwriting", "Caveat"),
    "courier": Font("Courier Prime", "A typewriter", "Courier"),
}
USUAL = "inter"
SERVED = {file for one in FONTS.values() for weight, (_, packed) in zip(WEIGHTS, one.files) for file in (one.file(weight), packed)}  # displays use the first kind


def get(key: str) -> Font:
    return FONTS.get(key, FONTS[USUAL])


@lru_cache(maxsize=512)
def load(key: str, weight: str, px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FILES / get(key).file(weight)), px)


@lru_cache(maxsize=None)
def letters(key: str) -> frozenset[str]:
    """Every character a font has, as build.py noted them."""
    spans = json.loads((FILES / "letters.json").read_text())[get(key).family]
    return frozenset(chr(c) for first, last in spans for c in range(first, last + 1))


def pieces(key: str, text: str) -> list[tuple[str, str]]:
    """Text in pieces, each with the font to write it in: the one that was picked, or the usual one for letters it doesn't have."""
    if get(key) is FONTS[USUAL] or letters(key).issuperset(text):
        return [(key, text)]
    found = []
    for c in text:
        one = key if c in letters(key) else USUAL
        if found and found[-1][0] == one:
            found[-1] = (one, found[-1][1] + c)
        else:
            found.append((one, c))
    return found
