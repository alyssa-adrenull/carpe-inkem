"""Stickers and washi tape on someone's days."""
import io
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import pytest
from PIL import Image

from carpeinkem import decor, lettering, sources, templates
from carpeinkem.canvas import Canvas, clean, default_scale
from carpeinkem.cli import make_image
from carpeinkem.palettes import HUES, PALETTES, SHADES, WHITE, contrast, pick_theme, themes
from carpeinkem.server import create_app
from carpeinkem.templates import _decor

DAY = date(2027, 1, 13)
SCREENS = ((1872, 1404, "gray16"), (800, 480, "bw"), (480, 800, "color6"), (1280, 800, "full"))


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.all()[0])
    app.store.save_settings(timezone="America/New_York")
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    c.post("/login", data={"password": "pw"})
    return c


def decorated(stickers=("heart", "cat", "plane"), tape="dots blue"):
    """The most there can be, on every day."""
    return {DAY + timedelta(i): decor.Day(stickers, tape) for i in range(-45, 60)}


def picture(template, screen, days, theme="classic", shade="light", style={}):
    w, h, palette = screen
    return make_image({"screen": {"width": w, "height": h, "palette": palette, "theme": theme, "shade": shade, "style": style}, "template": template,
                       "extras": sources.sample_extras(DAY) | {"decor": days}}, Path("."), DAY, sources.sample(DAY)).convert("RGB")


@pytest.mark.parametrize("template", [t for t in templates.available()])
@pytest.mark.parametrize("screen", SCREENS)
@pytest.mark.parametrize("style", ({}, {"boxes": "rounded", "lines": "bold", "spacing": "roomy", "events": "block"}, {"spacing": "compact", "events": "outline"}), ids=("usual", "rounded", "compact"))
def test_decorations_never_cover_or_push_out_an_event(template, screen, style, monkeypatch):
    extras = sources.sample_extras(DAY)
    words, put, text, sticker, tape = [], [], Canvas.text, _decor.sticker, _decor.lay_tape

    def note(c, x, y, said, size, weight="regular", fill=None, anchor="la", max_px=None):
        said = clean(str(said))
        said = c.fit(said, size, weight, max_px) if max_px is not None else said
        words.append((said, c, lettering.load("inter", weight, c.u(size)).getbbox(said, anchor=anchor), round(x), round(y)))
        text(c, x, y, said, size, weight, fill, anchor)

    paste = Image.Image.paste

    def pasted(image, one, box=None, mask=None):
        if mask is not None and one is mask:  # a sticker
            put.append((image, box[0], box[1], box[0] + one.width, box[1] + one.height))
        return paste(image, one, box, mask)

    def taped(c, what, x0, x1, y, high):
        put.append((c.image, x0, round(y), x1, round(y) + high))
        tape(c, what, x0, x1, y, high)

    monkeypatch.setattr(Canvas, "text", note)
    plain = picture(template, screen, {}, style=style)
    before = [w[0] for w in words]
    words.clear()
    monkeypatch.setattr(Image.Image, "paste", pasted)
    monkeypatch.setattr(_decor, "lay_tape", taped)
    assert picture(template, screen, decorated(), style=style).tobytes() != plain.tobytes() and put
    for image, x0, y0, x1, y1 in put:
        for said, c, (a, b, right, bottom), x, y in words:
            over = min(x1, x + right) - max(x0, x + a), min(y1, y + bottom) - max(y0, y + b)
            assert c.image is not image or min(over) <= c.u(1), (said, over)
        assert x0 >= 0 and y0 >= 0 and x1 <= image.width and y1 <= image.height
    if style:  # with less room, the week along the bottom can go from two lines for each event to one
        hidden = lambda said: sum(int(m[1]) for s in said if (m := re.match(r"\+(\d+) more", s)))
        assert hidden(w[0] for w in words) == hidden(before)
        return
    # Only the countdowns and the pun can make room for a sticker.
    counts = {word for title, days in extras["countdowns"] for word in (str(days), "days until", *title.split())} | {extras.get("pun")}
    gone = Counter(before) - Counter(w[0] for w in words)
    assert all(set(said.split()) <= counts or "days until" in said for said in gone), gone


