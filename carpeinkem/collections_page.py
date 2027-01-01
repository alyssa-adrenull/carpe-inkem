"""Collections: lists people name themselves, for things to keep, such as places to go or restaurants to try.

What's on one stays there until someone removes it, also once it's checked off. Things to do that are waiting for a day
aren't for here. A collection is private or on a shared calendar, and as with events, ?cal= in the address says which.
They only show on their own pages, in searches, on paper, and on trips to start a packing list from: no screen, alert or printed month has them.
"""
from __future__ import annotations

import random
from urllib.parse import urlsplit

from flask import flash, g, redirect, render_template, request, url_for

from .forms import telling

TABLES = """
    CREATE TABLE IF NOT EXISTS collections (  -- checks is whether its things can be checked off
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, checks INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS collected (  -- the things on them
        id INTEGER PRIMARY KEY AUTOINCREMENT, collection INTEGER NOT NULL, title TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS collected_on ON collected (collection);
"""
MOST, MOST_THINGS = 100, 1000  # collections on one calendar, and things on one collection
NAME, TITLE, NOTE, LINK = 60, 200, 500, 1000  # letters
GONE = "That collection isn't there anymore, so nothing was changed."
THING_GONE = "That one isn't there anymore, so nothing was changed."
# To start from: a name, and whether checking things off makes sense for it.
IDEAS = (("Places to go", True), ("Restaurants to try", True), ("Packing list", True), ("Things I've lent out", True), ("Favorite quotes", False), ("Wines I liked", False))


def read_link(typed: str) -> str:
    typed = typed.strip()
    if not typed:
        return ""
    link = typed if "://" in typed else f"https://{typed}"
    try:
        parts = urlsplit(link)
        fine = parts.scheme in ("http", "https") and "." in (parts.hostname or "") and not any(c.isspace() for c in link)
    except ValueError:
        fine = False
    if not fine or len(link) > LINK:
        raise ValueError("That link doesn't look right. Copy it from your browser's address bar, such as https://example.com.")
    return link


def site(link: str) -> str:
    """The part of a link worth showing."""
    return (urlsplit(link).hostname or "").removeprefix("www.")


