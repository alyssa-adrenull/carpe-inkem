"""Looks kept under a name, switched by season and sent to someone."""
import io
import json
from datetime import date

import pytest

from carpeinkem import lettering, photos, saved_looks
from carpeinkem.store import DEFAULTS
from tests.test_carpeinkem import app, client, join, jpeg  # noqa: F401

ALL = list(saved_looks.PARTS)


def keep(c, name, parts=ALL, **settings):
    """Change some settings, then save how it looks."""
    if settings:
        c.post("/settings", data=settings)
    c.post("/looks", data={"name": name, "parts": parts})


def mine(store, name):
    return next(x for x in store.saved_looks.all() if x["name"] == name)


def test_every_part_is_a_real_setting():
    for part in saved_looks.PARTS.values():
        assert part.sends in ("yes", "ask", "never") and all(k in DEFAULTS for k in part.settings)


def test_saving_and_switching(app, client):
    s = app.store
    keep(client, "Cozy  winter", site_theme="old-paper", site_shade="dark", live_theme="rose", theme="garden", site_text="large", confetti="0")
    client.post("/look/calendars", data={"own": "purple"})
    keep(client, "Spring", site_theme="garden", site_shade="light", live_theme="garden", site_text="normal", confetti="1")
    page = client.get("/look").text
    assert "Cozy winter" in page and page.count('aria-pressed="true"><div class="mini"') >= 2  # Spring and the theme it has
    assert client.post(f"/looks/{mine(s, 'Cozy winter')['id']}/use", data={"back": "look"}).location == "/look#saved"
    now = s.settings()
    assert (now["site_theme"], now["site_shade"], now["live_theme"], now["site_text"], now["confetti"]) == ("old-paper", "dark", "rose", "large", False)
    assert now["calendar_colors"] == {}  # automatic again, as it was
    assert "Go back to how it was" in client.get("/look").text
    client.post("/looks/back")
    now = s.settings()
    assert (now["site_theme"], now["site_text"], now["confetti"], now["calendar_colors"]) == ("garden", "normal", True, {"own": "purple"})


def test_only_what_was_ticked(app, client):
    keep(client, "Just text", ["text"], site_text="largest", site_theme="rose")
    client.post("/settings", data={"site_text": "normal", "site_theme": "ocean"})
    client.post(f"/looks/{mine(app.store, 'Just text')['id']}/use")
    assert (app.store.settings()["site_text"], app.store.settings()["site_theme"]) == ("largest", "ocean")
    keep(client, "Nothing", [])
    assert "at least one" in client.get("/looks").text and len(app.store.saved_looks.all()) == 1


def test_mixed_colors(app, client):
    s = app.store
    colors = {"paper": "#102030", "highlight": "#ff8800", "c0": "#aabbcc", "c1": "#ccbbaa", "c2": "#88ff88", "c3": "#ffff00"}
    keep(client, "Mine", site_theme="own", **colors)
    keep(client, "Rosy", site_theme="rose")
    assert "site_colors" not in mine(s, "Rosy")["look"]
    client.post("/settings", data={"site_theme": "own"} | colors | {"paper": "#ffffff"})
    client.post(f"/looks/{mine(s, 'Rosy')['id']}/use")
    assert s.settings()["site_colors"]["paper"] == "#ffffff"  # still there to go back to
    client.post(f"/looks/{mine(s, 'Mine')['id']}/use")
    assert s.settings()["site_colors"] == colors and "#102030" in client.get("/look").text


def test_calendar_colors_of_other_calendars_stay(app, client):
    s = app.store
    link = s.add_link("Work", "https://example.com/a.ics")
    client.get("/look")
    client.post("/look/calendars", data={f"link{link}": "red"})
    keep(client, "One")
    s.delete_link(link)
    other = s.add_link("Club", "https://example.com/b.ics"), s.add_link("Team", "https://example.com/c.ics")
    client.get("/look")
    client.post("/look/calendars", data={f"link{other[1]}": "teal", "own": "pink"})
    client.post(f"/looks/{mine(s, 'One')['id']}/use")
    assert s.settings()["calendar_colors"][f"link{other[1]}"] == "teal" and "own" not in s.settings()["calendar_colors"]


