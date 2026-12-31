"""Travel times, and the alert when it's time to leave."""
import html
import json
import re

import pytest

from carpeinkem import alerts, google, trips
from test_carpeinkem import PHONE, app, at, client, event, household, sent, shared_rows  # noqa: F401
from test_google import ME, NY, FakeGoogle, connect, sign_in
from carpeinkem.server import create_app, refresh_all

DAY = {"first_day": "2027-05-12", "last_day": "2027-05-12", "start_time": "15:00", "end_time": "16:00"}


def rows(c, month="2027-05"):
    """What the calendar page's forms get, by title."""
    found = [json.loads(html.unescape(x)) for x in re.findall(r'data-event="([^"]*)"', c.get(f"/?month={month}").text)]
    return {r["title"]: r for r in found}


@pytest.fixture
def leaves(sent):
    """What would go out in the minute up to a time, to each phone."""
    def leaves(app, *when, since=60):
        sent.clear()
        for phone in app.accounts.phones():
            app.accounts.checked(phone["id"], at(*when) - since)
        alerts.send_due(app.accounts, at(*when))
        return sorted((url[-1], m["title"], m["body"]) for url, m in sent if m["tag"].startswith("leave"))
    return leaves


def phone_on(c, name="0"):
    c.post("/alerts", data=PHONE | {"endpoint": f"https://web.push.apple.com/{name}"})


def test_an_alert_when_its_time_to_leave(app, client, leaves, sent):
    phone_on(client)
    client.post("/events", data=event(**DAY, travel="25", location="12 Main St"))
    client.post("/events", data=event(**DAY | {"title": "No travel"}))
    client.post("/events", data=event(**DAY | {"title": "Fair"}, all_day="1", travel="30"))
    assert rows(client)["Dentist"]["travel"] == 25 and rows(client)["No travel"]["travel"] == 0
    assert leaves(app, 2027, 5, 12, 14, 34) == leaves(app, 2027, 5, 12, 14, 36, 30) == []
    assert leaves(app, 2027, 5, 12, 14, 35) == [("0", "Time to leave", "To be there at 3 pm")]
    # Only once, late if the server was down, and not after it has begun.
    sent.clear()
    alerts.send_due(app.accounts, at(2027, 5, 12, 14, 36))
    assert not sent
    assert len(leaves(app, 2027, 5, 12, 14, 59, since=3000)) == 1 and leaves(app, 2027, 5, 12, 15, 0, 1, since=3000) == []
    app.store.save_settings(alert_text="full")
    assert leaves(app, 2027, 5, 12, 14, 35) == [("0", "Time to leave for Dentist", "3 pm · 25 minutes away · 12 Main St")]
    # A form without the field leaves it alone, an empty one takes it away, and a wrong one changes nothing.
    client.post("/events/1", data=event(**DAY | {"start_time": "14:00"}))
    assert len(leaves(app, 2027, 5, 12, 13, 35)) == 1
    for bad in ("-5", "1441", "soon", "1.5", "²"):
        client.post("/events/1", data=event(**DAY | {"title": "Wrong"}, travel=bad))
    assert "Give the travel time in minutes" in client.get("/").text and "Wrong" not in rows(client)
    client.post("/events/1", data=event(**DAY, travel=""))
    assert rows(client)["Dentist"]["travel"] == 0 and list(app.store.trips(1)) == ["3"]


def test_leaving_the_day_before_and_repeats(app, client, leaves):
    phone_on(client)
    client.post("/events", data=event(**DAY | {"start_time": "00:30", "end_time": "02:00"}, travel="60", repeat="weekly", step="1"))
    client.post("/events", data=event(**DAY | {"title": "Flight", "start_time": "00:30", "end_time": "02:00"}, travel="60"))
    assert leaves(app, 2027, 5, 11, 23, 30) == [("0", "Time to leave", "To be there at Wed, May 12, 12:30 am")]
    app.store.save_settings(alert_text="full")
    assert leaves(app, 2027, 5, 11, 23, 30) == [("0", "Time to leave", "Wed, May 12, 12:30 am: Dentist\nWed, May 12, 12:30 am: Flight")]
    assert leaves(app, 2027, 5, 18, 23, 30) == [("0", "Time to leave for Dentist", "Wed, May 19, 12:30 am · 60 minutes away")]


def test_a_reminder_can_have_both_alerts(app, client, leaves, sent):
    phone_on(client)
    reminder = {"reminder": "doctor", "title": "Dr. Lee", "first_day": "2027-05-12", "times": ["15:00"], "repeat": "none",
                "until": "", "location": "", "alert": "30", "travel": "30"}
    client.post("/reminders", data=reminder)
    assert 'name="travel" min="0" max="1440" inputmode="numeric" value="30"' in client.get("/reminders/1").text
    assert len(leaves(app, 2027, 5, 12, 14, 30)) == 1 and [m["title"] for _, m in sent] == ["Time to leave", "Reminder"]


def test_a_number_used_again_has_no_travel_time(app, client):
    client.post("/events", data=event(**DAY, travel="25"))
    client.post("/events/1/delete")
    client.post("/events", data=event(**DAY | {"title": "New"}))
    assert rows(client)["New"]["id"] == 1 and rows(client)["New"]["travel"] == 0


