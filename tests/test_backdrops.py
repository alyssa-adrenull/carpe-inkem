"""Patterns and photos behind the calendar, on the site and on screens."""
import io
import re
from datetime import date
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from carpeinkem import backdrops, photos, sources, templates
from carpeinkem.backdrops import PATTERNS, READABLE, STRENGTHS, Backdrop
from carpeinkem.canvas import Canvas
from carpeinkem.cli import make_image
from carpeinkem.palettes import BLACK, PALETTES, SHADES, WHITE, contrast, own_theme, other_shade, themes
from tests.test_carpeinkem import join, jpeg
from tests.test_decor import SCREENS, app, client  # noqa: F401

DAY = date(2027, 1, 13)


@pytest.fixture(autouse=True)
def roomy(monkeypatch):
    monkeypatch.setattr(photos, "ROOM", 0)


def add(client, where="site_backdrop", data=None):
    return client.post("/backgrounds", data={"for": where, "photo": (io.BytesIO(data or jpeg()), "a.jpg")}, content_type="multipart/form-data")


def picture(template, screen, back=None, theme="classic", shade="light", **more):
    w, h, palette = screen
    return make_image({"screen": {"width": w, "height": h, "palette": palette, "theme": theme, "shade": shade}, "template": template,
                       "extras": sources.sample_extras(DAY), "backdrop": back} | more, Path("."), DAY, sources.sample(DAY)).convert("RGB")


def every_theme():
    mine = own_theme("full", {"paper": "#7a7a7a"})  # as hard as it gets
    return [t for shade in SHADES for t in themes("full", shade).values()] + [mine, other_shade("full", mine)]


@pytest.mark.parametrize("strength", STRENGTHS)
def test_words_on_the_site_stay_readable(strength):
    for theme in every_theme():
        words = backdrops.words(theme)
        least = min(READABLE, contrast(words, theme.paper))
        for name in PATTERNS:
            assert contrast(words, backdrops.mark(theme, name, strength)) >= least, (theme.name, name)
        # The darkest and the brightest spot a photo could have, under what's put over it.
        show = backdrops.FADES[strength] * (1 - backdrops.veil(theme, strength))
        for spot in (BLACK, WHITE):
            under = backdrops._blend(theme.paper, spot, show)
            assert contrast(words, under) >= least - .1, (theme.name, spot)
            assert contrast(theme.ink, under) >= least - .1
    for shade in SHADES:  # and they can all be seen
        for theme in themes("full", shade).values():
            assert all(contrast(backdrops.mark(theme, n, strength), theme.paper) > 1.08 for n in PATTERNS)


@pytest.mark.parametrize("template", list(templates.available()))
@pytest.mark.parametrize("screen", SCREENS)
def test_screens_keep_everything_they_draw(template, screen):
    """Only bare paper changes, and not right beside words."""
    def noisy():
        buffer = io.BytesIO()
        Image.effect_noise((600, 400), 120).convert("RGB").save(buffer, "JPEG")
        return buffer.getvalue()

    palette = screen[2]
    for shade in SHADES:
        plain = picture(template, screen, shade=shade)
        theme = themes(palette, shade)["classic"]
        empty = {theme.paper} | ({theme.light} if theme.light else set())
        picks = [Backdrop("dots", "clear"), Backdrop("gingham", "clear")] + ([Backdrop("photo:x", "clear", noisy)] if palette == "full" else [])
        for back in picks:
            made = picture(template, screen, back, shade=shade)
            assert made != plain
            changed = ImageChops.difference(plain, made)
            for color in empty:
                changed.paste(0, mask=backdrops._same(plain, color))
            assert changed.getbbox() is None, back
            assert not PALETTES[palette].exact or {color for _, color in made.getcolors()} <= set(PALETTES[palette].colors)


def test_room_around_words_and_photos():
    c = Canvas(600, 400, "full", 1.0)
    c.text(100, 100, "Dentist", 20)
    c.photo(Image.new("RGB", (100, 80), WHITE), 300, 200)
    c.line(0, 350, 600, 350)
    backdrops.lay(c, Backdrop("photo:x", "clear", lambda: jpeg(color=(0, 0, 0))))
    assert min(c.image.getpixel((99, 110))) > 240 and c.image.getpixel((350, 240)) == WHITE  # beside a letter, and in a white photo
    gray = c.image.getpixel((500, 50))
    assert gray == pytest.approx((102,) * 3, abs=2)
    assert max(c.image.getpixel((500, 348))) < 115  # a line on its own doesn't glow


def test_drawings_are_whole_or_not_there():
    c = Canvas(600, 400, "full", 1.0)
    c.text(0, 20, "Something long enough to get in the way of a few of them", 18)
    backdrops.lay(c, Backdrop("hearts", "clear"))
    clean = Canvas(600, 400, "full", 1.0)
    backdrops.lay(clean, Backdrop("hearts", "clear"))
    px = backdrops.tile("hearts", 1.0).width
    box = lambda i, x, y: i.crop((int(px * x) - 13, int(px * y) - 13, int(px * x) + 13, int(px * y) + 13))
    assert box(c.image, .75, .75).tobytes() == box(clean.image, .75, .75).tobytes() != Image.new("RGB", (26, 26), WHITE).tobytes()
    where = (int(px * 1.25) - 13, int(px * .25) - 13, int(px * 1.25) + 13, int(px * .25) + 13)  # one that the words are in the way of
    words = Canvas(600, 400, "full", 1.0)
    words.text(0, 20, "Something long enough to get in the way of a few of them", 18)
    assert c.image.crop(where).tobytes() == words.image.crop(where).tobytes() != clean.image.crop(where).tobytes()


