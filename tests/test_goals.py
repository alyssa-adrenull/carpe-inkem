"""Goals for the year, broken into steps."""
import re
from datetime import date

import pytest

from carpeinkem import goals, server
from carpeinkem.server import create_app


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.all()[0])
    app.store.save_settings(timezone="UTC")
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    c.post("/login", data={"password": "pw"})
    return c


@pytest.fixture
def on(monkeypatch):
    """Makes it another day for the site."""
    def change(day: date):
        class Clock(server.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(day.year, day.month, day.day, 12, tzinfo=tz)
        monkeypatch.setattr(server, "datetime", Clock)
    return change


def add(client, title="Learn to swim", **more):
    return client.post("/goals", data={"title": title} | more)


def test_next_year_on_new_years_eve(app, client, on):
    on(date(2026, 12, 31))
    page = client.get("/goals").text
    assert "Goals <span>for 2027" in page and 'name="year" value="2027"' in page
    assert "Goals</h2>" not in page and "for 2027" in client.get("/paper/goals").text
    assert add(client, " Learn  to <b>swim</b> ", year=2027, why="The lake", steps="Find a class\n\n  Buy   goggles \n").location == "/goals?year=2027#goal-1"
    [goal] = app.store.goals.for_year(2027)
    assert (goal["title"], goal["why"], [s["title"] for s in goal["steps"]], goal["done"]) == ("Learn to <b>swim</b>", "The lake", ["Find a class", "Buy goggles"], None)
    page = client.get("/goals").text
    assert "Learn to &lt;b&gt;swim" in page and "0 of 2 steps done" in page and "Move to" not in page
    # A goal for this year that isn't finished comes first, and can move on.
    add(client, "Run a mile", year=2026)
    page = client.get("/goals").text
    assert "Goals <span>for 2026" in page and "Move to 2027" in page and 'href="/goals?year=2027"' in page
    assert client.post("/goals/2/move").location == "/goals?year=2027#goal-2"
    assert len(app.store.goals.for_year(2027)) == 2 and not app.store.goals.for_year(2026)
    client.post("/goals/2/move")
    assert "there anymore" in client.get("/goals").text and app.store.goals.year_of(2) == 2027
    on(date(2027, 1, 1))
    assert "Goals <span>for 2027" in client.get("/goals").text


def test_which_year(app, on):
    mine = app.store.goals
    assert [goals.usual_year(mine, date(2026, m, 1)) for m in (1, 11, 12)] == [2026, 2026, 2027]
    assert [goals.moves_to(y, date(2026, 12, 1)) for y in (2024, 2025, 2026, 2027)] == [2026, 2026, 2027, None]
    assert goals.moves_to(2026, date(2026, 6, 1)) is None


def test_steps_and_reaching_it(app, client, on):
    on(date(2027, 3, 9))
    add(client, steps="One\nTwo")
    assert client.post("/goals/steps/1", data={"done": "1"}).location == "/goals?year=2027#goal-1"
    page = client.get("/goals").text
    assert "1 of 2 steps done" in page and 'data-burst="goal-step/1"' in page and page.count('aria-pressed="true"') == 1
    assert app.store.goals.for_year(2027)[0]["steps"][0]["done"] == date(2027, 3, 9)
    client.post("/goals/steps/1", data={"done": "0"})
    client.post("/goals/steps/2")
    assert "0 of 2 steps done" in client.get("/goals").text
    client.post("/goals/1/steps", data={"steps": "Three"})
    client.post("/goals/1", data={"title": "Swim", "why": "", "step-1": "First", "step-2": " ", "step-x": "?", "step-99": "Not mine"})
    [goal] = app.store.goals.for_year(2027)
    assert goal["title"] == "Swim" and [s["title"] for s in goal["steps"]] == ["First", "Three"]
    client.post("/goals/1/reached", data={"done": "1"})
    page = client.get("/goals").text
    assert "Reached on March 9" in page and 'data-words="You did it! Swim. New badge: Goal!"' in page and "Another step" not in page
    assert 'data-words=""' in client.get("/goals").text  # just once
    assert not app.store.goals.for_year(2027, unfinished=True)
    add(client, "Read more")
    review = client.get("/year/2027").text
    assert "You reached 1 of 2 goals so far" in review and "Swim</b>" in review and "Read more" not in review
    client.post("/goals/1/reached", data={"done": "0"})
    assert len(app.store.goals.for_year(2027, unfinished=True)) == 2
    client.post("/goals/1/delete")
    assert app.store.goals.goal_of(1) is None and app.store.goals.year_of(1) is None


def test_what_cant_be_saved(app, client, on):
    on(date(2027, 3, 9))
    says = lambda: re.search(r'class="flash" role="alert">([^<]+)', client.get("/goals").text)[1]
    add(client, "  ")
    assert says() == "Write what the goal is."
    for path in "/goals/7", "/goals/7/steps", "/goals/7/reached", "/goals/7/move", "/goals/steps/7":
        assert client.post(path, data={"title": "x", "steps": "x"}).location == "/goals"
        assert "there anymore" in says()
    assert add(client, year=2026).status_code == add(client, year=2029).status_code == 400
    assert client.get("/goals?year=2029").status_code == client.get("/goals?year=1900").status_code == 404
    add(client, steps="\n".join("x" * (goals.MOST_STEPS + 1)))
    assert "room for 40 steps" in says() and not app.store.goals.for_year(2027)  # nothing is half saved
    for i in range(goals.MOST + 1):
        add(client, f"Goal {i}")
    assert "all there's room for" in says().replace("&#39;", "'") and len(app.store.goals.for_year(2027)) == goals.MOST


def test_paper(app, client, on):
    on(date(2027, 3, 9))
    for i in range(4):
        add(client, f"Goal {i}", why="Because", steps="Zanzibar")
    client.post("/goals/steps/1", data={"done": "1"})
    empty, saved = client.get("/paper/goals").text, client.get("/paper/goals?fill=1").text
    assert "Zanzibar" not in empty and empty.count('class="sheet"') == 1 and empty.count('class="one-goal"') == 3
    assert saved.count('class="sheet"') == 2 and saved.count("Zanzibar") == 4 and saved.count('<i class="yes">') == 1
    assert "Zanzibar" not in client.get("/paper/goals?fill=1&day=2026-01-01").text


def test_they_show_nowhere_else(app, client):
    """The privacy page promises it. The year in review only names the ones that were reached."""
    client.post("/shared", data={"name": "Home"})
    picture = client.get("/screen.png").data
    year = server.date.today().year
    add(client, "Zanzibar", year=year, steps="Zanzibar")
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/goals", "/reset", "/journal"}
    assert "Zanzibar" in client.get(f"/goals?year={year}").text
    assert not [path for path in (*others, f"/year/{year}") if b"Zanzibar" in client.get(path).data]
    assert client.get("/screen.png").data == picture
    path = re.search(r'value="http://localhost(/join/[^"]+)"', client.post("/people/invite").text)[1]
    kim = app.test_client()
    kim.post(path, data={"name": "kim", "password": "long enough", "again": "long enough"})
    assert "Zanzibar" not in kim.get(f"/goals?year={year}").text
    kim.post("/goals/1/delete")
    assert app.store.goals.year_of(1) == year
    assert app.test_client().get("/goals").location == "/login"
