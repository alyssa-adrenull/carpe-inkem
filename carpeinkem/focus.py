"""The focus timer: pick a to-do, start, and see where the time went that week.

The server keeps the time, so a timer goes on when the page is closed, and every device shows the same one. Someone has one
timer at a time, and it's theirs alone: only their own page shows it, also when the to-do is on a shared calendar.
"""
from __future__ import annotations

import time as clock
from datetime import date, datetime, timedelta

from flask import flash, g, redirect, render_template, request, session, url_for

from .forms import telling
from .languages import say
from .model import week_start
from .morning import short

TABLES = """
    CREATE TABLE IF NOT EXISTS focus_times (  -- todo is its key as in lists.Together, or empty. planned is in minutes, or 0 for no end.
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, todo TEXT NOT NULL DEFAULT '', day TEXT NOT NULL, planned INTEGER NOT NULL,
        secs REAL NOT NULL DEFAULT 0,  -- counted so far, and whole minutes once it's over
        since REAL NOT NULL DEFAULT 0,  -- when it last went on, or 0 while it's paused or over
        over INTEGER NOT NULL DEFAULT 0);
"""
LENGTHS = (15, 25, 45, 60)
LONGEST_TITLE, LONGEST = 200, 240  # letters, and minutes. A timer without an end stops there, in case it was forgotten.
MOST = 20_000
GONE = "That timer isn't there anymore, so nothing was changed."


