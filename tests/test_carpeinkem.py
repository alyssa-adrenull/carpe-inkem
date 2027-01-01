import colorsys
import html
import io
import json
import re
import socket
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from dateutil.rrule import rrulestr
from PIL import Image

from carpeinkem import alerts, bills, daily, holidays, lettering, lists, looks, mail, memories, morning, pages, puns, push, quick, repeats, showers, sky, sources, store as store_module, templates, vault, weather, welcome, widgets, zodiac
from carpeinkem.canvas import Canvas, default_scale
from carpeinkem.cli import draw, main, make_image
from carpeinkem.model import Event, lay_out_row
from carpeinkem.palettes import FULL, HUES, PALETTES, SHADES, contrast, fitted, other_shade, own_theme, pick_theme, text_on, themes, to_hex
from carpeinkem.server import create_app, night_left
from carpeinkem.server import refresh_all
from carpeinkem.store import occurrences

KEY = "ab" * 32
NY = ZoneInfo("America/New_York")
ICS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//t//t//EN
BEGIN:VEVENT
UID:1
DTSTAMP:20260101T000000Z
DTSTART:20261230T023000Z
DTEND:20261230T033000Z
SUMMARY:Late call
END:VEVENT
BEGIN:VEVENT
UID:2
DTSTAMP:20260101T000000Z
DTSTART;VALUE=DATE:20261224
DTEND;VALUE=DATE:20261227
SUMMARY:Holiday
END:VEVENT
BEGIN:VEVENT
UID:3
DTSTAMP:20260101T000000Z
DTSTART;TZID=America/New_York:20261201T090000
DTEND;TZID=America/New_York:20261201T093000
RRULE:FREQ=WEEKLY
EXDATE;TZID=America/New_York:20261215T090000
SUMMARY:Standup
END:VEVENT
BEGIN:VEVENT
UID:4
DTSTAMP:20260101T000000Z
DTSTART:20261228T150000Z
STATUS:CANCELLED
SUMMARY:Off
END:VEVENT
END:VCALENDAR
"""


def test_ics_time_zones_repeats_and_cancellations():
    events = sources.read_ics(ICS, date(2026, 12, 1), date(2027, 1, 1), NY)
    by = {}
    for e in events:
        by.setdefault(e.title, []).append(e)
    assert by["Late call"][0].start == datetime(2026, 12, 29, 21, 30)
    assert (by["Holiday"][0].first_day, by["Holiday"][0].last_day) == (date(2026, 12, 24), date(2026, 12, 26))
    assert sorted(e.start.day for e in by["Standup"]) == [1, 8, 22, 29]
    assert "Off" not in by


def test_repeats():
    assert list(occurrences(date(2026, 1, 31), "monthly", date(2026, 2, 1), date(2026, 5, 1))) == [
        date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]
    assert list(occurrences(date(2024, 2, 29), "yearly", date(2027, 1, 1), date(2029, 1, 1))) == [
        date(2027, 2, 28), date(2028, 2, 29)]
    assert list(occurrences(date(2020, 1, 1), "weekly", date(2026, 12, 28), date(2027, 1, 10), date(2027, 1, 1))) == [
        date(2026, 12, 30)]


@pytest.mark.parametrize("repeat, patterns", [
    ("daily", [""]), ("weekly", ["", "0,1,2,3,4", "6,0", "0,6", "1,3", "5,6"]), ("monthly", ["", "nth", "last"]), ("yearly", ["", "nth", "last"])])
def test_repeats_match_calendar_programs(repeat, patterns):
    """Our dates against another program reading the rule we'd give Google, which checks both."""
    for first in (date(2026, 12, 28) + timedelta(n) for n in range(0, 64, 3)):
        for pattern in patterns:
            for step in (1, 2, 3):
                try:
                    _, _, begins = repeats.read(repeat, str(step), pattern, first)
                except ValueError:
                    continue  # not the last one of its month
                row = {"repeat": repeat, "step": step, "first_day": begins.isoformat(), "until": None,
                       "pattern": "last" if pattern == "nth" and begins.day > 28 else pattern}
                rule = rrulestr(repeats.rule(row), dtstart=datetime.combine(begins, datetime.min.time()))
                for start in (begins, begins + timedelta(40), begins + timedelta(1000)):
                    end = start + timedelta(1500 if repeat == "yearly" else 200)
                    theirs = [d.date() for d in rule.between(datetime.combine(start, datetime.min.time()), datetime.combine(end, datetime.min.time()), inc=True) if d.date() < end]
                    assert list(repeats.days_of(row, start, end)) == theirs, (row, start)


def test_repeat_words():
    row = {"repeat": "weekly", "step": 2, "pattern": "0,3", "first_day": "2027-01-04"}
    for change, words in (
        ({}, "every other week on Monday and Thursday"), ({"step": 1, "pattern": "0,1,2,3,4"}, "every weekday"),
        ({"repeat": "monthly", "step": 1, "pattern": "nth"}, "every month on the first Monday"),
        ({"repeat": "yearly", "step": 1, "pattern": "last", "first_day": "2027-05-31"}, "every year on the last Monday of May"),
        ({"repeat": "daily", "step": 3, "pattern": ""}, "every 3 days"), ({"repeat": "none"}, "")):
        assert repeats.words(row | change) == words


def test_every_event_is_shown_or_counted():
    day = date(2026, 12, 30)
    days = [day + timedelta(i) for i in range(7)]
    events = [Event("bar", datetime(2026, 12, 29), datetime(2027, 1, 2), True)] + [
        Event(str(i), datetime(2026, 12, 30, 8 + i), datetime(2026, 12, 30, 9 + i)) for i in range(6)]
    row = lay_out_row(events, days, 3)
    assert len(row.bars) + len(row.timed[0]) + row.hidden[0] == 7
    assert row.hidden[1:] == [0] * 6


@pytest.mark.parametrize("name", list(templates.available()))
@pytest.mark.parametrize("size", [(1872, 1404), (1404, 1872), (1600, 1200), (1200, 1600), (800, 480), (480, 800)])
@pytest.mark.parametrize("palette", ["bw", "gray4", "gray16", "color6"])
def test_templates_only_use_screen_colors(name, size, palette, tmp_path):
    config = {"template": name, "screen": {"width": size[0], "height": size[1], "palette": palette}}
    image = make_image(config, tmp_path, date(2026, 12, 30))
    assert image.size == size
    used = {c for _, c in image.convert("RGB").getcolors()}
    assert used <= set(PALETTES[palette].colors) and len(used) > 1


@pytest.mark.parametrize("name", list(templates.available()))
@pytest.mark.parametrize("day", [date(2026, 2, 28), date(2026, 8, 31), date(2024, 2, 29)])
def test_templates_survive_awkward_days(name, day, tmp_path):
    start = datetime.combine(day, datetime.min.time())
    busy = [Event("A very long title " * 6, start + timedelta(hours=h % 24), start + timedelta(hours=h % 24 + 1), location="x" * 90)
            for h in range(40)]
    busy += [Event("\U0001f382", start - timedelta(3), start + timedelta(4), True) for _ in range(9)]
    busy += [Event("overnight", start + timedelta(hours=23), start + timedelta(hours=30)), Event("zero", start, start)]
    for events in (busy, []):
        make_image({"template": name, "screen": {"width": 800, "height": 480}}, tmp_path, day, events)


def test_cli_leaves_an_unchanged_picture_alone(tmp_path, capsys):
    args = ["-c", str(tmp_path / "none.toml"), "-o", str(tmp_path / "a.png"), "--sample", "--date", "2026-12-30"]
    assert main(args) == 0 and "Updated" in capsys.readouterr().out
    assert main(args) == 0 and "No change" in capsys.readouterr().out
    before = (tmp_path / "a.png").read_bytes()
    assert main(args + ["-t", "nope"]) == 1
    assert (tmp_path / "a.png").read_bytes() == before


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


def join(app, owner, name, password="long enough"):
    """Join with a fresh invite. Returns a signed-in client, and the account's store."""
    path = re.search(r'value="http://localhost(/join/[^"]+)"', owner.post("/people/invite").text)[1]
    c = app.test_client()
    assert c.post(path, data={"name": name, "password": password, "again": password}).location == "/"
    account = next(a for a in app.accounts.all() if a["name"] == name)
    return c, app.accounts.store(account), account, path


def today():
    return datetime.now(NY).date()


def event(**kw):
    d = today().isoformat()
    return {"title": "Dentist", "first_day": d, "last_day": d, "start_time": "09:00", "end_time": "10:00", "repeat": "none"} | kw


def test_site_needs_the_password(app):
    c = app.test_client()
    for path in ("/screen", "/preview/desk.png", "/account", "/people"):
        assert c.get(path).location == "/login"
    assert c.post("/events", data=event()).location == "/login" and not app.store.own_rows()
    assert c.get("/screen.png").status_code == 403
    for _ in range(10):
        assert c.post("/login", data={"password": "no"}).status_code == 200
    assert c.post("/login", data={"password": "pw"}).status_code == 429
    # Someone else guessing doesn't lock the owner out.
    other = {"REMOTE_ADDR": "203.0.113.9"}
    assert c.post("/login", data={"password": "pw"}, environ_overrides=other).status_code == 302


def test_add_edit_delete(app, client):
    client.post("/events", data=event(title="<b>Tea</b>"))
    assert b"&lt;b&gt;Tea" in client.get("/").data
    row = app.store.own_rows()[0]
    client.post(f"/events/{row['id']}", data=event(title="Coffee", all_day="1"))
    row = app.store.own_rows()[0]
    assert (row["title"], row["start_time"]) == ("Coffee", None)
    client.post("/events", data=event(end_time="08:00"))
    assert len(app.store.own_rows()) == 1 and b"ends before it starts" in client.get("/").data
    client.post(f"/events/{row['id']}/delete")
    assert not app.store.own_rows()


def test_screen_redraws_only_after_a_change(app, client):
    url = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]
    device = app.test_client()
    first = device.get(url)
    size = Image.open(io.BytesIO(first.data)).size
    assert first.status_code == 200 and size == (1872, 1404)
    same = device.get(url, headers={"If-None-Match": first.headers["ETag"]})
    assert same.status_code == 304 and not same.data
    client.post("/events", data=event())
    changed = device.get(url, headers={"If-None-Match": first.headers["ETag"]})
    assert changed.status_code == 200 and changed.headers["ETag"] != first.headers["ETag"]
    assert Image.open(io.BytesIO(device.get(url + "&turn=90").data)).size == size[::-1]


def test_failed_link_keeps_last_copy_and_hides_the_address(app, client, monkeypatch):
    monkeypatch.setattr(store_module, "download", lambda *_: ICS)
    client.post("/links", data={"name": "Google", "url": "https://example.com/secret123"})
    assert b"Late call" in client.get("/?month=2026-12").data

    def broken(*_):
        raise OSError("could not open https://example.com/secret123")

    monkeypatch.setattr(store_module, "download", broken)
    refresh_all(app.accounts, max_age=0)
    page = client.get("/settings").data
    assert b"Couldn&#39;t update" in page or b"Couldn't update" in page
    assert b"secret123" not in page
    assert b"Late call" in client.get("/?month=2026-12").data


def test_holidays_are_there_until_turned_off(app, client):
    assert "Thanksgiving Day" in client.get("/?month=2027-11").text
    names = {e.title: e.first_day for e in app.store.holiday_events(date(2027, 1, 1), date(2028, 1, 1))}
    assert names["Easter Sunday"] == date(2027, 3, 28) and names["Independence Day"] == date(2027, 7, 4)
    assert "Presidents' Day" in names and not any("observed" in n or n == "Groundhog Day" for n in names)
    # Only the dates asked for, also across a new year.
    titles = [e.title for e in app.store.holiday_events(date(2026, 12, 31), date(2027, 1, 2))]
    assert titles == ["New Year's Eve", "New Year's Day"]
    sam, *_ = join(app, client, "sam")
    client.post("/settings", data={"holidays": "CA"})
    assert "Canada Day" in client.get("/?month=2027-07").text and "Canada Day" not in sam.get("/?month=2027-07").text
    client.post("/settings", data={"holidays": "XX"})
    client.post("/settings", data={"clock": "24"})  # saving something else leaves them alone
    assert app.store.settings()["holidays"] == "CA"
    client.post("/settings", data={"holidays": ""})
    assert "Canada Day" not in client.get("/?month=2027-07").text


def test_every_country_works():
    for country in holidays.COUNTRIES:
        for year in (1970, 2027, 2100):
            holidays.between(country, date(year, 1, 1), date(year, 12, 31))


def test_big_days(app, client):
    def add(*rows, c=client):
        keys = ("kind", "name", "month", "day", "year")
        return c.post("/big-days", data={k: [r[i] for r in rows] for i, k in enumerate(keys)})

    blank = ("birthday", "", "", "", "")
    assert add(("birthday", "<i>Sam</i>", "3", "5", ""), blank, ("anniversary", "Kim & Jo", "2", "29", ""),
               ("wedding", "Lee", "6", "12", "2027"), ("once", "Graduation", "5", "20", "2027"),
               ("yearly", "Moving day", "8", "1", ""), blank).status_code == 302
    add(("wedding", "Lee", "6", "12", "2027"))
    assert len(app.store.big_days()) == 5  # the same one isn't saved twice
    assert "&lt;i&gt;Sam&lt;/i&gt;&#39;s birthday" in client.get("/?month=2027-03").text
    found = sorted((e.first_day, e.title) for e in app.store.big_day_events(date(2027, 1, 1), date(2029, 1, 1)))
    assert found == [
        (date(2027, 2, 28), "Kim & Jo's anniversary"), (date(2027, 3, 5), "<i>Sam</i>'s birthday"),
        (date(2027, 5, 20), "Graduation"), (date(2027, 6, 12), "Lee's wedding"), (date(2027, 8, 1), "Moving day"),
        (date(2028, 2, 29), "Kim & Jo's anniversary"), (date(2028, 3, 5), "<i>Sam</i>'s birthday"),
        (date(2028, 8, 1), "Moving day")]
    # One mistake saves nothing, and keeps what was typed.
    page = add(("birthday", "Alex", "4", "1", ""), ("birthday", "Max", "2", "30", "")).text
    assert "Check the date for Max" in page and 'value="Alex"' in page
    assert "Add the year for Max" in add(("wedding", "Max", "2", "3", "")).text
    assert "needs a name" in add(("birthday", "", "4", "1", "")).text
    assert "Use a year from" in add(("once", "Max", "4", "1", "20")).text
    assert "Pick what kind" in add(("x", "Max", "4", "1", "")).text
    assert len(app.store.big_days()) == 5
    sam, store, *_ = join(app, client, "sam")
    first = app.store.big_days()[0]["id"]
    sam.post(f"/big-days/{first}/delete")
    assert len(app.store.big_days()) == 5 and not store.big_days()
    client.post(f"/big-days/{first}/delete")
    assert len(app.store.big_days()) == 4


def test_ages(app, client):
    def add(kind, name, month, day, year):
        return client.post("/big-days", data={"kind": kind, "name": name, "month": month, "day": day, "year": year})

    def titles(year):
        return [e.title for e in app.store.big_day_events(date(year, 1, 1), date(year + 1, 1, 1))]

    add("birthday", "Sam", "3", "5", "")
    assert titles(2027) == ["Sam's birthday"]
    add("birthday", "Sam", "3", "5", "1997")  # fills in the year of the saved one
    assert titles(2027) == ["Sam turns 30"] and titles(1997) == ["Sam's birthday"] and titles(1996) == []
    add("birthday", "Sam", "3", "5", "")  # and leaving it out later doesn't lose it
    assert titles(2028) == ["Sam turns 31"]
    add("anniversary", "Kim & Jo", "2", "29", "2004")
    assert [titles(y)[0] for y in (2015, 2025, 2026, 2027)] == [
        f"Kim & Jo's {n} anniversary" for n in ("11th", "21st", "22nd", "23rd")]
    assert "Check the date for Leap" in add("birthday", "Leap", "2", "29", "1999").text
    for year in ("1899", str(today().year + 1)):
        assert "use the year it started" in add("birthday", "Max", "3", "5", year).text
    assert len(app.store.big_days()) == 2


def test_changing_a_big_day(app, client):
    def send(path, kind, name, month, day, year="", c=client):
        return c.post(path, data={"kind": kind, "name": name, "month": month, "day": day, "year": year})

    send("/big-days", "birthday", "Sam", "3", "5", "1997")
    send("/big-days", "birthday", "Max", "4", "1")
    sam, max_ = app.store.big_days()
    path = f"/big-days/{sam['id']}"
    page = client.get(path).text
    assert 'value="Sam"' in page and 'value="1997"' in page and page.count('class="big"') == 1
    assert send(path, "wedding", "Sam & Jo", "6", "12", "2027").location == "/big-days"
    changed = next(b for b in app.store.big_days() if b["id"] == sam["id"])
    assert (changed["title"], changed["year"], changed["month"], changed["since"]) == ("Sam & Jo's wedding", 2027, 6, 0)
    # The year can be taken off again, and a mistake changes nothing.
    send(path, "birthday", "Sam", "3", "5", "1997")
    send(path, "birthday", "Sam", "3", "5")
    assert "already saved" in send(path, "birthday", "Max", "4", "1").text
    assert "Check the date" in send(path, "birthday", "Sam", "2", "30").text
    assert "needs a name" in send(path, "birthday", "", "", "").text
    assert sorted((b["title"], b["since"]) for b in app.store.big_days()) == [("Max's birthday", 0), ("Sam's birthday", 0)]
    other, store, *_ = join(app, client, "kim")
    assert send(path, "birthday", "Hacked", "3", "5", c=other).location == "/big-days" and not store.big_days()
    assert other.get(path).location == "/big-days" and len(app.store.big_days()) == 2


def test_big_days_saved_before_ages_are_kept(tmp_path):
    with store_module.Connection(tmp_path / "carpeinkem.db", KEY) as db:
        db.executescript("""
            CREATE TABLE big_days (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL,
                year INTEGER NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL, UNIQUE (kind, name, year, month, day));
            INSERT INTO big_days (kind, name, year, month, day) VALUES ('birthday', 'Sam', 0, 3, 5);
        """)
    for _ in range(2):
        store = store_module.Store(tmp_path, KEY)
        assert [e.title for e in store.big_day_events(date(2027, 1, 1), date(2028, 1, 1))] == ["Sam's birthday"]
    store.add_big_days([("birthday", "Sam", 0, 3, 5, 1997)])
    assert [e.title for e in store.big_day_events(date(2027, 1, 1), date(2028, 1, 1))] == ["Sam turns 30"]


def test_reminders(app, client):
    def add(path="/reminders", c=client, **kw):
        return c.post(path, data={"reminder": "meeting", "title": "", "first_day": "2027-05-12", "times": [],
                                  "repeat": "none", "until": "", "location": ""} | kw)

    assert add(reminder="medication", title="Vitamin D", times=["20:00", "08:00", ""], repeat="daily",
               until="2027-05-13", location="With food").status_code == 302
    add(reminder="doctor", times=["10:30"])
    add(reminder="other", title="Renew passport")
    found = sorted((e.start, e.title, e.all_day) for e, _ in app.store.own_events(date(2027, 5, 1), date(2027, 6, 1)))
    assert found == [
        (datetime(2027, 5, 12), "Renew passport", True), (datetime(2027, 5, 12, 8), "Vitamin D", False),
        (datetime(2027, 5, 12, 10, 30), "Doctor visit", False), (datetime(2027, 5, 12, 20), "Vitamin D", False),
        (datetime(2027, 5, 13, 8), "Vitamin D", False), (datetime(2027, 5, 13, 20), "Vitamin D", False)]
    # Daily ones stay out of the month, but not off the screen.
    month = client.get("/?month=2027-05").text
    assert "Doctor visit" in month and "Vitamin D" not in month
    page = client.get("/reminders").text
    assert "Vitamin D" in page and "With food" in page
    # Changing one from the calendar page keeps it a reminder.
    row = next(r for r in app.store.own_rows() if r["title"] == "Doctor visit")
    client.post(f"/events/{row['id']}", data=event(title="Dr. Lee"))
    assert next(r for r in app.store.own_rows() if r["id"] == row["id"])["reminder"] == "doctor"
    add(f"/reminders/{row['id']}", reminder="doctor", title="Dr. Kim", times=["11:00"])
    assert "Dr. Kim" in client.get(f"/reminders/{row['id']}").text and len(app.store.own_rows()) == 4
    assert "Give the event a title" in add(reminder="other").text
    assert "Pick what kind" in add(reminder="x").text
    assert 'value="Call"' in add(title="Call", first_day="").text and len(app.store.own_rows()) == 4
    sam, store, *_ = join(app, client, "sam")
    assert add(f"/reminders/{row['id']}", c=sam, title="Hacked").location == "/reminders" and not store.own_rows()
    sam.post(f"/reminders/{row['id']}/delete")
    assert len(app.store.own_rows()) == 4 and "Dr. Kim" not in sam.get("/reminders").text
    client.post(f"/reminders/{row['id']}/delete")
    assert len(app.store.own_rows()) == 3


def test_an_installed_calendar_updates(tmp_path):
    """The released version had accounts, but no reminders, big days or holidays."""
    with store_module.Connection(tmp_path / "carpeinkem.db", KEY) as db:
        db.executescript("""
            CREATE TABLE events (id INTEGER PRIMARY KEY, title TEXT NOT NULL, location TEXT NOT NULL DEFAULT '',
                first_day TEXT NOT NULL, last_day TEXT NOT NULL, start_time TEXT, end_time TEXT,
                repeat TEXT NOT NULL DEFAULT 'none', until TEXT);
            CREATE TABLE links (id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, events TEXT,
                fetched REAL NOT NULL DEFAULT 0, tried REAL NOT NULL DEFAULT 0, error TEXT);
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT NOT NULL, until TEXT NOT NULL DEFAULT '');
            INSERT INTO notes (body) VALUES ('Still up');
            INSERT INTO events (title, first_day, last_day) VALUES ('Kept', '2026-12-05', '2026-12-05');
            INSERT INTO events (title, first_day, last_day, repeat) VALUES ('Weekly', '2027-01-04', '2027-01-04', 'weekly');
            INSERT INTO settings VALUES ('template', '"month"');
        """)
    for _ in range(2):
        store = store_module.Store(tmp_path, KEY)
        (kept, row), = store.own_events(date(2026, 12, 1), date(2027, 1, 1))
        assert kept.title == "Kept" and row["reminder"] == "" and not kept.quiet
        assert (row["step"], row["pattern"]) == (1, "")
        assert len(store.own_events(date(2027, 1, 1), date(2027, 2, 1))) == 4  # still weekly
        assert store.settings()["template"] == "month" and store.settings()["holidays"] == "US"
        assert not store.big_days()
        assert [n["body"] for n in store.lists.notes(date(2026, 12, 1))] == ["Still up"]


def test_own_template_appears(app, client, tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "big_day.py").write_text(
        '"""The date, very large."""\ndef render(c, v):\n    c.text(c.w / 2, c.h / 2, v.today.day, 200, "bold", c.highlight, "mm")\n')
    assert b"The date, very large." in client.get("/screen").data
    client.post("/settings", data={"template": "big_day"})
    assert app.store.settings()["template"] == "big_day"
    assert client.get("/preview/big_day.png").status_code == 200


def test_people_only_see_their_own_calendar(app, client, monkeypatch):
    client.post("/events", data=event(title="Owner secret"))
    monkeypatch.setattr(store_module, "download", lambda *_: ICS)
    client.post("/links", data={"name": "OwnerLink", "url": "https://example.com/x"})
    sam, store, account, path = join(app, client, "sam")

    assert "Owner secret" not in sam.get("/").text and "OwnerLink" not in sam.get("/screen").text
    assert app.accounts.all()[0]["screen_key"] not in sam.get("/screen").text
    row, link = app.store.own_rows()[0], app.store.links()[0]
    # Using the owner's numbers changes nothing of theirs.
    sam.post(f"/events/{row['id']}", data=event(title="Hacked"))
    sam.post(f"/events/{row['id']}/delete")
    sam.post(f"/links/{link['id']}/delete")
    sam.post("/settings", data={"template": "week"})
    assert app.store.own_rows() == [row] and len(app.store.links()) == 1
    assert app.store.settings()["template"] == "desk"

    sam.post("/events", data=event(title="Sam secret"))
    assert "Sam secret" not in client.get("/").text and "Sam secret" in sam.get("/").text
    mine, theirs = (app.test_client().get("/screen.png?key=" + a["screen_key"]).data for a in app.accounts.all())
    assert mine != theirs
    # The invite worked once.
    assert app.test_client().get(path).status_code == 404


def test_only_the_owner_manages_people(app, client):
    sam, _, account, _ = join(app, client, "sam")
    for method, path in (("get", "/people"), ("post", "/people/invite"), ("post", "/people/cancel"),
                         ("post", "/people/1/reset"), ("post", f"/people/{account['id']}/remove")):
        assert getattr(sam, method)(path).status_code == 404
    assert "/people" not in sam.get("/").text
    client.post(f"/people/{account['id']}/remove", data={"name": "wrong"})
    assert len(app.accounts.all()) == 2
    home = app.accounts.home(account)
    assert home.exists()
    client.post(f"/people/{account['id']}/remove", data={"name": "sam"})
    assert len(app.accounts.all()) == 1 and not home.exists()
    assert sam.get("/screen").location == "/login"
    client.post("/people/1/remove", data={"name": "owner"})
    assert len(app.accounts.all()) == 1


def test_joining_checks_names_passwords_and_age(app, client, monkeypatch):
    join(app, client, "sam")
    token = app.accounts.make_link()
    c = app.test_client()

    def attempt(name, password, again=None):
        return c.post(f"/join/{token}", data={"name": name, "password": password, "again": again or password}).text

    assert "is taken" in attempt("SAM", "long enough")
    assert "at least 10" in attempt("kim", "short")
    assert "User name is" in attempt("../x", "long enough") or "user name is" in attempt("../x", "long enough")
    assert "match" in attempt("kim", "long enough", "different one")
    assert len(app.accounts.all()) == 2
    later = store_module.clock.time() + 8 * 86400
    monkeypatch.setattr("carpeinkem.accounts.clock.time", lambda: later)
    assert c.get(f"/join/{token}").status_code == 404


def test_passwords(app, client):
    sam, _, account, _ = join(app, client, "sam")
    other = app.test_client()
    assert "don&#39;t match" in other.post("/login", data={"name": "sam", "password": "wrong"}).text
    assert other.post("/login", data={"name": "Sam ", "password": "long enough"}).location == "/"
    # Changing it signs out other devices, not this one.
    new = {"password": "even longer one", "again": "even longer one"}
    sam.post("/account/password", data=new | {"current": "wrong"})
    assert other.get("/").status_code == 200
    sam.post("/account/password", data=new | {"current": "long enough"})
    assert sam.get("/").status_code == 200 and other.get("/screen").location == "/login"
    # A reset link from the owner sets a new one.
    path = re.search(r'value="http://localhost(/join/[^"]+)"', client.post(f"/people/{account['id']}/reset").text)[1]
    assert other.post(path, data={"password": "third password", "again": "third password"}).location == "/"
    assert sam.get("/screen").location == "/login" and app.accounts.get(account["id"])["name"] == "sam"
    assert "third password" not in json.dumps(app.accounts.all())


def test_deleting_your_own_account(app, client):
    sam, _, account, _ = join(app, client, "sam")
    sam.post("/account/delete", data={"current": "no"})
    assert len(app.accounts.all()) == 2
    sam.post("/account/delete", data={"current": "long enough"})
    assert len(app.accounts.all()) == 1 and not app.accounts.home(account).exists()
    client.post("/account/delete", data={"current": "pw"})
    assert len(app.accounts.all()) == 1


def test_other_sites_cannot_post_here(app, client):
    assert client.post("/events", data=event(), headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/events", data=event(), headers={"Sec-Fetch-Site": "same-origin"}).status_code == 302


def test_own_templates_are_only_for_the_owner(app, client, tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "mine.py").write_text("def render(c, v): pass")
    sam, store, *_ = join(app, client, "sam")
    assert client.get("/preview/mine.png").status_code == 200
    assert sam.get("/preview/mine.png").status_code == 404 and "mine" not in sam.get("/screen").text
    sam.post("/settings", data={"template": "mine"})
    assert store.settings()["template"] == "desk"


def test_turning_off_the_shared_address(app, client):
    old = app.accounts.all()[0]["screen_key"]
    client.post("/screens/shared-address/off")
    for key in (old, app.accounts.all()[0]["screen_key"]):
        assert app.test_client().get("/screen.png?key=" + key).status_code == 403


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.0.0.5", "169.254.169.254", "192.168.1.1", "100.64.0.1", "0.0.0.0", "::1", "fd00::1", "::ffff:127.0.0.1"])
def test_links_cannot_reach_private_addresses(address, monkeypatch):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(family, socket.SOCK_STREAM, 6, "", (address, 443))])
    monkeypatch.setattr(socket.socket, "connect", lambda *a: pytest.fail("connected"))
    with pytest.raises(ValueError, match="private address"):
        sources.download("https://calendar.example.com/x.ics")


def test_links_must_stay_on_https():
    for url in ("http://example.com", "file:///etc/passwd", "ftp://example.com"):
        with pytest.raises(ValueError):
            sources.download(url)
    with pytest.raises(ValueError):
        sources._Redirects().redirect_request(None, None, 302, "", {}, "http://169.254.169.254/")


def test_a_hostile_calendar_is_stopped(monkeypatch):
    from carpeinkem import feed
    monkeypatch.setattr(feed, "SECONDS", 3)
    bomb = ICS.replace(b"FREQ=WEEKLY", b"FREQ=SECONDLY")
    with pytest.raises(Exception):
        feed.expand_safely(bomb, date(2026, 1, 1), date(2028, 1, 1))
    assert feed.expand_safely(ICS, date(2026, 12, 1), date(2027, 1, 1))


