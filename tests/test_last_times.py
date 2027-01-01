from datetime import date, datetime, timedelta, timezone

import pytest

from carpeinkem.last_times import ago, usual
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


def today():
    return datetime.now(timezone.utc).date()


def test_how_long_ago():
    now = date(2026, 3, 31)
    said = {now + timedelta(1): "today", now: "today", date(2026, 3, 30): "yesterday", date(2026, 3, 29): "2 days ago", date(2026, 3, 1): "30 days ago",
            date(2026, 2, 28): "1 month ago", date(2025, 4, 1): "11 months ago", date(2025, 3, 31): "1 year ago", date(2024, 1, 5): "2 years and 2 months ago"}
    assert {day: ago(day, now) for day in said} == said


def test_how_often():
    days = lambda *gaps: [date(2026, 12, 31) - timedelta(sum(gaps[:i])) for i in range(len(gaps) + 1)]
    assert usual([]) == usual(days(14)) == ""
    assert usual(days(1, 1)) == "every day" and usual(days(14, 13, 90)) == "every 14 days"  # one long gap doesn't count for much
    assert usual(days(91, 92)) == "every 3 months" and usual(days(730, 731)) == "every 2 years"


def test_keeping_track(app, client):
    now, mine = today(), app.store.last_times
    saved = lambda: [(t["title"], t["days"]) for t in mine.all()]
    assert "Nothing yet" in client.get("/last").text
    assert client.post("/last", data={"title": " changed  the <b>sheets</b> ", "day": now - timedelta(12)}).location == "/last#last-1"
    client.post("/last", data={"title": "called Grandma", "day": now - timedelta(20)})
    client.post("/last", data={"title": "got a haircut", "day": ""})
    assert [t for t, _ in saved()] == ["called Grandma", "changed the <b>sheets</b>", "got a haircut"]  # the longest ago first
    page = client.get("/last").text
    assert "12 days ago" in page and "the &lt;b&gt;sheets" in page and "No date yet" in page

    client.post("/last/2/days", data={"done": "1"})
    client.post("/last/2/days", data={"done": "1"})  # twice in a day is once
    assert dict(saved())["called Grandma"] == [now, now - timedelta(20)] and "Done ✓" in client.get("/last").text
    client.post("/last/2/days", data={"done": "0", "day": now})
    assert dict(saved())["called Grandma"] == [now - timedelta(20)]
    client.post("/last", data={"title": "Called grandma", "day": now - timedelta(1)})  # one they already have
    assert len(saved()) == 3 and dict(saved())["called Grandma"] == [now - timedelta(1), now - timedelta(20)]

    assert client.post("/last/2/days", data={"done": "1", "day": now - timedelta(39), "editing": "1"}).location == "/last?open=2#last-2"
    page = client.get("/last?open=2").text
    assert "usually every 19 days" in page or "usually every 18 days" in page or "usually every 20 days" in page
    assert page.count("<details open>") == 1
    client.post("/last/2", data={"title": "called Nana"})
    assert "called Nana" in dict(saved())
    before = saved()
    for path, wrong in (("", {"title": " "}), ("", {"title": "x", "day": now + timedelta(1)}), ("", {"title": "x", "day": "soon"}), ("", {"title": "x", "day": "1969-12-31"}),
                        ("/2", {"title": "Got a haircut"}), ("/9", {"title": "x"}), ("/9/days", {"done": "1"}), ("/2/days", {"done": "1", "day": now + timedelta(1)})):
        client.post("/last" + path, data=wrong)
        assert 'class="flash"' in client.get("/last").text and saved() == before
    client.post("/last/2/delete")
    client.post("/last", data={"title": "swam"})
    assert dict(saved())["swam"] == [] and "called Nana" not in dict(saved())


def test_it_shows_nowhere_else(app, client):
    """The privacy page promises it."""
    app.store.save_settings(widgets={"on": [["todos", "beside"], ["past", "beside"]], "side": "right"})
    client.post("/shared", data={"name": "Home"})
    picture = client.get("/screen.png").data
    client.post("/last", data={"title": "Zanzibar", "day": today()})
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/last"}
    assert {"/", "/print", "/family", "/widgets", "/year"} <= others and "Zanzibar" in client.get("/last").text
    assert not [path for path in others if b"Zanzibar" in client.get(path).data]
    assert client.get("/screen.png").data == picture
    assert app.test_client().get("/last").location == "/login"
    assert "Zanzibar" not in client.get("/paper/last").text and "Zanzibar" in client.get("/paper/last?fill=1").text
