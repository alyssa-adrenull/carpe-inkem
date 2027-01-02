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
    assert len(links) == 14
    for link in links:
        page = client.get(link).text
        assert marked in page and 'class="personal' in page, link


def test_journal_from_the_calendar(app, client):
    now = today()
    page = client.get("/").text
    assert 'id="today"' in page and ">Today's mood<" not in page and f'aria-label="Open {now:%B} {now.day}"' in page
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
    assert 'id="today"' not in page and 'id="day-line"' in page and ">Today's mood<" in page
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


def menu_of(who, path="/"):
    return re.findall(r'<a href="([^"]+)"', re.search(r'<nav class="menu".*?</nav>', who.get(path).text, re.S)[0])


def test_people_pick_their_own_menu(app, client, household):
    sam, kim = household[0], household[3]
    usual = ["/", "/journal", "/widgets", "/groceries", "/shared", "/screen", "/settings"]
    assert menu_of(client) == usual
    # Every page can go in the menu, and back.
    for p in (p for some in pages.GROUPS.values() for p in some if p.id not in pages.ALWAYS):
        assert client.post("/menu", data={"put": f"menu {p.id}"}).location == f"/menu#at-{p.id}"
    assert len(menu_of(client)) == sum(map(len, pages.GROUPS.values())) - 1
    client.post("/menu", data={"usual": "1"})
    client.post("/menu", data={"put": "more screen_page"})
    client.post("/menu", data={"put": "menu widgets_page.todos"})
    client.post("/menu", data={"move": "up widgets_page.todos"})
    client.post("/menu", data={"move": "up journal_page"})  # already the first
    assert menu_of(client) == ["/", "/journal", "/widgets", "/groceries", "/shared", "/widgets#todos", "/settings"]
    assert menu_of(sam) == usual
    # Family is only there for people in a shared calendar, and moving goes past one that isn't.
    app.accounts.store(app.accounts.all()[2]).save_settings(menu=["journal_page", "family_page", "goals_page", "gone_page"])
    assert menu_of(kim) == ["/", "/journal", "/goals"]
    kim.post("/menu", data={"move": "down journal_page"})
    assert menu_of(kim) == ["/", "/goals", "/journal"]


def test_hidden_pages_can_always_be_found_again(client):
    more = lambda: client.get("/more").text.partition('id="hidden"')
    assert not more()[1]
    client.post("/menu", data={"put": "hide groceries_page"})
    client.post("/menu", data={"put": "hide moods_page"})
    before, _, after = more()
    assert "/groceries" not in menu_of(client) and '<li><a href="/groceries"' not in before and '<li><a href="/groceries"' in after and '<li><a href="/moods"' in after
    assert client.get("/moods").status_code == 200 and "Groceries" in client.post("/search", data={"words": "groceries"}).text
    row = lambda path: re.search(r'<nav class="personal.*?</nav>', client.get(path).text, re.S)[0]
    assert "/moods" not in row("/journal") and "/moods" in row("/moods")
    assert "<dd>Moods</dd>" not in client.get("/").text and '"o": "/moods"' in client.get("/").text  # off the list, but the key works
    client.post("/menu", data={"put": "menu moods_page"})
    assert "/moods" in menu_of(client) and '<li><a href="/moods"' in more()[0]
    # The ways back can't be hidden, and nothing else gets in.
    saved = client.get("/menu").text
    for bad in "hide settings_page", "hide menu_page", "hide index", "more index", "menu nope", "menu periods_page", "elsewhere goals_page", "":
        client.post("/menu", data={"put": bad})
    assert "can't go there" in re.sub("&#39;", "'", client.get("/menu").text) and client.get("/menu").text == saved
    assert "eriod" not in saved
    client.post("/menu", data={"usual": "1"})
    assert not more()[1] and "/groceries" in menu_of(client) and "usual menu" not in client.get("/menu").text


def test_the_menu_marks_where_someone_is(client):
    here = lambda path: re.findall(r'<a href="([^"]+)" aria-current="page"', client.get(path).text.partition("</header>")[0])
    assert (here("/"), here("/reminders"), here("/goals"), here("/look"), here("/more"), here("/trips")) == (["/"], ["/"], ["/journal"], ["/settings"], ["/more"], [])
    for p in "goals_page", "reminders", "trips_page", "look_page":
        client.post("/menu", data={"put": f"menu {p}"})
    for path in "/goals", "/reminders", "/trips", "/look":
        assert here(path) == [path]
    client.post("/menu", data={"put": "more journal_page"})
    assert here("/journal") == []


def test_the_month_buttons_stay_in_place(client):
    """The title makes room for every month, so the arrows after it don't move with the name's length."""
    page = client.get("/?month=2027-05").text
    assert all(f"{name} 2027" in page.split(".bar h1::after", 1)[1].split("}", 1)[0] for name in calendar.month_name[1:])


