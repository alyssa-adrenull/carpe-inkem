import io
import json
import time
import urllib.error
from types import SimpleNamespace

import pytest

from carpeinkem import alerts, backup, push
from carpeinkem.server import create_app

DAY = 86400


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "STATUS", tmp_path / "status.json")
    monkeypatch.setenv(backup.KEY_FILE, str(tmp_path / "site.key"))  # one key for the data and its copy
    return tmp_path


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path / "data", "first password")


def client_for(app, name="owner", password="first password"):
    client = app.test_client()
    assert client.post("/login", data={"name": name, "password": password}).status_code == 302
    return client


def test_a_copy_holds_everything_and_nothing_deleted(app, tmp_path):
    store = app.accounts.store(app.accounts.all()[0])
    event = {"title": "Dentist", "location": "", "first_day": "2027-01-04", "last_day": "2027-01-04", "repeat": "none"}
    store.save_event(event)
    store.delete_event(store.save_event(event | {"title": "Secret surprise"}))
    (tmp_path / "data" / "templates").mkdir()
    (tmp_path / "data" / "templates" / "mine.py").write_text("x = 1")
    (tmp_path / "data" / "elsewhere").symlink_to("/etc/passwd")
    copy = tmp_path / "copy"
    backup.copy_data(tmp_path / "data", copy)
    assert backup.check_data(copy) == "1 account and 1 event"
    assert (copy / "templates" / "mine.py").read_text() == "x = 1" and not (copy / "elsewhere").exists()
    assert b"Secret surprise" not in (copy / "users" / "1" / "carpeinkem.db").read_bytes()
    assert create_app(copy).accounts.sign_in("owner", "first password")


def test_someone_who_joins_during_a_copy_leaves_no_folder_behind(app, tmp_path):
    """The next person to join after a restore would get the same number, and see what's in it."""
    copy = tmp_path / "copy"
    app.accounts.store({"id": 1}).settings()
    (tmp_path / "data" / "users" / "2").mkdir()
    app.accounts.store({"id": 2}).save_settings(clock=24)
    backup.copy_data(tmp_path / "data", copy)
    assert [p.name for p in (copy / "users").iterdir()] == ["1"]


def test_a_damaged_or_empty_backup_is_noticed(app, tmp_path):
    with pytest.raises(ValueError):
        backup.check_data(tmp_path)
    path = tmp_path / "data" / "accounts.db"
    path.write_bytes(path.read_bytes()[:5000] + b"x" * 9000)
    with pytest.raises(Exception, match="damaged|malformed|not a database|I/O"):
        backup.check_data(tmp_path / "data")


def test_owner_sees_when_backups_worked_and_when_they_stop(app):
    client = client_for(app)
    assert "These are off" in client.get("/people").text and "Backblaze" not in client.get("/privacy").text
    now = time.time()
    backup.save_status(on=now - 9 * DAY, tried=now, worked=now, tested=now)
    page = client.get("/people").text
    assert "Last backup:" in page and "A test restore worked" in page and "have stopped" not in page
    assert "Backblaze" in client.get("/privacy").text and "five weeks" in client.get("/privacy").text

    # One bad night shows on the People page only.
    backup.save_status(worked=now - DAY, error="reaching Backblaze")
    assert "failed while reaching Backblaze" in client.get("/people").text and "have stopped" not in client.get("/").text
    backup.save_status(worked=now - 3 * DAY)
    assert "Backups have stopped" in client.get("/").text
    # The timer itself can die, without an error.
    backup.save_status(error="")
    assert "Nothing has run since then" in client.get("/people").text

    link = app.accounts.make_link()
    app.accounts.use_link(link, "sam", "long enough")
    assert "Backups have stopped" not in client_for(app, "sam", "long enough").get("/").text
    assert "Backups have stopped" not in app.test_client().get("/login").text


def test_unreadable_status_counts_as_stopped():
    assert not backup.stopped()
    backup.STATUS.write_text("{")
    assert backup.stopped()


def test_only_the_owners_phones_hear_about_backups(app, monkeypatch):
    app.accounts.use_link(app.accounts.make_link(), "sam", "long enough")
    monkeypatch.setattr(app.accounts, "phones", lambda account=None: [{"account": account}])
    sent = []
    monkeypatch.setattr(push, "send", lambda key, phone, message: sent.append((phone["account"], message["title"])))
    alerts.warn_about_backups(app.accounts)
    assert sent == [(1, "Backups have stopped")]


