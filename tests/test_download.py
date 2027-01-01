"""Download my data. The first tests fail when the site saves something new that nobody decided about: see carpeinkem/download.py."""
import csv
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import icalendar
import pytest
import recurring_ical_events

from carpeinkem import download, twostep
from tests.test_carpeinkem import app, client, household, join  # noqa: F401
from tests.test_periods import box, run


def tables(db) -> dict[str, set[str]]:
    names = [r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]
    return {n: {r["name"] for r in db.execute(f"PRAGMA table_info({n})")} for n in names}


@pytest.mark.parametrize("sheets, left_out, where", [
    (download.SHEETS, download.LEFT_OUT, lambda app: app.store), (download.SITE, download.SITE_LEFT_OUT, lambda app: app.accounts)])
def test_everything_saved_is_in_it_or_left_out_on_purpose(app, sheets, left_out, where):
    """If this fails, the site saves something new. Add it to SHEETS or SITE in download.py, or say there why it stays out."""
    with where(app).db() as db:
        saved = tables(db)
    known = {s.table: s for s in sheets}
    assert len(known) == len(sheets) and not known.keys() & left_out.keys()
    assert saved.keys() == known.keys() | left_out.keys()
    for name, sheet in known.items():
        assert not sheet.columns.keys() & sheet.left.keys(), name
        assert saved[name] == sheet.columns.keys() | sheet.left.keys() | ({sheet.picture} if isinstance(sheet.picture, str) and sheet.picture else set()), name
        assert sheet.whose or sheets is download.SHEETS and ("account" not in saved[name] or name == "google_calendars"), f"{name} can have other people's rows"


def save(c, password="pw", **more) -> zipfile.ZipFile:
    answer = c.post("/account/download", data={"current": password} | more)
    assert answer.mimetype == "application/zip", answer.location
    assert re.fullmatch(r'attachment; filename="carpe-inkem-\d{4}-\d\d-\d\d\.zip"', answer.headers["Content-Disposition"]) and "no-store" in answer.headers["Cache-Control"]
    found = zipfile.ZipFile(io.BytesIO(answer.data))
    answer.close()  # as a web server does
    assert found.testzip() is None and len(set(found.namelist())) == len(found.namelist())
    return found


def sheet(found, name) -> list[dict]:
    return list(csv.DictReader(io.StringIO(found.read(name).decode("utf-8-sig"))))


def event(title, day, **more):
    return {"title": title, "location": "", "first_day": day, "last_day": day, "start_time": None, "end_time": None, "repeat": "none", "until": None} | more


def test_what_is_in_it(app, client):
    s = app.store
    s.save_event(event("Dentist", "2027-01-05", start_time="09:00", end_time="10:00", location="Main St", reminder="doctor", alert=60))
    s.save_event(event("Café trip", "2027-03-01", last_day="2027-03-03"))
    s.save_event(event("Run", "2027-03-01", start_time="07:00", end_time="08:00", repeat="weekly", pattern="0,2", until="2027-03-17"))
    s.add_big_days([("birthday", "Ann", 0, 2, 29, 1988), ("once", "Graduation", 2027, 6, 1, 0)])
    with s.db() as db:
        db.execute("INSERT INTO gifts (big_day, idea) SELECT id, 'Skates' FROM big_days WHERE name = 'Ann'")
        db.execute("INSERT INTO moods VALUES ('2027-01-01', 'blue')")
        db.execute("INSERT INTO savings (title, cents, money) VALUES ('Bike', 50000, '$#')")
        db.executemany("INSERT INTO savings_moves (jar, day, cents) VALUES (1, '2027-01-01', ?)", [(10050,), (-550,)])
        db.executemany("INSERT INTO photos (name, jpeg) VALUES (?, ?)", [("../beach.png", b"one"), ("../beach.png", b"two")])
        db.execute("INSERT INTO meals (title, items) VALUES ('Tacos', ?)", (json.dumps(["tortillas", "beans"]),))
    s.someday.add("=HYPERLINK(\"http://x\")")
    client.post("/periods", json={"box": (locked := box()), "rev": 0})
    found = save(client)
    assert [n for n in found.namelist() if n.startswith("Photos/")] == ["Photos/beach.jpg", "Photos/beach 2.jpg"] and found.read("Photos/beach 2.jpg") == b"two"
    assert sheet(found, "Gift ideas.csv") == [{"Big day": "Ann", "Idea": "Skates", "Got it for": ""}]
    assert sheet(found, "Moods.csv")[0]["Mood"] == "Sad (blue)" and sheet(found, "Meal ideas.csv")[0]["Ingredients"] == "tortillas, beans"
    assert [m["Amount"] for m in sheet(found, "Savings, in and out.csv")] == ["100.5", "-5.5"]
    assert sheet(found, "Someday.csv")[0]["To do"].startswith("'=")  # no spreadsheet program runs it
    everything = json.loads(found.read("Everything.json"))
    assert everything["yours"]["someday"][0]["title"].startswith("=HYPER") and everything["settings"]["timezone"] == "America/New_York"
    guide = found.read("Start here.txt").decode("utf-8-sig")
    assert "- Moods.csv: " in guide and "- Photos/: " in guide and "Journal.csv" not in guide and "Journal.csv" not in found.namelist()
    assert locked["dates"]["data"] not in str([found.read(n) for n in found.namelist()]) and "period_box" not in everything["yours"]

    # A calendar program reads the same days from it.
    calendar = icalendar.Calendar.from_ical(found.read("Calendar.ics"))
    between = lambda a, b: [(str(e["SUMMARY"]), e["DTSTART"].dt) for e in sorted(recurring_ical_events.of(calendar).between(a, b), key=lambda e: str(e["DTSTART"].dt))]
    ny = ZoneInfo("America/New_York")
    assert between(date(2027, 1, 1), date(2027, 1, 31)) == [("Dentist", datetime(2027, 1, 5, 9, tzinfo=ny))]
    runs = [d for t, d in between(date(2027, 3, 1), date(2027, 4, 1)) if t == "Run"]
    assert [(d.day, d.hour) for d in runs] == [(1, 7), (3, 7), (8, 7), (10, 7), (15, 7), (17, 7)]
    assert {d.utcoffset() for d in runs} == {timedelta(hours=-5), timedelta(hours=-4)}  # the clocks changed on the 14th
    assert between(date(2027, 2, 20), date(2027, 3, 1))[0] == ("Ann's birthday", date(2027, 2, 28))
    alarm = next(e for e in calendar.walk("VEVENT") if e["SUMMARY"] == "Dentist").walk("VALARM")[0]
    assert alarm["TRIGGER"].dt == timedelta(minutes=-60)


