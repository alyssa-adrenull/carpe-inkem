"""The shelf: books, shows and movies someone finished, with stars.

It belongs to one person. Only its own page, their Journal page, their own searches and year in review, and the pages they print for themselves (paper.py and book.py) show it:
no screen, shared calendar, alert or printed month does, and the privacy page promises that.
"""
from __future__ import annotations

from collections import Counter
from datetime import date

from flask import g, redirect, render_template, request, session, url_for

from .forms import telling
from .languages import say

TABLES = """
    CREATE TABLE IF NOT EXISTS shelf (  -- who is the author or maker, stars is 0 for none, and note is what they thought
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, title TEXT NOT NULL, who TEXT NOT NULL DEFAULT '',
        day TEXT NOT NULL, stars INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '');
    CREATE INDEX IF NOT EXISTS shelf_day ON shelf (day);
"""
KINDS = {"book": "Book", "show": "Show", "movie": "Movie"}
MOST_STARS = 5
LONGEST = {"title": 200, "who": 120, "note": 500}
MOST = 20_000


class Shelf:
    def __init__(self, db):
        self.db = db

    def year(self, year: int) -> list[dict]:
        """What was finished that year, in the order it was."""
        with self.db() as db:
            rows = db.execute("SELECT * FROM shelf WHERE day BETWEEN ? AND ? ORDER BY day, id", (f"{year}-01-01", f"{year}-12-31"))
            return [dict(r) | {"day": date.fromisoformat(r["day"])} for r in rows]

    def years(self) -> list[int]:
        """The ones with something in them, oldest first."""
        with self.db() as db:
            return [int(r[0]) for r in db.execute("SELECT DISTINCT substr(day, 1, 4) FROM shelf ORDER BY 1")]

    def add(self, thing: dict) -> int:
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM shelf").fetchone()[0] >= MOST:
                raise ValueError(f"There's room for {MOST:,} on the shelf, and it's full. That's a whole library.")
            return db.execute("INSERT INTO shelf (kind, title, who, day, stars, note) VALUES (:kind, :title, :who, :day, :stars, :note)", thing).lastrowid

    def change(self, thing_id: int, thing: dict) -> None:
        with self.db() as db:
            if not db.execute("UPDATE shelf SET kind = :kind, title = :title, who = :who, day = :day, stars = :stars, note = :note WHERE id = :id",
                              thing | {"id": thing_id}).rowcount:
                raise ValueError("That isn't on your shelf anymore, so nothing was changed.")

    def remove(self, thing_id: int) -> date | None:
        """Returns the day it was finished."""
        with self.db() as db:
            row = db.execute("SELECT day FROM shelf WHERE id = ?", (thing_id,)).fetchone()
            db.execute("DELETE FROM shelf WHERE id = ?", (thing_id,))
        return date.fromisoformat(row["day"]) if row else None


def counted(things: list[dict]) -> str:
    """Such as "12 books, 1 show and 4 movies"."""
    counts = Counter(t["kind"] for t in things)
    parts = [say(f"{counts[k]:,} {name.lower()}{'' if counts[k] == 1 else 's'}") for k, name in KINDS.items() if counts[k]]
    return f" {say('and')} ".join(([", ".join(parts[:-1])] if len(parts) > 1 else []) + parts[-1:])


def register(app, today, first_year: int):
    first = date(first_year, 1, 1)

    def read() -> dict:
        form = request.form
        thing = {name: " ".join(form.get(name, "").split())[:longest] for name, longest in LONGEST.items()}
        if not thing["title"]:
            raise ValueError("Write what it's called.")
        kind, stars = form.get("kind"), form.get("stars", 0, type=int)
        if kind not in KINDS or not 0 <= stars <= MOST_STARS:
            raise ValueError("Pick a book, show or movie, and up to five stars.")
        try:
            day = date.fromisoformat(form.get("day") or str(today()))
        except ValueError:
            raise ValueError("Pick the day you finished it.") from None
        if not first <= day <= today():
            raise ValueError("Pick today or a day before it.")
        return thing | {"kind": kind, "stars": stars, "day": str(day)}

    def back(year: int | None = None, thing_id: int | None = None):
        year = year or request.form.get("year", type=int)
        return redirect(url_for("shelf_page", year=year if year != today().year else None, _anchor=f"t{thing_id}" if thing_id else None))

    @app.get("/shelf")
    def shelf_page():
        now, mine = today(), g.store.shelf
        year = request.args.get("year", now.year, type=int)
        if not first_year <= year <= now.year:
            year = now.year
        years, things = sorted({*mine.years(), now.year}), mine.year(year)
        return render_template(
            "shelf.html", page="shelf", today=now, first=first, year=year, things=things, counted=counted(things), kinds=KINDS, longest=LONGEST,
            before=max((y for y in years if y < year), default=None), after=min((y for y in years if y > year), default=None),
            kind=session.get("shelf_kind", "book"), won="", burst=session.pop("burst", ""),
        )

    @app.post("/shelf")
    def add_to_shelf():
        with telling():
            thing = read()
            thing_id = g.store.shelf.add(thing)
            session["shelf_kind"] = thing["kind"]  # likely the next one too
            if g.store.settings()["confetti"]:
                session["burst"] = f"shelf/{thing_id}"
            return back(int(thing["day"][:4]))
        return back()

    @app.post("/shelf/<int:thing_id>")
    def change_on_shelf(thing_id):
        with telling():
            thing = read()
            g.store.shelf.change(thing_id, thing)
            return back(int(thing["day"][:4]), thing_id)
        return back()

    @app.post("/shelf/<int:thing_id>/delete")
    def take_off_shelf(thing_id):
        day = g.store.shelf.remove(thing_id)
        return back(day and day.year)
