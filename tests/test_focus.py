"""The focus timer, and where the week went."""
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from carpeinkem import alerts, focus
from test_carpeinkem import PHONE, app, client, household, sent  # noqa: F401

START = datetime(2027, 5, 12, 10, tzinfo=timezone.utc).timestamp()  # a Wednesday


@pytest.fixture
def at(app, monkeypatch):
    """Sets the time, in minutes after START."""
    app.store.save_settings(timezone="UTC")
    now = [START]
    monkeypatch.setattr(focus, "clock", SimpleNamespace(time=lambda: now[0]))

    class Then(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromtimestamp(now[0], tz)
    monkeypatch.setattr("carpeinkem.server.datetime", Then)
    return lambda minutes: now.__setitem__(0, START + minutes * 60)


def saved(app):
    return [(t["title"], t["minutes"], str(t["day"])) for t in app.store.focus.between(date(2000, 1, 1), date(2100, 1, 1))]


def test_a_todo_from_start_to_checked_off(app, client, at):
    app.store.lists.add_todo("Do the <b>taxes", 0)
    assert "Start on Do the &lt;b&gt;taxes" in client.get("/focus").text
    client.post("/focus", data={"todo": "1", "minutes": "25", "title": "", "sound": "on"})
    at(10)
    page = client.get("/focus").text
    assert 'data-left="900.0"' in page and "15:00" in page and 'data-sound="1"' in page
    client.post("/focus/1/pause")
    at(40)
    client.post("/focus/1/pause")  # again changes nothing
    assert "Paused" in (page := client.get("/focus").text) and "15:00" in page
    client.post("/focus/1/resume")
    at(54)
    assert 'data-left="60.0"' in client.get("/focus").text and saved(app) == []
    at(500)  # nobody looked when it ran out
    assert client.get("/focus").location == "/focus?done=1"
    page = client.get("/focus?done=1").text
    assert "Time&#39;s up!" in page or "Time's up!" in page
    assert "25 min on Do the &lt;b&gt;taxes" in page and "Check it off" in page
    assert saved(app) == [("Do the <b>taxes", 25, "2027-05-12")]
    assert client.post("/widgets/todos/1", data={"done": "1", "back": "focus"}).location == "/focus"
    assert not app.store.lists.todos(date(2027, 5, 12))[0]["open"] and "Check it off" not in client.get("/focus?done=1").text


def test_finishing_early_and_going_on(app, client, at):
    client.post("/focus", data={"title": " Write  a letter ", "minutes": "own", "own": "50"})
    assert app.store.settings()["focus_length"] == 50 and not app.store.settings()["focus_sound"]
    at(7.4)
    assert client.post("/focus/1/finish").location == client.post("/focus/1/finish").location == "/focus?done=1"
    assert saved(app) == [("Write a letter", 7, "2027-05-12")] and "Nicely done" in client.get("/focus?done=1").text
    client.post("/focus", data={"more": "1", "minutes": "5"})
    at(7.9)
    client.post("/focus/2/finish")
    assert "less than a minute" in client.get("/focus").text and len(saved(app)) == 1
    client.post("/focus", data={"more": "1", "minutes": "0"})  # no end
    at(9)
    client.post("/focus", data={"title": "Something else", "minutes": "15"})  # the one that's on is saved first
    assert len(saved(app)) == 1 or saved(app)[0][1] == 1
    client.post("/focus", data={"title": "Forgotten", "minutes": "0"})
    at(5000)
    client.get("/focus")
    assert saved(app)[0] == ("Forgotten", focus.LONGEST, "2027-05-12")


def test_a_paused_one_from_another_day_is_saved(app, client, at):
    client.post("/focus", data={"title": "Read", "minutes": "45"})
    at(20)
    client.post("/focus/1/pause")
    at(20 + 24 * 60)
    assert "Paused" not in client.get("/focus").text and saved(app) == [("Read", 20, "2027-05-12")]


def test_wrong_input(app, client, at):
    for wrong in ({"title": " ", "minutes": "25"}, {"title": "x", "minutes": "own", "own": "0"}, {"title": "x", "minutes": "241"}, {"title": "x", "minutes": "-1"}, {"title": "x"},
                  {"todo": "9", "minutes": "25"}, {"more": "9", "minutes": "5"}, {"more": "x", "minutes": "5"}):
        client.post("/focus", data=wrong)
        page = client.get("/focus").text
        assert 'class="flash"' in page and 'id="on"' not in page, wrong
    for path in ("/focus?week=x", "/focus?week=0001-01-01", "/focus?week=9999-12-31", "/focus?done=7", "/focus?done=x"):
        assert client.get(path).status_code == 200
    assert client.post("/focus/9/finish").status_code == client.post("/focus/9/pause").status_code == 302


def test_where_the_week_went(app, client, at):
    mine = app.store.focus
    for title, minutes, day in (("Taxes", 50, 10), ("taxes", 25, 12), ("Garden", 30, 12), ("Old", 90, 5)):
        mine.start(title, "", 0, START, date(2027, 5, day))
        mine.finish(mine.now(START, date(2027, 5, day))[0]["id"], START + minutes * 60)
    assert [(t["title"], t["minutes"], t["times"]) for t in focus.by_title(mine.between(date(2027, 5, 9), date(2027, 5, 16)))] == [("taxes", 75, 2), ("Garden", 30, 1)]
    page = client.get("/focus").text
    assert "1 h 45 min" in page and "1 h 15 min" in page and "May 9 to 15" in page and ">Old<" not in page
    page = client.get("/focus?week=2027-05-05").text
    assert "1 h 30 min" in page and "May 2 to 8" in page and "The week after" in page and "The week before" not in page
    assert client.post("/focus/1/change", data={"title": "Tax forms", "minutes": "40", "week": ""}).location == "/focus#week"
    assert client.post("/focus/4/delete", data={"week": "2027-05-02"}).location == "/focus?week=2027-05-02#week"
    client.post("/focus/2/change", data={"title": "x", "minutes": "0"})
    assert saved(app) == [("Garden", 30, "2027-05-12"), ("taxes", 25, "2027-05-12"), ("Tax forms", 40, "2027-05-10")]


def test_the_phone_says_when_time_is_up(app, client, at, sent):
    client.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()

    def alerted(minutes):
        sent.clear()
        app.accounts.checked(phone["id"], START + minutes * 60 - 60)
        alerts.send_due(app.accounts, START + minutes * 60)
        return [(m["title"], m["body"], m["url"]) for _, m in sent]

    client.post("/focus", data={"title": "Taxes", "minutes": "25"})
    assert alerted(24) == [] == alerted(27)
    assert alerted(25.5) == [("Time's up", "Your 25 min timer is done.", "/focus?done=1")]
    app.store.save_settings(alert_text="full")
    assert alerted(25.5)[0][1] == "25 min on Taxes."
    at(5)
    client.post("/focus/1/pause")
    assert alerted(25.5) == []
    at(10)
    client.post("/focus/1/resume")
    assert alerted(25.5) == [] and len(alerted(30)) == 1
    at(30)
    client.get("/focus")  # the page was open, so it's saved already
    assert alerted(30) == []


def test_only_its_owner_sees_it(app, client, household):
    """The privacy page promises it, also for a to-do on a shared calendar."""
    sam = household[0]
    client.post("/widgets/todos", data={"title": "Bins", "every": "7", "calendar": "1"})
    client.post("/focus", data={"todo": "1-1", "minutes": "25"})
    assert 'id="on"' in client.get("/focus").text and 'id="on"' not in sam.get("/focus").text
    app.store.focus.start("Zanzibar", "", 25, START, datetime.now(timezone.utc).date())
    app.store.focus.finish(2, START + 600)
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/focus"}
    for c, paths in ((client, others), (sam, others | {"/focus"})):
        assert not [path for path in paths if b"Zanzibar" in c.get(path).data]
    assert "Zanzibar" in client.get("/focus").text and app.test_client().get("/focus").location == "/login"
