"""Gift ideas come back in time, and never where the person they're for could see them."""
from datetime import date, datetime, timedelta

import pytest
from test_carpeinkem import NY, PHONE, app, at, client, household, join, sent  # noqa: F401

from carpeinkem import alerts, gifts

SECRET = "Purple telescope"


@pytest.fixture
def robin(app, client):  # noqa: F811
    """A birthday in ten days, on the owner's calendar, with an idea."""
    day = datetime.now(NY).date() + timedelta(10)
    app.store.save_settings(timezone="America/New_York")
    app.store.add_big_days([("birthday", "Robin", 0, day.month, day.day, 0)])
    big_day = app.store.big_days()[0]["id"]
    client.post("/gifts", data={"day": big_day, "idea": f"  {SECRET} "})
    return big_day


def test_an_idea_from_jotted_down_to_given(app, client, robin):  # noqa: F811
    gift, = app.store.gifts.all()
    assert gift["idea"] == SECRET and SECRET in client.get(f"/gifts?day={robin}").text
    page = client.get("/").text
    assert "Robin&#39;s birthday is in 10 days" in page and SECRET not in page and "gift idea" not in page.split("<footer")[0].lower()
    client.post(f"/gifts/{gift['id']}", data={"do": "got"})
    assert "is in 10 days" not in client.get("/").text and "Got something" in client.get("/gifts").text
    client.post(f"/gifts/{gift['id']}", data={"do": "undo"})
    assert "is in 10 days" in client.get("/").text
    client.post(f"/gifts/{gift['id']}", data={"do": "got"})
    birthday = datetime.now(NY).date() + timedelta(10)
    assert [len(gifts.by_day(app.store, birthday)[0][k]) for k in ("ideas", "got", "given")] == [0, 1, 0]
    assert [len(gifts.by_day(app.store, birthday + timedelta(1))[0][k]) for k in ("ideas", "got", "given")] == [0, 0, 1]
    client.post(f"/gifts/{gift['id']}", data={"do": "remove"})
    assert not app.store.gifts.all()


def test_ideas_need_words_and_a_day(app, client, robin):  # noqa: F811
    assert "Write down the idea" in client.post("/gifts", data={"day": robin, "idea": " "}).text
    page = client.post("/gifts", data={"day": "99", "idea": "A <b>hat</b>"}).text
    assert "Pick which big day" in page and 'value="A &lt;b&gt;hat' in page
    client.post("/gifts", data={"day": robin, "idea": "<script>x</script> https://example.com/hat javascript:alert(1)"})
    page = client.get(f"/gifts?day={robin}").text
    assert "<script>x" not in page and 'href="https://example.com/hat"' in page and 'href="javascript' not in page and "noreferrer" in page
    assert len(app.store.gifts.all()) == 2
    assert client.post("/gifts/99", data={"do": "got"}).status_code == 302


def test_removing_a_big_day_asks_about_its_ideas(app, client, robin):  # noqa: F811
    asked = client.post(f"/big-days/{robin}/delete").location
    assert app.store.big_days() and "Remove Robin&#39;s birthday?" in client.get(asked).text
    client.post(f"/big-days/{robin}/delete", data={"sure": "1"})
    assert not app.store.big_days() and not app.store.gifts.all()


def test_nobody_else_gets_a_hint(app, client, household, robin):  # noqa: F811
    sam, *_ = household
    assert client.post("/family/1/mine", data={"shows": "all"}).status_code == 302
    for path in ("/", "/gifts", f"/gifts?day={robin}", "/family", "/shared", "/big-days", "/alerts", "/widgets", "/find/1"):
        page = sam.get(path, follow_redirects=True)
        assert page.status_code == 200 and SECRET not in page.text and "Robin" not in page.text, path
    sam.post(f"/gifts/{app.store.gifts.all()[0]['id']}", data={"do": "remove"})
    assert len(app.store.gifts.all()) == 1
    # The writer's other pages may be open where the person can see them, or printed.
    for path in ("/", "/family", "/shared", "/big-days", "/alerts", "/widgets", "/year", "/print", "/screen", "/reminders", "/gifts?day=99"):
        page = client.get(path, follow_redirects=True)
        assert page.status_code == 200, path
        assert path == "/gifts?day=99" or SECRET not in page.text, path