def test_limits(app, client, monkeypatch):
    monkeypatch.setattr(store_module, "MAX_EVENTS", 1)
    client.post("/events", data=event())
    client.post("/events", data=event())
    assert len(app.store.own_rows()) == 1 and "most events" in client.get("/").text
    for bad in ({"first_day": "0001-01-01"}, {"repeat": "daily", "last_day": (today() + timedelta(9)).isoformat()}):
        client.post("/events", data=event(**bad))
    assert len(app.store.own_rows()) == 1
    for month in ("0001-01", "9999-12", "x"):
        assert client.get("/?month=" + month).status_code == 200


def test_first_version_data_carries_over(tmp_path):
    """The first release kept one calendar for the whole site, in data/carpeinkem.db."""
    with sqlite3.connect(tmp_path / "carpeinkem.db") as db:
        db.executescript("""
            CREATE TABLE events (id INTEGER PRIMARY KEY, title TEXT NOT NULL, location TEXT NOT NULL DEFAULT '',
                first_day TEXT NOT NULL, last_day TEXT NOT NULL, start_time TEXT, end_time TEXT,
                repeat TEXT NOT NULL DEFAULT 'none', until TEXT);
            CREATE TABLE links (id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, data BLOB,
                fetched REAL NOT NULL DEFAULT 0, tried REAL NOT NULL DEFAULT 0, error TEXT);
            CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            INSERT INTO events (title, first_day, last_day) VALUES ('Kept', '2026-12-05', '2026-12-05');
            INSERT INTO settings VALUES ('screen_key', '"oldkey"'), ('session_key', '"s"'), ('template', '"month"'),
                ('timezone', '"America/New_York"');
        """)
        db.execute("INSERT INTO links (name, url, data, fetched) VALUES ('Google', 'https://example.com', ?, 5)", (ICS,))
    for _ in range(2):  # the second start changes nothing more
        app = create_app(tmp_path, "same password")
        account, = app.accounts.all()
        assert account["owner"] and account["screen_key"] == "oldkey"
        c = app.test_client()
        assert c.post("/login", data={"password": "same password"}).location == "/"
        page = c.get("/?month=2026-12").text
        assert "Kept" in page and "Late call" in page
        assert app.accounts.store(account).settings()["template"] == "month"
        assert app.test_client().get("/screen.png?key=oldkey").status_code == 200
    assert not vault.databases(tmp_path, encrypted=False)
    assert (tmp_path / "before-accounts.db").exists() and not (tmp_path / "carpeinkem.db").exists()


def live(app, etag=None, key=None, **size):
    headers = {"X-Screen-Key": key or app.accounts.all()[0]["screen_key"]} | ({"If-None-Match": etag} if etag else {})
    return app.test_client().get("/display.png", query_string={"w": 1280, "h": 800, "ratio": 1} | size, headers=headers)


def test_live_display_changes_only_with_the_calendar(app, client, monkeypatch):
    first = live(app)
    image = Image.open(io.BytesIO(first.data))
    assert first.status_code == 200 and image.size == (1280, 800)
    assert len(image.convert("RGB").getcolors(1 << 24)) > 16  # smooth edges in full color
    with monkeypatch.context() as m:
        m.setattr("carpeinkem.server.draw", lambda *_: pytest.fail("drew a picture nobody needed"))
        same = live(app, first.headers["ETag"])
        assert same.status_code == 304 and not same.data and same.headers["X-Brightness"] == "100"
    client.post("/events", data=event())
    changed = live(app, first.headers["ETag"])
    assert changed.status_code == 200 and changed.data != first.data


def test_a_live_display_switches_its_own_view(app, client):
    first = live(app)
    assert first.headers["X-View"] == "desk" and first.headers["X-Views"].split(",") == ["agenda", "desk", "month", "today", "week"]
    since = first.headers["X-View-Since"]
    week = live(app, view="week", since=since)
    assert week.headers["X-View"] == "week" and week.data != first.data
    assert live(app, week.headers["ETag"], view="week", since=since).status_code == 304
    assert live(app).headers["X-View"] == app.store.settings()["live_template"] == "desk"  # other displays stay as they are
    for name in ("nonsense", "../desk", "_parts", "family"):
        assert live(app, view=name, since=since).headers["X-View"] == "desk"
    client.post("/settings", data={"live_text": "large"})
    assert live(app, view="week", since=since).headers["X-View"] == "week"
    client.post("/settings", data={"live_template": "desk"})  # picking on the site wins, even the same one
    after = live(app, view="week", since=since)
    assert after.headers["X-View"] == "desk" and after.headers["X-View-Since"] != since
    client.post("/shared", data={"name": "Home"})
    assert "family" in live(app).headers["X-Views"].split(",")


def test_live_display_needs_its_key_and_a_sensible_size(app, client):
    page = app.test_client().get("/display")
    key = app.accounts.all()[0]["screen_key"]
    assert page.status_code == 200 and key not in page.text
    assert client.get("/display.png?w=1280&h=800").status_code == 403  # signed in, but no key
    assert app.test_client().get(f"/display.png?w=1280&h=800&key={key}").status_code == 403
    assert live(app, key="wrong").status_code == 403
    for bad in ({"w": 0}, {"w": "x"}, {"h": -5}, {"ratio": "nan"}, {"ratio": "inf"}, {"ratio": 8}, {"w": 99999, "ratio": .1}):
        assert live(app, **bad).status_code == 400, bad
    client.post("/screens/shared-address/off")
    assert live(app, key=key).status_code == 403


@pytest.mark.parametrize("name", list(templates.available()))
def test_templates_fit_live_displays(app, client, name):
    client.post("/settings", data={"live_template": name, "live_text": "largest"})
    for w, h, ratio in ((1920, 1080, 1), (1080, 1920, 1), (1920, 1080, 2), (1280, 800, 1), (768, 1024, 2), (390, 844, 3), (360, 240, 1), (2560, 600, 1)):
        r = live(app, w=w, h=h, ratio=ratio)
        assert r.status_code == 200 and Image.open(io.BytesIO(r.data)).size == (w * ratio, h * ratio)


def test_choosing_a_live_display_leaves_eink_alone(app, client):
    url = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]
    before = app.test_client().get(url)
    assert "Text size" not in client.get("/screen").text
    client.post("/settings", data={"display": "live"})
    client.post("/settings", data={"live_template": "week", "live_text": "large", "live_dim": "dim"})
    page = client.get("/screen").text
    assert "Text size" in page and "Code on the screen" in page
    assert Image.open(io.BytesIO(client.get("/preview/week.png").data)).size == (1280, 720)
    after = app.test_client().get(url, headers={"If-None-Match": before.headers["ETag"]})
    assert after.status_code == 304
    client.post("/settings", data={"display": "nonsense", "live_text": "huge"})
    s = app.store.settings()
    assert (s["display"], s["live_text"], s["template"]) == ("live", "large", "desk")


def test_night_mode(app, client):
    now = datetime.now(NY)
    around = {"live_night_from": f"{now - timedelta(hours=1):%H:%M}", "live_night_until": f"{now + timedelta(hours=2):%H:%M}"}
    client.post("/settings", data={"display": "live", "timezone": "America/New_York"} | around)
    assert live(app).headers["X-Brightness"] == "100"  # off until someone turns it on
    for mode, brightness in (("dim", "25"), ("low", "10"), ("black", "0")):
        client.post("/settings", data={"live_dim": mode})
        first = live(app)
        for r in (first, live(app, first.headers["ETag"])):
            assert (r.headers["X-Brightness"], r.headers["X-Dim"]) == (brightness, "1")
            assert 59 * 60 <= int(r.headers["X-Night-Left"]) <= 180 * 60  # two hours, or one off if the clocks change
    client.post("/settings", data={"live_night_from": around["live_night_until"], "live_night_until": around["live_night_from"]})
    day = live(app).headers
    assert (day["X-Brightness"], day["X-Night-Left"], day["X-Dim"]) == ("100", "0", "0")
    app.store.save_settings(live_dim=True, **around)  # how it was saved before there was a choice
    assert live(app).headers["X-Brightness"] == "25"
    assert '<option value="dim" selected>' in client.get("/screen").text


def test_dark_at_sunset(app, client, monkeypatch):
    url = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]
    client.post("/settings", data={"timezone": "America/New_York"})
    before = client.get(url).data
    client.post("/settings", data={"display": "live", "live_theme": "garden", "live_shade": "sun"})
    assert "from 7 pm to 7 am" in client.get("/screen").text
    paper = lambda r: next(shade for shade in SHADES if r.headers["X-Paper"] == to_hex(FULL[shade]["garden"].paper))
    down = [False]
    monkeypatch.setattr("carpeinkem.sky.is_dark", lambda *_: down[0])
    day = live(app)
    assert paper(day) == "light" and live(app, day.headers["ETag"]).status_code == 304
    down[0] = True
    night = live(app, day.headers["ETag"])
    assert paper(night) == "dark" and night.status_code == 200
    assert Image.open(io.BytesIO(night.data)).convert("RGB").getpixel((1, 1)) == FULL["dark"]["garden"].paper
    assert live(app, night.headers["ETag"]).status_code == 304
    client.post("/settings", data={"live_theme": "own", "paper": "#f0f0c0"})  # one's own colors switch too
    assert app.store.settings()["live_shade"] == "sun"
    assert text_on(tuple(bytes.fromhex(live(app).headers["X-Paper"][1:]))) == (255, 255, 255)
    down[0] = False
    assert live(app).headers["X-Paper"] == "#f0f0c0"
    client.post("/settings", data={"theme_shade": "sun", "site_shade": "sun"})  # only for live displays
    s = app.store.settings()
    assert (s["theme_shade"], s["site_shade"]) == ("", "") and client.get(url).data == before
    app.store.save_settings(weather_place={"name": "New York", "lat": 40.7, "lon": -74})
    page = client.get("/screen").text
    assert "in New York" in page and "Add your city" not in page


def test_night_mode_needs_two_different_times(app, client):
    for start, end in (("23:00", "23:00"), ("", "07:00"), ("late", "07:00")):
        client.post("/settings", data={"live_night_from": start, "live_night_until": end})
        assert "Night mode" in client.get("/").text
        s = app.store.settings()
        assert (s["live_night_from"], s["live_night_until"]) == ("22:00", "07:00")


def test_how_long_the_night_lasts():
    def left(start, end, *now):
        return night_left(datetime(*now, tzinfo=NY), time.fromisoformat(start), time.fromisoformat(end)) / 3600

    assert [left("22:00", "07:00", 2026, 12, 30, h) for h in (21, 22, 23, 0, 6, 7)] == [0, 9, 8, 7, 1, 0]
    assert [left("01:00", "06:00", 2026, 12, 30, h) for h in (0, 1, 5, 6)] == [0, 5, 1, 0]
    assert left("22:00", "07:00", 2026, 3, 7, 22) == 8 and left("22:00", "07:00", 2026, 10, 31, 22) == 10  # the clocks change


@pytest.mark.parametrize("shade", list(SHADES))
@pytest.mark.parametrize("palette", list(PALETTES))
def test_themes_can_be_read_and_shown(palette, shade, tmp_path):
    assert list(themes(palette))[0] == "classic" and list(themes(palette)) == list(themes(palette, "dark"))
    for name, theme in themes(palette, shade).items():
        assert theme.shade == shade and pick_theme(palette, name, shade=shade) == theme
        assert shade == "light" or all(contrast(c, theme.paper) >= 3 for c in (theme.highlight, *theme.accents))
        assert name in FULL[shade]  # so switching to another kind of screen keeps it, or falls back to Classic
        assert contrast(theme.ink, theme.paper) >= 4.5
        assert contrast(theme.strong, theme.paper) >= 3
        assert all(contrast(text_on(c), c) >= 4.5 for c in (theme.highlight, *theme.accents))
        for template in templates.available():
            screen = {"width": 800, "height": 480, "palette": palette, "theme": name, "shade": shade}
            image = make_image({"template": template, "screen": screen}, tmp_path, date(2026, 12, 30)).convert("RGB")
            assert image.getpixel((1, 1)) == theme.paper
            if PALETTES[palette].exact:
                assert {c for _, c in image.getcolors()} <= set(PALETTES[palette].colors)


def test_dark_themes_keep_their_colors():
    hue = lambda color: colorsys.rgb_to_hls(*(v / 255 for v in color))[0] * 360
    for name, light in FULL["light"].items():
        dark = FULL["dark"][name]
        for a, b in zip((light.highlight, *light.accents), (dark.highlight, *dark.accents)):
            assert abs((hue(a) - hue(b) + 180) % 360 - 180) <= 15, (name, to_hex(a), to_hex(b))
    assert {themes(p, s)["classic"].highlight for p in ("bwr", "bwry", "color6") for s in SHADES} == {(200, 0, 0)}


def test_own_theme_stays_readable():
    dark = own_theme("full", {"paper": "#101010", "highlight": "#151515"})
    assert dark.ink == (255, 255, 255) and dark.strong == dark.ink
    # An e-ink panel gets the nearest color it has, and nonsense is left out.
    six = own_theme("color6", {"paper": "#f0f010", "c0": "red;}"})
    assert six.paper in PALETTES["color6"].colors and six.accents == themes("color6")["classic"].accents
    # Either kind has a version in the other shade.
    for palette in ("full", "color6"):
        for paper in ("#fff8b0", "#ffffff", "#102040", "#c80000"):
            theme = own_theme(palette, {"paper": paper, "highlight": "#003cbe", "c0": paper, "c1": "#ffffff", "c2": "#000000"})
            other = other_shade(palette, theme)
            assert {theme.shade, other.shade} == set(SHADES) and contrast(other.ink, other.paper) >= 4.5
            assert all(c in PALETTES[palette].colors for c in (other.paper, other.highlight, *other.accents)) or palette == "full"
            assert all(contrast(c, other.paper) >= (3 if other.shade == "dark" or palette == "full" else 1.2) for c in (other.highlight, *other.accents))


def test_theme_for_the_screen(app, client):
    url = f"/screen.png?key={app.accounts.all()[0]['screen_key']}"
    corner = lambda: Image.open(io.BytesIO(client.get(url).data)).convert("RGB").getpixel((1, 1))
    assert "Make your own" not in client.get("/screen").text and 'value="ocean"' not in client.get("/screen").text
    client.post("/settings", data={"theme_shade": "dark"})
    assert corner() == (0, 0, 0)
    client.post("/settings", data={"theme": "rose"})  # not for this screen, so it stays plain
    assert corner() == (0, 0, 0)
    client.post("/settings", data={"theme_shade": "light"})
    assert corner() == (255, 255, 255)
    client.post("/settings", data={"screen": "800x480 color6", "theme": "sunny"})
    assert corner() == (240, 200, 0)
    client.post("/settings", data={"theme": "own", "paper": to_hex((0, 60, 190)), "c0": "#fff"})
    assert corner() == (0, 60, 190)
    assert "Make your own (in use)" in client.get("/screen").text
    # Tablets and TVs have a theme of their own, and the page behind the picture matches it.
    key = {"X-Screen-Key": app.accounts.all()[0]["screen_key"]}
    first = client.get("/display.png?w=800&h=480", headers=key)
    assert first.headers["X-Paper"] == "#ffffff"
    client.post("/settings", data={"live_theme": "ocean"})
    after = client.get("/display.png?w=800&h=480", headers=key | {"If-None-Match": first.headers["ETag"]})
    assert after.status_code == 200 and after.headers["X-Paper"] == to_hex(FULL["light"]["ocean"].paper)
    client.post("/settings", data={"live_shade": "dark"})
    dark = client.get("/display.png?w=800&h=480", headers=key | {"If-None-Match": after.headers["ETag"]})
    assert dark.status_code == 200 and dark.headers["X-Paper"] == to_hex(FULL["dark"]["ocean"].paper)
    assert corner() == (0, 60, 190)


def test_look_of_the_site(app, client):
    assert "--paper: #ffffff" in client.get("/").text
    assert client.post("/settings", data={"site_theme": "ocean", "back": "look"}).location == "/look"
    assert f"--paper: {to_hex(FULL['light']['ocean'].paper)}" in client.get("/").text
    client.post("/settings", data={"site_shade": "dark"})
    client.post("/settings", data={"site_theme": "garden"})  # stays dark
    page = client.get("/").text
    assert f"--paper: {to_hex(FULL['dark']['garden'].paper)}" in page and "color-scheme: dark" in page
    client.post("/settings", data={"site_shade": "auto", "site_text": "large"})
    page = client.get("/reminders").text
    light, dark = page.split("@media (prefers-color-scheme: dark) { :root")
    assert to_hex(FULL["light"]["garden"].paper) in light and to_hex(FULL["dark"]["garden"].paper) in dark and "zoom: 1.15" in page
    client.post("/settings", data={"site_shade": "light"})
    client.post("/settings", data={"site_theme": "own", "paper": "#222244", "highlight": "red}</style><script>"})
    page = client.get("/").text
    assert "--paper: #222244" in page and "--ink: #ffffff" in page and "red}" not in page
    client.post("/settings", data={"site_theme": "nope", "site_text": "huge"})
    assert client.get("/").text == page
    sam = join(app, client, "sam")[0]
    assert "--paper: #ffffff" in sam.get("/").text and "--paper: #ffffff" in app.test_client().get("/login").text


def test_colors_picked_before_there_was_light_and_dark(app, client):
    store = app.accounts.store(app.accounts.all()[0])
    paper = lambda: re.search("--paper: (#......)", client.get("/").text)[1]
    for name, shade in (("night", "dark"), ("blueprint", "dark"), ("ocean", "light")):
        store.save_settings(site_theme=name)
        assert paper() == to_hex(FULL[shade]["classic" if name == "night" else name].paper)
    store.save_settings(site_theme="auto")
    page = client.get("/look").text
    assert "prefers-color-scheme: dark" in page and re.search('value="auto" aria-pressed="true"', page)
    client.post("/settings", data={"site_shade": "dark"})
    assert paper() == to_hex(FULL["dark"]["classic"].paper)


def test_own_colors_in_the_other_shade(app, client):
    paper = lambda: re.search("--paper: (#......)", client.get("/look").text)[1]
    mine = {"site_theme": "own", "paper": "#f0f0c0"}
    client.post("/settings", data={"site_shade": "dark"})
    client.post("/settings", data=mine)
    assert paper() == "#f0f0c0"  # just as picked
    client.post("/settings", data={"site_shade": "dark"})
    assert text_on(tuple(bytes.fromhex(paper()[1:]))) == (255, 255, 255) and "a dark version of these colors" in client.get("/look").text
    client.post("/settings", data={"site_shade": "light"})
    assert paper() == "#f0f0c0"


# Weather, countdowns and puns


def forecast(monkeypatch, high=10.0, fail=False):
    """Stands in for Open-Meteo, and lists the addresses asked for."""
    asked = []

    def download(url):
        asked.append(url)
        if fail:
            raise OSError
        if "geocoding" in url:
            if "Nowhere" in url or "%2C+OR" in url:
                return b'{"generationtime_ms": 0.1}'
            return json.dumps({"results": [
                {"name": "Springfield", "admin1": state, "country": "United States", "latitude": lat, "longitude": -89.64371}
                for state, lat in (("Illinois", 39.80172), ("Missouri", 37.21533))]}).encode()
        days = [(date.today() + timedelta(i - 1)).isoformat() for i in range(11)]
        return json.dumps({"daily": {
            "time": days, "weather_code": [61] * 10 + [None], "temperature_2m_max": [high] * 11,
            "temperature_2m_min": [0.0] * 11, "precipitation_probability_max": [None] + [64] * 10}}).encode()

    monkeypatch.setattr(weather, "download", download)
    return asked


PLACE = {"name": "Springfield, Illinois, United States", "lat": "39.8", "lon": "-89.64"}


def test_pick_a_place_for_the_weather(app, client, monkeypatch):
    asked = forecast(monkeypatch)
    refresh_all(app.accounts)
    assert "Pick a place" in client.get("/widgets/pick").text and not asked  # no place, so nobody is asked
    page = client.post("/weather/find", data={"place": "Springfield"}).text
    assert "Springfield, Illinois, United States" in page and "Springfield, Missouri" in page
    assert "Springfield, Illinois" in client.post("/weather/find", data={"place": "Springfield, OR"}).text
    assert "No place found" in client.post("/weather/find", data={"place": "Nowhere"}).text
    asked.clear()
    client.post("/weather/place", data=PLACE)
    assert "latitude=39.8&longitude=-89.64&" in asked[0] and len(asked) == 1
    assert "Your place is <b>Springfield, Illinois" in client.get("/widgets/pick").text
    store = app.accounts.store(app.accounts.all()[0])
    now = datetime.now()
    assert store.weather(now)[date.today()] == weather.Weather("rain", "Light rain", 50, 32, 60)
    client.post("/settings", data={"weather_units": "c"})
    assert store.weather(now)[date.today()].high == 10
    refresh_all(app.accounts)
    assert len(asked) == 1  # not time for a new one yet
    client.post("/widgets/pick", data={})  # off for e-ink, and still on for tablets and TVs
    assert store.shows("weather")
    store.save_settings(live_widgets={"side": "right", "on": []}, forecast=None)
    refresh_all(app.accounts)
    assert len(asked) == 1  # off everywhere, so nobody is asked
    client.post("/weather/place", data={"remove": "1"})
    assert store.settings()["forecast"] is None and store.settings()["weather_place"] is None
    for bad in ({"lat": "nan"}, {"lat": "91"}, {"lon": "x"}):
        assert client.post("/weather/place", data=PLACE | bad).status_code == 400


def test_weather_when_the_forecast_service_is_down(app, client, monkeypatch):
    forecast(monkeypatch, fail=True)
    assert "look up places" in client.post("/weather/find", data={"place": "Springfield"}).text
    client.post("/weather/place", data=PLACE)
    assert "forecast isn't here yet" in client.get("/widgets/pick").text.replace("&#39;", "'")
    store = app.accounts.store(app.accounts.all()[0])
    later = store_module.clock.time() + weather.RETRY + 1
    monkeypatch.setattr(store_module.clock, "time", lambda: later)
    forecast(monkeypatch)
    store.refresh_weather()
    assert store.weather(datetime.now())
    much_later = later + weather.EVERY + 1
    monkeypatch.setattr(store_module.clock, "time", lambda: much_later)
    forecast(monkeypatch, fail=True)
    store.refresh_weather()
    assert store.weather(datetime.now())  # the last good one stays
    monkeypatch.setattr(store_module.clock, "time", lambda: later + weather.OLDEST + 1)
    assert not store.weather(datetime.now())  # but not for days


def test_eink_moves_to_a_new_forecast_twice_a_day(app, client, monkeypatch):
    forecast(monkeypatch)
    client.post("/weather/place", data=PLACE)
    store = app.accounts.store(app.accounts.all()[0])
    day = date.today()
    morning, evening = datetime(day.year, day.month, day.day, 8), datetime(day.year, day.month, day.day, 20)

    def high(now, **kw):
        return store.weather(now, **kw)[day].high

    assert high(morning, steady=True, keep=True) == 50
    saved = store.settings()["forecast"]
    newer = {k: [v[0], 20.0, *v[2:]] for k, v in saved["days"].items()}
    store.save_settings(forecast=saved | {"days": newer})
    assert high(morning) == 68  # a tablet or TV
    assert high(morning, steady=True, keep=True) == 50
    assert high(evening, steady=True) == 68  # a preview doesn't count as the screen moving on
    assert high(morning, steady=True, keep=True) == 50
    assert high(evening, steady=True, keep=True) == 68
    client.post("/weather/place", data=PLACE | {"lat": "10"})
    assert high(evening, steady=True) == 50  # another place starts over


def pick(*on, side="right"):
    """The form on the page where widgets are picked."""
    return {"order": [k for k, _ in on]} | {f"spot_{k}": side if spot == "beside" else spot for k, spot in on}


def test_countdowns(app, client):
    store = app.accounts.store(app.accounts.all()[0])
    now = date(2026, 12, 30)
    store.add_big_days([
        ("wedding", "Robin", 2027, 6, 1, 0), ("birthday", "Sam", 0, 1, 1, 1990), ("birthday", "Kim", 0, 12, 31, 0),
        ("birthday", "Lee", 0, 1, 9, 0), ("yearly", "Far off", 0, 8, 1, 0), ("once", "Over", 2026, 12, 1, 0),
        ("once", "Now", 2026, 12, 30, 0)])
    assert store.countdowns(now) == [("Kim's birthday", 1), ("Sam turns 37", 2), ("Robin's wedding", 153)]
    soon = date.today() + timedelta(1)
    store.add_big_days([("once", "Soon", soon.year, soon.month, soon.day, 0)])
    url = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]
    for picks in ([("pun", "in")], []):
        before = client.get(url).data
        client.post("/widgets/pick", data=pick(*picks))
        assert client.get(url).data != before


def test_puns():
    everything = [*puns.PUNS, *puns.SPECIAL.values()]
    assert len(set(everything)) == len(everything) and max(map(len, everything)) <= puns.LONGEST
    assert puns.for_day(date(2027, 12, 25)) == puns.SPECIAL[12, 25]
    assert len({puns.for_day(date(2027, 5, 5) + timedelta(i)) for i in range(60)}) == 60


@pytest.mark.parametrize("name", list(templates.available()))
@pytest.mark.parametrize("palette", list(PALETTES))
def test_extras_fit_every_screen(name, palette, tmp_path):
    day = date(2026, 12, 30)
    extras = {"weather": {day + timedelta(i): weather.Weather(kind, "Freezing drizzle", -100, -100, 100)
                          for i, kind in enumerate(("storm", "sun", "partly", "cloud", "fog", "rain", "snow"))},
              "countdowns": [("A very long title " * 6, 365), ("x" * 100, 366), ("Soon", 1)], "pun": max(puns.PUNS, key=len)}
    for size in ((1872, 1404), (480, 800), (800, 480), (360, 240), (240, 240), (2560, 600)):
        screen = {"width": size[0], "height": size[1], "palette": palette, "theme": "night"}
        image = make_image({"template": name, "screen": screen, "extras": extras}, tmp_path, day)
        assert image.size == size
        if PALETTES[palette].exact:
            assert {c for _, c in image.convert("RGB").getcolors()} <= set(PALETTES[palette].colors)


@pytest.mark.parametrize("text", [1, 1.25, 1.5])
@pytest.mark.parametrize("size", [(390, 844), (390, 664), (360, 560), (390, 365), (844, 390), (750, 342), (667, 331), (640, 190), (1872, 1404)])
@pytest.mark.parametrize("font", lettering.FONTS)
def test_today_never_draws_words_over_each_other(size, text, font, tmp_path, monkeypatch):
    """On a phone, the date used to cover the small month and the weather."""
    boxes, draw = [], Canvas.text
    near = 0 if font == "inter" else round(default_scale(*size) * text * 2)  # the tail of a letter may reach a little further

    def noted(c, x, y, words, size, weight="regular", fill=None, anchor="la", max_px=None):
        shown = c.fit(str(words), size, weight, max_px) if max_px is not None else str(words)
        if shown:
            boxes.append((shown, c.draw.textbbox((round(x), round(y)), shown, font=lettering.load(font, weight, c.u(size)), anchor=anchor)))
        draw(c, x, y, words, size, weight, fill, anchor, max_px)

    monkeypatch.setattr(Canvas, "text", noted)
    for day in (date(2026, 9, 30), date(2026, 8, 26)):  # a long name, and a month of six weeks
        boxes.clear()
        extras = {"weather": {day: weather.Weather("rain", "Light rain", 48, 39, 70)}, "countdowns": [("Trip", 9)], "pun": puns.PUNS[0]}
        screen = {"width": size[0], "height": size[1], "palette": "full", "scale": default_scale(*size) * text, "font": font}
        make_image({"template": "today", "screen": screen, "extras": extras}, tmp_path, day)
        for i, (one, a) in enumerate(boxes):
            for other, b in boxes[i + 1:]:
                assert min(a[2], b[2]) - max(a[0], b[0]) <= near or min(a[3], b[3]) - max(a[1], b[1]) <= near, f"{one!r} covers {other!r}"


def test_busy_days_keep_their_events(tmp_path):
    """The extras only use room the events leave."""
    day = date(2026, 12, 30)
    busy = [Event(f"Event {i}", datetime(2026, 12, 30, 8 + i), datetime(2026, 12, 30, 9 + i)) for i in range(12)]
    config = {"template": "desk", "screen": {"width": 800, "height": 480}}
    plain = make_image(config, tmp_path, day, busy)
    extras = {"countdowns": [("Trip", 9)], "pun": puns.PUNS[0]}
    assert make_image(config | {"extras": extras}, tmp_path, day, busy).tobytes() == plain.tobytes()


# Widgets


def jpeg(size=(800, 600), color=(200, 120, 40), **extra):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, "JPEG", **extra)
    return buffer.getvalue()


