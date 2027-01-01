"""Finding things: the menu, the More page, Settings, the setup list and the parts of the Widgets page."""
import calendar
import re

import pytest

from carpeinkem import pages
from tests.test_carpeinkem import app, client, household, join, today  # noqa: F401


def test_more_lists_every_page_that_opens(client, household):
    kim = household[3]
    for who in client, kim:
        links = re.findall(r'<li><a href="([^"]+)"', who.get("/more").text)
        assert len(links) > 15 and all(who.get(link).status_code == 200 for link in links)
    assert "/people" in client.get("/more").text and "/people" not in kim.get("/more").text
    assert "eriod" not in client.get("/more").text.replace("Period tracking is left out", "")  # nothing shows that someone uses it
    keys = [p.key for some in pages.GROUPS.values() for p in some if p.key]
    assert len(keys) == len(set(keys))


def test_settings_come_back_to_where_they_were_changed(app, client):
    for back, there in {"settings": "/settings#dates", "start": "/start", "screens": "/screen#screens", "elsewhere": "/screen"}.items():
        assert client.post("/settings", data={"clock": "24", "back": back}).location == there
    page = client.get("/settings").text
    assert '<option value="Europe/Paris">' in page and 'value="24" selected' in page and 'id="linked"' in page
    assert client.post("/links", data={"url": "nope"}).location == "/settings#linked"


def test_setup_list_ticks_itself_off(app, client):
    sam, store, _, _ = join(app, client, "sam")
    store.save_settings(timezone="America/New_York", tour=False)
    done = lambda: re.findall(r'<li id="(\w+)" class="done"', sam.get("/start").text)
    assert "0 of 5 done" in sam.get("/").text and done() == []
    assert "For running this site" not in sam.get("/start").text and "For running this site" in client.get("/start").text
    # A time zone that isn't one doesn't count as checked.
    sam.post("/settings", data={"timezone": "Nowhere", "back": "start"})
    assert done() == []
    sam.post("/settings", data={"timezone": "Europe/Paris", "back": "start"})
    assert done() == ["dates"]
    sam.post("/shared", data={"name": "Household"})
    assert done() == ["dates", "share"]
    for step in "link", "phone", "screen":
        assert "of 5 done" in sam.get("/").text
        assert sam.post("/start/skip", data={"step": step}).location == f"/start#{step}"
    assert "of 5 done" not in sam.get("/").text and "(skipped)" in sam.get("/start").text
    assert sam.post("/start/skip", data={"step": "backups"}).status_code == 400  # only the owner has that one


def test_setup_list_can_be_hidden_and_leaves_earlier_accounts_alone(app, client):
    app.store.save_settings(tour=False)
    assert "Set up your calendar." in client.get("/").text
    client.post("/start/hide")
    assert "Set up your calendar." not in client.get("/").text
    with app.store.db() as db:  # as saved before there was a list
        db.execute("DELETE FROM settings WHERE key = 'setup'")
    assert "Set up your calendar." not in client.get("/").text and client.get("/start").status_code == 200


def test_one_add_button_on_the_calendar(client):
    page = client.get("/?month=2027-02").text
    assert page.count(">Add</button>") == 1 and "<button type=\"button\" class=\"main\" id=\"add\"" in page  # so only Enter saves right away


def test_parts_of_the_widgets_page_stay_open(client):
    opened = lambda: re.findall(r'class="part" id="(\w+)" open', client.get("/widgets").text)
    assert opened() == []
    assert client.post("/widgets/open", data={"open": ["habits", "todos", "nope"]}).status_code == 204
    assert opened() == ["todos", "habits"]
    client.post("/widgets/todos", data={"title": "Milk", "every": "0"})
    client.post("/widgets/habits", data={"name": "Read"})
    page = client.get("/widgets").text
    assert "1 to do" in page and "0 of 1 today" in page
    client.post("/widgets/open")
    assert opened() == []


def test_journal_is_in_the_menu_on_every_page_around_it(client):
    marked = '<a href="/journal" aria-current="page">Journal</a>'
    assert '<a href="/journal">Journal</a>' in client.get("/").text
    row = re.search(r'<nav class="personal.*?</nav>', client.get("/journal").text, re.S)[0]
    links = re.findall(r'href="([^"]+)"', row)
    assert len(links) == 12
    for link in links:
        page = client.get(link).text
        assert marked in page and 'class="personal' in page, link


def test_journal_from_the_calendar(app, client):
    now = today()
    page = client.get("/").text
    assert 'id="today"' in page and "Pick today's mood" not in page and f'aria-label="Open {now:%B} {now.day}"' in page
    here = {"back": "calendar", "month": f"{now:%Y-%m}"}
    assert client.post(f"/journal/{now}", data=here | {"line": "A <b>good</b> one", "seen": ""}).location == f"/?month={now:%Y-%m}"
    assert client.post("/wins", data=here | {"title": "Zanzibar", "day": str(now)}).location == "/"
    assert client.post("/moods", data=here | {"color": "yellow", "day": str(now)}).location == "/"
    page = client.get("/").text
    assert 'value="A &lt;b&gt;good&lt;/b&gt; one"' in page and "<b>good" not in page and "1 small win. Another?" in page and "</i>Happy</a>" in page
    # A line that another device saved isn't lost: the Journal page asks.
    answer = client.post(f"/journal/{now}", data=here | {"line": "Something else", "seen": ""})
    assert "already another line" in answer.text and app.store.journal.line(now) == "A <b>good</b> one"
    # Other months have no row, but their days still open with their line.
    page = client.get("/?month=2020-05").text
    assert 'id="today"' not in page and 'id="day-line"' in page and "Pick today's mood" in page
    # Hidden, a click on a day adds an event, as before.
    assert client.post("/journal/row", data={"on": "0"}).location == "/"
    page = client.get("/").text
    assert 'id="today"' not in page and 'id="day-line"' not in page and "good" not in page and f'aria-label="Add an event on {now:%B} {now.day}"' in page
    assert client.post("/journal/row", data={"on": "1"}).location == "/journal" and 'id="today"' in client.get("/").text


def test_journal_home(app, client):
    now = today()
    assert "Set a goal" in client.get("/journal").text
    client.post("/wins", data={"title": "Zanzibar win", "day": str(now), "back": "journal"})
    client.post("/goals", data={"title": "Zanzibar trip", "year": now.year, "steps": "Save\nPack"})
    client.post("/shelf", data={"kind": "book", "title": "Zanzibar book", "day": str(now), "stars": "4"})
    assert client.post("/moods", data={"color": "green", "day": str(now), "back": "journal"}).location == "/journal#mood"
    page = client.get("/journal").text
    assert all(words in page for words in ("Zanzibar win", "Zanzibar trip", "0 of 2 steps", "Zanzibar book", "Calm"))
    assert "Zanzibar" not in client.get(f"/journal?day={now.replace(year=now.year - 1, day=1)}").text


def test_the_month_buttons_stay_in_place(client):
    """The title makes room for every month, so the arrows after it don't move with the name's length."""
    page = client.get("/?month=2027-05").text
    assert all(f"{name} 2027" in page.split(".bar h1::after", 1)[1].split("}", 1)[0] for name in calendar.month_name[1:])
