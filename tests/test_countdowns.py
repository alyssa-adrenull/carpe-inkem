"""Countdowns to share, which open from a link without an account."""
import re
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from carpeinkem import countdowns
from test_carpeinkem import app, client, join, today  # noqa: F401

SOON = str(today() + timedelta(45))


def typed(**kw):
    return {"title": "Robin & Kai's wedding", "day": SOON, "start": "", "zone": "America/New_York", "icon": "💍", "theme": "rose", "note": "Bring <b>shoes</b>", "host": "Aly"} | kw


def make(client, **kw):
    """Make one, and return its page and the guests' link."""
    page = client.post("/countdowns", data=typed(**kw)).location
    return page, re.search(r'value="http://localhost(/countdown/[^"]+)"', client.get(page).text)[1]


def at(*when, zone="America/New_York"):
    return datetime(*when, tzinfo=ZoneInfo(zone)).timestamp()


def test_a_guest_opens_it_without_an_account(app, client):
    client.post("/events", data={"title": "Private thing", "first_day": SOON, "last_day": SOON, "all_day": "1", "repeat": "none"})
    page, link = make(client)
    seen = app.test_client().get(link)
    assert seen.status_code == 200 and "Set-Cookie" not in seen.headers and 'content="noindex"' in seen.text
    assert "Robin &amp; Kai&#39;s wedding" in seen.text and '<b class="big">45</b>' in seen.text and "From Aly" in seen.text and "&lt;b&gt;shoes" in seen.text
    assert "Private thing" not in seen.text and "Sign out" not in seen.text
    assert "wedding" not in re.search("<title>.*?</title>", seen.text)[0]  # chat apps show it
    assert "45 days" in client.get("/countdowns").text
    for path in ("/countdowns", page):
        assert app.test_client().get(path).location == "/login"


def test_changing_keeps_the_link_and_deleting_ends_it(app, client):
    page, link = make(client)
    assert client.post(page, data=typed(title="The big day", start="15:00", zone="Europe/Paris")).location == page
    seen = app.test_client().get(link).text
    assert "The big day" in seen and "at 3 pm (Paris time)" in seen and 'data-part="seconds"' in seen and "wedding" not in seen.replace("weddings", "")
    other, *_ = join(app, client, "sam")
    assert other.get(page).location == "/countdowns" and other.post(page, data=typed()).location == "/countdowns"
    other.post(page + "/off")
    assert "The big day" in app.test_client().get(link).text
    client.post(page + "/off")
    gone = app.test_client().get(link)
    assert gone.status_code == 404 and "This countdown is gone" in gone.text
    with app.accounts.db() as db:
        assert not db.execute("SELECT * FROM countdown_links").fetchall()


@pytest.mark.parametrize("bad, words", [
    ({"title": " "}, "Write what"), ({"day": "x"}, "Check the day"), ({"start": "25:00"}, "Check the day"), ({"day": "2020-01-01"}, "Pick today or a later"),
    ({"day": "2199-01-01"}, "next 10 years"), ({"zone": "Mars"}, "time zone"), ({"zone": ""}, "time zone")])
def test_mistakes_are_explained(client, bad, words):
    page = client.post("/countdowns", data=typed(note="Typed this") | bad)
    assert page.status_code == 200 and words in page.text and "Typed this" in page.text
    assert 'id="countdown-' not in client.get("/countdowns").text


def test_counting():
    row = {"day": "2027-03-15", "start": "", "zone": "America/New_York"}
    def state(now, **kw):
        found = countdowns.count(row | kw, now)
        return found["state"], found["days"], found["left"]
    # A day counts by the calendar there, also across the 23-hour day when the clocks change.
    assert state(at(2027, 3, 13, 23)) == ("counting", 2, 3600) and state(at(2027, 3, 14, 0)) == ("counting", 1, 23 * 3600)
    assert state(at(2027, 3, 15, 0)) == ("here", 0, 24 * 3600) and state(at(2027, 3, 16, 1))[:2] == ("over", 1)
    timed = {"start": "15:00", "zone": "Europe/Paris"}
    assert state(at(2027, 3, 14, 15, zone="Europe/Paris"), **timed) == ("counting", 1, 24 * 3600)
    assert state(at(2027, 3, 15, 14, zone="Europe/Paris"), **timed) == ("counting", 0, 3600)
    assert state(at(2027, 3, 15, 15, zone="Europe/Paris"), **timed) == ("here", 0, 9 * 3600)
    assert countdowns.parts(2 * 86400 + 3 * 3600 + 4 * 60 + 5.9) == {"days": 2, "hours": 3, "minutes": 4, "seconds": 5}


def test_the_day_itself_and_after(app, client, monkeypatch):
    _, link = make(client)
    guest, now = app.test_client(), time.time()
    def later(days):
        monkeypatch.setattr(countdowns.clock, "time", lambda: now + days * 86400)
        app.accounts.countdowns.tidy()
        return guest.get(link)
    assert "It&#39;s today!" in later(45).text and "was yesterday" in later(46).text
    assert "was 30 days ago" in later(75).text and later(76).status_code == 404
    with app.store.db() as db:
        assert not db.execute("SELECT * FROM shared_countdowns").fetchall()


def test_starts_from_what_is_coming_up(app, client):
    app.store.add_big_days([("wedding", "Jo & Sam", *map(int, SOON.split("-")), 0)])
    page = client.get("/countdowns").text
    assert f'data-title="Jo &amp; Sam&#39;s wedding" data-day="{SOON}"' in page


def test_a_deleted_account_takes_its_links_along(app, client):
    sam, _, account, _ = join(app, client, "sam")
    _, link = make(sam)
    assert client.post(f"/people/{account['id']}/remove", data={"name": "sam"}).status_code == 302 and not app.accounts.get(account["id"])
    assert app.test_client().get(link).status_code == 404
    app.accounts.countdowns.tidy()
    with app.accounts.db() as db:
        assert not db.execute("SELECT * FROM countdown_links").fetchall()


def test_there_is_a_limit(client, monkeypatch):
    monkeypatch.setattr(countdowns, "MOST", 1)
    make(client)
    assert "room for 1" in client.post("/countdowns", data=typed()).text


@pytest.mark.simple
def test_newcomers_see_no_link_to_it_until_its_on(client):
    for path in ("/big-days", "/trips"):
        page = client.get(path)
        assert page.status_code == 200 and 'href="/countdowns"' not in page.text
