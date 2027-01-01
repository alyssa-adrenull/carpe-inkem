"""The emoji someone can put in front of a calendar's events.

Browsers have emoji of their own. Pictures for screens are drawn with the two small fonts here, one in color and one in
outlines for e-ink. Each holds only these emoji. To add some, put them in EMOJI and make both again, with fontTools:

    fonttools varLib.instancer NotoEmoji[wght].ttf wght=700 -o outlines.ttf
    pyftsubset outlines.ttf --text-file=emoji.txt --output-file=Emoji-Outline.ttf
    pyftsubset NotoColorEmoji.ttf --text-file=emoji.txt --output-file=Emoji-Color.ttf

They come from github.com/google/fonts (ofl/notoemoji) and github.com/googlefonts/noto-emoji. A test checks that none is missing.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).parent / "fonts"
COLOR_SIZE = 109  # the one size its pictures come in
EMOJI = {
    "⭐": "Star", "❤️": "Heart", "🏠": "Home", "📌": "Pin", "🔔": "Bell", "⏰": "Alarm clock", "📅": "Calendar",
    "👶": "Baby", "🧒": "Child", "🎂": "Cake", "🎉": "Party", "🎁": "Gift", "💍": "Ring", "🐶": "Dog", "🐱": "Cat", "🐾": "Paws",
    "💼": "Work", "💻": "Computer", "📚": "Books", "✏️": "Pencil", "🎓": "Graduation", "🏫": "School", "📞": "Phone", "💰": "Money",
    "🩺": "Doctor", "💊": "Medicine", "🦷": "Tooth", "💪": "Exercise", "🧘": "Yoga", "🏃": "Running",
    "⚽": "Soccer", "🏀": "Basketball", "🏈": "Football", "⚾": "Baseball", "🎾": "Tennis", "🏊": "Swimming", "🚲": "Bike",
    "🎮": "Video games", "🎲": "Games", "🎨": "Art", "🎵": "Music", "🎬": "Movies", "📷": "Camera", "🧶": "Yarn",
    "☕": "Coffee", "🍕": "Pizza", "🍽️": "Dinner", "🛒": "Shopping", "🍷": "Wine",
    "✈️": "Airplane", "🚗": "Car", "🚌": "Bus", "🏖️": "Beach", "⛺": "Camping", "🌍": "World",
    "🌱": "Plant", "🌸": "Blossom", "☀️": "Sun", "🌙": "Moon", "🌈": "Rainbow", "❄️": "Snow", "🎃": "Pumpkin", "🎄": "Christmas tree", "🔥": "Fire",
    "🧹": "Cleaning", "🔧": "Repairs", "🗑️": "Trash day",
}


@lru_cache(maxsize=256)
def _drawn(emoji: str, px: int, color: bool) -> Image.Image:
    """One emoji, `px` high and wide, from a font. In color, or as the shape to fill with ink."""
    size = COLOR_SIZE if color else 4 * px
    font = ImageFont.truetype(str(FONTS / ("Emoji-Color.ttf" if color else "Emoji-Outline.ttf")), size)
    letter = emoji[0]  # the mark after some of them only says to show it as a picture
    left, top, right, bottom = font.getbbox(letter)
    side = max(right - left, bottom - top)
    whole = Image.new("RGBA" if color else "L", (side, side))
    at = ((side - right + left) // 2 - left, (side - bottom + top) // 2 - top)
    ImageDraw.Draw(whole).text(at, letter, font=font, fill="white", embedded_color=color)
    return whole.resize((px, px), Image.Resampling.LANCZOS)


def place(canvas, emoji: str, x: int, y: int, px: int, fill) -> None:
    """Put one on a canvas, with its top left corner here. Screens with few colors get the outline, in the color of the words."""
    color = not canvas.palette.exact
    one = _drawn(emoji, px, color)
    if color:
        canvas.image.paste(one, (x, y), one)
    else:
        canvas.image.paste(fill, (x, y), one if canvas.palette.smooth else one.point(lambda v: 255 if v >= 110 else 0))
