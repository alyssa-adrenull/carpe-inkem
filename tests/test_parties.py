"""Invites to an event, and the replies from people without an account."""
import re
import time
from datetime import timedelta

import icalendar
import pytest

from carpeinkem import parties
from test_carpeinkem import app, client, event, household, today  # noqa: F401

SOON = (today() + timedelta(9)).isoformat()


def party(**kw):
    return event(title="Game night", first_day=SOON, last_day=SOON, start_time="19:00", end_time="22:00", location="12 Elm St") | kw


def invite(client, app, cal="", **kw):
    """Add an event with an invite, and return its page and the guests' link."""
    client.post("/events", data=party(calendar=cal, **kw))
    rows = (app.accounts.shared.store({"id": 1}) if cal else app.store).own_rows()
    page = f"/events/{rows[-1]['id']}/invite" + (f"?cal={cal}" if cal else "")
    assert client.post(page, data={"host": "Aly", "note": "Bring snacks"}).location == page
    return page, link_on(client.get(page).text)


def link_on(page):
    return re.search(r'value="http://localhost(/party/[^"]+)"', page)[1]


def reply(guest, link, **kw):
    return guest.post(link, data={"name": "Robin", "answer": "yes", "people": "2", "words": "Can't wait"} | kw)


def guests(app):
    with app.store.db() as db:
        return [dict(r) for r in db.execute("SELECT * FROM guests")]


def test_a_guest_replies_without_an_account(app, client):
    client.post("/events", data=event(title="Private thing"))
    page, link = invite(client, app)
    guest = app.test_client()
    seen = guest.get(link)
    assert "Set-Cookie" not in seen.headers and "Private thing" not in seen.text and "Sign out" not in seen.text
    for words in ("Aly invites you to", "Game night", "12 Elm St", "Bring snacks", "7 pm to 10 pm", "New York time"):
        assert words in seen.text
    assert "Game night" not in re.search("<title>.*?</title>", seen.text)[0]  # chat apps show it
    answer = reply(guest, link)
    assert answer.location == link
    cookies = answer.headers.getlist("Set-Cookie")
    assert len(cookies) == 1 and cookies[0].startswith("guest=") and f"Path={link}" in cookies[0] and "HttpOnly" in cookies[0]
    assert "See you there!" in guest.get(link).text and "Robin" in guest.get(link).text
    # Someone else with the link sees nothing of it.
    assert "Robin" not in app.test_client().get(link).text
    assert "1 new reply to Game night" in client.get("/").text
    host = client.get(page).text
    assert "Robin" in host and "and 1 more" in host and "<b>2</b> coming" in host and "Can&#39;t wait" in host and "New</span>" in host
    assert "new reply" not in client.get("/").text and "New</span>" not in client.get(page).text


def test_a_guest_changes_or_deletes_their_reply(app, client):
    page, link = invite(client, app)
    guest, other = app.test_client(), app.test_client()
    reply(guest, link)
    reply(other, link, name="Kai", answer="maybe", people="1")
    reply(guest, link, answer="no", people="5")
    assert [(g["name"], g["answer"], g["people"]) for g in guests(app)] == [("Robin", "no", 1), ("Kai", "maybe", 1)]
    assert "1 new" not in client.get("/").text and "2 new replies" in client.get("/").text
    other.post(link, data={"take_back": "1"})
    assert [g["name"] for g in guests(app)] == ["Robin"] and "Kai" not in other.get(link).text
    client.post(f"{page}/{guests(app)[0]['id']}/remove")
    assert not guests(app)


