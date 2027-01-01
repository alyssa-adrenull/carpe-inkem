"""Books, shows and movies someone finished."""
from datetime import date, timedelta

from carpeinkem.shelf import counted
from carpeinkem.year import review
from tests.test_small_wins import app, client, today  # noqa: F401


def book(**more):
    return {"kind": "book", "title": "Dune", "who": "Frank Herbert", "stars": "5", "note": "Sandy"} | more


def test_adding_changing_and_deleting(app, client):
    now, shelf = today(), app.store.shelf
    assert "Nothing yet this year" in client.get("/shelf").text
    assert client.post("/shelf", data=book(title="  Dune  <b>One</b> ")).location == "/shelf"
    [saved] = shelf.year(now.year)
    assert saved == {"id": 1, "kind": "book", "title": "Dune <b>One</b>", "who": "Frank Herbert", "day": now, "stars": 5, "note": "Sandy"}
    page = client.get("/shelf").text
    assert "Dune &lt;b&gt;One" in page and 'data-burst="shelf/1"' in page and "1 book<" in page and 'aria-label="5 stars"' in page
    assert 'data-burst=""' in client.get("/shelf").text  # just once
    for wrong in {"title": " "}, {"kind": "opera"}, {"stars": "6"}, {"stars": "-1"}, {"day": now + timedelta(1)}, {"day": "soon"}, {"day": "1969-12-31"}:
        client.post("/shelf", data=book(**wrong))
        assert 'class="flash"' in client.get("/shelf").text and len(shelf.year(now.year)) == 1
    # Moving it to another year shows that year, and stars are optional.
    old = date(now.year - 2, 3, 5)
    assert client.post("/shelf/1", data={"kind": "movie", "title": "Dune", "day": old}).location == f"/shelf?year={old.year}#t1"
    assert (shelf.year(old.year)[0]["kind"], shelf.year(old.year)[0]["stars"], shelf.year(now.year)) == ("movie", 0, [])
    assert f'href="/shelf?year={old.year}"' in client.get("/shelf").text  # the arrow skips the year without any
    page = client.get(f"/shelf?year={old.year}").text
    assert "1 movie<" in page and 'href="/shelf" aria-label' in page
    # A mistake stays on the year that was open.
    assert client.post("/shelf/1", data={"kind": "movie", "title": "", "year": old.year}).location == f"/shelf?year={old.year}"
    assert client.post("/shelf/1/delete").location == f"/shelf?year={old.year}" and shelf.years() == []
    client.post("/shelf/1", data=book())
    assert "on your shelf anymore" in client.get("/shelf").text and shelf.years() == []
    for odd in "x", "9999", "-4", "1":
        assert client.get(f"/shelf?year={odd}").status_code == 200


def test_counted():
    some = lambda *kinds: counted([{"kind": k} for k in kinds])
    assert [some(), some("book"), some("movie", "book", "book"), some("movie", "show", "book")] == ["", "1 book", "2 books and 1 movie", "1 book, 1 show and 1 movie"]


def test_year_in_review(app, client):
    now = today()
    thing = {"id": 1, "kind": "book", "title": "Dune", "who": "", "stars": 5, "note": "", "day": date(2026, 3, 2)}
    r = review(2026, date(2026, 12, 31), [], [], [], [], [], [], [thing, thing | {"kind": "show", "stars": 3}])
    assert r["seized"] == 1 and len(r["loved"]) == 1 and r["months"][2]["days"][1] == {"shade": 2, "ahead": False, "says": "March 2: finished 1 book and 1 show"}
    assert "Open your shelf" not in client.get(f"/year/{now.year}").text
    client.post("/shelf", data=book())
    client.post("/shelf", data=book(kind="movie", title="Cats", stars="1"))
    page = client.get(f"/year/{now.year}").text
    assert "You finished 1 book and 1 movie" in page and "all five stars" in page and 'href="/shelf#t2"' in page and "Sandy" in page
    assert "Dune" not in client.get(f"/year/{now.year - 1}").text


def test_paper(app, client):
    now = today()
    client.post("/shelf", data=book(stars="4"))
    text = client.get("/paper/shelf?fill=1").text
    assert "Dune, Frank Herbert" in text and text.count('class="yes" aria-hidden') == 4 and "Dune" not in client.get("/paper/shelf").text
    for i in range(48):
        app.store.shelf.add(book(day=str(now), title=f"Book {i}"))
    assert client.get("/paper/bookshelf?fill=1").text.count('<div class="spines"') == 8 and client.get("/paper/bookshelf").text.count('<div class="spines"') == 4


def test_it_shows_nowhere_else(app, client):
    """The privacy page promises it."""
    now = today()
    app.store.save_settings(widgets={"on": [["past", "beside"]], "side": "right"}, confetti=False)
    client.post("/shared", data={"name": "Home"})
    picture = client.get("/screen.png").data
    client.post("/shelf", data=book(title="Zanzibar", who="Zanzibar", note="Zanzibar"))
    others = {r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - {"/shelf", "/year", "/month", "/journal", "/book"}
    assert {"/", "/print", "/family"} <= others and "Zanzibar" in client.get("/shelf").text
    assert not [path for path in others if b"Zanzibar" in client.get(path).data]
    assert client.get("/screen.png").data == picture and "Zanzibar" in client.get(f"/year/{now.year}").text
    assert app.test_client().get("/shelf").location == "/login"
