"""What each kind of screen can show. Templates never name a color directly."""
from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[int, int, int]
BLACK, WHITE = (0, 0, 0), (255, 255, 255)
RED, YELLOW, BLUE, GREEN = (200, 0, 0), (240, 200, 0), (0, 60, 190), (0, 120, 60)


@dataclass(frozen=True)
class Palette:
    colors: tuple[RGB, ...]
    accents: tuple[RGB, ...] = (BLACK,)  # one per calendar, repeating
    light: RGB | None = None  # a pale fill, if the panel has one
    smooth: bool = False  # enough grays for smooth text edges
    exact: bool = True  # False for screens that show any color, so nothing is snapped


def _grays(n: int) -> tuple[RGB, ...]:
    return tuple((round(255 * i / (n - 1)),) * 3 for i in range(n))


PALETTES = {
    "bw": Palette((BLACK, WHITE)),
    "gray4": Palette(_grays(4), (BLACK, (85,) * 3), (170,) * 3, True),
    "gray16": Palette(_grays(16), (BLACK, (85,) * 3, (136,) * 3), (221,) * 3, True),
    "bwr": Palette((BLACK, WHITE, RED), (RED, BLACK)),
    "bwy": Palette((BLACK, WHITE, YELLOW), (YELLOW, BLACK)),
    "bwry": Palette((BLACK, WHITE, RED, YELLOW), (RED, YELLOW, BLACK)),
    "color6": Palette((BLACK, WHITE, RED, YELLOW, BLUE, GREEN), (BLUE, RED, GREEN, YELLOW)),
    # Tablets, monitors and TVs.
    "full": Palette((BLACK, WHITE, RED, YELLOW, BLUE, GREEN), (BLUE, RED, GREEN, YELLOW), (242, 242, 240), True, False),
}


def text_on(fill: RGB) -> RGB:
    r, g, b = fill
    return WHITE if 0.299 * r + 0.587 * g + 0.114 * b < 140 else BLACK