def one_of_each(day, long=False):
    """Something for every widget to show."""
    text = "A very long title " * 9 if long else "Short"
    return {
        "todos": [widgets.Todo(1, text)] * (200 if long else 2), "notes": ["x" * 300, text, "\U0001f382"] if long else [text],
        "groceries": [widgets.Todo("3-1", text)] * (200 if long else 2),
        "dinner": widgets.Dinners({day + timedelta(1): text}, widgets.Idea(1, text)) if long else widgets.Dinners({day: text, day + timedelta(1): text}), "habits": [widgets.Habit(text, (True, False) * 3 + (True,), 1000)] * 20,
        "care": [widgets.Task("1-10701", text, "7 am", ""), widgets.Task("2", text, "7 am", "7:42 am, sam")] * (30 if long else 1),
        "photo": widgets.Photo("a", jpeg((300, 1400) if long else (800, 600))),
        "weather": {day + timedelta(i): weather.Weather("storm", "Freezing drizzle", -100, -100, 100) for i in range(7)},
        "sky": sky.for_day(day, NY, {"lat": 40, "lon": -74}), "countdowns": [(text, 365)] * 3,
        "past": [memories.Memory("A year ago this week", text)] * 3, "bills": [bills.Due(text, "Free trial ends Wed, Dec 30")] * 9,
        "word": max(daily.WORDS, key=lambda w: len(w[2])), "quote": max(daily.QUOTES, key=lambda q: len(q[0])), "pun": max(puns.PUNS, key=len),
        "zodiac": zodiac.Reading("Sagittarius", ("Two sentences of the longest kind. " * 6,) * 4),
    }


@pytest.mark.parametrize("palette", list(PALETTES))
@pytest.mark.parametrize("long", [False, True])
def test_widgets_fit_every_screen(palette, long, tmp_path):
    day = date(2026, 12, 30)
    items = list(one_of_each(day, long).items())
    sizes = {k: ("small", "large", "medium")[i % 3] for i, (k, _) in enumerate(items)}
    for size in ((1872, 1404), (480, 800), (800, 480), (360, 240), (240, 240), (2560, 600)):
        for placed in ({"right": items}, {"bottom": items, "sizes": sizes}, {"left": items[:5], "bottom": items[5:]}, {"left": items[:4], "right": items[4:9], "bottom": items[9:], "sizes": sizes}):
            screen = {"width": size[0], "height": size[1], "palette": palette, "theme": "night"}
            image, layout = draw({"template": "desk", "screen": screen, "widgets": placed}, tmp_path, day)
            left_out = layout.left_out
            assert image.size == size and len(left_out) == len(set(left_out)) < len(items)
            if PALETTES[palette].exact:
                assert {c for _, c in image.convert("RGB").getcolors()} <= set(PALETTES[palette].colors)


def test_widgets_stay_in_their_own_space():
    """Nothing overlaps or runs off the screen, and every widget is shown or reported."""
    day = date(2026, 12, 30)
    for long in (False, True):
        items = list(one_of_each(day, long).items())
        sizes = {k: ("small", "large", "medium")[i % 3] for i, (k, _) in enumerate(items)}
        for size in ((1872, 1404), (1404, 1872), (800, 480), (480, 800), (1920, 1080)):
            for placed in ({"right": items}, {"bottom": items, "sizes": sizes}, {"left": items[:5], "bottom": items[5:]}, {"left": items[:4], "right": items[4:9], "bottom": items[9:], "sizes": sizes}):
                c = Canvas(*size, "gray16")
                found = widgets.arrange(c, templates.View(day, []), placed)
                assert len(found.cells) + len(found.left_out) == len(items)
                boxes = [found.calendar] + [cell[1:] for cell in found.cells]
                for i, (x, y, w, h) in enumerate(boxes):
                    assert x >= 0 and y >= 0 and x + w <= c.w and y + h <= c.h
                    assert not any(x < x2 + w2 and x2 < x + w and y < y2 + h2 and y2 < y + h for x2, y2, w2, h2 in boxes[:i])
                assert found.calendar[2] * found.calendar[3] > c.w * c.h * (.3 if "left" in placed and "right" in placed else .4)


def test_widgets_with_nothing_to_show_leave_the_calendar_alone(app, client):
    url = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]
    client.post("/widgets/pick", data=pick())
    plain = client.get(url).data
    client.post("/widgets/pick", data=pick(("notes", "beside"), ("dinner", "bottom"), ("habits", "beside"), ("photo", "beside")))
    assert client.get(url).data == plain
    client.post("/widgets/notes", data={"body": "Hello"})
    assert client.get(url).data != plain


def test_picking_widgets(app, client):
    start = widgets.picks(app.store.settings(), False)
    assert start["on"] == [["weather", "in"], ["countdowns", "in"], ["pun", "in"]]  # as before there was a picker
    app.store.save_settings(puns=False)
    assert ["pun", "in"] not in widgets.picks(app.store.settings(), False)["on"]
    client.post("/widgets/pick", data=pick(("quote", "bottom"), ("todos", "beside"), ("notes", "in"), ("nope", "beside"), ("word", ""), side="left"))
    assert app.store.settings()["widgets"] == {"tucked": "right", "on": [["quote", "bottom"], ["todos", "left"]], "sizes": {}}
    assert app.store.settings()["live_widgets"] is None  # the other type keeps its own
    client.post("/settings", data={"display": "live", "back": "widgets"})
    client.post("/widgets/show/habits")
    client.post("/widgets/show/habits")
    assert app.store.settings()["live_widgets"]["on"].count(["habits", "right"]) == 1
    client.post("/settings", data={"display": "eink"})
    # The preview shows picks before they're saved, and says what doesn't fit.
    client.post("/widgets/notes", data={"body": "Hello"})
    before = app.store.settings()
    one = client.get("/widgets/preview.png", query_string=pick(("word", "beside")))
    assert one.headers["X-Left-Out"] == "" and one.data != client.get("/widgets/preview.png", query_string=pick()).data
    crowded = client.get("/widgets/preview.png", query_string=pick(*((k, "bottom") for k in ("sky", "word", "quote", "pun", "todos", "notes"))))
    assert crowded.headers["X-Left-Out"] and app.store.settings() == before


def test_todos_and_chores(app, client):
    client.post("/widgets/todos", data={"title": " <b>Buy</b>  milk ", "every": "0"})
    client.post("/widgets/todos", data={"title": "Bins", "every": "7"})
    for bad in ({"title": " ", "every": "0"}, {"title": "x", "every": "3"}, {"title": "x", "every": "soon"}):
        client.post("/widgets/todos", data=bad)
    assert "&lt;b&gt;Buy&lt;/b&gt; milk" in client.get("/widgets").text
    now, mine = today(), app.store.lists
    assert [t["title"] for t in mine.todos(now) if t["open"]] == ["<b>Buy</b> milk", "Bins"]
    for i in (1, 2):
        client.post(f"/widgets/todos/{i}", data={"done": "1"})
    assert not any(t["open"] for t in mine.todos(now)) and "All done!" in client.get("/widgets").text
    assert not any(t["open"] for t in mine.todos(now + timedelta(6)))
    assert [t["title"] for t in mine.todos(now + timedelta(7)) if t["open"]] == ["Bins"]
    client.post("/widgets/todos/1", data={"done": "0"})
    assert mine.todos(now)[0]["open"]
    client.post("/widgets/todos/1", data={"done": "1"})
    client.post("/widgets/todos/clear")
    assert [t["title"] for t in mine.todos(now)] == ["Bins"]
    client.post("/widgets/todos/2/delete")
    assert not mine.todos(now)


def test_notes_come_down_by_themselves(app, client):
    client.post("/widgets/notes", data={"body": "Stays", "until": ""})
    client.post("/widgets/notes", data={"body": "Line one\r\n\r\n  Line two " + "x" * 400, "until": "0"})
    now, mine = today(), app.store.lists
    newest = mine.notes(now)[0]
    assert newest["body"].startswith("Line one\nLine two") and len(newest["body"]) == lists.LONGEST_NOTE
    assert "the end of today" in client.get("/widgets").text
    assert [n["body"] for n in mine.notes(now + timedelta(1))] == ["Stays"]
    assert len(mine._rows("SELECT * FROM notes")) == 1  # not just hidden
    for _ in range(25):
        client.post("/widgets/notes", data={"body": "More"})
    assert len(mine.notes(now)) == lists.MOST["notes"] and "room for 20" in client.get("/widgets").text


def test_taking_down_a_note_on_the_calendar(app, client):
    mine, now = app.store.lists, today()
    client.post("/widgets/pick", data=pick(("notes", "beside")))
    for body in ("Old", "New <i>"):
        client.post("/widgets/notes", data={"body": body})

    def change(note, down):
        answer = client.post(f"/widgets/notes/{note}", data={"down": down, "back": "calendar", "month": "2027-02"})
        assert answer.location == "/?month=2027-02#w-notes"
        return client.get("/").text

    page = change(2, 1)
    assert [n["body"] for n in mine.notes(now)] == ["Old"] and "New &lt;i&gt;" not in page and "Note taken down." in page
    assert "Note taken down." not in client.get("/").text  # only right after
    page = change(2, 0)
    assert [n["body"] for n in mine.notes(now)] == ["New <i>", "Old"] and "New &lt;i&gt;" in page and "Note taken down." not in page
    change(2, 1)
    assert "Note taken down." in change(1, 1)  # also when it was the last one
    assert 'class="sticky' not in client.get("/").text
    assert "Put back: Old" in client.get("/widgets").text
    # It's gone for good the day after, and doesn't take up room until then.
    for _ in range(lists.MOST["notes"]):
        client.post("/widgets/notes", data={"body": "More"})
    assert len(mine.notes(now)) == lists.MOST["notes"] and len(mine.notes(now, down=True)) == lists.MOST["notes"] + 2
    mine.notes(now + timedelta(1))
    assert len(mine._rows("SELECT * FROM notes")) == lists.MOST["notes"]


def test_writing_a_note_on_the_calendar(app, client):
    mine, now = app.store.lists, today()
    client.post("/widgets/pick", data=pick(("todos", "beside")))
    page = client.get("/").text
    assert 'id="w-notes"' not in page and "Add a note" in page and 'name="show"' in page  # it says the widget is turned on
    note = {"until": "0", "back": "calendar", "month": "2027-02", "show": "1"}
    client.post("/widgets/notes", data=note | {"body": "  "})
    assert 'id="w-notes"' not in client.get("/").text and not mine.notes(now)
    assert client.post("/widgets/notes", data=note | {"body": "Hi"}).location == "/?month=2027-02#w-notes"
    page = client.get("/").text
    assert 'id="w-notes"' in page and "Hi" in page and 'name="show"' not in page and mine.notes(now)[0]["until"] == now


def test_taking_down_a_note_on_the_display(app, client):
    mine, now = app.store.lists, today()
    mine.add_note("Back at 6", None)
    device, key = app.test_client(), {"X-Screen-Key": app.accounts.all()[0]["screen_key"]}

    def take(done, note=1):
        return device.post("/display/check", data={"kind": "note", "id": note, "done": done}, headers=key)

    client.post("/settings", data={"display": "live"})
    client.post("/widgets/pick", data=pick(("todos", "beside")))
    assert take(1).status_code == 404 and mine.notes(now)  # only when notes are on the display
    client.post("/widgets/pick", data=pick(("notes", "beside")))
    assert live(app).headers["X-Taps"].startswith("notes,0,")
    assert take(1).json["notes"] == [{"id": 1, "name": "Back at 6", "done": True}]
    assert not mine.notes(now) and live(app).headers["X-Taps"] == ""
    assert take(0).json["notes"][0]["done"] is False and mine.notes(now)
    assert take(1, 99).status_code == 404


def test_dinners(app, client):
    now = today()
    days = [str(now + timedelta(i)) for i in range(-1, 3)]
    app.store.lists.save_dinners({now - timedelta(1): "Old"}, now - timedelta(1))
    client.post("/widgets/dinners", data={"day": days, "title": ["Late", "Tacos", "", " Soup "]})
    assert app.store.lists.dinners() == {now: "Tacos", now + timedelta(2): "Soup"}
    client.post("/widgets/dinners", data={"day": days[1:2], "title": [""]})
    assert app.store.lists.dinners() == {now + timedelta(2): "Soup"}
    assert client.post("/widgets/dinners", data={"day": "x", "title": "y"}).status_code == 400


def test_habit_streaks(app, client):
    client.post("/widgets/habits", data={"name": "Read"})
    now, mine = today(), app.store.lists

    def mark(ago, done=1):
        client.post(f"/widgets/habits/1?done={done}", data={"day": str(now - timedelta(ago))})
        return mine.habits(now)[0].streak

    assert [mark(1), mark(2), mark(0), mark(0)] == [1, 2, 3, 3]
    assert mark(4) == 3 and mark(3) == 5 and mark(1, 0) == 1
    assert mark(0, 0) == 0
    mark(-1), mark(30)  # not in the future, and not long ago
    client.post("/widgets/habits/99?done=1", data={"day": str(now)})
    assert len(mine._rows("SELECT * FROM habit_days")) == 3
    client.post("/widgets/habits/1/delete")
    assert not mine.habits(now) and not mine._rows("SELECT * FROM habit_days")
    # The boxes are for this week, from the day it starts on, and the days to come can't be ticked yet.
    mine.add_habit("Walk")
    day, number = date(2026, 12, 31), mine.habits(now)[0].id  # a Thursday
    for ago in (0, 2, 5):
        mine.mark(number, day - timedelta(ago), True)
    sunday, monday = mine.habits(day)[0], mine.habits(day, 0)[0]
    assert sunday.week == (False, False, True, False, True, False, False) and sunday.today == 4
    assert monday.week == (False, True, False, True, False, False, False) and monday.today == 3
    client.post("/widgets/show/habits")
    for starts in ("sunday", "monday", "saturday"):
        client.post("/settings", data={"week_starts": starts})
        for page in ("/", "/widgets"):
            found = re.findall(r'<button name="day" value="([\d-]+)"([^>]*)', client.get(page).text)[:7]
            days = [date.fromisoformat(d) for d, _ in found]
            assert f"{days[0]:%A}".lower() == starts and now in days and days[6] - days[0] == timedelta(6)
            assert [d for d, rest in zip(days, (r for _, r in found)) if "disabled" in rest] == [d for d in days if d > now]


def test_photos(app, client):
    exif = Image.Exif()
    exif[0x0112], exif[0x010F] = 6, "SecretCamera"  # turned on its side
    import random
    noisy = io.BytesIO()
    Image.frombytes("RGB", (2000, 1500), random.Random(1).randbytes(9_000_000)).save(noisy, "JPEG", exif=exif, comment=b"SecretComment")
    assert len(noisy.getvalue()) > app.config["MAX_CONTENT_LENGTH"]

    def add(*files):
        return client.post("/widgets/photos", data={"photo": [(io.BytesIO(f), "a.jpg") for f in files]}, content_type="multipart/form-data")

    add(noisy.getvalue(), jpeg())
    ids = app.store.lists.photo_ids()
    saved = client.get(f"/widgets/photos/{ids[0]}.jpg")
    assert Image.open(io.BytesIO(saved.data)).size == (1050, 1400) and b"Secret" not in saved.data
    assert {app.store.lists.photo_id_for(date(2027, 1, 1) + timedelta(i)) for i in range(2)} == set(ids)
    for bad in (b"not a photo", b"GIF89a" + bytes(50), noisy.getvalue()[:3000]):
        add(bad)
    assert "can&#39;t be read" in client.get("/widgets").text and len(app.store.lists.photo_ids()) == 2
    huge = io.BytesIO()
    Image.new("1", (9000, 9000)).save(huge, "PNG")
    add(huge.getvalue())
    assert "too big" in client.get("/widgets").text
    sam = join(app, client, "sam")[0]
    assert sam.get(f"/widgets/photos/{ids[0]}.jpg").status_code == 404
    assert app.test_client().get(f"/widgets/photos/{ids[0]}.jpg").location == "/login"
    client.post(f"/widgets/photos/{ids[0]}/delete")
    assert app.store.lists.photo_ids() == ids[1:]


def test_live_display_follows_widgets(app, client):
    client.post("/settings", data={"display": "live"})
    client.post("/widgets/pick", data=pick(("todos", "beside"), ("photo", "bottom")))
    client.post("/widgets/photos", data={"photo": (io.BytesIO(jpeg()), "a.jpg")}, content_type="multipart/form-data")
    device, key = app.test_client(), {"X-Screen-Key": app.accounts.all()[0]["screen_key"]}
    url = "/display.png?w=1280&h=720"
    tag = device.get(url, headers=key).headers["ETag"]
    assert device.get(url, headers=key | {"If-None-Match": tag}).status_code == 304
    client.post("/widgets/todos", data={"title": "New", "every": "0"})
    assert device.get(url, headers=key | {"If-None-Match": tag}).status_code == 200


def test_widgets_fold_on_the_calendar_page(app, client):
    client.post("/widgets/pick", data=pick(("todos", "beside"), ("word", "bottom")))
    for n in range(14):
        app.store.lists.add_todo(f"Job {n}", 0)

    def folded():
        return re.findall(r'class="widget folded" id="w-(\w+)"', client.get("/").text)

    assert folded() == [] and client.get("/").text.count('<form class="extra"') == 2  # shown when it's open in a window
    done = client.post("/widgets/todos/fold", data={"folded": "1", "back": "calendar", "month": "2027-02"})
    assert done.location == "/?month=2027-02#w-todos" and folded() == ["todos"]
    client.post("/widgets/word/fold", data={"folded": "1"})
    client.post("/widgets/word/fold", data={"folded": "1"})
    assert folded() == ["todos", "word"] and app.store.settings()["folded"] == ["todos", "word"]
    client.post("/widgets/todos/fold", data={"folded": "0"})
    assert folded() == ["word"]
    assert client.post("/widgets/nope/fold", data={"folded": "1"}).status_code == 400
    assert client.post("/widgets/word/fold", data={"folded": "x"}).status_code == 400
    assert app.test_client().post("/widgets/word/fold", data={"folded": "0"}).location == "/login" and folded() == ["word"]


def test_calendar_page_shows_the_widgets_on_the_screen(app, client):
    mine, now = app.store.lists, today()
    client.post("/widgets/pick", data=pick())
    assert 'class="widget"' not in client.get("/").text and "Choose widgets" not in client.get("/").text
    mine.add_todo("<b>Milk", 0)
    mine.add_habit("Read")
    client.post("/widgets/pick", data=pick(("pun", "in"), ("todos", "beside"), ("word", "bottom"), ("notes", "beside"), side="left"))

    def shown():
        return re.findall(r'class="widget" id="w-(\w+)"', client.get("/").text)

    assert shown() == ["todos", "notes", "pun", "word"] and "Add a note" in client.get("/").text  # there's no note yet, but a place to write one
    client.post("/widgets/notes", data={"body": "Hello <i>"})
    page = client.get("/").text
    assert shown() == ["todos", "notes", "pun", "word"] and "&lt;b&gt;Milk" in page and "Hello &lt;i&gt;" in page and "e-ink screen" in page
    # Checking off comes back to the same month, and what's done today can be undone.
    done = client.post("/widgets/todos/1", data={"done": "1", "back": "calendar", "month": "2027-02"})
    assert done.location == "/?month=2027-02#w-todos" and not [t for t in mine.todos(now) if t["open"]]
    assert "All done!" in client.get("/").text and "&lt;b&gt;Milk" in client.get("/").text
    assert client.post("/widgets/todos/1", data={"done": "0"}).location == "/widgets#todos"
    # The other type of display has its own.
    client.post("/settings", data={"display": "live"})
    client.post("/widgets/pick", data=pick(*((k, "beside") for k in widgets.WIDGETS)))
    client.post("/widgets/photos", data={"photo": (io.BytesIO(jpeg()), "a.jpg")}, content_type="multipart/form-data")
    client.post("/groceries", data={"items": "Eggs"})
    client.post("/routines/morning", data={"steps": "Meds"})
    client.post("/routines/evening", data={"steps": "Dishes"})
    client.post("/pets", data={"name": "Miso", "kind": "cat"})
    client.post("/pets/1/care", data={"title": "Food", "step": "1", "repeat": "daily", "next": now.isoformat(), "alert": "-1"})
    bill(client, first_day=now.isoformat())
    client.post("/widgets/dinners", data={"day": [now.isoformat()], "title": ["Soup"]})
    app.store.add_big_days([("birthday", "Sam", 0, (now + timedelta(3)).month, (now + timedelta(3)).day, 0)])
    ago = memories.earlier(now, 12).isoformat()
    client.post("/events", data=event(title="Beach <u>", first_day=ago, last_day=ago))
    app.store.save_settings(birthday="08-01", weather_place={"name": "X", "lat": 40, "lon": -74}, forecast={
        "fetched": datetime.now().timestamp(), "tried": datetime.now().timestamp(), "place": [40, -74], "days": {(now + timedelta(i)).isoformat(): [61, 8, 1, 70] for i in range(5)}})
    assert set(shown()) == set(widgets.WIDGETS)
    page = client.get("/").text
    assert "Light rain, 70%" in page and "A year ago<br><b>Beach &lt;u&gt;" in page and "Open-Meteo.com" in page and "Soup" in page and 'src="/widgets/photos/1.jpg"' in page
    client.post("/widgets/habits/1?done=1", data={"day": now.isoformat(), "back": "calendar"})
    assert mine.habits(now)[0].streak == 1


def test_arranging_on_the_calendar_page(app, client):
    """Dragging a widget saves its place, and the screen follows."""
    def on():
        return widgets.picks(app.store.settings(), False)["on"]

    def places():
        page = client.get("/").text
        return {zone: re.findall(r'id="w-(\w+)"', part) for zone, part in re.findall(r'data-zone="(\w+)"(.*?)(?=data-zone=|<dialog)', page, re.S)}

    def drag(name, spot, before=""):
        return client.post("/widgets/arrange", data={"name": name, "spot": spot, "before": before}).status_code

    client.post("/widgets/pick", data=pick(("pun", "in"), ("todos", "right"), ("photo", "right"), ("word", "bottom"), ("quote", "bottom")))
    assert places() == {"left": [], "right": ["pun", "todos"], "bottom": ["word", "quote"]}  # there's no photo yet
    assert drag("quote", "left") == drag("todos", "right", "pun") == drag("word", "left", "quote") == 204
    assert places() == {"left": ["word", "quote"], "right": ["todos", "pun"], "bottom": []}
    assert ["photo", "right"] in on() and ["pun", "in"] in on()  # what isn't shown stays, and so does what the screen tucks in
    assert drag("pun", "right", "todos") == 204 and ["pun", "in"] in on() and places()["right"] == ["pun", "todos"]
    assert drag("pun", "bottom") == 204 and ["pun", "bottom"] in on()
    assert drag("zodiac", "left") == drag("nope", "left") == 404 and drag("pun", "in") == drag("pun", "") == 400
    assert app.test_client().post("/widgets/arrange", data={"name": "pun", "spot": "left"}).location == "/login" and ["pun", "bottom"] in on()
    # A small one shows less, and the screen draws it smaller too.
    for n in range(5):
        app.store.lists.add_todo(f"Job {n}", 0)
    screen = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]
    before = client.get(screen).data
    done = client.post("/widgets/arrange", data={"name": "todos", "size": "small", "back": "calendar", "month": "2027-02"})
    assert done.location == "/?month=2027-02#w-todos" and 'class="widget size-small" id="w-todos"' in client.get("/").text
    assert "+2 more" in client.get("/").text and client.get(screen).data != before
    client.post("/widgets/arrange", data={"name": "todos", "size": "medium"})
    assert widgets.picks(app.store.settings(), False)["sizes"] == {} and client.get(screen).data == before


def test_widgets_from_before_there_were_two_sides():
    old = {"side": "left", "on": [["pun", "in"], ["todos", "beside"], ["weather", "in"], ["word", "bottom"]]}
    new = widgets.picks({"widgets": old}, False)
    assert new == {"tucked": "left", "sizes": {}, "on": [["weather", "in"], ["todos", "left"], ["word", "bottom"], ["pun", "in"]]}  # as the Calendar page had them
    assert widgets.a_side(new) == "left" and widgets.a_side(widgets.move(new, "todos", "right")) == "right"


def test_checking_off_on_the_display(app, client):
    mine, now = app.store.lists, today()
    for title in ("Milk", "Bread"):
        mine.add_todo(title, 0)
    for name in ("Read", "Walk"):
        mine.add_habit(name)
    device, key = app.test_client(), {"X-Screen-Key": app.accounts.all()[0]["screen_key"]}

    def check(headers=key, **sent):
        return device.post("/display/check", data=sent, headers=headers)

    def taps(**size):
        found = live(app, **size).headers["X-Taps"]
        return [(t[0], *map(int, t[1:])) for t in (t.split(",") for t in found.split(";") if t)]

    # Only with the key, and only what's on the display.
    assert taps() == [] and device.get("/display/lists", headers=key).json.keys() == {"won", "bursts", "showers", "small", "share"}
    assert check(kind="todo", id=1, done=1).status_code == 404
    client.post("/settings", data={"display": "live"})
    client.post("/widgets/pick", data=pick(("todos", "beside")))
    assert check(kind="habit", id=1, done=1).status_code == 404
    client.post("/widgets/pick", data=pick(("todos", "beside"), ("habits", "beside")))
    for bad in ({}, {"X-Screen-Key": "wrong"}):
        assert check(bad, kind="todo", id=1, done=1).status_code == 403 and client.get("/display/lists", headers=bad).status_code == 403
    assert not any(t["done"] for t in mine.todos(now))

    # Every spot is inside the picture, and a to-do or habit has its number.
    found = taps(ratio=2)
    assert {t[:2] for t in found} == {("todos", 0), ("todo", 1), ("todo", 2), ("habits", 0), ("habit", 1), ("habit", 2)}
    assert all(x >= 0 and y >= 0 and w > 0 and h > 0 and x + w <= 2560 and y + h <= 1600 and not done for _, _, x, y, w, h, done in found)

    lists = check(kind="todo", id=1, done=1).json
    assert [(t["name"], t["done"]) for t in lists["todos"]] == [("Milk", True), ("Bread", False)]  # it can still be undone
    assert ("todo", 1) not in {t[:2] for t in taps()}
    assert check(kind="todo", id=1, done=0).json["todos"][0]["done"] is False
    lists = check(kind="habit", id=2, done=1).json
    assert lists["habits"][1]["week"] == [i == lists["today"] for i in range(7)] and lists["days"][lists["today"]] == now.isoformat()
    assert {t[1]: t[6] for t in taps() if t[0] == "habit"} == {1: 0, 2: 1}
    check(kind="habit", id=2, done=1, day=now - timedelta(1))
    assert mine.habits(now)[1].streak == 2
    for bad in ({"id": "x"}, {"kind": "notes"}, {"day": "soon"}, {"day": now + timedelta(1)}, {"day": now - timedelta(9)}):
        assert check(**{"kind": "habit", "id": 1, "done": 1} | bad).status_code == 400
    assert check(kind="todo", done=1).status_code == 400 and check(kind="todo", id=99, done=1).status_code == 404
    # Another website can't do it, even with the key.
    assert check(key | {"Sec-Fetch-Site": "cross-site"}, kind="todo", id=1, done=1).status_code == 403
    # Everyone's key is for their own lists.
    join(app, client, "sam")
    sam = {"X-Screen-Key": app.accounts.all()[1]["screen_key"]}
    assert check(sam, kind="todo", id=1, done=1).status_code == 404


def test_moon_and_sun():
    utc = ZoneInfo("UTC")
    # Known moons and an eclipse, in UTC.
    for day, phase in ((date(2024, 4, 8), "New moon"), (date(2026, 8, 12), "New moon"), (date(2026, 8, 28), "Full moon"),
                       (date(2026, 12, 24), "Full moon"), (date(2026, 12, 25), "Waning gibbous")):
        assert sky.for_day(day, utc).phase == phase
    named = [sky.for_day(date(2027, 1, 1) + timedelta(i), NY).phase for i in range(365)]
    assert all(12 <= named.count(q) <= 13 for q in sky.QUARTERS.values())
    # Compared with PyEphem.
    now = sky.for_day(date(2026, 12, 30), NY, {"lat": 40.7, "lon": -74})
    assert (now.sunrise, now.sunset) == (datetime(2026, 12, 30, 7, 20), datetime(2026, 12, 30, 16, 38))
    assert sky.for_day(date(2026, 12, 21), utc, {"lat": 78, "lon": 15}).sun == "Down all day"
    assert sky.for_day(date(2026, 6, 21), utc, {"lat": 90, "lon": 0}).sun == "Up all day"


def test_when_it_is_dark():
    york, utc = {"lat": 40.7, "lon": -74}, ZoneInfo("UTC")
    at = lambda h, m=0, tz=NY: datetime(2026, 12, 30, h, m, tzinfo=tz)
    assert [sky.is_dark(at(*t), york) for t in ((0,), (7, 18), (7, 22), (12,), (16, 36), (16, 40), (23, 59))] == [True, True, False, False, False, True, True]
    assert [sky.is_dark(at(h)) for h in (0, 6, 7, 18, 19)] == [True, True, False, False, True]  # nobody said where
    # Noon and midnight in Auckland, on a clock that's a day behind.
    assert not sky.is_dark(at(23, tz=utc), {"lat": -36.8, "lon": 174.8}) and sky.is_dark(at(12, tz=utc), {"lat": -36.8, "lon": 174.8})
    assert sky.is_dark(at(12, tz=utc), {"lat": 78, "lon": 15})
    assert not sky.is_dark(datetime(2026, 6, 21, 0, tzinfo=utc), {"lat": 78, "lon": 15})


def day_of_readings(url, text="{sign} on {day}. More for {sign}."):
    """A download in the shape FreeHoroscopeAPI's have."""
    day = url.removeprefix(zodiac.FEED)
    rows = [{"sign": name, "horoscope": text.format(sign=name, day=day), "lucky_numbers": [1]} for name, _ in zodiac.SIGNS.values()]
    return json.dumps({"data": {"date": day, "period": "daily", "horoscopes": rows}}).encode()


def test_signs():
    for born, sign in (("01-01", "capricorn"), ("01-19", "capricorn"), ("01-20", "aquarius"), ("02-29", "pisces"), ("03-20", "pisces"),
                       ("03-21", "aries"), ("07-22", "cancer"), ("07-23", "leo"), ("12-21", "sagittarius"), ("12-22", "capricorn"), ("12-31", "capricorn")):
        assert zodiac.sign_for(born) == sign
    assert zodiac.clean_birthday("7", "4") == "07-04" and zodiac.clean_birthday("2", "29") == "02-29"
    assert not any(zodiac.clean_birthday(*bad) for bad in (("", ""), ("2", "30"), ("13", "1"), ("x", "1"), ("7", "")))


