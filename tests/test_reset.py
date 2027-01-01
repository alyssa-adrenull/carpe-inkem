"""The monthly reset."""
import re
from datetime import date, timedelta

import pytest

from carpeinkem import resets as reset
from carpeinkem.server import create_app


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.all()[0])
    app.store.save_settings(timezone="UTC", confetti=False)
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    c.post("/login", data={"password": "pw"})
    return c


@pytest.fixture
def now(client):
    """Today, as the site has it."""
    return date.fromisoformat(re.search(r'type="date" name="day" value="([^"]+)"', client.get("/wins").text)[1])


def picks(client, **more):
    """The form as it is on the page, with a choice for some to-dos."""
    page = client.get("/reset").text
    return dict(re.findall(r'name="(was-[^"]+)" value="([^"]+)"', page)) | {k.replace("_", "-"): v for k, v in more.items()}


def test_which_month():
    assert [reset.month_for(date(2026, 12, d)) for d in (1, 14, 15, 31)] == [date(2026, 12, 1)] * 2 + [date(2027, 1, 1)] * 2
    assert [d for d in range(1, 32) if reset.is_time(date(2027, 1, d))] == [1, 2, 3, 4, 5, 29, 30, 31]
    assert reset.is_time(date(2027, 2, 26)) and not reset.is_time(date(2027, 2, 25))


def test_move_schedule_and_drop(app, client, now):
    month, mine = reset.month_for(now), app.store.lists
    for title in "Taxes", "Dentist <b>", "Old idea", "Later":
        mine.add_todo(title, 0)
    mine.add_todo("Bins", 7)
    mine.add_todo("Finished", 0)
    mine.tick(6, True, now)
    page = client.get("/reset").text
    assert "Dentist &lt;b&gt;" in page and "Bins" not in page and "Finished" not in page and page.count("<fieldset") == 4
    day = now + timedelta(3)
    client.post("/reset", data=picks(client, do_1="move", do_2="day", day_2=str(day), do_3="drop", focus="  Slow   mornings "))
    assert [t["title"] for t in mine.todos(now)] == ["Taxes", "Later", "Bins", "Finished"]
    [event] = app.store.own_rows()
    assert (event["title"], event["first_day"], event["last_day"], event["start_time"]) == ("Dentist <b>", str(day), str(day), None)
    page = client.get("/reset").text
    assert "1 moved to" in page and "1 still to go through" in page and page.count("<fieldset") == 1 and 'value="Slow mornings"' in page
    assert "Slow mornings" in client.get(f"/?month={month:%Y-%m}").text and "Slow mornings" not in client.get(f"/?month={month - timedelta(1):%Y-%m}").text
    client.post("/reset", data=picks(client, do_4="move", focus="Slow mornings"))
    assert "been through all" in client.get("/reset").text


def test_moved_again_the_month_after(app, client, now):
    mine = app.store.lists
    mine.add_todo("Taxes", 0)
    for month in "2020-01", "2020-01", "2020-02":
        mine.move_todo(1, month)
    assert "Moved twice before" in client.get("/reset").text
    mine.remove("todos", 1)
    mine.add_todo("Another", 0)  # it gets the same number
    assert "before" not in re.search(r'<ul class="left">.*?</ul>', client.get("/reset").text, re.S)[0]


def test_what_changed_since_is_left_alone(app, client, now):
    mine = app.store.lists
    mine.add_todo("Taxes", 0)
    form = picks(client, do_1="drop")
    mine.remove("todos", 1)
    mine.add_todo("Important", 0)
    client.post("/reset", data=form)
    assert [t["title"] for t in mine.todos(now)] == ["Important"]


def test_a_wrong_day_saves_nothing_and_keeps_the_form(app, client, now):
    mine = app.store.lists
    mine.add_todo("Taxes", 0)
    mine.add_todo("Dentist", 0)
    for wrong in "", "soon", str(now - timedelta(1)), "9999-01-01":
        page = client.post("/reset", data=picks(client, do_1="drop", do_2="day", day_2=wrong, focus="Rest")).text
        assert "Nothing is saved yet" in page and 'value="Rest"' in page and 'value="drop" checked' in page
    assert len(mine.todos(now)) == 2 and not app.store.own_rows() and not app.store.resets.all()


def test_shared_ones(app, client, now):
    client.post("/shared", data={"name": "Home"})
    client.post("/widgets/todos", data={"title": "Fix the gate", "every": "0", "calendar": "1"})
    assert "Home, for everyone on it" in client.get("/reset").text
    client.post("/reset", data=picks(client, **{"do-1-1": "day", "day-1-1": str(now)}))
    shared = app.accounts.shared.store({"id": 1})
    assert [r["title"] for r in shared.own_rows()] == ["Fix the gate"] and not shared.lists.todos(now) and not app.store.own_rows()