def test_pictures_kept_outside_the_database(app):
    sheet = download.Sheet("x", "", "", {"day": ""}, picture=lambda store, row: {"2027-01-01": b"jpeg"}.get(row["day"]), picture_name=lambda row: row["day"])
    files = [download.File(f"Photos/{sheet.picture_name(r)}.jpg", "", download.picture(app.store, sheet, r)) for r in ({"day": "2027-01-01"}, {"day": "2027-01-02"})]
    found = zipfile.ZipFile(io.BytesIO(b"".join(download.zipped(files, datetime(2027, 1, 2)))))
    assert found.namelist() == ["Photos/2027-01-01.jpg"] and found.read("Photos/2027-01-01.jpg") == b"jpeg"  # the other was just removed


def test_copies_of_linked_and_google_calendars(app, client):
    rows = [["Call", "2027-01-05T15:00:00+00:00", "2027-01-05T15:00:00+00:00", ""], ["Off", "2027-01-06", "2027-01-06", "Home"]]
    with app.store.db() as db:
        db.execute("INSERT INTO links (name, url, events) VALUES ('Work: a/b', 'https://example.com/hush-link', ?)", (json.dumps(rows),))
        db.execute("INSERT INTO google_accounts (name, refresh, access) VALUES ('me@example.com', 'hush-refresh', 'hush-access')")
        db.execute("INSERT INTO google_calendars (account, google_id, name, writable, shown, events) VALUES (1, 'x', 'Mine', 1, 1, ?)",
                   (json.dumps([{"row": rows[0], "id": "abc", "updated": "", "series": False, "guests": False, "change": True}]),))
    app.store.save_trip("g1:abc", 1, 15)
    found = save(client)
    days = {str(e["SUMMARY"]): e for e in icalendar.Calendar.from_ical(found.read("Linked calendars/Work a b.ics")).walk("VEVENT")}
    assert days["Off"]["DTEND"].dt == date(2027, 1, 7) and days["Call"]["DTSTART"].dt.hour == 15
    assert b"SUMMARY:Call" in found.read("Google calendars/Mine.ics") and sheet(found, "Travel times.csv") == [{"Event": "Call", "Minutes": "15"}]


