"""What each kind of screen can show, and the color themes for it. Templates never name a color directly."""
from __future__ import annotations

import colorsys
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
    calendars: tuple[RGB, ...] = ()  # the color of each of someone's calendars, or empty to go by the accents
    hues: tuple[RGB, ...] = ()  # what each of HUES looks like in it, or empty for whatever Classic makes of them

    @property
    def strong(self) -> RGB:
        """The highlight for words, unless it would be hard to read on this paper."""
        return self.highlight if contrast(self.highlight, self.paper) >= 3 else self.ink

    @property
    def shade(self) -> str:
        return "light" if text_on(self.paper) == BLACK else "dark"

    def mix(self, amount: float) -> RGB:
        """The paper with some of the ink in it."""
        return tuple(round(p + (i - p) * amount) for p, i in zip(self.paper, self.ink))


def _rich(name: str, paper: str, ink: str, highlight: str, *accents: str) -> Theme:
    theme = Theme(name, rgb(paper), rgb(ink), rgb(highlight), tuple(map(rgb, accents)))
    return replace(theme, light=theme.mix(.055))


SHADES = {"light": "Light", "dark": "Dark"}
# Every theme comes in both, under the same names. Each color keeps its hue, so it's clearly the same theme.
FULL = {
    "light": {
        "classic": _rich("Classic", "#ffffff", "#111111", "#c80000", "#003cbe", "#c80000", "#00783c", "#f0c800"),
        "ocean": _rich("Ocean", "#f0f8fc", "#0b2a3c", "#00658f", "#00658f", "#c93f53", "#2a7a66", "#edae49"),
        "garden": _rich("Garden", "#f5f8ec", "#1f2d1c", "#2f6b3a", "#2f6b3a", "#b5482a", "#5b5ea6", "#d9a514"),
        "sunny": _rich("Sunny", "#fff4cc", "#33260a", "#c0400c", "#c0400c", "#1d5fa8", "#3f7a2a", "#e0a100"),
        "rose": _rich("Rose", "#fff1f4", "#3d1522", "#b3245a", "#b3245a", "#5a4fb0", "#2b7a78", "#e39b2d"),
        "lavender": _rich("Lavender", "#f6f2fe", "#2a2140", "#6b45b8", "#6b45b8", "#c03a66", "#2a7f86", "#d9a21b"),
        "old-paper": _rich("Old paper", "#f5ecd9", "#3b2a1a", "#8f3b1b", "#8f3b1b", "#3d5f7d", "#5a672b", "#c58a1e"),
        "blueprint": _rich("Blueprint", "#eef5fc", "#12355b", "#ffcf33", "#b98900", "#c2452f", "#23794f", "#1f6fb8"),
    },
    "dark": {
        "classic": _rich("Classic", "#14161a", "#f1f1ee", "#ff5c3d", "#7ba4ff", "#ff5c3d", "#4fc585", "#f5d030"),
        "ocean": _rich("Ocean", "#0a202d", "#e4f1f8", "#5cc3ec", "#5cc3ec", "#ff8f9c", "#7ad1b6", "#f2c063"),
        "garden": _rich("Garden", "#152117", "#e8f0dd", "#8ccb8f", "#8ccb8f", "#f09a78", "#b0b4f2", "#e8bd4a"),
        "sunny": _rich("Sunny", "#291e0b", "#fff0c9", "#ff8a4c", "#ff8a4c", "#8bbcf5", "#a5cf86", "#ffd04d"),
        "rose": _rich("Rose", "#2b141d", "#fce8ee", "#ff8fb4", "#ff8fb4", "#b8aefc", "#7fd0cb", "#f0bd63"),
        "lavender": _rich("Lavender", "#1e182e", "#eee9fb", "#b9a0f5", "#b9a0f5", "#f58fb0", "#7ccbd1", "#ebc25a"),
        "old-paper": _rich("Old paper", "#261c12", "#f1e4cb", "#e39a6f", "#e39a6f", "#9bbdd9", "#b5c77f", "#e5b560"),
        "blueprint": _rich("Blueprint", "#12355b", "#f2f7fc", "#ffd84d", "#ffd84d", "#ff9e8a", "#8fe0b0", "#9fd0ff"),
    },
}
# What someone can pick for a calendar. Each theme has its own version of every one, so a pick fits whatever theme it shows in.
HUES = ("red", "orange", "yellow", "green", "teal", "blue", "purple", "pink", "brown", "gray")
_HUES = {
    "light": {
        "classic": "c80000 d9640a f0c800 00783c 00808a 003cbe 6a2fb0 d6337c 7a4a21 6b7076",
        "ocean": "c93f53 d9743a edae49 2a7a66 1795a3 00658f 5f5aa8 c65d92 7d5f4c 5f7480",
        "garden": "b5482a d27a24 d9a514 2f6b3a 2f8577 3a6f9e 5b5ea6 b5527a 73502c 6c7565",
        "sunny": "a81e22 c0400c e0a100 3f7a2a 1f8580 1d5fa8 75489c c9427a 7b5220 75694f",
        "rose": "c2332f d9692f e39b2d 4a7d3f 2b7a78 3567b0 5a4fb0 b3245a 80503a 7c6a70",
        "lavender": "a82a1e cf6c2c d9a21b 3f8052 2a7f86 3c62c4 6b45b8 c03a66 77533f 706a80",
        "old-paper": "8f3b1b b8622a c58a1e 5a672b 3f7a70 3d5f7d 6b4f7d a8536a 6b4a2e 766c5e",
        "blueprint": "c2452f d4702a b98900 23794f 1c8494 1f6fb8 5f52b0 bb4a86 76573f 5f7183",
    },
    "dark": {
        "classic": "ff5c3d ffa04d f5d030 4fc585 4fc9d0 7ba4ff b794ff ff8cc6 c9a27e b4b9c2",
        "ocean": "ff8f9c f7a072 f2c063 7ad1b6 3fb8bd 5cc3ec b3aef5 f3a3cf c4a48c a5b9c4",
        "garden": "f09a78 f0a04b e8bd4a 8ccb8f 74c7b8 8fbfe8 b0b4f2 eba0bf bf9c74 b3bda9",
        "sunny": "ff6b5e ff8a4c ffd04d a5cf86 7fd0c0 8bbcf5 c9adf0 ffa0bd cda26c c4b899",
        "rose": "ff8a7a ffa766 f0bd63 9bd08f 7fd0cb 8fbaf5 b8aefc ff8fb4 cba088 c4b0b7",
        "lavender": "ff8d7d f7a968 ebc25a 90d09b 7ccbd1 8fb2fb b9a0f5 f58fb0 c7a38c b5afc4",
        "old-paper": "e5857a e39a6f e5b560 b5c77f 8cc4b4 9bbdd9 c3a9d6 e3a0b0 c09a76 bdb09b",
        "blueprint": "ff9e8a ffb570 ffd84d 8fe0b0 7fe0e0 9fd0ff cdbcff ffb0d8 d6b596 c3cfdb",
    },
}
FULL = {shade: {name: replace(theme, hues=tuple(rgb("#" + h) for h in _HUES[shade][name].split())) for name, theme in ready.items()}
        for shade, ready in FULL.items()}
