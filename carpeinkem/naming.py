"""The name someone gives their calendar, such as "Our house", and the little icon in front of it.

It's at the top of their own Calendar page, their screens and the month they print. The icons are the stickers from decor.py.
"""
from __future__ import annotations

from .canvas import clean
from .decor import STICKERS, sticker

LONGEST = 40  # letters
HIGH, SIZE, ICON = 32, 18, 26  # of the line on a screen, its words and its icon, in a canvas's units


def read(name: str) -> str:
    """What someone typed, without the emoji that screens can't draw."""
    return clean(clean(name)[:LONGEST])


def of(s: dict) -> dict | None:
    """The name and icon in these settings, or None without a name. An icon from a newer version of the site is left out."""
    return {"name": s["title"], "icon": s["title_icon"] if s["title_icon"] in STICKERS else ""} if s["title"] else None


def draw(c, titled: dict, top: int) -> None:
    """The name in the middle of a line that is HIGH units tall, starting `top` pixels down."""
    u, icon = c.u, titled["icon"]
    middle, beside = top + u(HIGH / 2 + 2), u(ICON + 7) if icon else 0
    most = c.w - 2 * u(10) - beside
    size = c.size_for(titled["name"], SIZE, most, 11)
    text = c.fit(titled["name"], size, "bold", most)
    x = round((c.w - c.width(text, size, "bold") - beside) / 2)
    if icon:
        one = sticker(icon, u(ICON), c.palette_name)
        c.image.paste(one, (x, middle - one.height // 2), one)
    c.text(x + beside, middle, text, size, "bold", anchor="lm")
