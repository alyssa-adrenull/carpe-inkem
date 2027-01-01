"""Drawing helpers for templates. All sizes are in units that scale with the screen."""
from __future__ import annotations

import unicodedata
from contextlib import contextmanager

from PIL import Image, ImageDraw

from . import lettering
from .palettes import PALETTES, Theme, pick_theme, text_on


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
                 theme: Theme | None = None, font: str = lettering.USUAL):
        self.font = font  # one of lettering.FONTS
        self.w, self.h = width, height
        self.palette_name, self.palette = palette, PALETTES[palette]
        self.theme = theme or pick_theme(palette)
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
        return sum(lettering.load(font, weight, self.u(size)).getlength(part) for font, part in lettering.pieces(self.font, text))

    def fit(self, text: str, size: float, weight: str, max_px: int) -> str:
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
        words, lines = clean(text).split(), []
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
        text = clean(str(text))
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

    def bar(self, x0, y0, x1, y1, title, calendar, size=11) -> None:
        """A filled bar for an all-day or multi-day event."""
        fill = self.accent(calendar)
        self.rect(x0, y0, x1, y1, fill=fill, radius=self.u(2))
        pad = self.u(4)
        self.text(x0 + pad, (y0 + y1) / 2, title, size, "semibold", text_on(fill), "lm", x1 - x0 - 2 * pad)

    def part(self, width: int, height: int) -> Canvas:
        """An empty canvas for a piece of this one, with the same colors, font and size of text."""
        return Canvas(width, height, self.palette_name, self.scale, self.theme, self.font)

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
