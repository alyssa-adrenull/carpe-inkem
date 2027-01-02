"""Pages to print and fill in by hand."""
import re
from datetime import date, timedelta

import pytest

from carpeinkem.paper import MOST, PAGES, step
from carpeinkem.server import create_app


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


def sheets(c, name, **query):
    page = c.get(f"/paper/{name}", query_string=query)
    assert page.status_code == 200
    return re.findall(r'<section class="sheet".*?(?=<section class="sheet"|<script>)', page.text, re.S)


@pytest.mark.parametrize("name", PAGES)
def test_every_page(app, client, name):
    assert app.test_client().get(f"/paper/{name}").location == "/login"
    assert f'href="/paper/{name}"' in client.get("/paper").text
    for query in {}, {"fill": 1}, {"paper": "a5", "holes": "yes", "count": 2}, {"count": 999}, {"count": -1}, {"day": "2100-12-31", "count": 5}, {"day": "nope", "count": "x", "paper": "x"}:
        found = sheets(client, name, **query)
        assert 1 <= len(found) <= max(MOST.values())
    assert client.get("/paper/nope").status_code == 404


def fill_in(store, day):
    store.journal.save(day, "Zanzibar <b>", "")
    store.small_wins.add(day, "Zanzibar")
    store.routines.add("morning", ["Zanzibar"])
    store.shelf.add({"kind": "book", "title": "Zanzibar", "who": "", "day": str(day), "stars": 4, "note": ""})
    store.lists.add_habit("Zanzibar")
    store.last_times.add("Zanzibar", day)
    store.lists.add_todo("Zanzibar", 0)
    store.someday.add("Zanzibar")
    store.lists.add_groceries(["Zanzibar"])
    store.care.save_care({"title": "Food", "note": "", "repeat": "daily", "step": 1, "times": [], "next": day, "until": None, "alert": -1}, day, store.care.add_pet("cat", "Zanzibar", ""))
    store.lists.save_meal("Zanzibar", ["Salt"])
    store.lists.save_dinners({day: "Zanzibar"}, day)
    store.collections.add("Places", True, [{"title": "Zanzibar"}])
    store.savings.add("Zanzibar", 50000, "$#", None, 0, day)
    trip = store.trip_plans.add({"title": "Away", "first_day": day, "last_day": day, "note": "", "shown": 0}, ["Zanzibar"])
    store.trip_plans.put(trip, "plans", [{"title": "Zanzibar", "day": day, "time": "", "note": ""}])
    store.schedules.add({"kind": "shifts", "title": "Zanzibar", "first_day": day, "until": None, "length": 1, "pattern": [0], "shown": "no"})
    store.add_big_days([("birthday", "Zanzibar", 0, day.month, day.day, 0)])


def test_saved_things_only_show_when_asked_for(app, client):
    day = date.fromisoformat(re.search(r'name="day" value="([^"]+)"', client.get("/paper/day").text)[1])
    fill_in(app.store, day)
    client.post("/reminders", data={"title": "Zanzibar", "reminder": "doctor", "repeat": "none", "first_day": str(day), "times": ""})
    client.post("/bills", data={"kind": "subscription", "title": "Zanzibar", "first_day": str(day), "amount": "5", "repeat": "monthly", "ahead": "7"})
    named = {"day", "week", "reset", "journal", "wins", "shelf", "bookshelf", "habits", "routines", "todos", "someday", "last", "pets", "dinners", "meals", "reminders", "bigdays", "bills", "savings", "trip", "packing", "collection", "timetable"}
    client.get("/")  # shows any message
    assert not [name for name in PAGES if "Zanzibar" in client.get(f"/paper/{name}").text]
    assert {name for name in PAGES if "Zanzibar" in client.get(f"/paper/{name}?fill=1").text} == named
    assert "Zanzibar &lt;b&gt;" in client.get("/paper/journal?fill=1").text
    other = client.get(f"/paper/journal?fill=1&day={day - timedelta(400)}").text
    assert "Zanzibar" not in other


def test_nobody_else_gets_them(app, client):
    fill_in(app.store, date.today())
    path = re.search(r'value="http://localhost(/join/[^"]+)"', client.post("/people/invite").text)[1]
    kim = app.test_client()
    assert kim.post(path, data={"name": "kim", "password": "long enough", "again": "long enough"}).location == "/"
    assert not [name for name in PAGES if "Zanzibar" in kim.get(f"/paper/{name}?fill=1").text]