COLOR6 = {
    "light": {
        "classic": Theme("Classic", WHITE, BLACK, RED, (BLUE, RED, GREEN, YELLOW)),
        "ocean": Theme("Ocean", WHITE, BLACK, BLUE, (BLUE, GREEN, RED, YELLOW)),
        "garden": Theme("Garden", WHITE, BLACK, GREEN, (GREEN, BLUE, RED, YELLOW)),
        "sunny": Theme("Sunny", YELLOW, BLACK, RED, (RED, BLUE, GREEN, BLACK)),
    },
    "dark": {  # blue hardly shows on black, so it isn't used there
        "classic": Theme("Classic", BLACK, WHITE, RED, (WHITE, RED, GREEN, YELLOW)),
        "ocean": Theme("Ocean", BLUE, WHITE, YELLOW, (YELLOW, WHITE, YELLOW, WHITE)),  # the only two that show on blue
        "garden": Theme("Garden", BLACK, WHITE, GREEN, (GREEN, WHITE, RED, YELLOW)),
        "sunny": Theme("Sunny", BLACK, WHITE, YELLOW, (RED, YELLOW, GREEN, WHITE)),
    },
}
SIX_NAMES = {"Black": BLACK, "White": WHITE, "Red": RED, "Yellow": YELLOW, "Blue": BLUE, "Green": GREEN}
CLASSIC = "Classic"
OWN_COLORS = ("paper", "highlight", "c0", "c1", "c2", "c3")  # what someone picks for a theme of their own


