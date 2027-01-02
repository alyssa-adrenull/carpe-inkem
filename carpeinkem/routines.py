"""Morning and evening routines: short checklists that start fresh each day.

Nothing is counted and no history is kept, only the last day each step was done. Habits, which count days in a row, and chores,
which come back after some days, are in lists.py. Routines belong to one person. Their widget can put one on a screen.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from flask import abort, flash, g, redirect, render_template, request, session, url_for

from . import widgets
from .forms import telling
from .languages import say
from .lists import read_groceries

TABLES = """
    CREATE TABLE IF NOT EXISTS routine_steps (  -- part is one of PARTS. done is the last day it was done, or empty.
        id INTEGER PRIMARY KEY AUTOINCREMENT, part TEXT NOT NULL, spot INTEGER NOT NULL, title TEXT NOT NULL, done TEXT NOT NULL DEFAULT '');
"""
PARTS = {"morning": "Morning routine", "evening": "Evening routine"}
LONGEST, MOST = 100, 30  # steps in each
FRESH = time(3)  # when a new day starts, so going to bed after midnight still counts for the evening before


def day_of(now: datetime) -> date:
    """The day a routine is for at this moment."""
    return now.date() - timedelta(now.time() < FRESH)


def part_of(now: datetime, evening_from: str) -> str:
    """The routine for this time of day."""
    return "morning" if FRESH <= now.time() < time.fromisoformat(evening_from) else "evening"


class Routines:
    def __init__(self, db):
        self.db = db

    def all(self, day: date) -> dict[str, list[dict]]:
        """Each routine's steps in order, with whether they're done on this day."""
        found = {part: [] for part in PARTS}
        with self.db() as db:
            for r in db.execute("SELECT * FROM routine_steps ORDER BY spot, id"):
                found[r["part"]].append({"id": r["id"], "title": r["title"], "done": r["done"] == str(day)})
        return found

    def wins(self, day: date) -> dict[str, str]:
        """The routines that are finished, in words, as in lists.Together.wins."""
        return {f"routine-{part}": say(f"{PARTS[part]} done!") for part, steps in self.all(day).items() if steps and all(s["done"] for s in steps)}

    def add(self, part: str, titles: list[str]) -> None:
        """At the end. One that's already in this routine isn't added twice."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            there = {r["title"].casefold(): r["spot"] for r in db.execute("SELECT title, spot FROM routine_steps WHERE part = ?", (part,))}
            new = [t for t in titles if t.casefold() not in there]
            if len(there) + len(new) > MOST:
                raise ValueError(f"There's room for {MOST} steps in a routine.")
            last = max(there.values(), default=0)
            db.executemany("INSERT INTO routine_steps (part, spot, title) VALUES (?, ?, ?)", [(part, last + i, t) for i, t in enumerate(new, 1)])

    def mark(self, step: int, day: date, done: bool) -> None:
        with self.db() as db:
            db.execute("UPDATE routine_steps SET done = ? WHERE id = ?", (str(day) if done else "", step))

    def change(self, part: str, titles: dict[int, str], up: int = 0, down: int = 0) -> None:
        """Rename steps, remove the ones without a name, and move one a place up or down. Ones that aren't there anymore are skipped."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            order = []
            for r in db.execute("SELECT id, title FROM routine_steps WHERE part = ? ORDER BY spot, id", (part,)).fetchall():
                if titles.get(r["id"], r["title"]):
                    order.append(r["id"])
                else:
                    db.execute("DELETE FROM routine_steps WHERE id = ?", (r["id"],))
            for step, by in ((up, -1), (down, 1)):
                if step in order:
                    at = order.index(step)
                    order.insert(max(0, at + by), order.pop(at))
            for spot, step in enumerate(order, 1):
                db.execute("UPDATE routine_steps SET spot = ?, title = COALESCE(?, title) WHERE id = ?", (spot, titles.get(step), step))


def register(app, zone):
    def now() -> datetime:
        return datetime.now(zone())

    def back(editing: str = ""):
        if request.form.get("back") == "calendar":
            return redirect(url_for("index", month=request.form.get("month") or None, _anchor="w-routines"))
        return redirect(url_for("routines_page", change=editing or None, _anchor=editing or None))

    @app.get("/routines")
    def routines_page():
        s, at = g.store.settings(), now()
        part, every = part_of(at, s["evening_from"]), g.store.routines.all(day_of(at))
        return render_template(
            "routines.html", page="routines", names=PARTS, part=part, routines=sorted(every.items(), key=lambda r: r[0] != part),  # the one for now first
            longest=LONGEST, changing=request.args.get("change"), evening_from=s["evening_from"], live=s["display"] == "live",
            shown="routines" in dict(widgets.picks(s, s["display"] == "live")["on"]), won=session.pop("won", ""), burst="")

    @app.post("/routines/<any(morning, evening):part>")
    def add_steps(part):
        with telling():
            titles = [t[:LONGEST] for t in read_groceries(request.form.get("steps", ""))]
            if not titles:
                raise ValueError("Write at least one step.")
            g.store.routines.add(part, titles)
        return back()

    @app.post("/routines/steps/<int:step>")
    def mark_step(step):
        mine, day = g.store.routines, day_of(now())
        before = mine.wins(day)
        mine.mark(step, day, request.form.get("done") == "1")
        new = [words for key, words in mine.wins(day).items() if key not in before]
        if new and g.store.settings()["confetti"]:
            session["won"] = " ".join(new)
        return back()

    @app.post("/routines/<any(morning, evening):part>/change")
    def change_steps(part):
        f, titles = request.form, {}
        try:
            up, down, remove = (int(f.get(k) or 0) for k in ("up", "down", "remove"))
            for step, title in zip(f.getlist("step"), f.getlist("title")):
                titles[int(step)] = " ".join(title.split())[:LONGEST]
        except ValueError:
            abort(400)
        if remove:
            titles[remove] = ""
        g.store.routines.change(part, titles, up, down)
        return back(part if up or down or remove else "")

    @app.post("/routines/evening-from")
    def evening_starts():
        try:
            start = time.fromisoformat(request.form.get("from", ""))
        except ValueError:
            start = FRESH
        if start <= FRESH:
            flash("Pick a time after 3 in the morning.")
        else:
            g.store.save_settings(evening_from=start.strftime("%H:%M"))
            flash("Saved.")
        return back()