def test_readings_are_downloaded_once_a_day(monkeypatch):
    asked, up = [], [True]

    def download(url):
        asked.append(url.removeprefix(zodiac.FEED))
        if not up[0]:
            raise OSError
        return day_of_readings(url)

    monkeypatch.setattr(zodiac, "download", download)
    now = datetime(2026, 12, 31, 12, tzinfo=ZoneInfo("UTC"))
    saved = zodiac.refresh({}, now)
    assert asked == ["2026-12-31", "2027-01-01", "2027-01-02", "2026-12-30"] and saved["days"].keys() == set(asked)
    assert zodiac.refresh(saved, now + timedelta(hours=11)) is None and len(asked) == 4
    # A new day needs one more. When their site is down, what's here stays, and it waits before trying again.
    up[0] = False
    down = zodiac.refresh(saved, now + timedelta(hours=13))
    assert down["days"].keys() == {"2026-12-31", "2027-01-01", "2027-01-02"} and asked[4:] == ["2027-01-03"]
    up[0] = True
    assert zodiac.refresh(down, now + timedelta(hours=13, minutes=20)) is None
    later = zodiac.refresh(down, now + timedelta(hours=14))
    assert asked[4:] == ["2027-01-03"] * 2
    assert zodiac.reading_for("07-23", date(2027, 1, 3), later) == zodiac.Reading("Leo", ("Leo on 2027-01-03.", "More for Leo."))
    # Without one of theirs, one of ours fills in.
    assert zodiac.reading_for("07-23", date(2027, 2, 1), later).parts[0] in zodiac.OURS
    assert len({zodiac.reading_for(f"{m:02}-10", date(2027, 2, 1), {}).parts for m in range(1, 13)}) == 12
    good = day_of_readings("2027-01-01")
    for bad in (b"", b"<html></html>", b"{}", good.replace(b"Leo", b"Lion"), good.replace(b'"date": "2027-01-01"', b'"date": "2026-01-01"'), day_of_readings("2027-01-01", " ")):
        with pytest.raises(Exception):
            zodiac.read_day(bad, "2027-01-01")


def test_zodiac(app, client, monkeypatch):
    asked = []
    monkeypatch.setattr(zodiac, "download", lambda url: asked.append(url) or day_of_readings(url, "<b>{sign}"))
    on = pick(("zodiac", "beside"))
    client.post("/widgets/pick", data=on)
    refresh_all(app.accounts)
    assert "Pick your birthday too" in client.get("/widgets/pick").text and not asked  # nobody needs them yet
    client.post("/widgets/pick", data=on | {"birth_month": "8", "birth_day": "1"})
    refresh_all(app.accounts)
    assert len(asked) == 4 and app.store.settings()["birthday"] == "08-01"
    page = client.get("/widgets").text
    assert "<b>Leo</b>" in page and "&lt;b&gt;Leo" in page
    assert '<a href="https://freehoroscopeapi.com">Powered by FreeHoroscopeAPI</a>' in client.get("/credits").text  # their terms ask for it
    assert "you're a Leo" in client.get("/widgets/pick").text.replace("&#39;", "'")
    # Everyone shares the download, and gets their own sign.
    sam = join(app, client, "sam")[0]
    sam.post("/widgets/pick", data=on | {"birth_month": "3", "birth_day": "21"})
    assert "<b>Aries</b>" in sam.get("/widgets").text and len(asked) == 4
    before = client.get("/preview/desk.png").data
    other = client.get("/widgets/preview.png", query_string=on | {"birth_month": "3", "birth_day": "21"}).data
    assert other != before and app.store.settings()["birthday"] == "08-01"
    client.post("/widgets/pick", data=on)  # taking the birthday out forgets it
    assert app.store.settings()["birthday"] == "" and "Your stars today" not in client.get("/widgets").text


def test_words_and_quotes():
    assert len({w for w, *_ in daily.WORDS}) == len(daily.WORDS) and len({q for q, _ in daily.QUOTES}) == len(daily.QUOTES)
    assert max(len(m) for *_, m in daily.WORDS) <= 80 and max(len(q) for q, _ in daily.QUOTES) <= 130
    assert all(who for _, who in daily.QUOTES)


# Alerts on phones

PHONE = {"endpoint": "https://web.push.apple.com/abc", "auth": "BTBZMqHH6r4Tts7J_aSIgg", "timezone": "America/Chicago",
         "p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"}
IPHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X)"}


def at(*when):
    return datetime(*when, tzinfo=NY).timestamp()


@pytest.fixture
def sent(monkeypatch):
    """Alerts that would have gone out. Change `sent.answer` to have the push service refuse them."""
    class Sent(list):
        answer = "sent"
    found = Sent()
    monkeypatch.setattr(push, "send", lambda key, phone, message: found.append((phone["endpoint"], message)) or found.answer)
    return found


def test_alerts_are_locked_the_standard_way():
    """The worked example in RFC 8291, appendix A."""
    locked = push.lock(b"When I grow up, I want to be a watermelon", PHONE["p256dh"], PHONE["auth"], length=0,
                       salt=push.unb64("DGv6ra1nlYgDCS1FRnbzlw"), key=push.load_key("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"))
    assert push.b64(locked) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_"
        "yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


def test_what_a_push_service_sees(monkeypatch):
    seen = []
    monkeypatch.setattr(push, "post", lambda url, body, headers: seen.append((url, body, headers)) or 201)
    key, phone = push.new_key(), PHONE | {"site": "https://calendar.example.com"}
    assert push.send(key, phone, {"title": "Vitamin D"}) == push.send(key, phone, {"title": "\x01" * 400}) == "sent"
    (url, short, headers), (_, long, _) = seen
    assert url == PHONE["endpoint"] and b"Vitamin" not in short and len(short) == len(long) <= 4096
    # The signature is checked the way the service would.
    token, public = re.fullmatch(r"vapid t=(.+),k=(.+)", headers["Authorization"]).groups()
    signed, _, signature = token.rpartition(".")
    r, s = (int.from_bytes(push.unb64(signature)[i:i + 32], "big") for i in (0, 32))
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(public)).verify(
        encode_dss_signature(r, s), signed.encode(), ec.ECDSA(hashes.SHA256()))
    claims = json.loads(push.unb64(signed.split(".")[1]))
    assert claims["aud"] == "https://web.push.apple.com" and claims["sub"] == phone["site"]
    assert public == push.public_key(key)
    for status, result in ((410, "gone"), (503, "later"), (429, "later"), (403, "refused")):
        monkeypatch.setattr(push, "post", lambda *_: status)
        assert push.send(key, phone, {}) == result


@pytest.mark.parametrize("bad", [
    {"endpoint": "https://example.com/x"}, {"endpoint": "http://web.push.apple.com/x"}, {"endpoint": "https://127.0.0.1/x"},
    {"endpoint": "https://web.push.apple.com:22/x"}, {"endpoint": "https://a@web.push.apple.com/x"},
    {"endpoint": "https://evilpush.apple.com/x"}, {"endpoint": "https://web.push.apple.com/a\r\nX: y"},
    {"endpoint": "https://[x"}, {"endpoint": ""}, {"p256dh": "AAAA"}, {"p256dh": ""}, {"auth": "AAAA"}, {"auth": "é"}])
def test_alerts_only_go_to_push_services(app, client, bad):
    client.post("/alerts", data=PHONE | bad)
    assert not app.accounts.phones() and "Try Safari" in client.get("/alerts").text


def test_turning_alerts_on_and_off(app, client, sent):
    page = client.get("/alerts").text
    assert push.public_key(app.accounts.push_key()) in page and app.accounts.push_key() not in page
    client.post("/alerts", data=PHONE, headers=IPHONE)
    phone, = app.accounts.phones()
    page = client.get("/alerts").text
    assert phone["name"] == "iPhone" and "(this device)" in page and "Alerts: on for 1 device<" in client.get("/reminders").text
    assert app.store.settings()["timezone"] == "America/New_York"  # the one already chosen stays
    client.post(f"/alerts/{phone['id']}/test")
    assert len(sent) == 1 and "Sent to iPhone" in client.get("/alerts").text
    # The same device again, at a new address, isn't listed twice.
    client.post("/alerts", data=PHONE | {"endpoint": "https://web.push.apple.com/new", "moved": "1"})
    moved, = app.accounts.phones()
    assert moved["endpoint"].endswith("/new")
    sent.answer = "gone"
    client.post(f"/alerts/{moved['id']}/test")
    assert not app.accounts.phones()
    assert client.post("/alerts", data=PHONE | {"moved": "1"}).status_code == 404  # it was turned off
    client.post("/alerts", data=PHONE)
    client.post(f"/alerts/{app.accounts.phones()[0]['id']}/delete")
    assert not app.accounts.phones()
    for i in range(12):  # other browsers signed in to the same account
        app.accounts.phones() and client.delete_cookie("phone")
        client.post("/alerts", data=PHONE | {"endpoint": f"https://web.push.apple.com/{i}"})
    assert len(app.accounts.phones()) == 10


def test_signing_out_and_new_passwords_stop_alerts(app, client):
    client.post("/alerts", data=PHONE)
    client.post("/logout")
    assert not app.accounts.phones()
    client.post("/login", data={"password": "pw"})
    client.post("/alerts", data=PHONE)
    other = app.test_client()
    other.post("/login", data={"password": "pw"})
    other.post("/alerts", data=PHONE | {"endpoint": "https://fcm.googleapis.com/other"})
    client.post("/account/password", data={"current": "pw", "password": "long enough", "again": "long enough"})
    kept, = app.accounts.phones()
    assert kept["endpoint"] == PHONE["endpoint"]
    sam, _, account, _ = join(app, client, "sam")
    sam.post("/alerts", data=PHONE | {"endpoint": "https://fcm.googleapis.com/sam"})
    app.accounts.remove(account)
    assert len(app.accounts.phones()) == 1


def test_people_only_get_their_own_alerts(app, client, sent):
    sam, store, *_ = join(app, client, "sam")
    client.post("/alerts", data=PHONE)
    mine, = app.accounts.phones()
    sam.post(f"/alerts/{mine['id']}/test")
    sam.post(f"/alerts/{mine['id']}/delete")
    assert not sent and app.accounts.phones() == [mine] and "Browser" not in sam.get("/alerts").text
    store.save_event(event(title="Sam's", first_day="2027-05-12", start_time="08:00", location="", reminder="meeting"))
    app.accounts.checked(mine["id"], at(2027, 5, 12, 7, 59))
    alerts.send_due(app.accounts, at(2027, 5, 12, 8))
    assert not sent
    # A phone that changes hands follows whoever turned alerts on last.
    sam.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()
    assert phone["account"] != mine["account"]
    assert app.test_client().get("/alerts").location == "/login"


def test_reminders_alert_once_when_due(app, client, sent):
    def add(**kw):
        client.post("/reminders", data={"reminder": "medication", "title": "", "first_day": "2027-05-12", "times": [],
                                        "repeat": "none", "until": "", "location": "", "alert": "0"} | kw)

    add(title="Vitamin D", times=["08:00"], repeat="daily", until="2027-05-13", location="With food")
    add(title="Iron", times=["08:00"])
    add(reminder="doctor", title="Dr. Lee", first_day="2027-05-13", times=["10:30"], alert="1440")
    add(reminder="other", title="Passport", first_day="2027-05-14")
    add(title="Quiet", times=["08:01"], alert="-1")
    client.post("/events", data=event(title="Not a reminder", first_day="2027-05-12", last_day="", start_time="08:00", end_time=""))
    add(title="Wrong", alert="7")
    assert len(app.store.own_rows()) == 6
    client.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()
    app.accounts.checked(phone["id"], at(2027, 5, 12, 7, 59))

    def alerted(*when):
        sent.clear()
        alerts.send_due(app.accounts, at(*when))
        return [(m["title"], m["body"]) for _, m in sent]

    # Nothing says what they're for, until that's asked for.
    assert alerted(2027, 5, 12, 7, 59, 59) == []
    assert alerted(2027, 5, 12, 8, 0, 1) == [("2 reminders", "8 am")]
    assert alerted(2027, 5, 12, 8, 1, 1) == []
    assert alerted(2027, 5, 12, 10, 30) == [("Reminder", "Thu, May 13, 10:30 am")]
    client.post("/settings", data={"alert_text": "full", "back": "alerts"})
    app.accounts.checked(phone["id"], at(2027, 5, 12, 7, 59))
    assert alerted(2027, 5, 12, 8) == [("2 reminders", "8 am: Iron\n8 am: Vitamin D")]
    # An alert that didn't go through is tried again, for an hour.
    sent.answer = "later"
    assert alerted(2027, 5, 13, 8) == alerted(2027, 5, 13, 8, 1) == [("Vitamin D", "8 am · With food")]
    sent.answer = "sent"
    assert len(alerted(2027, 5, 13, 8, 59)) == 1 and alerted(2027, 5, 13, 9) == []
    assert alerted(2027, 5, 14, 9) == [("Passport", "Today")]
    assert alerted(2027, 5, 15, 8) == []
    sent.answer = "gone"
    add(title="Last", first_day="2027-05-16", times=["08:00"])
    assert len(alerted(2027, 5, 16, 8)) == 1 and not app.accounts.phones()


def test_the_morning_summary(app, client, sent, monkeypatch):
    def add(title, **kw):
        client.post("/events", data=event(title=title, first_day="2027-05-12", last_day="2027-05-12") | kw)

    def remind(kind, title, **kw):
        client.post("/reminders", data={"reminder": kind, "title": title, "first_day": "2027-05-12", "times": ["07:30"],
                                        "repeat": "none", "until": "", "location": "", "alert": "-1"} | kw)

    def summaries(*when):
        sent.clear()
        alerts.send_due(app.accounts, at(*when))
        return [m["body"].splitlines() for _, m in sent if m["tag"] == "morning"]

    def rewind(*when):
        app.accounts.checked(app.accounts.phones()[0]["id"], at(*when))

    add("Lunch with Kim", start_time="12:00", end_time="13:00")
    add("Pottery", start_time="09:00", end_time="10:00")
    add("Trip", all_day="1", last_day="2027-05-13")
    remind("doctor", "Dr. Lee", times=["15:30"])
    remind("medication", "Iron", repeat="daily")
    client.post("/alerts", data=PHONE)
    app.store.lists.save_dinners({date(2027, 5, 12): "Tacos"}, date(2027, 5, 12))
    monkeypatch.setattr(store_module.Store, "weather", lambda *_: {date(2027, 5, 12): weather.Weather("rain", "Showers", 61, 48, 70)})
    pun = puns.for_day(date(2027, 5, 12))
    rest = ["Showers, 61° / 48°, 70% chance of rain", "Dinner: Tacos", pun]
    rewind(2027, 5, 12, 6, 59)
    assert summaries(2027, 5, 12, 7) == []  # off until someone wants it
    client.post("/settings", data={"morning": "private", "morning_at": "07:00", "back": "alerts"})
    rewind(2027, 5, 12, 6, 58)
    assert summaries(2027, 5, 12, 6, 59) == []
    assert summaries(2027, 5, 12, 7) == [["4 things today, the first at 9 am", *rest]]
    assert sent[0][1]["title"] == "Wednesday, May 12" and sent[0][1]["url"] == "/"
    assert summaries(2027, 5, 12, 7, 1) == []
    client.post("/settings", data={"morning": "full", "morning_at": "07:00", "back": "alerts"})
    rewind(2027, 5, 12, 6, 59)
    assert summaries(2027, 5, 12, 7) == [["Trip", "9 am: Pottery", "12 pm: Lunch with Kim", "3:30 pm: Reminder", *rest]]
    client.post("/settings", data={"alert_text": "full", "back": "alerts"})
    rewind(2027, 5, 12, 6, 59)
    assert "3:30 pm: Dr. Lee" in summaries(2027, 5, 12, 7)[0]
    # A day with less, and one with more than fits.
    assert summaries(2027, 5, 13, 7)[0][0] == "Trip" and summaries(2027, 5, 14, 7)[0][0] == "Nothing planned today"
    assert summaries(2027, 12, 25, 7)[0][:2] == ["Christmas Day", "Nothing planned today"]
    for i in range(4):
        add(f"Extra {i}", start_time="20:00", end_time="21:00")
    rewind(2027, 5, 12, 6, 59)
    assert "and 3 more" in summaries(2027, 5, 12, 7)[0]
    # It goes by the person's own clock, and a time that makes no sense changes nothing.
    client.post("/settings", data={"morning": "full", "morning_at": "nope", "back": "alerts"})
    app.store.save_settings(timezone="America/Los_Angeles")
    rewind(2027, 5, 14, 6, 59)
    assert summaries(2027, 5, 14, 7) == [] and len(summaries(2027, 5, 14, 10)) == 1
    client.post("/settings", data={"morning": "off", "morning_at": "07:00", "back": "alerts"})
    assert summaries(2027, 5, 15, 10) == []


def test_the_morning_summary_hides_what_is_private(app, client):
    now = datetime(2027, 5, 12, 7, tzinfo=NY)
    rows = [(Event("Therapy", datetime(2027, 5, 12, 9), datetime(2027, 5, 12, 10), private=True), None)] * 2
    app.accounts.events = lambda *_: rows
    counted, named = (morning.message(app.accounts, 1, now, says)["body"] for says in ("private", "full"))
    assert counted.startswith("1 thing today, at 9 am\n") and named.startswith("9 am: Private event\n")


def test_the_morning_summary_and_reminders_dont_hold_each_other_up(app, client, sent, monkeypatch):
    client.post("/reminders", data={"reminder": "other", "title": "Bins", "first_day": "2027-05-12", "times": ["07:00"],
                                    "repeat": "none", "until": "", "location": "", "alert": "0"})
    client.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()
    app.store.save_settings(morning="private")

    def tags(*when):
        sent.clear()
        alerts.send_due(app.accounts, at(*when))
        return [m["tag"].split("-")[0] for _, m in sent]

    app.accounts.checked(phone["id"], at(2027, 5, 12, 6, 59))
    monkeypatch.setattr(push, "send", lambda key, phone, m: sent.append((0, m)) or ("sent" if m["tag"] == "morning" else "later"))
    assert tags(2027, 5, 12, 7) == ["morning", "reminder"] and tags(2027, 5, 12, 7, 1) == ["reminder"]
    app.accounts.checked(phone["id"], at(2027, 5, 12, 6, 59))
    monkeypatch.setattr(morning, "message", lambda *_: 1 / 0)
    assert tags(2027, 5, 12, 7) == ["reminder"]


def test_the_morning_summary_on_the_alerts_page(app, client, sent, household):
    sam = household[0]
    client.post("/events?cal=1", data=event(title="Movie night"))
    page = sam.get("/alerts").text
    assert "Movie night" in page and "1 thing today, at 9 am" in page and "turn alerts on first" in page and "this device now" not in page
    sam.post("/alerts", data=PHONE)
    sam.post("/settings", data={"morning": "full", "morning_at": "06:15", "back": "alerts"})
    assert 'value="06:15"' in sam.get("/alerts").text
    sam.post(f"/alerts/{app.accounts.phones()[0]['id']}/test", data={"morning": "1"})
    assert "Movie night" in sent[0][1]["body"]


def test_the_morning_summary_keeps_the_weather_coming(app, client, monkeypatch):
    asked = forecast(monkeypatch)
    client.post("/weather/place", data=PLACE)
    app.store.save_settings(widgets={"on": [], "side": "right"}, live_widgets={"on": [], "side": "right"}, forecast=None)
    before = len(asked)
    app.store.refresh_weather()
    assert len(asked) == before
    app.store.save_settings(morning="private")
    app.store.refresh_weather()
    assert len(asked) == before + 1


def test_alerts_when_the_clocks_change(app):
    def when(day, start, alert):
        row = {"reminder": "meeting", "alert": alert, "first_day": day, "start_time": start, "repeat": "none", "until": None}
        noon = datetime.fromisoformat(day + "T12:00").timestamp()
        (t, _), = alerts.due([(row, NY)], NY, noon - 3 * 86400, noon + 86400)
        return datetime.fromtimestamp(t, NY).strftime("%d %H:%M")

    assert when("2027-03-14", "08:00", 1440) == "13 08:00"
    assert when("2027-03-14", "03:30", 60) == "14 01:30"
    assert when("2027-11-07", "08:00", 1440) == "06 08:00"


def test_reminders_saved_before_alerts_get_them(tmp_path):
    first = create_app(tmp_path, "pw").accounts
    first.store(first.all()[0])
    home = tmp_path / "users" / "1" / "carpeinkem.db"
    with store_module.Connection(home, first.key) as db:
        db.execute("ALTER TABLE events DROP COLUMN alert")
        db.execute("PRAGMA user_version = 0")  # not checked since the update, see store.RUN
        db.execute("INSERT INTO events (title, first_day, last_day, start_time, end_time, reminder) "
                   "VALUES ('Kept', '2027-01-05', '2027-01-05', '08:00', '08:00', 'doctor')")
    with first.db() as db:
        db.execute("DROP TABLE phones")
        db.execute("DELETE FROM meta WHERE key = 'push_key'")
    app = create_app(tmp_path)
    row, = app.accounts.store(app.accounts.all()[0]).own_rows()
    assert (row["title"], row["reminder"], row["alert"]) == ("Kept", "doctor", 0)
    assert app.accounts.push_key() == create_app(tmp_path).accounts.push_key()  # made once, then kept
    assert app.test_client().post("/login", data={"password": "pw"}).status_code == 302


def test_phone_app_files_need_no_password(app):
    c = app.test_client()
    assert "showNotification" in c.get("/sw.js").text and "javascript" in c.get("/sw.js").mimetype
    icons = c.get("/manifest.webmanifest").json["icons"]
    for icon in icons:
        assert Image.open(io.BytesIO(c.get(icon["src"]).data)).size == tuple(map(int, icon["sizes"].split("x")))
    assert {(i["purpose"], i["sizes"]) for i in icons} == {(p, s) for p in ("any", "maskable") for s in ("192x192", "512x512")}


def test_app_page_shows_how_to_install_it_signed_in_or_not(app, client):
    for c in (client, app.test_client()):
        answer = c.get("/app")
        assert answer.status_code == 200 and "Add to Home Screen" in answer.text and "<svg" in answer.text
    assert "<header>" not in answer.text and "Sign out" not in answer.text and "Set-Cookie" not in answer.headers
    assert 'href="/app"' in client.get("/").text and 'href="/app"' in client.get("/account").text


def test_app_matches_the_colors_someone_picked(app, client):
    bars = lambda: re.findall(r'<meta name="theme-color" content="(#\w{6})"( media="[^"]+")?', client.get("/").text)
    app.store.save_settings(site_shade="auto")
    dark, light = bars()  # a browser takes the first that fits
    assert dark[1] and not light[1] and dark[0] != light[0]


NOW = datetime(2026, 12, 30, 16, 45)  # a Wednesday


@pytest.mark.parametrize("text, title, first, last, start, end", [
    ("dentist Tuesday 3pm", "Dentist", "2027-01-05", None, "15:00", "16:00"),
    ("Dentist, Tuesday, 3 p.m.", "Dentist", "2027-01-05", None, "15:00", "16:00"),
    ("3:30 on tue dentist", "Dentist", "2027-01-05", None, "15:30", "16:30"),
    ("dentist next friday", "Dentist", "2027-01-08", None, None, None),
    ("call mom 3pm", "Call mom", "2026-12-31", None, "15:00", "16:00"),  # 3 pm has passed today
    ("call mom 5pm", "Call mom", "2026-12-30", None, "17:00", "18:00"),
    ("drinks tonight 9-1", "Drinks", "2026-12-30", "2026-12-31", "21:00", "01:00"),
    ("countdown thursday at midnight", "Countdown", "2027-01-01", None, "00:00", "01:00"),
    ("shift 11-1pm friday", "Shift", "2027-01-01", None, "11:00", "13:00"),
    ("party jan 5-8pm", "Party", "2027-01-05", None, "20:00", "21:00"),
    ("trip jan 5-8", "Trip", "2027-01-05", "2027-01-08", None, None),
    ("trip dec 30 - jan 2", "Trip", "2026-12-30", "2027-01-02", None, None),
    ("camping jan 8 for 3 days", "Camping", "2027-01-08", "2027-01-10", None, None),
    ("massage 1/5 14:20 for 90 minutes", "Massage", "2027-01-05", None, "14:20", "15:50"),
    ("review in 2 weeks", "Review", "2027-01-13", None, None, None),
    ("leave in 2 hours", "Leave", "2026-12-30", None, "18:45", "19:45"),
    ("run tomorrow morning", "Run", "2026-12-31", None, "09:00", "10:00"),
    # Words that look like a day or time but belong to the title
    ("tomorrow pick up the Sunday paper", "Pick up the Sunday paper", "2026-12-31", None, None, None),
    ("buy sun hat friday", "Buy sun hat", "2027-01-01", None, None, None),
    ("turn lights on tomorrow", "Turn lights on", "2026-12-31", None, None, None),
    ("pick up 3 kids tomorrow", "Pick up 3 kids", "2026-12-31", None, None, None),
    ("look at houses saturday", "Look at houses", "2027-01-02", None, None, None),
    ("monthly report friday", "Monthly report", "2027-01-01", None, None, None),
])
def test_quick_add_reads(text, title, first, last, start, end):
    found, problem = quick.read(text, NOW)
    assert not problem and found["repeat"] == "none"
    assert (found["title"], found["first_day"], found["last_day"]) == (title, first, last or first)
    assert (found["start_time"] or None, found["end_time"] or None) == (start, end)


@pytest.mark.parametrize("text, title, first, repeat, until", [
    ("yoga every tuesday 6-7pm until march 1", "Yoga", "2027-01-05", "weekly", "2027-03-01"),
    ("trash every wednesday", "Trash", "2026-12-30", "weekly", ""),
    ("trash wednesdays 9am", "Trash", "2027-01-06", "weekly", ""),
    ("take pills every day at 8am", "Take pills", "2026-12-31", "daily", ""),
    ("rent on the 1st of every month", "Rent", "2027-01-01", "monthly", ""),
    ("every may 4 star wars day", "Star wars day", "2027-05-04", "yearly", ""),
])
def test_quick_add_repeats(text, title, first, repeat, until):
    found, problem = quick.read(text, NOW)
    assert not problem
    assert tuple(found[k] for k in ("title", "first_day", "repeat", "until")) == (title, first, repeat, until)


@pytest.mark.parametrize("text, title, first, how", [
    ("trash every other tuesday 7am", "Trash", "2027-01-05", "every other week"),
    ("payday every second friday starting jan 8", "Payday", "2027-01-08", "every other week"),
    ("1:1 with Sam biweekly tuesday 3pm", "1:1 with Sam", "2027-01-05", "every other week"),
    ("water plants every 3 days", "Water plants", "2026-12-30", "every 3 days"),
    ("pills every other morning", "Pills", "2026-12-31", "every other day"),
    ("taxes quarterly on the 15th", "Taxes", "2027-01-15", "every 3 months"),
    ("book club first monday of the month 7pm", "Book club", "2027-01-04", "every month on the first Monday"),
    ("review the last friday of every other month", "Review", "2027-01-29", "every other month on the last Friday"),
    ("board every 3 months on the second tuesday 10am", "Board", "2027-01-12", "every 3 months on the second Tuesday"),
    ("team lunch monthly on the third thursday noon", "Team lunch", "2027-01-21", "every month on the third Thursday"),
    ("drinks every last friday 5pm", "Drinks", "2027-01-29", "every month on the last Friday"),
    ("standup every weekday 9am", "Standup", "2026-12-31", "every weekday"),
    ("gym every mon, wed and fri 6pm", "Gym", "2026-12-30", "every week on Monday, Wednesday and Friday"),
    ("gym every other week on tuesday and thursday", "Gym", "2026-12-31", "every other week on Tuesday and Thursday"),
    ("soccer every other weekend", "Soccer", "2027-01-02", "every other week on Saturday and Sunday"),
])
def test_quick_add_smarter_repeats(text, title, first, how):
    found, problem = quick.read(text, NOW)
    assert not problem
    assert (found["title"], found["first_day"], repeats.words(found)) == (title, first, how)


@pytest.mark.parametrize("text, hint", [
    ("dentist", "Which day"), ("lunch next week 3pm", "Which day"), ("rent every month", "the 1st"), ("tuesday 3pm", "What is it"),
    ("", "Which day"), ("dentist feb 30", "Feb 30"), ("Monday jan 5 dentist", "is a Tuesday"), ("trip jan 8-5", "ends before"),
    ("gym mon and wed 6pm", "one at a time"), ("pills every 6 hours", "not that way"), ("chess every third tuesday", "Every 3 weeks, or the third"), ("chess first and third monday of the month", "one at a time"), ("party in 999 years in 999 years", ""),
])
def test_quick_add_asks_when_unsure(text, hint):
    assert hint in quick.read(text, NOW)[1]


