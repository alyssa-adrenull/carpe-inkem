"""Work shifts and school timetables: patterns that fill in the weeks."""
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from carpeinkem import alerts, push
from carpeinkem.schedules import ROTAS, days, weekdays_between
from tests.test_carpeinkem import app, client, join  # noqa: F401
from tests.test_download import save, sheet
from tests.test_trip_plans import soon

DAY = timedelta(1)


def shifts(pattern, first, **more):
    parts = [{"id": i, "title": t, "place": "", "start_time": a, "end_time": b} for i, t, a, b in ((1, "Day", "07:00", "19:00"), (2, "Night", "19:00", "07:00"))]
    return {"id": 1, "kind": "shifts", "title": "Work", "first_day": first, "until": None, "length": len(pattern), "turns": 0, "pattern": pattern, "parts": parts, "changes": []} | more


def school(length, turns, first, **more):
    parts = [{"id": i + 1, "title": f"Lesson {i}", "place": "", "start_time": "08:00", "end_time": "09:00", "day": i} for i in range(length)]
    return {"id": 1, "kind": "school", "title": "School", "first_day": first, "until": None, "length": length, "turns": turns, "pattern": [], "parts": parts, "changes": []} | more


def off(first, last=None, part=0):
    return {"id": 9, "first_day": first, "last_day": last or first, "part": part, "note": ""}


def test_shifts_go_around():
    s = shifts([1, 1, 0, 2], date(2027, 1, 1))
    said = lambda s, a, b: "".join(d.parts[0]["title"][0] if d.parts else "." for d in days(s, a, b))
    assert said(s, date(2027, 1, 1), date(2027, 1, 11)) == "DD.NDD.NDD"
    assert said(s, date(2026, 12, 1), date(2027, 1, 3)) == "DD"  # nothing before it starts
    assert said(s, date(2029, 1, 1), date(2029, 1, 9)) == said(s, date(2027, 1, 1), date(2029, 1, 9))[-8:]
    changed = s | {"until": date(2027, 1, 7), "changes": [off(date(2027, 1, 1), date(2027, 1, 5)), off(date(2027, 1, 3), part=2)]}
    assert said(changed, date(2027, 1, 1), date(2027, 2, 1)) == "..N..D."  # the later change counts, and it stops


def test_every_pattern_to_start_from():
    for rota in ROTAS.values():
        assert set(rota.days) <= set(range(len(rota.shifts) + 1)) and (not rota.weekly or len(rota.days) % 7 == 0)
    assert len(ROTAS["2-2-3"].days) == 14 and len(ROTAS["2-2-3-nights"].days) == 28


def test_weeks_that_take_turns():
    s = school(14, 0, date(2027, 1, 6))  # a Wednesday, in week A
    spots = {d.day: d.spot for d in days(s, date(2027, 1, 1), date(2027, 2, 1))}
    assert min(spots) == date(2027, 1, 6) and spots[date(2027, 1, 6)] == 2 and spots[date(2027, 1, 11)] == 7 and spots[date(2027, 1, 18)] == 0


def test_days_that_take_turns_skip_weekends_and_breaks():
    s = school(6, 1, date(2027, 1, 7), changes=[off(date(2027, 1, 12), date(2027, 1, 13)), off(date(2027, 1, 16))])
    every = list(days(s, date(2027, 1, 1), date(2027, 3, 1)))
    assert [d.spot for d in every[:12]] == [0, 1, None, None, 2, None, None, 3, 4, None, None, 5]
    assert all(d.spot is None and not d.parts for d in every if d.day.weekday() > 4)
    for n in range(0, 50, 7):  # the same wherever it starts looking
        assert list(days(s, every[n].day, date(2027, 3, 1))) == every[n:]
    assert all(weekdays_between(date(2027, 1, a), date(2027, 2, 1)) == sum((date(2027, 1, a) + i * DAY).weekday() < 5 for i in range(32 - a)) for a in range(1, 20))


def add_shifts(c, first, **more):
    answer = c.post("/schedules", data={"kind": "shifts", "title": "Work", "rota": "4-4-nights", "first_day": first} | more)
    assert answer.status_code == 302, re.findall(r'class="flash"[^>]*>(.*?)<', answer.text)
    return answer.location


def add_school(c, first, cycle="w1", **more):
    answer = c.post("/schedules", data={"kind": "school", "title": "Leo's school", "cycle": cycle, "first_day": first} | more)
    assert answer.status_code == 302
    return answer.location


def lesson(c, path, title, on, start="08:30", end="09:15", **more):
    return c.post(path.replace("?", "/parts?") if "?" in path else f"{path}/parts", data={"title": title, "day": on, "start_time": start, "end_time": end} | more)


