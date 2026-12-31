import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import carpeinkem
from carpeinkem.server import create_app

SCRIPT = Path(carpeinkem.__file__).parent / "web" / "periods.js"


def run(code: str):
    """What the browser's script makes of `code`, which gets it as P and gives its answer to say()."""
    if not shutil.which("node"):
        pytest.skip("needs Node")
    done = subprocess.run(["node", "-e", "const P = require(process.argv[1]), say = x => console.log(JSON.stringify(x));"
                           "const back = n => new Date(Date.UTC(2026, 11, 31 - n)).toISOString().slice(0, 10), today = back(0);"
                           f"(async () => {{ {code} }})().catch(e => {{ console.error(e); process.exit(1); }})", str(SCRIPT)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_only_the_passphrase_or_the_code_opens_it():
    found = run("""
        const made = await P.create('correct horse battery'), box = await P.withDates(made.box, made.key, [['2026-12-01', '2026-12-05']]);
        const dates = async (...how) => (await P.open(...how))?.dates ?? null;
        const again = await P.withWords(box, made.key, 'a whole new passphrase'), code = await P.withNewCode(again, made.key);
        say({ box, code: made.code, right: await dates(box, 'correct horse battery'), wrong: await dates(box, 'correct horse batterz'),
              coded: await dates(box, ' ' + made.code.toLowerCase().replaceAll('-', ' '), true), swapped: await dates(box, made.code),
              old: await dates(again, 'correct horse battery'), changed: await dates(again, 'a whole new passphrase'),
              kept: await dates(again, made.code, true), gone: await dates(code.box, made.code, true), fresh: await dates(code.box, code.code, true) });""")
    dates = [["2026-12-01", "2026-12-05"]]
    assert [k for k, v in found.items() if v == dates] == ["right", "coded", "changed", "kept", "fresh"]
    assert [k for k, v in found.items() if v is None] == ["wrong", "swapped", "old", "gone"]
    assert re.fullmatch(r"([0-9A-HJKMNP-TV-Z]{4}-){5}[0-9A-HJKMNP-TV-Z]{4}", found["code"])
    from carpeinkem import periods
    periods.check(found["box"])  # the server takes what the browser makes


def test_the_size_says_nothing():
    small, large = run("""
        const made = await P.create('correct horse battery'), size = async dates => JSON.stringify(await P.withDates(made.box, made.key, dates)).length;
        say([await size([]), await size(Array(100).fill(['2026-12-01', '2026-12-05']))]);""")
    assert small == large


def test_the_next_one_is_guessed_from_past_ones():
    none, one, usual, missed, late, too_late = run("""
        const look = (...starts) => P.outlook(starts.map(n => [back(n), back(n - 4)]), today);
        say([look(), look(20), look(76, 48, 20), look(132, 76, 48, 20), look(61, 33), look(128, 100)]);""")
    assert none["expected"] is one["expected"] is too_late["expected"] is None
    assert usual["cycle"] == missed["cycle"] == 28 and usual["expected"] == ["2027-01-08", "2027-01-12"] and usual["day"] == 0
    assert late["expected"][0] == "2026-12-26"


def test_one_without_a_last_day():
    now, forgotten, shown, starts = run("""
        const months = P.months([[back(2), '']], null, today, 6);
        say([P.outlook([[back(2), '']], today), P.outlook([[back(12), '']], today),
             months.flatMap(m => m.weeks.flat()).filter(d => d?.kind).map(d => d.day), months.map(m => [m.first, m.weeks[0].findIndex(d => d)])]);""")
    assert now["day"] == 3 and forgotten["day"] == 0 and forgotten["open"] == "2026-12-19"
    assert shown == ["2026-12-29", "2026-12-30", "2026-12-31"]
    assert starts == [["2026-11-01", 0], ["2026-12-01", 2], ["2027-01-01", 5]]  # weeks that start on Sunday


def test_mistakes_are_caught():
    bad, good = run("""
        const saved = [[back(30), back(26)]], fails = (...a) => { try { P.put(saved, ...a); return false; } catch { return true; } };
        say([[fails(back(-1), '', today), fails(back(3), back(5), today), fails(back(28), back(24), today), fails(back(27), '', today),
              fails(back(90), back(50), today), fails(back(60), '', today), fails('', '', today), fails('2026-02-31', '', today)],
             P.put(P.put(saved, back(2), '', today), back(31), back(27), today, back(30))]);""")
    assert all(bad) and good == [["2026-11-30", "2026-12-04"], ["2026-12-29", ""]]


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.get(1))
    return app


@pytest.fixture
def client(app):
    client = app.test_client()
    client.post("/login", data={"password": "pw"})
    return client


def box():
    """The shape of a locked one, with nothing in it."""
    def some(**sizes):
        return {k: base64.b64encode(os.urandom(n)).decode() for k, n in sizes.items()}
    return {"v": 1, "pass": some(salt=16, iv=12, key=48), "code": some(salt=16, iv=12, key=48), "dates": some(iv=12, data=4096 + 16)}


def test_turning_it_on_and_off(app, client):
    assert app.test_client().get("/periods").location == "/login"
    assert "See how it works" in client.get("/account").text and app.store.periods.saved() is None
    first, second = box(), box()
    assert client.post("/periods", json={"box": first, "rev": 0}).status_code == 204
    assert first["dates"]["data"] in client.get("/periods").text and "Open period tracking" in client.get("/account").text
    # Another device that hasn't seen the latest can't undo it.
    assert client.post("/periods", json={"box": second, "rev": 0}).status_code == 409
    assert client.post("/periods", json={"box": second, "rev": 1}).status_code == 204
    assert client.post("/periods", json={"box": first, "rev": 1}).status_code == 409
    assert app.store.periods.saved() == {"box": second, "rev": 2}
    assert client.post("/periods/off", data={"again": "1"}).location == "/periods" and app.store.periods.saved() is None
    client.post("/periods", json={"box": first, "rev": 0})
    assert client.post("/periods/off").location == "/account#periods" and app.store.periods.saved() is None


def test_only_locked_dates_are_taken(app, client):
    """So a mistake in the page can't leave readable ones here."""
    good = box()
    for bad in ({}, None, [], "x", good | {"v": 2}, good | {"first": "2026-12-01"}, good | {"dates": [["2026-12-01", ""]]}, good | {"pass": good["pass"] | {"key": "correct horse"}},
                good | {"dates": good["dates"] | {"data": base64.b64encode(b"2026-12-01").decode()}}, good | {"code": good["pass"] | {"words": "x"}}):
        assert client.post("/periods", json={"box": bad, "rev": 0}).status_code == 400, bad
    assert client.post("/periods", json=[]).status_code == client.post("/periods", json={"box": good, "rev": None}).status_code == 400
    assert app.store.periods.saved() is None


def test_the_page_never_offers_to_send_a_secret(client):
    """Boxes without a name are never part of a form, even when the script doesn't run."""
    page = client.get("/periods").text
    main = page[page.index("<main>"):page.index("</main>")]
    named = re.findall(r"<(?:input|select|textarea|button)[^>]*\bname=[^>]*>", main)
    assert named == ['<input type="hidden" name="again" value="1">']


def test_nothing_else_shows_it(app, client):
    """The privacy page promises this."""
    client.post("/shared", data={"name": "Home"})
    token = client.post("/people/invite").text.split("/join/")[1].split('"')[0]
    other = app.test_client()
    other.post(f"/join/{token}", data={"name": "sam", "password": "long enough", "again": "long enough"})
    pages = ["/", "/year", "/print", "/shared", "/family", "/screen", "/widgets", "/reminders", "/big-days", "/alerts", "/people", "/look", "/groceries", "/find/1"]
    pictures = [f"/preview/{name}.png" for name in ("desk", "month", "week", "today", "agenda", "family")]
    assert all(client.get(p).status_code == 200 for p in pages + pictures)
    get = lambda p: re.sub(rb"\.png\?\d+", b".png", client.get(p).data)  # the address of a preview has the time in it
    before = {p: get(p) for p in pages + pictures}
    saved = box()
    client.post("/periods", json={"box": saved, "rev": 0})
    for p, was in before.items():
        assert get(p) == was, p
    assert saved["dates"]["data"] not in other.get("/periods").text


def test_privacy_page_says_what_was_promised(app):
    page = app.test_client().get("/privacy").text
    assert 'id="periods"' in page and "don't look at it, and we don't sell it" in page and "never sent to this site" in page
