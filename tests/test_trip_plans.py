"""Trips: days, bookings, packing and the countdown."""
import re
from datetime import date, timedelta

import pytest

from carpeinkem.trip_plans import away, booked, by_day, dates
from tests.test_carpeinkem import app, client, join  # noqa: F401
from tests.test_download import save, sheet

DAY = timedelta(1)


def soon(app, days=30):
    """That many days from now on the person's own clock."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(app.store.settings()["timezone"] or "UTC")).date() + days * DAY


def start(c, first, days=3, title="Lisbon", **more):
    answer = c.post("/trips", data={"title": title, "first_day": first, "last_day": first + (days - 1) * DAY, "shown": "1"} | more)
    assert answer.status_code == 302
    return answer.location


def test_planning_one(app, client):
    mine, first = app.store.trip_plans, soon(app)
    assert "Plan your first one" in client.get("/trips").text
    path = start(client, first, title="  Lisbon <b>  & Porto ")
    assert path == "/trips/1"
    page = client.get(path).text
    assert "Lisbon &lt;b&gt; &amp; Porto" in page and "30 days to go" in page and page.count('class="a-day"') == 3
    answer = client.post(f"{path}/plans", data={"title": "Tram <i>28", "day": first + DAY, "time": "09:30", "note": "Go early"})
    assert answer.location == f"{path}?day={first + DAY}#add-plans"
    assert f'<option value="{first + DAY}" selected>' in client.get(answer.location).text  # the next one is likely on the same day
    client.post(f"{path}/bookings", data={"kind": "stay", "title": "Casa Azul", "day": first, "until": first + 2 * DAY, "until_time": "11:00", "code": "ABC123", "link": "example.com/casa"})
    page = client.get(path).text
    assert "Tram &lt;i&gt;28" in page and "9:30 am" in page and "Go early" in page and "ABC123" in page
    assert "Check in ·" in page and "Check out ·" in page and 'href="https://example.com/casa" target="_blank" rel="noopener noreferrer"' in page
    client.post(f"{path}/packing", data={"title": "Passport"})
    client.post(f"{path}/packing", data={"title": "Sunscreen"})
    client.post(f"{path}/packing/1/check", data={"done": "1"})
    assert [t["title"] for t in mine.things(1, "packing")] == ["Sunscreen", "Passport"] and "1 of 2 packed" in client.get("/trips").text
    client.post(f"{path}/packing/1", data={"title": "Passports"})
    assert mine.things(1, "packing")[1]["title"] == "Passports" and mine.things(1, "packing")[1]["done"]  # a new name leaves the check
    client.post(f"{path}/packing/uncheck")
    client.post(f"{path}/packing/2/delete")
    client.post(f"{path}/plans/1", data={"title": "Tram 28", "day": first, "time": "", "note": ""})
    client.post(f"{path}/bookings/1", data={"kind": "ticket", "title": "Fado night"})
    assert mine.things(1, "packing")[0]["done"] == 0 and mine.things(1, "plans")[0]["day"] == first
    assert (mine.things(1, "bookings")[0]["code"], mine.things(1, "bookings")[0]["day"]) == ("", None)
    assert client.post(f"{path}/delete").location == "/trips" and not mine.all() and not any(mine.things(1, p) for p in ("plans", "bookings", "packing"))
    assert client.get(path).location == "/trips" and "there anymore" in client.get("/trips").text
    client.post(f"{path}/packing", data={"title": "Ghost"})
    assert not mine.things(1, "packing") and start(client, first) == "/trips/2"  # an old link never opens a new one


def test_what_was_typed_stays(app, client):
    first = soon(app)
    for wrong, said in ({"title": " "}, "Give your trip a name"), ({"last_day": first - DAY}, "ends before it starts"), ({"last_day": first + 100 * DAY}, "up to 100 days"), ({"first_day": "0001-01-01"}, "Use a year"):
        page = client.post("/trips", data={"title": "Oslo", "first_day": first, "last_day": first} | wrong).text
        assert said in page and ('value="Oslo"' in page or "title" in wrong)
    path = start(client, first)
    page = client.post(f"{path}/bookings", data={"kind": "flight", "title": "TP 204", "day": first, "code": "XYZ", "link": "javascript:alert(1)"}).text
    assert "look right" in page and 'value="TP 204"' in page and 'value="XYZ"' in page and 'id="add-bookings" open' in page
    for wrong in {"kind": "rocket"}, {"time": "25:00"}, {"day": "", "time": "10:00"}, {"until": first - DAY}, {"title": ""}:
        assert client.post(f"{path}/bookings", data={"kind": "flight", "title": "TP 204", "day": first} | wrong).status_code == 200
    assert client.post(f"{path}/plans", data={"title": "Nap", "day": ""}).status_code == 200 and client.post(f"{path}/nope", data={}).status_code in (404, 405)
    assert not app.store.trip_plans.things(1, "bookings") and not app.store.trip_plans.things(1, "plans")


def test_moving_the_dates(app, client):
    first, mine = soon(app), app.store.trip_plans
    path = start(client, first)
    client.post(f"{path}/plans", data={"title": "Museum", "day": first + 2 * DAY})
    client.post(f"{path}/bookings", data={"kind": "flight", "title": "TP 204", "day": first})
    change = lambda a, b: client.post(path, data={"title": "Lisbon", "first_day": a, "last_day": b, "shown": "1"}, follow_redirects=True).text
    assert "moved along" in change(first + 7 * DAY, first + 9 * DAY)
    assert mine.things(1, "plans")[0]["day"] == first + 9 * DAY and mine.things(1, "bookings")[0]["day"] == first
    page = change(first + 7 * DAY, first + 8 * DAY)  # shorter, so nothing moves and nothing gets lost
    assert "moved along" not in page and "Museum" in page and page.count("Not one of the trip's days") == 2


def test_countdown_and_calendar(app, client):
    first = soon(app, 9)
    path = start(client, first, title="Zanzibar")
    client.post(f"{path}/bookings", data={"kind": "stay", "title": "Secret hotel", "day": first, "code": "S3CRET"})
    client.post(f"{path}/plans", data={"title": "Secret plan", "day": first})
    client.post(f"{path}/packing", data={"title": "Secret socks"})
    month = client.get(f"/?month={first:%Y-%m}").text
    assert f'href="{path}"' in month and re.search(r"<b class=\"big-line\">9</b><p>days until<br><b>Zanzibar</b>", client.get("/").text)
    screen = lambda: app.test_client().get("/screen.png", headers={"X-Screen-Key": app.accounts.all()[0]["screen_key"]})
    picture = screen()
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/trips"}
    assert {"/", "/print", "/family", "/more"} <= others and not [p for p in others if re.search(rb"S3CRET|Secret (hotel|plan|socks)", client.get(p).data)]
    client.post(path, data={"title": "Zanzibar", "first_day": first, "last_day": first + 2 * DAY})  # not shown
    assert picture.status_code == 200 and screen().data != picture.data and "Zanzibar" not in client.get(f"/?month={first:%Y-%m}").text + client.get("/").text
    assert app.test_client().get("/trips").location == "/login"


def test_countdowns_keep_a_spot_for_a_trip(app, client):
    now = soon(app, 0)
    app.store.add_big_days([("birthday", n, 0, (now + i * DAY).month, (now + i * DAY).day, 0) for i, n in enumerate(("Ann", "Bo", "Cy"), 1) if (now + i * DAY).day != 29])
    start(client, now + 200 * DAY)
    start(client, now - DAY, title="Here")  # one that's going on doesn't count down
    found = app.store.countdowns(now, app.store.trip_plans.countdowns(now))
    assert len(found) == 3 and found[-1] == ("Lisbon", 200)


def test_sharing_one(app, client):
    sam, _, _, _ = join(app, client, "sam")
    first = soon(app, 5)
    path = start(client, first)
    client.post(f"{path}/packing", data={"title": "Tent"})
    client.post(f"{path}/packing/1/check", data={"done": "1"})
    client.post(f"{path}/plans", data={"title": "Hike", "day": first})
    client.post(f"{path}/bookings", data={"kind": "car", "title": "Van", "day": first, "until": first + DAY, "code": "VAN9"})
    client.post("/shared", data={"name": "Home"})
    home = app.accounts.shared.of(app.accounts.all()[0]["id"])[0]["id"]
    there = client.post(path, data={"title": "Lisbon", "first_day": first, "last_day": first + 2 * DAY, "shown": "1", "calendar": str(home)}).location
    assert there.endswith(f"?cal={home}") and not app.store.trip_plans.all()
    page = client.get(there).text
    assert "Hike" in page and "VAN9" in page and page.count('aria-pressed="true"') == 1 and "Shared on Home" in client.get("/trips").text
    assert "<b>Lisbon</b>" in client.get("/").text  # its countdown
    assert "Lisbon" in client.get(f"/family?cal={home}&day={first}").text and "VAN9" in client.get(f"/paper/trip?fill=1&of={home}-1").text
    # Someone who isn't on that calendar can't read, change or copy it.
    assert sam.get(there).status_code == 404 and sam.post(there.replace("?", "/packing?"), data={"title": "Hm"}).status_code == 404
    assert sam.post("/trips", data={"title": "Hm", "first_day": first, "calendar": str(home)}).status_code == 404
    assert "there anymore" in sam.post("/trips", data={"title": "Hm", "first_day": first, "from": f"trip-{home}-1"}).text
    assert "<b>Lisbon" not in sam.get("/trips").text and "Lisbon" not in sam.get("/").text


def test_own_trips_stay_out_of_the_family_view(app, client):
    client.post("/shared", data={"name": "Home"})
    home = app.accounts.shared.of(app.accounts.all()[0]["id"])[0]["id"]
    client.post(f"/family/{home}/mine", data={"shows": "all"})
    start(client, soon(app, 0), title="Zanzibar")
    assert "Zanzibar" not in client.get(f"/family?cal={home}").text and "Zanzibar" in client.get("/").text


def test_packing_from_another_list(app, client):
    client.post("/collections", data={"name": "Beach bag", "checks": "1", "things": "Towel\nSunscreen"})
    path = start(client, soon(app), **{"from": "list--1"})
    titles = lambda n: [t["title"] for t in app.store.trip_plans.things(n, "packing")]
    assert titles(1) == ["Towel", "Sunscreen"]
    client.post(f"{path}/packing", data={"title": "Hat"})
    client.post(f"{path}/packing/1/check", data={"done": "1"})
    other = start(client, soon(app, 90), title="Oslo")
    client.post(f"{other}/packing", data={"title": "towel"})
    client.post(f"{other}/packing/copy", data={"from": "trip--1"})
    assert titles(2) == ["towel", "Sunscreen", "Hat"] and not any(t["done"] for t in app.store.trip_plans.things(2, "packing"))
    assert "already on this one" in client.post(f"{other}/packing/copy", data={"from": "trip--1"}, follow_redirects=True).text
    for wrong in "", "trip--9", "nope", "list-9-1":
        client.post(f"{other}/packing/copy", data={"from": wrong})
    assert len(titles(2)) == 3


def test_on_paper(app, client):
    path = start(client, soon(app), title="Lisbon")
    start(client, soon(app, -20), title="Oslo")
    for i in range(3):
        client.post(f"{path}/packing", data={"title": f"Thing {i}"})
    client.post(f"{path}/packing/1/check", data={"done": "1"})
    count = lambda text: text.count('<section class="sheet"')
    every, one = client.get("/paper/packing?fill=1").text, client.get("/paper/packing?fill=1&of=2").text
    assert count(every) == 1 and "Thing 2" in every and every.count('<i class="yes">') == 1  # only trips that aren't over
    assert count(one) == 1 and "Oslo" in one and "Thing" not in one and 'name="of"' not in client.get("/paper/packing").text


@pytest.mark.parametrize("first, last, said", [("2027-03-12", "2027-03-18", "Fri, Mar 12 to Thu, Mar 18, 2027"), ("2027-03-12", "2027-03-12", "Fri, Mar 12, 2027"), ("2026-12-30", "2027-01-02", "Wed, Dec 30, 2026 to Sat, Jan 2, 2027")])
def test_saying_the_dates(first, last, said):
    assert dates({"first_day": date.fromisoformat(first), "last_day": date.fromisoformat(last)}) == said


def test_words():
    trip = {"first_day": date(2027, 3, 12), "last_day": date(2027, 3, 14)}
    assert [away(trip, date(2027, 3, d)) for d in (10, 11, 12, 14, 15)] == ["2 days to go", "Tomorrow!", "Day 1 of 3", "Day 3 of 3", "Over"]
    booking = {"kind": "flight", "title": "TP", "day": date(2027, 3, 11), "time": "22:00", "until": date(2027, 3, 12), "until_time": "07:00"}
    assert booked(booking, str) == "Mar 11, 22:00 to Mar 12, 07:00" and booked(booking | {"until": None, "until_time": ""}, str) == "Mar 11, 22:00"
    days = by_day(trip, [{"day": date(2027, 3, 12), "time": "06:00", "title": "Nap", "note": ""}], [booking])
    assert list(days)[0] == date(2027, 3, 11) and [(i["what"], i["title"]) for i in days[date(2027, 3, 12)]] == [("", "Nap"), ("Arrives", "TP")]


def test_searching(app, client):
    sam, _, _, _ = join(app, client, "sam")
    first = soon(app)
    path = start(client, first)
    client.post(f"{path}/bookings", data={"kind": "stay", "title": "Casa Azul", "day": first, "code": "QX7RTL"})
    client.post(f"{path}/plans", data={"title": "Tile museum", "day": first})
    client.post(f"{path}/packing", data={"title": "Sunscreen"})
    find = lambda c, words: c.post("/search", data={"words": words}).text
    for words, place in ("qx7rtl", "#bookings-1"), ("tile", "#plans-1"), ("sunscreen", "#packing-1"), ("lisbon", ""):
        assert f'href="{path}{place}"' in find(client, words) and path not in find(sam, words)


def test_downloading(app, client):
    first = soon(app)
    path = start(client, first)
    client.post(f"{path}/bookings", data={"kind": "stay", "title": "Casa Azul", "day": first, "code": "QX7RTL"})
    client.post(f"{path}/packing", data={"title": "Sunscreen"})
    found = save(client)
    [booking], [thing] = sheet(found, "Trip bookings.csv"), sheet(found, "Trip packing.csv")
    assert (booking["Trip"], booking["Kind"], booking["Starts on"], booking["Code"]) == ("Lisbon", "Place to stay", str(first), "QX7RTL")
    assert (thing["Trip"], thing["Thing"], thing["Packed"]) == ("Lisbon", "Sunscreen", "") and "Trip plans.csv" not in found.namelist()