class Collections:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        """Each with how many things are on it, and how many of those are checked off."""
        with self.db() as db:
            return [dict(r) for r in db.execute("""
                SELECT collections.*, COUNT(collected.id) AS count, COALESCE(SUM(collected.done), 0) AS done FROM collections
                LEFT JOIN collected ON collected.collection = collections.id GROUP BY collections.id ORDER BY name COLLATE NOCASE, collections.id""")]

    def one(self, collection_id: int) -> dict | None:
        return next((c for c in self.all() if c["id"] == collection_id), None)

    def things(self, collection_id: int) -> list[dict]:
        """What's checked off comes last."""
        with self.db() as db:
            return [dict(r) | {"site": site(r["link"])} for r in db.execute("SELECT * FROM collected WHERE collection = ? ORDER BY done, id", (collection_id,))]

    def add(self, name: str, checks: bool, things: list[dict]) -> int:
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM collections").fetchone()[0] >= MOST:
                raise ValueError(f"That's the most collections one calendar can hold ({MOST}).")
            new = db.execute("INSERT INTO collections (name, checks) VALUES (?, ?)", (name, checks)).lastrowid
            self._put(db, new, things)
            return new

    def change(self, collection_id: int, name: str, checks: bool) -> None:
        with self.db() as db:
            if not db.execute("UPDATE collections SET name = ?, checks = ? WHERE id = ?", (name, checks, collection_id)).rowcount:
                raise ValueError(GONE)

    def remove(self, collection_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM collected WHERE collection = ?", (collection_id,))
            db.execute("DELETE FROM collections WHERE id = ?", (collection_id,))

    def _put(self, db, collection_id: int, things: list[dict]) -> None:
        if db.execute("SELECT COUNT(*) FROM collected WHERE collection = ?", (collection_id,)).fetchone()[0] + len(things) > MOST_THINGS:
            raise ValueError(f"That's more than one collection can hold ({MOST_THINGS:,}).")
        db.executemany("INSERT INTO collected (collection, title, note, link, done) VALUES (?, ?, ?, ?, ?)",
                       [(collection_id, t["title"], t.get("note", ""), t.get("link", ""), t.get("done", 0)) for t in things])

    def put(self, collection_id: int, thing: dict) -> None:
        with self.db() as db:
            if not db.execute("SELECT 1 FROM collections WHERE id = ?", (collection_id,)).fetchone():
                raise ValueError(GONE)
            self._put(db, collection_id, [thing])

    def change_thing(self, collection_id: int, thing_id: int, thing: dict) -> None:
        with self.db() as db:
            if not db.execute("UPDATE collected SET title = :title, note = :note, link = :link WHERE id = :id AND collection = :on",
                              thing | {"id": thing_id, "on": collection_id}).rowcount:
                raise ValueError(THING_GONE)

    def check(self, collection_id: int, thing_id: int, done: bool) -> None:
        with self.db() as db:
            db.execute("UPDATE collected SET done = ? WHERE id = ? AND collection = ?", (done, thing_id, collection_id))

    def uncheck_all(self, collection_id: int) -> None:
        with self.db() as db:
            db.execute("UPDATE collected SET done = 0 WHERE collection = ?", (collection_id,))

    def remove_thing(self, collection_id: int, thing_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM collected WHERE id = ? AND collection = ?", (thing_id, collection_id))


def register(app, accounts, store_for):
    def everywhere() -> list[tuple[dict | None, Collections]]:
        return [(None, g.store.collections)] + [(c, accounts.shared.store(c).collections) for c in g.shared]

    def here() -> Collections:
        return store_for(request.args.get("cal")).collections

    def to(collection_id: int | None = None, **more):
        """A collection's page, or the one with all of them."""
        if collection_id is None:
            return redirect(url_for("collections_page"))
        return redirect(url_for("collection_page", collection_id=collection_id, cal=request.args.get("cal") or None, **more))

    def line(field: str, most: int) -> str:
        return " ".join(request.form.get(field, "").split())[:most]

    def read() -> tuple[str, bool]:
        name = line("name", NAME)
        if not name:
            raise ValueError("Give your collection a name, such as Places to go.")
        return name, request.form.get("checks") == "1"

    def read_thing() -> dict:
        title = line("title", TITLE)
        if not title:
            raise ValueError("Write down what to add.")
        return {"title": title, "note": line("note", NOTE), "link": read_link(request.form.get("link", ""))}

    @app.get("/collections")
    def collections_page(form=None):
        saved = [c | {"on": on, "cal": on and on["id"]} for on, some in everywhere() for c in some.all()]
        used = {c["name"].casefold() for c in saved}
        return render_template("collections.html", page="collections", saved=saved, form=form or {"checks": "1"}, longest=NAME,
                               ideas=[i for i in IDEAS if i[0].casefold() not in used])

    @app.post("/collections")
    def add_collection():
        with telling():  # everything typed stays on the page
            name, checks = read()
            things = [{"title": t[:TITLE]} for t in (" ".join(l.split()) for l in request.form.get("things", "").splitlines()) if t]
            cal = request.form.get("calendar") or None
            new = store_for(cal).collections.add(name, checks, things)
            return redirect(url_for("collection_page", collection_id=new, cal=cal))
        return collections_page(request.form.to_dict())

    @app.get("/collections/<int:collection_id>")
    def collection_page(collection_id, form=None):
        mine = here()
        one = mine.one(collection_id)
        if not one:
            flash("That collection isn't there anymore.")
            return to()
        things = mine.things(collection_id)
        left = [t for t in things if not (one["checks"] and t["done"])]
        last, picked = request.args.get("pick", type=int), None
        if last is not None and left:  # any but the one it just said, unless that's the only one
            picked = random.choice([t for t in left if t["id"] != last] or left)
        cal = request.args.get("cal", "")
        on = next((c for c in g.shared if str(c["id"]) == cal), None)
        return render_template("collection.html", page="collections", one=one, things=things, left=len(left), picked=picked, form=form or {}, on=on, cal=cal or None,
                               longest={"name": NAME, "title": TITLE, "note": NOTE, "link": LINK})

    @app.post("/collections/<int:collection_id>")
    def change_collection(collection_id):
        source, cal = here(), request.args.get("cal", "")
        with telling():
            name, checks = read()
            goes = request.form.get("calendar", cal)
            if goes == cal:
                source.change(collection_id, name, checks)
            else:
                target = store_for(goes).collections
                if not source.one(collection_id):
                    raise ValueError(GONE)
                new = target.add(name, checks, sorted(source.things(collection_id), key=lambda t: t["id"]))
                source.remove(collection_id)
                return redirect(url_for("collection_page", collection_id=new, cal=goes or None))
        return to(collection_id)

    @app.post("/collections/<int:collection_id>/delete")
    def delete_collection(collection_id):
        here().remove(collection_id)
        return to()

    @app.post("/collections/<int:collection_id>/uncheck")
    def uncheck_collection(collection_id):
        here().uncheck_all(collection_id)
        return to(collection_id)

    @app.post("/collections/<int:collection_id>/things")
    def add_to_collection(collection_id):
        with telling():
            here().put(collection_id, read_thing())
            return to(collection_id, _anchor="add")
        return collection_page(collection_id, request.form.to_dict())

    @app.post("/collections/<int:collection_id>/things/<int:thing_id>")
    def change_thing(collection_id, thing_id):
        with telling():
            here().change_thing(collection_id, thing_id, read_thing())
        return to(collection_id, _anchor=f"thing-{thing_id}")

    @app.post("/collections/<int:collection_id>/things/<int:thing_id>/check")
    def check_thing(collection_id, thing_id):
        here().check(collection_id, thing_id, request.form.get("done") == "1")
        return to(collection_id)

    @app.post("/collections/<int:collection_id>/things/<int:thing_id>/delete")
    def remove_thing(collection_id, thing_id):
        here().remove_thing(collection_id, thing_id)
        return to(collection_id)