def test_smarter_repeats_on_the_site(app, client, household):
    client.post("/events", data=event(title="Trash", first_day="2027-01-05", last_day="2027-01-05", repeat="weekly", step="2"))
    client.post("/events", data=event(title="Book club", first_day="2027-01-04", last_day="2027-01-04", repeat="monthly", pattern="nth", calendar="1"))
    january, february = (client.get("/?month=2027-" + m).text for m in ("01", "02"))
    trash, book = (lambda page: page.count("</b> Trash")), (lambda page: page.count("</b> Book club"))
    assert (trash(january), book(january), trash(february), book(february)) == (3, 2, 3, 2)  # with the days around the month
    assert book(household[0].get("/?month=2027-02").text) == 2
    # Weeks start on Sunday for this person. The first day moves to a day that's picked.
    client.post("/events", data=event(title="Gym", first_day="2027-01-05", last_day="2027-01-05", repeat="weekly", step="2", pattern="0,6"))
    row = app.store.own_rows()[-1]
    assert (row["first_day"], row["last_day"], row["step"], row["pattern"]) == ("2027-01-10", "2027-01-10", 2, "6,0")
    client.post(f"/events/{row['id']}", data=event(first_day="2027-01-10", last_day="2027-01-10"))
    assert (app.store.own_rows()[-1]["step"], app.store.own_rows()[-1]["pattern"]) == (1, "")
    before = app.store.own_rows()
    for bad in ({"step": "0"}, {"step": "100"}, {"step": "x"}, {"pattern": "7"}, {"pattern": "nth"}, {"repeat": "monthly", "pattern": "last"},
                {"pattern": "0,1", "last_day": "2027-01-07"}):
        client.post("/events", data=event(first_day="2027-01-05") | {"last_day": "2027-01-05", "repeat": "weekly"} | bad)
    assert app.store.own_rows() == before
    # Quick add saves them, and so do reminders, with their alerts.
    client.post("/quick", data={"text": "standup every weekday 9am"})
    assert app.store.own_rows()[-1]["pattern"] == "0,1,2,3,4"
    client.post("/reminders", data={"reminder": "medication", "title": "Shot", "first_day": "2027-01-01", "times": ["08:00"], "repeat": "monthly", "pattern": "nth"})
    assert "Every month on the first Friday, next" in client.get("/reminders").text
    row = app.store.own_rows()[-1]
    for day, count in (("2027-02-05", 1), ("2027-02-01", 0)):
        at = datetime.fromisoformat(day + "T08:00").replace(tzinfo=NY).timestamp()
        assert len(alerts.due([(row, NY)], NY, at - 60, at)) == count


def test_quick_add_finds_the_place():
    for text in ("lunch with Sam at Luigi's friday noon", "lunch at Luigi's with Sam friday 12"):
        found = quick.read(text, NOW)[0]
        assert (found["title"], found["location"], found["start_time"]) == ("Lunch with Sam", "Luigi's", "12:00")


def test_quick_add_on_the_site(app, client):
    seen = client.post("/quick/read", data={"text": "dentist tomorrow 3pm"}).json
    assert seen["title"] == "Dentist" and seen["when"].startswith("Tomorrow (") and "3 pm to 4 pm" in seen["when"]
    assert not app.store.own_rows()  # reading saves nothing

    tomorrow = (today() + timedelta(1)).isoformat()
    answer = client.post("/quick", data={"text": "dentist tomorrow 3pm"})
    assert answer.location == f"/?month={tomorrow[:7]}"
    row = app.store.own_rows()[0]
    assert (row["title"], row["first_day"], row["start_time"], row["end_time"]) == ("Dentist", tomorrow, "15:00", "16:00")
    assert "Added Dentist" in client.get(answer.location).text
    assert "Added Dentist" not in client.get(answer.location).text  # only once

    page = client.post("/quick", data={"text": 'dentist "><script>'})
    assert page.status_code == 200 and 'value="dentist &#34;&gt;&lt;script&gt;"' in page.text
    assert client.post("/quick/read", data={"text": "x jan 5 1950"}).json["problem"]  # same limits as the form
    assert len(app.store.own_rows()) == 1
    assert client.get("/quick").location == "/"
    assert app.test_client().post("/quick", data={"text": "dentist tomorrow"}).location == "/login"
    # Undo is the usual delete, and other people never see it.
    assert not join(app, client, "sam")[1].own_rows()
    client.post(f"/events/{row['id']}/delete")
    assert not app.store.own_rows()


@pytest.fixture
def household(app, client):
    """The owner's shared calendar, with Sam in it. Kim has an account, but isn't in it."""
    sam, sam_store, sam_account, _ = join(app, client, "sam")
    kim, kim_store, kim_account, _ = join(app, client, "kim")
    client.post("/shared", data={"name": "Household"})
    client.post("/shared/1/invite", data={"name": " Sam "})
    sam.post("/shared/1/accept")
    sam_store.save_settings(timezone="America/New_York")
    return sam, sam_store, sam_account, kim, kim_store, kim_account


def shared_rows(app, number=1):
    return app.accounts.shared.store({"id": number}).own_rows()


def test_shared_events_show_for_everyone_in_it(app, client, household):
    sam, sam_store, _, kim, *_ = household
    keys = [a["screen_key"] for a in app.accounts.all()]

    def screens():
        return [app.test_client().get("/screen.png?key=" + k).headers["ETag"] for k in keys]

    before = screens()
    client.post("/events", data=event(title="Owner secret"))
    sam.post("/events", data=event(title="Movie night", calendar="1"))
    assert "Movie night" in client.get("/").text and "Movie night" in sam.get("/").text
    assert "Movie night" not in kim.get("/").text and "Household" not in kim.get("/").text
    assert "Owner secret" not in sam.get("/").text and not sam_store.own_rows()
    after = screens()
    assert [a != b for a, b in zip(before, after)] == [True, True, False]
    # Anyone in it can change or delete what someone else added.
    client.post("/events/1?cal=1", data=event(title="Game night", calendar="1"))
    assert "Game night" in sam.get("/").text
    client.post("/events/1/delete?cal=1")
    assert not shared_rows(app) and [r["title"] for r in app.store.own_rows()] == ["Owner secret"]
    # Changing one that's gone says so.
    sam.post("/events/1?cal=1", data=event(title="Late", calendar="1"))
    assert "isn&#39;t there anymore" in sam.get("/").text and not shared_rows(app)


def test_people_outside_a_shared_calendar_cannot_touch_it(app, client, household):
    sam, _, sam_account, kim, kim_store, kim_account = household
    client.post("/events", data=event(title="Ours", calendar="1"))
    kim.post("/events", data=event(title="Kim's"))
    before = shared_rows(app)
    for path, data in (("/events", event(calendar="1")), ("/events/1?cal=1", event()), ("/events/1?cal=1", event(calendar="")),
                       ("/events/1?cal=", event(calendar="1")), ("/events/1/delete?cal=1", {}), ("/events/1?cal=x", event()),
                       ("/reminders/1/delete?cal=1", {}), ("/shared/1/invite", {"name": "kim"}),
                       ("/shared/1/change", {"name": "x", "timezone": "UTC"}), ("/shared/1/delete", {"name": "Household"}),
                       (f"/shared/1/remove/{sam_account['id']}", {})):
        assert kim.post(path, data=data).status_code == 404, path
    kim.post("/shared/1/accept")  # without an invitation
    kim.post("/shared/1/leave")
    assert "Ours" not in kim.get("/").text and shared_rows(app) == before
    assert [r["title"] for r in kim_store.own_rows()] == ["Kim's"]
    # Being in it isn't enough to manage it.
    for path in ("invite", "change", "delete", "remove/1"):
        assert sam.post("/shared/1/" + path, data={"name": "Household", "timezone": "UTC"}).status_code == 403
    # An invitation alone shows nothing, and saying no ends it.
    client.post("/shared/1/invite", data={"name": "kim"})
    assert "invited to a shared calendar" in kim.get("/").text and "Ours" not in kim.get("/").text
    assert kim.post("/events", data=event(calendar="1")).status_code == 404
    kim.post("/shared/1/leave")
    assert "invited" not in kim.get("/").text and len(app.accounts.shared.people({"id": 1})) == 2


def test_moving_events_between_calendars(app, client, household):
    sam = household[0]
    client.post("/reminders", data={"reminder": "doctor", "title": "Checkup", "first_day": today().isoformat(), "times": ["09:00"]})
    client.post("/events/1", data=event(title="Checkup", calendar="1"))
    assert not app.store.own_rows() and shared_rows(app)[0]["reminder"] == "doctor"
    # It's still today's where the calendar is, wherever Sam is.
    household[1].save_settings(timezone="Pacific/Kiritimati")
    assert "today, 9 am (America/New_York)" in sam.get("/reminders").text
    assert "Checkup" in sam.get("/reminders").text and "Checkup" in sam.get("/reminders/1?cal=1").text
    assert sam.get("/reminders/1").status_code == 302  # that number on their own calendar
    # A mistake or a full calendar loses nothing.
    client.post("/events/1?cal=1", data=event(title="", calendar=""))
    assert len(shared_rows(app)) == 1
    client.post("/reminders/1?cal=1", data={"reminder": "doctor", "title": "Mine", "first_day": today().isoformat(), "times": [], "calendar": ""})
    assert not shared_rows(app) and app.store.own_rows()[0]["title"] == "Mine"
    client.post("/events/77", data=event(calendar="1"))
    assert not shared_rows(app)


def test_shared_events_across_time_zones(app, client, household):
    sam, sam_store, *_ = household
    sam_store.save_settings(timezone="Asia/Tokyo")
    client.post("/events", data=event(title="Call", first_day="2027-01-05", last_day="2027-01-05", start_time="20:00", end_time="21:00", calendar="1"))
    client.post("/events", data=event(title="Trip", first_day="2027-01-05", last_day="2027-01-05", all_day="1", calendar="1"))
    calendar = app.accounts.shared.of(1)[0]

    def seen(zone, day):
        return {e.title: e.start for e, _ in app.accounts.shared.events(calendar, day, day + timedelta(1), ZoneInfo(zone))}

    fifth, sixth = date(2027, 1, 5), date(2027, 1, 6)
    assert seen("America/New_York", fifth) == {"Call": datetime(2027, 1, 5, 20), "Trip": datetime(2027, 1, 5)}
    assert seen("Asia/Tokyo", fifth) == {"Trip": datetime(2027, 1, 5)}
    assert seen("Asia/Tokyo", sixth) == {"Call": datetime(2027, 1, 6, 10)}
    assert 'data-zone="America/New_York"' in sam.get("/").text and 'data-zone=""' in client.get("/").text


def test_managing_a_shared_calendar(app, client, household):
    sam, _, sam_account, kim, _, kim_account = household

    def says(path, **data):
        client.post(path, data=data)
        return client.get("/shared").text

    assert "Nobody here" in says("/shared/1/invite", name="nobody")
    assert "already in" in says("/shared/1/invite", name="sam")
    assert "time zone" in says("/shared/1/change", name="Home", timezone="Mars/Base")
    assert "Home &amp; away" in says("/shared/1/change", name="Home & away", timezone="America/New_York")
    assert "Give the calendar a name" in client.post("/shared", data={"name": " "}).text
    client.post("/events", data=event(title="Stays", calendar="1"))
    client.post("/shared/1/invite", data={"name": "kim"})
    client.post(f"/shared/1/remove/{kim_account['id']}")
    client.post("/shared/1/remove/1")  # not yourself
    kim.post("/shared/1/accept")
    assert "Stays" not in kim.get("/").text and "Stays" in client.get("/").text
    # When the manager leaves, someone who joined takes over. The last one out deletes it.
    client.post("/shared/1/leave")
    assert "Stays" not in client.get("/").text and "Stays" in sam.get("/").text
    assert app.accounts.shared.of(sam_account["id"])[0]["manager"] == sam_account["id"]
    sam.post("/shared/1/delete", data={"name": "wrong"})
    folder = app.accounts.shared.home(1)
    assert folder.exists() and "Stays" in sam.get("/").text
    sam.post("/account/delete", data={"current": "long enough"})
    assert not folder.exists() and not app.accounts.shared.people({"id": 1})
    # A new one never gets an old one's number.
    client.post("/shared", data={"name": "Next"})
    assert app.accounts.shared.of(1)[0]["id"] == 2
    client.post("/shared/2/delete", data={"name": "next"})
    assert not app.accounts.shared.of(1) and not app.accounts.shared.home(2).exists()


def test_deleting_an_account_keeps_shared_calendars_for_the_others(app, client, household):
    sam, _, sam_account, kim, *_ = household
    sam.post("/shared", data={"name": "Book club"})
    sam.post("/shared/2/invite", data={"name": "kim"})
    kim.post("/shared/2/accept")
    sam.post("/events", data=event(title="Chapter 3", calendar="2"))
    client.post(f"/people/{sam_account['id']}/remove", data={"name": "sam"})
    assert "Chapter 3" in kim.get("/").text and "Invite by user name" in kim.get("/shared").text
    assert [p["name"] for p in app.accounts.shared.people({"id": 1})] == ["owner"]


def test_limits_on_sharing(app, client, household, monkeypatch):
    monkeypatch.setattr("carpeinkem.shared.MAX_CALENDARS", 1)
    assert "up to 1 shared" in client.post("/shared", data={"name": "Second"}).text
    assert len(app.accounts.shared.of(1)) == 1
    monkeypatch.setattr("carpeinkem.shared.MAX_PEOPLE", 2)
    client.post("/shared/1/invite", data={"name": "kim"})
    assert "up to 2 people" in client.get("/shared").text and len(app.accounts.shared.people({"id": 1})) == 2


def shared_lists(app, number=1):
    return app.accounts.shared.store({"id": number}).lists


def test_chores_take_turns(app, client):
    mine, now = app.store.lists, today()
    assert lists.read_turns(" Kim,  Sam and Leo & kim\n") == ["Kim", "Sam", "Leo"] and lists.read_turns("Sandy") == ["Sandy"]
    client.post("/widgets/todos", data={"title": "Bins", "every": "0", "turns": "Kim, Sam"})
    assert "how often it comes back" in client.get("/widgets").text and not mine.todos(now)
    client.post("/widgets/todos", data={"title": "Bins", "every": "7", "turns": "Kim, Sam, Leo"})
    assert "Kim&#39;s turn" in client.get("/widgets").text or "Kim's turn" in client.get("/widgets").text

    def who(day=now):
        return mine.todos(day)[0]["who"]

    for _ in range(2):  # a second tap, or a second person, doesn't use up a turn
        client.post("/widgets/todos/1", data={"done": "1"})
        assert who() == "Sam" and not mine.todos(now)[0]["open"]
    assert "Sam is next" in client.get("/widgets").text
    for _ in range(2):
        client.post("/widgets/todos/1", data={"done": "0"})
        assert who() == "Kim" and mine.todos(now)[0]["open"]
    mine.tick(1, True, now - timedelta(7))
    assert who() == "Sam" and mine.todos(now)[0]["open"]  # it's back
    mine.tick(1, True, now)
    assert who() == "Leo"
    mine.tick(1, False, now)
    for _ in range(2):  # skipping someone who was skipped a moment ago does nothing
        client.post("/widgets/todos/1/skip", data={"who": "Sam"})
        assert who() == "Leo"


def test_shared_todos(app, client, household):
    sam, sam_store, _, kim, *_ = household
    client.post("/widgets/todos", data={"title": "Own secret", "every": "0"})
    client.post("/widgets/todos", data={"title": "Dishes", "every": "1", "calendar": "1", "turns": "owner, sam"})
    sam.post("/widgets/todos", data={"title": "Lamp", "every": "0", "calendar": "1"})
    page = sam.get("/widgets").text
    assert "Dishes" in page and "Lamp" in page and "Own secret" not in page and "Dishes" not in kim.get("/widgets").text
    # Both have a to-do with number 1, on a display too, and each is checked off on its own list.
    for c in (client, sam):
        c.post("/settings", data={"display": "live"})
        c.post("/widgets/pick", data=pick(("todos", "beside")))
    device, keys = app.test_client(), [{"X-Screen-Key": a["screen_key"]} for a in app.accounts.all()]
    found = device.get("/display/lists", headers=keys[0]).json["todos"]
    assert [(t["id"], t["name"]) for t in found] == [(1, "Own secret"), ("1-1", "Dishes (owner)"), ("1-2", "Lamp")]
    assert {"todo,1", "todo,1-1", "todo,1-2"} <= {",".join(t.split(",")[:2]) for t in live(app).headers["X-Taps"].split(";")}
    assert device.post("/display/check", data={"kind": "todo", "id": "1-1", "done": 1}, headers=keys[1]).status_code == 200
    assert device.post("/display/check", data={"kind": "todo", "id": "1-2", "done": 1}, headers=keys[2]).status_code == 404
    assert device.post("/display/check", data={"kind": "todo", "id": "1-", "done": 1}, headers=keys[0]).status_code == 400
    assert [t["open"] for t in shared_lists(app).todos(today())] == [False, True] and app.store.lists.todos(today())[0]["open"]
    client.post("/widgets/todos/2?cal=1", data={"done": "1", "back": "calendar"})
    client.post("/widgets/todos/clear")
    assert [t["title"] for t in shared_lists(app).todos(today())] == ["Dishes"]
    assert "Dishes" in client.get("/").text
    # Nobody else can touch them.
    for path in ("/widgets/todos/1?cal=1", "/widgets/todos/1/skip?cal=1", "/widgets/todos/1/delete?cal=1", "/groceries?cal=1", "/groceries/1?cal=1",
                 "/groceries/clear?cal=1", "/widgets/groceries/1/delete?cal=1", "/widgets/dinners?cal=1"):
        assert kim.post(path, data={"items": "x", "who": "sam", "done": "1", "day": str(today()), "title": "x"}).status_code == 404, path
    assert kim.post("/widgets/todos", data={"title": "x", "every": "0", "calendar": "1"}).status_code == 404
    assert kim.get("/groceries?cal=1").status_code == 404 and kim.get("/widgets?dinners=1").status_code == 404
    sam.post("/shared/1/leave")
    assert "Dishes" not in sam.get("/widgets").text and "Dishes" in client.get("/widgets").text


def test_shared_dinners(app, client, household):
    sam, now = household[0], today()
    days = [str(now + timedelta(i)) for i in range(7)]
    client.post("/widgets/dinners", data={"day": days[:1], "title": ["Leftovers"]})
    sam.post("/widgets/dinners?cal=1", data={"day": days, "title": ["Soup", "Tacos"] + [""] * 5})
    assert "Leftovers, Soup" in client.get("/groceries").text and "Leftovers" not in sam.get("/groceries").text
    assert 'value="Leftovers"' in client.get("/widgets").text and 'value="Soup"' in client.get("/widgets?dinners=1").text
    assert 'value="Soup"' in sam.get("/widgets").text  # it opens the one used last
    # Someone whose page is older only changes what they typed.
    client.post("/widgets/dinners?cal=1", data={"day": days, "before": [""] * 7, "title": ["", "", "Pizza"] + [""] * 4})
    assert list(shared_lists(app).dinners().values()) == ["Soup", "Tacos", "Pizza"]
    client.post("/widgets/dinners?cal=1", data={"day": days[:1], "before": ["Soup"], "title": [""]})
    assert list(shared_lists(app).dinners().values()) == ["Tacos", "Pizza"]


def test_meal_ideas(app, client, household):
    sam, _, _, kim, *_ = household
    now, mine, ours = today(), app.store.lists, shared_lists(app)
    day = str(now + timedelta(2))
    client.post("/meals?cal=", data={"title": " My  soup ", "items": "Leeks"})
    client.post("/meals?cal=1", data={"title": "Tacos", "items": "Tortillas\r\n Beans\n<b>Salsa\nbeans\n1 onion, chopped"})
    assert [(m["title"], m["items"]) for m in ours.meals()] == [("Tacos", ["Tortillas", "Beans", "<b>Salsa", "1 onion, chopped"])]
    assert lists.read_items("Rice, 1,5 l stock,\n") == ["Rice", "1,5 l stock"]
    page = sam.get("/meals?cal=1").text
    assert "&lt;b&gt;Salsa" in page and "Shared with owner" in page and "My soup" not in page + sam.get("/meals?cal=").text
    assert "My soup" in client.get("/meals?cal=").text and "meal-1" not in kim.get("/meals").text
    # On a day, with only the ingredients that are needed, on the same list as the idea.
    ours.save_dinners({now + timedelta(2): "Pizza"}, now)
    assert sam.post("/meals/1/plan?cal=1", data={"day": day, "have": ["Tortillas", "<b>Salsa"]}).location == "/meals?cal=1"
    assert "Tacos planned for" in (page := sam.get("/meals?cal=1").text) and "instead of Pizza, and 2 ingredients on the" in page
    assert ours.dinners() == {now + timedelta(2): "Tacos"} and [i["title"] for i in ours.groceries(now)] == ["Beans", "1 onion, chopped"]
    assert not mine.dinners() and not mine.groceries(now)
    page = client.get("/widgets?dinners=1").text
    assert "/meals?cal=1#meal-1" in page and '<option value="Tacos">' in page
    assert '<option value="" selected>' in sam.get("/meals?cal=1").text  # it's planned, so not on another day by itself
    assert '<option value="" selected>' not in client.get("/meals?cal=").text
    # Either one alone, but not neither. A list that's full leaves the plan alone.
    client.post("/meals/1/plan?cal=", data={"day": ""})
    client.post("/meals/1/plan?cal=", data={"day": str(now), "have": "Leeks"})
    assert "tonight, and you have everything" in client.get("/meals").text
    assert mine.dinners() == {now: "My soup"} and [i["title"] for i in mine.groceries(now)] == ["Leeks"]
    client.post("/meals/1/plan?cal=", data={"day": "", "have": "Leeks"})
    assert "You have everything for My soup." in client.get("/meals").text and "On your list" in client.get("/meals?cal=").text
    mine.add_groceries([str(n) for n in range(199)])
    mine.save_meal("My soup", ["Leeks", "Salt"], 1)
    client.post("/meals/1/plan?cal=", data={"day": str(now + timedelta(1))})
    assert "room for 200" in client.get("/meals").text and list(mine.dinners()) == [now]
    for bad in (now - timedelta(1), now + timedelta(7)):
        client.post("/meals/1/plan?cal=", data={"day": str(bad)})
        assert "coming week" in client.get("/meals").text and list(mine.dinners()) == [now]
    assert client.post("/meals/1/plan?cal=", data={"day": "x"}).status_code == 400
    # Changing and removing.
    client.post("/meals?cal=1", data={"title": "TACOS", "items": ""})
    assert "already in" in client.get("/meals").text and len(ours.meals()) == 1
    client.post("/meals/1?cal=1", data={"title": "Tacos!", "items": "Tortillas"})
    assert [(m["title"], m["items"]) for m in ours.meals()] == [("Tacos!", ["Tortillas"])]
    client.post("/meals?cal=1", data={"title": "", "items": "x"})
    client.post("/meals?cal=1", data={"title": "Feast", "items": "\n".join(map(str, range(60)))})
    assert "room for 50" in client.get("/meals").text and len(ours.meals()) == 1
    assert sam.post("/widgets/meals/1/delete?cal=1").location == "/meals?cal=1" and not ours.meals()
    client.post("/meals/1?cal=1", data={"title": "Back", "items": ""})
    client.post("/meals/1/plan?cal=1", data={"day": str(now)})
    assert "there anymore" in client.get("/meals").text and not ours.meals() and now not in ours.dinners()
    for path in ("/meals?cal=1", "/meals/1?cal=1", "/meals/1/plan?cal=1", "/widgets/meals/1/delete?cal=1"):
        assert kim.post(path, data={"title": "x", "day": str(now)}).status_code == 404
    assert kim.get("/meals?cal=1").status_code == 404


def test_ideas_for_empty_nights(app):
    mine, now = app.store.lists, today()
    days = [now + timedelta(i) for i in range(7)]
    assert mine.ideas(now) == {}
    for title in ("Tacos", "Soup", "Pizza"):
        mine.save_meal(title, [])
    first = mine.ideas(now)
    assert list(first) == days[:3] and {i.title for i in first.values()} == {"Tacos", "Soup", "Pizza"}  # none of them twice
    assert mine.ideas(now) == first and not mine.dinners() and first[now].others
    # One that's planned isn't suggested, and neither is one from the last week, also once that dinner is deleted.
    mine.save_dinners({days[1]: "tacos"}, now)
    assert list(mine.ideas(now)) == [days[0], days[2]] and "Tacos" not in {i.title for i in mine.ideas(now).values()}
    later = now + timedelta(3)
    before = mine.ideas(later)
    assert all((day - days[1]).days > lists.REST for day, i in before.items() if i.title == "Tacos")
    mine.save_dinners({}, later)
    assert mine.ideas(later) == before and not mine.dinners() and {m["title"]: m["had"] for m in mine.meals()}["Tacos"] == str(days[1])
    assert "Tacos" in {i.title for i in mine.ideas(now + timedelta(9)).values()}
    # Another one, until they come around again, and none at all.
    seen = []
    for _ in range(4):
        seen.append(mine.ideas(later)[later].title)
        mine.turn_down(later, mine.ideas(later)[later].id)
    assert seen[:2] == seen[2:] and set(seen) == {"Soup", "Pizza"}
    mine.turn_down(later)
    assert later not in mine.ideas(later) and later + timedelta(1) in mine.ideas(later)


def test_what_can_i_make(app, client, household):
    sam, _, _, kim, *_ = household
    for typed, name in (("2 cans of black beans, drained", "Black beans"), ("1/2 cup milk", "Milk"), ("Salt", "Salt"), ("1 onion, chopped", "Onion"),
                        ("200g flour", "Flour"), ("Garlic (2 cloves)", "Garlic"), ("a pinch of salt", "Salt"), ("Avocado", "Avocado"), ("Apples", "Apples"),
                        ("Limes", "Limes"), ("Ground beef", "Ground beef"), ("Grapes", "Grapes"), ("1", "1"), ("7up", "7up"), ("A 14 oz can of corn", "Corn"), ("1" * 100 + "!", "1" * 100 + "!")):
        assert lists.plain(typed) == name, typed
    assert lists.same("3 tomatoes") == lists.same("Tomato") and lists.same("Onions") == lists.same("1 onion, chopped") and lists.same("Hummus") == "hummus"
    assert "Save some meals" in client.get("/meals/cook").text
    app.store.lists.save_meal("Secret stew", ["2 onions", "<b>Beef"])
    app.store.lists.save_meal("Soup", ["1 onion, chopped"])
    page = client.get("/meals/cook?cal=").text
    assert page.split("<footer>")[0].count('type="checkbox"') == 2 and "Secret stew" in page and "<b>Beef" not in page
    assert "Secret stew" not in sam.get("/meals/cook").text and kim.get("/meals/cook?cal=1").status_code == 404


def test_answering_a_suggested_dinner(app, client, household):
    sam, _, _, kim, *_ = household
    now, mine, ours = today(), app.store.lists, shared_lists(app)
    client.post("/widgets/pick", data=pick(("dinner", "beside")))
    sam.post("/widgets/pick", data=pick(("dinner", "beside")))
    mine.save_meal("Secret stew", ["Beef"])
    assert "Secret stew?" in client.get("/").text and "Secret stew?" in client.get("/widgets").text
    # With meals on the shared list, a screen at home suggests one of those. Nobody else ever sees the private one.
    ours.save_meal("Tacos", ["Beans"])
    ours.save_meal("<b>Soup", [])
    for c in (client, sam):
        assert "Secret stew" not in c.get("/").text and "How about" in c.get("/").text
        assert "Nothing planned" in c.get("/groceries").text and "?</span>" not in c.get("/groceries").text
    assert "Secret stew" not in sam.get("/widgets?dinners=1").text + sam.get("/widgets?dinners=").text
    # Its ingredients are one click away, with the day ready to plan it for.
    assert f"/meals?cal=&amp;day={now}#meal-1" in client.get("/widgets?dinners=").text
    later = now + timedelta(3)
    assert f'<option value="{later}" selected>' in client.get(f"/meals?cal=&day={later}").text
    ours.save_dinners({now: "tacos"}, now)
    assert "/meals?cal=1#meal-1" in sam.get("/").text
    ours.save_dinners({now: ""}, now)
    idea = ours.ideas(now)[now]
    assert "<b>Soup" not in client.get("/widgets?dinners=1").text
    client.post("/widgets/dinners?cal=1", data={"idea": f"other/{now}/{idea.id}", "back": "calendar"})
    other = ours.ideas(now)[now]
    assert other.title != idea.title and not ours.dinners()
    # What's typed for other days is saved with the answer.
    friday = str(now + timedelta(4))
    client.post("/widgets/dinners?cal=1", data={"day": friday, "before": "", "title": "Pizza", "idea": f"yes/{now}/{other.id}"})
    assert ours.dinners() == {now: other.title, now + timedelta(4): "Pizza"} and "planned for tonight" in client.get("/widgets").text
    assert "How about" not in client.get("/").text + sam.get("/").text
    sam.post("/widgets/dinners?cal=1", data={"idea": f"yes/{now}/{idea.id}"})  # from a page that was open since before
    assert "so that stays" in sam.get("/widgets").text and ours.dinners()[now] == other.title
    tomorrow = now + timedelta(1)
    sam.post("/widgets/dinners?cal=1", data={"idea": f"no/{tomorrow}/{idea.id}"})
    assert tomorrow not in ours.ideas(now)
    client.post("/widgets/dinners?cal=1", data={"idea": f"yes/{tomorrow}/99"})
    client.post("/widgets/dinners?cal=1", data={"idea": f"yes/{now + timedelta(7)}/{idea.id}"})
    assert len(ours.dinners()) == 2
    for bad in ("x", "yes/2026-99-99/1", f"maybe/{now}/1"):
        assert client.post("/widgets/dinners?cal=1", data={"idea": bad}).status_code == 400
    assert kim.post("/widgets/dinners?cal=1", data={"idea": f"yes/{tomorrow}/{idea.id}"}).status_code == 404
    # Off is for one person.
    ours.save_dinners({now: ""}, now)
    client.post("/widgets/dinners/ideas", data={"on": "0"})
    assert "How about" not in client.get("/").text + client.get("/widgets").text and "How about" in sam.get("/").text