def test_work_shifts(app, client):
    first, mine = soon(app, 0), app.store.schedules
    assert "Add work shifts" in client.get("/schedules").text
    path = add_shifts(client, first, title=" Ward <b>7 ")
    page = client.get(path).text
    assert path == "/schedules/1" and "Ward &lt;b&gt;7" in page and "Next: Day, today, 7 am to 7 pm" in page and page.count('name="shift"') == 16
    day, night = (p["id"] for p in mine.one(1)["parts"])
    assert mine.one(1)["pattern"] == [day] * 4 + [0] * 4 + [night] * 4 + [0] * 4
    # Nights show on the day they start, with their time, and not as a bar across two days.
    found = [e for e, _ in mine.events(first + 8 * DAY, first + 12 * DAY)]
    assert len(found) == 4 and not any(e.is_bar for e in found) and found[0].end - found[0].start == timedelta(hours=12) and found[0].last_day == first + 8 * DAY
    assert [e.first_day for e, _ in mine.events(first + 12 * DAY, first + 13 * DAY)] == [first + 11 * DAY]  # until that morning
    month = client.get(f"/?month={first:%Y-%m}").text
    assert f'href="{path}?' in month and "<b>7 am</b> Ward &lt;b&gt;7: Day" in month
    client.post(f"{path}/pattern", data={"length": "3", "shift": [str(day), "0", "999", str(day)]})
    assert mine.one(1)["pattern"] == [day, 0, 0]
    client.post(f"{path}/pattern", data={"length": "5", "shift": [str(day), str(night)]})
    assert mine.one(1)["pattern"] == [day, night, 0, 0, 0]
    for wrong in "0", "57", "x", "":
        client.post(f"{path}/pattern", data={"length": wrong, "shift": []})
    client.post(f"{path}/parts/{day}", data={"title": "Early", "start_time": "06:00", "end_time": "14:00", "place": "Ward 7"})
    assert mine.one(1)["length"] == 5 and "Early" in client.get(path).text
    client.post(f"{path}/changes", data={"first_day": first + 2 * DAY, "part": str(night), "note": "For Kim"})
    client.post(f"{path}/changes", data={"first_day": first, "last_day": first + DAY, "part": "0"})
    assert [(e.title, e.first_day) for e, _ in mine.events(first, first + 5 * DAY)] == [("Ward <b>7: Night", first + 2 * DAY)]
    client.post(f"{path}/parts/{night}/delete")
    assert mine.one(1)["pattern"] == [day, 0, 0, 0, 0] and len(mine.one(1)["changes"]) == 1
    client.post(f"{path}/changes/2/delete")
    assert len(mine.events(first, first + 5 * DAY)) == 1
    assert client.post(f"{path}/delete").location == "/schedules" and not mine.all() and client.get(path).location == "/schedules"
    with app.store.db() as db:
        assert not db.execute("SELECT COUNT(*) FROM schedule_parts").fetchone()[0] + db.execute("SELECT COUNT(*) FROM schedule_changes").fetchone()[0]


def test_a_week_pattern_starts_on_a_monday(app, client):
    first = soon(app, 0)
    add_shifts(client, first, rota="week")
    worked = {e.first_day.weekday() for e, _ in app.store.schedules.events(first, first + 28 * DAY)}
    assert worked == {0, 1, 2, 3, 4}
    client.post("/schedules/1", data={"title": "Work", "first_day": first + 3 * DAY, "shown": "each", "alert": "-1"})
    assert {e.first_day.weekday() for e, _ in app.store.schedules.events(first, first + 28 * DAY)} == worked


def test_a_school_timetable(app, client):
    first, mine = soon(app, 0), app.store.schedules
    monday = first - first.weekday() * DAY + 7 * DAY
    path = add_school(client, first)
    assert "No lessons yet" in client.get(path).text
    answer = lesson(client, path, "Math", ["0", "2"], place="Room 4")
    assert "at=09:15" in answer.location and 'value="09:15"' in client.get(answer.location).text  # the next one likely starts then
    lesson(client, path, "Art", ["0"], "13:00", "14:30")
    (e, row), = [x for x in mine.events(monday, monday + DAY)]
    assert (e.title, f"{e.start:%H:%M}", f"{e.end:%H:%M}", e.quiet) == ("Leo's school", "08:30", "14:30", False)
    settings = {"title": "Leo's school", "first_day": first, "cycle": "w1", "shown": "each", "alert": "30"}
    client.post(path, data=settings)
    some = [e for e, _ in mine.events(monday, monday + DAY)]
    assert [e.title for e in some] == ["Leo's school: Math", "Leo's school: Art"] and all(e.quiet for e in some)  # seven a day would fill the month
    assert "Leo&#39;s school: Math" not in client.get(f"/?month={monday:%Y-%m}").text
    client.post(path, data=settings | {"shown": "no"})
    assert not mine.events(monday, monday + 7 * DAY)
    client.post(path, data=settings | {"shown": "day", "cycle": "d2"})
    assert "wouldn&#39;t be there" in client.get(path).text and mine.one(1)["length"] == 7  # Wednesday's lesson would get lost
    client.post(path, data=settings | {"shown": "day", "cycle": "d6"})
    titles = [e.title for e, _ in mine.events(first, first + 30 * DAY)]
    assert titles[:2] == ["Leo's school (Day 1)", "Leo's school (Day 3)"]


