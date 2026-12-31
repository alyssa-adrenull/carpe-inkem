import re
from datetime import date, timedelta

import pytest

from carpeinkem import checkins
from carpeinkem.server import create_app

WED = date(2026, 12, 30)
SUNDAY = 6


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.all()[0])
    app.store.save_settings(timezone="America/New_York")
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    assert c.post("/login", data={"password": "pw"}).status_code == 302
    return c


def page_day(client):
    return date.fromisoformat(re.search(r'name="day" value="([^"]+)"', client.get("/checkin").text)[1])


def test_daily(app, client):
    assert app.test_client().get("/checkin").location == "/login"
    assert "Turn on check-ins" in client.get("/checkin").text and "/checkin" not in re.search(r'<div class="bar">.*?</form>', client.get("/").text, re.S)[0]
    client.post("/checkin/settings", data={"pace": "day", "ask": ["calm", "sleep", "nope"]})
    assert app.store.settings()["checkin_asks"] == ["sleep", "calm"]
    assert ">Check in</a>" in client.get("/").text
    now = page_day(client)
    client.post("/checkin", data={"day": now, "pace": "day", "sleep": "4", "calm": "9"})
    assert app.store.checkins.answers("day", now) == {"sleep": 4} and ">Check in</a>" not in client.get("/").text
    client.post("/checkin", data={"day": now, "pace": "day", "calm": "2"})  # the answer that's there stays
    assert app.store.checkins.answers("day", now) == {"sleep": 4, "calm": 2}
    # A missed day can be filled in, but not one long gone or still to come.
    past = now - timedelta(2)
    assert client.post("/checkin", data={"day": past, "pace": "day", "sleep": "1"}).location == f"/checkin?day={past}"
    for bad in (now + timedelta(1), now - timedelta(30), "x"):
        assert client.post("/checkin", data={"day": bad, "pace": "day", "sleep": "1"}).status_code == 400
    assert client.post("/checkin", data={"day": now, "pace": "week", "sleep": "1"}).status_code == 409
    client.post("/checkin/remove", data={"day": now, "pace": "day"})
    assert app.store.checkins.done("day", past, now) == {past}
    assert client.post("/checkin/off").location == "/account#checkins"
    assert not app.store.checkins.done("day", past, now) and app.store.settings()["checkin"] == ""
    assert client.post("/checkin", data={"day": now, "pace": "day", "sleep": "1"}).status_code == 400


def test_nothing_picked(app, client):
    client.post("/checkin/settings", data={"pace": "day"})
    client.post("/checkin/settings", data={"pace": "hourly", "ask": "sleep"})
    assert app.store.settings()["checkin"] == ""
    client.post("/checkin/settings", data={"pace": "day", "ask": "sleep"})
    client.post("/checkin", data={"day": page_day(client), "pace": "day"})
    assert "Pick an answer first" in client.get("/checkin").text


def test_weekly_is_one_a_week(app):
    c = app.store.checkins
    assert c.due("week", WED, SUNDAY) and not c.due("", WED, SUNDAY)
    c.save("day", WED, {"sleep": "3"})  # from before the change to weekly
    assert c.due("week", WED, SUNDAY)
    c.save("week", c.day_for("week", WED, SUNDAY), {"sleep": "5"})
    friday, sunday = WED + timedelta(2), WED + timedelta(4)
    assert c.day_for("week", friday, SUNDAY) == WED and not c.due("week", friday, SUNDAY)
    assert c.day_for("week", sunday, SUNDAY) == sunday and c.due("week", sunday, SUNDAY)


def test_look_back(app):
    c = app.store.checkins
    for back, answer in ((0, "4"), (1, "5"), (7, "3"), (21, "2"), (200, "1")):
        c.save("day", WED - timedelta(back), {"sleep": answer})
    back = c.look_back(WED, SUNDAY)
    assert back["starts"][-1] == date(2026, 12, 27) and len(back["starts"]) == checkins.WEEKS
    row, = back["rows"]
    assert row["weeks"][-4:] == [2, None, 3, 4.5] and row["says"] == "Up from 3.0 last week"
    assert [checkins.compare(*x) for x in ((None, 3), (3, None), (3, 3.1), (2, 3))] == [
        "Nothing yet this week", "This week", "About the same as last week", "Down from 3.0 last week"]


def test_nothing_else_shows_it(app, client):
    """The privacy page promises this."""
    client.post("/checkin/settings", data={"pace": "day", "ask": "sleep"})
    client.post("/shared", data={"name": "Home"})
    pages = ["/year", "/print", "/shared", "/family", "/screen", "/widgets", "/reminders", "/big-days", "/alerts", "/people", "/look", "/account", "/find/1"]
    pictures = [f"/preview/{name}.png" for name in ("desk", "today", "family")]
    get = lambda p: re.sub(rb"\.png\?\d+", b".png", client.get(p).data)  # the address of a preview has the time in it
    before = {p: get(p) for p in pages + pictures}
    client.post("/checkin", data={"day": page_day(client), "pace": "day", "sleep": "1"})
    client.get("/checkin")  # shows the message once
    for p, was in before.items():
        assert get(p) == was, p


def test_privacy_page_says_so(app):
    page = app.test_client().get("/privacy").text
    assert 'id="checkins"' in page and "only show to you: on the check-in page" in page
