from datetime import timedelta

from carpeinkem import badges, decor, pages, showers
from tests.test_small_wins import app, client, today  # noqa: F401


def lines(app, count):
    for n in range(1, count + 1):
        app.store.journal.save(today() - timedelta(n), "Zanzibar", "")


def test_each_has_a_page_a_picture_and_steps_that_go_up(app):
    ids = {p.id for some in pages.GROUPS.values() for p in some}
    assert badges.KINDS.keys() == badges.counts(app.store).keys() and badges.EARNING <= app.view_functions.keys()
    for kind in badges.KINDS.values():
        most = [n for n, _ in kind.steps]
        assert kind.page in ids and most == sorted(set(most)) and len(most) <= 4
        assert kind.picture[1].get("name", "star") in decor.STICKERS and kind.picture[1].get("picture", "drop-blue") in showers.PICTURES
    names = [name for kind in badges.KINDS.values() for _, name in kind.steps]
    assert len(names) == len(set(names))


def test_a_month_of_journaling(app, client):
    lines(app, 29)
    page = client.get("/badges").text
    assert "First drops of ink" in page and "29 of 30" in page and "A month of ink" not in page and "Zanzibar" not in page
    client.post(f"/journal/{today()}", data={"line": "Here", "back": "calendar"})
    assert 'data-words="New badge: A month of ink"' in client.get("/").text
    assert "New badge" not in client.get("/").text  # just once
    client.post(f"/journal/{today()}", data={"line": "Here again", "seen": "Here"})
    assert "New badge" not in client.get("/journal").text
    page = client.get("/badges").text
    assert "A month of ink" in page and "30 of 100" in page
    client.post(f"/journal/{today()}/remove")  # the badge goes with what it was for
    assert "A month of ink" not in client.get("/badges").text


def test_the_rest_are_counted_too(app, client):
    now, store = today(), app.store
    client.post(f"/goals/{store.goals.add(now.year, 'Swim')}/reached", data={"done": "1"})
    assert "New badge: Goal!" in client.get("/goals").text
    store.lists.add_habit("Read")
    habit = store.lists.habit_days()[0][0]
    for n in range(1, 7):
        store.lists.mark(habit, now - timedelta(n), True)
        store.moods.pick(now - timedelta(n), "blue")
    client.post(f"/widgets/habits/{habit}?done=1", data={"day": now})
    page = client.get("/widgets").text
    assert 'data-words="Read: 7 days in a row! New badge: Going strong"' in page
    client.post("/moods", data={"day": now, "color": "red"})
    assert "First splash of color" in client.get("/moods").text
    store.lists.mark(habit, now - timedelta(3), False)
    assert badges.counts(store) == {"journal": 0, "wins": 0, "photos": 0, "moods": 7, "goals": 1, "shelf": 0, "habits": 3}


def test_turning_them_off(app, client):
    lines(app, 6)
    assert 'href="/badges"' in client.get("/wins").text
    client.post("/badges", data={"on": "0"})
    client.post(f"/journal/{today()}", data={"line": "Here"})
    page = client.get("/journal").text
    assert "New badge" not in page and 'href="/badges"' not in page
    page = client.get("/badges").text
    assert "Turn on badges" in page and "ink" not in page.split("<h1>")[1].split("</main>")[0]
    client.post("/badges", data={"on": "1"})
    assert "First drops of ink" in client.get("/badges").text


def test_without_confetti_there_are_only_words(app, client):
    app.store.save_settings(confetti=False)
    lines(app, 6)
    client.post(f"/journal/{today()}", data={"line": "Here"})
    page = client.get("/journal").text
    assert "New badge: First drops of ink" in page and 'data-plain="1"' in page


def test_a_hidden_page_is_left_out_until_it_has_something(app, client):
    app.store.save_settings(menu_hidden=["moods_page"])
    assert "Pick a color" not in client.get("/badges").text
    app.store.moods.pick(today(), "blue")
    assert "Pick a color" in client.get("/badges").text


def test_they_show_nowhere_else(app, client):
    lines(app, 30)
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/badges"}
    assert {"/", "/print", "/family", "/display", "/alerts"} <= others
    assert not [path for path in others if b"A month of ink" in client.get(path).data]
    assert app.test_client().get("/badges").location == "/login"


def test_a_hidden_badges_page_stays_quiet(app, client):
    app.store.save_settings(menu_hidden=["badges_page"])
    lines(app, 6)
    client.post(f"/journal/{today()}", data={"line": "Here"})
    assert "New badge" not in client.get("/journal").text


def test_with_every_page_hidden_it_says_where_to_start(app, client):
    app.store.save_settings(menu_hidden=[k.page for k in badges.KINDS.values()])
    page = client.get("/badges").text
    assert "Turn on one of those pages" in page and "To start with" not in page