def test_groceries(app, client, household):
    sam, _, _, kim, *_ = household
    now, ours = today(), shared_lists(app)
    assert lists.read_groceries("Milk, eggs,bread\r\n 1,5 l  juice,,\n") == ["Milk", "eggs", "bread", "1,5 l juice"]
    client.post("/groceries?cal=", data={"items": "Gift for Sam"})
    client.post("/groceries?cal=1", data={"items": "Milk, <b>Eggs"})
    page = sam.get("/groceries").text  # it opens the one with something on it
    assert "&lt;b&gt;Eggs" in page and "Shared with owner" in page and "Gift for Sam" not in page and "Eggs" not in kim.get("/groceries").text
    assert "Eggs" in client.get("/groceries").text and "Gift for Sam" in client.get("/groceries?cal=").text
    assert sam.post("/groceries/1?cal=1", data={"done": "1"}).location == "/groceries?cal=1"
    assert [(i["title"], bool(i["got"])) for i in ours.groceries(now)] == [("<b>Eggs", False), ("Milk", True)]
    # What's there isn't added twice, and what someone got can be needed again.
    sam.post("/groceries?cal=1", data={"items": "milk, <B>eggs, Tea, tea"})
    assert [(i["title"], i["got"]) for i in ours.groceries(now)] == [("Milk", ""), ("<b>Eggs", ""), ("Tea", "")]
    ours.get(1, now)
    assert len(ours.groceries(now + timedelta(1))) == 3 and len(ours.groceries(now + timedelta(2))) == 2
    assert len(ours._rows("SELECT * FROM groceries")) == 2  # not just hidden
    ours.get(2, now)
    client.post("/groceries/clear?cal=1")
    assert [i["title"] for i in ours.groceries(now)] == ["Tea"]
    client.post("/groceries?cal=1", data={"items": "\n".join(map(str, range(300)))})
    assert "room for 200" in client.get("/groceries").text and len(ours.groceries(now)) == 1
    # On a display, next to someone's own.
    client.post("/settings", data={"display": "live"})
    assert client.post("/widgets/show/groceries?cal=1").location == "/groceries?cal=1"
    device, key = app.test_client(), {"X-Screen-Key": app.accounts.all()[0]["screen_key"]}
    assert "item,1-3," in live(app).headers["X-Taps"]
    found = device.post("/display/check", data={"kind": "item", "id": "1-3", "done": 1}, headers=key).json["items"]
    assert [(i["name"], i["done"]) for i in found] == [("Gift for Sam", False), ("Tea", True)] and ours.groceries(now)[0]["got"]
    client.post("/shared/1/delete", data={"name": "Household"})
    assert "Gift for Sam" in client.get("/groceries").text and client.get("/groceries?cal=1").status_code == 404


def test_todos_saved_before_turns_are_kept(tmp_path, app, client):
    with app.store.db() as db:
        db.execute("DROP TABLE todos")
        db.execute("CREATE TABLE todos (id INTEGER PRIMARY KEY, title TEXT NOT NULL, every INTEGER NOT NULL DEFAULT 0, done TEXT NOT NULL DEFAULT '')")
        db.execute("INSERT INTO todos (title, every) VALUES ('Plants', 7)")
        db.execute("PRAGMA user_version = 0")  # not checked since the update, see store.RUN
    client.post("/widgets/todos/1", data={"done": "1"})
    row, = app.store.lists.todos(today())
    assert row["title"] == "Plants" and not row["open"] and row["who"] == ""


def test_quick_add_stays_private_next_to_shared_calendars(app, client, household):
    client.post("/quick", data={"text": "dentist tomorrow 3pm"})
    assert [r["title"] for r in app.store.own_rows()] == ["Dentist"] and not shared_rows(app)
    assert "Added Dentist" in client.get("/").text and "Dentist" not in household[0].get("/").text


def test_terms_privacy_and_credits_are_open_to_anyone(app, client):
    visitor = app.test_client()
    for path in ("/terms", "/privacy", "/credits"):
        assert f'href="{path}"' in visitor.get("/login").text and f'href="{path}"' in client.get("/").text
        page = visitor.get(path)
        assert page.status_code == 200 and "Sign out" not in page.text and "Only you see this" not in page.text
        assert "Sign out" in client.get(path).text
    invite = re.search(r'value="http://localhost(/join/[^"]+)"', client.post("/people/invite").text)[1]
    assert "you agree to the" in visitor.get(invite).text


def test_visitors_get_a_welcome_page_with_nothing_private(app, client):
    client.post("/events", data=event(title="Owner secret"))
    visitor = app.test_client()
    page = visitor.get("/")
    assert page.status_code == 200 and "Seize the page" in page.text and "Set-Cookie" not in page.headers
    assert "Owner secret" not in page.text and "Sign out" not in page.text and "mailto:" not in page.text
    assert "Owner secret" in client.get("/").text and "Seize the page" not in client.get("/").text
    client.post("/people/about", data={"name": "Kim", "contact": "help@example.com"})
    assert "mailto:help@example.com?subject=" in visitor.get("/").text


def test_the_sample_calendar_is_only_drawn_so_many_ways(app):
    visitor, now = app.test_client(), datetime.now(ZoneInfo("UTC")).date()
    welcome.sample_png.cache_clear()
    first = visitor.get(f"/sample/wide/light/ocean.png?day={now}")
    assert Image.open(io.BytesIO(first.data)).size == welcome.SHAPES["wide"][:2]
    for day in ("", "nope", now + timedelta(300), now - timedelta(2)):
        assert visitor.get(f"/sample/wide/light/ocean.png?day={day}").data == first.data
    assert welcome.sample_png.cache_info().currsize == 1
    assert visitor.get(f"/sample/wide/light/ocean.png?day={now + timedelta(1)}").data != first.data
    assert visitor.get("/sample/wide/light/ocean.png", headers={"If-None-Match": first.headers["ETag"]}).status_code == 304
    dark = Image.open(io.BytesIO(visitor.get(f"/sample/wide/dark/ocean.png?day={now}").data)).convert("RGB")
    assert dark.getpixel((2, 2)) == themes("full", "dark")["ocean"].paper and visitor.get("/sample/wide/auto/ocean.png").status_code == 404
    assert visitor.get("/sample/wide/light/own.png").status_code == visitor.get("/sample/huge/light/ocean.png").status_code == 404


def test_owner_sets_who_runs_the_site(app, client):
    visitor, sam = app.test_client(), join(app, client, "sam")[0]
    assert "ask the person who invited you" in visitor.get("/terms").text
    assert "Only you see this" in client.get("/terms").text and "Only you see this" not in sam.get("/terms").text
    client.post("/people/about", data={"name": "<b>Kim</b>", "contact": " help@example.com "})
    for path in ("/terms", "/privacy"):
        page = visitor.get(path).text
        assert "&lt;b&gt;Kim&lt;/b&gt;" in page and 'href="mailto:help@example.com"' in page
    assert "Only you see this" not in client.get("/terms").text
    for bad in ("not an email", 'a@b.com?bcc=x', 'a"@b.com'):
        client.post("/people/about", data={"name": "Kim", "contact": bad})
        assert app.accounts.about()["contact"] == "help@example.com"
    assert sam.post("/people/about", data={"name": "Sam"}).status_code == 404
    assert visitor.post("/people/about", data={"name": "X"}).location == "/login"
    client.post("/people/about", data={})
    assert app.accounts.about() == {"name": "", "contact": ""}


def test_credits_name_every_library(client):
    """A new line in requirements.txt needs one on the credits page too."""
    page = client.get("/credits").text.lower()
    names = [line.split("==")[0] for line in (Path(__file__).parents[1] / "requirements.txt").read_text().split()]
    assert names and all(name in page for name in names)


def test_shared_reminders_alert_whoever_turned_alerts_on(app, client, sent, household):
    sam, sam_store, _, kim, *_ = household
    sam_store.save_settings(timezone="Asia/Tokyo", alert_text="full")
    for i, c in enumerate((client, sam, kim)):
        c.post("/alerts", data=PHONE | {"endpoint": f"https://web.push.apple.com/{i}"})
    reminder = {"reminder": "doctor", "title": "Vet", "first_day": "2027-01-05", "times": ["20:00"], "repeat": "none",
                "until": "", "location": "", "alert": "60"}

    def alerted(*when):
        sent.clear()
        for phone in app.accounts.phones():
            app.accounts.checked(phone["id"], at(*when) - 60)
        alerts.send_due(app.accounts, at(*when))
        return sorted((url[-1], m["title"], m["body"]) for url, m in sent)

    client.post("/reminders", data=reminder)
    assert alerted(2027, 1, 5, 19) == [("0", "Reminder", "8 pm")]
    # Moving it to the shared calendar, from either page, keeps when it alerts.
    client.post("/events/1", data=event(title="Vet", first_day="2027-01-05", last_day="", start_time="20:00", end_time="", calendar="1"))
    assert shared_rows(app)[0]["alert"] == 60 and not app.store.own_rows()
    assert alerted(2027, 1, 5, 19) == [("0", "Reminder", "8 pm"), ("1", "Vet", "10 am")]  # each on their own clock
    # It stops for someone who leaves.
    sam.post("/shared/1/leave")
    assert [url for url, *_ in alerted(2027, 1, 5, 19)] == ["0"]


# Password resets by email

@pytest.fixture
def posted(app, monkeypatch, tmp_path):
    """An app that can send email, and the messages that would have gone to Postmark."""
    messages = []
    monkeypatch.setattr(mail, "post", lambda token, message: messages.append(message) or (200, {"ErrorCode": 0}))
    mailer = mail.Mailer("token", "noreply@example.com", "https://cal.example.com")
    site = create_app(tmp_path, mailer=mailer)
    site.store, site.mailer, site.messages = app.store, mailer, messages
    return site


def owner_of(site):
    c = site.test_client()
    c.post("/login", data={"password": "pw", "name": "owner"})
    return c


def add_email(site, c, address, password="pw"):
    c.post("/account/email", data={"email": address, "current": password})
    code = re.search(r"code is (\d{6})", site.messages[-1]["TextBody"])[1]
    return c.post("/account/email/code", data={"code": f" {code[:3]} {code[3:]} "})


def ask(site, address, **kw):
    page = site.test_client().post("/forgot", data={"email": address}, **kw)
    site.mailer.finish()
    return page


def links(message):
    return re.findall(r"https://cal\.example\.com(/join/\S+)", message["TextBody"])


def test_without_email_set_up_nothing_mentions_it(app, client):
    visitor = app.test_client()
    assert visitor.get("/forgot").status_code == 404 and "Forgot" not in visitor.get("/login").text
    assert "Email" not in client.get("/account").text
    assert client.post("/account/email", data={"email": "a@example.com", "current": "pw"}).status_code == 404
    assert 'name="email"' not in visitor.get(re.search(r'localhost(/join/[^"]+)"', client.post("/people/invite").text)[1]).text


def test_reset_by_email(posted):
    owner = owner_of(posted)
    add_email(posted, owner, "Kim@Example.com")
    assert "Kim@Example.com" in owner.get("/account").text
    assert "Forgot password?" in posted.test_client().get("/login").text
    before = len(posted.messages)
    # A made-up Host doesn't end up in the link.
    known = ask(posted, " kim@example.COM ", headers={"Host": "evil.example"})
    unknown = ask(posted, "nobody@example.com")
    assert known.text == unknown.text and known.status_code == unknown.status_code == 200
    message, = posted.messages[before:]
    assert message["TrackLinks"] == "None" and message["TrackOpens"] is False and "evil" not in str(message)
    path, = links(message)
    visitor = posted.test_client()
    assert "New password" in visitor.get(path).text
    assert visitor.post(path, data={"password": "brand new one", "again": "brand new one"}).location == "/"
    assert visitor.get("/").status_code == 200 and owner.get("/screen").location == "/login"
    assert posted.test_client().get(path).status_code == 404
    assert posted.accounts.sign_in("owner", "brand new one") and not posted.accounts.sign_in("owner", "pw")


def test_only_a_confirmed_address_gets_links(posted, monkeypatch):
    owner = owner_of(posted)
    owner.post("/account/email", data={"email": "typo@example.com", "current": "pw"})
    sent = len(posted.messages)
    ask(posted, "typo@example.com")
    assert len(posted.messages) == sent
    code = re.search(r"code is (\d{6})", posted.messages[-1]["TextBody"])[1]
    wrong = f"{(int(code) + 1) % 10 ** 6:06}"
    for _ in range(5):
        owner.post("/account/email/code", data={"code": wrong})
    owner.post("/account/email/code", data={"code": code})  # too late
    assert posted.accounts.email(1) == {"email": "", "pending": ""}
    assert "no longer works" in owner.get("/account").text
    for bad in ({"email": "a@example.com", "current": "no"}, {"email": "nope", "current": "pw"}):
        owner.post("/account/email", data=bad)
    assert len(posted.messages) == sent
    # An old address keeps working until the new one is confirmed, and never after.
    add_email(posted, owner, "old@example.com")
    ask(posted, "old@example.com")
    path, = links(posted.messages[-1])
    owner.post("/account/email", data={"email": "new@example.com", "current": "pw"})
    assert posted.accounts.with_email("old@example.com") and not posted.accounts.with_email("new@example.com")
    later = store_module.clock.time() + 3700
    monkeypatch.setattr("carpeinkem.accounts.clock.time", lambda: later)
    posted.accounts.drop_stale_emails()
    with posted.accounts.db() as db:
        assert [tuple(r)[:3] for r in db.execute("SELECT * FROM emails")] == [(1, "old@example.com", "")]
    monkeypatch.undo()
    owner.post("/account/email/remove")
    assert posted.test_client().get(path).status_code == 404 and not posted.accounts.with_email("old@example.com")


def test_emailed_links_expire_and_are_limited(posted, monkeypatch):
    owner = owner_of(posted)
    add_email(posted, owner, "kim@example.com")
    from_owner = posted.accounts.make_link(1)
    ask(posted, "kim@example.com")
    path, = links(posted.messages[-1])
    assert posted.accounts.look_up(from_owner)  # asking for an email doesn't cancel that one
    now = store_module.clock.time()
    monkeypatch.setattr("carpeinkem.accounts.clock.time", lambda: now + 3700)
    assert posted.test_client().get(path).status_code == 404
    monkeypatch.setattr("carpeinkem.accounts.clock.time", lambda: now)
    sent = len(posted.messages)
    for i in range(8):  # from all over, for one person
        assert ask(posted, "kim@example.com", environ_overrides={"REMOTE_ADDR": f"203.0.113.{i}"}).status_code == 200
    assert len(posted.messages) == sent + 3  # with the code and the first link, five in a day
    for _ in range(4):
        ask(posted, "x@example.com")
    assert ask(posted, "x@example.com").status_code == 429
    assert owner_of(posted).get("/").status_code == 200  # signing in still works from there


def test_a_family_can_share_an_address_and_joining_can_add_one(posted, tmp_path):
    owner = owner_of(posted)
    add_email(posted, owner, "home@example.com")
    path = re.search(r'localhost(/join/[^"]+)"', owner.post("/people/invite").text)[1]
    c, form = posted.test_client(), {"name": "sam", "password": "long enough", "again": "long enough"}
    assert "look like an email" in c.post(path, data=form | {"email": "nope"}).text
    assert c.post(path, data=form | {"email": "home@example.com"}).location == "/account"
    code = re.search(r"code is (\d{6})", posted.messages[-1]["TextBody"])[1]
    assert "Code sent to home@example.com" in c.get("/account").text
    c.post("/account/email/code", data={"code": code})
    ask(posted, "home@example.com")
    text = posted.messages[-1]["TextBody"]
    assert len(links(posted.messages[-1])) == 2 and "For owner:" in text and "For sam:" in text
    c.post("/account/delete", data={"current": "long enough"})
    with posted.accounts.db() as db:
        assert db.execute("SELECT COUNT(*) FROM emails").fetchone()[0] == 1


def test_when_postmark_refuses(posted, monkeypatch, capsys):
    owner = owner_of(posted)
    monkeypatch.setattr(mail, "post", lambda *_: (422, {"ErrorCode": 406, "Message": "kim@example.com is inactive"}))
    owner.post("/account/email", data={"email": "kim@example.com", "current": "pw"})
    page = owner.get("/account").text
    assert "couldn&#39;t be sent" in page and "Code sent" not in page
    assert "406" in (out := capsys.readouterr().out) and "kim@" not in out

    def broken(*_):
        raise OSError("kim@example.com")

    monkeypatch.setattr(mail, "post", broken)
    owner.post("/account/email", data={"email": "kim@example.com", "current": "pw"})
    assert "OSError" in (out := capsys.readouterr().out) and "kim@" not in out


def test_email_settings(monkeypatch):
    for name in ("POSTMARK_TOKEN", "MAIL_FROM", "URL"):
        monkeypatch.delenv(f"CARPEINKEM_{name}", raising=False)
    assert mail.from_env() is None
    monkeypatch.setenv("CARPEINKEM_POSTMARK_TOKEN", "t")
    for sender, url in (("", "https://a.example"), ("a@example.com", ""), ("a@example.com", "https://a.example/x")):
        monkeypatch.setenv("CARPEINKEM_MAIL_FROM", sender)
        monkeypatch.setenv("CARPEINKEM_URL", url)
        with pytest.raises(ValueError):
            mail.from_env()
    monkeypatch.setenv("CARPEINKEM_URL", "https://a.example/")
    assert mail.from_env().site == "https://a.example"


def everything(folder):
    """All the bytes saved in the data folder."""
    return b"".join(p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file())


def test_nothing_saved_can_be_read_without_the_key(app, client, tmp_path, household):
    app.store.save_event({"title": "Morning pills", "location": "Kitchen", "first_day": "2026-12-05", "last_day": "2026-12-05", "repeat": "none"})
    app.store.add_link("Google", "https://example.com/private-abc")
    saved = everything(tmp_path)
    account = app.accounts.all()[0]
    assert len(vault.databases(tmp_path, encrypted=True)) >= 3 and not vault.databases(tmp_path, encrypted=False)
    for private in ("Morning pills", "Kitchen", "private-abc", account["screen_key"], account["name"], "2026-12-05", "CREATE TABLE"):
        assert private.encode() not in saved
    key = vault.key_file(tmp_path)
    assert tmp_path not in key.parents and key.stat().st_mode & 0o777 == 0o600
    assert key.read_text().strip().encode() not in saved


def test_older_data_is_encrypted_and_can_go_back(app, client, tmp_path, household, monkeypatch, capsys):
    monkeypatch.setenv("CARPEINKEM_DATA", str(tmp_path))
    app.store.save_event({"title": "Dentist", "location": "", "first_day": "2026-12-05", "last_day": "2026-12-05", "repeat": "none"})
    with app.accounts.db() as db:
        db.execute("INSERT INTO emails (account, email) VALUES (1, 'kim@example.com')")
    accounts, rows = app.accounts.all(), app.store.own_rows()

    monkeypatch.setattr("sys.argv", ["vault", "decrypt"])
    assert vault.main() == 0 and not vault.databases(tmp_path, encrypted=True)
    assert b"Dentist" in everything(tmp_path) and b"kim@example.com" in everything(tmp_path)
    with sqlite3.connect(tmp_path / "users" / "1" / "carpeinkem.db") as db:  # what an older version would open
        assert db.execute("SELECT title FROM events").fetchall() == [("Dentist",)]

    again = create_app(tmp_path)
    assert b"Dentist" not in everything(tmp_path) and not vault.databases(tmp_path, encrypted=False)
    assert again.accounts.all() == accounts and again.accounts.store(accounts[0]).own_rows() == rows
    assert b"kim@example.com" not in everything(tmp_path)
    with again.accounts.db() as db:
        assert db.execute("SELECT email FROM emails").fetchone()[0] == "kim@example.com"
    assert again.accounts.shared.of(1) == app.accounts.shared.of(1)
    assert not list(tmp_path.rglob("*.new"))
    assert client.get("/?month=2026-12").status_code == 200  # still signed in


def test_failed_encryption_changes_nothing(app, tmp_path, monkeypatch):
    app.store.save_event({"title": "Dentist", "location": "", "first_day": "2026-12-05", "last_day": "2026-12-05", "repeat": "none"})
    vault.decrypt(tmp_path, app.accounts.key)
    before, real = everything(tmp_path), vault._contents
    seen = []

    def lost_a_row(conn):  # in the last file, after the others went well
        seen.append(real(conn))
        return {} if len(seen) == 2 * len(vault.databases(tmp_path, encrypted=False)) else seen[-1]

    monkeypatch.setattr(vault, "_contents", lost_a_row)
    with pytest.raises(ValueError, match="nothing was changed"):
        create_app(tmp_path)
    assert everything(tmp_path) == before
    monkeypatch.undo()
    assert create_app(tmp_path).accounts.store({"id": 1}).own_rows()[0]["title"] == "Dentist"


def test_a_missing_or_wrong_key_changes_nothing(app, tmp_path):
    key, before = vault.key_file(tmp_path), everything(tmp_path)
    good = key.read_text()
    key.unlink()
    with pytest.raises(ValueError, match="their key isn't at"):
        create_app(tmp_path, "pw")
    assert not key.exists()  # a new one would hide that the old one is missing
    for bad, problem in (("cd" * 32, "isn't the one"), ("nonsense", "doesn't hold a key"), ("", "doesn't hold a key")):
        key.write_text(bad)
        with pytest.raises(ValueError, match=problem):
            create_app(tmp_path, "pw")
    assert everything(tmp_path) == before
    key.write_text(good)
    assert create_app(tmp_path).accounts.all()


def test_a_copy_opens_with_the_same_key(app, client, tmp_path, tmp_path_factory, monkeypatch, household):
    monkeypatch.setenv("CARPEINKEM_DATA", str(tmp_path))
    app.store.save_event({"title": "Dentist", "location": "", "first_day": "2026-12-05", "last_day": "2026-12-05", "repeat": "none"})
    to = tmp_path_factory.mktemp("backup") / "copy"
    monkeypatch.setattr("sys.argv", ["vault", "copy", str(to)])
    assert vault.main() == 0 and b"Dentist" not in everything(to)
    assert vault.main() == 1  # never over an earlier copy
    monkeypatch.setenv("CARPEINKEM_KEY_FILE", str(vault.key_file(tmp_path)))
    restored = create_app(to).accounts
    assert restored.all() == app.accounts.all() and restored.store({"id": 1}).own_rows()[0]["title"] == "Dentist"


def test_a_browser_without_a_known_time_zone_is_only_asked_once(app, client):
    app.store.save_settings(timezone="")
    assert 'id="zone"' in client.get("/").text
    page = client.post("/settings", data={"timezone": "Etc/Unknown", "back": "index"}, follow_redirects=True).text
    assert "in UTC for now" in page and 'id="zone"' not in page  # or the page would send it again forever
    app.store.save_settings(timezone="America/New_York")
    client.post("/settings", data={"timezone": "Etc/Unknown", "back": "index"})  # from a page that was still open
    assert app.store.settings()["timezone"] == "America/New_York"


def test_too_many_photos_at_once_says_so(client):
    big = (io.BytesIO(b"x" * (lists.PHOTO_BYTES + 1)), "big.jpg")
    answer = client.post("/widgets/photos", data={"photo": big}, content_type="multipart/form-data")
    assert answer.status_code == 302 and "too much at once" in client.get("/widgets").text


def test_a_slow_download_never_lands_in_another_link(app, monkeypatch):
    first = app.store.add_link("First", "https://first.example/a.ics")

    def slow(url):
        app.store.delete_link(first)
        assert app.store.add_link("Second", "https://second.example/b.ics") == first  # the number is used again
        return ICS

    monkeypatch.setattr(store_module, "download", slow)
    app.store.refresh()
    second, = app.store.links()
    assert second["name"] == "Second" and not second["events"] and not second["tried"]


def test_a_place_removed_during_a_download_stays_removed(app, monkeypatch):
    app.store.save_settings(weather_place={"name": "Here", "lat": 40.7, "lon": -74.0})

    def slow(place):
        app.store.save_settings(weather_place=None, forecast=None)
        return {today().isoformat(): [0, 20.0, 10.0, 0.0]}

    monkeypatch.setattr(weather, "fetch", slow)
    app.store.refresh_weather()
    assert not app.store.settings()["forecast"]


@pytest.mark.parametrize("country, day, motif, greeting", [
    ("US", date(2026, 12, 25), "tree", "Merry Christmas!"), ("US", date(2026, 12, 18), "tree", ""), ("US", date(2026, 12, 17), None, None),
    ("US", date(2026, 12, 26), None, None), ("GB", date(2026, 12, 25), "tree", "Merry Christmas!"),
    ("US", date(2027, 1, 1), "burst", "Happy New Year!"), ("US", date(2026, 10, 31), "pumpkin", "Happy Halloween!"),
    ("GB", date(2026, 10, 31), None, None), ("US", date(2026, 7, 4), "burst", "Happy Independence Day!"),
    ("", date(2026, 12, 25), None, None),  # someone who doesn't want holidays
    # Days to remember someone or something stay plain.
    ("US", date(2026, 5, 25), None, None), ("US", date(2026, 11, 11), None, None), ("GB", date(2027, 3, 26), None, None),
])
def test_which_holidays_dress_up_the_calendar(country, day, motif, greeting):
    dress = looks.for_day(day, country, [])
    assert (dress and dress.greeting, bool(dress) and motif in dress.motifs) == (greeting, bool(motif))


def test_big_days_dress_up_the_calendar(app):
    store, day = app.store, date(2027, 2, 28)
    store.save_settings(birthday="02-29")  # the 28th, in a year without the 29th
    assert store.dress(day) == looks.Dress(("cake", "balloon"), "Happy birthday!", ("balloons",)) and not store.dress(day + timedelta(1))
    store.add_big_days([("birthday", "Robin", 0, 2, 28, 1990), ("birthday", "Sam", 0, 2, 28, 0), ("wedding", "Kim & Jo", 2027, 2, 28, 0),
                        ("yearly", "Tax day", 0, 2, 27, 0)])
    assert store.dress(day).greeting == "Happy birthday, Robin and Sam! Happy wedding day, Kim & Jo!"
    assert not store.dress(day - timedelta(1))
    store.save_settings(dress_up=False)
    assert not store.dress(day)


@pytest.mark.parametrize("palette", PALETTES)
def test_the_garland_fits_every_screen(palette):
    for w, h in ((800, 480), (480, 800), (300, 400)):
        for dress in (looks.Dress(tuple(looks.DRAW)), looks.Dress(("cake",), "Happy birthday, " + "Bartholomew " * 9 + "!")):
            screen = {"width": w, "height": h, "palette": palette}
            plain, image = (make_image({"screen": screen, "dress": d}, Path("."), date(2026, 3, 3), []).convert("RGB") for d in (None, dress))
            assert image.size == (w, h) and image.tobytes() != plain.tobytes()
            if PALETTES[palette].exact:
                assert {c for _, c in image.getcolors(w * h)} <= set(PALETTES[palette].colors)


def test_everything_that_can_hang_is_drawn():
    used = {m for _, hung, *_ in looks.OCCASIONS for m in hung} | {m for hung, *_ in looks.BIG_DAYS.values() for m in hung}
    assert used == set(looks.DRAW)


@pytest.mark.parametrize("country, day, big_days, falls", [
    ("US", date(2027, 1, 1), [], ("fireworks",)), ("US", date(2027, 2, 14), [], ("hearts",)), ("US", date(2026, 12, 25), [], ("snow",)),
    ("US", date(2027, 3, 17), [], ("shamrocks",)), ("US", date(2027, 2, 6), [], ("lanterns",)), ("US", date(2027, 3, 9), [], ("stars",)),
    ("US", date(2027, 5, 16), [], ("stars",)), ("US", date(2026, 3, 20), [], ("stars",)), ("US", date(2026, 5, 27), [], ("stars",)),
    ("US", date(2026, 12, 20), [], ()),  # the garland is up, and the day itself isn't here yet
    ("US", date(2026, 12, 25), [("birthday", "Robin"), ("birthday", "Sam")], ("balloons", "snow")), ("", date(2027, 3, 3), [("wedding", "")], ("flowers",)),
])
def test_what_falls_on_a_special_day(country, day, big_days, falls):
    assert looks.for_day(day, country, big_days).showers == falls


def test_every_special_day_has_a_shower_with_all_its_pictures(app):
    used = {shower for _, _, shower, *_ in looks.OCCASIONS} | {shower for _, shower, _ in looks.BIG_DAYS.values()}
    assert used <= set(showers.SHOWERS)
    anyone = app.test_client()  # a display isn't signed in
    for picture in showers.PICTURES:
        answer = anyone.get(f"/shower/{picture}.png")
        assert answer.status_code == 200 and Image.open(io.BytesIO(answer.data)).getbbox()
    assert anyone.get("/shower/balloon-beige.png").status_code == 404


def test_a_special_day_changes_the_shower(app, client):
    now = today()
    app.store.save_settings(holidays="", live_widgets={"side": "right", "on": [["todos", "beside"]]})
    app.store.lists.add_todo("Milk", 0)

    def falls(page="/"):
        text = client.get(page).text
        found = json.loads(html.unescape(re.search(r'id="won"[^>]*data-showers="([^"]*)"', text)[1]))
        return [s["move"] for s in found], "localStorage.getItem('shower')" in text

    assert falls() == ([], False)
    app.store.add_big_days([("birthday", "Robin", 0, now.month, now.day, 0)])
    assert falls() == (["rise"], True) and falls("/widgets") == (["rise"], False)
    key = {"X-Screen-Key": next(a["screen_key"] for a in app.accounts.all())}
    assert client.get("/display/lists", headers=key).json["showers"][0]["move"] == "rise"
    client.post("/widgets/todos/1", data={"done": "1"})
    assert client.get("/display/lists", headers=key).json["showers"][0]["pictures"][0].startswith("/shower/balloon-red.png?v=")
    client.post("/settings", data={"confetti": "0"})
    assert falls() == (["rise"], False)  # nothing starts by itself
    client.post("/settings", data={"confetti": "1", "dress_up": "0"})
    assert falls() == ([], False)