def test_changing_and_deleting(app, client):
    s = app.store
    keep(client, "One", site_theme="rose")
    keep(client, "one")
    assert "already have a look called one" in client.get("/looks").text
    keep(client, "<b>Two")
    look_id = mine(s, "One")["id"]
    client.post(f"/looks/{look_id}", data={"name": "<B>two"})
    assert "already have" in (page := client.get("/looks").text) and "<b>Two" not in page and "&lt;b&gt;Two" in page
    client.post(f"/looks/{look_id}", data={"name": "ONE"})
    client.post("/settings", data={"site_theme": "ocean"})
    client.post(f"/looks/{look_id}/update", data={"parts": ["colors"]})
    assert mine(s, "ONE")["look"] == {"site_theme": "ocean", "site_shade": "light"}
    client.post("/looks/seasons", data={"winter": look_id, "spring": mine(s, "<b>Two")["id"]})
    client.post(f"/looks/{look_id}/delete")
    assert s.settings()["season_looks"] == {"spring": mine(s, "<b>Two")["id"]}
    for path in f"/looks/{look_id}/use", f"/looks/{look_id}/update", f"/looks/{look_id}":
        client.post(path, data={"name": "x", "parts": "colors"})
        assert "there anymore" in client.get("/looks").text


@pytest.mark.parametrize("month, north, below", [(12, "winter", "summer"), (2, "winter", "summer"), (3, "spring", "fall"), (8, "summer", "winter"), (11, "fall", "spring")])
def test_which_season(month, north, below):
    assert saved_looks.season(date(2027, month, 1), False) == north and saved_looks.season(date(2027, month, 28), True) == below


def test_switching_by_season(app, client, monkeypatch):
    s, when = app.store, ["winter"]
    monkeypatch.setattr(saved_looks, "season", lambda day, south: when[0])
    keep(client, "Cozy", site_theme="old-paper")
    keep(client, "Fresh", site_theme="garden")
    theme = lambda: (client.get("/"), s.settings()["site_theme"])[1]
    client.post("/looks/seasons", data={"winter": mine(s, "Cozy")["id"], "spring": mine(s, "Fresh")["id"], "south": "0"})
    assert theme() == "old-paper"  # right away, for the season it is
    client.post("/settings", data={"site_theme": "rose"})
    client.post("/looks/seasons", data={"winter": mine(s, "Cozy")["id"], "south": "0", "spring": mine(s, "Fresh")["id"]})
    assert theme() == "rose"  # a change stays until the next one
    when[0] = "spring"
    assert theme() == "garden"
    client.post("/looks/back")
    assert theme() == "rose"
    when[0] = "summer"
    assert theme() == "rose"  # nothing picked for it
    when[0] = "winter"
    app.test_client().get(f"/screen.png?key={app.accounts.all()[0]['screen_key']}")
    assert s.settings()["site_theme"] == "old-paper"  # a screen is enough


def test_seasons_south_of_the_equator(app, client):
    keep(client, "One")
    assert "Winter, from December 1" in client.get("/looks").text
    app.store.save_settings(weather_place={"name": "Sydney", "lat": -33.9, "lon": 151.2})
    assert "Winter, from June 1" in client.get("/looks").text
    client.post("/looks/seasons", data={"south": "0"})
    assert "Winter, from December 1" in client.get("/looks").text


def test_sending_one(app, client):
    sam, store, account, _ = join(app, client, "sam")
    client.post("/look/calendars", data={"own": "pink"})
    keep(client, "Cozy", site_theme="rose", site_text="largest")
    look_id = mine(app.store, "Cozy")["id"]
    for to, says in ("nobody", "Nobody here"), (app.accounts.all()[0]["name"], "already yours"):
        client.post(f"/looks/{look_id}/send", data={"to": to, "parts": "colors"})
        assert says in client.get("/looks").text
    # Whatever the form says, calendar colors stay here, and text size wasn't ticked.
    client.post(f"/looks/{look_id}/send", data={"to": " Sam ", "parts": ["colors", "calendars"]})
    assert "not answered yet" in client.get("/looks").text
    sent = app.accounts.sent_looks.waiting(account["id"])
    assert [x["look"] for x in sent] == [{"site_theme": "rose", "site_shade": "light"}]
    assert "sent you a look: Cozy" in sam.get("/").text and "sent you a look" not in client.get("/").text
    before = store.settings()
    keep(sam, "Cozy")
    sam.post(f"/looks/sent/{sent[0]['id']}/keep")
    assert store.settings() == before and [x["name"] for x in store.saved_looks.all()] == ["Cozy", "Cozy 2"]
    assert "sent you" not in sam.get("/").text and "not answered yet" not in client.get("/looks").text
    sam.post(f"/looks/{mine(store, 'Cozy 2')['id']}/use")
    assert store.settings()["site_theme"] == "rose" and store.settings()["site_text"] == "normal"


