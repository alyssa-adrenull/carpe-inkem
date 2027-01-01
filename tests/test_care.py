"""Pets and plants: what's due, who did it, and that a household sees the same."""
import re
import time as clock
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from carpeinkem import alerts
from carpeinkem.care import following, later
from tests.test_carpeinkem import PHONE, app, at, client, household, join, live, sent  # noqa: F401
from tests.test_download import save, sheet

NY = ZoneInfo("America/New_York")
FOOD = {"title": "Food", "step": "1", "repeat": "daily", "times": ["07:00", "18:00"], "alert": "-1"}


def today():
    return datetime.now(NY).date()


@pytest.fixture(autouse=True)
def in_new_york(app):
    app.store.save_settings(timezone="America/New_York")


def pet(c, name="Miso", kind="cat", **more):
    return c.post("/pets", data={"name": name, "kind": kind} | more)


def care(c, where="/pets/1/care", **more):
    return c.post(where, data=FOOD | {"next": str(today())} | more)


def only(store, day=None):
    return store.care.all(day or today())[0]["care"][0]


def test_when_its_due_again():
    c = lambda repeat, step: {"repeat": repeat, "step": step}
    assert following(date(2027, 1, 31), c("monthly", 1)) == date(2027, 2, 28)
    assert following(date(2027, 1, 1), c("daily", 10)) == date(2027, 1, 11) and following(date(2027, 1, 1), c("weekly", 2)) == date(2027, 1, 15)
    assert following(date(2100, 1, 1), c("yearly", 99)) == date(2199, 1, 1)
    assert later("07:45", 30) == "08:15" and later("23:30", 60) == "23:59"


def test_fed_twice_a_day(app, client):
    assert pet(client, note="Allergic to <b>chicken</b>").location == "/pets?open=care-1#pet-1"
    page = client.get("/pets?open=care-1").text
    assert "&lt;b&gt;chicken" in page and 'value="18:00"' in page and re.search(r'id="care-1" open', page)
    care(client, note="Half a can")
    assert "2 things left today" in client.get("/pets").text
    client.post("/pets/care/1/done", data={"done": "1", "slot": "07:00", "day": str(today())})
    page = client.get("/pets").text
    assert "1 thing left today" in page and re.search(r"7 am: <b>Done</b> [^<]*, you<", page)
    assert client.post("/pets/care/1/done", data={"done": "1", "slot": "09:00"}).status_code == 302  # not one of its times
    assert "there anymore" in client.get("/pets").text and only(app.store)["left"] == 1
    client.post("/pets/care/1/done", data={"done": "0", "slot": "07:00"})
    assert only(app.store)["left"] == 2
    # Moving the times keeps what's done. Tomorrow starts over.
    client.post("/pets/care/1/done", data={"done": "1", "slot": "07:00"})
    care(client, "/pets/1/care/1", times=["08:00", "07:00"])
    assert [(s, bool(d)) for s, d in only(app.store)["slots"]] == [("07:00", True), ("08:00", False)]
    care(client, "/pets/1/care/1", times=["07:30", "19:00"])
    assert [(s, bool(d)) for s, d in only(app.store)["slots"]] == [("07:30", True), ("19:00", False)]
    assert only(app.store, today() + timedelta(1))["left"] == 2
    client.post("/pets/1/care/1/delete")
    assert app.store.care.all(today())[0]["care"] == []


def test_watered_now_and_then(app, client):
    now = today()
    pet(client, "Fern", "plant")
    page = client.get("/pets").text
    assert 'value="Water"' in page and "Add a vet visit" not in page
    care(client, title="Water", step="10", times="", next=str(now - timedelta(2)))
    assert "Was due" in client.get("/pets").text and only(app.store)["left"] == 1
    client.post("/pets/care/1/done", data={"done": "1"})
    c = only(app.store)
    assert c["next"] == now + timedelta(10) and c["left"] == 0 and "Everyone is taken care of" in client.get("/pets").text
    client.post("/pets/care/1/done", data={"done": "0", "day": str(now)})
    assert only(app.store)["next"] == now - timedelta(2)  # due again when it was
    # Filled in later, and something even earlier doesn't change what's next.
    client.post("/pets/care/1/done", data={"done": "1", "day": str(now - timedelta(1))})
    client.post("/pets/care/1/done", data={"done": "1", "day": str(now - timedelta(5))})
    assert only(app.store)["next"] == now + timedelta(9)
    client.post("/pets/care/1/done", data={"done": "1", "day": str(now)})  # early, which counts from today
    assert only(app.store)["next"] == now + timedelta(10)
    # How often changes what's next, unless another day is picked.
    care(client, "/pets/1/care/1", title="Water", step="3", times="", next=str(now + timedelta(10)))
    assert only(app.store)["next"] == now + timedelta(3)
    care(client, "/pets/1/care/1", title="Water", step="3", times="", next=str(now + timedelta(5)))
    assert only(app.store)["next"] == now + timedelta(5)
    care(client, "/pets/1/care/1", title="Water", step="3", times="", next=str(now))
    assert "already done for that day" in client.get("/pets").text and only(app.store)["next"] == now + timedelta(5)


