"""The small extras: weather, countdowns to big days and the pun of the day.

Events always come first. An extra that doesn't fit is left out.
"""
import math
from functools import lru_cache

from PIL import Image, ImageDraw

from carpeinkem.languages import say, shown

CREDIT = "Open-Meteo.com"  # they ask to be named wherever their forecast is shown


@lru_cache(maxsize=128)
def _mask(kind, px, smooth):
    """The icon's shape, drawn large and scaled down."""
    k = 8
    big = Image.new("L", (px * k, px * k))
    d = ImageDraw.Draw(big)
    n = px * k / 24  # the shapes are drawn on a 24 by 24 grid

    def oval(x, y, rx, ry, fill=255):
        d.ellipse(((x - rx) * n, (y - ry) * n, (x + rx) * n, (y + ry) * n), fill=fill)

    def stroke(x0, y0, x1, y1, w=2.2):
        d.line((x0 * n, y0 * n, x1 * n, y1 * n), fill=255, width=round(w * n))
        for x, y in ((x0, y0), (x1, y1)):
            oval(x, y, w / 2, w / 2)

    def sun(x, y, r, reach):
        oval(x, y, r, r)
        for i in range(8):
            a = math.pi * i / 4
            stroke(x + math.cos(a) * (r + 2.6), y + math.sin(a) * (r + 2.6), x + math.cos(a) * reach, y + math.sin(a) * reach, 2)

    def cloud(y, grow=0.0, fill=255):
        oval(7, y + 1.5, 4.5 + grow, 4.5 + grow, fill)
        oval(12.5, y - 1.5, 6 + grow, 6 + grow, fill)
        oval(18, y + 2, 4 + grow, 4 + grow, fill)
        d.rectangle(((7 - grow) * n, y * n, (18 + grow) * n, (y + 6 + grow) * n), fill=fill)

    if kind == "sun":
        sun(12, 12, 4.8, 10.8)
    elif kind == "partly":
        sun(15.5, 8.5, 4, 8)
        cloud(14.5, 1.6, 0)
        cloud(14.5)
    elif kind == "fog":
        for y, a, b in ((5, 6, 18), (10, 3, 21), (15, 3, 21), (20, 6, 18)):
            stroke(a, y, b, y, 2.4)
    else:
        cloud(12.5 if kind == "cloud" else 9)
        if kind == "rain":
            for x in (7.5, 13, 18.5):
                stroke(x, 18, x - 1.7, 22.2)
        elif kind == "snow":
            for x, y in ((6.5, 18.7), (12.5, 21.5), (18.5, 18.7)):
                oval(x, y, 1.7, 1.7)
        elif kind == "storm":
            bolt = ((13.5, 11.5), (8.5, 18.3), (11.7, 18.3), (10, 23.6), (16.3, 16.4), (13, 16.4), (15.8, 11.5))
            d.line([(x * n, y * n) for x, y in (*bolt, bolt[0], bolt[1])], fill=0, width=round(2.4 * n))
            d.polygon([(x * n, y * n) for x, y in bolt], fill=255)
    small = big.resize((px, px), Image.Resampling.LANCZOS)
    return small if smooth else small.point(lambda v: 255 if v >= 120 else 0)


def icon(c, kind, x, y, size, fill=None):
    """A weather icon with its left edge at x and its middle at y."""
    px = c.u(size)
    c.image.paste(c.ink if fill is None else fill, (round(x), round(y - px / 2)), _mask(kind, px, c.palette.smooth))


def day_weather(c, v, day, right, y, room, size=11, fill=None, low=True):
    """A day's icon and temperatures (only the high without `low`), ending at `right`, as much of it as fits in `room`. Returns the width used."""
    w = v.weather.get(day)
    if not w or day < v.today:
        return 0
    pic, gap = c.u(size * 1.45), c.u(3)
    for text in (f"{w.high}° / {w.low}°", f"{w.high}°", "")[0 if low else 1:]:
        width = pic + (gap + c.width(text, size) if text else 0)
        if width <= room:
            icon(c, w.kind, right - width, y, size * 1.45, fill)
            c.text(right, y, text, size, fill=fill, anchor="rm")
            return width
    return 0


def today_weather(c, v, x, y, room, size=16):
    """Today's weather on one or two lines. Returns the height used."""
    w = v.weather.get(v.today)
    if not w:
        return 0
    u, pic, h = c.u, c.u(size * 1.9), c.u(size * 2.1)
    icon(c, w.kind, x, y + h / 2, size * 1.9)
    left = x + pic + u(8)
    space = x + room - left
    temps = f"{w.high}° / {w.low}°"
    c.text(left, y + h * .3, temps, size, "bold", anchor="lm", max_px=space)
    wet = f", {w.chance}%" if w.chance >= 20 else ""
    c.text(left, y + h * .76, shown(w.words) + wet, size * .75, anchor="lm", max_px=space)
    if c.width(temps, size, "bold") + u(8) + c.width(CREDIT, 8) <= space:
        c.text(x + room, y + h * .3, CREDIT, 8, anchor="rm")
    else:
        c.text(left, y + h + u(4), CREDIT, 8, anchor="lm", max_px=space)
        h += u(9)
    return h


def days_until(days):
    """The words after the number in a countdown."""
    return say(f"day{'' if days == 1 else 's'} until")


def countdown(days, title):
    return say(f"{days} day{'' if days == 1 else 's'} until {title}")


