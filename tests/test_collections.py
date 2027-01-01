"""Lists people name themselves."""
import re

import pytest

from carpeinkem.collections_page import read_link
from tests.test_carpeinkem import app, client, join  # noqa: F401


def start(c, name="Places to go", things="", **more):
    answer = c.post("/collections", data={"name": name, "things": things, "checks": "1"} | more)
    assert answer.status_code == 302
    return answer.location


def test_adding_changing_and_removing(app, client):
    mine = app.store.collections
    assert "Start your first one" in client.get("/collections").text
    path = start(client, "  Places  to <b>go</b> ", "Lisbon\n\n  The   coast \n")
    assert path == "/collections/1" and [t["title"] for t in mine.things(1)] == ["Lisbon", "The coast"]
    page = client.get(path).text
    assert "Places to &lt;b&gt;go" in page and "Lisbon" in page
    client.post(f"{path}/things", data={"title": "Kyoto", "note": "In <i>spring</i>", "link": "www.example.com/kyoto"})
    page = client.get(path).text
    assert 'href="https://www.example.com/kyoto" target="_blank" rel="noopener noreferrer">example.com<' in page and "In &lt;i&gt;spring" in page
    client.post(f"{path}/things/1/check", data={"done": "1"})
    assert [t["title"] for t in mine.things(1)] == ["The coast", "Kyoto", "Lisbon"]  # checked off, so last
    assert "1 of 3 checked off" in client.get("/collections").text
    client.post(f"{path}/uncheck")
    assert not any(t["done"] for t in mine.things(1))
    client.post(f"{path}/things/2", data={"title": "The south coast", "note": "", "link": ""})
    client.post(f"{path}/things/1/delete")
    assert [t["title"] for t in mine.things(1)] == ["The south coast", "Kyoto"]
    client.post(path, data={"name": "Trips"})
    assert (mine.one(1)["name"], mine.one(1)["checks"]) == ("Trips", 0) and 'class="tick"' not in client.get(path).text
    assert client.post(f"{path}/delete").location == "/collections" and not mine.all() and not mine.things(1)
    assert client.get(path).location == "/collections" and "there anymore" in client.get("/collections").text
    assert start(client) == "/collections/2"  # an old link never opens a new one


def test_what_was_typed_stays(client):
    page = client.post("/collections", data={"name": " ", "things": "Lisbon"}).text
    assert "Give your collection a name" in page and ">Lisbon</textarea>" in page
    page = client.post(start(client) + "/things", data={"title": "Kyoto", "note": "Spring", "link": "javascript:alert(1)"}).text
    assert "look right" in page and 'value="Kyoto"' in page and 'value="Spring"' in page


def test_links():
    assert read_link(" example.com/a ") == "https://example.com/a" and read_link("http://example.com") == "http://example.com" and read_link("") == ""
    for wrong in "javascript:alert(1)", "javascript://example.com/%0aalert(1)", "data:text/html,x", "https://", "nope", "https://exa mple.com", "http://[", "example.com/" + "a" * 1000:
        with pytest.raises(ValueError):
            read_link(wrong)


def test_picking_one(app, client):
    path = start(client, things="Lisbon\nKyoto\nOslo")
    client.post(f"{path}/things/3/check", data={"done": "1"})
    said = lambda last: re.search(r'class="said">(\w+)<', client.get(f"{path}?pick={last}").text)[1]
    assert {said(0) for _ in range(40)} == {"Lisbon", "Kyoto"} and {said(1) for _ in range(9)} == {"Kyoto"}


def test_sharing_one(app, client):
    sam, _, _, _ = join(app, client, "sam")
    path = start(client, "Where to eat", "Noodle bar\nTaqueria")
    client.post("/shared", data={"name": "Home"})
    home = app.accounts.shared.of(app.accounts.all()[0]["id"])[0]["id"]
    client.post(f"{path}/things/1/check", data={"done": "1"})
    assert sam.get(path).location == "/collections" and "Where to eat" not in sam.get("/collections").text
    moved = client.post(path, data={"name": "Where to eat", "checks": "1", "calendar": str(home)}).location
    assert moved.endswith(f"?cal={home}") and not app.store.collections.all()
    page = client.get(moved).text
    assert "Noodle bar" in page and page.count('aria-pressed="true"') == 1 and "Shared on Home" in client.get("/collections").text
    # Someone who isn't on that calendar can't read or change it.
    assert sam.get(moved).status_code == 404 and sam.post(moved.replace("?", "/things?"), data={"title": "Hm"}).status_code == 404
    assert sam.post("/collections", data={"name": "Hm", "calendar": str(home)}).status_code == 404
    assert "Noodle bar" in client.get(f"/paper/collection?fill=1&of={home}-1").text


def test_on_paper(app, client):
    start(client, "Quotes", "Seize the day", checks="")
    start(client, "Trips", "Lisbon")
    client.post("/collections/2/things/2/check", data={"done": "1"})
    empty, every, one = (client.get(f"/paper/collection{q}").text for q in ("", "?fill=1", "?fill=1&of=2"))
    assert "Quotes" not in empty and "Trips" not in empty and 'name="of"' not in empty
    assert every.count('<section class="sheet"') == 2 and "Seize the day" in every and "Lisbon" in every
    assert one.count('<section class="sheet"') == 1 and "Lisbon" in one and "Seize the day" not in one and one.count('<i class="yes">') == 1


def test_they_show_nowhere_else(app, client):
    """The privacy page promises it."""
    client.post("/shared", data={"name": "Home"})
    home = app.accounts.shared.of(app.accounts.all()[0]["id"])[0]["id"]
    picture = client.get("/screen.png").data
    start(client, "Zanzibar", "Zanzibar")
    start(client, "Zanzibar", "Zanzibar", calendar=str(home))
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/collections", "/trips"}  # trips offer them to start a packing list from
    assert {"/", "/print", "/family", "/more"} <= others and not [path for path in others if b"Zanzibar" in client.get(path).data]
    assert client.get("/screen.png").data == picture and app.test_client().get("/collections").location == "/login"
