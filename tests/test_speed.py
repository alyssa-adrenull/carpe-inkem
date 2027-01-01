"""What keeps pages quick, and that it never shows something old."""
import gzip
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from test_carpeinkem import app, client, join  # noqa: F401

from carpeinkem import vault
from carpeinkem.feed import to_events
from carpeinkem.store import Store


def add(store, title, day, **more):
    return store.save_event({"title": title, "location": "", "first_day": str(day), "last_day": str(day), "start_time": None, "end_time": None, "repeat": "none", "until": None} | more)


def test_a_store_checks_its_tables_once(app, monkeypatch):  # noqa: F811
    runs = []
    monkeypatch.setattr(Store, "_upgrade", lambda self: runs.append(self.path))
    home = app.accounts.home(app.accounts.all()[0])
    Store(home, app.accounts.key)
    assert not runs
    monkeypatch.setattr("carpeinkem.store.RUN", 7)  # as after a restart, when an update can bring new tables
    with app.store.db() as db:
        db.execute("DROP TABLE decor")
    for _ in range(2):
        assert Store(home, app.accounts.key).decor.between(date(2027, 1, 1), date(2027, 1, 2)) == {}
    assert len(runs) == 1


def test_a_page_opens_the_saved_data_few_times(app, client, monkeypatch):  # noqa: F811
    client.post("/shared", data={"name": "Family", "timezone": "UTC"})
    client.get("/")
    opened, connect = [], vault.connect
    monkeypatch.setattr(vault, "connect", lambda *a: opened.append(a) or connect(*a))
    assert client.get("/").status_code == 200
    assert len(opened) < 150  # and not dozens more for each time a page needs a shared calendar


def test_on_this_day_keeps_up(app, client):  # noqa: F811
    app.store.save_settings(timezone="UTC", tour=False, widgets={"tucked": "right", "on": [["past", "right"]], "sizes": {}})
    last_year = date.today().replace(year=date.today().year - 1, day=min(date.today().day, 28))
    one = add(app.store, "Beach picnic", last_year)
    assert "Beach picnic" in client.get("/").text
    app.store.save_settings(past_hidden=["picnic"])
    assert "Beach picnic" not in client.get("/").text
    app.store.save_settings(past_hidden=[])
    assert "Beach picnic" in client.get("/").text
    app.store.delete_event(one)
    assert "Beach picnic" not in client.get("/").text
    # On a shared calendar too.
    client.post("/shared", data={"name": "Family", "timezone": "UTC"})
    client.get("/")
    shared = app.accounts.shared.store({"id": 1})
    one = add(shared, "Kite festival", last_year)
    assert "Kite festival" in client.get("/").text
    shared.delete_event(one)
    assert "Kite festival" not in client.get("/").text
    add(app.store, "Beach picnic", last_year)
    assert "Beach picnic" in client.get("/").text and "Beach picnic" not in join(app, client, "sam")[0].get("/").text


def test_pages_are_sent_compressed(app, client):  # noqa: F811
    plain, small = client.get("/more"), client.get("/more", headers={"Accept-Encoding": "gzip, br"})
    assert "Content-Encoding" not in plain.headers and small.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(small.data) == plain.data and len(small.data) < len(plain.data) / 2
    assert int(small.headers["Content-Length"]) == len(small.data) and all("Accept-Encoding" in r.headers["Vary"] for r in (plain, small))
    for path in ("/search?q=tea", "/preview/desk.png", "/font/Inter-Bold.woff2", "/icon-192.png"):
        assert "Content-Encoding" not in client.get(path, headers={"Accept-Encoding": "gzip"}).headers, path


def test_far_away_linked_events_are_skipped_but_none_near(app):  # noqa: F811
    rows = [[f"{d}", f"{date(2027, 1, 1) + timedelta(d)}T{h}:30:00+00:00", f"{date(2027, 1, 1) + timedelta(d)}T{h}:45:00+00:00", ""] for d in range(-4, 8) for h in ("00", "23")]
    rows += [["long", "2026-06-01", "2027-06-01", ""], ["ends", "2026-12-20", "2027-01-02", ""], ["over", "2026-12-20", "2027-01-01", ""]]
    for zone, first, last in (("UTC", 0, 2), ("Pacific/Kiritimati", -1, 2), ("Pacific/Pago_Pago", 0, 3)):
        found = to_events(rows, date(2027, 1, 1), date(2027, 1, 4), ZoneInfo(zone), 0)
        assert all(date(2027, 1, 1) <= e.last_day and e.first_day < date(2027, 1, 4) for e in found)
        days = {int(e.title) for e in found if e.title.lstrip("-").isdecimal()}
        assert (min(days), max(days)) == (first, last) and {"long", "ends"} <= {e.title for e in found} and "over" not in {e.title for e in found}
