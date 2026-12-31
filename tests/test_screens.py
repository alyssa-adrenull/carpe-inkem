"""Screens that each have a key of their own: pairing with a code, addresses, and removing them."""
import html
import re

import pytest

from carpeinkem import screens
from test_carpeinkem import app, client, join  # noqa: F401

SIZE = "/display.png?w=800&h=480"


@pytest.fixture(autouse=True)
def shared_address():
    """Accounts here are new ones, without the old address."""


def show_code(app, agent="Mozilla/5.0 (iPad; CPU OS 18_5)"):
    c = app.test_client()
    assert c.get("/display").status_code == 200 and c.get(SIZE).status_code == 403
    return c, c.post("/display/pair", headers={"User-Agent": agent})


def made(c, kind, name=""):
    return html.unescape(re.search(r'id="address" readonly value="([^"]+)"', c.post("/screens/add", data={"kind": kind, "name": name}).text)[1])


def test_pairing(app, client):
    tablet, answer = show_code(app)
    cookie, code = answer.headers["Set-Cookie"], answer.json["code"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    assert answer.json["where"] == "localhost/screen" and code not in answer.json["qr"]
    key = re.match("screen=([^;]+)", cookie)[1]
    assert key not in answer.text and tablet.get(SIZE).status_code == 403  # nothing until someone types it in
    assert tablet.post("/screens/pair", data={"code": code}).location == "/login"
    client.post("/screens/pair", data={"code": f" {code.lower().replace('-', '')} "})
    assert tablet.get(SIZE).status_code == 200 and tablet.get("/display/lists").status_code == 200
    page = client.get("/screen").text
    assert "<b>iPad</b>" in page and key not in page
    with app.accounts.db() as db:
        assert key not in str([tuple(r) for r in db.execute("SELECT * FROM screens")])
    # The key is only good as this browser's cookie.
    other = app.test_client()
    assert other.get(SIZE, headers={"X-Screen-Key": key}).status_code == 403
    assert other.get(f"/screen.png?key={key}").status_code == tablet.get("/screen.png").status_code == 403
    # Codes work once.
    second, answer = show_code(app)
    client.post("/screens/pair", data={"code": code})
    assert second.get(SIZE).status_code == 403 and len(app.accounts.screens.of(1)) == 1
    client.post("/screens/pair", data={"code": answer.json["code"], "name": "Kitchen"})
    client.post(f"/screens/{app.accounts.screens.of(1)[0]['id']}/remove")
    assert tablet.get(SIZE).status_code == 403 and second.get(SIZE).status_code == 200


def test_codes_run_out_and_are_limited(app, client):
    tablet, answer = show_code(app)
    waiting = app.accounts.screens._pairing
    waiting.update({code: (*who, 1) for code, (*who, _) in waiting.items()})
    client.post("/screens/pair", data={"code": answer.json["code"]})
    assert tablet.get(SIZE).status_code == 403
    codes = [client.post("/screens/pair", data={"code": "zzzzzz"}).status_code for _ in range(12)]
    assert codes[0] == 302 and codes[-1] == 429
    assert [tablet.post("/display/pair").status_code for _ in range(30)][-1] == 429
    assert app.test_client().post("/display/pair", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_a_screen_belongs_to_whoever_types_its_code(app, client):
    sam, *_ = join(app, client, "sam")
    tablet, answer = show_code(app)
    sam.post("/screens/pair", data={"code": answer.json["code"], "name": "Sam's"})
    [screen] = app.accounts.screens.of(2)
    client.post(f"/screens/{screen['id']}/remove")
    assert tablet.get(SIZE).status_code == 200 and not app.accounts.screens.of(1)
    sam.post("/account/delete", data={"current": "long enough"})
    assert tablet.get(SIZE).status_code == 403 and not app.accounts.screens.of(2)


def test_show_on_this_device(app, client):
    for _ in range(2):  # once is enough
        assert client.post("/screens/here").location == "/display"
    assert client.get(SIZE).status_code == 200 and len(app.accounts.screens.of(1)) == 1


def test_addresses_for_eink_and_raspberry_pi(app, client):
    eink, pi = made(client, "eink", "Desk"), made(client, "pi")
    assert app.test_client().get(eink).status_code == 200
    ekey, pkey = eink.split("key=")[1], pi.split("#")[1]
    device = app.test_client()
    assert device.get(SIZE, headers={"X-Screen-Key": pkey}).status_code == 200
    # Each only does its own job, so an e-ink address can't check anything off.
    assert device.get("/display/lists", headers={"X-Screen-Key": ekey}).status_code == 403
    assert device.get("/screen.png", headers={"X-Screen-Key": pkey}).status_code == 403
    page = client.get("/screen").text
    assert "<b>Desk</b>" in page and "<b>Raspberry Pi</b>" in page and ekey not in page and pkey not in page
    client.post("/screens/1/remove")
    assert device.get(eink).status_code == 403 and device.get(SIZE, headers={"X-Screen-Key": pkey}).status_code == 200
    assert client.post("/screens/add", data={"kind": "paired"}).status_code == 400


def test_new_accounts_have_no_shared_address(app, client):
    key = app.accounts.all()[0]["screen_key"]
    assert key.startswith(screens.OFF) and "old shared address" not in client.get("/screen").text
    assert app.test_client().get("/screen.png", headers={"X-Screen-Key": key}).status_code == 403
    with app.accounts.db() as db:
        db.execute("UPDATE accounts SET screen_key = 'from-before'")
    old = {"X-Screen-Key": "from-before"}
    assert "old shared address" in client.get("/screen").text
    assert app.test_client().get(SIZE, headers=old).status_code == app.test_client().get("/screen.png", headers=old).status_code == 200


def test_the_number_of_screens_is_limited(app, client):
    for _ in range(screens.MAX_SCREENS):
        app.accounts.screens.add(1, screens.PI, "x")
    tablet, answer = show_code(app)
    client.post("/screens/pair", data={"code": answer.json["code"]})
    assert tablet.get(SIZE).status_code == 403 and "Remove one first" in client.get("/screen").text


def test_show_on_this_device_is_at_the_top_of_the_page(client):
    client.post("/settings", data={"display": "live"})
    page = client.get("/screen").text
    assert page.count("Show on this device") == 1
    assert page.index("Show on this device") < page.index("Template</h2>")


def test_full_screen_on_the_calendar_page(app, client):
    mine = {"X-Screen-Mine": "1"}
    assert 'id="whole"' in client.get("/").text
    page = client.get("/display")
    assert page.headers["X-Frame-Options"] == "SAMEORIGIN" and client.get("/").headers["X-Frame-Options"] == "DENY"
    before = len(app.accounts.screens.of(1))
    assert client.get(SIZE, headers=mine).status_code == 200 and client.get("/display/lists", headers=mine).status_code == 200
    assert len(app.accounts.screens.of(1)) == before  # it isn't one of their screens
    # Only while they're signed in, and never for anyone else.
    assert app.test_client().get(SIZE, headers=mine).status_code == 403
    client.post("/logout")
    assert client.get(SIZE, headers=mine).status_code == 403