def test_medicine_ends(app, client):
    pet(client)
    care(client, title="Antibiotics", until=str(today() + timedelta(6)))
    assert only(app.store, today() + timedelta(6))["left"] == 2
    c = only(app.store, today() + timedelta(7))
    assert c["over"] and not c["slots"]


def test_what_cant_be_saved(app, client):
    for wrong in {"name": " "}, {"kind": "dragon"}:
        pet(client, **wrong)
        assert 'class="flash"' in client.get("/pets").text and not app.store.care.all(today())
    pet(client)
    for wrong in {"title": ""}, {"step": "0"}, {"step": "x"}, {"repeat": "none"}, {"alert": "5"}, {"next": "soon"}, {"times": "25:00"}, {"until": "2020-01-01"}, {"next": "1950-01-01"}:
        care(client, **wrong)
        assert 'class="flash"' in client.get("/pets").text and not app.store.care.all(today())[0]["care"]
    care(client)
    for wrong in {"day": "soon"}, {"day": str(today() + timedelta(1))}, {"day": "2001-01-01"}:
        client.post("/pets/care/1/done", data={"done": "1", "slot": "07:00"} | wrong)
        assert 'class="flash"' in client.get("/pets").text and only(app.store)["left"] == 2
    for path in "/pets/9", "/pets/9/care", "/pets/care/9/done", "/pets/9/visit":
        assert client.post(path, data=FOOD | {"name": "x", "kind": "cat", "next": str(today()), "alert": "60", "done": "1"}).status_code == 302
        assert "there anymore" in client.get("/pets").text


def test_a_household_sees_the_same(app, client, household):
    sam, sam_store, sam_account, kim, *_ = household
    pet(client, calendar="1")
    pet(client, "Secret fern", "plant")
    care(client, "/pets/1/care?cal=1")
    page = sam.get("/pets").text
    assert "Shared on Household" in page and "Secret fern" not in page and ">Miso<" not in kim.get("/pets").text
    done = {"done": "1", "slot": "07:00", "day": str(today())}
    sam.post("/pets/care/1/done?cal=1", data=done)
    assert re.search(r"<b>Done</b> [^<]*, sam<", client.get("/pets").text) and re.search(r"<b>Done</b> [^<]*, you<", sam.get("/pets").text)
    # A page that was still open. Sam's stays, and it says so.
    client.post("/pets/care/1/done?cal=1", data=done)
    assert re.search(r"Miso: Food was already done \([^)]*sam\)", client.get("/pets").text)
    for path, sending in (("/pets/care/1/done", done), ("/pets/1", {"name": "x", "kind": "cat"}), ("/pets/1/care", FOOD), ("/pets/1/delete", {}), ("/pets/1/care/1/delete", {}), ("/pets/1/visit", {})):
        assert kim.post(path + "?cal=1", data=sending).status_code == 404
    assert pet(kim, calendar="1").status_code == 404
    # Whoever leaves takes their name along.
    sam.post("/shared/1/leave")
    page = client.get("/pets").text
    assert "someone who left" in page and "sam<" not in page and ">Miso<" not in sam.get("/pets").text


def test_moving_to_a_shared_calendar(app, client, household):
    sam = household[0]
    pet(client)
    care(client)
    client.post("/pets/care/1/done", data={"done": "1", "slot": "07:00"})
    client.post("/pets/1/visit", data={"first_day": str(today() + timedelta(3)), "alert": "1440"})
    assert client.post("/pets/1", data={"name": "Miso", "kind": "cat", "calendar": "1"}).location == "/pets#pet1-1"
    assert "Vet visits stay on the calendar" in client.get("/pets").text
    assert not app.store.care.all(today()) and re.search(r"7 am: <b>Done</b>", sam.get("/pets").text)
    client.post("/pets/1/delete?cal=1")
    assert ">Miso<" not in sam.get("/pets").text and len(app.store.own_rows()) == 1


def test_days_are_the_calendars_own(app, client, household):
    """Someone in another time zone checks off the same day as everyone at home."""
    sam, sam_store, *_ = household
    pet(client, calendar="1")
    care(client, "/pets/1/care?cal=1")
    sam_store.save_settings(timezone="Pacific/Kiritimati")
    day = datetime.now(ZoneInfo(app.accounts.shared.of(1)[0]["timezone"])).date()
    page = sam.get("/pets").text
    assert f'name="day" value="{day}"' in page and "Times are in" in page