def themes(palette: str, shade: str = "light") -> dict[str, Theme]:
    """The ready-made themes a kind of screen can show, light or dark. Classic is always first."""
    if palette in ("full", "color6"):
        return (FULL if palette == "full" else COLOR6)[shade]
    p = PALETTES[palette]
    if shade == "light":
        return {"classic": Theme(CLASSIC, WHITE, BLACK, RED if RED in p.colors else BLACK, p.accents, p.light)}
    grays = [c for c in p.colors if len(set(c)) == 1]
    lighter = tuple(c for c in reversed(grays) if c[0] > 100)  # the ones that show up on black
    accents = tuple(WHITE if c == BLACK else c for c in p.accents) if len(grays) < len(p.colors) else lighter[::3][:3]
    return {"classic": Theme(CLASSIC, BLACK, WHITE, RED if RED in p.colors else WHITE, accents, grays[2] if len(grays) > 4 else None)}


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


def _toward(color: RGB, paper: RGB, least: float) -> RGB:
    """The same color, lighter or darker until it shows up on this paper."""
    step = .02 if text_on(paper) == WHITE else -.02
    hue, light, vivid = colorsys.rgb_to_hls(*(v / 255 for v in color))
    while contrast(color, paper) < least and 0 < light + step < 1:
        light += step
        color = tuple(round(v * 255) for v in colorsys.hls_to_rgb(hue, light, vivid))
    return color


def other_shade(palette: str, theme: Theme) -> Theme:
    """The dark version of someone's own light theme, or the light version of a dark one."""
    dark = theme.shade == "light"
    if palette == "full":
        hue, _, vivid = colorsys.rgb_to_hls(*(v / 255 for v in theme.paper))
        paper = tuple(round(v * 255) for v in colorsys.hls_to_rgb(hue, .11 if dark else .96, min(vivid, .4)))
        fit = lambda c: _toward(c, paper, 4.5 if dark else 3)
    else:
        paper = BLACK if dark else WHITE
        fit = lambda c: c if contrast(c, paper) >= (3 if dark else 1.2) else text_on(paper)
    new = Theme(theme.name, paper, text_on(paper), fit(theme.highlight), tuple(map(fit, theme.accents)))
    return replace(new, light=new.mix(.055)) if palette == "full" else new


def settle(palette: str, name: str, own: dict[str, str] | None = None, shade: str = "") -> tuple[str, str]:
    """The theme and shade that saved settings come down to on this screen. `shade` is empty for someone who never picked one."""
    # Themes used to come in one shade each. Night was one, and is now the dark Classic. On the site, "auto" was another.
    if name in ("night", "auto"):
        name, shade = "classic", shade or {"night": "dark", "auto": "auto"}[name]
    if name == "own" and can_mix(palette):
        return name, shade or own_theme(palette, own or {}).shade
    if name not in themes(palette):
        name = "classic"
    return name, shade or ("dark" if name == "blueprint" else "light")


def pick_theme(palette: str, name: str = "classic", own: dict[str, str] | None = None, shade: str = "") -> Theme:
    """The theme with this name, or Classic if this screen can't show it. A shade of "auto" or "sun" gives the light one."""
    name, shade = settle(palette, name, own, shade)
    shade = shade if shade in SHADES else "light"
    if name == "own":
        theme = own_theme(palette, own or {})
        return theme if theme.shade == shade else other_shade(palette, theme)
    return themes(palette, shade)[name]


def _panel_color(color: RGB, theme: Theme) -> RGB:
    """The six-color e-ink color that comes closest and shows up on this paper."""
    hue, _, vivid = colorsys.rgb_to_hls(*(v / 255 for v in color))
    if vivid < .2:
        return theme.ink
    away = lambda c: abs((colorsys.rgb_to_hls(*c)[0] - hue + .5) % 1 - .5)
    seen = [c for c in (RED, YELLOW, GREEN, BLUE) if contrast(c, theme.paper) >= (3 if theme.shade == "dark" else 1.2)]
    return min(seen, key=away, default=theme.ink)


def fitted(palette: str, theme: Theme, color: str) -> RGB:
    """A color someone picked, one of HUES or "#rrggbb", as this theme shows it. It gets a bit lighter or darker if it would be hard to see."""
    if color in HUES:
        hues = theme.hues or FULL[theme.shade]["classic"].hues
        shown = hues[HUES.index(color)]
        if theme.hues:
            return shown
    else:
        shown = rgb(color)
    return _toward(shown, theme.paper, 3 if theme.shade == "dark" else 2) if palette == "full" else _panel_color(shown, theme)


def for_calendars(palette: str, theme: Theme, calendars: list[tuple[int, str]]) -> tuple[RGB, ...]:
    """The color of each calendar, from its place among the theme's own colors and what someone picked instead, or empty.
    Screens without color can't show picks, and use a gray from the theme."""
    return tuple(fitted(palette, theme, color) if color and can_mix(palette) else theme.accents[slot % len(theme.accents)]
                 for slot, color in calendars)
