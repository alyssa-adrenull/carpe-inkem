import json
from datetime import date
from pathlib import Path

import pytest
from PIL import Image, ImageChops
from test_carpeinkem import app, client, join  # noqa: F401

from carpeinkem import lettering, sources, templates
from carpeinkem.canvas import Canvas
from carpeinkem.cli import make_image

DAY = date(2026, 12, 30)
OTHERS = [f for f in lettering.FONTS if f != "inter"]


@pytest.mark.parametrize("key", lettering.FONTS)
def test_every_font_is_complete_and_may_be_shared(key):
    font = lettering.FONTS[key]
    rules = (lettering.FILES / f"LICENSE-{font.family}.txt").read_text()
    assert "Open Font License" in rules or "OFL" in rules
    assert font.name.split()[0] in Path("carpeinkem/web/credits.html").read_text()
    # A license can keep changed versions from using the font's name, and ours are changed.
    assert key == "inter" or "with Reserved Font Name" not in rules
    for weight in lettering.WEIGHTS:
        one, usual = lettering.load(key, weight, 200), lettering.load("inter", weight, 200)
        assert all(abs(a - b) <= 1 for a, b in zip(one.getmetrics(), usual.getmetrics()))  # the same place on the line
        words = "Thursday 14 March, dinner with the neighbors at 6:30 pm"
        assert .8 < one.getlength(words) / usual.getlength(words) < 1.15


@pytest.mark.parametrize("key", OTHERS)
def test_letters_a_font_lacks_are_written_in_inter(key):
    assert lettering.pieces(key, "Café, 6:30 pm … “ok”") == [(key, "Café, 6:30 pm … “ok”")]
    assert {font for font, _ in lettering.pieces(key, "日 ★")} <= {key, "inter"}
    mixed = "Visit → Αθήνα Việt Москва"
    parts = lettering.pieces(key, mixed)
    assert "".join(t for _, t in parts) == mixed and all(set(t) <= lettering.letters(key) for f, t in parts if f == key)

    def ink(anchor, x):
        c = Canvas(900, 100, "full", 1, font=key)
        c.text(x, 50, mixed, 30, anchor=anchor)
        return ImageChops.difference(c.image, Image.new("RGB", c.image.size, c.paper)).getbbox(), c.width(mixed, 30)
    (left, _, right, _), wide = ink("lm", 20)
    assert abs(right - left - wide) < 12
    assert abs(ink("rm", 20 + wide)[0][0] - left) <= 2 and abs(ink("mm", 20 + wide / 2)[0][0] - left) <= 2


@pytest.mark.parametrize("key", OTHERS)
@pytest.mark.parametrize("name", templates.available())
def test_every_template_in_every_font(name, key, tmp_path):
    config = {"template": name, "extras": sources.sample_extras(DAY)}
    screen = {"width": 800, "height": 600, "palette": "gray16"}
    plain = make_image(config | {"screen": screen}, tmp_path, DAY)
    assert make_image(config | {"screen": screen | {"font": key}}, tmp_path, DAY).tobytes() != plain.tobytes()


def test_a_font_goes_everywhere(app, client):  # noqa: F811
    size = "/display.png?w=400&h=300"
    key = app.accounts.all()[0]["screen_key"]
    wall = lambda: client.get(size, headers={"X-Screen-Key": key})
    eink, before = client.get("/preview/desk.png").data, wall()
    assert client.post("/settings", data={"font": "caveat", "back": "font"}).location == "/look#font"
    for page in ("/", "/look", "/print", "/paper", "/privacy"):
        assert "--font: Caveat, Inter" in client.get(page).text, page
    assert "11pt Caveat" in client.get("/print").text
    assert client.get("/preview/desk.png").data != eink
    after = wall()
    assert after.data != before.data and after.headers["X-Font"] == "Caveat-SemiBold.ttf"
    client.post("/settings", data={"font": "nope"})
    assert "--font: Caveat, Inter" in client.get("/").text
    # It's theirs alone.
    sam = join(app, client, "sam")[0]
    assert "--font: Inter" in sam.get("/").text and "--font: Inter" in app.test_client().get("/login").text


def test_only_fonts_are_served(app):  # noqa: F811
    guest = app.test_client()
    for font in lettering.FONTS.values():
        assert all(guest.get(f"/font/{file}").status_code == 200 for _, file in font.files)
        assert all(guest.get(f"/font/{font.file(weight)}").status_code == 200 for weight in lettering.WEIGHTS)  # for displays
    assert guest.get("/font/build.py").status_code == 404 and guest.get("/font/letters.json").status_code == 404


def test_the_letters_match_the_files():
    assert set(json.loads((lettering.FILES / "letters.json").read_text())) == {f.family for k, f in lettering.FONTS.items() if k != "inter"}