def length(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    return " ".join(w for w in (f"{hours} h" if hours else "", f"{rest} min" if rest or not hours else "") if w)


class Focus:
    def __init__(self, db):
        self.db = db

    def _end(self, db, row, now: float) -> bool:
        """Saves it in whole minutes. Less than one is most likely a wrong tap, so that's forgotten."""
        secs = min(self._counted(row, now), self._most(row))
        minutes = round(secs / 60) if secs >= 60 else 0
        if minutes:
            db.execute("UPDATE focus_times SET secs = ?, since = 0, over = 1 WHERE id = ?", (minutes * 60, row["id"]))
        else:
            db.execute("DELETE FROM focus_times WHERE id = ?", (row["id"],))
        return bool(minutes)

    @staticmethod
    def _counted(row, now: float) -> float:
        return row["secs"] + (max(0, now - row["since"]) if row["since"] else 0)

    @staticmethod
    def _most(row) -> int:
        return (row["planned"] or LONGEST) * 60

    def now(self, now: float, today: date) -> tuple[dict | None, int | None]:
        """The timer that's on, with its `counted` seconds. If it ran out since anyone looked, it's saved, and its number comes second."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM focus_times WHERE NOT over").fetchone()
            if not row:
                return None, None
            if self._counted(row, now) >= self._most(row):
                self._end(db, row, now)
                return None, row["id"]
            if not row["since"] and row["day"] < str(today):  # paused and left since another day
                self._end(db, row, now)
                return None, None
            return dict(row) | {"counted": self._counted(row, now)}, None

    def start(self, title: str, todo: str, planned: int, now: float, day: date) -> None:
        """One that's still on is finished first."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for row in db.execute("SELECT * FROM focus_times WHERE NOT over").fetchall():
                self._end(db, row, now)
            if db.execute("SELECT COUNT(*) FROM focus_times").fetchone()[0] >= MOST:
                raise ValueError("There's no room for more. Remove some old ones first.")
            db.execute("INSERT INTO focus_times (title, todo, day, planned, since) VALUES (?, ?, ?, ?, ?)", (title, todo, str(day), planned, now))

    def pause(self, number: int, now: float, on: bool) -> None:
        """Hold the clock, or let it go on. Doing either twice changes nothing."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM focus_times WHERE id = ? AND NOT over", (number,)).fetchone()
            if row and bool(row["since"]) != on:
                db.execute("UPDATE focus_times SET secs = ?, since = ? WHERE id = ?", (self._counted(row, now), now if on else 0, number))

    def finish(self, number: int, now: float) -> bool:
        """Whether there was anything to save."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM focus_times WHERE id = ?", (number,)).fetchone()
            return bool(row) and (bool(row["over"]) or self._end(db, row, now))

    def one(self, number: int) -> dict | None:
        """One that's over, with its `minutes`."""
        with self.db() as db:
            row = db.execute("SELECT * FROM focus_times WHERE id = ? AND over", (number,)).fetchone()
        return dict(row) | {"minutes": int(row["secs"] // 60)} if row else None

    def between(self, start: date, end: date) -> list[dict]:
        """Those that are over, for the days from start up to end, the latest first."""
        with self.db() as db:
            return [dict(r) | {"minutes": int(r["secs"] // 60), "day": date.fromisoformat(r["day"])} for r in db.execute(
                "SELECT * FROM focus_times WHERE over AND day >= ? AND day < ? ORDER BY day DESC, id DESC", (str(start), str(end)))]

    def first_day(self) -> date | None:
        with self.db() as db:
            found = db.execute("SELECT MIN(day) FROM focus_times WHERE over").fetchone()[0]
        return date.fromisoformat(found) if found else None

    def titles(self) -> list[tuple[str, date]]:
        """Everything time went to, with the last day, the latest first."""
        with self.db() as db:
            rows = db.execute("SELECT title, day FROM focus_times ORDER BY day DESC, id DESC").fetchall()
        found = {}
        for r in rows:
            found.setdefault(r["title"].casefold(), (r["title"], date.fromisoformat(r["day"])))
        return list(found.values())

    def change(self, number: int, title: str, minutes: int) -> None:
        with self.db() as db:
            if not db.execute("UPDATE focus_times SET title = ?, secs = ? WHERE id = ? AND over", (title, minutes * 60, number)).rowcount:
                raise ValueError(GONE)

    def remove(self, number: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM focus_times WHERE id = ?", (number,))

    def due(self, after: float, now: float) -> list[tuple[float, dict]]:
        """When the timer ran out, if that was in (after, now]. An open page saves it at that moment, and then there's nothing to alert."""
        with self.db() as db:
            row = db.execute("SELECT * FROM focus_times WHERE NOT over AND since AND planned").fetchone()
        when = row and row["since"] + row["planned"] * 60 - row["secs"]
        return [(when, dict(row))] if row and after < when <= now else []


def message(timer: dict, says: str) -> dict:
    """What the phone shows. As with reminders, it only names the to-do if the person chose that."""
    done = length(timer["planned"])
    return {"title": say("Time's up"), "body": say("{done} on {title}.", done=done, title=short(timer["title"])) if says == "full" else say("Your {done} timer is done.", done=done),
            "tag": f"focus-{timer['id']}", "url": f"/focus?done={timer['id']}"}


def by_title(times: list[dict]) -> list[dict]:
    """What the time went to, the most first, whatever the capitals."""
    found = {}
    for t in times:
        one = found.setdefault(t["title"].casefold(), {"title": t["title"], "minutes": 0, "times": 0})
        one["minutes"] += t["minutes"]
        one["times"] += 1
    return sorted(found.values(), key=lambda o: -o["minutes"])


def register(app, accounts, today, first_weekday):
    def open_todos() -> list[dict]:
        return [t for t in g.together.todos(today()) if t["open"]]

    def read_title() -> str:
        title = " ".join(request.form.get("title", "").split())[:LONGEST_TITLE]
        if not title:
            raise ValueError("Write what you're working on, or pick a to-do.")
        return title

    def read_minutes(typed: str, least: int = 1) -> int:
        try:
            minutes = int(typed)
        except ValueError:
            minutes = -1
        if not least <= minutes <= LONGEST:
            raise ValueError(f"Pick between 1 and {LONGEST} minutes.")
        return minutes

    def to_week(day: str | None):
        return redirect(url_for("focus_page", week=day or None, _anchor="week"))

    @app.get("/focus")
    def focus_page():
        mine, now, s = g.store.focus, today(), g.store.settings()
        on, ran_out = mine.now(clock.time(), now)
        if ran_out:  # the address says so, for when the page is loaded again
            return redirect(url_for("focus_page", done=ran_out))
        todos = open_todos()
        done = None if on else mine.one(request.args.get("done", 0, type=int))
        if done:  # numbers of to-dos get used again, so the words have to match too
            done["check"] = next((t for t in todos if str(t["key"]) == done["todo"] and t["title"] == done["title"]), None)
        this, first = week_start(now, first_weekday()), mine.first_day()
        try:
            start = min(this, week_start(date.fromisoformat(request.args.get("week", "")), first_weekday()))
        except (ValueError, OverflowError):
            start = this
        if first is None or start < first - timedelta(6):
            start = this
        times = mine.between(start, start + timedelta(7))
        days = [(d, sum(t["minutes"] for t in times if t["day"] == d)) for d in (start + timedelta(i) for i in range(7))]
        names = {t["title"].casefold() for t in todos}
        return render_template(
            "focus.html", page="focus", on=on, done=done, todos=todos, today=now, lengths=LENGTHS, length=length, longest=LONGEST, longest_title=LONGEST_TITLE,
            picked=s["focus_length"], sound=s["focus_sound"], lately=[t for t, _ in mine.titles() if t.casefold() not in names][:20],
            start=start, last=start + timedelta(6), this=start == this, times=times, things=by_title(times), days=days, total=sum(m for _, m in days),
            before=start - timedelta(7) if first and first < start else None, after=start + timedelta(7) if start < this else None,
            alerts_on=bool(accounts.phones(g.user["id"])), won=session.pop("won", ""), burst=session.pop("burst", ""))

    @app.post("/focus")
    def start_focus():
        """A to-do's own button, or what they typed. `more` goes on with one that's over, for a few minutes."""
        f, mine = request.form, g.store.focus
        with telling():
            if "more" in f:
                old = mine.one(int(f["more"]) if f["more"].isdecimal() else 0)
                if not old:
                    raise ValueError(GONE)
                mine.start(old["title"], old["todo"], read_minutes(f.get("minutes", ""), 0), clock.time(), today())
                return redirect(url_for("focus_page"))
            todo = ""
            if "todo" in f:
                found = next((t for t in open_todos() if str(t["key"]) == f["todo"]), None)
                if not found:
                    raise ValueError("That to-do isn't open anymore.")
                title, todo = found["title"], f["todo"]
            else:
                title = read_title()
                todo = next((str(t["key"]) for t in open_todos() if t["title"] == title), "")
            minutes = read_minutes(f.get("own", "") if f.get("minutes") == "own" else f.get("minutes", ""), 1 if f.get("minutes") == "own" else 0)
            g.store.save_settings(focus_length=minutes, focus_sound="sound" in f)
            mine.start(title, todo, minutes, clock.time(), today())
        return redirect(url_for("focus_page"))

    @app.post("/focus/<int:number>/<any(pause, resume):what>")
    def pause_focus(number, what):
        g.store.focus.pause(number, clock.time(), what == "resume")
        return redirect(url_for("focus_page"))

    @app.post("/focus/<int:number>/finish")
    def finish_focus(number):
        if g.store.focus.finish(number, clock.time()):
            return redirect(url_for("focus_page", done=number))
        flash("That was less than a minute, so it isn't counted.")
        return redirect(url_for("focus_page"))

    @app.post("/focus/<int:number>/change")
    def change_focus(number):
        with telling():
            g.store.focus.change(number, read_title(), read_minutes(request.form.get("minutes", "")))
        return to_week(request.form.get("week"))

    @app.post("/focus/<int:number>/delete")
    def delete_focus(number):
        g.store.focus.remove(number)
        return to_week(request.form.get("week"))