@pytest.mark.simple
def test_new_people_start_in_simple_mode(app, client):
    sam, store, _, _ = join(app, client, "sam")
    store.save_settings(timezone="America/New_York", tour=False)
    assert menu_of(sam) == ["/", "/groceries", "/shared", "/screen", "/settings"]
    before, _, after = sam.get("/more").text.partition('id="later"')
    assert all(f'<li><a href="{x}"' in before for x in ("/", "/big-days", "/reminders", "/groceries", "/start", "/account", "/account/download"))
    links = re.findall(r'<li><a href="([^"]+)"', after)
    assert "/journal" in links and "/trips" in links and "/big-days" not in links and not any(x in before for x in ("/journal", "/trips", "/bills"))
    assert 'id="hidden"' not in after and "eriod" not in before + after
    # The Calendar page only points at what's on.
    page = sam.get("/").text
    for words in 'id="today"', ">Today's mood<", ">Add a note</a>", ">Print month<", "renewal or bill", ">trip</a>", "<dd>Moods</dd>":
        assert words not in page, words
    assert '<li class="to" hidden><a id="decorate"' in page and ">reminder</a>" in page
    # The rest still opens, and says so.
    for link in links:
        answer = sam.get(link)
        assert answer.status_code == 200, link
        assert ("turned on yet" in answer.text) == (link.partition("#")[0] not in ("/", "/look")), link
    assert not any("turned on yet" in sam.get(x).text for x in ("/", "/reminders", "/settings", "/look", "/more"))


@pytest.mark.simple
def test_pages_are_turned_on_one_at_a_time(app, client):
    sam, store, _, _ = join(app, client, "sam")
    store.save_settings(timezone="America/New_York", tour=False)
    assert sam.post("/simple", data={"page": "journal_page", "back": "there"}).location == "/journal"
    assert "/journal" in menu_of(sam) and "turned on yet" not in sam.get("/journal").text and 'id="today"' in sam.get("/").text
    assert sam.post("/simple", data={"page": "trips_page"}).location == "/more"
    assert menu_of(sam)[-1] == "/trips" and ">trip</a>" in sam.get("/").text
    # Parts of the Calendar page and things to set up stay out of the menu.
    sam.post("/simple", data={"page": "index.decorate"})
    sam.post("/simple", data={"page": "looks_page"})
    assert '<li class="to"><a id="decorate"' in sam.get("/").text and "/looks" not in menu_of(sam) and "/#decorate" not in menu_of(sam)
    # The Menu page does the same, and hiding one puts it back with the others.
    sam.post("/menu", data={"put": "more moods_page"})
    assert ">Today's mood<" in sam.get("/?month=2020-05").text and "turned on yet" not in sam.get("/moods").text
    sam.post("/menu", data={"put": "hide trips_page"})
    assert "/trips" not in menu_of(sam) and '<li><a href="/trips"' in sam.get("/more").text.partition('id="later"')[2].partition('id="hidden"')[0]
    for bad in "nope", "people_page", "":  # Sam doesn't run the site
        sam.post("/simple", data={"page": bad})
    assert store.settings()["simple_on"] == ["journal_page", "index.decorate", "looks_page", "moods_page"]
    # Everything at once. What they hid themselves stays hidden.
    sam.post("/simple", data={"mode": "off"})
    page = sam.get("/more").text
    assert 'id="later"' not in page and '<li><a href="/trips"' in page.partition('id="hidden"')[2] and '<li><a href="/savings"' in page
    assert "/widgets" in menu_of(sam)


@pytest.mark.simple
def test_simple_mode_leaves_earlier_accounts_alone_until_they_ask(app, client):
    with app.store.db() as db:  # as saved before there was a simple mode
        db.execute("DELETE FROM settings WHERE key = 'simple'")
    assert 'id="later"' not in client.get("/more").text and "/journal" in menu_of(client)
    client.post("/menu", data={"put": "menu goals_page"})
    client.post("/menu", data={"put": "more widgets_page"})
    client.post("/simple", data={"mode": "on"})
    menu = menu_of(client)  # what they put there themselves stays
    assert "/goals" in menu and "/journal" in menu and "/widgets" not in menu and '<li><a href="/trips"' in client.get("/more").text.partition('id="later"')[2]
    client.post("/simple", data={"mode": "off"})
    assert menu_of(client) == menu


@pytest.mark.simple
def test_the_tour_in_simple_mode_points_at_things_that_are_there(app, client):
    page = client.get("/?tour=1").text
    spots = re.findall(r"data-at=\"header a\[href='([^']+)'", page)
    assert spots == ["/screen", "/shared", "/more"] and "four stops" in page
    assert all(f'<a href="{spot}"' in page for spot in spots)
