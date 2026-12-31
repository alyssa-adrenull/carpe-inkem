"""Changing Google events, against a small stand-in for Google that works the way its documentation says."""
import html
import json
import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlsplit
from zoneinfo import ZoneInfo

import pytest

from carpeinkem import google
from carpeinkem.server import create_app, refresh_all

NY = ZoneInfo("America/New_York")
ME, FAMILY, TEAM = "me@example.com", "family@group.calendar.google.com", "team@group.calendar.google.com"
MONTH = "/?month=2027-03"


class FakeGoogle:
    def __init__(self):
        self.calendars = [
            {"id": ME, "summary": ME, "primary": True, "accessRole": "owner"},
            {"id": FAMILY, "summary": "Family", "accessRole": "writer"},
            {"id": TEAM, "summary": "Team", "accessRole": "reader"}]
        self.events = {ME: {}, FAMILY: {}, TEAM: {}}
        self.log, self.revoked, self.scope, self.down, self.signed_out, self.n = [], [], " ".join(google.SCOPES), False, False, 0

    def put(self, calendar, event_id, start, end, **more):
        """An event. Days are given as dates, and times as local times in New York."""
        def when(t):
            return {"date": t} if len(t) == 10 else {"dateTime": datetime.fromisoformat(t).replace(tzinfo=NY).isoformat(), "timeZone": NY.key}

        self.n += 1
        self.events[calendar][event_id] = {"id": event_id, "updated": f"v{self.n}", "etag": f'"{self.n}"', "status": "confirmed", "summary": event_id,
                                           "start": when(start), "end": when(end), "organizer": {"self": True}} | more
        return self.events[calendar][event_id]

    def call(self, method, host, path, body="", headers=None):
        if self.down:
            raise OSError("no route")
        parts = urlsplit(path)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.log.append((method, unquote(parts.path), query, body))
        if host == google.TOKENS:
            f = {k: v[0] for k, v in parse_qs(body).items()}
            if parts.path == "/revoke":
                self.revoked.append(f["token"])
                return 200, {}
            if f["client_secret"] != "secret":
                return 401, {"error": "invalid_client"}
            if self.signed_out or f.get("code") in ("bad", "check"):
                return 400, {"error": "invalid_grant"}
            return 200, {"access_token": "access", "expires_in": 3599, "scope": self.scope} | ({"refresh_token": "refresh"} if "code" in f else {})
        assert headers["Authorization"] == "Bearer access"
        if parts.path == google.CALENDARS:
            return 200, {"items": self.calendars}
        _, _, _, _, calendar, _, *rest = unquote(parts.path).split("/")
        events = self.events[calendar]
        if method == "POST":
            self.n += 1
            event_id = f"new{self.n}"
            events[event_id] = json.loads(body) | {"id": event_id, "updated": f"v{self.n}", "etag": f'"{self.n}"', "organizer": {"self": True}}
            return 200, events[event_id]
        if not rest:
            return 200, {"items": [e for e in events.values() if "recurrence" not in e]}
        event = events.get(rest[0])
        if not event:
            return 404, {"error": {"errors": [{"reason": "notFound"}]}}
        if method == "DELETE":
            del events[rest[0]]
            return 204, {}
        if method == "PATCH":
            if headers["If-Match"] != event["etag"]:
                return 412, {}
            for k, v in json.loads(body).items():
                event[k] = {n: x for n, x in (event[k] | v).items() if x is not None} if isinstance(v, dict) else v
            self.n += 1
            event |= {"updated": f"v{self.n}", "etag": f'"{self.n}"'}
        return 200, event

    def sent(self, method):
        """The last change of a kind: its path, query and fields."""
        _, path, query, body = [x for x in self.log if x[0] == method and "/calendars/" in x[1]][-1]
        return path.split("/events")[-1], query, json.loads(body or "{}")


