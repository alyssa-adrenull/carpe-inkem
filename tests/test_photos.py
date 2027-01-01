"""A photo a day, and the encrypted files the pictures are in."""
import io
import os
import random
import shutil
import time
from datetime import date, timedelta

import pytest
from PIL import Image

from carpeinkem import backup, lists, photos, vault
from carpeinkem.server import create_app
from carpeinkem.year import review
from tests.test_carpeinkem import join, jpeg
from tests.test_download import save
from tests.test_small_wins import app, client, today  # noqa: F401


@pytest.fixture(autouse=True)
def roomy(monkeypatch):
    monkeypatch.setattr(photos, "ROOM", 0)


def add(client, day, data=None, caption="", seen=""):
    form = {"caption": caption, "seen": seen} | ({"photo": (io.BytesIO(data), "a.jpg")} if data else {})
    return client.post(f"/photos/{day}", data=form, content_type="multipart/form-data")


def files(app):
    folder = app.store.photos.folder
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def test_adding_changing_and_removing(app, client):
    now, mine = today(), app.store.photos
    assert "No photos from" in client.get("/photos").text
    assert add(client, now, jpeg(), "  Pancakes  <b>again</b> ").location == "/photos"
    first = mine.on(now)
    assert (first["caption"], first["width"], first["height"]) == ("Pancakes <b>again</b>", 800, 600)
    page = client.get("/photos").text
    assert "Pancakes &lt;b&gt;again" in page and f"/photos/{now}.jpg?v={first['name']}" in page and "1 photo<" in page
    assert Image.open(io.BytesIO(client.get(f"/photos/{now}.jpg").data)).size == (800, 600)
    assert Image.open(io.BytesIO(client.get(f"/photos/{now}.jpg?size=small").data)).size == (320, 320)
    # Only the words.
    add(client, now, caption="Waffles", seen=first["name"])
    assert mine.on(now) == first | {"caption": "Waffles"}
    # A page from before the photo was there doesn't replace it, and one from after does.
    add(client, now, jpeg(color=(1, 2, 3)), "Other", seen="")
    assert "already another photo" in client.get("/photos").text and mine.on(now)["caption"] == "Waffles" and len(files(app)) == 2
    add(client, now, jpeg(color=(1, 2, 3)), "Other", seen=first["name"])
    assert mine.on(now)["name"] != first["name"] and len(files(app)) == 2 and not [f for f in files(app) if first["name"] in f]
    client.post(f"/photos/{now}/remove")
    assert mine.on(now) is None and files(app) == [] and client.get(f"/photos/{now}.jpg").status_code == 404
    add(client, now, caption="Hm", seen="gone")
    assert "there anymore" in client.get("/photos").text


def test_todays_photo_from_the_calendar(app, client):
    now, mine = today(), app.store.photos
    page = client.get("/").text
    assert 'id="take-photo"' in page and 'capture="environment"' in page and "data-picture" not in page
    send = lambda data, caption, seen="": client.post(f"/photos/{now}", content_type="multipart/form-data", data={
        "back": "calendar", "seen": seen, "caption": caption} | ({"photo": (io.BytesIO(data), "a.jpg")} if data else {})).json
    answer = send(jpeg(), "Pancakes <3")
    name = mine.on(now)["name"]
    assert answer["saved"] and f'data-name="{name}"' in answer["button"] and "Pancakes &lt;3" in answer["button"]
    assert f"/photos/{now}.jpg?size=small" in client.get("/").text
    # Someone else's device was first: it says so, and sending it again with the button it got replaces it.
    answer = send(jpeg(), "Later")
    assert not answer["saved"] and "Save again" in answer["says"] and name in answer["button"]
    assert send(jpeg(), "Later", name)["saved"] and mine.on(now)["caption"] == "Later"
    assert not send(b"not a photo", "", mine.on(now)["name"])["saved"] and mine.on(now)["caption"] == "Later"
    assert "flash" not in client.get("/photos").text.split("<main>")[1].split("<form")[0]
    client.post("/journal/row", data={"on": "0"})
    client.get("/journal")
    assert 'id="take-photo"' not in client.get("/").text


def test_days_and_mistakes(app, client):
    now, old = today(), date(today().year - 2, 3, 5)
    for wrong in now + timedelta(1), "soon", "1969-12-31":
        assert add(client, wrong, jpeg()).status_code == client.get(f"/photos?day={wrong}").status_code == client.get(f"/photos/{wrong}.jpg").status_code == 404
    for data, says in ((None, "Pick a photo first"), (b"not a photo", "be read"), (b"x" * (lists.PHOTO_BYTES + 1), "too big")):
        add(client, now, data)
        assert says in client.get("/photos").text and files(app) == []
    assert add(client, old, jpeg(), "Back then").location == f"/photos?day={old}"
    assert f'href="/photos?day={old.year}-12-31"' in client.get("/photos").text
    page = client.get(f"/photos?day={old}").text
    assert 'aria-current="true"' in page and "Back then" in page


def test_only_the_picture_is_saved_and_it_stays_small(app, client):
    exif, file = Image.Exif(), io.BytesIO()
    exif[0x0112], exif[0x010F] = 6, "SecretCamera"  # turned on its side
    exif.get_ifd(0x8825)[1] = "N"
    Image.frombytes("RGB", (2000, 1500), random.Random(1).randbytes(9_000_000)).save(file, "JPEG", exif=exif, comment=b"SecretComment")
    add(client, today(), file.getvalue())
    saved = client.get(f"/photos/{today()}.jpg").data
    image = Image.open(io.BytesIO(saved))
    assert image.size == (1050, 1400) and b"Secret" not in saved and not image.getexif()
    assert len(saved) < len(lists.shrink(file.getvalue()))  # this is all noise, which is as big as a picture gets


