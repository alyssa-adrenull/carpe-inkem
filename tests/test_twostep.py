"""Two-step sign-in: codes from an app, backup codes, and every way back in."""
import re
import sys

import pytest

from carpeinkem import accounts as accounts_module, twostep
from test_carpeinkem import add_email, app, ask, client, join, links, owner_of, posted  # noqa: F401


@pytest.fixture(autouse=True)
def now(monkeypatch):
    """A clock for codes that only moves when a test says so."""
    at = [60_000_000]
    monkeypatch.setattr(twostep, "step_now", lambda: at[0])
    return at


def turn_on(c, now, password="pw"):
    """Returns the app's secret and the backup codes."""
    secret = re.search(r'class="key">([A-Z2-7 ]+)<', c.get("/account/two-step").text)[1].replace(" ", "")
    page = c.post("/account/two-step", data={"code": twostep.code_for(secret, now[0]), "current": password}).text
    now[0] += 1
    return secret, re.findall(r"<li>(\w{5}-\w{5})</li>", page)


def half_in(app, name="owner", password="pw"):
    """Someone who has given the right password, and not a code yet."""
    c = app.test_client()
    assert c.post("/login", data={"name": name, "password": password}).location == "/login/code"
    return c


def signed_in(c):
    return "Sign out" in c.get("/").text


