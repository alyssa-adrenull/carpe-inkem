"""Search finds what someone saved, only for them, and leaves alone what it shouldn't read."""
import io
import re
from datetime import date, datetime, timedelta

import pytest
from PIL import Image

from carpeinkem import photos, search
from carpeinkem.search import Words
from tests.test_carpeinkem import NY, app, client, event, household, join  # noqa: F401


@pytest.fixture(autouse=True)
def quiet(app):  # noqa: F811
    app.store.save_settings(timezone="America/New_York", tour=False, setup=False, confetti=False)


def today():
    return datetime.now(NY).date()


def found(who, words):
    """What a search shows under each heading: the address and words of each."""
    page = who.post("/search", data={"words": words}).text
    parts = re.findall(r"<section>\s*<h2>(.*?) <span>(.*?)</section>", page, re.S)
    clean = lambda s: re.sub(r"<[^>]+>", "", s).replace("&#39;", "'")
    return {heading: [(a.replace("&amp;", "&"), clean(b)) for a, b in re.findall(r'<a href="([^"]+)">(.*?)</a>', rows)] for heading, rows in parts}


def test_words():
    rank = lambda typed, *texts: Words(typed).rank(*texts)
    assert rank("CAFE", "Le Café") == rank("café", "cafe") == rank("moms", "Mom’s soup") == rank("mom's", "moms soup") == 0
    assert rank("soup mom", "Mom's", "Soup") == 0 and rank("soup dad", "Mom's soup") is None
    assert rank("berry", "Strawberry") == 1 and rank("be", "Cube") is None and rank("check-in", "Check in") == 0
    assert rank("🎂", "Cake 🎂!") == 0 or rank("🎂", "Cake 🎂!") == 1
    assert rank("日", "明日") == 1 and rank(".*", "anything") is None
    assert not Words("a").each and not Words(" ' ").each
    mark = lambda typed, text: str(Words(typed).mark(text))
    assert mark("cafe", "<b>Café</b>") == "&lt;b&gt;<mark>Café</mark>&lt;/b&gt;"
    assert mark("moms", "Mom's") == "<mark>Mom&#39;s</mark>" and mark("strasse", "Große Straße") == "Große <mark>Straße</mark>"
    long = mark("needle", "hay " * 100 + "needle" + " hay" * 100)
    assert long.startswith("…hay") and long.endswith("…") and "<mark>needle</mark>" in long and len(long) < 200


def test_every_table_is_searched_or_left_out_on_purpose(app):  # noqa: F811
    """If this fails for a new page, give it a function in search.py, or put its table in LEFT_OUT and say why."""
    with app.store.db() as db:
        tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
    searched = [t for p in search.PLACES for t in p.tables]
    assert len(searched) == len(set(searched)) and not set(searched) & set(search.LEFT_OUT)
    assert tables == set(searched) | set(search.LEFT_OUT)