def test_the_calendar_brings_it_up(app, client, now):
    class Two:
        def todos(self, today):
            return [{"open": True, "every": 0, "moved": m} for m in ("", "2027-01")]

    class Nothing:
        def todos(self, today):
            return []

    resets, end = app.store.resets, date(2026, 12, 31)
    assert resets.due(Two(), end) == {"month": date(2027, 1, 1), "left": 1} and not resets.due(Two(), date(2026, 12, 20))
    assert not resets.due(Nothing(), end)  # they've never used it
    resets.save(date(2026, 12, 1), "Rest")
    assert resets.due(Nothing(), end)["left"] == 0
    client.post("/reset/skip")
    assert resets.all()[reset.month_for(now)] == ""
    resets.save(date(2027, 1, 1), "")
    assert not resets.due(Two(), end) and not resets.due(Two(), date(2027, 1, 2))
    client.post("/reset/2026-12/remove")
    client.post("/reset/nope/remove")
    assert not any(resets.all().values())


def test_the_focus_shows_nowhere_else(app, client, now):
    """The privacy page promises it."""
    client.post("/shared", data={"name": "Home"})
    picture = client.get("/screen.png").data
    app.store.resets.save(now, "Zanzibar")
    app.store.resets.save(reset.month_for(now), "Zanzibar")
    pages = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments}
    assert {p for p in pages if b"Zanzibar" in client.get(p).data} == {"/", "/reset"}
    assert client.get("/screen.png").data == picture
    assert "Zanzibar" in client.get("/paper/reset?fill=1").text and "Zanzibar" not in client.get("/paper/reset").text
    assert app.test_client().get("/reset").location == "/login"


def test_paper_has_the_todos_once(app, client, now):
    app.store.lists.add_todo("Zanzibar", 0)
    assert client.get("/paper/reset?fill=1&count=3").text.count("Zanzibar") == 1


def test_an_older_file_gets_the_new_columns(app, tmp_path):
    with app.store.db() as db:
        db.execute("DROP TABLE todos")
        db.execute("CREATE TABLE todos (id INTEGER PRIMARY KEY, title TEXT NOT NULL, every INTEGER NOT NULL DEFAULT 0, done TEXT NOT NULL DEFAULT '')")
        db.execute("INSERT INTO todos (title) VALUES ('Taxes')")
    app.store._upgrade()
    assert app.store.lists.todos(date.today())[0]["moves"] == 0


def test_goals_check_in(app, client, now):
    year, mine = reset.month_for(now).year, app.store.goals
    assert f"goals for {year}" in client.get("/reset").text
    mine.add(year, "Run a <b>race</b>", steps=["Buy shoes", "Run a mile", "Sign up", "Rest"])
    mine.add(year - 1, "Last year's")
    mine.reach(mine.add(year, "Reached one"), now)
    page = client.get("/reset").text
    assert "Run a &lt;b&gt;race" in page and "0 of 4 steps" in page and "Sign up" in page and "Rest" not in page
    assert "Last year&#39;s" not in page and "Reached one" not in page
    client.post("/reset", data={"step-1": "1", "step-99": "1", "focus": ""})
    [goal] = mine.for_year(year, unfinished=True)
    assert [s["done"] for s in goal["steps"]] == [now, None, None, None] and "1 goal step done" in client.get("/reset").text
    assert ": Run a mile" in client.get("/paper/reset?fill=1").text and "Run a mile" not in client.get("/paper/reset").text
    assert 'href="/reset"' in client.get(f"/goals?year={year}").text


def test_someday(app, client, now):
    client.post("/shared", data={"name": "Home"})
    app.store.lists.add_todo("Learn the ukulele", 0)
    client.post("/widgets/todos", data={"title": "Fix the gate", "every": "0", "calendar": "1"})
    assert client.get("/reset").text.count('value="someday"') == 1  # not for the shared one
    client.post("/reset", data=picks(client, **{"do-1": "someday", "do-1-1": "someday"}))
    assert [i["title"] for i in app.store.someday.all()] == ["Learn the ukulele"]
    left = app.store.lists.todos(now) + app.accounts.shared.store({"id": 1}).lists.todos(now)
    assert [t["title"] for t in left] == ["Fix the gate"] and "1 on your someday list" in client.get("/reset").text