def test_nothing_that_opens_something(app, client):
    client.post("/screens/add", data={"kind": "eink", "name": "Desk"})
    client.post("/account/two-step")
    app.accounts.start_email(1, "me@example.com")
    with app.store.db() as db:
        db.execute("INSERT INTO links (name, url) VALUES ('Work', 'https://example.com/hush-link')")
        db.execute("INSERT INTO google_accounts (name, refresh, access) VALUES ('me@example.com', 'hush-refresh', 'hush-access')")
    day = (date.today() + timedelta(30)).isoformat()
    app.accounts.parties.save(app.store, app.store.save_event(event("Party", day)), 0, 1, "Me", "Hi", 12)
    app.accounts.countdowns.add(app.store, 1, {"title": "The move", "host": "", "note": "", "day": day, "start": "", "zone": "UTC", "icon": "", "theme": "classic"})
    with app.accounts.db() as db:
        secrets = [v for table, columns in (("accounts", ("password", "screen_key")), ("screens", ("key",)), ("emails", ("code",)), ("meta", ("value",)), ("party_links", ("token",)), ("countdown_links", ("token",)))
                   for r in db.execute(f"SELECT {', '.join(columns)} FROM {table}") for v in r]
    found = save(client)
    everything = b"".join(found.read(n) for n in found.namelist()).decode()
    assert "Desk" in everything and "Party" in everything and "The move" in everything and "me@example.com" in everything
    assert len(secrets) > 6 and "hush" not in everything and not [s for s in secrets if s in everything]


def test_shared_calendars(app, client, household):
    sam, _, account, kim, *_ = household
    store = app.accounts.shared.store({"id": 1})
    day = (date.today() + timedelta(30)).isoformat()
    shared = store.save_event(event("Picnic", day, who=json.dumps([f"a{account['id']}"])))
    store.save_trip(str(shared), 1, 20)
    store.save_trip(str(shared), account["id"], 45)
    app.accounts.parties.save(store, shared, 1, 1, "Us", "Come", 12)
    app.accounts.parties.reply(app.accounts.parties.of_event(store, shared, ZoneInfo("UTC"), True), "", {"name": "Zed", "answer": "yes", "people": 1, "words": "Yay"})
    app.store.save_event(event("Only mine", day))
    whole = lambda f: b"".join(f.read(n) for n in f.namelist()).decode()

    found = save(sam, "long enough")  # only what's his
    assert [n for n in found.namelist() if "/" in n] == ["Shared calendars/Household 1/Travel times.csv"]
    assert sheet(found, "Shared calendars/Household 1/Travel times.csv") == [{"Event": "Picnic", "Minutes": "45"}]
    found = save(sam, "long enough", shared="1")
    assert sheet(found, "Shared calendars/Household 1/Events.csv")[0]["For"] == "Sam" and "Shared calendars/Household 1/Calendar.ics" in found.namelist()
    assert sheet(found, "Shared calendars/Household 1/Travel times.csv") == [{"Event": "Picnic", "Minutes": "45"}]
    assert "Only mine" not in whole(found) and "Zed" not in whole(found) and "Yay" not in whole(found)
    assert "Picnic" not in whole(save(kim, "long enough", shared="1"))  # not in it


def test_it_takes_the_password_and_a_code(app, client, monkeypatch):
    assert app.test_client().post("/account/download", data={"current": "pw"}).location == "/login"
    for _ in range(3):  # a refused one leaves room for the next
        assert client.post("/account/download", data={"current": "nope"}).location == "/account/download"
    assert "your current password" in client.get("/account/download").text
    assert client.post("/account/download", data={"current": "pw"}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    monkeypatch.setattr(twostep, "step_now", lambda: now[0])
    now = [60_000_000]
    secret = app.accounts.two_step.start(1)
    backup = app.accounts.two_step.finish(1, twostep.code_for(secret, now[0]))
    now[0] += 1
    code = twostep.code_for(secret, now[0])
    assert 'name="code"' in client.get("/account/download").text
    assert client.post("/account/download", data={"current": "pw"}).location == client.post("/account/download", data={"current": "nope", "code": code}).location == "/account/download"
    save(client, code=code)  # a wrong password didn't use it up
    assert client.post("/account/download", data={"current": "pw", "code": code}).location == "/account/download"
    save(client, code=backup[0])
    assert "You have 9 left" in client.get("/account/download").text


def test_a_few_at_once(app, client):
    going = [client.post("/account/download", data={"current": "pw"}, buffered=False) for _ in range(download.AT_ONCE)]
    assert client.post("/account/download", data={"current": "pw"}).location == "/account/download"
    assert "Try again in a minute" in client.get("/account/download").text
    going[0].close()  # also when someone stops it halfway
    save(client)


def test_period_dates_have_their_own_way_out():
    assert run("say(P.copy([['2026-12-01', '2026-12-05'], ['2026-12-29', '']]));") == "First day,Last day\r\n2026-12-01,2026-12-05\r\n2026-12-29,\r\n"


def test_the_pages_say_so(client):
    assert "/account/download" in client.get("/account").text and "Download my data" in client.get("/more").text
    assert "“Download my data” gives you a file" in client.get("/privacy").text
