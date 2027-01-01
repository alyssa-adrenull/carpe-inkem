"""Someone's year as a book to print."""
import re
from datetime import date

import pytest

from carpeinkem import photos
from carpeinkem.server import create_app
from tests.test_carpeinkem import jpeg


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.all()[0])
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    assert c.post("/login", data={"password": "pw"}).status_code == 302
    return c


DAY = date(2025, 3, 9)


@pytest.fixture
def filled(app):
    s = app.store
    s.journal.save(DAY, "Saw a heron <b>", "", "What was quiet?")
    s.journal.save(date(2025, 7, 1), "Starred swim", "")
    s.journal.star(date(2025, 7, 1), True)
    s.small_wins.add(DAY, "Fixed the tap")
    s.shelf.add({"kind": "book", "title": "Piranesi", "who": "Susanna Clarke", "day": str(DAY), "stars": 5, "note": "So good"})
    s.moods.pick(DAY, "green")
    s.journal.save(date(2024, 3, 9), "Another year", "")
    return s


def test_what_goes_in(client, filled):
    text = client.get("/book/2025").text
    for words in "Saw a heron &lt;b&gt;", "What was quiet?", "Starred swim", "Fixed the tap", "Piranesi", "So good", "Calm", "1 book finished":
        assert words in text
    assert "Another year" not in text and re.findall('data-name="([^"]+)"', text) == ["March", "July", "The year in color", "The shelf"]
    text = client.get("/book/2025?lines=star&moods=colors&wins=no&shelf=titles").text
    assert "Starred swim" in text and "Piranesi" in text and 'class="grid named"' in text
    assert not [w for w in ("heron", "Fixed the tap", "So good", "Calm") if w in text]
    text = client.get("/book/2025").text  # it remembers
    assert "heron" not in text
    text = client.get("/book/2025?lines=no&moods=no&wins=no&shelf=no").text
    assert "nothing to put in" in text and "with these choices" in text and 'id="galley"' not in text and "--m-green)" not in text


def test_leaving_things_out(client, filled):
    page = client.get("/book/2025/choose").text
    assert re.findall('name="out" value="([^"]+)"', page) == ["journal/2025-03-09", "win/1", "shelf/1", "journal/2025-07-01"] and " checked>" not in page and "<small>Book</small>Piranesi" in page
    client.post("/book/2024/choose", data={"out": ["journal/2024-03-09", "win/1"]})  # the win isn't from that year
    sent = {"out": ["journal/2025-03-09", "shelf/1", "nope/5"], "title": " Long \n walks ", "name": "Aly", "opening": "For you.\r\n\r\nEnjoy <i>"}
    assert client.post("/book/2025/choose", data=sent).location == "/book/2025"
    text = client.get("/book/2025").text
    assert "Long walks" in text and "For you.\n\nEnjoy &lt;i&gt;" in text and "Fixed the tap" in text and "You left out 2 things." in text
    assert "heron" not in text and "Piranesi" not in text
    assert 'href="/book/2025/choose"' in client.post("/search", data={"words": "enjoy"}).text
    assert filled.books.left_out() == {"journal/2024-03-09", "journal/2025-03-09", "shelf/1"}
    assert client.get("/book/2025/choose").text.count(" checked>") == 2
    # It's only the book: nothing is gone, and it can go back in.
    assert "heron" in client.get(f"/journal?day={DAY}").text or filled.journal.line(DAY)
    client.post("/book/2025/choose", data={"title": ""})
    client.post("/book/2025/choose", data={"opening": "a\r\n" * 250})
    assert filled.books.front(2025)["opening"].count("\n") == 14
    assert "heron" in client.get("/book/2025").text and filled.books.left_out() == {"journal/2024-03-09"}


def test_only_their_own(app, client, filled):
    assert app.test_client().get("/book/2025").location == app.test_client().get("/book/2025/choose").location == "/login"
    path = re.search(r'value="http://localhost(/join/[^"]+)"', client.post("/people/invite").text)[1]
    kim = app.test_client()
    kim.post(path, data={"name": "kim", "password": "long enough", "again": "long enough"})
    assert "nothing to put in the 2025 book yet" in kim.get("/book/2025").text and "heron" not in kim.get("/book/2025/choose").text


def test_photos(client, filled, monkeypatch):
    monkeypatch.setattr(photos, "ROOM", 0)
    filled.photos.save(DAY, jpeg((600, 800)), "Heron at dawn", "")
    text = client.get("/book/2025").text
    src = f"/photos/{DAY}.jpg?v={filled.photos.on(DAY)['name']}"
    assert src in text and "<figcaption>Heron at dawn" in text and "width:1.875in;aspect-ratio:600/800" in text
    assert src in (only := client.get("/book/2025?photos=pictures").text) and "<figcaption>" not in only
    assert src not in client.get("/book/2025?photos=no").text and src in client.get("/book/2025?photos=all").text
    assert f'value="photo/{DAY}"' in client.get("/book/2025/choose").text
    client.post("/book/2025/choose", data={"out": [f"photo/{DAY}"]})
    assert src not in (text := client.get("/book/2025").text) and "Saw a heron" in text


def test_years_and_paper(client):
    assert client.get("/book").status_code == 200
    for year in 1969, date.today().year + 2:
        assert client.get(f"/book/{year}").status_code == client.get(f"/book/{year}/choose").status_code == client.post(f"/book/{year}/choose").status_code == 404
    assert "size: 5.83in 8.27in" in client.get("/book/2025?paper=a5&sides=one").text
    assert 'href="/book"' in client.get("/more").text and 'href="/book"' in client.get("/paper").text and 'href="/book/2025"' in client.get("/year/2025").text
