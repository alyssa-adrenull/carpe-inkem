from datetime import date, timedelta

import pytest

from carpeinkem.server import create_app
from carpeinkem.year import review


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
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).date()


def test_adding_changing_and_deleting(app, client):
    now, mine = today(), app.store.small_wins
    everything = lambda: [(w["day"], w["title"]) for w in mine.between(date(1970, 1, 1), now + timedelta(1))]
    assert "Nothing yet this month" in client.get("/wins").text
    assert client.post("/wins", data={"title": "  Called   the <b>bank</b> "}).location == "/wins"
    client.post("/wins", data={"title": "Slept in", "day": now})
    assert everything() == [(now, "Called the <b>bank</b>"), (now, "Slept in")]  # as many a day as someone likes
    page = client.get("/wins").text
    assert "Called the &lt;b&gt;bank" in page and 'data-burst="win/2"' in page and "2 wins" in page
    assert 'data-burst=""' in client.get("/wins").text  # just once
    for wrong in {"title": " "}, {"title": "Soon", "day": now + timedelta(1)}, {"title": "Hm", "day": "soon"}, {"title": "Old", "day": "1969-12-31"}:
        client.post("/wins", data=wrong)
        assert 'class="flash"' in client.get("/wins").text and len(everything()) == 2
    long_ago = now - timedelta(400)
    assert client.post("/wins/2", data={"title": "Slept late", "day": long_ago}).location == f"/wins?month={long_ago:%Y-%m}"
    assert everything() == [(now, "Called the <b>bank</b>"), (long_ago, "Slept late")]
    client.post("/wins/1/delete")
    client.post("/wins/1", data={"title": "Back again", "day": now})
    assert everything() == [(long_ago, "Slept late")] and "there anymore" in client.get("/wins").text
    app.store.save_settings(confetti=False)
    client.post("/wins", data={"title": "Quiet one"})
    assert 'data-burst=""' in client.get("/wins").text


def test_looking_back(app, client):
    now, mine = today(), app.store.small_wins
    assert "an old win" not in client.get("/wins").text
    mine.add(now, "Fresh")
    assert "an old win" not in client.get("/wins").text and mine.an_old_one(now) is None
    first, second = date(now.year - 2, 3, 5), date(now.year - 1, 7, 9)
    one, two = mine.add(first, "Ran a mile"), mine.add(second, "Fixed the tap")
    assert "an old win" in client.get("/wins").text
    assert {mine.an_old_one(now, one)["id"] for _ in range(9)} == {two}
    assert "Fixed the tap" in client.get(f"/wins?again={one}").text
    # The arrows skip months without any.
    assert f'href="/wins?month={second:%Y-%m}"' in client.get("/wins").text
    page = client.get(f"/wins?month={second:%Y-%m}").text
    assert "Fixed the tap" in page and f'href="/wins?month={first:%Y-%m}"' in page and f'href="/wins?month={now:%Y-%m}"' in page
    for odd in "month=nope", "month=9999-01", "month=0001-01", "again=x":
        assert "Fresh" in client.get(f"/wins?{odd}").text


def test_the_year_counts_them():
    days = [date(2026, 3, 2)] * 3 + [date(2026, 5, 1), date(2025, 12, 31)]
    r = review(2026, date(2026, 12, 31), [], [], [], [], [], days)
    assert (r["wins"], r["win_days"], r["seized"]) == (4, 2, 2) and r["months"][2]["days"][1]["says"] == "March 2: 3 small wins"


def test_they_show_nowhere_else(app, client):
    """The privacy page promises it. The year in review has the count, not the words."""
    now = today()
    app.store.save_settings(widgets={"on": [["past", "beside"]], "side": "right"}, confetti=False)
    client.post("/shared", data={"name": "Home"})
    picture = client.get("/screen.png").data
    client.post("/wins", data={"title": "Zanzibar"})
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/wins", "/journal", "/book"}
    assert {"/", "/print", "/family", "/year"} <= others and "Zanzibar" in client.get("/wins").text
    assert not [path for path in (*others, f"/year/{now.year}") if b"Zanzibar" in client.get(path).data]
    assert "1 small win" in client.get(f"/year/{now.year}").text
    assert client.get("/screen.png").data == picture
    assert app.test_client().get("/wins").location == "/login"
