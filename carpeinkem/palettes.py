"""What each kind of screen can show, and the color themes for it. Templates never name a color directly."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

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


def rgb(color: str) -> RGB:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def to_hex(color: RGB) -> str:
    return "#%02x%02x%02x" % color


def contrast(a: RGB, b: RGB) -> float:
    """How well one color reads on another, from 1 to 21 (the WCAG formula)."""
    def light(color):
        parts = [v / 255 / 12.92 if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4 for v in color]
        return .2126 * parts[0] + .7152 * parts[1] + .0722 * parts[2] + .05

    x, y = light(a), light(b)
    return max(x, y) / min(x, y)


def text_on(fill: RGB) -> RGB:
    return max(WHITE, BLACK, key=lambda c: contrast(c, fill))


@dataclass(frozen=True)
class Theme:
    name: str
    paper: RGB
    ink: RGB
    highlight: RGB  # today
    accents: tuple[RGB, ...]  # one per calendar, repeating. The last one is for holidays.
    light: RGB | None = None  # a pale fill, or None for sparse dots

    @property
    def strong(self) -> RGB:
        """The highlight for words, unless it would be hard to read on this paper."""
        return self.highlight if contrast(self.highlight, self.paper) >= 3 else self.ink

    def mix(self, amount: float) -> RGB:
        """The paper with some of the ink in it."""
        return tuple(round(p + (i - p) * amount) for p, i in zip(self.paper, self.ink))


def _rich(name: str, paper: str, ink: str, highlight: str, *accents: str) -> Theme:
    theme = Theme(name, rgb(paper), rgb(ink), rgb(highlight), tuple(map(rgb, accents)))
    return replace(theme, light=theme.mix(.055))


FULL = {
    "classic": _rich("Classic", "#ffffff", "#111111", "#c80000", "#003cbe", "#c80000", "#00783c", "#f0c800"),
    "ocean": _rich("Ocean", "#f0f8fc", "#0b2a3c", "#00658f", "#00658f", "#c93f53", "#2a7a66", "#edae49"),
    "garden": _rich("Garden", "#f5f8ec", "#1f2d1c", "#2f6b3a", "#2f6b3a", "#b5482a", "#5b5ea6", "#d9a514"),
    "sunny": _rich("Sunny", "#fff4cc", "#33260a", "#c0400c", "#c0400c", "#1d5fa8", "#3f7a2a", "#e0a100"),
    "rose": _rich("Rose", "#fff1f4", "#3d1522", "#b3245a", "#b3245a", "#5a4fb0", "#2b7a78", "#e39b2d"),
    "lavender": _rich("Lavender", "#f6f2fe", "#2a2140", "#6b45b8", "#6b45b8", "#c03a66", "#2a7f86", "#d9a21b"),
    "old-paper": _rich("Old paper", "#f5ecd9", "#3b2a1a", "#8f3b1b", "#8f3b1b", "#3d5f7d", "#5a672b", "#c58a1e"),
    "blueprint": _rich("Blueprint", "#12355b", "#f2f7fc", "#ffd84d", "#ffd84d", "#ff9e8a", "#8fe0b0", "#9fd0ff"),
    "night": _rich("Night", "#14161a", "#f1f1ee", "#ffb347", "#7fb2ff", "#ff8f87", "#7fd6a0", "#ffd166"),
}
COLOR6 = {
    "ocean": Theme("Ocean", WHITE, BLACK, BLUE, (BLUE, GREEN, RED, YELLOW)),
    "garden": Theme("Garden", WHITE, BLACK, GREEN, (GREEN, BLUE, RED, YELLOW)),
    "sunny": Theme("Sunny", YELLOW, BLACK, RED, (RED, BLUE, GREEN, BLACK)),
    "night": Theme("Night", BLACK, WHITE, YELLOW, (YELLOW, RED, GREEN, WHITE)),
}
SIX_NAMES = {"Black": BLACK, "White": WHITE, "Red": RED, "Yellow": YELLOW, "Blue": BLUE, "Green": GREEN}
OWN_COLORS = ("paper", "highlight", "c0", "c1", "c2", "c3")  # what someone picks for a theme of their own


def themes(palette: str) -> dict[str, Theme]:
    """The ready-made themes a kind of screen can show. Classic is always first."""
    if palette == "full":
        return FULL
    p = PALETTES[palette]
    classic = Theme("Classic", WHITE, BLACK, RED if RED in p.colors else BLACK, p.accents, p.light)
    if palette == "color6":
        return {"classic": classic} | COLOR6
    grays = [c for c in p.colors if len(set(c)) == 1]
    lighter = tuple(c for c in reversed(grays) if c[0] > 100)  # the ones that show up on black
    night = Theme("Night", BLACK, WHITE, WHITE, lighter[::3][:3] or (WHITE,), grays[2] if len(grays) > 4 else None)
    return {"classic": classic, "night": night}


def can_mix(palette: str) -> bool:
    """Whether this screen has enough colors for someone to make their own theme."""
    return palette in ("full", "color6")


def own_theme(palette: str, colors: dict[str, str]) -> Theme:
    """Someone's own theme. The text color is picked for them, so it can always be read."""
    start = themes(palette)["classic"]
    given = {k: rgb(v) for k, v in colors.items() if k in OWN_COLORS and re.fullmatch("#[0-9a-f]{6}", str(v))}
    if palette != "full":  # the nearest color the panel has
        given = {k: min(PALETTES[palette].colors, key=lambda c: sum((x - y) ** 2 for x, y in zip(c, v))) for k, v in given.items()}
    paper = given.get("paper", start.paper)
    accents = tuple(given.get(f"c{i}", c) for i, c in enumerate(start.accents))
    theme = Theme("Your own", paper, text_on(paper), given.get("highlight", start.highlight), accents)
    return replace(theme, light=theme.mix(.055)) if palette == "full" else theme


def colors_of(theme: Theme) -> dict[str, str]:
    """A theme as the colors someone could have picked, to start their own from."""
    values = (theme.paper, theme.highlight, *theme.accents)
    return {k: to_hex(v) for k, v in zip(OWN_COLORS, values)}


def pick_theme(palette: str, name: str = "classic", own: dict[str, str] | None = None) -> Theme:
    """The theme with this name, or Classic if this screen can't show it."""
    if name == "own" and can_mix(palette):
        return own_theme(palette, own or {})
    ready = themes(palette)
    return ready.get(name, ready["classic"])
