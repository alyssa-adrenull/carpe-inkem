from datetime import date, timedelta

import pytest

from carpeinkem.savings import MOST_BALLS, pace, pile, stacked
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


def test_a_jar_fills_up(app, client):
    mine = app.store.savings
    assert "Start a jar" in client.get("/savings").text
    assert client.post("/savings", data={"title": " A  <b>bike</b> ", "goal": "$1,200", "start": "300"}).location == "/savings#jar1"
    page = client.get("/savings").text
    assert "A &lt;b&gt;bike&lt;/b&gt;" in page and "<b>$300</b> of $1,200" in page and "25% full, $900 to go" in page
    client.post("/savings/1/move", data={"amount": "100.50"})
    page = client.get("/savings").text
    assert 'data-burst="jar/1"' in page and "+$100.50" in page and 'data-words=""' in page and 'class="in rises"' in page
    assert 'class="in rises"' not in client.get("/savings").text  # just once
    client.post("/savings/1/move", data={"amount": "0.50", "way": "out"})
    assert mine.one(1)["saved"] == 40_000 and "−$0.50" in client.get("/savings").text
    client.post("/savings/1/move", data={"amount": "900"})
    page = client.get("/savings").text
    assert "Your jar is full: A &lt;b&gt;bike" in page and "Full! You did it." in page and "<b>$1,300</b>" in page
    client.post("/savings/1/move", data={"amount": "5"})  # it only gets full once
    assert 'data-words=""' in client.get("/savings").text


def test_what_cant_be_done(app, client):
    mine, now = app.store.savings, date.today()
    for wrong in {"title": " "}, {"goal": ""}, {"goal": "0"}, {"goal": "lots"}, {"until": "soon"}, {"until": now - timedelta(2)}, {"until": "2101-01-01"}, {"start": "€5"}, {"start": "-5"}:
        page = client.post("/savings", data={"title": "Boat", "goal": "$500"} | wrong)
        assert page.status_code == 200 and 'class="flash"' in page.text and not mine.all()
    client.post("/savings", data={"title": "Boat", "goal": "$500", "start": "10"})
    client.get("/savings")
    for wrong in {"amount": ""}, {"amount": "0"}, {"amount": "-5"}, {"amount": "€5"}, {"amount": "11", "way": "out"}:
        client.post("/savings/1/move", data=wrong)
        assert 'class="flash"' in client.get("/savings").text and mine.one(1)["saved"] == 1000
    client.post("/savings/1/move", data={"amount": "8", "way": "out"})
    client.post("/savings/1/moves/1/delete")  # what was taken out came from this
    assert mine.one(1)["saved"] == 200 and "less than nothing" in client.get("/savings").text
    client.post("/savings/1/moves/2/delete")
    assert mine.one(1)["saved"] == 1000
    client.post("/savings/7/move", data={"amount": "5"})
    assert "there anymore" in client.get("/savings").text


def test_changing_and_deleting(app, client):
    mine, past = app.store.savings, date(2020, 5, 1)
    mine.add("Boat", 50000, "$#", past, 1000, past)
    client.post("/savings/1", data={"title": "Big boat", "goal": "750", "until": past})  # a day that has passed can stay
    jar = mine.one(1)
    assert (jar["title"], jar["cents"], jar["money"], jar["until"], jar["saved"]) == ("Big boat", 75000, "$#", past, 1000)
    client.post("/savings/1", data={"title": "Big boat", "goal": "750", "until": ""})
    assert mine.one(1)["until"] is None
    client.post("/savings/1/delete")
    with app.store.db() as db:
        assert not mine.all() and not db.execute("SELECT COUNT(*) FROM savings_moves").fetchone()[0]


def test_pace():
    now, jar = date(2026, 12, 31), {"cents": 120_000, "saved": 20_000, "money": "$#"}
    assert pace(jar | {"until": None}, now) == pace(jar | {"until": date(2027, 6, 1), "saved": 120_000}, now) == ""
    assert pace(jar | {"until": date(2027, 11, 1)}, now) == "About $100 a month gets you there by November 1, 2027."
    assert pace(jar | {"until": date(2027, 1, 28)}, now) == "About $250 a week gets you there by January 28, 2027."
    assert "January 5" in pace(jar | {"until": date(2027, 1, 5)}, now) and "later one" in pace(jar | {"until": date(2026, 12, 1)}, now)


