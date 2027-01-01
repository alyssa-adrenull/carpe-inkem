"""A person's year as a book to print and keep: their journal, photos, moods, small wins and shelf, month by month.

Someone else may read the finished book, so they pick which of these go in, and can leave out single ones. Only the person
who's signed in gets to see their own book. Like paper.py, it never has period dates or gift ideas.
"""
from __future__ import annotations

import calendar
from datetime import date

from flask import abort, g, redirect, render_template, request, url_for

from . import moods, shelf
from .palettes import HUES, fitted, to_hex

TABLES = """
    CREATE TABLE IF NOT EXISTS books (year INTEGER PRIMARY KEY, title TEXT NOT NULL, name TEXT NOT NULL, opening TEXT NOT NULL);  -- what's written at the front
    CREATE TABLE IF NOT EXISTS book_left_out (what TEXT PRIMARY KEY);  -- such as journal/2026-03-09 or win/12, as in key()
"""
LONGEST = {"title": 60, "name": 60, "opening": 600}
CHOICES = {  # what goes in, each with its choices and the usual one
    "lines": ("Journal", {"all": "Every line", "star": "Only starred lines", "no": "Leave out"}, "all"),
    "photos": ("Photos", {"all": "With my words", "pictures": "Only the photos", "no": "Leave out"}, "all"),
    "moods": ("Moods", {"words": "Colors and words", "colors": "Only colors", "no": "Leave out"}, "words"),
    "wins": ("Small wins", {"all": "Put in", "no": "Leave out"}, "all"),
    "shelf": ("Shelf", {"notes": "With my notes", "titles": "Titles and stars", "no": "Leave out"}, "notes"),
}
MOST_LINES = 15  # of opening words, which share their page with the list of what's inside
SIDES = {"both": "Both sides", "one": "One side"}


class Books:
    def __init__(self, db):
        self.db = db

    def front(self, year: int) -> dict[str, str]:
        """The title, name and opening words, each empty if there aren't any."""
        with self.db() as db:
            row = db.execute("SELECT title, name, opening FROM books WHERE year = ?", (year,)).fetchone()
        return dict(row) if row else dict.fromkeys(LONGEST, "")

    def fronts(self) -> dict[int, dict[str, str]]:
        """What's written at the front of each year's, the latest first."""
        with self.db() as db:
            return {r["year"]: {name: r[name] for name in LONGEST} for r in db.execute("SELECT * FROM books ORDER BY year DESC")}

    def left_out(self) -> set[str]:
        with self.db() as db:
            return {r["what"] for r in db.execute("SELECT what FROM book_left_out")}

    def save(self, year: int, front: dict[str, str], every: list[str], out: set[str]) -> None:
        """`every` is all that could go in that year's book, and `out` is what shouldn't."""
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO books (year, title, name, opening) VALUES (:year, :title, :name, :opening)", front | {"year": year})
            db.executemany("DELETE FROM book_left_out WHERE what = ?", [(k,) for k in every])
            db.executemany("INSERT INTO book_left_out VALUES (?)", [(k,) for k in every if k in out])


def key(kind: str, thing: dict) -> str:
    """What a single thing goes by. A journal has one line a day and there's one photo a day, and the others keep their number for good."""
    return f"{kind}/{thing['day'] if kind in ('journal', 'photo') else thing['id']}"


def everything(store, year: int) -> dict[str, list[dict]]:
    """All that could go in, by kind, the earliest first."""
    found = {"journal": store.journal.year(year), "photo": store.photos.year(year), "win": sorted(store.small_wins.between(date(year, 1, 1), date(year + 1, 1, 1)), key=lambda w: (w["day"], w["id"])),
             "shelf": store.shelf.year(year)}
    return {kind: [t | {"key": key(kind, t)} for t in some] for kind, some in found.items()}


def by_month(found: dict[str, list[dict]]) -> list[dict]:
    """The months that have something, each with its days and what's on them: a journal line first, then the photo and the wins."""
    months = {}
    for kind, some in found.items():
        for t in some:
            months.setdefault(t["day"].month, {}).setdefault(t["day"], []).append(t | {"what": kind})
    return [{"number": m, "name": calendar.month_name[m], "days": sorted(days.items())} for m, days in sorted(months.items())]


def register(app, today, pick_paper, all_colors, papers, first_year: int):
    def checked(year: int) -> int:
        if not first_year <= year <= today().year:
            abort(404)
        return year

    @app.get("/book")
    @app.get("/book/<int:year>")
    def book_page(year=None):
        """This year's so far, or in January the one that just ended."""
        now = today()
        year = checked(year or now.year - (now.month == 1))
        picked, themes, theme = pick_paper(sides=(SIDES, "both"), **{k: (choices, usual) for k, (_, choices, usual) in CHOICES.items()})
        every, out = everything(g.store, year), g.store.books.left_out()
        found = {kind: [t for t in some if t["key"] not in out] for kind, some in every.items()}
        if picked["lines"] != "all":
            found["journal"] = [l for l in found["journal"] if l["star"] and picked["lines"] == "star"]
        if picked["photos"] == "no":
            found["photo"] = []
        if picked["wins"] == "no":
            found["win"] = []
        if picked["shelf"] == "no":
            found["shelf"] = []
        names = moods.words(g.store.settings())
        colors = g.store.moods.between(date(year, 1, 1), date(year, 12, 31)) if picked["moods"] != "no" else {}
        finished = found.pop("shelf")
        _, tall, wide = papers[picked["paper"]]
        return render_template(
            "book.html", page="book", year=year, before=year - 1 if year > first_year else None, after=year + 1 if year < now.year else None,
            front=g.store.books.front(year), months=by_month(found), written={d["day"] for some in found.values() for d in some} | {t["day"] for t in finished},
            moods=colors, color=moods.in_color(year, now, colors, names), word=lambda c: moods.called(c, names), finished=finished, finished_says=shelf.counted(finished), kinds=shelf.KINDS,
            left_out=sum(t["key"] in out for some in every.values() for t in some), has_any=bool(colors or finished or any(found.values())),
            choices=CHOICES, sides=SIDES, picked=picked, themes=themes, papers={k: p[0] for k, p in papers.items()}, size=(wide, tall), sheet_colors=all_colors(theme),
            strong=to_hex(theme.strong), mood_colors=moods.shown(g.store.settings(), {h: to_hex(fitted("full", theme, h)) for h in HUES}))

    @app.get("/book/<int:year>/choose")
    def choose_for_book(year):
        every = everything(g.store, checked(year))
        return render_template("book_choose.html", page="book", year=year, front=g.store.books.front(year), longest=LONGEST, out=g.store.books.left_out(),
                               months=by_month(every), kinds=shelf.KINDS)

    @app.post("/book/<int:year>/choose")
    def save_book(year):
        every = everything(g.store, checked(year))
        # A browser sends a line break as two characters, which shouldn't count twice.
        front = {name: request.form.get(name, "").replace("\r\n", "\n").strip()[:longest] for name, longest in LONGEST.items()}
        front |= {name: " ".join(front[name].split()) for name in ("title", "name")}
        lines = front["opening"].split("\n")
        front["opening"] = "\n".join(lines[:MOST_LINES - 1] + [" ".join(lines[MOST_LINES - 1:])]).strip()
        g.store.books.save(year, front, [t["key"] for some in every.values() for t in some], set(request.form.getlist("out")))
        return redirect(url_for("book_page", year=year))
