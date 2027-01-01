"""Morning and evening routines."""
from datetime import date, datetime

import pytest

from carpeinkem import routines
from carpeinkem.routines import day_of, part_of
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


@pytest.fixture
def clock(monkeypatch):
    """Sets what the site takes for the day and the part of it."""
    def at(text):
        now = datetime.fromisoformat(text)
        monkeypatch.setattr(routines, "day_of", lambda _: day_of(now))
        monkeypatch.setattr(routines, "part_of", lambda _, start: part_of(now, start))
    at("2026-12-09T08:00")
    return at


def titles(app, part="morning"):
    return [s["title"] for s in app.store.routines.all(date(2026, 12, 9))[part]]


def done(app, day=9):
    return [s["id"] for steps in app.store.routines.all(date(2026, 12, day)).values() for s in steps if s["done"]]


def test_days_and_parts():
    at = lambda text: datetime.fromisoformat(f"2026-12-09T{text}")
    assert day_of(at("02:59")) == date(2026, 12, 8) and day_of(at("03:00")) == day_of(at("23:59")) == date(2026, 12, 9)
    assert [part_of(at(t), "15:00") for t in ("02:59", "03:00", "14:59", "15:00", "23:59")] == ["evening", "morning", "morning", "evening", "evening"]


def test_they_start_fresh(app, client, clock):
    assert client.post("/routines/morning", data={"steps": "Meds, water, <b>stretch, Water"}).location == "/routines"
    client.post("/routines/evening", data={"steps": "Dishes"})
    client.post("/routines/morning", data={"steps": "meds, Walk"})  # one is there already
    assert titles(app) == ["Meds", "water", "<b>stretch", "Walk"] and titles(app, "evening") == ["Dishes"]
    page = client.get("/routines").text
    assert "0 of 4 done" in page and "&lt;b&gt;stretch" in page and page.index('id="morning"') < page.index('id="evening"')
    for step in (1, 2, 3):
        client.post(f"/routines/steps/{step}", data={"done": "1"})
    assert "3 of 4 done" in client.get("/routines").text
    client.post("/routines/steps/5", data={"done": "1"})
    page = client.get("/routines").text
    assert "All done" in page and 'data-words="Morning routine done!"' in page and 'data-words=""' in client.get("/routines").text
    client.post("/routines/steps/1", data={"done": "0"})
    assert done(app) == [2, 3, 5]
    clock("2026-12-10T02:00")  # still the evening before
    client.post("/routines/steps/4", data={"done": "1"})
    page = client.get("/routines").text
    assert done(app) == [2, 3, 5, 4] and page.index('id="evening"') < page.index('id="morning"')
    clock("2026-12-10T03:00")
    assert "0 of 4 done" in client.get("/routines").text and done(app, 10) == []


def test_changing_them(app, client):
    client.post("/routines/morning", data={"steps": "a, b, c"})
    client.post("/routines/evening", data={"steps": "z"})
    change = lambda part="morning", ids=(1, 2, 3), names="abc", **more: client.post(f"/routines/{part}/change", data={"step": list(ids), "title": list(names), **more}).location
    assert change(names=("a", " b  2 ", "c")) == "/routines" and titles(app) == ["a", "b 2", "c"]
    assert change(up=3) == "/routines?change=morning#morning" and titles(app) == ["a", "c", "b"]  # names are saved too
    change(down=1), change(up=3)
    assert titles(app) == ["c", "a", "b"]
    change(up=3), change(down=2)  # no further than the ends
    assert titles(app) == ["c", "a", "b"]
    change(remove=1), change(ids=(2,), names=("",))
    assert titles(app) == ["c"]
    change(ids=(4,), names="y", remove=4), change(ids=(9,), names="x", up=9)  # the other routine's, and one that's gone
    assert titles(app) == ["c"] and titles(app, "evening") == ["z"]
    assert client.post("/routines/morning/change", data={"up": "x"}).status_code == 400 and client.post("/routines/noon", data={"steps": "x"}).status_code in (404, 405)
    for wrong in (" , ", ", ".join(map(str, range(40)))):
        client.post("/routines/morning", data={"steps": wrong})
        assert 'class="flash"' in client.get("/routines").text and titles(app) == ["c"]
    for start, saved in (("17:30", "17:30"), ("02:00", "17:30"), ("x", "17:30")):
        client.post("/routines/evening-from", data={"from": start})
        assert app.store.settings()["evening_from"] == saved


def test_on_screens(app, client, clock):
    client.post("/routines/morning", data={"steps": "Meds, Water"})
    client.post("/routines/evening", data={"steps": "Dishes"})
    key = {"X-Screen-Key": app.accounts.all()[0]["screen_key"]}
    plain = client.get("/screen.png", headers=key)
    assert "Meds" not in client.get("/").text and "Show them" in client.get("/routines").text
    app.store.save_settings(display="live", live_widgets={"side": "right", "on": [["pun", "beside"]]})
    device = app.test_client()
    check = lambda **sent: device.post("/display/check", data=sent, headers=key)
    assert check(kind="step", id=1, done=1).status_code == 404
    assert client.post("/widgets/show/routines").location == "/routines"
    picture = device.get("/display.png?w=1280&h=720&ratio=1", headers=key)
    assert {t.rsplit(",", 5)[0] for t in picture.headers["X-Taps"].split(";")} == {"steps,0", "step,1", "step,2"}
    found = check(kind="step", id=1, done=1).json
    assert found["routine"] == "Morning routine" and [s["done"] for s in found["steps"]] == [True, False] and not found["won"]
    assert check(kind="step", id=3, done=1).status_code == 404  # not its time yet
    assert check(kind="step", id=2, done=1).json["won"] == {"routine-morning": "Morning routine done!"}
    page = client.get("/").text
    assert 'id="w-routines"' in page and "All done!" in page and "Dishes" not in page
    assert client.post("/routines/steps/2", data={"done": "0", "back": "calendar", "month": "2026-12"}).location == "/?month=2026-12#w-routines"
    clock("2026-12-09T20:00")
    assert check(kind="step", id=3, done=1).json["routine"] == "Evening routine"
    app.store.save_settings(display="eink", widgets={"side": "right", "on": [["routines", "beside"]]})
    assert plain.status_code == 200 and client.get("/screen.png", headers=key).data != plain.data


def test_private_and_on_paper(app, client):
    client.post("/routines/morning", data={"steps": "Zanzibar"})
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/routines"}
    assert not [path for path in others if b"Zanzibar" in client.get(path).data]
    assert "Zanzibar" not in client.get("/paper/routines").text and "Zanzibar" in client.get("/paper/routines?fill=1").text
    assert app.test_client().get("/routines").location == "/login"