def test_private(app, client):
    now = today()
    add(client, now, jpeg(), "Just mine")
    sam = join(app, client, "sam")[0]
    assert sam.get(f"/photos/{now}.jpg").status_code == 404 and "Just mine" not in sam.get("/photos").text
    assert app.test_client().get(f"/photos/{now}.jpg").location == "/login"
    assert app.store.lists.photo_ids() == []  # so nothing for a screen
    for page in "/", "/widgets", "/print", "/family", "/more":
        text = client.get(page).text
        assert page == "/" or "Just mine" not in text and f"/photos/{now}.jpg" not in text
    for calendar in sam.get("/"), client.get("/?month=2020-01"):
        assert "Just mine" not in calendar.text and f"/photos/{now}.jpg" not in calendar.text
    client.post(f"/photos/{now}/screen")
    assert "A copy is in" in client.get("/photos").text and len(app.store.lists.photo_ids()) == 1
    client.post(f"/photos/{now - timedelta(1)}/screen")
    assert len(app.store.lists.photo_ids()) == 1


def test_download_has_them(app, client):
    now = today()
    add(client, now, jpeg(), "Pancakes")
    found = save(client)
    assert found.read(f"Photos/{now}.jpg") == app.store.photos.picture(now) and b"Pancakes" in found.read("Photo a day.csv")


def test_search_finds_the_words(app, client):
    now = today()
    add(client, now, jpeg(), "Pancakes")
    add(client, now - timedelta(1), jpeg())
    page = client.post("/search", data={"words": "pancake"}).text
    assert f'href="/photos?day={now}"' in page and "<h2>Photos" in page
    sam = join(app, client, "sam")[0]
    assert f"/photos?day={now}" not in sam.post("/search", data={"words": "pancake"}).text


def test_year_in_review(app, client):
    r = review(2026, date(2026, 12, 31), [], [], [], [], photos=[{"day": date(2026, 3, 2)}])
    assert r["seized"] == 1 and r["months"][2]["days"][1] == {"shade": 1, "ahead": False, "says": "March 2: a photo"}
    now = today()
    assert "Add one photo a day" in client.get(f"/year/{now.year}").text
    add(client, now, jpeg(), "Pancakes")
    page = client.get(f"/year/{now.year}").text
    assert f"/photos/{now}.jpg?size=small" in page and "Pancakes" in page
    assert "Pancakes" not in client.get(f"/year/{now.year - 1}").text


def test_files_are_encrypted(app, client, tmp_path, monkeypatch):
    now, key = today(), app.accounts.key
    add(client, now, jpeg())
    picture = app.store.photos.picture(now)
    paths = vault.photos(tmp_path, encrypted=True)
    assert len(paths) == 2 and all(p.stat().st_mode & 0o777 == 0o600 and b"JFIF" not in p.read_bytes() for p in paths)
    with pytest.raises(ValueError, match="damaged"):
        vault.read_photo(paths[0], "0" * 64)
    # One file can't pass for another.
    swapped = paths[0].with_name("x" + vault.PHOTO)
    shutil.copyfile(paths[0], swapped)
    with pytest.raises(ValueError, match="damaged"):
        vault.read_photo(swapped, key)
    swapped.unlink()
    vault.copy(tmp_path, key, tmp_path.with_name("copied"))
    assert len(vault.photos(tmp_path.with_name("copied"), encrypted=True)) == 2
    # Decrypting and starting again goes there and back.
    vault.decrypt(tmp_path, key)
    assert len(vault.photos(tmp_path, encrypted=False)) == 2 and Image.open(paths[0]).format == "JPEG"
    create_app(tmp_path)
    assert len(vault.photos(tmp_path, encrypted=True)) == 2 and app.store.photos.picture(now) == picture


def test_backups_send_a_photo_once(app, client, tmp_path, monkeypatch):
    monkeypatch.setenv("CARPEINKEM_KEY_FILE", str(vault.key_file(tmp_path)))
    add(client, today(), jpeg())
    one, two = tmp_path.with_name("one"), tmp_path.with_name("two")
    backup.copy_data(tmp_path, one)
    add(client, today() - timedelta(1), jpeg())
    backup.copy_data(tmp_path, two)
    assert backup.check_data(two).startswith("1 account")
    for path in vault.photos(one, encrypted=True):
        assert (two / path.relative_to(one)).read_bytes() == path.read_bytes()  # restic only sends what changed
    whole = path.read_bytes()
    path.write_bytes(whole[:-1] + bytes([whole[-1] ^ 1]))  # never the byte that was there
    with pytest.raises(ValueError, match="damaged"):
        backup.check_data(one)


def test_leftover_files_go_and_a_full_server_says_so(app, client, monkeypatch):
    add(client, today(), jpeg())
    folder = app.store.photos.folder
    for name, age in (("old", 7200), ("new", 0)):
        path = folder / (name + vault.PHOTO)
        path.write_bytes(b"x")
        os.utime(path, (time.time() - age,) * 2)
    add(client, today() - timedelta(1), jpeg())
    assert len(files(app)) == 5 and "new.photo" in files(app)
    monkeypatch.setattr(photos, "ROOM", 2**62)
    add(client, today() - timedelta(2), jpeg())
    assert "running out of room" in client.get("/photos").text and len(files(app)) == 5
