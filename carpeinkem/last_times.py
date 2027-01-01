"""Last time I...: things someone does now and then, such as changing the sheets, and how long it's been.

Nothing here is ever due. A chore comes back after some days and a habit counts days in a row, and both of those are in lists.py.
These belong to one person. Only their own page shows them, and a paper page if they ask for that.
"""
from __future__ import annotations

from datetime import date
from statistics import median

from flask import g, redirect, render_template, request, url_for

from .forms import telling
from .languages import say
from .languages.dates import write

TABLES = """
    CREATE TABLE IF NOT EXISTS last_things (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS last_times (thing INTEGER NOT NULL, day TEXT NOT NULL, PRIMARY KEY (thing, day));
"""
LONGEST, MOST = 100, 200
SHOWN = 100  # how many of the days something was done the page lists
GONE = "That one isn't there anymore, so nothing was changed."


class LastTimes:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        """Each with its id, title and days, the latest day first. The one that's been longest is first, and any without a day are last."""
        with self.db() as db:
            things = {r["id"]: {"id": r["id"], "title": r["title"], "days": []} for r in db.execute("SELECT * FROM last_things")}
            for r in db.execute("SELECT * FROM last_times ORDER BY day DESC"):
                things[r["thing"]]["days"].append(date.fromisoformat(r["day"]))
        return sorted(things.values(), key=lambda t: (t["days"][0] if t["days"] else date.max, t["title"].casefold()))

    def _named(self, title: str) -> dict | None:
        return next((t for t in self.all() if t["title"].casefold() == title.casefold()), None)

    def add(self, title: str, day: date | None) -> int:
        """Something they already have only gets the day."""
        found = self._named(title)
        with self.db() as db:
            if found:
                thing = found["id"]
            elif db.execute("SELECT COUNT(*) FROM last_things").fetchone()[0] >= MOST:
                raise ValueError(f"There's room for {MOST} of these. Remove one you don't need first.")
            else:
                thing = db.execute("INSERT INTO last_things (title) VALUES (?)", (title,)).lastrowid
            if day:
                db.execute("INSERT OR IGNORE INTO last_times VALUES (?, ?)", (thing, str(day)))
        return thing

    def rename(self, thing: int, title: str) -> None:
        found = self._named(title)
        if found and found["id"] != thing:
            raise ValueError(f"You already have “{found['title']}”.")
        with self.db() as db:
            if not db.execute("UPDATE last_things SET title = ? WHERE id = ?", (title, thing)).rowcount:
                raise ValueError(GONE)

    def mark(self, thing: int, day: date, done: bool) -> None:
        with self.db() as db:
            if not db.execute("SELECT 1 FROM last_things WHERE id = ?", (thing,)).fetchone():
                raise ValueError(GONE)
            if done:
                db.execute("INSERT OR IGNORE INTO last_times VALUES (?, ?)", (thing, str(day)))
            else:
                db.execute("DELETE FROM last_times WHERE thing = ? AND day = ?", (thing, str(day)))

    def remove(self, thing: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM last_times WHERE thing = ?", (thing,))
            db.execute("DELETE FROM last_things WHERE id = ?", (thing,))


def many(n: int, what: str) -> str:
    return say(f"{n} {what}{'' if n == 1 else 's'}")


def ago(day: date, today: date) -> str:
    """In days for the first month, and then in whole months and years. The day itself can be a day ahead after a flight west."""
    days = (today - day).days
    if days < 2:
        return say("yesterday" if days == 1 else "today")
    months = (today.year - day.year) * 12 + today.month - day.month - (today.day < day.day)
    if months < 1:
        return say(f"{days} days ago")
    years, months = divmod(months, 12)
    since = f" {say('and')} ".join(many(n, what) for n, what in ((years, "year"), (months, "month")) if n)
    return say("{since} ago", since=since)


def usual(days: list[date]) -> str:
    """How often it tends to happen, such as "every 14 days", once there are two gaps to go by. `days` has the latest first."""
    if len(days) < 3:
        return ""
    gap = round(median((later - earlier).days for later, earlier in zip(days, days[1:])))
    if gap < 60:
        return say("every day" if gap == 1 else f"every {gap} days")
    months = round(gap / 30.44)
    if months < 24:
        return say(f"every {months} months")
    return say(f"every {round(gap / 365.25)} years")


def day_words(day: date, today: date) -> str:
    return write(day, "%A, %B %-d" if day.year == today.year else "%A, %B %-d, %Y")


def register(app, today, first_year: int):
    first = date(first_year, 1, 1)

    def read_title() -> str:
        title = " ".join(request.form.get("title", "").split())[:LONGEST]
        if not title:
            raise ValueError("Write what you did, such as “changed the sheets”.")
        return title

    def read_day() -> date | None:
        typed = request.form.get("day", "")
        try:
            day = date.fromisoformat(typed) if typed else None
        except ValueError:
            raise ValueError("Pick a day for it.") from None
        if day and not first <= day <= today():
            raise ValueError("Pick today or a day before it.")
        return day

    def back(thing: int | None = None, editing: bool = False):
        return redirect(url_for("last_times_page", open=thing if editing else None, _anchor=f"last-{thing}" if thing else None))

    @app.get("/last")
    def last_times_page():
        now = today()
        things = [t | {
            "ago": ago(t["days"][0], now) if t["days"] else "", "on": day_words(t["days"][0], now) if t["days"] else "",
            "today": bool(t["days"]) and t["days"][0] >= now, "usual": usual(t["days"]),
            "listed": [(d, day_words(d, now)) for d in t["days"][:SHOWN]], "earlier": len(t["days"][SHOWN:]),
        } for t in g.store.last_times.all()]
        return render_template("last_times.html", page="last_times", things=things, today=now, first=first, longest=LONGEST,
                               opened=request.args.get("open", type=int))

    @app.post("/last")
    def add_last_time():
        thing = None
        with telling():
            thing = g.store.last_times.add(read_title(), read_day())
        return back(thing)

    @app.post("/last/<int:thing>")
    def rename_last_time(thing):
        with telling():
            g.store.last_times.rename(thing, read_title())
            return back(thing)
        return back(thing, editing=True)

    @app.post("/last/<int:thing>/days")
    def mark_last_time(thing):
        """Without a day it's today."""
        with telling():
            g.store.last_times.mark(thing, read_day() or today(), request.form.get("done") == "1")
        return back(thing, editing="editing" in request.form)

    @app.post("/last/<int:thing>/delete")
    def delete_last_time(thing):
        g.store.last_times.remove(thing)
        return back()