def test_codes_match_the_standard():
    secret = twostep.base64.b32encode(b"12345678901234567890").decode()  # from RFC 6238, last six digits
    for seconds, code in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
        assert twostep.code_for(secret, seconds // 30) == code


def test_signing_in_takes_a_code(app, client, now):
    other = app.test_client()
    other.post("/login", data={"password": "pw"})
    key = app.accounts.all()[0]["screen_key"]
    secret, backup = turn_on(client, now)
    assert len(set(backup)) == 10 and signed_in(client) and not signed_in(other)  # other devices are signed out
    c = half_in(app)
    assert c.get("/account").location == "/login"  # the password alone opens nothing
    c = half_in(app)
    good = twostep.code_for(secret, now[0])
    assert "That code isn" in c.post("/login/code", data={"code": "000000" if good != "000000" else "111111"}).text and not signed_in(c)
    c = half_in(app)
    assert c.post("/login/code", data={"code": f"{good[:3]} {good[3:]}"}).location == "/" and signed_in(c)
    assert "That code isn" in half_in(app).post("/login/code", data={"code": good}).text  # it works once
    now[0] += 3
    assert "That code isn" in half_in(app).post("/login/code", data={"code": good}).text
    assert app.test_client().get("/screen.png", headers={"X-Screen-Key": key}).status_code == 200  # screens don't need one


def test_setup_needs_the_password_and_a_right_code(app, client, now):
    secret = client.get("/account/two-step").text.split('class="key">')[1].split("<")[0].replace(" ", "")
    code = twostep.code_for(secret, now[0])
    client.post("/account/two-step", data={"code": code, "current": "wrong"})
    client.post("/account/two-step", data={"code": twostep.code_for(secret, now[0] + 9), "current": "pw"})
    assert not app.accounts.two_step.on(1)
    assert client.post("/login", data={"password": "pw"}).location == "/"  # an unfinished setup asks nobody for a code
    with app.accounts.db() as db:
        db.execute("UPDATE two_step SET expires = 1")
    client.post("/account/two-step", data={"code": code, "current": "pw"})
    assert not app.accounts.two_step.on(1)
    with app.accounts.db() as db:
        db.execute("UPDATE two_step SET expires = 1")
    app.accounts.two_step.drop_unfinished()
    with app.accounts.db() as db:
        assert not db.execute("SELECT * FROM two_step").fetchall()


def test_backup_codes(app, client, now):
    _, backup = turn_on(client, now)
    c = half_in(app)
    assert c.post("/login/code", data={"code": backup[0].upper().replace("-", " ")}).location == "/"
    assert "You have 9 left" in c.get("/").text
    assert "That code isn" in half_in(app).post("/login/code", data={"code": backup[0]}).text
    client.post("/account/two-step/codes", data={"current": "wrong"})
    assert app.accounts.two_step.codes_left(1) == 9
    new = re.findall(r"<li>(\w{5}-\w{5})</li>", client.post("/account/two-step/codes", data={"current": "pw"}).text)
    assert len(new) == 10 and "That code isn" in half_in(app).post("/login/code", data={"code": backup[1]}).text
    assert half_in(app).post("/login/code", data={"code": new[0]}).location == "/"
    with app.accounts.db() as db:
        assert new[1] not in str([tuple(r) for r in db.execute("SELECT * FROM backup_codes")])


def test_guessing_is_limited_without_locking_anyone_out(app, client, now):
    secret, backup = turn_on(client, now)
    wrong = next(c for c in ("000000", "111111", "222222", "333333") if not twostep.matching_step(secret, c))
    c = half_in(app)
    for i in range(20):  # from many addresses
        assert c.post("/login/code", data={"code": wrong}, environ_overrides={"REMOTE_ADDR": f"10.0.0.{i}"}).status_code == 200
    assert "Too many wrong codes" in c.post("/login/code", data={"code": twostep.code_for(secret, now[0])}).text
    assert c.post("/login/code", data={"code": backup[0]}).location == "/"
    c = half_in(app)  # and from one
    assert [c.post("/login/code", data={"code": "aaaaa-aaaaa"}).status_code for _ in range(11)] == [200] * 10 + [429]


def test_the_second_step_does_not_wait_forever(app, client, now, monkeypatch):
    secret, _ = turn_on(client, now)
    c, late = half_in(app), half_in(app)
    client.post("/account/password", data={"current": "pw", "password": "a longer one", "again": "a longer one"})
    assert c.post("/login/code", data={"code": twostep.code_for(secret, now[0])}).location == "/login"
    late = half_in(app, password="a longer one")
    with late.session_transaction() as s:
        s["half_at"] -= 601
    assert late.post("/login/code", data={"code": twostep.code_for(secret, now[0])}).location == "/login"


def test_turning_it_off_and_moving_to_a_new_phone(app, client, now):
    old, backup = turn_on(client, now)
    new, codes = turn_on(client, now)
    assert old != new and len(codes) == 10
    c = half_in(app)
    for gone in (twostep.code_for(old, now[0]), backup[0]):
        assert "That code isn" in c.post("/login/code", data={"code": gone}).text
    assert c.post("/login/code", data={"code": twostep.code_for(new, now[0])}).location == "/"
    client.post("/account/two-step/off", data={"current": "wrong"})
    assert app.accounts.two_step.on(1)
    client.post("/account/two-step/off", data={"current": "pw"})
    assert app.test_client().post("/login", data={"password": "pw"}).location == "/" and not app.accounts.two_step.codes_left(1)


def test_an_emailed_link_still_needs_a_code(posted, now):
    c = owner_of(posted)
    add_email(posted, c, "me@example.com")
    secret, backup = turn_on(c, now)
    ask(posted, "me@example.com")
    path, visitor = links(posted.messages[-1])[0], posted.test_client()
    new = {"password": "brand new one", "again": "brand new one"}
    assert "backup code" in visitor.get(path).text
    assert "That code isn" in visitor.post(path, data=new).text and posted.accounts.sign_in("owner", "pw")
    # A mistake elsewhere doesn't use up a backup code, or the link.
    visitor.post(path, data={"password": "short", "again": "short", "code": backup[0]})
    assert posted.accounts.two_step.codes_left(1) == 10
    assert visitor.post(path, data=new | {"code": twostep.code_for(secret, now[0])}).location == "/" and signed_in(visitor)
    half_in(posted, password="brand new one")


def test_the_owner_can_let_someone_back_in(app, client, now):
    sam, _, account, _ = join(app, client, "sam")
    turn_on(sam, now, "long enough")
    path = f"/people/{account['id']}/two-step-off"
    assert path in client.get("/people").text
    assert sam.post(path).status_code == 404 and client.post("/people/1/two-step-off").status_code == 404
    half_in(app, "sam", "long enough")
    client.post(path)
    assert app.test_client().post("/login", data={"name": "sam", "password": "long enough"}).location == "/"
    assert path not in client.get("/people").text
    turn_on(sam, now, "long enough")
    sam.post("/account/delete", data={"current": "long enough"})
    assert not app.accounts.two_step.everyone() and not app.accounts.two_step.codes_left(account["id"])


def test_the_owner_gets_back_in_from_the_server(app, client, now, monkeypatch, capsys):
    turn_on(client, now)
    monkeypatch.setenv("CARPEINKEM_DATA", str(app.accounts.folder))
    monkeypatch.setattr(sys, "argv", ["accounts", "owner"])
    assert accounts_module.main() == 0 and "still on" in capsys.readouterr().out and app.accounts.two_step.on(1)
    monkeypatch.setattr(sys, "argv", ["accounts", "owner", "--two-step-off"])
    assert accounts_module.main() == 0 and not app.accounts.two_step.on(1)
    monkeypatch.setattr(sys, "argv", ["accounts", "--two-step-off"])
    assert accounts_module.main() == 1
