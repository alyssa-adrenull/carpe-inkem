"""How days and events are drawn: style.py, emoji.py and the Look page."""
import io
import re
from datetime import date
from itertools import product
from pathlib import Path

import pytest
from PIL import Image, ImageFont

from carpeinkem import emoji, sources, style, templates
from carpeinkem.canvas import Canvas, _font, clean
from carpeinkem.cli import make_image
from carpeinkem.palettes import PALETTES, contrast, rgb
from test_decor import app, client  # noqa: F401  (fixtures)

DAY = date(2026, 12, 15)
STYLES = [dict(zip(("boxes", "lines", "spacing", "events"), picked)) for picked in (
    ("rounded", "bold", "roomy", "block"), ("rounded", "thin", "compact", "dot"), ("square", "bold", "compact", "outline"), ("square", "thin", "roomy", "stripe"))]


def picture(template, screen, picked):
    w, h, palette = screen
    return make_image({"screen": {"width": w, "height": h, "palette": palette, "style": picked}, "template": template,
                       "extras": sources.sample_extras(DAY)}, Path("."), DAY, sources.sample(DAY))


def test_every_emoji_can_be_drawn():
    for font, size in (("Emoji-Color.ttf", emoji.COLOR_SIZE), ("Emoji-Outline.ttf", 40)):
        loaded = ImageFont.truetype(str(emoji.FONTS / font), size)
        missing = bytes(loaded.getmask("\uffff"))
        assert not [e for e in emoji.EMOJI if not loaded.getmask(e[0]).getbbox() or bytes(loaded.getmask(e[0])) == missing]
    assert all(e[1:] in ("", "\ufe0f") for e in emoji.EMOJI)  # only the first character is drawn


@pytest.mark.parametrize("template", templates.available())
@pytest.mark.parametrize("picked", STYLES, ids=lambda s: s["events"])
def test_styles_fit_every_screen(template, picked, monkeypatch):
    """Words stay inside their event, and are easy to read on it."""
    text, mark, shapes, wrong = Canvas.text, Canvas.mark, [], []

    def marked(c, x, y0, x1, y1, color, *rest, **more):
        found = mark(c, x, y0, x1, y1, color, *rest, **more)
        shapes.append((c, x, y0, x1, y1))
        assert contrast(found[2], color if picked["events"] == "block" else c.paper) >= 4.5
        return found

    def note(c, x, y, said, size, weight="regular", fill=None, anchor="la", max_px=None):
        said = clean(str(said))
        said = c.fit(said, size, weight, max_px) if max_px is not None else said
        end = x + _font(weight, c.u(size)).getbbox(said, anchor=anchor)[2] if said else 0
        for one, x0, y0, x1, y1 in shapes[-1:]:
            if picked["events"] in ("block", "outline") and one is c and x0 <= x < x1 and y0 - c.u(2) <= y < y1 and end > x1 + 1:
                wrong.append((said, end, x1))
        if end > c.w + 1:
            wrong.append((said, end, c.w))
        text(c, x, y, said, size, weight, fill, anchor)

    monkeypatch.setattr(Canvas, "mark", marked)
    monkeypatch.setattr(Canvas, "text", note)
    for screen in ((1872, 1404, "gray16"), (800, 480, "bw"), (480, 800, "color6"), (1280, 800, "full")):
        shapes.clear()
        image = picture(template, screen, picked | {"emoji": ("🦷", "", "⚽", "🎄")})
        assert not wrong, (screen, wrong[:3])
        if PALETTES[screen[2]].exact:
            assert {c for _, c in image.convert("RGB").getcolors(1 << 20)} <= set(PALETTES[screen[2]].colors)


def test_every_choice_changes_the_picture():
    def drawn(**picked):
        return picture("month", (1280, 800, "full"), picked).tobytes()

    names = {"calendar_boxes": "boxes", "calendar_lines": "lines", "calendar_spacing": "spacing", "event_style": "events"}
    for setting, choices in style.SETTINGS.items():
        assert len({drawn(**{names[setting]: c}) for c in choices}) == len(choices)
    assert drawn(**dict.fromkeys(())) == drawn(boxes="square", lines="medium", spacing="medium", events="stripe") != drawn(emoji=("🦷",))


def test_picking_a_style(app, client):
    day = date.today().isoformat()
    client.post("/events", data={"title": "Checkup", "first_day": day, "last_day": day, "all_day": "1", "repeat": "none"})
    assert 'class="cal boxes-square lines-medium spacing-medium event-stripe"' in client.get("/").text
    wall = client.get("/preview/month.png").data
    picked = {"calendar_boxes": "rounded", "calendar_lines": "bold", "calendar_spacing": "roomy", "event_style": "block"}
    assert client.post("/settings", data=picked | {"back": "style"}).location == "/look#style"
    for path in ("/", "/look", "/print"):
        assert "boxes-rounded lines-bold spacing-roomy event-block" in client.get(path).text
    assert client.get("/preview/month.png").data != wall
    client.post("/settings", data=dict.fromkeys(picked, '"><script>'))
    assert picked.items() <= app.store.settings().items()
    # Words on a filled event can be read.
    page = client.get("/").text
    color, words = (rgb(re.search(rf"--{name}: (#\w+);", page)[1]) for name in ("cal0", "on-cal0"))
    assert contrast(color, words) >= 4.5


def test_an_emoji_for_a_calendar(app, client):
    day = date.today().isoformat()
    client.post("/events", data={"title": "Checkup", "first_day": day, "last_day": day, "all_day": "1", "repeat": "none"})
    link = f"link{app.store.add_link('School', 'https://example.com/x')}"
    wall = client.get("/preview/month.png").data
    client.post("/look/calendars", data={"own": "", "own-emoji": "🦷", f"{link}-emoji": "📚", "holidays-emoji": "<b>", "link99-emoji": "📚"})
    assert app.store.settings()["calendar_emoji"] == {"own": "🦷", link: "📚"}
    for path in ("/", "/print"):
        assert re.search(r'aria-hidden="true">🦷</span>\s*Checkup', client.get(path).text)
    assert client.get("/preview/month.png").data != wall
    assert '<option value="🦷" selected>' in client.get("/look").text
    # A new calendar that gets the number of one that's gone starts without one.
    client.post(f"/links/{link[4:]}/delete")
    client.get("/")
    assert app.store.settings()["calendar_emoji"] == {"own": "🦷"}
    client.post("/look/calendars", data={"own-emoji": ""})
    assert app.store.settings()["calendar_emoji"] == {} and client.get("/preview/month.png").data == wall