def answers(monkeypatch, files=(), kind="allPrivate", days=1, **allowed):
    allowed = {"buckets": [{"id": "1", "name": "mine"}], "capabilities": sorted(backup.NEEDS), "namePrefix": None} | allowed

    def b2(url, headers, body=None):
        if url == backup.AUTHORIZE:
            return {"accountId": "a", "authorizationToken": "t", "apiInfo": {"storageApi": {
                "apiUrl": "https://api", "s3ApiUrl": "https://s3.us-west-001.backblazeb2.com", "allowed": allowed}}}
        if url.endswith("b2_list_file_names"):
            return {"files": [{"fileName": f} for f in files]}
        rules = [{"fileNamePrefix": "", "daysFromHidingToDeleting": days}] if days else []
        return {"buckets": [{"bucketType": kind, "lifecycleRules": rules}]}

    monkeypatch.setattr(backup, "b2", b2)
    return backup.look_up_bucket("id", "key")


def test_the_backblaze_key_is_checked_first(monkeypatch):
    found = answers(monkeypatch)
    assert found == {"name": "mine", "repository": "s3:https://s3.us-west-001.backblazeb2.com/mine/carpeinkem",
                     "used": False, "advice": []}
    assert answers(monkeypatch, files=["carpeinkem/config"])["used"]
    assert "last version" in answers(monkeypatch, days=None)["advice"][0]
    for wrong, words in (({"buckets": None}, "one bucket"), ({"buckets": [{"id": "1", "name": "a"}, {"id": "2", "name": "b"}]}, "one bucket"),
                         ({"namePrefix": "x"}, "prefix"), ({"capabilities": ["listFiles", "readFiles"]}, "Read and Write"),
                         ({"kind": "allPublic"}, "public")):
        with pytest.raises(backup.Stop, match=words):
            answers(monkeypatch, **wrong)

    def refuse(*_):
        raise urllib.error.HTTPError("", 401, "", {}, io.BytesIO())

    monkeypatch.setattr(backup, "b2", refuse)
    with pytest.raises(backup.Stop, match="didn't accept"):
        backup.look_up_bucket("id", "key")


def test_a_practice_run_needs_only_a_key_that_reads(monkeypatch):
    asked = {"buckets": [{"id": "1", "name": "mine"}], "capabilities": ["listFiles", "readFiles"], "namePrefix": None}
    monkeypatch.setattr(backup, "b2", lambda url, headers, body=None: {"files": [], "buckets": [{"bucketType": "allPrivate"}]} | {
        "accountId": "a", "authorizationToken": "t", "apiInfo": {"storageApi": {"apiUrl": "", "s3ApiUrl": "", "allowed": asked}}})
    assert backup.look_up_bucket("id", "key", backup.READS)["name"] == "mine"
    asked["capabilities"] = ["writeFiles"]
    with pytest.raises(backup.Stop, match="Read Only"):
        backup.look_up_bucket("id", "key", backup.READS)


def test_restored_files_go_to_this_servers_user(tmp_path, monkeypatch):
    """On a new server, the site's user can have another number than on the one that made the backup."""
    (tmp_path / "data" / "users").mkdir(parents=True)
    (tmp_path / "data" / "accounts.db").touch()
    given = []
    monkeypatch.setattr(backup.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=12, pw_gid=34) if name == backup.SITE_USER else None)
    monkeypatch.setattr(backup.os, "chown", lambda path, user, group, follow_symlinks: given.append((path, user, group, follow_symlinks)))
    backup.give_to_site(tmp_path / "data")
    assert {g[0] for g in given} == {str(tmp_path / "data" / p) for p in ("", "users", "accounts.db")}
    assert {g[1:] for g in given} == {(12, 34, False)}


def test_a_practice_copy_says_so_and_sends_nothing(tmp_path, monkeypatch):
    from carpeinkem import server

    started = []
    monkeypatch.setenv("CARPEINKEM_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CARPEINKEM_PASSWORD", "first password")
    monkeypatch.setenv("CARPEINKEM_POSTMARK_TOKEN", "token")
    monkeypatch.setenv("CARPEINKEM_MAIL_FROM", "site@calendar.test")
    monkeypatch.setenv("CARPEINKEM_URL", "https://calendar.test")
    monkeypatch.setattr(server.threading, "Thread", lambda **job: started.append(job["target"]) or type("T", (), {"start": lambda self: None})())
    pages = []
    monkeypatch.setattr("waitress.serve", lambda app, **_: pages.append(app.test_client().get("/login").text))
    assert server.main() == 0 and started and "practice copy" not in pages[0] and "Forgot" in pages[0]
    started.clear()
    monkeypatch.setenv("CARPEINKEM_PRACTICE", "1")
    assert server.main() == 0 and not started and "practice copy" in pages[1] and "Forgot" not in pages[1]


def test_a_failed_backup_says_where_it_failed(monkeypatch):
    def fail(*_, **__):
        raise backup.Stop("no")

    monkeypatch.setattr(backup, "restic", fail)
    before = time.time() - DAY
    backup.save_status(on=before, worked=before)
    with pytest.raises(backup.Stop):
        backup.run()
    saved = json.loads(backup.STATUS.read_text())
    assert saved["error"] == "reaching Backblaze" and saved["worked"] == before and saved["tried"] > before
