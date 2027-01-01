"""Small wins: little things that went well, as many a day as someone likes, to look back on.

They belong to one person. Only their own pages show them, and the book of their year (book.py): no screen, shared calendar, alert or printed month does.
("Wins" elsewhere, as in lists.py, are finished to-dos and habit streaks that get confetti.)
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from itertools import groupby

from flask import g, redirect, render_template, request, session, url_for

from .forms import telling

TABLES = """
    CREATE TABLE IF NOT EXISTS small_wins (id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL, title TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS small_wins_day ON small_wins (day);
"""
LONGEST, MOST = 200, 20_000
OLD = timedelta(7)  # how far back a win has to be before it's worth a reminder


class SmallWins:
    def __init__(self, db):
        self.db = db

    def _rows(self, sql: str, *values) -> list[dict]:
        with self.db() as db:
            return [dict(r) | {"day": date.fromisoformat(r["day"])} for r in db.execute(sql, values)]

    def between(self, start: date, end: date) -> list[dict]:
        """Each with its id, day and title, the latest day first. `end` isn't included."""
        return self._rows("SELECT * FROM small_wins WHERE day >= ? AND day < ? ORDER BY day DESC, id", str(start), str(end))

    def add(self, day: date, title: str) -> int:
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM small_wins").fetchone()[0] >= MOST:
                raise ValueError(f"There's room for {MOST:,} wins, and you've filled it. That's quite a winning streak.")
            return db.execute("INSERT INTO small_wins (day, title) VALUES (?, ?)", (str(day), title)).lastrowid

    def change(self, win_id: int, day: date, title: str) -> None:
        with self.db() as db:
            if not db.execute("UPDATE small_wins SET day = ?, title = ? WHERE id = ?", (str(day), title, win_id)).rowcount:
                raise ValueError("That win isn't there anymore, so nothing was changed.")

    def remove(self, win_id: int) -> date | None:
        """Returns the day it was on."""
        with self.db() as db:
            row = db.execute("SELECT day FROM small_wins WHERE id = ?", (win_id,)).fetchone()
            db.execute("DELETE FROM small_wins WHERE id = ?", (win_id,))
        return date.fromisoformat(row["day"]) if row else None

    def around(self, start: date, end: date) -> tuple[date | None, date | None]:
        """The nearest days with a win before `start`, and from `end` on."""
        with self.db() as db:
            found = db.execute("SELECT (SELECT MAX(day) FROM small_wins WHERE day < ?), (SELECT MIN(day) FROM small_wins WHERE day >= ?)",
                               (str(start), str(end))).fetchone()
        return tuple(date.fromisoformat(d) if d else None for d in found)

    def an_old_one(self, today: date, but: int = 0) -> dict | None:
        """Any win from a while back, and not `but`, unless that's the only one."""
        ids = [r["id"] for r in self._rows("SELECT * FROM small_wins WHERE day <= ?", str(today - OLD))]
        ids = [i for i in ids if i != but] or ids
        return self._rows("SELECT * FROM small_wins WHERE id = ?", random.choice(ids))[0] if ids else None


def month_after(day: date) -> date:
    return (day.replace(day=1) + timedelta(31)).replace(day=1)


def register(app, today, first_year: int):
    first = date(first_year, 1, 1)

    def read() -> tuple[date, str]:
        title = " ".join(request.form.get("title", "").split())[:LONGEST]
        if not title:
            raise ValueError("Write what went well.")
        try:
            day = date.fromisoformat(request.form.get("day") or str(today()))
        except ValueError:
            raise ValueError("Pick a day for it.") from None
        if not first <= day <= today():
            raise ValueError("Pick today or a day before it.")
        return day, title

    def back(day: date | None):
        """To the page it was sent from, or the month that day is in."""
        if request.form.get("back") == "calendar":
            return redirect(url_for("index"))
        if request.form.get("back") == "journal":
            return redirect(url_for("journal_page", _anchor="wins"))
        now = today()
        month = None if not day or day.replace(day=1) == now.replace(day=1) else f"{day:%Y-%m}"
        return redirect(url_for("small_wins_page", month=month))

    @app.get("/wins")
    def small_wins_page():
        now, mine = today(), g.store.small_wins
        try:
            shown = date.fromisoformat(request.args.get("month", "") + "-01")
            if not first <= shown <= now:
                raise ValueError
        except ValueError:
            shown = now.replace(day=1)
        end = month_after(shown)
        wins = mine.between(shown, end)
        before, after = mine.around(shown, end)
        this = shown == now.replace(day=1)
        if not this and not after:
            after = now
        again = request.args.get("again", type=int)
        return render_template(
            "small_wins.html", page="small_wins", today=now, yesterday=now - timedelta(1), shown=shown, this=this, count=len(wins),
            days=[(day, list(some)) for day, some in groupby(wins, key=lambda w: w["day"])], before=before, after=after, first=first, longest=LONGEST,
            old=mine.an_old_one(now, again) if again is not None else None, has_old=mine.around(now - OLD + timedelta(1), now)[0],
            won="", burst=session.pop("burst", ""),
        )

    @app.post("/wins")
    def add_small_win():
        day = None
        with telling():
            day, title = read()
            win_id = g.store.small_wins.add(day, title)
            if g.store.settings()["confetti"]:
                session["burst"] = f"win/{win_id}"
        return back(day)

    @app.post("/wins/<int:win_id>")
    def change_small_win(win_id):
        day = None
        with telling():
            day, title = read()
            g.store.small_wins.change(win_id, day, title)
        return back(day)

    @app.post("/wins/<int:win_id>/delete")
    def delete_small_win(win_id):
        return back(g.store.small_wins.remove(win_id))