@pytest.mark.parametrize("template", [t for t in templates.available()])
@pytest.mark.parametrize("size", ((1872, 1404, 1), (800, 480, 1), (480, 800, 1), (1280, 800, 1), (1180, 820, 1), (1920, 1080, 1.5)))
@pytest.mark.parametrize("day", (DAY, date(2027, 8, 13)))  # a month of six weeks, and one of five
@pytest.mark.parametrize("style", ({}, {"spacing": "compact"}, {"boxes": "rounded", "spacing": "roomy"}), ids=("usual", "compact", "rounded"))
def test_tape_is_high_enough_to_see(template, size, day, style, monkeypatch):
    high, (w, h, text) = [], size
    monkeypatch.setattr(_decor, "lay_tape", lambda c, tape, x0, x1, y, h: high.append(h / c.scale))
    make_image({"screen": {"width": w, "height": h, "palette": "full", "scale": default_scale(w, h) * text, "style": style}, "template": template,
                "extras": {"decor": {day + timedelta(i): decor.Day((), "dots blue") for i in range(-45, 60)}}}, Path("."), day, sources.sample(day))
    assert high and min(high) >= 5.5


@pytest.mark.parametrize("palette", PALETTES)
def test_screens_only_get_colors_they_have(palette):
    for shade in SHADES:
        found = {c for _, c in picture("desk", (800, 480, palette), decorated(), shade=shade).getcolors(800 * 480)}
        assert not PALETTES[palette].exact or found <= set(PALETTES[palette].colors)


@pytest.mark.parametrize("shade", SHADES)
def test_tape_shows_up_in_every_theme(shade):
    for palette in PALETTES:
        for name in themes(palette, shade):
            c = Canvas(200, 40, palette, 1, pick_theme(palette, name, None, shade))
            for hue in HUES:
                _, color, _ = decor.tape_colors(c, hue)
                assert contrast(color, c.paper) >= 1.3, (palette, name, hue)  # yellow on white is the palest


def test_every_sticker_is_drawn_and_has_a_white_edge():
    assert decor.STICKERS.keys() <= decor.DRAW.keys() and not decor.STICKERS.keys() & decor.TAPES.keys()
    for name in decor.STICKERS:
        for palette in PALETTES:
            one = decor.sticker(name, 40, palette)
            assert one.size == (40, 40) and WHITE in {p[:3] for _, p in one.getcolors(1600) if p[3] == 255}
            assert len({p[:3] for _, p in one.getcolors(1600) if p[3] == 255}) > 1, (name, palette)


def test_decorating_a_day(app, client):
    assert client.post("/decorate", data={"day": "2027-01-06", "stickers": "cat plane", "tape": "hearts pink"}).status_code == 204
    page = client.get("/?month=2027-01").text
    assert 'data-stickers="cat plane" data-tape="hearts pink"' in page
    assert app.store.decor.between(date(2027, 1, 1), date(2027, 1, 31)) == {date(2027, 1, 6): decor.Day(("cat", "plane"), "hearts pink")}
    assert client.post("/decorate", data={"day": "2027-01-06"}).status_code == 204 and not app.store.decor.any()


@pytest.mark.parametrize("bad", ({"day": "x"}, {"day": "1492-10-12"}, {"stickers": "nope"}, {"stickers": "cat cat"}, {"stickers": "cat paw sun moon"},
                                 {"tape": "dots"}, {"tape": "dots mauve"}, {"tape": "nope blue"}, {"tape": "dots blue);x"}))
def test_only_what_there_is_can_go_on_a_day(app, client, bad):
    assert client.post("/decorate", data={"day": "2027-01-06"} | bad).status_code == 400 and not app.store.decor.any()


def test_sticker_files(app, client):
    for name in ("heart", "dots"):
        answer = client.get(f"/decor/{name}.png")
        assert Image.open(io.BytesIO(answer.data)).size[0] > 40 and "max-age" in answer.headers["Cache-Control"]
    assert client.get("/decor/nope.png").status_code == 404 and app.test_client().get("/decor/heart.png").location == "/login"


def test_the_screen_and_the_printed_month_have_them_too(app, client):
    before = client.get("/preview/month.png").data
    assert "Stickers and tape" not in client.get("/print?month=2027-01").text
    day = date.fromisoformat(client.get("/").text.split('class="day')[10].split('data-day="')[1][:10])
    client.post("/decorate", data={"day": day, "stickers": "cat"})
    assert client.get("/preview/month.png").data != before
    month = f"/print?month={day:%Y-%m}"
    assert 'data-stickers="cat"' in client.get(month).text and "Stickers and tape" in client.get(month).text
    assert 'data-stickers="cat"' not in client.get(month + "&some=1&show=0").text and 'data-stickers="cat"' in client.get(month + "&some=1&show=decor").text