def test_the_picture_for_a_screen_never_changes_with_ideas(app, client):  # noqa: F811
    day = datetime.now(NY).date() + timedelta(10)
    app.store.save_settings(timezone="America/New_York")
    app.store.add_big_days([("birthday", "Robin", 0, day.month, day.day, 0)])
    before = client.get("/preview/desk.png").data
    app.store.gifts.add(app.store.big_days()[0]["id"], SECRET)
    assert client.get("/preview/desk.png").data == before


def test_the_alert_two_weeks_before(app, client, sent):  # noqa: F811
    app.store.save_settings(timezone="America/New_York", morning="private", morning_at="09:00")
    app.store.add_big_days([("birthday", "Robin", 0, 5, 26, 1990), ("birthday", "Max", 0, 5, 26, 0), ("birthday", "Leap", 0, 2, 29, 0)])
    ids = {b["name"]: b["id"] for b in app.store.big_days()}
    client.post("/alerts", data=PHONE)
    phone, = app.accounts.phones()

    def alerted(*when, rewind=True):
        sent.clear()
        if rewind:
            app.accounts.checked(phone["id"], at(*when) - 60)
        alerts.send_due(app.accounts, at(*when))
        return [m for _, m in sent if m["tag"] == "big-day"]

    assert not alerted(2027, 5, 12, 9)  # nothing saved for it
    app.store.gifts.add(ids["Robin"], SECRET)
    m, = alerted(2027, 5, 12, 9)
    assert m["title"] == "A big day is two weeks away" and m["url"] == f"/gifts?day={ids['Robin']}"
    assert len(sent) == 2 and not alerted(2027, 5, 12, 9, 1, rewind=False)  # the morning summary goes out too, and each once
    assert not alerted(2027, 5, 11, 9) and not alerted(2027, 5, 13, 9)
    app.store.save_settings(alert_text="full")
    m, = alerted(2027, 5, 12, 9)
    assert m["title"] == "Robin's birthday is in two weeks"
    assert SECRET not in str(sent) and "gift" not in m["title"].lower() + m["body"].lower()
    app.store.gifts.add(ids["Max"], "Socks")
    m, = alerted(2027, 5, 12, 9)
    assert m["title"] == "2 big days are two weeks away" and m["body"] == "Max's birthday\nRobin's birthday" and m["url"] == "/gifts"
    for r in app.store.gifts.all():
        app.store.gifts.mark(r["id"], date(2027, 5, 26))
    assert not alerted(2027, 5, 12, 9)
    app.store.gifts.add(ids["Robin"], "Book")
    assert not alerted(2027, 5, 12, 9) and len(alerted(2028, 5, 12, 9)) == 1  # this year is taken care of, next year isn't
    app.store.gifts.add(ids["Leap"], "Frog")
    assert len(alerted(2027, 2, 14, 9)) == 1


def test_trouble_with_ideas_doesnt_hold_up_reminders(app, client, sent, monkeypatch):  # noqa: F811
    client.post("/reminders", data={"reminder": "other", "title": "Bins", "first_day": "2027-05-12", "times": ["09:00"],
                                    "repeat": "none", "until": "", "location": "", "alert": "0"})
    client.post("/alerts", data=PHONE)
    app.accounts.checked(app.accounts.phones()[0]["id"], at(2027, 5, 12, 8, 59))
    monkeypatch.setattr(gifts, "due", lambda *_: 1 / 0)
    alerts.send_due(app.accounts, at(2027, 5, 12, 9))
    assert len(sent) == 1
