"""Cards to print and fold for big days."""
import json
import re
from datetime import date, timedelta

import pytest
from test_carpeinkem import app, client, household, today  # noqa: F401

from carpeinkem import cards, decor, palettes


def test_every_pun_can_be_printed():
    for kind, (puns, *_) in cards.KINDS.items():
        assert len({p.front for p in puns}) == len(puns), kind
        for p in puns:
            assert p.picture in decor.STICKERS and p.color in palettes.HUES, p
            assert len(p.front) <= cards.LONGEST["front"] and len(p.inside) <= cards.LONGEST["inside"], p


def add(store, kind, name, day, since=0, year=0):
    store.add_big_days([(kind, name, year, day.month, day.day, since)])
    return next(b["id"] for b in store.big_days() if b["name"] == name)


def said(page, what):
    return re.search(rf'data-field="{what}">([^<]*)<', page)[1]


def test_a_card_for_a_big_day(app, client):  # noqa: F811
    soon = date(2027, 1, 10)
    robin = add(app.store, "birthday", "Robin <b>", soon, 1996)
    app.store.gifts.add(robin, "Purple telescope")
    page = client.get(f"/cards/{robin}").text
    assert said(page, "greeting") == "Happy birthday, Robin &lt;b&gt;!" and "Robin <b>" not in page and "Purple telescope" not in page
    puns = json.loads(re.search(r"const puns = (\[.*?\]), files", page)[1])
    assert {"front", "inside", "picture", "color"} == set(puns[0]) and len(puns) == len(cards.KINDS["birthday"][0])
    assert re.search(r'name="years" > Show their age', page) and re.search(r'id="years" hidden', page)  # an age only shows if they ask
    pair = add(app.store, "anniversary", "Sam & Jo", soon, 2002)
    page = client.get(f"/cards/{pair}").text
    assert 'name="years" checked' in page and 'id="years" hidden' not in page and "Happy anniversary, Sam &amp; Jo!" in page
    page = client.get(f'/cards/{add(app.store, "once", "Moving day", soon, year=2027)}').text
    assert said(page, "greeting") == "Congratulations!" and "Moving day" in page and 'name="years"' not in page
    listed = client.get("/cards").text
    assert all(f'href="/cards/{b["id"]}"' in listed for b in app.store.big_days()) and "Purple telescope" not in listed
    assert f'href="/cards/{robin}"' in client.get("/big-days").text and 'href="/cards"' in client.get("/paper").text


@pytest.mark.parametrize("away, says, years", [(-20, None, 31), (-14, "14 days ago", 30), (-1, "Yesterday", 30), (0, "Today", 30), (1, "Tomorrow", 30), (60, "In 60 days", 30)])
def test_a_late_card_is_still_for_this_year(app, away, says, years):  # noqa: F811
    now = date(2027, 6, 15)
    day = now + timedelta(away)
    b = {"kind": "birthday", "name": "Robin", "title": "Robin's birthday", "year": 0, "month": day.month, "day": day.day, "since": 1997}
    found = cards.coming(app.store, b, now)
    assert found.year - b["since"] == years and (says is None or cards.when(found, now) == says)
    assert cards.when(cards.coming(app.store, b | {"year": 2020, "since": 0}, now), now) == "Over"


def test_cards_for_someone_else_and_nobody_elses(app, client, household):  # noqa: F811
    for kind in cards.KINDS:
        page = client.get(f"/cards/{kind}")
        assert page.status_code == 200 and said(page.text, "greeting") == cards.KINDS[kind][2]
    robin = add(app.store, "birthday", "Robin", date(2027, 1, 10))
    kim = household[3]
    assert kim.get(f"/cards/{robin}").status_code == 404 and "Robin" not in kim.get("/cards").text
    assert client.get("/cards/nope").status_code == client.get("/cards/0").status_code == client.get("/cards/picture/nope.png").status_code == 404
    assert app.test_client().get("/cards").location == "/login"
    assert client.get("/cards/picture/cake.png").data[:4] == b"\x89PNG"


def test_it_remembers_the_paper_and_the_fold(client):  # noqa: F811
    client.get("/cards/birthday?paper=a4&fold=half")
    page = client.get("/cards/birthday").text
    assert '<option value="half" selected>' in page and '<option value="a4" selected>' in page


@pytest.mark.simple
def test_newcomers_see_cards_once_they_turn_them_on(app, client, household):  # noqa: F811
    kim, store = household[3], next(app.accounts.store(a) for a in app.accounts.all() if a["name"] == "kim")
    robin = add(store, "birthday", "Robin", date(2027, 1, 10))
    assert "/cards" not in kim.get("/big-days").text and kim.get(f"/cards/{robin}").status_code == 200
    store.save_settings(simple=False)
    assert f'href="/cards/{robin}"' in kim.get("/big-days").text
