"""The name someone gives their calendar, and its icon."""
from datetime import date
from pathlib import Path

import pytest

from carpeinkem import decor, looks, naming, sources, templates
from carpeinkem.cli import make_image
from carpeinkem.palettes import PALETTES
from tests.test_carpeinkem import app, client, household, join, live, today  # noqa: F401

DAY = date(2027, 1, 13)


def picture(w, h, palette, template="desk", **more):
    return make_image({"screen": {"width": w, "height": h, "palette": palette}, "template": template, **more}, Path("."), DAY, sources.sample(DAY)).convert("RGB")


@pytest.mark.parametrize("palette", PALETTES)
def test_the_name_fits_every_screen(palette):
    for w, h in ((800, 480), (480, 800), (300, 400)):
        for titled in ({"name": "Home", "icon": ""}, {"name": "W" * naming.LONGEST, "icon": "house"}):
            plain, named = picture(w, h, palette), picture(w, h, palette, titled=titled)
            assert named.size == (w, h) and named.tobytes() != plain.tobytes()
            paper = named.getpixel((0, 0))
            assert all(named.getpixel((x, y)) == paper for x in (*range(4), *range(w - 4, w)) for y in range(20))  # nothing runs off the sides
            if PALETTES[palette].exact:
                assert {c for _, c in named.getcolors(w * h)} <= set(PALETTES[palette].colors)


@pytest.mark.parametrize("template", [t for t in templates.available() if t != "family"])
def test_it_goes_under_the_garland_and_above_everything(template):
    dress, titled = looks.Dress(("star",), "Happy New Year!"), {"name": "Home", "icon": "cat"}
    both = picture(800, 480, "full", template, dress=dress, titled=titled)
    hung = picture(800, 480, "full", template, dress=dress)
    garland = (0, 0, 800, looks.HIGH)
    assert both.crop(garland).tobytes() == hung.crop(garland).tobytes()
    assert both.crop((0, looks.HIGH, 800, looks.HIGH + naming.HIGH)).getcolors(99999)[1:]


def test_naming_a_calendar(app, client):
    assert 'class="titled"' not in client.get("/").text + client.get("/print").text
    before = live(app).data
    assert client.post("/settings", data={"back": "look", "title": "  Our <b> house ", "title_icon": "house"}).location == "/look"
    assert "without some" not in client.get("/look").text
    page, paper = client.get("/").text, client.get("/print").text
    assert "Our &lt;b&gt; house</a>" in page and "/decor/house.png" in page and "Our &lt;b&gt; house" in paper
    assert live(app).data != before
    assert 'class="titled"' not in client.get("/print?some=1&show=0").text and 'class="titled"' in client.get("/print?some=1&show=name").text
    client.post("/settings", data={"back": "look", "title": "", "title_icon": "house"})
    assert 'class="titled"' not in client.get("/").text and live(app).data == before


def test_emoji_and_unknown_icons(app, client):
    client.post("/settings", data={"title": "\U0001f33f Home \U0001f3e1", "title_icon": "nope"})
    assert app.store.settings()["title"] == "Home" and app.store.settings()["title_icon"] == ""
    assert "pick an icon instead" in client.get("/look").text
    client.post("/settings", data={"title": "\U0001f33f"})
    assert app.store.settings()["title"] == "Home" and "only has emoji" in client.get("/look").text
    client.post("/settings", data={"title": "a" * 200, "title_icon": "cat"})
    assert app.store.settings()["title"] == "a" * naming.LONGEST
    client.post("/settings", data={"clock": "24"})  # another form leaves it alone
    assert app.store.settings()["title_icon"] == "cat"
    app.store.save_settings(title_icon="from a newer version")
    assert client.get("/").status_code == client.get("/look").status_code == live(app).status_code == 200


def test_only_its_owner_sees_it(app, client, household):
    client.post("/settings", data={"title": "Secret garden", "title_icon": "plant"})
    kim = household[3]
    assert all("Secret garden" not in kim.get(page).text for page in ("/", "/shared", "/family", "/print"))
