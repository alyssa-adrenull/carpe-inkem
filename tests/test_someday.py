from datetime import timedelta

from test_small_wins import app, client, today  # noqa: F401


def test_adding_changing_and_removing(app, client):
    mine = app.store.someday
    assert "Nothing here yet" in client.get("/someday").text
    for title in "  Learn to  <b>juggle</b> ", "Paint the shed", " ":
        client.post("/someday", data={"title": title})
    assert [i["title"] for i in mine.all()] == ["Paint the shed", "Learn to <b>juggle</b>"]
    page = client.get("/someday").text
    assert "Write what" in page and "Learn to &lt;b&gt;juggle" in page
    client.post("/someday/1", data={"title": "Learn to juggle"})
    client.post("/someday/2/delete")
    client.post("/someday/2", data={"title": "Back again"})
    assert mine.all() == [{"id": 1, "title": "Learn to juggle"}] and "anymore" in client.get("/someday").text
    client.post("/someday/1/todo")
    client.post("/someday/1/todo")  # a second press does nothing
    assert not mine.all() and [t["title"] for t in app.store.lists.todos(today())] == ["Learn to juggle"]


def test_putting_it_on_a_day(app, client):
    soon, mine = today() + timedelta(40), app.store.someday
    for title in "Kayak", "Zoo", "Late show":
        mine.add(title)
    for wrong in {}, {"day": "soon"}, {"day": today() - timedelta(1)}, {"day": soon, "time": "x"}, {"day": "9999-12-31", "time": "23:30"}:
        client.post("/someday/1/plan", data=wrong)
        assert 'class="flash"' in client.get("/someday").text and len(mine.all()) == 3 and not app.store.own_rows()
    assert client.post("/someday/1/plan", data={"day": soon, "time": ""}).location == "/someday"
    assert "Kayak is on your calendar for" in client.get("/someday").text
    client.post("/someday/1/plan", data={"day": soon})  # a second press doesn't add another
    # From a day on the calendar, it goes back there.
    assert "someday list" in client.get("/").text and f'value="{soon}"' in client.get(f"/someday?day={soon}").text
    assert client.post(f"/someday/2/plan?day={soon}", data={"day": soon, "time": "10:00"}).location == f"/?month={soon:%Y-%m}"
    client.post("/someday/3/plan", data={"day": soon, "time": "23:30"})
    rows = [(r["title"], r["first_day"], r["last_day"], r["start_time"], r["end_time"]) for r in app.store.own_rows()]
    assert rows == [("Kayak", str(soon), str(soon), None, None), ("Zoo", str(soon), str(soon), "10:00", "11:00"),
                    ("Late show", str(soon), str(soon + timedelta(1)), "23:30", "00:30")]
    assert not mine.all() and 'id="from-someday"' not in client.get("/").text


def test_onto_a_shared_calendar(app, client):
    client.post("/shared", data={"name": "Home"})
    app.store.someday.add("Kayak")
    assert client.post("/someday/1/plan", data={"day": today(), "calendar": "99"}).status_code == 404 and app.store.someday.all()
    client.post("/someday/1/plan", data={"day": today(), "calendar": "1"})
    assert not app.store.someday.all() and not app.store.own_rows() and "Kayak" in client.get("/").text


def test_it_shows_nowhere_else(app, client):
    """The privacy page promises it."""
    client.post("/shared", data={"name": "Home"})
    picture = client.get("/screen.png").data
    client.post("/someday", data={"title": "Zanzibar"})
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/someday"}
    assert "Zanzibar" in client.get("/someday").text
    assert not [path for path in others if b"Zanzibar" in client.get(path).data]
    assert client.get("/screen.png").data == picture
    assert app.test_client().get("/someday").location == "/login"