def test_people_pick_what_falls_and_how_much(app, client):
    now, key = today(), {"X-Screen-Key": next(a["screen_key"] for a in app.accounts.all())}
    app.store.save_settings(holidays="", live_widgets={"side": "right", "on": [["todos", "beside"]]})

    def cheer():
        """What falls, what's in a small burst, and how much: on the page, which has to match a display."""
        text = client.get("/").text
        assert "localStorage.getItem('shower')" not in text or app.store.dress(now)  # a pick alone doesn't start anything
        big, small, share = (json.loads(html.unescape(re.search(rf'id="won"[^>]*data-{what}="([^"]*)"', text)[1])) for what in ("showers", "small", "share"))
        shown = client.get("/display/lists", headers=key).json
        assert not shown["bursts"] or (shown["showers"], shown["small"], shown["share"]) == (big, small, share)
        return [[s["pictures"][0].split("/")[-1].split("-")[0] if s["pictures"] else s["move"] for s in part] for part in (big, small)], share

    assert cheer() == ([[], []], 1)  # confetti
    client.post("/settings", data={"shower": "cats", "shower_amount": "little"})
    assert cheer() == ([["cat"], ["cat"]], .35)
    app.store.add_big_days([("birthday", "Robin", 0, now.month, now.day, 0)])
    assert cheer() == ([["balloon"], ["cat"]], .35)  # the day's own, and a small burst stays as it was
    client.post("/settings", data={"dress_up": "0"})
    assert cheer() == ([["cat"], ["cat"]], .35)
    client.post("/settings", data={"shower": "anvils", "shower_amount": "off"})
    s = app.store.settings()
    assert not s["confetti"] and (s["shower"], s["shower_amount"]) == ("cats", "little") and "showers" not in client.get("/display/lists", headers=key).json
    client.post("/settings", data={"shower": "fireworks", "shower_amount": "full"})
    assert app.store.settings()["confetti"] and cheer() == ([["burst"], ["burst"]], 1)
    page = client.get("/look").text
    assert page.count('name="shower"') == len(showers.NAMES) and re.search(r'value="fireworks"[^>]*checked', page)


def test_dressing_up_can_be_turned_off_and_moves_what_can_be_tapped(app, client):
    now = today()
    app.store.save_settings(holidays="", display="live", live_widgets={"side": "right", "on": [["todos", "beside"]]})
    app.store.lists.add_todo("Milk", 0)

    def spots():
        return [tuple(map(int, t.split(",")[2:6])) for t in live(app).headers["X-Taps"].split(";")]

    plain = spots()
    assert 'class="garland"' not in client.get("/").text
    app.store.add_big_days([("birthday", "Robin <b>", 0, now.month, now.day, 0)])
    page = client.get("/").text
    assert 'class="garland"' in page and "Happy birthday, Robin &lt;b&gt;!" in page
    assert spots()[1][1] > plain[1][1] and all(y + h <= 800 for _, y, _, h in spots())
    assert client.post("/settings", data={"dress_up": "0", "back": "look"}).location == "/look"
    assert 'class="garland"' not in client.get("/").text and spots() == plain and app.store.settings()["confetti"]


def test_finishing_things_is_celebrated_once(app, client):
    mine, now = app.store.lists, today()
    app.store.save_settings(live_widgets={"side": "right", "on": [["todos", "beside"]]})
    mine.add_todo("Milk", 0)
    mine.add_todo("Bread", 0)
    mine.add_habit("Read")

    def won(page="/"):
        return re.search(r'id="won"[^>]*data-words="([^"]*)"', client.get(page).text)[1]

    def tick(number, done=1):
        client.post(f"/widgets/todos/{number}", data={"done": done})

    tick(1)
    assert won() == "" and live(app).headers["X-Won"] == ""
    tick(2)
    assert live(app).headers["X-Won"] == "todos"
    assert won("/widgets") == "Everything&#39;s done. Nice work!" and won("/widgets") == ""
    tick(2, 0)
    assert won() == ""
    # A streak counts when it gets to a week, also when a missed day is filled in.
    for i in (1, 2, 4, 5, 6, 7):
        mine.mark(1, now - timedelta(i), True)
    client.post("/widgets/habits/1?done=1", data={"day": now.isoformat()})
    assert won() == ""
    client.post("/widgets/habits/1?done=1", data={"day": (now - timedelta(3)).isoformat()})
    assert won() == "Read: 8 days in a row! New badge: Going strong" and list(lists.Together(mine, [], None).wins(now)) == ["habit1-7"]
    assert live(app).headers["X-Won"] == ""  # that habit isn't on the display, so its address doesn't tell
    client.post("/settings", data={"confetti": "0"})
    tick(2)
    assert won() == "" and live(app).headers["X-Won"] == ""


def test_each_habit_gets_a_small_burst_and_every_week_a_big_one(app, client):
    mine, now = app.store.lists, today()
    app.store.save_settings(badges=False)  # those add words of their own, see test_badges.py
    mine.add_habit("Read")

    def mark(days_ago, done=1, page="/"):
        """The big celebration's words, and the box with a small one."""
        client.post(f"/widgets/habits/1?done={done}", data={"day": str(now - timedelta(days_ago))})
        text = client.get(page).text
        assert 'data-words="" data-burst=""' in client.get(page).text  # only once
        return re.search(r'id="won"[^>]*data-words="([^"]*)" data-burst="([^"]*)"', text).groups()

    assert mark(0) == ("", f"1/{now}") and mark(0, page="/widgets") == ("", f"1/{now}") and f'data-box="1/{now}"' in client.get("/widgets").text
    assert mark(0, 0) == ("", "")
    for weeks in (1, 2, 3):
        for i in range(1, weeks * 7):
            mine.mark(1, now - timedelta(i), True)
        assert mark(0) == (f"Read: {weeks * 7} days in a row!", "")
        mark(0, 0)
    client.post("/settings", data={"confetti": "0"})
    assert mark(0) == ("", "")


def test_each_todo_gets_a_small_burst_and_the_last_one_the_big_one(app, client, household):
    app.store.save_settings(widgets={"on": [["todos", "beside"]], "side": "right"})
    client.post("/widgets/todos", data={"calendar": "1", "title": "Bins", "every": "0"})
    for title in ("Milk", "Bread"):
        app.store.lists.add_todo(title, 0)

    def tick(address, done=1, page="/"):
        client.post(f"/widgets/todos/{address}", data={"done": done})
        text = client.get(page).text
        words, burst = re.search(r'id="won"[^>]*data-words="([^"]*)" data-burst="([^"]*)"', text).groups()
        assert not burst or f'data-box="{burst}"' in text
        return bool(words), burst

    assert tick("1?cal=1") == (False, "todo/1-1") and tick("1", page="/widgets") == (False, "todo/1")
    assert tick("1", 0) == (False, "")
    assert tick("1") == (False, "todo/1") and tick("2") == (True, "")
    client.post("/settings", data={"confetti": "0"})
    tick("2", 0)
    tick("1", 0)
    assert tick("1") == (False, "")


def test_shared_todos_count_for_the_confetti(app, client, household):
    sam, sam_store, *_ = household
    sam_store.save_settings(live_widgets={"side": "right", "on": [["todos", "beside"]]})
    app.store.lists.add_todo("Milk", 0)
    client.post("/widgets/todos", data={"calendar": "1", "title": "Bins", "every": "0"})
    key = next(a["screen_key"] for a in app.accounts.all() if a["name"] == "sam")

    def words(who):
        return re.search(r'id="won"[^>]*data-words="([^"]*)"', who.get("/").text)[1]

    client.post("/widgets/todos/1?cal=1", data={"done": "1"})
    assert words(client) == ""  # there's still milk to get
    assert live(app, key=key).headers["X-Won"] == "todos"  # but Sam has nothing left
    client.post("/widgets/todos/1", data={"done": "1"})
    assert words(client) and not words(sam)


# Year in review


def test_year_in_review_counts():
    from carpeinkem.year import review

    def at(month, day, title="Yoga", days=0, **kw):
        start = datetime(2026, month, day, 9)
        return Event(title, start, start + timedelta(days, 3600), **kw)

    holiday = Event("New Year's Day", datetime(2026, 1, 1), datetime(2026, 1, 2), True)
    events = [at(3, 2), at(3, 9), at(3, 16), at(3, 16), at(3, 16, "Lunch"), at(6, 1, "Trip", 2), at(12, 31, "Not yet"),
              at(5, 5, "Pills", quiet=True), holiday, Event("Ski", datetime(2025, 12, 30), datetime(2026, 1, 3), True)]
    big = [Event("Sam turns 30", datetime(2026, 7, 4), datetime(2026, 7, 5), True)]
    habit = {date(2025, 12, 31), date(2026, 1, 1), date(2026, 3, 1), date(2026, 3, 2), date(2026, 3, 3), date(2026, 8, 1)}
    r = review(2026, date(2026, 12, 30), events, big, [holiday], [("Read", habit), ("Run", set())])
    assert r["events"] == 5  # once for a copy, and none for the holiday, the daily reminder, or what starts in another year
    assert (r["month"], r["day"], r["weekday"], r["often"]) == ((3, 4), (date(2026, 3, 16), 2), (0, 5), ("Yoga", 3))
    assert r["habits"] == [{"name": "Read", "days": 5, "run": 3}]
    assert r["seized"] == 12  # January 1 and 2, March 1, 2, 3, 9 and 16, June 1 to 3, July 4 and August 1
    assert not r["over"] and r["months"][11]["days"][30]["ahead"] and r["months"][2]["days"][1]["says"] == "March 2: 1 event, 1 habit"
    assert review(2026, date(2027, 2, 1), events, [], [], [])["over"]


def test_year_in_review_page(app, client):
    now = today()
    page = f"/year/{now.year}"
    assert "A blank page" in client.get(page).text and "Add a habit" in client.get(page).text
    client.post("/events", data=event(title="<b>Party</b>"))
    client.post("/widgets/habits", data={"name": "Read"})
    client.post("/widgets/habits/1?done=1", data={"day": str(now)})
    client.post("/big-days", data={"kind": "birthday", "name": "Robin", "month": now.month, "day": now.day, "year": now.year - 30})
    text = client.get(page).text
    assert "<b>1</b> day" in text and "&lt;b&gt;Party" not in text and "Robin turns 30" in text and "<b>Read</b> <span>1 day</span>" in text
    assert "Linked calendars only" not in text
    app.store.add_link("Work", "https://example.com/a.ics")
    assert "Linked calendars only go back to" in client.get(f"/year/{now.year - 2}").text
    assert client.get("/year").status_code == 200
    assert client.get(f"/year/{now.year + 1}").status_code == client.get("/year/1").status_code == 404
    assert app.test_client().get(page).location == "/login"


def test_one_month_in_review_counts():
    from carpeinkem.year import review

    def at(month, day, days=0):
        return Event("Yoga", datetime(2026, month, day, 9), datetime(2026, month, day, 10) + timedelta(days))

    read = {date(2026, 3, 1), date(2026, 3, 2), date(2026, 4, 1)}
    photo = [{"day": date(2026, 2, 9)}, {"day": date(2026, 3, 9)}]
    r = review(2026, date(2026, 5, 5), [at(2, 27, 2), at(3, 5), at(4, 1)], [], [], [("Read", read)], photos=photo, month=3)
    assert r["events"] == 1 and r["seized"] == 4  # March 1, 2, 5 and 9. The event from February still fills March 1.
    assert [m["name"] for m in r["months"]] == ["March"] and r["habits"] == [{"name": "Read", "days": 2, "run": 2}]
    assert r["photos"] == photo[1:] and r["over"] and not review(2026, date(2026, 3, 30), [], [], [], [], month=3)["over"]


def test_month_in_review_page(app, client):
    now = today()
    before = now.replace(day=1) - timedelta(1)
    page, link = f"/month/{before:%Y-%m}", f'href="/month/{before:%Y-%m}"'
    calendar_page = f"/?month={before:%Y-%m}"
    assert "A blank page" in client.get(page).text and link not in client.get(calendar_page).text  # nothing to look back on yet
    client.post("/events", data=event(title="<b>Party</b>", first_day=before, last_day=before))
    app.store.journal.save(before, "Kept to myself", "")
    app.store.small_wins.add(before, "Zanzibar")
    client.post("/moods", data={"day": str(before), "color": "blue"})
    text = client.get(page).text
    assert "<b>1</b> day" in text and "You wrote 1 line." in text and "Kept to myself" not in text
    assert "1 small win" in text and "Zanzibar" not in text and "Sad <span>1 day</span>" in text
    client.post(f"/journal/{before}/star", data={"on": "1"})
    assert "Kept to myself" in client.get(page).text
    assert link in client.get(calendar_page).text and link in client.get(f"/year/{before.year}").text
    for month in now, now + timedelta(40):  # one with nothing in it yet, and one that's still to come
        assert 'href="/month/' not in client.get(f"/?month={month:%Y-%m}").text
    assert 'href="/year' not in client.get("/").text
    assert client.get("/month").status_code == 200 and 'href="/year"' in client.get("/more").text
    for month in f"{now + timedelta(40):%Y-%m}", "1969-12", "2026-13", "soon":
        assert client.get(f"/month/{month}").status_code == 404
    assert app.test_client().get(page).location == "/login"


def test_journal(app, client):
    now, before = today(), today() - timedelta(1)
    assert "Nothing written" not in client.get("/journal").text
    client.post(f"/journal/{now}", data={"line": " Saw a <b>fox</b>\n by the  gate ", "seen": ""})
    text = client.get("/journal").text
    assert text.count("Saw a &lt;b&gt;fox&lt;/b&gt; by the gate") == 3 and "Save changes" in text  # the box, what was seen, and the list
    # Another device had the page open from before that. Neither line is lost.
    late = client.post(f"/journal/{now}", data={"line": "Rainy", "seen": ""}).text
    assert "already another line" in late and ">Rainy</textarea>" in late and app.store.journal.line(now).startswith("Saw a")
    client.post(f"/journal/{now}", data={"line": "Rainy", "seen": app.store.journal.line(now)})
    assert app.store.journal.line(now) == "Rainy"
    client.post(f"/journal/{now}", data={"line": "  ", "seen": "Rainy"})
    assert app.store.journal.line(now) == "Rainy"
    client.post(f"/journal/{before}", data={"line": "x" * 999, "seen": ""})
    assert len(app.store.journal.line(before)) == 280
    client.post(f"/journal/{before}/remove")
    assert app.store.journal.line(before) == ""
    for day in now + timedelta(1), "1969-12-31", "nope":
        assert client.post(f"/journal/{day}", data={"line": "x"}).status_code == client.get(f"/journal?day={day}").status_code == 404
    assert app.test_client().get("/journal").location == "/login"


def test_journal_brings_back_earlier_years(app, client):
    now = today()
    then = date(now.year - 4, now.month, now.day)  # the same day exists, on a February 29 too
    app.store.journal.save(then, "Moved in", "")
    text = client.get("/journal").text
    assert "This day in earlier years" in text and "Moved in" in text and f"?day={then.year}-12-31" in text
    assert "earlier years" not in client.get(f"/journal?day={then}").text


def test_year_in_review_shows_only_starred_lines(app, client):
    day = today()
    app.store.journal.save(day, "Kept to myself", "")
    text = client.get(f"/year/{day.year}").text
    assert "Kept to myself" not in text and "You wrote 1 line." in text and "<b>1</b> day" in text and ": 1 line" in text
    client.post(f"/journal/{day}/star", data={"on": "1"})
    assert "Kept to myself" in client.get(f"/year/{day.year}").text
    app.store.journal.save(day, "Changed", "Kept to myself")  # keeps its star
    assert "Changed" in client.get(f"/year/{day.year}").text
    client.post(f"/journal/{day}/star", data={"on": "0"})
    assert "Changed" not in client.get(f"/year/{day.year}").text


def test_journal_shows_nowhere_else(app, client, household):
    """The privacy page promises it."""
    kim, day = household[3], today()
    app.store.save_settings(widgets={"on": [["past", "beside"]], "side": "right"}, confetti=False)
    picture = client.get("/screen.png").data
    client.post(f"/journal/{day}", data={"line": "Zanzibar", "seen": ""})
    client.post(f"/journal/{day}/star", data={"on": "1"})
    own = ["/", "/journal", f"/year/{day.year}"]
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/", "/journal", "/year", "/month", "/book"}  # /year is last year's in January
    assert "/print" in others and "/family" in others
    assert [b"Zanzibar" in client.get(path).data for path in own] == [True, True, True]
    assert not [path for path in others if b"Zanzibar" in client.get(path).data]
    assert not [path for path in own if b"Zanzibar" in kim.get(path).data]
    assert client.get("/screen.png").data == picture
    client.post("/journal/row", data={"on": "0"})
    assert b"Zanzibar" not in client.get("/").data


def test_every_theme_has_its_own_calendar_colors():
    for shade, ready in FULL.items():
        for theme in ready.values():
            shown = [fitted("full", theme, hue) for hue in HUES]
            assert len(set(shown)) == len(HUES) and all(contrast(c, theme.paper) >= (3 if shade == "dark" else 1.5) for c in shown)
        assert len({theme.hues for theme in ready.values()}) == len(ready)
    # Anyone's own color, on any paper, is kept unless it would hardly show up.
    light, dark = (pick_theme("full", "classic", shade=s) for s in SHADES)
    assert to_hex(fitted("full", light, "#123456")) == "#123456" != to_hex(fitted("full", dark, "#123456"))
    for paper in ("#ffffff", "#000000", "#777777", "#ffff00"):
        theme = own_theme("full", {"paper": paper})
        assert all(contrast(fitted("full", theme, c), theme.paper) >= 2 for c in (*HUES, "#ffffff", "#000000", paper))
    for shade in SHADES:
        for theme in themes("color6", shade).values():
            shown = {fitted("color6", theme, c) for c in (*HUES, "#ffffff", "#fefe00")}
            assert shown <= set(PALETTES["color6"].colors) - {theme.paper}
    assert fitted("color6", themes("color6")["classic"], "blue") == (0, 60, 190)


def test_calendar_colors(app, client, household):
    def color(name):
        """What a calendar shows as on the Calendar page."""
        page = client.get("/").text
        place = re.search(rf'<li style="--c:var\(--(cal\d+)\)">{re.escape(name)}<', page)[1]
        return re.search(rf"--{place}: (#\w+);", page)[1]

    classic = FULL["light"]["classic"]
    usual = [to_hex(c) for c in classic.accents]
    first, second = (app.store.add_link(name, "https://example.com/x") for name in ("Work", "Family"))
    # Nothing changes for someone who doesn't pick.
    assert [color(n) for n in ("Only you", "Work", "Family", "Household", "Holidays (United States)")] == [*usual, usual[3]]
    client.post("/look/calendars", data={"own": "purple", f"link{second}": "own", f"link{second}-own": "#12AB56", "holidays": "red;}", "link99": "red"})
    assert app.store.settings()["calendar_colors"] == {"own": "purple", f"link{second}": "#12ab56"}
    assert color("Only you") == to_hex(classic.hues[HUES.index("purple")]) and color("Family") == "#12ab56"
    page = client.get("/look").text
    assert 'name="own" value="purple" checked' in page and f'name="link{second}-own" value="#12ab56"' in page
    # Removing one leaves the others as they were, and a new one gets the free color.
    client.post(f"/links/{first}/delete")
    assert color("Family") == "#12ab56" and color("Household") == usual[3]
    app.store.add_link("Club", "https://example.com/x")
    assert color("Club") == usual[1] and color("Household") == usual[3]
    # A pick goes with its calendar, also when the number is used again.
    client.post("/look/calendars", data={"link3": "pink"})
    client.post("/links/3/delete")
    client.get("/look")
    assert app.store.add_link("School", "https://example.com/x") == 3 and color("School") == usual[1]
    # It follows the theme, and it's this person's alone.
    client.post("/settings", data={"site_theme": "ocean", "site_shade": "dark"})
    assert color("Only you") == to_hex(FULL["dark"]["ocean"].hues[HUES.index("purple")])
    assert household[1].settings()["calendar_colors"] == {}
    client.post("/look/calendars", data={"own": ""})
    assert "own" not in app.store.settings()["calendar_colors"]


def test_calendar_colors_on_the_wall(app, client):
    client.post("/events", data=event(start_time="", end_time="", all_day="1"))

    def colors(path):
        image = Image.open(io.BytesIO(client.get(path).data)).convert("RGB")
        return {c for _, c in image.getcolors(1 << 24)}

    client.post("/settings", data={"screen": "800x480 gray4"})
    before = client.get("/preview/month.png").data
    client.post("/look/calendars", data={"own": "green"})
    assert client.get("/preview/month.png").data == before  # it has no color to show
    client.post("/settings", data={"screen": "800x480 color6"})
    assert (0, 120, 60) in colors("/preview/month.png")
    client.post("/settings", data={"display": "live", "live_theme": "garden"})
    assert FULL["light"]["garden"].hues[HUES.index("green")] in colors("/preview/month.png")
    client.post("/look/calendars", data={"own": "own", "own-own": "#7b2ff7"})
    assert (0x7b, 0x2f, 0xf7) in colors("/preview/month.png")


def test_on_this_day_picks_with_care():
    now = date(2026, 12, 31)

    def at(day, title, days=0, hour=12, **kw):
        start = datetime.combine(day, time(hour))
        return Event(title, start, start + timedelta(days, 3600), **kw)

    def lines(*found, hidden=(), holidays=(), day=now):
        found = [f if isinstance(f, tuple) else (f, None) for f in found]
        return [(m.when, m.title) for m in memories.Past(found, hidden, set(holidays)).on(day)]

    ago = date(2025, 12, 31)
    trip = at(ago - timedelta(2), "Beach trip with Sam", 4)
    assert lines(trip, at(ago, "Lunch")) == [("A year ago", "Beach trip with Sam")]  # the third day of it
    assert lines(trip, at(date(2023, 12, 31), "Ski"), at(date(2026, 11, 30), "Zoo")) == [("A year ago", "Beach trip with Sam"), ("3 years ago", "Ski")]
    # With nothing on the day itself, it's the closest thing.
    zoo, near = at(date(2026, 11, 30), "Zoo"), at(ago + timedelta(3), "Ski")
    assert lines(zoo, near) == [("A year ago this week", "Ski")] and lines(zoo) == [("A month ago", "Zoo")] and lines() == []
    assert lines(at(date(2027, 2, 28), "Leap"), day=date(2028, 2, 29)) == [("A year ago", "Leap")]
    # What never comes up.
    for title in ("Dentist", "Dr. Lee", "Physical therapy", "MRI", "Radiologist", "Grandpa's funeral", "Divorce lawyer", "Job interview", "Taxes", "Check-up",
                  "Canceled: Party", "Team meeting", "1:1 with Kim", "Busy", "(no title)"):
        assert lines(at(ago, title)) == [], title
    for title in ("Drive to Vermont", "Dinner with Erin", "Pottery", "Labyrinth", "Taxi dancing", "Birthday party"):
        assert lines(at(ago, title)), title
    assert lines(at(ago, "Visit", location="City Hospital")) == []
    assert lines(at(ago, "Clams", location="12 Ocean Dr, Mystic, CT"))
    assert lines(at(ago, "Date", private=True)) == lines(at(ago, "Pills", quiet=True)) == lines(at(ago, "Term", 60)) == []
    assert lines((at(ago, "Vitamins"), {"reminder": "medication", "repeat": "none"})) == lines((at(ago, "Yoga"), {"series": True})) == []
    assert lines((at(ago, "Yoga"), {"repeat": "weekly"})) == []
    assert lines(*(at(ago + timedelta(7 * i), "Choir") for i in range(3))) == []  # a routine, even without its repeats
    assert lines(at(ago, "New Year's Eve"), holidays=["New Year's Eve"]) == []
    assert lines(trip, hidden=["sam"]) == lines(trip, hidden=["Beach trip"]) == [] and lines(trip, hidden=["Sa"])


def test_on_this_day(app, client, household):
    now, sam = today(), household[0]
    ago, long_ago = memories.earlier(now, 12).isoformat(), memories.earlier(now, 60).isoformat()
    ahead = memories.earlier(now + timedelta(3), 12).isoformat()
    client.post("/widgets/pick", data=pick(("past", "beside")))
    url = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]
    assert "Nothing for the coming week" in client.get("/widgets").text and 'id="w-past"' not in client.get("/").text
    client.post("/events", data=event(title="Beach", first_day=ago, last_day=ago))
    client.post("/events", data=event(title="Opera", first_day=ahead, last_day=ahead))
    sam.post("/events", data=event(title="Picnic", first_day=long_ago, last_day=long_ago, calendar="1"))  # on the shared calendar
    page, before = client.get("/").text, client.get(url).data
    assert "A year ago<br><b>Beach" in page and "5 years ago<br><b>Picnic" in page and "Opera" not in page
    assert client.get("/widgets").text.count(">Beach<") == 1  # though it's up for days
    assert "Opera" in client.get("/widgets").text  # there's time to hide it before it's on the wall
    assert client.post("/widgets/past/hide", data={"words": " beach "}).location == "/widgets#past"
    assert "<b>Beach" not in client.get("/").text and client.get(url).data != before and app.store.settings()["past_hidden"] == ["beach"]
    assert "Picnic" not in sam.get("/widgets").text.split('id="past"')[0] and "beach" not in sam.get("/widgets").text
    client.post("/widgets/past/unhide", data={"words": "beach"})
    assert client.get(url).data == before and app.store.settings()["past_hidden"] == []
    # A wedding comes back every year, but not a birthday, which is on the calendar anyway.
    then = date.fromisoformat(ago)
    app.store.add_big_days([("wedding", "Kim", then.year, then.month, then.day, 0), ("birthday", "Robin", 0, then.month, then.day, 1990)])
    client.post("/widgets/past/hide", data={"words": "Beach"})
    page = client.get("/").text
    assert "A year ago<br><b>Kim&#39;s wedding" in page and "ago<br><b>Robin" not in page


def test_private_marks_are_kept(app, monkeypatch):
    day = today() - timedelta(30)
    one = "BEGIN:VEVENT\r\nUID:{0}\r\nDTSTAMP:20260101T000000Z\r\nDTSTART;VALUE=DATE:{1:%Y%m%d}\r\nSUMMARY:{0}\r\n{2}END:VEVENT\r\n"
    ics = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:x\r\n" + one.format("Open", day, "") + one.format("Secret", day, "CLASS:PRIVATE\r\n") + "END:VCALENDAR\r\n"
    monkeypatch.setattr(store_module, "download", lambda url: ics.encode())
    app.store.add_link("Work", "https://example.com/a.ics")
    app.store.refresh()
    assert {e.title: e.private for e in app.store.linked_events(day, day + timedelta(1), NY)} == {"Open": False, "Secret": True}


def test_family_view_keeps_private_events_private(app, client, household):
    sam, sam_store, _, kim, *_ = household
    day = today()
    sam.post("/events", data=event(title="Therapy", location="Elm Street"))
    sam.post("/reminders", data={"reminder": "medication", "title": "Pills", "first_day": day.isoformat(), "times": ["09:30"]})
    sam.post("/big-days", data={"kind": "yearly", "name": "Secret day", "month": day.month, "day": day.day, "year": ""})
    client.post("/events", data=event(title="Owner's own"))
    client.post("/settings", data={"template": "family", "holidays": ""})
    screen = "/screen.png?key=" + app.accounts.all()[0]["screen_key"]

    def seen():
        """The page for both of them, and the owner's screen."""
        return client.get("/family").text, sam.get("/family").text, app.test_client().get(screen).data

    private = seen()
    for page in private[:2]:  # not even their own, so nobody thinks the others see it
        assert not any(w in page for w in ("Therapy", "Elm Street", "Pills", "Secret day", "Owner&#39;s own", "Busy"))
        assert ">Sam</h2>" in page and ">Owner</h2>" in page

    sam.post("/family/1/mine", data={"shows": "busy"})
    busy = seen()
    assert "<b>Busy</b>" in busy[0] and "9 am to 10 am" in busy[0] and busy[2] != private[2]
    assert not any(w in busy[0] for w in ("Therapy", "Elm Street", "Pills", "Secret day"))
    sam.post("/family/1/mine", data={"shows": "all"})
    full = seen()[0]
    assert "Therapy" in full and "Elm Street" in full and "Pills" not in full and "Secret day" not in full
    # It's only for this calendar, and leaving or turning it off ends it.
    sam.post("/shared", data={"name": "Work"})
    client_in_work = sam.post("/shared/2/invite", data={"name": "owner"}) and client.post("/shared/2/accept")
    assert client_in_work and "Therapy" not in client.get("/family?cal=2").text
    sam.post("/family/1/mine", data={"shows": ""})
    assert seen()[2] == private[2]
    sam.post("/family/1/mine", data={"shows": "all"})
    sam.post("/shared/1/leave")
    client.post("/shared/1/invite", data={"name": "sam"})
    sam.post("/shared/1/accept")
    assert "Therapy" not in client.get("/family?cal=1").text
    assert sam.post("/family/1/mine", data={"shows": "x"}).status_code == 400

    for path in ("names", "names/1/remove", "mine", "screen"):
        assert kim.post("/family/1/" + path, data={"names": "X", "shows": "all"}).status_code == 404
    page = kim.get("/family?cal=1").text
    assert "make one first" in page and "Household" not in page and "Sam" not in page
    kim.post("/shared", data={"name": "Kim's"})
    assert kim.get("/family?cal=1").status_code == 404