def test_period_page_is_always_empty(client):
    text = client.get("/paper/periods?fill=1").text
    assert 'name="fill"' not in text and "This one is always empty" in text
    assert client.get("/paper/periods").text.count("<td") == client.get("/paper/periods?fill=1").text.count("<td") == 12 * 31


def test_year_in_color(app, client):
    app.store.save_settings(mood_palette="bright")
    app.store.moods.pick(date(2026, 3, 9), "green")
    marked = 'style="background:var(--m-green);border-color:var(--m-green)"'
    empty, saved = (client.get(f"/paper/moods?day=2026-12-31&fill={i}").text for i in ("", "1"))
    assert empty.count(marked) == 1 and saved.count(marked) == 2 and "--m-green: #1fbf5c" in empty  # one is the key


def test_checkin_answers(app, client):
    assert "1 is badly" in client.get("/paper/checkin").text  # also for someone who doesn't use them
    app.store.save_settings(checkin="day", checkin_asks=["sleep", "people"])
    app.store.checkins.save("day", date(2026, 12, 9), {"sleep": "4"})
    row = lambda text: re.search(r"<tr><td[^>]*>Wed 9</td><td[^>]*>(\d?)</td><td[^>]*>(\d?)</td></tr>", text).groups()
    assert row(client.get("/paper/checkin?day=2026-12-31&fill=1").text) == ("4", "")
    assert row(client.get("/paper/checkin?day=2026-12-31").text) == ("", "")
    # Once a week, a page has the weeks of three months, wherever in the week it was done.
    app.store.save_settings(checkin="week")
    app.store.checkins.save("week", date(2026, 12, 9), {"sleep": "2"})
    text = client.get("/paper/checkin?day=2026-12-31&fill=1").text
    assert re.search(r"<tr><td[^>]*>Dec 6</td><td[^>]*>2</td>", text) and "December to February 2027" in text and "day=2027-03-01" in text


def test_many_habits_take_more_pages(app, client):
    for i in range(9):
        app.store.lists.add_habit(f"Habit {i}")
    first, second = sheets(client, "habits", fill=1)
    assert "Habit 6" in first and "Habit 7" not in first and "Habit 8" in second


def test_guest_list(app, client):
    soon = (date.today() + timedelta(9)).isoformat()
    client.post("/events", data={"title": "Garden party", "first_day": soon, "last_day": soon, "all_day": "1", "repeat": "none", "location": "The yard"})
    event = app.store.own_rows()[0]["id"]
    client.post(f"/events/{event}/invite", data={"host": "Aly", "note": ""})
    party = next(r.rule for r in app.url_map.iter_rules() if r.endpoint == "party_page")
    page = client.post(party.replace("<int:event_id>", str(event)), data={"host": "Aly", "note": ""}, follow_redirects=True).text
    link = re.search(r'value="http://localhost(/party/[^"]+)"', page)[1]
    app.test_client().post(link, data={"name": "Robin", "answer": "yes", "people": "3", "words": "Bringing pie"})
    [text] = sheets(client, "guests", fill=1)
    assert "Garden party" in text and "The yard" in text and "Robin" in text and ">3<" in text and "Bringing pie" in text
    assert "Robin" not in client.get("/paper/guests").text


def test_paper_is_remembered(client):
    assert "size: 5.83in 8.27in; margin: 0.45in 0.45in 0.45in 0.9in" in client.get("/paper/day?paper=a5&holes=yes").text
    assert "size: 5.83in 8.27in" in client.get("/paper/wins").text
    assert "size: 8.27in 5.83in" in client.get("/print").text  # the month keeps its own shape
    assert "0.9in" in client.get("/paper/wins").text  # and doesn't forget the holes


def test_steps():
    assert step("month", date(2026, 12, 1), 1) == date(2027, 1, 1) and step("month", date(2026, 1, 1), -1) == date(2025, 12, 1)
    assert step("quarter", date(2026, 11, 1), 1) == date(2027, 2, 1) and step("week", date(2026, 12, 27), 2) == date(2027, 1, 10)