def test_what_was_typed_stays(app, client):
    first = soon(app, 0)
    for wrong, said in ({"title": " "}, "Give it a name"), ({"first_day": ""}, "day it starts"), ({"until": first - DAY}, "before the first"), ({"rota": "nope"}, "Pick a pattern"), ({"first_day": "0001-01-01"}, "Use a year"):
        page = client.post("/schedules", data={"kind": "shifts", "title": "Zoo", "rota": "4-4", "first_day": first} | wrong).text
        assert said in page and ('value="Zoo"' in page or "title" in wrong)
    path = add_school(client, first)
    for more, said in ({"end": "08:00"}, "ends before it starts"), ({"on": []}, "Pick which days"), ({"on": ["7"]}, "Pick which days"), ({"start": "25:00"}, "starts and ends"):
        page = lesson(client, path, **{"title": "Biology", "on": ["3"]} | more).text
        assert said in page and 'value="Biology"' in page
    page = client.post(f"{path}/changes", data={"first_day": first, "last_day": first - DAY, "note": "Snow"}).text
    assert "before the first one" in page and 'value="Snow"' in page
    assert client.post("/schedules", data={"kind": "x"}).status_code == 400 and client.post(f"{path}/pattern", data={"length": "3"}).status_code == 400
    assert not app.store.schedules.one(1)["parts"] and app.test_client().get("/schedules").location == "/login"


def test_sharing_one(app, client):
    sam, _, _, _ = join(app, client, "sam")
    first = soon(app, 0)
    client.post("/shared", data={"name": "Home"})
    home = app.accounts.shared.of(app.accounts.all()[0]["id"])[0]
    client.post(f"/family/{home['id']}/names", data={"names": "Leo, Mia"})
    path = add_shifts(client, first, rota="24-48")
    client.post(f"{path}/changes", data={"first_day": first + DAY, "part": "1", "note": "Extra"})
    there = client.post(path, data={"title": "Station", "first_day": first, "shown": "each", "alert": "60", "calendar": str(home["id"])}).location
    assert there.endswith(f"?cal={home['id']}") and not app.store.schedules.all()
    moved = app.accounts.shared.store(home).schedules.one(1)
    assert moved["pattern"] == [moved["parts"][0]["id"], 0, 0] and moved["changes"][0]["part"] == moved["parts"][0]["id"] and moved["title"] == "Station"
    leo = next(p["key"] for p in app.accounts.family.people(home) if p["name"] == "Leo")
    client.post(there, data={"title": "Station", "first_day": first, "shown": "each", "alert": "60", "who": [leo, "a999"]})
    assert json.loads(app.accounts.shared.store(home).schedules.one(1)["who"]) == [leo]
    zone = ZoneInfo(home["timezone"])
    columns = app.accounts.family.columns(home, first, first + DAY, zone, first, [])
    assert [c["name"] for c in columns if any("Station" in e.title for e, _ in c["items"])] == ["Leo"]
    assert "Station" in client.get(f"/family?cal={home['id']}&day={first}").text and f'href="{there.split("?")[0]}?' in client.get("/").text
    assert sam.get(there).status_code == 404 and sam.post(there.replace("?", "/delete?")).status_code == 404 and "Station" not in sam.get("/").text + sam.get("/schedules").text


def test_own_shifts_make_someone_busy(app, client):
    """Only for people who turned that on, like the rest of their calendar."""
    first = soon(app, 0)
    client.post("/shared", data={"name": "Home"})
    home = app.accounts.shared.of(1)[0]
    add_shifts(client, first, title="Zanzibar", rota="4-4")
    look = lambda: client.get(f"/family?cal={home['id']}&day={first + DAY}").text
    assert "Zanzibar" not in look() and "Busy" not in look()
    client.post(f"/family/{home['id']}/mine", data={"shows": "busy"})
    assert "Zanzibar" not in look() and "<b>Busy</b>" in look()
    client.post(f"/family/{home['id']}/mine", data={"shows": "all"})
    assert "Zanzibar: Day" in look()