class Footer:
    """Countdowns, then the pun, for the bottom of a column. `fit` picks what there is room for."""

    def __init__(self, c, v, width):
        self.c, self.v, self.width = c, v, width
        self.line = ""  # one countdown in small type, when that's all there's room for
        self.counts = [(str(days), days_until(days), c.wrap(title, 12, "semibold", width - c.u(46), 2))
                       for title, days in v.countdowns]
        self.pun = c.wrap(v.pun, 10.5, "regular", width, 3) if v.pun else []
        if self.pun and self.pun[-1].endswith("…"):  # half a pun is no pun
            self.pun = []

    def height(self):
        u = self.c.u
        if self.line:
            return u(22)
        tall = sum(u(18) + len(lines) * u(15) for *_, lines in self.counts)
        return tall + (u(7) + len(self.pun) * u(14) if self.pun else 0) + (u(9) if self.counts or self.pun else 0)

    def fit(self, room):
        while self.height() > room:
            if len(self.counts) > 1:
                self.counts.pop()
            elif self.pun:
                self.pun = []
            else:
                self.counts = []
                if self.v.countdowns and room >= self.c.u(22):
                    title, days = self.v.countdowns[0]
                    self.line = self.c.fit(countdown(days, title), 11, "semibold", self.width)
                break
        return self

    def draw(self, x, bottom):
        c, u = self.c, self.c.u
        if not self.height():
            return
        y = bottom - self.height()
        if self.line:
            c.text(x, bottom - u(8), self.line, 11, "semibold", anchor="lm")
            return
        c.line(x, y, x + self.width, y, width=u(1))
        y += u(9)
        for days, until, lines in self.counts:
            h = u(18) + len(lines) * u(15)
            size = c.size_for(days, 24, u(40), 12)
            c.text(x, y + (h - u(5)) / 2, days, size, "bold", c.strong, "lm")
            c.text(x + u(46), y + u(5), until, 10.5, anchor="lm")
            for i, line in enumerate(lines):
                c.text(x + u(46), y + u(19) + i * u(15), line, 12, "semibold", anchor="lm")
            y += h
        y += u(7) if self.pun else 0
        for i, line in enumerate(self.pun):
            c.text(x, y + i * u(14), line, 10.5)


def strip(c, v, x0, x1, bottom, credit=False):
    """The first countdown and the pun along the bottom, on one line or two. Returns the height used."""
    u, room = c.u, x1 - x0
    end = c.width(CREDIT, 8) + u(16) if credit else 0  # taken from the last line
    count = c.fit(countdown(v.countdowns[0][1], v.countdowns[0][0]), 11, "semibold", room - end) if v.countdowns else ""
    pun = v.pun if v.pun and c.width(v.pun, 10.5) <= room - end else ""
    if not (count or pun or credit):
        return 0
    y = bottom - u(6)
    if credit:
        c.text(x1, y, CREDIT, 8, anchor="rm")
    if count and pun and c.width(count, 11, "semibold") + u(20) + c.width(pun, 10.5) <= room - end:
        c.text(x0, y, count, 11, "semibold", anchor="lm")
        c.text(x1 - end, y, pun, 10.5, anchor="rm")
        return u(20)
    if pun:
        c.text(x0, y, pun, 10.5, anchor="lm")
    if count:
        c.text(x0, y - (u(16) if pun else 0), count, 11, "semibold", anchor="lm")
    return u(36) if pun and count else u(20)


def corner_width(c, v, room):
    """How much of `room` the extras in `corner` would use."""
    w, used = v.weather.get(v.today), 0
    if w:
        need = c.u(18 * 1.9 + 8) + max(c.width(f"{w.high}° / {w.low}°", 18, "bold"), c.width(CREDIT, 8))
        used = need + c.u(18) if need <= room else 0
    lines = [c.width(countdown(v.countdowns[0][1], v.countdowns[0][0]), 12, "semibold")] if v.countdowns else []
    lines += [c.width(v.pun, 10.5)] if v.pun else []
    return used + max(lines) if lines and max(lines) <= room - used else used


def corner(c, v, x0, x1, y0, h):
    """Extras beside a page title, ending at x1: the weather, then a countdown over the pun.

    Returns False when the countdown and pun don't fit there, so they can go in a `strip`."""
    u, room = c.u, x1 - x0
    w = v.weather.get(v.today)
    if w:
        pic = u(18 * 1.9 + 8)
        need = pic + max(c.width(f"{w.high}° / {w.low}°", 18, "bold"), c.width(CREDIT, 8))
        if need <= room:
            x = x1 - need
            icon(c, w.kind, x, y0 + h / 2, 18 * 1.9)
            c.text(x + pic, y0 + h * .36, f"{w.high}° / {w.low}°", 18, "bold", anchor="lm")
            c.text(x + pic, y0 + h * .84, CREDIT, 8, anchor="lm")
            x1, room = x - u(18), room - need - u(18)
    lines = []
    if v.countdowns:
        lines.append((countdown(v.countdowns[0][1], v.countdowns[0][0]), 12, "semibold"))
    if v.pun:
        lines.append((v.pun, 10.5, "regular"))
    if any(c.width(text, size, weight) > room for text, size, weight in lines):
        return False
    for i, (text, size, weight) in enumerate(lines):
        c.text(x1, y0 + h * (.5 if len(lines) == 1 else (.28, .78)[i]), text, size, weight, anchor="rm")
    return True