@pytest.fixture
def fake(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(google, "call", fake.call)
    monkeypatch.setattr("carpeinkem.server.BACK", timedelta(4000))
    monkeypatch.setattr("carpeinkem.server.AHEAD", timedelta(4000))
    return fake


@pytest.fixture
def app(tmp_path, fake):
    app = create_app(tmp_path, "pw", client=google.Client("id", "secret", "https://cal.example.com"))
    app.store = app.accounts.store(app.accounts.all()[0])
    app.store.save_settings(timezone=NY.key)
    return app


def sign_in(app):
    c = app.test_client()
    c.post("/login", data={"password": "pw", "name": "owner"})
    return c


def connect(c, code="good"):
    there = c.post("/google/connect").location
    assert there.startswith("https://accounts.google.com/")
    state = parse_qs(urlsplit(there).query)["state"][0]
    c.get("/google/back", query_string={"state": state, "code": code})
    return c.get("/settings").text


@pytest.fixture
def client(app, fake):
    fake.put(ME, "haircut", "2027-03-10T09:00", "2027-03-10T10:00", location="Main Street")
    c = sign_in(app)
    connect(c)
    return c


def row(c, title, path=MONTH):
    """What the edit form gets for an event, or None if it can't be changed."""
    found = re.search(rf'<(button|div) class="event"[^>]*?(?:data-event="([^"]*)")?>\s*(?:<b>[^<]*</b> )?{re.escape(title)}\s*<', c.get(path).text)
    assert found, title
    r = json.loads(html.unescape(found[2])) if found[2] else {"fixed": True}
    return None if r.get("fixed") else r


def save(c, r, **changes):
    data = {k: r[k] or "" for k in ("title", "location", "first_day", "last_day", "start_time", "end_time", "updated")} | {"repeat": "none"}
    data |= {"all_day": "" if r["start_time"] else "1"} | changes
    return c.post(f"/google/events/{r['google']}/{r['id']}", data=data)


def new(**kw):
    return {"title": "Tea", "first_day": "2027-03-12", "last_day": "2027-03-12", "start_time": "15:00", "end_time": "16:00", "repeat": "none"} | kw


def test_not_set_up_means_not_mentioned(tmp_path):
    c = sign_in(create_app(tmp_path, "pw"))
    assert "Connect Google" not in c.get("/screen").text and c.post("/google/connect").status_code == 404
    assert not any("Google Calendar" in c.get(path).text for path in ("/terms", "/privacy", "/credits"))


def test_the_front_page_leads_to_what_happens_with_google_data(app):
    visitor = app.test_client()
    assert 'href="/privacy#google"' in visitor.get("/").text and 'id="google"' in visitor.get("/privacy").text
    assert all("Google Calendar" in visitor.get(path).text for path in ("/terms", "/credits"))


def test_connecting(app, client, fake):
    page = client.get("/settings").text
    assert ME in page and "Family" in page and "can&#39;t be changed from here" in page or "can't be changed from here" in page
    assert row(client, "haircut")["location"] == "Main Street"
    saved = app.store.google._rows("SELECT refresh FROM google_accounts")
    assert saved == [{"refresh": "refresh"}] and "refresh" not in str(app.store.google.accounts())
    # Someone else's link back, a no, and a bad code change nothing.
    for query in ({"state": "x", "code": "good"}, {"code": "good"}):
        client.get("/google/back", query_string=query)
        assert "didn&#39;t start here" in client.get("/settings").text
    assert "Try connecting again" in connect(client, "bad") and len(app.store.google.accounts()) == 1
    # Google lets people untick what they're asked for.
    fake.scope = google.SCOPES[0]
    assert "both boxes" in connect(client) and fake.revoked == ["access"]


def test_private_marks_are_kept(app, client, fake):
    fake.put(ME, "secret", "2027-03-11T09:00", "2027-03-11T10:00", visibility="private")
    refresh_all(app.accounts, 0)
    found = app.store.google.events(date(2027, 3, 1), date(2027, 4, 1), NY, 0)
    assert {e.title: e.private for e, _ in found} == {"haircut": False, "secret": True} and "visibility" in google.FIELDS


def test_only_picked_calendars_are_kept(app, client, fake):
    fake.put(FAMILY, "picnic", "2027-03-13", "2027-03-14")
    fake.put(TEAM, "standup", "2027-03-14T09:00", "2027-03-14T09:15")
    refresh_all(app.accounts, 0)
    assert "picnic" not in client.get(MONTH).text
    account = app.store.google.accounts()[0]
    ids = {c["name"]: c["id"] for c in account["calendars"]}
    client.post(f"/google/{account['id']}/calendars", data={"show": [ids["Family"], ids["Team"]]})
    page = client.get(MONTH).text
    assert "picnic" in page and "standup" in page and "haircut" not in page
    assert row(client, "standup") is None  # it can only be read
    assert "haircut" not in str(app.store.google._rows("SELECT events FROM google_calendars"))
    client.post("/events", data=new(calendar=f"g{ids['Team']}"))
    assert "isn&#39;t connected anymore" in client.get("/").text


def test_changing_one_event_sends_only_what_changed(app, client, fake):
    r = row(client, "haircut")
    assert save(client, r, title="Haircut!").location == "/?month=2027-03"
    path, query, body = fake.sent("PATCH")
    assert (path, body, query["sendUpdates"]) == ("/haircut", {"summary": "Haircut!"}, "none")
    r = row(client, "Haircut!")  # shown right away
    save(client, r, start_time="11:00", end_time="11:30")
    assert fake.sent("PATCH")[2]["start"] == {"date": None, "dateTime": "2027-03-10T11:00:00-05:00", "timeZone": NY.key}
    save(client, row(client, "Haircut!"), all_day="1", start_time="", end_time="")
    assert fake.events[ME]["haircut"]["start"] == {"date": "2027-03-10"} and fake.events[ME]["haircut"]["end"] == {"date": "2027-03-11"}
    r = row(client, "Haircut!")
    assert (r["last_day"], r["start_time"]) == ("2027-03-10", None)
    before = len([x for x in fake.log if x[0] == "PATCH"])
    save(client, r)  # nothing to save
    assert len([x for x in fake.log if x[0] == "PATCH"]) == before


def test_changes_made_at_google_meanwhile_are_kept(app, client, fake):
    r = row(client, "haircut")
    fake.put(ME, "haircut", "2027-03-10T14:00", "2027-03-10T15:00")
    save(client, r, title="Old")
    page = client.get(MONTH).text
    assert "changed in Google since" in page and fake.events[ME]["haircut"]["summary"] == "haircut"
    r = row(client, "haircut")
    assert r["start_time"] == "14:00"
    del fake.events[ME]["haircut"]
    save(client, r, title="Old")
    page = client.get(MONTH).text
    assert "isn&#39;t in Google Calendar anymore" in page and "haircut" not in page


def series(fake, **more):
    fake.put(ME, "yoga", "2027-01-05T18:00", "2027-01-05T19:00", recurrence=["RRULE:FREQ=WEEKLY"], **more)
    for day in ("2027-03-09", "2027-03-16"):
        fake.put(ME, "yoga_" + day, f"{day}T18:00", f"{day}T19:00", summary="yoga " + day[-2:], recurringEventId="yoga", **more)


def test_repeating_events(app, client, fake):
    series(fake)
    refresh_all(app.accounts, 0)
    r = row(client, "yoga 16")
    assert r["series"]
    save(client, r, title="Just this one")
    assert fake.sent("PATCH")[0] == "/yoga_2027-03-16"
    # Every repeat: the first one moves by the clock where it repeats, on the other side of the clocks changing too.
    r = row(client, "yoga 09")
    save(client, r, start_time="17:30", end_time="19:00", every="1")
    path, _, body = fake.sent("PATCH")
    assert path == "/yoga" and body == {
        "start": {"dateTime": "2027-01-05T17:30:00-05:00", "timeZone": NY.key}, "end": {"dateTime": "2027-01-05T19:00:00-05:00", "timeZone": NY.key}}
    # Things that need the rule itself rewritten are left to Google.
    count = len(fake.log)
    for changes in ({"first_day": "2027-03-10", "last_day": "2027-03-10"}, {"all_day": "1"}):
        save(client, r, every="1", **changes)
        assert "open the event in Google Calendar" in client.get(MONTH).text
    assert not [x for x in fake.log[count:] if x[0] == "PATCH"]
    client.post(f"/google/events/{r['google']}/{r['id']}/delete")
    assert "yoga" in fake.events[ME] and r["id"] not in fake.events[ME]
    client.post(f"/google/events/{r['google']}/yoga_2027-03-16/delete", data={"every": "1"})
    assert "yoga" not in fake.events[ME]


def test_series_from_another_time_zone():
    tokyo = ZoneInfo("Asia/Tokyo")
    first = {"start": {"dateTime": "2027-01-06T08:00:00+09:00", "timeZone": tokyo.key}}
    before = {"first_day": "2027-03-16", "last_day": "2027-03-16", "start_time": "19:00", "end_time": "20:00"}
    moved = google.shifted(first, before, before | {"start_time": "19:30"}, NY)  # 8:30 there, now that New York is an hour closer
    assert moved["start"] == {"dateTime": "2027-01-06T08:30:00+09:00", "timeZone": tokyo.key}
    assert moved["end"]["dateTime"] == "2027-01-06T09:00:00+09:00"
    with pytest.raises(ValueError):  # the same day here, but not there
        google.shifted(first, before, before | {"start_time": "09:00"}, NY)


def test_guests_hear_about_it_only_if_asked(app, client, fake):
    guests = [{"self": True, "responseStatus": "accepted"}]
    fake.put(ME, "dinner", "2027-03-11T19:00", "2027-03-11T21:00", attendees=guests)
    fake.put(ME, "invited", "2027-03-11T12:00", "2027-03-11T13:00", attendees=guests, organizer={})
    fake.put(ME, "no thanks", "2027-03-11T13:00", "2027-03-11T14:00", attendees=[{"self": True, "responseStatus": "declined"}], organizer={})
    fake.put(ME, "birthday", "2027-03-11", "2027-03-12", eventType="birthday")
    refresh_all(app.accounts, 0)
    r = row(client, "dinner")
    assert r["guests"] and row(client, "invited") is None and row(client, "birthday") is None and "no thanks" not in client.get(MONTH).text
    save(client, r, title="Supper", tell="1")
    assert fake.sent("PATCH")[1]["sendUpdates"] == "all"
    client.post(f"/google/events/{r['google']}/dinner/delete")
    assert fake.sent("DELETE")[1]["sendUpdates"] == "none"
    # Even if someone makes up the request.
    client.post(f"/google/events/{r['google']}/invited/delete")
    assert "invited" in fake.events[ME]


def test_adding(app, client, fake):
    here = f"g{app.store.google.shown()[0]['id']}"
    assert f'value="{here}"' in client.get("/").text
    client.post("/events", data=new(calendar=here, location="Café"))
    body = fake.sent("POST")[2]
    assert body == {"summary": "Tea", "location": "Café", "start": {"dateTime": "2027-03-12T15:00:00-05:00", "timeZone": NY.key},
                    "end": {"dateTime": "2027-03-12T16:00:00-05:00", "timeZone": NY.key}}
    assert "Tea" in client.get(MONTH).text and not app.store.own_rows()
    for form, rule in (
        ({"repeat": "weekly", "until": "2027-05-01"}, "FREQ=WEEKLY;UNTIL=20270502T035900Z"),
        ({"repeat": "daily", "until": "2027-05-01", "all_day": "1"}, "FREQ=DAILY;UNTIL=20270501"),
        ({"repeat": "monthly", "first_day": "2027-03-31", "last_day": "2027-03-31"}, "FREQ=MONTHLY;BYMONTHDAY=28,29,30,31;BYSETPOS=-1"),
        ({"repeat": "monthly", "pattern": "nth"}, "FREQ=MONTHLY;BYDAY=2FR"),
        ({"repeat": "weekly", "step": "2", "pattern": "4,6"}, "FREQ=WEEKLY;INTERVAL=2;BYDAY=SU,FR;WKST=SU")):
        client.post("/events", data=new(calendar=here, **form))
        assert fake.sent("POST")[2]["recurrence"] == ["RRULE:" + rule]
    # One of ours moves there only once Google has it, and reminders and events with an invite stay.
    client.post("/events", data=new(title="Ours"))
    client.post("/events/1/invite", data={"host": "Aly"})
    client.post("/events/1", data=new(title="Ours", calendar=here))
    assert "Turn its invite off" in client.get("/").text and len(app.store.own_rows()) == 1
    client.post("/events/1/invite/off")
    fake.down = True
    client.post("/events/1", data=new(title="Ours", calendar=here))
    assert "Google didn&#39;t answer" in client.get("/").text and len(app.store.own_rows()) == 1
    fake.down = False
    client.post("/events/1", data=new(title="Ours", calendar=here))
    assert not app.store.own_rows() and fake.sent("POST")[2]["summary"] == "Ours"
    client.post("/reminders", data={"reminder": "doctor", "title": "Checkup", "first_day": "2027-03-12", "times": ["09:00"]})
    client.post("/events/1", data=new(title="Checkup", calendar=here))
    assert "Reminders stay" in client.get("/").text and app.store.own_rows()


def test_when_google_is_down_or_signs_someone_out(app, client, fake):
    fake.down = True
    refresh_all(app.accounts, 0)
    assert "haircut" in client.get(MONTH).text and "Couldn't update (no answer)" in client.get("/settings").text
    fake.down, fake.signed_out = False, True
    app.store.google._run("UPDATE google_accounts SET expires = 0")
    refresh_all(app.accounts, 0)
    assert "sign in again" in client.get(MONTH).text and "haircut" in client.get(MONTH).text
    count = len(fake.log)
    refresh_all(app.accounts, 0)
    assert len(fake.log) == count  # it doesn't keep asking
    fake.signed_out = False
    connect(client)
    assert "sign in again" not in client.get(MONTH).text and len(app.store.google.accounts()) == 1


def test_a_download_from_before_a_change_is_dropped(app, client, fake, monkeypatch):
    keep = app.store.google._events

    def slow(self, client_, account, c, *dates):
        found = keep(client_, account, c, *dates)
        self._touched(c)  # someone saves a change right then
        return found

    fake.events[ME]["haircut"]["summary"] = "too old"
    monkeypatch.setattr(google.Google, "_events", slow)
    refresh_all(app.accounts, 0)
    assert "too old" not in client.get(MONTH).text


def test_leaving(app, client, fake, monkeypatch):
    monkeypatch.setattr("carpeinkem.store.download", lambda *_: b"")
    client.post("/links", data={"name": "My link", "url": "https://calendar.google.com/calendar/ical/me%40example.com/private-1/basic.ics"})
    assert "“My link” below is a private link" in client.get("/settings").text
    client.post(f"/google/{app.store.google.accounts()[0]['id']}/disconnect")
    assert fake.revoked == ["refresh"] and "haircut" not in client.get(MONTH).text and fake.events[ME]
    # Deleting an account lets go of Google too.
    path = re.search(r'value="http://localhost(/join/[^"]+)"', client.post("/people/invite").text)[1]
    sam = app.test_client()
    sam.post(path, data={"name": "sam", "password": "long enough", "again": "long enough"})
    connect(sam)
    assert row(sam, "haircut") and "haircut" not in client.get(MONTH).text
    sam.post("/account/delete", data={"current": "long enough"})
    assert fake.revoked == ["refresh", "refresh"]


def test_the_command_that_checks_the_setup(fake, monkeypatch, capsys):
    for name, value in (("ID", "id"), ("SECRET", "wrong"), ("SITE", "https://cal.example.com")):
        monkeypatch.setenv("CARPEINKEM_GOOGLE_" + name, value)
    assert google.main() == 1 and "doesn't know" in capsys.readouterr().out
    monkeypatch.setenv("CARPEINKEM_GOOGLE_SECRET", "secret")
    assert google.main() == 0
    monkeypatch.setenv("CARPEINKEM_GOOGLE_SITE", "cal.example.com/x")
    assert google.main() == 1
    monkeypatch.setenv("CARPEINKEM_GOOGLE_ID", "")
    assert google.from_env() is None