def test_they_show_nowhere_else(app, client):
    """The privacy page promises it."""
    app.store.save_settings(confetti=False)
    client.post("/shared", data={"name": "Home"})
    picture = client.get("/screen.png").data
    client.post("/savings", data={"title": "Zanzibar", "goal": "$98,765", "start": "43210"})
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/savings"}
    assert {"/", "/print", "/family", "/bills", "/year"} <= others and "Zanzibar" in client.get("/savings").text
    assert not [path for path in others for word in (b"Zanzibar", b"98,765", b"43,210") if word in client.get(path).data]
    assert client.get("/screen.png").data == picture
    assert app.test_client().get("/savings").location == "/login"
    path = client.post("/people/invite").text.split('value="http://localhost/join/')[1].split('"')[0]
    kim = app.test_client()
    kim.post(f"/join/{path}", data={"name": "kim", "password": "long enough", "again": "long enough"})
    assert "Zanzibar" not in kim.get("/savings").text + kim.get("/paper/savings?fill=1&only=1").text


def test_on_paper(app, client):
    mine, now = app.store.savings, date.today()
    mine.add("Boat", 123_456, "$#", date(2030, 6, 1), 61_728, now)
    mine.add("Mug", 1000, "$#", None, 1000, now)
    text = client.get("/paper/savings?fill=1").text
    assert "Boat" in text and "June 1, 2030" in text and ">$62<" in text and ">$1,234.56<" in text and "Mug" not in text  # full ones don't need coloring
    text = client.get("/paper/savings?fill=1&only=2").text
    assert "Mug" in text and "Boat" not in text and ">$0.50<" in text and 'name="only" value="2"' in text
    assert "Boat" not in client.get("/paper/savings").text


def test_colors_and_balls(app, client):
    mine = app.store.savings
    client.post("/savings", data={"title": "Boat", "goal": "$1,000", "start": "90", "color": "green", "fill": "balls", "ball": "40"})
    jar = mine.one(1)
    assert (jar["color"], jar["fill"], jar["ball"]) == ("green", "balls", 4000)
    assert pile(jar) == {"count": 25, "in": 2, "part": .25, "each": 4000}
    page = client.get("/savings").text
    assert page.count("<circle") == 25 and page.count('fill="var(--jar)"') == 2 and "--jar:var(--green)" in page and "Each ball is $40." in page
    change = {"title": "Boat", "goal": "1000"}
    client.post("/savings/1", data=change | {"color": "own", "own": "#AB12cd", "fill": "balls", "ball": ""})
    assert mine.one(1)["color"] == "#ab12cd" and "--jar:var(--xab12cd)" in client.get("/savings").text
    for wrong in {"color": "nope"}, {"color": "own", "own": "red;}"}, {"fill": "sand"}, {"fill": "balls", "ball": "4"}, {"fill": "balls", "ball": "2000"}, {"fill": "balls", "ball": "x"}:
        client.post("/savings/1", data=change | wrong)
        assert 'class="flash"' in client.get("/savings").text and mine.one(1)["fill"] == "balls" and mine.one(1)["color"] == "#ab12cd"
    paper = client.get("/paper/savings?fill=1").text
    assert paper.count("<circle") == 50 and "Each ball is<span>$20</span>" in paper and ">$1,000</text>" in paper
    assert client.get("/paper/savings?balls=100").text.count("<circle") == 100 and "<circle" not in client.get("/paper/savings?balls=7").text


def test_balls_add_up():
    jar = {"cents": 100_000, "saved": 0, "ball": 30_000}
    assert pile(jar)["count"] == 4 and pile(jar | {"saved": 95_000})["part"] == .5  # the last one is only worth what's left
    assert pile(jar | {"saved": 100_000})["in"] == 4
    for cents in 1, 50, 51, 999, 120_000, 99_999_999_999:
        assert 1 <= pile({"cents": cents, "saved": 0, "ball": 0})["count"] <= 50


@pytest.mark.parametrize("wide, tall", [(90, 98), (750, 750), (380, 480)])
def test_balls_fit(wide, tall):
    for count in range(1, MOST_BALLS + 1):
        r, places = stacked(count, wide, tall)
        assert len(places) == count
        assert all(r - .01 <= x <= wide - r + .01 and r - .01 <= y <= tall - r + .01 for x, y in places)
        nearest = min(((a - x) ** 2 + (b - y) ** 2 for i, (x, y) in enumerate(places) for a, b in places[i + 1:i + 40]), default=(2 * r) ** 2)
        assert nearest >= (2 * r - .01) ** 2
