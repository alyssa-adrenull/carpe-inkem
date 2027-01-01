"""A habit's Open button, and the nudge while it isn't ticked."""
from datetime import date

import pytest

from carpeinkem import alerts, habits
from test_carpeinkem import PHONE, app, at, client, sent  # noqa: F401

DAY = date(2027, 5, 12)


def add(c, name="Spanish", to="", **more):
    c.post(f"/widgets/habits{to}", data={"name": name} | more)


def test_an_open_button(app, client):
    add(client, opens="duolingo")
    add(client, "Blog", opens="blog.example.com/new")
    add(client, "Walk")
    first, second, third = app.store.lists.habits(DAY)
    assert (first.opens, second.opens, third.opens) == (habits.APPS["Duolingo"], "https://blog.example.com/new", "")
    page = client.get("/widgets").text
    assert f'href="{first.opens}" target="_blank" rel="noopener noreferrer">Open Duolingo</a>' in page and "Open blog.example.com</a>" in page
    assert page.count('class="button open-app"') == 2 and 'value="Duolingo">' in page
    client.post("/widgets/show/habits")
    assert client.get("/").text.count('class="open-app"') == 2
    # Changing one keeps its ticks.
    app.store.lists.mark(1, DAY, True)
    add(client, "Italian", "/1/change", opens="")
    changed = app.store.lists.habits(DAY)[0]
    assert (changed.name, changed.opens, changed.streak) == ("Italian", "", 1)


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "javascript://example.com/%0aalert(1)", "data:text/html,x", "duolingo://learn", "Nosuchapp"])
def test_only_websites_can_be_opened(app, client, bad):
    add(client, opens=bad)
    assert not app.store.lists.habits(DAY) and "know that app by name" in client.get("/widgets").text


def test_a_nudge_while_it_isnt_ticked(app, client, sent):
    client.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()

    def nudged(*when, since=60):
        sent.clear()
        app.accounts.checked(phone["id"], at(*when) - since)
        alerts.send_due(app.accounts, at(*when))
        return [(m["title"], m["body"]) for _, m in sent]

    add(client, nudge_at="19:00")  # the time alone doesn't turn it on
    assert app.store.lists.habits(DAY)[0].nudge == "" and nudged(2027, 5, 12, 19) == []
    add(client, to="/1/change", nudge="1", nudge_at="19:00")
    assert "nudge at 7 pm" in client.get("/widgets").text
    assert nudged(2027, 5, 12, 18, 59) == nudged(2027, 5, 12, 19, 1, 30) == []
    assert nudged(2027, 5, 12, 19) == [("A habit is waiting", "Still time to tick it off today.")]
    assert sent[0][1]["url"] == "/widgets#habits"
    app.store.save_settings(alert_text="full")
    for day in (10, 11):
        app.store.lists.mark(1, date(2027, 5, day), True)
    assert nudged(2027, 5, 12, 19) == [("Spanish: not ticked yet", "Keep your 2 days in a row going.")]
    add(client, "Read", nudge="1", nudge_at="19:00")
    assert nudged(2027, 5, 12, 19) == [("2 habits are waiting", "Spanish\nRead")]
    app.store.lists.mark(1, DAY, True)
    assert nudged(2027, 5, 12, 19) == [("Read: not ticked yet", "Still time to tick it off today.")]
    app.store.lists.mark(2, DAY, True)
    assert nudged(2027, 5, 12, 19) == []
    # After midnight, it's too late for yesterday's.
    add(client, "Late", nudge="1", nudge_at="23:50")
    assert nudged(2027, 5, 13, 0, 5, since=1800) == []
    add(client, "Broken", nudge="1", nudge_at="soon")
    assert len(app.store.lists.habits(DAY)) == 3


def test_habits_from_before_keep_working(app):
    with app.store.db() as db:
        db.execute("DROP TABLE habits")
        db.execute("CREATE TABLE habits (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        db.execute("INSERT INTO habits (name) VALUES ('Read')")
    app.store._upgrade()
    habit, = app.store.lists.habits(DAY)
    assert (habit.name, habit.opens, habit.nudge) == ("Read", "", "")