def test_travel_times_on_shared_calendars_are_each_persons_own(app, client, household, leaves):
    sam, sam_store, sam_account, kim, *_ = household
    for i, c in enumerate((client, sam, kim)):
        phone_on(c, i)
    client.post("/events", data=event(**DAY, travel="25"))
    client.post("/events/1", data=event(**DAY, travel="25", calendar="1"))  # moved there with it
    assert not app.store.trips(1) and rows(client)["Dentist"]["travel"] == 25
    assert rows(sam)["Dentist"]["travel"] == 0 and "25" not in str(rows(sam)["Dentist"])
    sam.post("/events/1?cal=1", data=event(**DAY, travel="60", calendar="1"))
    assert [url for url, *_ in leaves(app, 2027, 5, 12, 14)] == ["1"] and [url for url, *_ in leaves(app, 2027, 5, 12, 14, 35)] == ["0"]
    # Everyone's move along to another shared calendar, but only for the people in it.
    client.post("/shared", data={"name": "Club"})
    client.post("/events/1?cal=1", data=event(**DAY, calendar="2"))
    assert app.accounts.shared.store({"id": 2}).travelers(1) == {1: 25} and not shared_rows(app)
    client.post("/events/1?cal=2", data=event(**DAY, calendar="1"))
    sam.post("/events/1?cal=1", data=event(**DAY, travel="60", calendar="1"))
    sam.post("/shared/1/leave")
    assert app.accounts.shared.store({"id": 1}).travelers(1) == {1: 25}


def test_linked_calendars(app, client, leaves):
    phone_on(client)
    link = app.store.add_link("Work", "https://example.com/a.ics")
    data = [["Standup", f"2027-05-{d}T19:00:00+00:00", f"2027-05-{d}T20:00:00+00:00", "Office"] for d in (12, 13)]
    data += [["Secret", "2027-05-12T19:00:00+00:00", "2027-05-12T20:00:00+00:00", "Lab", True], ["Fair", "2027-05-12", "2027-05-13", ""]]
    with app.store.db() as db:
        db.execute("UPDATE links SET events = ?, tried = 9e9", (json.dumps(data),))
    found = rows(client)
    assert found["Standup"]["fixed"] and found["Standup"]["start_time"] == "15:00" and "Fair" not in found
    for title in ("Standup", "Secret"):
        assert client.post("/travel", data={"trip": found[title]["trip"], "travel": "20", "month": "2027-05"}).location == "/?month=2027-05"
    app.store.save_settings(alert_text="full")
    assert leaves(app, 2027, 5, 12, 14, 40) == [("0", "Time to leave", "3 pm: Private event\n3 pm: Standup")]
    assert leaves(app, 2027, 5, 13, 14, 40) == [("0", "Time to leave for Standup", "3 pm · 20 minutes away · Office")]
    client.post("/travel", data={"trip": found["Standup"]["trip"], "travel": ""})
    assert leaves(app, 2027, 5, 12, 14, 40) == [("0", "Time to leave", "To be there at 3 pm")]  # not whose private event
    for bad in ("l9:abc", "1", "", "g1:x", f"l{link}:" + "x" * 2000):
        client.post("/travel", data={"trip": bad, "travel": "20"})
        assert len(app.store.trips(1)) == 1
    app.store.delete_link(link)
    assert not app.store.trips(1)


def test_google_calendars(tmp_path, monkeypatch, leaves):
    fake = FakeGoogle()
    monkeypatch.setattr(google, "call", fake.call)
    app = create_app(tmp_path, "pw", client=google.Client("id", "secret", "https://cal.example.com"))
    app.store = app.accounts.store(app.accounts.all()[0])
    app.store.save_settings(timezone=NY.key)
    for d in (12, 13):
        fake.put(ME, f"class_202705{d}T190000Z", f"2027-05-{d}T15:00", f"2027-05-{d}T16:00", summary="Class", recurringEventId="class")
    fake.put(ME, "party", "2027-05-12T18:00", "2027-05-12T19:00", attendees=[{}], organizer={})
    c = sign_in(app)
    connect(c)
    phone_on(c)
    found = rows(c)
    party, r = found["party"], found["Class"]
    assert party["fixed"] and r["travel"] == 0
    form = {k: r[k] or "" for k in ("title", "location", "first_day", "last_day", "start_time", "end_time", "updated", "trip")}
    c.post(f"/google/events/{r['google']}/{r['id']}", data=form | {"repeat": "none", "travel": "20"})
    c.post("/travel", data={"trip": party["trip"], "travel": "30"})
    # Every repeat has it, and a move from here to Google keeps it.
    assert all(len(leaves(app, 2027, 5, d, 14, 40)) == 1 for d in (12, 13)) and len(leaves(app, 2027, 5, 12, 17, 30)) == 1
    c.post("/events", data=event(**DAY | {"title": "Tea"}, travel="10"))
    c.post("/events/1", data=event(**DAY | {"title": "Tea"}, calendar=f"g{r['google']}"))
    assert rows(c)["Tea"]["travel"] == 10 and not app.store.own_rows() and "1" not in app.store.trips(1)
    c.post(f"/google/events/{r['google']}/{r['id']}/delete")
    assert len(app.store.trips(1)) == 3
    app.store.google.disconnect(None)
    assert not app.store.trips(1)


def test_trouble_with_travel_times_never_holds_up_reminders(app, client, sent, monkeypatch):
    phone_on(client)
    client.post("/reminders", data={"reminder": "other", "title": "Tea", "first_day": "2027-05-12", "times": ["15:00"], "repeat": "none", "alert": "0"})
    app.accounts.checked(app.accounts.phones()[0]["id"], at(2027, 5, 12, 14, 59))
    monkeypatch.setattr(trips, "due", lambda *_: 1 / 0)
    alerts.send_due(app.accounts, at(2027, 5, 12, 15))
    assert [m["title"] for _, m in sent] == ["Reminder"]
