"""Drawing helpers for templates. All sizes are in units that scale with the screen."""
from __future__ import annotations

import unicodedata
from contextlib import contextmanager
from functools import lru_cache

from PIL import Image, ImageDraw

from . import emoji, lettering
from .languages import shown
from .palettes import PALETTES, Theme, pick_theme, text_on
from .style import Style


@lru_cache(maxsize=64)
def _round(px: int, smooth: bool) -> Image.Image:
    """The shape of a dot, drawn large and scaled down."""
    big = Image.new("L", (px * 8, px * 8))
    ImageDraw.Draw(big).ellipse((0, 0, px * 8 - 1, px * 8 - 1), fill=255)
    small = big.resize((px, px), Image.Resampling.LANCZOS)
    return small if smooth else small.point(lambda v: 255 if v >= 128 else 0)


def clean(text: str) -> str:
    """Drop emoji and control characters, which the font would draw as empty boxes."""
    kept = "".join(
        " " if c in "\r\n\t" else c
        for c in text
        if c in "\r\n\t°" or unicodedata.category(c) not in ("So", "Sk", "Cs", "Co", "Cn", "Cf", "Cc", "Me")
        and not 0xFE00 <= ord(c) <= 0xFE0F
    )
    return " ".join(kept.split())


def default_scale(width: int, height: int) -> float:
    """Bigger screens get bigger text, but also room for more events."""
    return (min(width, height) / 480) ** 0.75