def test_the_same_picture_every_time():
    """Or an e-ink screen would redraw for nothing."""
    for name in PATTERNS:
        backdrops.tile.cache_clear()
        one = backdrops.tile(name, 1.5).tobytes()
        backdrops.tile.cache_clear()
        assert one == backdrops.tile(name, 1.5).tobytes()
    assert repr(Backdrop("dots", "soft", lambda: b"")) == repr(Backdrop("dots", "soft"))  # what the displays' ETag is made from


def test_picking_a_pattern(app, client):
    assert "body::before" not in client.get("/").text
    page = client.get("/look").text
    assert all(f'value="{name}"' in page for name in PATTERNS)
    assert client.post("/settings", data={"back": "look", "site_backdrop": "dots"}).location == "/look#background"
    page = client.get("/").text
    assert "body::before" in page and "mask: url(data:image/png" in page
    assert "body::before" not in client.get("/journal").text
    client.post("/settings", data={"back": "look", "site_backdrop": "</style>", "site_backdrop_strength": "huge"})
    s = app.store.settings()
    assert (s["site_backdrop"], s["site_backdrop_strength"], s["live_backdrop"], s["backdrop"]) == ("dots", "soft", "", "")
    client.post("/settings", data={"site_shade": "auto"})
    assert client.get("/").text.count("--veil:") == 2  # one for the dark
    client.post("/settings", data={"back": "look", "site_backdrop": ""})
    assert "body::before" not in client.get("/").text


def test_each_kind_of_screen_has_its_own(app, client):
    get = lambda: client.get("/preview/desk.png").data
    eink = get()
    assert client.post("/settings", data={"back": "wall", "live_backdrop": "hearts"}).location == "/screen#background"
    assert get() == eink
    assert 'value="paper"' not in client.get("/screen").text and "Your own photo" not in client.get("/screen").text
    client.post("/settings", data={"back": "wall", "backdrop": "dots"})
    assert get() != eink
    client.post("/settings", data={"display": "live"})
    assert "Your own photo" in client.get("/screen").text
    with_hearts = get()
    client.post("/settings", data={"back": "wall", "live_backdrop": ""})
    assert get() != with_hearts


def test_photos(app, client):
    mine = app.store.backdrops
    assert add(client).location == "/look#background"
    (name,) = mine.names()
    assert app.store.settings()["site_backdrop"] == f"photo:{name}" and app.store.settings()["live_backdrop"] == ""
    assert f"/backgrounds/{name}.jpg" in client.get("/").text
    assert Image.open(io.BytesIO(client.get(f"/backgrounds/{name}.jpg").data)).size == (800, 600)
    assert all(b"JFIF" not in p.read_bytes() for p in mine.folder.iterdir())  # encrypted
    client.post("/settings", data={"display": "live"})
    before = client.get("/preview/month.png").data
    assert add(client, "live_backdrop", jpeg(color=(10, 90, 30))).location == "/screen#background"
    assert client.get("/preview/month.png").data != before and len(mine.names()) == 2
    # Someone else can't see it or use it.
    other = join(app, client, "sam")[0]
    assert other.get(f"/backgrounds/{name}.jpg").status_code == 404
    other.post("/settings", data={"site_backdrop": f"photo:{name}"})
    assert "body::before" not in other.get("/").text
    # Gone everywhere once it's removed, also from a look that still names it.
    client.post(f"/backgrounds/{name}/remove", data={"for": "site_backdrop"})
    assert app.store.settings()["site_backdrop"] == "" and client.get(f"/backgrounds/{name}.jpg").status_code == 404 and len(list(mine.folder.iterdir())) == 2
    app.store.save_settings(site_backdrop=f"photo:{name}")
    assert "body::before" not in client.get("/").text


def test_photo_limits(app, client):
    assert "Pick a photo first" in client.get(client.post("/backgrounds", data={"for": "site_backdrop"}).location).text
    add(client, data=b"not a photo")
    assert "read as a photo" in client.get("/look").text and app.store.backdrops.names() == []
    for i in range(backdrops.MOST + 1):
        add(client, data=jpeg(color=(i, 0, 0)))
    assert len(app.store.backdrops.names()) == backdrops.MOST and len(list(app.store.backdrops.folder.iterdir())) == 2 * backdrops.MOST
    page = client.get("/look").text
    assert "Remove one first" in page and not re.search('type="file"', page)


def test_it_works_with_a_garland_and_widgets(app, client):
    from carpeinkem import looks
    dress = looks.Dress(("heart",), "Happy birthday!")
    plain = picture("desk", (1280, 800, "full"), dress=dress)
    made = picture("desk", (1280, 800, "full"), Backdrop("dots", "clear"), dress=dress)
    assert made.size == plain.size and made != plain