def test_nobody_else_can_answer_or_flood(app, client):
    sam, store, account, _ = join(app, client, "sam")
    kim, kims, _, _ = join(app, client, "kim")
    keep(client, "Cozy")
    look_id = mine(app.store, "Cozy")["id"]
    for _ in range(saved_looks.MOST_TO_ONE + 1):
        client.post(f"/looks/{look_id}/send", data={"to": "sam", "parts": "colors"})
    sent = app.accounts.sent_looks.waiting(account["id"])
    assert len(sent) == saved_looks.MOST_TO_ONE and "to answer first" in client.get("/looks").text
    kim.post(f"/looks/sent/{sent[0]['id']}/keep")
    kim.post(f"/looks/sent/{sent[0]['id']}/remove")
    kim.post(f"/looks/{look_id}/use")
    assert not kims.saved_looks.all() and len(app.accounts.sent_looks.waiting(account["id"])) == len(sent)
    sam.post(f"/looks/sent/{sent[0]['id']}/remove")
    client.post(f"/looks/sent/{sent[1]['id']}/remove")
    assert len(app.accounts.sent_looks.waiting(account["id"])) == len(sent) - 2
    app.accounts.remove(account)
    with app.accounts.db() as db:
        assert not db.execute("SELECT 1 FROM sent_looks").fetchone()


def test_a_look_from_a_later_version(app, client):
    """Going back to an older version leaves settings it doesn't know alone."""
    with app.store.db() as db:
        db.execute("INSERT INTO saved_looks (name, look) VALUES ('New', ?)", (json.dumps({"site_theme": "rose", "sparkles": 9}),))
    client.post("/looks/1/use")
    assert app.store.settings()["site_theme"] == "rose" and "sparkles" not in app.store.settings() and client.get("/looks").status_code == 200


def test_fonts_and_celebrations_are_in_it(app, client):
    usual = {k: DEFAULTS[k] for k in ("font", "shower", "shower_amount", "confetti")}
    font = next(f for f in lettering.FONTS if f != usual["font"])
    keep(client, "Fancy", font=font, shower="hearts", shower_amount="little")
    client.post("/settings", data={"font": usual["font"], "shower": "confetti", "shower_amount": "off"})
    client.post(f"/looks/{mine(app.store, 'Fancy')['id']}/use")
    s = app.store.settings()
    assert (s["font"], s["shower"], s["shower_amount"], s["confetti"]) == (font, "hearts", "little", True)


def test_photos_are_never_sent():
    look = {"site_theme": "rose", "site_backdrop": "photo:abc", "live_backdrop": "dots"}
    assert saved_looks.for_someone(look, set(look)) == {"site_theme": "rose", "live_backdrop": "dots"}


def test_backgrounds_are_in_it_but_photos_stay_here(app, client, monkeypatch):
    monkeypatch.setattr(photos, "ROOM", 0)
    sam, store, account, _ = join(app, client, "sam")
    client.post("/backgrounds", data={"for": "site_backdrop", "photo": (io.BytesIO(jpeg()), "a.jpg")})
    photo = app.store.settings()["site_backdrop"]
    assert photo.startswith("photo:")
    keep(client, "Hills", live_backdrop="hearts", backdrop="dots", site_backdrop_strength="clear")
    client.post("/settings", data={"site_backdrop": "", "live_backdrop": "", "backdrop": "", "site_backdrop_strength": "soft"})
    look_id = mine(app.store, "Hills")["id"]
    client.post(f"/looks/{look_id}/use")
    s = app.store.settings()
    assert [s[k] for k in ("site_backdrop", "live_backdrop", "backdrop", "site_backdrop_strength")] == [photo, "hearts", "dots", "clear"]
    client.post(f"/looks/{look_id}/send", data={"to": "sam", "parts": ["background"]})
    (sent,) = app.accounts.sent_looks.waiting(account["id"])
    assert sent["look"]["live_backdrop"] == "hearts" and sent["look"]["backdrop"] == "dots" and "photo:" not in json.dumps(sent["look"])


def test_styles_and_emoji_are_in_it(app, client):
    client.post("/look/calendars", data={"own": "", "own-emoji": "🦷"})
    keep(client, "Dots", event_style="dot", calendar_boxes="rounded")
    client.post("/look/calendars", data={"own": "", "own-emoji": ""})
    keep(client, "Plain", event_style="stripe", calendar_boxes="square")
    for name, found in (("Dots", ("dot", "rounded", {"own": "🦷"})), ("Plain", ("stripe", "square", {}))):
        client.post(f"/looks/{mine(app.store, name)['id']}/use")
        assert tuple(app.store.settings()[k] for k in ("event_style", "calendar_boxes", "calendar_emoji")) == found
    assert saved_looks.PARTS["style"].sends == "yes" and saved_looks.PARTS["calendars"].sends == "never"  # emoji are by calendar