def test_vet_visits_are_reminders(app, client):
    pet(client)
    when = today() + timedelta(3)
    client.post("/pets/1/visit", data={"first_day": str(when), "start_time": "10:30", "title": "yearly checkup", "location": "Dr. Kim", "alert": "1440"})
    row, = app.store.own_rows()
    assert (row["title"], row["reminder"], row["alert"], row["start_time"]) == ("Miso: yearly checkup", "vet", 1440, "10:30")
    page = client.get("/pets").text
    assert "Dr. Kim" in page and "10:30 am" in page and "Vet visit" in client.get("/reminders").text
    client.post("/pets/1/visit", data={"first_day": "someday", "alert": "60"})
    assert 'class="flash"' in client.get("/pets").text and len(app.store.own_rows()) == 1
    client.post(f"/reminders/{row['id']}/delete")
    assert "Dr. Kim" not in client.get("/pets").text and app.store.care.visits() == {}


def test_alerts_only_for_what_isnt_done(app, client, sent):
    pet(client)
    care(client, next="2027-05-01", alert="60", times="07:00")
    care(client, title="Flea treatment", repeat="monthly", next="2027-05-17", alert="0", times="")
    client.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()

    def alerted(day, hour):
        sent.clear()
        app.accounts.checked(phone["id"], at(2027, 5, day, hour - 1, 59))
        alerts.send_due(app.accounts, at(2027, 5, day, hour, 0, 1))
        return [(m["title"], m["body"], m.get("url")) for _, m in sent]

    assert alerted(10, 7) == [] and alerted(10, 8) == [("Reminder", "8 am", "/pets")]
    app.store.save_settings(alert_text="full")
    assert alerted(10, 8) == [("Miso: Food isn't checked off", "8 am", "/pets")]
    app.store.care.mark(1, date(2027, 5, 10), "07:00", 1, clock.time())
    assert alerted(10, 8) == [] and len(alerted(11, 8)) == 1
    # What's for now and then comes up for three days, unless someone does it.
    assert [bool(alerted(day, 9)) for day in range(16, 21)] == [False, True, True, True, False]
    app.store.care.mark(2, date(2027, 5, 17), "", 1, clock.time())
    assert alerted(18, 9) == []


def test_beside_the_calendar_and_on_a_display(app, client, household):
    sam, *_ = household
    pet(client, calendar="1")
    care(client, "/pets/1/care?cal=1")
    client.post("/settings", data={"display": "live"})
    assert "Show it" in client.get("/pets").text and client.post("/widgets/show/care").location == "/pets"
    assert "Show it" not in client.get("/pets").text
    part = lambda: client.get("/").text.split('id="w-care"')[1].split("</section>")[0]
    assert part().count('aria-pressed="false"') == 2 and "Miso: Food" in part()
    sam.post("/pets/care/1/done?cal=1", data={"done": "1", "slot": "07:00"})
    assert re.search(r"7 am: done [^<]*, sam<", part())

    device, key = app.test_client(), {"X-Screen-Key": app.accounts.all()[0]["screen_key"]}
    shown = device.get("/display/lists", headers=key).json["cares"]
    assert [t["done"] for t in shown] == [False, True] and "6 pm" in shown[0]["name"] and "sam" in shown[1]["name"]
    taps = [t.split(",")[:2] for t in live(app).headers["X-Taps"].split(";") if t]
    assert ["care", shown[0]["id"]] in taps and ["care", shown[1]["id"]] not in taps  # so a touch can't undo who was fed
    before = live(app).headers["ETag"]
    assert all(t["done"] for t in device.post("/display/check", data={"kind": "care", "id": shown[0]["id"], "done": 1}, headers=key).json["cares"])
    assert "on a screen" in client.get("/pets").text and live(app).headers["ETag"] != before
    device.post("/display/check", data={"kind": "care", "id": shown[0]["id"], "done": 0}, headers=key)
    assert "1 thing left today" in client.get("/pets").text
    assert device.post("/display/check", data={"kind": "care", "id": "1-999", "done": 1}, headers=key).status_code == 404
    # From the Calendar page, it goes back there.
    assert client.post("/pets/care/1/done?cal=1", data={"done": "1", "slot": "18:00", "back": "calendar", "month": "2027-01"}).location == "/?month=2027-01#w-care"


def test_in_the_download(app, client):
    pet(client)
    care(client)
    client.post("/pets/care/1/done", data={"done": "1", "slot": "07:00"})
    found = save(client)
    assert sheet(found, "Pet and plant care.csv")[0]["At"] == "07:00, 18:00"
    row, = sheet(found, "Pet and plant care done.csv")
    assert row["What"] == "Miso: Food" and row["Day"] == str(today()) and row["Checked off"]


def test_a_week_on_paper(app, client):
    pet(client)
    care(client, note="Half a can")
    care(client, title="Flea treatment", repeat="monthly", times="")
    client.post("/pets/care/1/done", data={"done": "1", "slot": "07:00"})
    page = client.get("/paper/pets?fill=1").text
    assert page.count("Miso: Food") == 2 and page.count('<i class="yes">') == 1 and "Half a can" in page and "Miso: Flea treatment" in page
    assert "Miso" not in client.get("/paper/pets").text