def test_finds_it_on_every_page_and_leads_there(app, client, household, monkeypatch):  # noqa: F811
    now, store = today(), app.store
    client.post("/events", data=event(title="Zanzibar flight", first_day=str(now), last_day=str(now)))
    client.post("/reminders", data={"reminder": "medication", "title": "Zanzibar shots", "first_day": str(now), "times": ["08:00"], "repeat": "daily", "alert": "0"})
    store.add_big_days([("yearly", "Zanzibar day", 0, 5, 1, 0)])
    big_day = store.big_days()[0]["id"]
    store.gifts.add(big_day, "Zanzibar map")
    for lists in store.lists, app.accounts.shared.store({"id": 1}).lists:
        lists.add_todo("Zanzibar visa", 0)
        lists.add_groceries(["Zanzibar cloves"])
        lists.save_dinners({now: "Zanzibar curry"}, now)
        lists.save_meal("Pilau", ["rice", "zanzibar spice"])
    client.post("/pets", data={"name": "Zanzibar", "kind": "cat", "calendar": "1"})
    store.lists.add_note("Zanzibar!", None)
    store.lists.add_habit("Zanzibar words")
    store.routines.add("evening", ["Zanzibar playlist"])
    store.focus.start("Zanzibar photos", "", 25, 1, now)
    store.focus.finish(1, 600)
    store.someday.add("Dive in Zanzibar")
    store.collections.add("Zanzibar", True, [{"title": "Stone Town", "note": "the heart of zanzibar"}])
    store.trip_plans.add({"title": "Zanzibar", "first_day": now, "last_day": now, "note": "", "shown": 1}, ["Zanzibar guidebook"])
    store.schedules.add({"kind": "shifts", "title": "Zanzibar ferry", "first_day": now, "until": None, "length": 1, "pattern": [1], "shown": "no"}, [{"id": 1, "title": "Day", "place": "", "start_time": "07:00", "end_time": "15:00"}])
    app.accounts.countdowns.add(store, 1, {"title": "Zanzibar", "host": "", "note": "", "day": str(now), "start": "", "zone": "UTC", "icon": "", "theme": "classic"})
    store.journal.save(now - timedelta(400), "Dreamt of Zanzibar", "")
    picture = io.BytesIO()
    Image.new("RGB", (40, 30)).save(picture, "JPEG")
    monkeypatch.setattr(photos, "ROOM", 0)
    store.photos.save(now - timedelta(2), picture.getvalue(), "Zanzibar on the map", "")
    store.small_wins.add(now - timedelta(40), "Booked Zanzibar")
    store.goals.add(now.year, "See Zanzibar", "", ["Save for Zanzibar"])
    store.resets.save(now.replace(day=1), "Zanzibar plans")
    store.shelf.add({"kind": "book", "title": "Paradise", "who": "", "day": str(now), "stars": 4, "note": "Set near Zanzibar"})
    store.savings.add("Zanzibar", 100000, "$#", None, 0, now)
    store.last_times.add("Swam in Zanzibar", now)
    store.books.save(now.year, {"title": "Off to Zanzibar", "name": "", "opening": ""}, [], set())
    client.post("/bills", data={"kind": "subscription", "title": "Zanzibar news", "first_day": str(now + timedelta(3)), "repeat": "monthly", "ahead": "7"})

    hits = found(client, "zanzibar")
    assert list(hits) == [p.heading for p in search.PLACES if p.heading != "Pages"]
    assert len(hits["On the calendar"]) == 3 and len(hits["To-dos"]) == len(hits["Groceries"]) == 2 and len(hits["Dinners and meal ideas"]) == 4
    assert len(hits["Collections"]) == len(hits["Goals"]) == len(hits["Trips"]) == 2
    for heading, things in hits.items():
        for address, words in things:
            path, _, anchor = address.partition("#")
            page = client.get(path)
            assert page.status_code == 200 and (not anchor or f'id="{anchor}"' in page.text), (heading, address)
            assert "zanzibar" in page.text.lower(), (heading, address)
    assert f"/?month={now:%Y-%m}&day={now}" in [a for a, _ in hits["On the calendar"]]
    assert "/screen" in [a for a, _ in found(client, "e-ink")["Pages"]] and "/people" not in str(found(household[3], "invite people"))


def test_only_finds_what_someone_can_open(app, client, household):  # noqa: F811
    sam, _, _, kim, *_ = household
    client.post("/events", data=event(title="Zanzibar alone"))
    client.post("/events", data=event(title="Zanzibar together", calendar="1"))
    client.post(f"/journal/{today()}", data={"line": "Zanzibar", "seen": ""})
    app.store.collections.add("Zanzibar", True, [])
    assert len(found(client, "zanzibar")) == 3
    hits = found(sam, "zanzibar")
    assert list(hits) == ["On the calendar"] and len(hits["On the calendar"]) == 1 and "together" in str(hits)
    assert found(kim, "zanzibar") == {}
    sam.post("/shared/1/leave")
    assert found(sam, "zanzibar") == {}
    assert app.test_client().post("/search", data={"words": "zanzibar"}).location == "/login"