def test_bad_replies_are_explained_without_a_cookie(app, client):
    _, link = invite(client, app)
    guest = app.test_client()
    for bad, words in (({"name": " "}, "Add your name"), ({"answer": "x"}, "Pick whether"), ({"people": "21"}, "Between 1 and 20"), ({"people": "-1"}, "Between 1")):
        page = reply(guest, link, **{"words": "Typed this"} | bad)
        assert page.status_code == 400 and words in page.text and "Typed this" in page.text and "Set-Cookie" not in page.headers
    assert not guests(app)
    assert guest.post(link, data={"name": "x", "answer": "yes"}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    for _ in range(26):
        reply(guest, link)
    page = reply(guest, link)
    assert page.status_code == 429 and "Wait 15 minutes" in page.text and "Password" not in page.text


def test_an_invite_has_a_limit(app, client, monkeypatch):
    monkeypatch.setattr(parties, "MAX_REPLIES", 1)
    _, link = invite(client, app)
    guest = app.test_client()
    reply(guest, link)
    assert reply(guest, link, name="Robin B").status_code == 302  # changing one still works
    assert "take any more" in reply(app.test_client(), link).text and len(guests(app)) == 1


def test_a_deleted_event_never_shows_the_next_one(app, client):
    page, link = invite(client, app)
    reply(app.test_client(), link)
    client.post(page.replace("/invite", "/delete"))
    assert not guests(app)
    client.post("/events", data=party(title="Surgery"))
    assert app.store.own_rows()[0]["id"] == int(page.split("/")[2])  # the number is used again
    gone = app.test_client().get(link)
    assert gone.status_code == 404 and "Surgery" not in gone.text and "This invite is gone" in gone.text
    assert app.test_client().get(link + "/event.ics").status_code == 404
    assert "Make the invite" in client.get(page).text


def test_turning_an_invite_off(app, client):
    page, link = invite(client, app)
    reply(app.test_client(), link)
    client.post(page + "/off")
    assert app.test_client().get(link).status_code == 404 and not guests(app) and app.store.own_rows()
    client.post(page, data={"host": "Aly"})
    assert link_on(client.get(page).text) != link


def test_what_cant_have_an_invite(app, client):
    past = (today() - timedelta(3)).isoformat()
    for kw, words in (({"repeat": "weekly"}, "happen once"), ({"first_day": past, "last_day": past}, "already over")):
        client.post("/events", data=party(**kw))
        page = f"/events/{app.store.own_rows()[-1]['id']}/invite"
        assert client.post(page, data={"host": "Aly"}).location == "/" and words in client.get("/").text
    client.post("/reminders", data={"reminder": "doctor", "title": "Checkup", "first_day": SOON, "times": "09:00", "repeat": "none", "alert": "0"})
    row = app.store.own_rows()[-1]
    assert row["reminder"] and client.post(f"/events/{row['id']}/invite", data={"host": "Aly"}).location == "/"
    with app.store.db() as db:
        assert not db.execute("SELECT * FROM parties").fetchall()
    assert client.get("/events/999/invite").location == "/"
    page, link = invite(client, app)
    client.post(page.removesuffix("/invite"), data=party(repeat="weekly"))
    assert "can&#39;t repeat" in client.get("/").text and "Game night" in app.test_client().get(link).text


def test_only_people_with_the_event_see_replies(app, client, household):
    sam, *_, kim, _, _ = household
    page, link = invite(client, app, cal="1")
    reply(app.test_client(), link)
    assert "people they share this calendar with" in app.test_client().get(link).text
    assert "Robin" in sam.get(page).text
    for path in (page, page.replace("?", "/off?"), page.replace("?", "/1/remove?")):
        assert kim.post(path, data={"host": "Kim"}).status_code == 404
    assert kim.get(page).status_code == 404 and app.test_client().get(page).location == "/login"
    own, _ = invite(client, app)
    assert "Robin" not in sam.get(own).text and sam.get(own).location == "/"


def test_the_link_survives_a_move_to_a_shared_calendar(app, client, household):
    page, link = invite(client, app)
    guest = app.test_client()
    reply(guest, link)
    client.post(page.removesuffix("/invite"), data=party(calendar="1", title="Bigger game night"))
    assert not app.store.own_rows() and not guests(app)
    there = guest.get(link).text
    assert "Bigger game night" in there and "Robin" in there
    assert "Robin" in household[0].get("/events/1/invite?cal=1").text
    client.post("/shared/1/delete", data={"name": "Household"})
    assert guest.get(link).status_code == 404


def test_invites_go_with_the_account(app, client, household):
    sam, sam_store, account, *_ = household
    _, link = invite(sam, type("Sams", (), {"store": sam_store}))
    assert app.test_client().get(link).status_code == 200
    app.accounts.remove(account)
    assert app.test_client().get(link).status_code == 404
    app.accounts.parties.tidy()
    with app.accounts.db() as db:
        assert not db.execute("SELECT * FROM party_links").fetchall()


def test_old_invites_are_deleted(app, client, monkeypatch):
    page, link = invite(client, app)
    guest, now = app.test_client(), time.time()
    reply(guest, link)
    monkeypatch.setattr(parties.clock, "time", lambda: now + 20 * 86400)
    app.accounts.parties.tidy()
    assert "This event is over" in guest.get(link).text
    reply(guest, link, name="Late")
    assert [g["name"] for g in guests(app)] == ["Robin"]
    monkeypatch.setattr(parties.clock, "time", lambda: now + 41 * 86400)
    app.accounts.parties.tidy()
    assert guest.get(link).status_code == 404 and not guests(app) and app.store.own_rows()


def test_calendar_file(app, client):
    _, link = invite(client, app)
    made = icalendar.Calendar.from_ical(app.test_client().get(link + "/event.ics").data).walk("VEVENT")[0]
    start = made.decoded("dtstart")
    assert made["summary"] == "Game night" and start.astimezone(parties.ZoneInfo("America/New_York")).isoformat().startswith(f"{SOON}T19:00")
    assert link in made["description"]
    _, link = invite(client, app, all_day="1", title="Camping", last_day=(today() + timedelta(10)).isoformat())
    made = icalendar.Calendar.from_ical(app.test_client().get(link + "/event.ics").data).walk("VEVENT")[0]
    assert made.decoded("dtend") - made.decoded("dtstart") == timedelta(2)


def test_invited_text_is_escaped(app, client):
    page, link = invite(client, app, title="<script>alert(1)</script>")
    reply(app.test_client(), link, name="<img src=x>", words="<b>hi</b>")
    assert "<script>alert(1)" not in app.test_client().get(link).text
    assert "<script>alert(1)" not in client.get(page).text and "<img src=x>" not in client.get(page).text


@pytest.mark.parametrize("path", ("/privacy", "/terms"))
def test_the_privacy_page_covers_guests(app, path):
    assert "invite" in app.test_client().get(path).text