def test_family_columns(app, client, household):
    sam = household[0]
    calendar, family = {"id": 1, "timezone": NY.key}, app.accounts.family

    def columns():
        found = family.columns(calendar, today(), today() + timedelta(1), NY, today(), [])
        return {c["name"]: ([e.title for e, _ in c["items"]], c["chores"]) for c in found}

    client.post("/family/1/names", data={"names": "Leo, Mia"})
    assert "leo already has a column" in client.post("/family/1/names", data={"names": "leo"}, follow_redirects=True).text
    leo, mia = (p["key"] for p in family.people(calendar) if not p["account"])
    client.post("/events", data=event(title="Soccer", calendar="1") | {"for": "1", "who": [leo, "a2", "n99"]})
    client.post("/events", data=event(title="Pizza", calendar="1") | {"for": "1"})
    app.accounts.shared.store(calendar).lists.add_todo("Dishes", 1, ["mia", "leo"])
    found = columns()
    assert found["Everyone"][0] == ["Pizza"] and found["Leo"][0] == found["Sam"][0] == ["Soccer"] and found["Owner"][0] == []
    assert "Dishes" in found["Mia"][1] and not found["Leo"][1]
    # A change that doesn't send who it's for keeps it, unticking everyone clears it, and so does taking it off the calendar.
    sam.post("/events/1?cal=1", data=event(title="Football", calendar="1"))
    assert columns()["Leo"][0] == ["Football"]
    answer = sam.post("/events/1?cal=1", data=event(title="Football", calendar="1", back="family") | {"for": "1", "who": [mia]})
    assert answer.location == f"/family?cal=1&day={today()}" and columns()["Mia"][0] == ["Football"]
    # Someone who's gone leaves their events to everyone.
    client.post(f"/family/1/names/{mia[1:]}/remove")
    assert "Mia" not in columns() and sorted(columns()["Everyone"][0]) == ["Football", "Pizza"]
    sam.post("/family/1/mine", data={"shows": "out"})
    assert "Sam" not in columns()
    client.post("/family/1/screen")
    assert app.store.settings()["template"] == "family"


def test_family_times_across_time_zones(app, client, household):
    sam, sam_store, *_ = household
    sam_store.save_settings(timezone="America/Los_Angeles")
    sam.post("/events", data=event(title="Gym"))
    sam.post("/events", data=event(title="Swim", start_time="09:30", end_time="11:00"))
    sam.post("/family/1/mine", data={"shows": "busy"})
    page = client.get("/family").text
    assert "12 pm to 2 pm" in page and page.count("<b>Busy</b>") == 1


@pytest.mark.parametrize("size", [(1872, 1404), (1404, 1872), (800, 480), (360, 240)])
@pytest.mark.parametrize("people", [1, 5, 40])
def test_family_template_fits(size, people, tmp_path):
    from carpeinkem.family import Column
    day = date(2026, 12, 31)
    noon = datetime(2026, 12, 31, 12)
    events = tuple(Event("A long title " * 5, noon + timedelta(hours=h), noon + timedelta(hours=h + 1), location="Somewhere far") for h in range(0, 90, 4))
    columns = (Column("Everyone", (), everyone=True), *(Column(f"Person {i}", events[i % 9:], ("Dishes",) * (i % 4), i) for i in range(people)))
    config = {"template": "family", "screen": {"width": size[0], "height": size[1]}, "extras": {"family": columns}}
    assert make_image(config, tmp_path, day, []).size == size


def test_shared_calendars_from_before_the_family_view(app, client, household, tmp_path):
    client.post("/events", data=event(title="Kept", calendar="1"))
    with app.accounts.db() as db:
        db.executescript("ALTER TABLE members DROP COLUMN shows; DROP TABLE relatives;")
    with app.accounts.shared.store({"id": 1}).db() as db:
        db.execute("ALTER TABLE events DROP COLUMN who")
        db.execute("PRAGMA user_version = 0")  # not checked since the update, see store.RUN
    again = create_app(tmp_path, "pw").test_client()
    again.post("/login", data={"name": "owner", "password": "pw"})
    page = again.get("/family").text
    assert "Kept" in page and ">Sam</h2>" in page


# A month on paper


def test_print_page(app, client):
    assert app.test_client().get("/print").location == "/login"
    client.post("/events", data=event(title="<b>Tea</b>", first_day="2027-01-05", last_day="2027-01-05"))
    client.post("/big-days", data={"kind": "birthday", "name": "Robin", "month": 1, "day": 9, "year": ""})
    client.post("/reminders", data={"title": "Pills", "reminder": "medication", "repeat": "daily", "first_day": "2027-01-01", "times": "08:00"})
    assert len(app.store.own_rows()) == 2
    app.store.save_settings(site_theme="garden", site_shade="dark")
    text = client.get("/print?month=2027-01").text
    assert "January <span>2027" in text and "&lt;b&gt;Tea" in text and "Robin&#39;s birthday" in text and "New Year" in text
    assert "Pills" not in text
    assert "size: 11in 8.5in" in text and "--c0: #2f6b3a; " in text and "--paper: #ffffff; " in text  # light Garden, on white
    # Any calendar can be left out, and stays out on the next month's page.
    text = client.get("/print?month=2027-01&some=1&show=0").text
    assert "Tea" in text and "New Year" not in text and "month=2027-02&amp;some=1&amp;show=0" in text
    text = client.get("/print?month=2027-01&some=1&show=holidays").text
    assert "Tea" not in text and "Robin" not in text and "New Year" in text
    assert client.get("/print?month=nope&paper=x&shape=x&colors=x&some=1&show=99&_external=1").status_code == 200


def test_print_page_remembers_the_paper(app, client):
    assert "size: 8.27in 11.69in" in client.get("/print?paper=a4&shape=tall&colors=rose").text
    text = client.get("/print").text
    assert "size: 8.27in 11.69in" in text and "--c0: #b3245a; " in text
    assert "size: 11in 8.5in" in client.get("/print?paper=letter&shape=wide").text
    app.store.save_settings(timezone="Europe/Paris")
    client.get("/print?paper=a4")
    assert "size: 11.69in 8.27in" in client.get("/print").text


def test_print_page_with_colors_of_your_own(app, client):
    app.store.save_settings(site_theme="own", site_colors={"paper": "#102030", "highlight": "#ffee00"})
    text = client.get("/print").text
    assert '<option value="own" selected>' in text and "--ink: #000000; " in text
    assert "--strong: #ffee00" not in text  # too pale for a heading on white


def test_quick_tour_opens_by_itself_only_for_new_people(app, client, tmp_path):
    opens = lambda c, path="/": 'id="tour"' in c.get(path).text
    sam, sam_store, _, _ = join(app, client, "sam")
    assert not opens(sam)  # the page sends the time zone first, and loads again
    sam_store.save_settings(timezone="America/New_York")
    assert opens(sam) and opens(sam)  # until it's finished or skipped
    assert not opens(sam, "/?month=2026-12")
    assert sam.post("/tour/seen").status_code == 204
    assert not opens(sam)
    assert "/?tour=1" in sam.get("/groceries").text and opens(sam, "/?tour=1")
    # A new password isn't a new person.
    link = re.search(r'value="http://localhost(/join/[^"]+)"', client.post("/people/2/reset").text)[1]
    sam.post(link, data={"password": "another long one", "again": "another long one"})
    assert not opens(sam)


def test_quick_tour_leaves_earlier_accounts_alone(app, client):
    with app.store.db() as db:  # as saved before there was a tour
        db.execute("DELETE FROM settings WHERE key = 'tour'")
    page = client.get("/").text
    assert 'id="tour"' not in page and "/?tour=1" in page


def test_quick_tour_points_at_things_that_are_there(client):
    page = client.get("/?tour=1").text
    spots = re.findall(r'data-at="([^"]+)"', page)
    assert len(spots) == 5
    for spot in spots:
        assert ('id="quick"' if spot == "#quick" else re.search(r"href='([^']+)'", spot)[1].join(('<a href="', '"'))) in page
    assert 'href="/start"' in page and client.get("/start").status_code == 200


def test_picked_colors_are_printed(app, client):
    client.post("/events", data=event(title="Rehearsal"))
    client.post("/look/calendars", data={"own": "own", "own-own": "#7b2ff7", "holidays": "teal"})
    sheet = client.get("/print").text.split(".sheet {", 1)[1]
    assert "--cal0: #7b2ff7;" in sheet.split("}")[0] and f"--cal1: {to_hex(FULL['light']['classic'].hues[HUES.index('teal')])};" in sheet.split("}")[0]
    assert re.search(r'class="event" style="--c:var\(--cal0\);--t:var\(--on-cal0\)"><b>[^<]*</b> Rehearsal', sheet) and '--c:var(--cal1)">Holidays<' in sheet


# Find a time


def free(page):
    """The times on the page, by day."""
    found = re.findall(r'<h3 class="date">([^<]+)</h3>|<b>([^<]+ to [^<]+)</b>', page.split("free</h2>")[1])
    days = {}
    for day, when in found:
        if day:
            days[day] = now = []
        else:
            now.append(when)
    return days


def test_find_a_time_only_uses_people_who_agreed(app, client, household):
    sam, _, _, kim, *_ = household
    client.post("/shared/1/invite", data={"name": "kim"})
    client.post("/family/1/names", data={"names": "Leo"})
    day = today() + timedelta(1)
    named = f"{day:%A}, {day:%B} {day.day}"
    on = {"first_day": day.isoformat(), "last_day": day.isoformat()}
    sam.post("/events", data=event(title="Therapy", location="Elm Street", start_time="10:00", end_time="12:00", **on))
    client.post("/events", data=event(title="Mine", start_time="13:00", end_time="14:00", **on))
    look = f"/find/1?length=60&day={day}&days=7&from=09:00&until=17:00"
    everyone = look + "&who=a1&who=a2&who=a3&who=n1"

    page = client.get(everyone).text
    assert free(page)[named] == ["9 am to 1 pm", "2 pm to 5 pm"]  # asking for Sam anyway changes nothing
    assert "Sam: hasn&#39;t turned on" in page and "Kim: hasn&#39;t joined yet" in page
    assert "<b>Not included:</b> Sam, Kim," in page and "Included: you, Leo." in page
    # Their own always count for themselves, and that shares nothing.
    page = sam.get(everyone).text
    assert free(page)[named] == ["9 am to 10 am", "12 pm to 5 pm"] and "<b>Not included:</b> Owner, Kim," in page

    assert sam.post("/family/1/mine", data={"shows": "busy", "back": "find"}).location == "/find/1"
    page = client.get(everyone).text
    assert free(page)[named] == ["9 am to 10 am", "12 pm to 1 pm", "2 pm to 5 pm"] and "<b>Not included:</b> Kim," in page
    assert not any(w in page for w in ("Therapy", "Elm Street", "Mine"))
    assert free(client.get(look + "&who=a2").text)[named] == ["9 am to 10 am", "12 pm to 5 pm"]
    assert "Pick someone first" in client.get(look).text
    for shows in ("", "out"):
        sam.post("/family/1/mine", data={"shows": shows})
        assert free(client.get(everyone).text)[named] == ["9 am to 1 pm", "2 pm to 5 pm"]
    assert kim.get("/find/1").status_code == 404 and client.get("/find/9").status_code == 404
    assert client.get("/find/1?length=x&day=2020-01-01&days=x&from=x&until=x&on=x").status_code == 200


def test_find_a_time_with_shared_events(app, client, household):
    sam = household[0]
    sam.post("/family/1/mine", data={"shows": "busy"})
    client.post("/family/1/names", data={"names": "Leo"})
    day = today() + timedelta(1)
    on = {"first_day": day.isoformat(), "last_day": day.isoformat(), "calendar": "1", "for": "1"}
    client.post("/events", data=event(title="Soccer", start_time="10:00", end_time="11:00", who=["n1"], **on))
    client.post("/events", data=event(title="Dinner", start_time="15:00", end_time="16:00", **on))
    client.post("/events", data=event(title="Fair", all_day="1", **on))

    def times(*who, more=""):
        page = client.get(f"/find/1?length=60&day={day}&days=7&from=09:00&until=17:00{more}" + "".join("&who=" + w for w in who)).text
        return page, next(iter(free(page).values()))

    assert times("a1", "a2")[1] == ["9 am to 3 pm", "4 pm to 5 pm"]
    page, found = times("a1", "n1")
    assert found == ["9 am to 10 am", "11 am to 3 pm", "4 pm to 5 pm"]
    assert f"add={day}&amp;last={day}&amp;at=11:00&amp;to=12:00&amp;cal=1&amp;who=a1&amp;who=n1" in page
    page, _ = times("a1", "a2", "n1")
    assert "to=12:00&amp;cal=1\"" in page  # for everyone
    days = {d.split(",")[0] for d in free(client.get("/find/1?length=60&days=7&on=weekend&who=a1").text)}
    assert days <= {"Saturday", "Sunday"}


def test_find_a_time_across_time_zones(app, client, household):
    sam, sam_store, *_ = household
    sam_store.save_settings(timezone="America/Los_Angeles")
    sam.post("/family/1/mine", data={"shows": "busy"})
    with app.accounts.db() as db:  # events on it are written on another clock again
        db.execute("UPDATE shared SET timezone = 'Europe/London'")
    day = date(2027, 1, 12) if today() < date(2027, 1, 12) else today() + timedelta(1)
    sam.post("/events", data=event(title="Gym", first_day=day.isoformat(), last_day=day.isoformat(), start_time="10:00", end_time="11:00"))
    page = client.get(f"/find/1?length=60&day={day}&days=7&from=09:00&until=17:00&who=a1&who=a2").text
    assert next(iter(free(page).values())) == ["12 pm to 1 pm", "2 pm to 5 pm"]
    assert "9 am to 10 am for Sam" in page and "at=17:00&amp;to=18:00" in page
    # Late for one of them can be the day before for the other.
    sam_store.save_settings(timezone="Asia/Tokyo")
    page = client.get(f"/find/1?length=60&day={day}&days=7&from=08:00&until=22:00&who=a1&who=a2").text
    assert f"<b>6 pm to 10 pm</b><small>{day + timedelta(1):%A} 8 am to 12 pm for Sam" in page


def test_find_a_time_hours():
    from carpeinkem.find import awake, both, quarter, without
    at = lambda h, d=4: datetime(2027, 1, d, h)
    utc = ZoneInfo("UTC")
    assert awake(utc, date(2027, 1, 4), 2, range(7), time(22), time(2)) == [(at(22), at(2, 5)), (at(22, 5), at(2, 6))]
    assert awake(utc, date(2027, 1, 4), 3, range(7), time(), time()) == [(at(0), at(0, 7))]  # all day, in one piece
    assert awake(NY, date(2027, 3, 13), 2, range(7), time(9), time(10)) == [
        (datetime(2027, 3, 13, 14), datetime(2027, 3, 13, 15)), (datetime(2027, 3, 14, 13), datetime(2027, 3, 14, 14))]
    assert both([(at(9), at(12))], [(at(8), at(10)), (at(11), at(13)), (at(14), at(15))]) == [(at(9), at(10)), (at(11), at(12))]
    assert without([(at(9), at(17))], [(at(8), at(10)), (at(12), at(13)), (at(16), at(18))]) == [(at(10), at(12)), (at(13), at(16))]
    assert quarter(datetime(2027, 1, 4, 9, 0, 1)) == datetime(2027, 1, 4, 9, 15) and quarter(at(9)) == at(9)


def test_keyboard_shortcuts(client, household):
    kim = household[3]
    page = client.get("/").text
    pairs = re.findall(r'"(.)": "([^"]+)"', re.search(r"const places = \{(.*?)\};", page)[1])
    places = dict(pairs)
    assert len(places) == len(pairs)  # no letter twice
    assert set(places) == {p.key for some in pages.GROUPS.values() for p in some if p.key}  # the owner, in a shared calendar
    assert all(client.get(path).status_code == 200 for path in places.values())
    for key in "ArrowLeft", "ArrowRight", "t", "n":
        assert page.count(f'data-press="{key}"') == 1
    assert "data-type" in page and "data-type" in client.get("/groceries").text
    theirs = kim.get("/").text  # not the owner, and without a shared calendar
    assert "<dd>People</dd>" not in theirs and "<dd>Family</dd>" not in theirs
    assert 'id="keys' not in client.application.test_client().get("/privacy").text


# Moods


def test_moods(app, client, household):
    now, kim = today(), household[3]
    before = now - timedelta(1)

    def pick(color, day=now, **more):
        return client.post("/moods", data={"day": str(day), "color": color} | more)

    assert 'href="/moods"' in client.get("/").text and "Pick today" in client.get(f"/year/{now.year}").text
    assert pick("yellow").location == "/moods" and pick("blue", before).location == f"/moods?day={before}"
    assert pick("green", back="widgets").location == "/widgets#mood"  # a day has one color, so this replaces the first
    assert app.store.moods.between(before, now) == {before: "blue", now: "green"}
    assert re.search(r'value="green"[^>]*aria-pressed="true"', client.get("/widgets").text)
    assert re.search(r'value="blue"[^>]*aria-pressed="true"', client.get(f"/moods?day={before}").text)

    # Neither a color nor a day that can't be is saved.
    for color, day in ("plaid", now), ("red", now + timedelta(1)), ("red", "1969-12-31"), ("red", "soon"):
        assert pick(color, day).status_code == 400
    assert client.get("/moods?day=soon").status_code == client.get(f"/moods?day={now + timedelta(1)}").status_code == 400
    assert client.get("/moods?day=1970-01-05").status_code == 200

    # Someone's own words, and a color they don't use anymore keeps its days.
    assert "at least one" in client.post("/moods/look", data={}, follow_redirects=True).text
    client.post("/moods/look", data={"green": "<b>Zen</b>", "blue": "", "red": "Grr"})
    page = client.get(f"/year/{now.year}").text
    assert "&lt;b&gt;Zen&lt;/b&gt; <span>1 day</span>" in page and "<b>Zen" not in page
    page = client.get("/moods").text
    assert 'value="red"' in page and 'value="blue"' not in page

    # Nobody else sees any of it, also with a shared calendar's number in the address.
    assert 'class="has"' not in kim.get("/moods").text and 'aria-pressed="true"' not in household[0].get("/moods?cal=1").text
    assert app.test_client().get("/moods").location == "/login"

    pick("")
    assert app.store.moods.between(before, now) == {before: "blue"}
    client.post("/moods/clear")
    assert not app.store.moods.any()


def test_mood_palettes(app, client):
    from carpeinkem.moods import NAMES, PALETTES

    assert all(len(set(colors.values())) == len(NAMES) == len(HUES) for _, colors in PALETTES.values()) and set(NAMES) == set(HUES)

    def save(palette, **more):
        return client.post("/moods/look", data=NAMES | {"palette": palette} | more, follow_redirects=True).text

    client.post("/moods", data={"day": str(today()), "color": "yellow"})
    pastel = PALETTES["pastel"][1]["yellow"]
    save("pastel")
    for path in "/moods", "/widgets", "/year":
        assert f"--m-yellow: {pastel}; --on-yellow: #000000" in client.get(f"/year/{today().year}" if path == "/year" else path).text

    mixed = {f"color-{c}": "#102030" for c in NAMES}
    assert "--m-yellow: #102030; --on-yellow: #ffffff" in save("own", **mixed)
    for bad in "red", "#12345", "#102030;}", "":  # these go in the page's style
        assert "a color, so nothing" in save("own", **mixed | {"color-red": bad})
    assert app.store.settings()["mood_colors"]["red"] == "#102030"
    save("bright")  # trying another one keeps what they mixed
    assert app.store.settings()["mood_colors"]["red"] == "#102030" and "--m-yellow: #ffd400" in client.get("/moods").text
    assert client.post("/moods/look", data=NAMES | {"palette": "plaid"}).status_code == 400


def test_a_year_in_color():
    from carpeinkem.moods import NAMES, in_color

    days = {date(2026, 1, 2): "blue", date(2026, 1, 3): "yellow", date(2026, 3, 1): "yellow", date(2026, 3, 2): "teal"}
    r = in_color(2026, date(2026, 3, 5), days, NAMES)
    assert r["total"] == 4 and r["counts"] == [("yellow", "Happy", 2), ("teal", "Color 5", 1), ("blue", "Sad", 1)]
    january, march = r["months"][0], r["months"][2]
    assert january["says"] == "Happy 1, Sad 1" and r["months"][1]["says"] == "nothing picked" and len(r["months"][1]["days"]) == 28
    assert january["days"][1] == {"color": "blue", "ahead": False, "says": "January 2: Sad"} and march["days"][5]["ahead"]


def bill(c, path="/bills", **kw):
    return c.post(path, data={"kind": "subscription", "title": "Netflix", "first_day": "2027-05-20", "amount": "", "repeat": "monthly", "ahead": "7"} | kw)


@pytest.mark.parametrize("typed, cents, written", [
    ("", None, ""), ("15.49", 1549, "$15.49"), ("$1,200", 120000, "$1,200"), ("12,5 \u20ac", 1250, "12.50 \u20ac"), ("1.234,50", 123450, "$1,234.50"),
    ("90 kr", 9000, "90 kr"), ("CHF 5", 500, "CHF 5"), ("0", 0, "$0"), ("1.200", 120000, "$1,200")])
def test_reading_amounts(typed, cents, written):
    found = bills.read_amount(typed, "$#")
    assert found[0] == cents and bills.written(*found) == written


@pytest.mark.parametrize("typed", ["lots", "-5", "1.2.3", "5#", "9999999999", "4111 1111 1111 1111", "5.", "$"])
def test_amounts_that_are_not_one(typed):
    with pytest.raises(ValueError):
        bills.read_amount(typed, "$#")


def test_what_renewals_and_bills_say():
    day, today = date(2027, 5, 20), date(2027, 5, 12)
    b = {"kind": "trial", "title": "App", "first_day": "2027-05-20", "repeat": "monthly", "step": 1, "pattern": "", "until": None, "handled": "", "paid": "", "cents": 1000, "money": "$#"}
    assert bills.named(b, day) == "App free trial ends" and bills.named(b, date(2027, 6, 20)) == "App renews"
    assert bills.what_happens(b, day, today) == "Free trial ends Thu, May 20" and bills.what_happens(b, date(2027, 6, 20), date(2027, 6, 19)) == "Renews tomorrow"
    rent = b | {"kind": "bill", "handled": "2027-04-20"}
    assert bills.upcoming(rent, date(2027, 6, 1)) == day and bills.what_happens(rent, day, date(2027, 6, 1)) == "Was due Thu, May 20"
    rows = [b, rent, b | {"kind": "subscription", "repeat": "yearly", "cents": 12000}, b | {"kind": "bill", "repeat": "none"},
            b | {"kind": "subscription", "money": "\u20ac#", "step": 3}, b | {"kind": "subscription", "until": "2027-05-01"}]
    assert bills.total(rows, today) == {"now": {"month": "$20 and \u20ac3.33", "year": "$240 and \u20ac40"}, "trials": {"month": "$10", "year": "$120"}}


def test_renewals_and_bills(app, client):
    def saved():
        return {b["title"]: b for b in app.store.bills.all()}

    assert bill(client, amount="15.49").status_code == 302
    bill(client, title="Rent", kind="bill", first_day="2027-05-31", amount="1200", ahead="3")
    # It's on the calendar, without what it costs, and leads to its own page.
    page = client.get("/?month=2027-06").text
    assert "Netflix renews" in page and "Rent due" in page and "15.49" not in page and 'href="/bills"' in page
    assert [e.first_day.day for e, _ in app.store.bills.events(date(2027, 5, 1), date(2027, 8, 1)) if "Rent" in e.title] == [31, 30, 31]
    page = client.get("/bills").text
    assert "$1,200 every month" in page and "$1,215.49" in page
    for wrong in {"title": " "}, {"kind": "x"}, {"repeat": "daily"}, {"ahead": "2"}, {"amount": "lots"}, {"first_day": ""}:
        page = bill(client, **{"title": "Keep me"} | wrong)
        assert page.status_code == 200 and 'role="alert"' in page.text
    assert set(saved()) == {"Netflix", "Rent"}
    # Paying a day twice pays it once, and it can be undone.
    path = f"/bills/{saved()['Rent']['id']}/paid"
    for _ in range(2):
        client.post(path, data={"day": "2027-05-31", "done": "1"})
    assert bills.upcoming(saved()["Rent"], date(2027, 6, 15)) == date(2027, 6, 30)
    assert "Rent paid" in client.get("/?month=2027-05").text
    client.post(path, data={"day": "2027-05-31"})
    assert bills.upcoming(saved()["Rent"], date(2027, 6, 15)) == date(2027, 5, 31)
    client.post(path, data={"day": "2027-05-30", "done": "1"})  # not one of its days
    assert client.post(path, data={"day": "x"}).status_code == 400
    assert bills.upcoming(saved()["Rent"], date(2027, 6, 15)) == date(2027, 5, 31)
    # Another name keeps what's paid.
    client.post(path, data={"day": "2027-05-31", "done": "1"})
    bill(client, f"/bills/{saved()['Rent']['id']}", title="Flat", kind="bill", first_day="2027-05-31", ahead="3")
    assert saved()["Flat"]["paid"] == "2027-05-31" and "Rent" not in saved()
    client.post(f"/bills/{saved()['Flat']['id']}/delete")
    assert set(saved()) == {"Netflix"}
    assert client.get("/bills/99").status_code == 302


def test_bills_that_started_earlier_are_not_all_late(app, client):
    now = today()
    bill(client, title="Rent", kind="bill", first_day=(now - timedelta(400)).isoformat())
    bill(client, title="Fine", kind="bill", first_day=(now - timedelta(4)).isoformat(), repeat="none")
    rent, fine = app.store.bills.all()
    assert bills.upcoming(rent, now) >= now and bills.upcoming(fine, now) == now - timedelta(4)
    assert "Was due" in client.get("/bills").text


def test_a_heads_up_that_is_too_late_says_so(app, client):
    soon = (today() + timedelta(2)).isoformat()
    bill(client, kind="trial", first_day=soon, ahead="7")
    assert "too soon for the heads-up" in client.get("/bills").text
    bill(client, title="Other", kind="trial", first_day=(today() + timedelta(9)).isoformat(), ahead="7")
    assert "too soon for the heads-up" not in client.get("/bills").text


def test_heads_up_alerts(app, client, sent):
    bill(client, kind="trial", amount="9", ahead="3")
    bill(client, title="Rent", kind="bill", first_day="2027-05-31", amount="1200", ahead="1")
    bill(client, title="Quiet", ahead="-1")
    client.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()

    def alerted(month, day):
        sent.clear()
        app.accounts.checked(phone["id"], at(2027, month, day, 8, 59))
        alerts.send_due(app.accounts, at(2027, month, day, 9, 0, 1))
        return [(m["title"], m["body"], m.get("url")) for _, m in sent]

    assert alerted(5, 17) == [("Reminder", "Thu, May 20", "/bills")]
    client.post("/settings", data={"alert_text": "full", "back": "alerts"})
    assert alerted(5, 17) == [("Netflix free trial ends", "Thu, May 20 \u00b7 $9", "/bills")]
    assert alerted(6, 17) == [("Netflix renews", "Sun, Jun 20 \u00b7 $9", "/bills")]
    assert alerted(5, 20) == []
    # A bill comes up again on the day, unless it's paid.
    assert alerted(5, 30) == [("Rent due", "Mon, May 31 \u00b7 $1,200", "/bills")]
    assert alerted(5, 31) == [("Rent due", "Today \u00b7 $1,200", "/bills")]
    client.post("/bills/2/paid", data={"day": "2027-05-31", "done": "1"})
    assert alerted(5, 31) == [] and len(alerted(6, 29)) == 1


def test_shared_bills(app, client, household, sent):
    sam, sam_store, sam_account, kim, *_ = household
    now = today()
    bill(client, title="Water", kind="bill", first_day=now.isoformat(), calendar="1")
    bill(client, title="Secret", first_day=now.isoformat())
    page = sam.get("/bills").text
    assert "Water" in page and "Secret" not in page and "Water" not in kim.get("/bills").text
    assert "Water due" in sam.get("/").text and "Secret" not in sam.get("/family").text
    assert kim.post("/bills/1/delete?cal=1").status_code == 404 and kim.post("/bills/1/paid?cal=1", data={"day": now.isoformat(), "done": "1"}).status_code == 404
    assert bill(kim, calendar="1").status_code == 404
    assert "Reminder" in morning.message(app.accounts, sam_account["id"], datetime.now(NY), "full")["body"]
    sam.post("/bills/1/paid?cal=1", data={"day": now.isoformat(), "done": "1"})
    assert "Water paid" in client.get("/").text
    assert "Reminder" not in morning.message(app.accounts, sam_account["id"], datetime.now(NY), "full")["body"]
    # Moving it to someone's own calendar keeps what's paid.
    bill(sam, "/bills/1?cal=1", title="Water", kind="bill", first_day=now.isoformat(), calendar="")
    assert not app.accounts.shared.store({"id": 1}).bills.all() and sam_store.bills.all()[0]["paid"] == now.isoformat()
    assert "Water" not in client.get("/bills").text


def test_bills_widget(app, client):
    now = today()
    bill(client, title="Rent", kind="bill", first_day=(now - timedelta(2)).isoformat(), repeat="none", amount="1200")
    bill(client, first_day=(now + timedelta(7)).isoformat())
    bill(client, title="Later", first_day=(now + timedelta(8)).isoformat())
    client.post("/widgets/pick", data=pick(("bills", "beside")))
    page = client.get("/").text
    part = page[page.index('id="w-bills"'):].split("</section>")[0]
    assert part.index("Rent") < part.index("Netflix") and "Was due" in part and "Later" not in part and "1,200" not in part
    assert client.get("/preview/desk.png").status_code == 200
    # They aren't something you did, so they stay out of the year in review.
    assert "Netflix" not in client.get("/year").text