def test_alerts(app, client, monkeypatch):
    NY = ZoneInfo("America/New_York")
    app.store.save_settings(timezone="America/New_York", alert_text="full")
    first = date(2027, 5, 17)
    path = add_shifts(client, first, rota="24-48")
    client.post(path, data={"title": "Station", "first_day": first, "shown": "no", "alert": "60"})
    client.post(f"{path}/changes", data={"first_day": "2027-05-20", "part": "0"})
    when = lambda d, h, m=0: datetime(2027, 5, d, h, m, tzinfo=NY).timestamp()
    due = lambda d: alerts.due([(r, NY) for r in app.store.schedules.alerts(date(2027, 5, d))], NY, when(d, 0), when(d, 23))
    assert [at for at, _ in due(17)] == [when(17, 7)] and not due(18) and not due(20) and len(due(23)) == 1
    words = alerts.message(*due(17)[0], app.store.settings(), NY)
    assert (words["title"], words["body"], words["url"]) == ("Station: On duty", "8 am", "/schedules")
    assert alerts.message(*due(17)[0], app.store.settings() | {"alert_text": "private"}, NY)["title"] == "Reminder"
    sent = []
    monkeypatch.setattr(push, "send", lambda key, phone, words: sent.append(words["title"]) or "sent")
    monkeypatch.setattr(app.accounts, "phones", lambda account=None: [{"id": 1, "account": 1, "checked": when(17, 6, 59)}])
    alerts.send_due(app.accounts, when(17, 7, 1))
    assert sent == ["Station: On duty"]


def test_it_stays_out_of_looking_back(app, client):
    add_shifts(client, soon(app, -40), title="Zanzibar", rota="4-4")
    now = soon(app, 0)
    assert "Zanzibar" not in client.get(f"/year/{now.year}").text + client.get(f"/month?month={now:%Y-%m}").text


@pytest.mark.parametrize("template", ["desk", "month", "week", "today", "agenda", "family"])
def test_night_shifts_fit_every_screen(app, client, template):
    add_shifts(client, soon(app, -9), rota="2-2-3-nights")
    path = add_school(client, soon(app, -9))
    lesson(client, path, "Math", ["0", "1", "2", "3", "4"])
    app.store.save_settings(template=template)
    assert app.test_client().get("/screen.png", headers={"X-Screen-Key": app.accounts.all()[0]["screen_key"]}).status_code == 200


def test_on_paper(app, client):
    first = soon(app, 0)
    add_shifts(client, first, title="Ward")
    path = add_school(client, first, "d6")
    lesson(client, path, "Math", ["0", "5"], place="Room 4")
    count = lambda text: text.count('<section class="sheet"')
    every, one, empty = (client.get(f"/paper/timetable{q}").text for q in ("?fill=1", "?fill=1&of=1", ""))
    assert count(every) == 3 and every.count("Math, Room 4") == 2 and "Day 6" in every and "Night: 7 pm to 7 am" in every  # a page for five days at a time
    assert count(one) == 1 and "Ward" in one and "Math, " not in one and count(empty) == 1 and "Ward" not in empty


def test_searching_and_downloading(app, client):
    sam, _, _, _ = join(app, client, "sam")
    first = soon(app, 0)
    path = add_school(client, first)
    lesson(client, path, "Biology", ["1"], place="Greenhouse")
    client.post(f"{path}/changes", data={"first_day": first, "note": "Snowstorm"})
    add_shifts(client, first, rota="two-weeks")
    find = lambda c, words: c.post("/search", data={"words": words}).text
    for words, place in ("leo's", ""), ("greenhouse", "#part-1"), ("snowstorm", "#changes"):
        assert f'href="{path}{place}"' in find(client, words) and path not in find(sam, words)
    found = save(client)
    part, change = sheet(found, "Shifts and lessons.csv")[0], sheet(found, "Days off and swaps.csv")[0]
    assert (part["On"], part["Name"], part["Place"]) == ("Leo's school", "Biology", "Greenhouse") and (change["Instead"], change["Note"]) == ("Off", "Snowstorm")
    work = next(r for r in sheet(found, "Shifts and timetables.csv") if r["Name"] == "Work")
    assert work["Shift on each day"].count("Day") == work["Shift on each day"].count("Night") == 5