def test_words_stay_out_of_the_address_and_arent_saved(app, client):  # noqa: F811
    client.post(f"/journal/{today()}", data={"line": "Zanzibar", "seen": ""})
    def saved():
        with app.store.db() as db:
            tables = [r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
            return {t: [tuple(r) for r in db.execute(f"SELECT * FROM {t}")] for t in tables}

    client.get("/search")
    before = saved()
    assert "Zanzibar" in client.post("/search", data={"words": "zanzibar"}).text
    assert saved() == before
    assert "Zanzibar" not in client.get("/search?words=zanzibar").text  # so nobody gets used to addresses with words in them
    assert 'method="post" id="ask"' in client.get("/search").text


def test_gift_ideas_stay_folded(app, client):  # noqa: F811
    app.store.add_big_days([("birthday", "Robin", 0, 5, 1, 0)])
    app.store.gifts.add(app.store.big_days()[0]["id"], "Purple telescope")
    page = client.post("/search", data={"words": "robin"}).text
    assert "telescope" in page and "telescope" not in page.split('<details class="more">')[0] and "<details open" not in page


def test_leaves_out_moods_check_ins_and_periods(app, client):  # noqa: F811
    client.post("/moods", data={"day": str(today()), "color": "yellow"})
    assert found(client, "happy") == {} and found(client, "period") == {}


def test_events_say_when_they_are_next(app, client, household):  # noqa: F811
    now = today()
    def add(title, first, **more):
        client.post("/events", data=event(title=title, first_day=str(first), last_day=str(first)) | more)
    add("Checkup", now - timedelta(100)), add("Checkup", now + timedelta(50)), add("Checkup", now + timedelta(5)), add("Checkup", now - timedelta(3))
    days = lambda words: [re.search(r"day=([\d-]+)", a)[1] for a, _ in found(client, words)["On the calendar"]]
    assert days("checkup") == [str(now + timedelta(n)) for n in (5, 50, -3, -100)]
    add("Choir", now - timedelta(15), repeat="weekly")
    assert days("choir") == [str(now + timedelta(6))]
    add("Old choir", now - timedelta(29), repeat="weekly", until=str(now - timedelta(10)))
    assert days("old choir") == [str(now - timedelta(15))]
    # On a shared calendar, the day is the one on this person's clock.
    client.post("/shared/1/change", data={"name": "Household", "timezone": "Asia/Tokyo"})
    add("Tokyo call", now + timedelta(5), calendar="1", all_day="", start_time="08:00", end_time="09:00")
    assert days("tokyo") == [str(now + timedelta(4))] and "Household" in str(found(client, "tokyo"))


def test_linked_calendars_show_a_few_of_each_series(app, client):  # noqa: F811
    import json
    now = today()
    rows = [["Standup", str(now + timedelta(n)), str(now + timedelta(n + 1)), "Room 4"] for n in range(-50, 50)]
    with app.store.db() as db:
        db.execute("INSERT INTO links (name, url, events, tried) VALUES ('Work', 'https://example.com/x', ?, 9e9)", (json.dumps(rows),))
    hits = found(client, "room standup")["On the calendar"]
    assert [a[-10:] for a, _ in hits] == [str(now + timedelta(n)) for n in (0, 1, -1, -2, -3)] and "Work" in hits[0][1]


def test_long_lists_are_cut(app, client):  # noqa: F811
    for n in range(103):
        app.store.small_wins.add(date(2020, 1, 1) + timedelta(n), f"Marathon {n}")
    page = client.post("/search", data={"words": "marathon"}).text
    assert "103 found" in page and "Show 95 more" in page and "These are the first 100" in page
    assert "Marathon 102" in re.sub("</?mark>", "", page) and "Marathon 2<" not in re.sub("</?mark>", "", page)
