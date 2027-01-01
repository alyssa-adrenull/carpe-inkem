"""The someday list: things someone wants to do and has no day for yet. Put on a day, one becomes an event and leaves the list.

It belongs to one person, and only their own pages show it. Once something is an event, it's like any other on that calendar.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from flask import flash, g, redirect, render_template, request, url_for

from .forms import telling
from .languages.dates import write

TABLES = """
    CREATE TABLE IF NOT EXISTS someday (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL);
"""
LONGEST, MOST = 200, 500
GONE = "That isn't on your someday list anymore, so nothing was changed."


def clean(title: str) -> str:
    title = " ".join(title.split())[:LONGEST]
    if not title:
        raise ValueError("Write what you'd like to do.")
    return title


class Someday:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        """Each with its id and title, newest first."""
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM someday ORDER BY id DESC")]

    def title(self, item_id: int) -> str:
        with self.db() as db:
            row = db.execute("SELECT title FROM someday WHERE id = ?", (item_id,)).fetchone()
        if not row:
            raise ValueError(GONE)
        return row["title"]

    def add(self, title: str) -> None:
        title = clean(title)
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM someday").fetchone()[0] >= MOST:
                raise ValueError(f"There's room for {MOST} on your someday list. Do or remove one first.")
            db.execute("INSERT INTO someday (title) VALUES (?)", (title,))

    def change(self, item_id: int, title: str) -> None:
        title = clean(title)
        with self.db() as db:
            if not db.execute("UPDATE someday SET title = ? WHERE id = ?", (title, item_id)).rowcount:
                raise ValueError(GONE)

    def remove(self, item_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM someday WHERE id = ?", (item_id,))


def as_event(title: str, day: str, at: str) -> dict:
    """The event form's fields for a whole day, or for an hour if there's a time."""
    fields = {"title": title, "first_day": day, "last_day": day}
    if not at:
        return fields | {"all_day": "1"}
    try:
        start = datetime.combine(date.fromisoformat(day), time.fromisoformat(at))
        end = start + timedelta(hours=1)
    except (ValueError, OverflowError):
        raise ValueError("Check the day and time.") from None
    return fields | {"start_time": at, "last_day": str(end.date()), "end_time": f"{end:%H:%M}"}


def register(app, today, zone, read_event_form, put_event):
    def asked_day() -> date | None:
        """The day someone came from the calendar with, to pick something for."""
        try:
            day = date.fromisoformat(request.args.get("day", ""))
        except ValueError:
            return None
        return day if day >= today() else None

    def back():
        return redirect(url_for("someday_page", day=asked_day()))

    @app.get("/someday")
    def someday_page():
        return render_template("someday.html", page="someday", items=g.store.someday.all(), day=asked_day(), today=today(), zone=zone().key, longest=LONGEST)

    @app.post("/someday")
    def add_someday():
        with telling():
            g.store.someday.add(request.form.get("title", ""))
        return back()

    @app.post("/someday/<int:item_id>")
    def change_someday(item_id):
        with telling():
            g.store.someday.change(item_id, request.form.get("title", ""))
        return back()

    @app.post("/someday/<int:item_id>/plan")
    def plan_someday(item_id):
        with telling():
            title = g.store.someday.title(item_id)
            event = read_event_form(as_event(title, request.form.get("day", ""), request.form.get("time", "")))
            day = date.fromisoformat(event["first_day"])
            if day < today():
                raise ValueError("Pick today or a later day.")
            put_event(event)  # on the calendar picked in the form
            g.store.someday.remove(item_id)
            when = "today" if day == today() else write(day, "%A, %B %-d" if day.year == today().year else "%A, %B %-d, %Y")
            flash(f"{title} is on your calendar for {when}.")
            if asked_day():
                return redirect(url_for("index", month=f"{day:%Y-%m}"))
        return back()

    @app.post("/someday/<int:item_id>/todo")
    def someday_to_do(item_id):
        """For something to do soon that doesn't need a day."""
        with telling():
            title = g.store.someday.title(item_id)
            g.store.lists.add_todo(title, 0)
            g.store.someday.remove(item_id)
            flash(f"{title} is on your to-do list now.")
        return back()

    @app.post("/someday/<int:item_id>/delete")
    def delete_someday(item_id):
        g.store.someday.remove(item_id)
        return back()
