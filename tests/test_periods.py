import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from carpeinkem import periods
from carpeinkem.server import create_app

TODAY = date(2026, 12, 31)


def ago(n):
    return TODAY - timedelta(n)


def test_the_next_one_is_guessed_from_past_ones():
    look = lambda *saved: periods.outlook(list(saved), TODAY)
    assert look()["expected"] is None and look((ago(20), ago(16)))["expected"] is None  # one says nothing about a cycle
    found = look((ago(76), ago(72)), (ago(48), ago(44)), (ago(20), ago(16)))
    assert found["cycle"] == 28 and found["expected"] == (TODAY + timedelta(8), TODAY + timedelta(12)) and not found["day"]
    # A month that wasn't added doesn't throw it off.
    assert look((ago(132), ago(128)), (ago(76), ago(72)), (ago(48), ago(44)), (ago(20), ago(16)))["cycle"] == 28
    late = look((ago(61), ago(57)), (ago(33), ago(29)))
    assert late["expected"][0] == ago(5)
    assert look((ago(128), ago(124)), (ago(100), ago(96)))["expected"] is None  # too late to be a guess


def test_one_without_a_last_day():
    assert periods.outlook([(ago(2), None)], TODAY)["day"] == 3
    forgotten = periods.outlook([(ago(12), None)], TODAY)
    assert forgotten["day"] == 0 and forgotten["open"] == ago(12)
    shown = [d for m in periods.months([(ago(2), None)], None, TODAY, 6) for w in m["weeks"] for d in w if d and d["kind"]]
    assert [d["date"] for d in shown] == [ago(2), ago(1), TODAY]


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.get(1))
    return app


@pytest.fixture
def client(app):
    client = app.test_client()
    client.post("/login", data={"password": "pw"})
    return client


def now():
    return datetime.now(ZoneInfo("UTC")).date()


def test_off_until_turned_on_and_turning_off_deletes(app, client):
    today = now()
    assert app.test_client().get("/periods").location == "/login"
    assert "Turn on period tracking" in client.get("/periods").text
    assert client.post("/periods", data={"first": today}).status_code == 404 and not app.store.periods.all()
    client.post("/periods/on")
    client.post("/periods", data={"first": today})
    assert app.store.periods.all() == [(today, None)]
    page = client.get("/periods").text
    assert "Day 1" in page and "Today is the last day" in page and "privacy#periods" in page
    client.post("/periods/off")
    assert app.store.periods.all() == [] and "Day 1" not in client.get("/periods").text


def test_change_remove_and_mistakes(app, client):
    today = now()
    day = lambda n: (today - timedelta(n)).isoformat()
    client.post("/periods/on")
    client.post("/periods", data={"first": day(30), "last": day(26)})
    for first, last in ((day(-1), ""), (day(3), day(5)), (day(28), day(24)), (day(27), ""), (day(90), day(50)), (day(60), ""), ("", ""), ("nope", "")):
        client.post("/periods", data={"first": first, "last": last})
        assert len(app.store.periods.all()) == 1
        with client.session_transaction() as session:
            (_, message), = session.pop("_flashes")
        assert not first or first not in message  # it's kept in a cookie
    client.post("/periods", data={"first": day(2)})
    client.post("/periods", data={"first": day(1)})  # the last one isn't over
    assert len(app.store.periods.all()) == 2
    client.post("/periods", data={"instead_of": day(30), "first": day(31), "last": day(27)})
    assert app.store.periods.all()[0] == (today - timedelta(31), today - timedelta(27))
    assert "Expect the next one around" in client.get("/periods").text
    client.post("/periods/delete", data={"first": day(2), "remove": day(31)})
    assert app.store.periods.all() == [(today - timedelta(2), None)]


def test_nothing_else_shows_it(app, client):
    """The privacy page promises this."""
    today = now()
    client.post("/shared", data={"name": "Home"})
    token = client.post("/people/invite").text.split("/join/")[1].split('"')[0]
    other = app.test_client()
    other.post(f"/join/{token}", data={"name": "sam", "password": "long enough", "again": "long enough"})
    pages = ["/", "/year", "/print", "/shared", "/family", "/screen", "/widgets", "/reminders", "/big-days", "/alerts", "/people", "/look", "/groceries", "/find/1"]
    pictures = [f"/preview/{name}.png" for name in ("desk", "month", "week", "today", "agenda", "family")]
    assert all(client.get(p).status_code == 200 for p in pages + pictures)
    get = lambda p: re.sub(rb"\.png\?\d+", b".png", client.get(p).data)  # the address of a preview has the time in it
    before = {p: get(p) for p in pages + pictures}
    client.post("/periods/on")
    for n in (56, 28, 0):
        client.post("/periods", data={"first": today - timedelta(n), "last": today - timedelta(max(n - 4, 0))})
    assert len(app.store.periods.all()) == 3
    for p, was in before.items():
        assert get(p) == was, p
    page = other.get("/periods").text
    assert "Turn on period tracking" in page and "Your periods" not in page


def test_privacy_page_says_what_was_promised(app):
    page = app.test_client().get("/privacy").text
    assert 'id="periods"' in page and "don't look at it, and we don't sell it" in page and "has the key" in page