class Canvas:
    def __init__(self, width: int, height: int, palette: str = "bw", scale: float | None = None,
                 theme: Theme | None = None, font: str = lettering.USUAL, style: Style | None = None):
        self.font = font  # one of lettering.FONTS
        self.w, self.h = width, height
        self.palette_name, self.palette = palette, PALETTES[palette]
        self.theme = theme or pick_theme(palette)
        self.style = style or Style()
        self.paper, self.ink = self.theme.paper, self.theme.ink
        self.scale = scale or default_scale(width, height)
        self.image = Image.new("RGB", (width, height), self.paper)
        self.draw = ImageDraw.Draw(self.image)
        self.taps: list[tuple] = []  # what can be tapped, for displays that are a web page: see Block.draw in widgets.py
        self.solid: list[tuple[int, int, int, int]] = []  # where photos are, which nothing goes behind: see backdrops.py
        self.lines: list[tuple[int, int, int, int]] = []  # straight ones, which a backdrop may come right up to
        self.draw.fontmode = "L" if self.palette.smooth else "1"

    def u(self, units: float) -> int:
        return max(1, round(units * self.scale)) if units > 0 else round(units * self.scale)

    @contextmanager
    def zoomed(self, by: float):
        """Everything drawn or measured meanwhile is this much bigger."""
        before, self.scale = self.scale, self.scale * by
        try:
            yield
        finally:
            self.scale = before

    def accent(self, calendar: int):
        colors = self.theme.calendars or self.theme.accents
        return colors[calendar % len(colors)]

    @property
    def highlight(self):
        """A fill for "today". Put words on it with `text_on`."""
        return self.theme.highlight

    @property
    def strong(self):
        """The highlight for words written straight on the paper."""
        return self.theme.strong

    # Text

    def width(self, text: str, size: float, weight: str = "regular") -> int:
        return round(self._length(text, size, weight))

    def _length(self, text: str, size: float, weight: str) -> float:
        return sum(lettering.load(font, weight, self.u(size)).getlength(part) for font, part in lettering.pieces(self.font, shown(text)))

    def fit(self, text: str, size: float, weight: str, max_px: int) -> str:
        text = shown(text)
        if self.width(text, size, weight) <= max_px:
            return text
        fits, over = 0, len(text)  # halving is much quicker than taking off a letter at a time
        while over - fits > 1:
            middle = (fits + over) // 2
            if self.width(text[:middle].rstrip() + "…", size, weight) <= max_px:
                fits = middle
            else:
                over = middle
        return text[:fits].rstrip() + "…" if fits else ""

    def size_for(self, text: str, size: float, max_px: int, least: float, step: float = 1) -> float:
        """The biggest bold size, from `size` down to `least`, that fits in this width."""
        while size > least and self.width(text, size, "bold") > max_px:
            size -= step
        return size

    def wrap(self, text: str, size: float, weight: str, max_px: int, max_lines: int) -> list[str]:
        words, lines = clean(shown(text)).split(), []
        while words and len(lines) < max_lines:
            line = words.pop(0)
            if len(lines) == max_lines - 1:
                line = " ".join([line, *words])
                words = []
            while words and self.width(f"{line} {words[0]}", size, weight) <= max_px:
                line += " " + words.pop(0)
            lines.append(self.fit(line, size, weight, max_px))
        return lines

    def text(self, x, y, text, size, weight="regular", fill=None, anchor="la", max_px=None) -> None:
        text = clean(str(shown(text)))
        if max_px is not None:
            text = self.fit(text, size, weight, max_px)
        fill, parts = self.ink if fill is None else fill, lettering.pieces(self.font, text)
        x, y = round(x), round(y)
        if len(parts) > 1:  # from the left, since each goes where the last one ended
            x -= self._length(text, size, weight) * {"l": 0, "m": .5, "r": 1}[anchor[0]]
            anchor = "l" + anchor[1]
        for name, part in parts:
            font = lettering.load(name, weight, self.u(size))
            self.draw.text((x, y), part, fill=fill, font=font, anchor=anchor)
            x += font.getlength(part)

    # Shapes

    def rect(self, x0, y0, x1, y1, fill=None, outline=None, width=1, radius=0) -> None:
        if x1 <= x0 or y1 <= y0:
            return
        self.draw.rounded_rectangle((x0, y0, x1, y1), radius, fill=fill, outline=outline, width=width)
        if outline is not None and fill is None:
            for side in ((x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)):
                self._ruled(*side, 2 * width)

    def line(self, x0, y0, x1, y1, width=1, fill=None) -> None:
        self.draw.line((x0, y0, x1, y1), fill=self.ink if fill is None else fill, width=width)
        if x0 == x1 or y0 == y1:
            self._ruled(x0, y0, x1, y1, width)

    def _ruled(self, x0, y0, x1, y1, width) -> None:
        half = width // 2 + 1
        self.lines.append((round(x0) - half, round(y0) - half, round(x1) + half + 1, round(y1) + half + 1))

    def shade(self, x0, y0, x1, y1) -> None:
        """A pale background: light gray, or sparse dots on panels without gray."""
        if self.theme.light:
            self.rect(x0, y0, x1, y1, fill=self.theme.light)
            return
        step = max(4, self.u(5))
        for row, y in enumerate(range(y0 + step // 2, y1, step)):
            for x in range(x0 + step // 2 + (row % 2) * step // 2, x1, step):
                self.draw.point((x, y), fill=self.ink)

    def dot(self, x, y, size: int, fill) -> None:
        """A round dot with its left edge at x and its middle at y."""
        self.image.paste(fill, (round(x), round(y - size / 2)), _round(size, self.palette.smooth))

    # What someone picked in style.py

    def rule(self, units: float = 1) -> int:
        """How wide a line is, for one that's usually this wide, or a hairline with 0."""
        if not units:
            return self.u(1) if self.style.lines == "bold" else 1
        return self.u(units * {"thin": .5, "medium": 1, "bold": 2}[self.style.lines])

    @property
    def edge(self):
        """The color of lines. Thin ones are paler too where any color shows, since a small screen can't draw less than a pixel."""
        return self.theme.mix(.4) if self.style.lines == "thin" and not self.palette.exact else self.ink

    def ruled(self, x0, y0, x1, y1, units: float = 1) -> None:
        """A line that's usually this wide, or a hairline with 0."""
        self.line(x0, y0, x1, y1, self.rule(units), self.edge)

    def space(self, units: float) -> int:
        """The height of a line of events."""
        return self.u(units * {"compact": .87, "medium": 1, "roomy": 1.2}[self.style.spacing])

    def gap(self, units: float) -> int:
        """The space between events."""
        return self.u(units * {"compact": .5, "medium": 1, "roomy": 1.75}[self.style.spacing])

    @property
    def rounded(self) -> bool:
        return self.style.boxes == "rounded"

    def day_box(self, x0, y0, x1, y1, pale=False, head=0, fill=None) -> None:
        """A rounded box for a day, a bit smaller than its place in the grid. `head` is the height of a heading, filled with `fill`."""
        edge, r = self.u(1), self.u(6)
        x0, y0, x1, y1 = x0 + edge, y0 + edge, x1 - edge, y1 - edge
        if x1 <= x0 or y1 <= y0:
            return
        if pale and not self.theme.light:
            self.shade(x0 + edge, y0 + edge, x1 - edge, y1 - edge)
        if fill:
            self.draw.rounded_rectangle((x0, y0, x1, y0 + head), r, fill=fill, corners=(True, True, False, False))
        self.rect(x0, y0, x1, y1, fill=self.theme.light if pale else None, outline=self.edge, width=self.rule(.7), radius=r)
        if head:
            self.ruled(x0, y0 + head, x1, y0 + head, .7)

    def mark(self, x, y0, x1, y1, color, wide, words, middle, over=0) -> tuple[int, int, tuple]:
        """The shape of an event with room for words on it. A stripe is `wide`, with the words starting at `words`, and a
        dot goes beside the line of words at `middle`. A box around the words is taller by `over` at each end. Returns where the words start and end, and their color."""
        kind, inside = self.style.events, self.u(4)
        if kind in ("block", "outline"):
            y0, y1 = y0 - over, y1 + over
        if kind == "block":
            self.rect(x, y0, x1, y1, fill=color, radius=self._corner(y1 - y0))
            return max(words, x + inside), x1 - self.u(3), text_on(color)
        if kind == "outline":
            self.rect(x, y0, x1, y1, outline=color, width=self.u(1), radius=self._corner(y1 - y0))
            return max(words, x + inside), x1 - self.u(3), self.ink
        if kind == "dot":
            size = self.u(wide + 4)
            self.dot(x, middle, size, color)
            return max(words, x + size + self.u(4)), x1, self.ink
        self.rect(x, y0, x + self.u(wide), y1, fill=color)
        return words, x1, self.ink

    def _corner(self, height) -> int:
        return min(self.u(5 if self.rounded else 2), int(height) // 2)

    def emoji_room(self, calendar: int, size: float) -> int:
        """How much an emoji in front of words of this size takes, or 0 for a calendar without one."""
        mine = self.style.emoji
        return self.u(size * 1.2) + self.u(size * .25) if calendar < len(mine) and any(mine) and mine[calendar] else 0

    def emoji(self, calendar: int, x, middle, size: float, fill=None) -> int:
        """The calendar's emoji, if it has one. Returns the width used."""
        room = self.emoji_room(calendar, size)
        if room:
            px = self.u(size * 1.2)
            emoji.place(self, self.style.emoji[calendar], round(x), round(middle - px / 2), px, self.ink if fill is None else fill)
        return room

    def bar(self, x0, y0, x1, y1, title, calendar, size=11, long=False, color=None, pad=4) -> None:
        """A bar for an all-day or multi-day event. `long` is for one that runs across days, to show how far without a fill.
        With a `color` of its own it isn't shown as its calendar's, and has no emoji."""
        front = self.emoji_room(calendar, size) if not color else 0
        color, fill, pad, middle = color or self.accent(calendar), self.ink, self.u(pad), (y0 + y1) / 2
        x, kind = x0 + pad, self.style.events
        if kind == "dot":
            x = x0 + self.u(10)
            put = x + front
            end = put + self.width(self.fit(clean(title), size, "semibold", int(x1 - put - pad)), size, "semibold") + self.u(4)
            self.rect(x0, y0, min(end, x1), y1, fill=self.paper)  # only behind the words, so the lines between days stay whole
            self.dot(x0 + self.u(1), middle, self.u(6), color)
            if long and end < x1:
                self.line(end, middle, x1, middle, width=self.u(2), fill=color)
        elif kind == "outline":
            self.rect(x0, y0, x1, y1, fill=self.paper, outline=color, width=self.u(1), radius=self._corner(y1 - y0))
        else:
            fill = text_on(color)
            self.rect(x0, y0, x1, y1, fill=color, radius=self._corner(y1 - y0))
        if front:
            x += self.emoji(calendar, x, middle, size, fill)
        self.text(x, middle, title, size, "semibold", fill, "lm", x1 - x - pad)

    def part(self, width: int, height: int) -> Canvas:
        """An empty canvas for a piece of this one, with the same colors, font, style and size of text."""
        return Canvas(width, height, self.palette_name, self.scale, self.theme, self.font, self.style)

    def place(self, part: Canvas, x: int, y: int) -> None:
        """Put a piece from `part` where it goes."""
        self.image.paste(part.image, (x, y))
        for mine, its in ((self.solid, part.solid), (self.lines, part.lines)):
            mine += [(x0 + x, y0 + y, x1 + x, y1 + y) for x0, y0, x1, y1 in its]

    def photo(self, image: Image.Image, x: int, y: int) -> None:
        """Paste a photo. On screens with few colors it's made of fine dots, which look like the ones in between."""
        if self.palette.exact:
            image = self._snap(image, Image.Dither.FLOYDSTEINBERG).convert("RGB")
        self.image.paste(image, (x, y))
        self.solid.append((x, y, x + image.width, y + image.height))

    def _snap(self, image: Image.Image, dither: Image.Dither) -> Image.Image:
        pal = Image.new("P", (1, 1))
        flat = [v for c in self.palette.colors for v in c]
        pal.putpalette(flat + list(self.palette.colors[0]) * (256 - len(self.palette.colors)))
        return image.quantize(palette=pal, dither=dither)

    def finish(self) -> Image.Image:
        """Snap every pixel to a color the panel can show."""
        return self._snap(self.image, Image.Dither.NONE) if self.palette.exact else self.image
