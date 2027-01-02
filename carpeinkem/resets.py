"""The monthly reset: go through the to-dos that are still open, then pick a focus for the month ahead.

The focus belongs to one person. Only their own Calendar and reset pages show it, and the paper page if they ask for that:
no screen, shared calendar, alert or printed month does. What happens to a to-do is saved with the to-do, see lists.py.
"""
from __future__ import annotations

import hashlib
from datetime import date, timedelta

from flask import flash, g, redirect, render_template, request, session, url_for

from .languages import say
from .small_wins import month_after

TABLES = """
    CREATE TABLE IF NOT EXISTS resets (month TEXT PRIMARY KEY, focus TEXT NOT NULL);  -- a month like 2027-01. One that was skipped has no focus.
"""
LONGEST = 200
STEPS = 3  # of each goal
CHOICES = ("move", "day", "someday", "drop")
HALF = 15  # from this day on, a reset is for the next month
EARLY, LATE = 3, 5  # the Calendar page brings it up in the last days of a month and the first ones of the next


def month_for(today: date) -> date:
    """The month that a reset done today plans."""
    return today.replace(day=1) if today.day < HALF else month_after(today)


def is_time(today: date) -> bool:
    return today.day <= LATE or (month_after(today) - today).days <= EARLY


def unfinished(together, today: date) -> list[dict]:
    """Every open to-do, shared ones included. Chores that come back by themselves aren't left over from anything."""
    return [t for t in together.todos(today) if t["open"] and not t["every"]]


def waiting(together, today: date) -> list[dict]:
    """The ones that nobody has moved to the month ahead yet."""
    return [t for t in unfinished(together, today) if t["moved"] != f"{month_for(today):%Y-%m}"]


def mark(todo: dict) -> str:
    """Tells whether a to-do is still the one that was on the page, since numbers get used again."""
    return hashlib.sha256(todo["title"].encode()).hexdigest()[:12]


def goals_for(store, month: date) -> list[dict]:
    """The goals that aren't reached yet in the year of that month, each with its `next` few steps and how many are `ticked`."""
    found = store.goals.for_year(month.year, unfinished=True)
    return [f | {"next": [s for s in f["steps"] if not s["done"]][:STEPS], "ticked": sum(bool(s["done"]) for s in f["steps"])} for f in found]


class Resets:
    def __init__(self, db):
        self.db = db

    def all(self) -> dict[date, str]:
        """The focus of each month that had a reset, latest first. It's empty for one that was skipped."""
        with self.db() as db:
            return {date.fromisoformat(r["month"] + "-01"): r["focus"] for r in db.execute("SELECT * FROM resets ORDER BY month DESC")}

    def focus(self, month: date) -> str:
        return self.all().get(month.replace(day=1), "")

    def save(self, month: date, focus: str) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO resets VALUES (?, ?)", (f"{month:%Y-%m}", focus))

    def due(self, together, today: date) -> dict | None:
        """What the Calendar page says when it's time for one. Someone without to-dos who never did one isn't bothered."""
        if not is_time(today):
            return None
        done, month = self.all(), month_for(today)
        left = len(waiting(together, today))
        return {"month": month, "left": left} if month not in done and (left or any(done.values())) else None


def register(app, store_for, today, last_year: int):
    def page(typed=None):
        """`typed` is the form when something in it wasn't right, so nobody has to start over."""
        now, resets = today(), g.store.resets.all()
        month = month_for(now)
        before = (month - timedelta(1)).replace(day=1)
        every = unfinished(g.together, now)
        left = waiting(g.together, now)
        return render_template(
            "reset.html", page="reset", today=now, month=month, before=before, left=left, moved=[t for t in every if t not in left], mark=mark,
            focus=resets.get(month, ""), last_focus=resets.get(before, ""), earlier={m: f for m, f in resets.items() if f and m < before},
            goals=goals_for(g.store, month), typed=typed or {}, longest=LONGEST, start=max(now, month), last=date(last_year, 12, 31), won=session.pop("won", ""), burst="",
        )

    @app.get("/reset")
    def reset_page():
        return page()

    @app.post("/reset")
    def save_reset():
        now, form = today(), request.form
        month, picked = month_for(now), []
        for t in waiting(g.together, now):
            choice = form.get(f"do-{t['key']}")
            if choice not in CHOICES or choice == "someday" and t["cal"] or form.get(f"was-{t['key']}") != mark(t):
                continue  # not decided yet, or changed since by someone else
            day = None
            if choice == "day":
                try:
                    day = date.fromisoformat(form.get(f"day-{t['key']}", ""))
                except ValueError:
                    day = date.min
                if not now <= day <= date(last_year, 12, 31):
                    flash("Pick today or a later day for each to-do that goes on the calendar. Nothing is saved yet.")
                    return page(form)
            picked.append((t, choice, day))
        count = dict.fromkeys(CHOICES, 0)
        steps = [s["id"] for goal in goals_for(g.store, month) for s in goal["steps"] if not s["done"] and f"step-{s['id']}" in form]
        try:
            for step in steps:
                g.store.goals.tick(step, now)
            for t, choice, day in picked:
                store = store_for(str(t["cal"] or ""))
                if choice == "move":
                    store.lists.move_todo(t["id"], f"{month:%Y-%m}")
                else:
                    if day:
                        store.save_event({"title": t["title"], "location": "", "first_day": str(day), "last_day": str(day), "repeat": "none"})
                    elif choice == "someday":  # it's one person's list, so a shared to-do can't go there
                        g.store.someday.add(t["title"])
                    store.lists.remove("todos", t["id"])
                count[choice] += 1
        except ValueError as error:  # a full calendar. What came before it is done, and the rest is still on the page.
            flash(str(error))
            return page(form)
        g.store.resets.save(month, " ".join(form.get("focus", "").split())[:LONGEST])
        said = ", ".join(words for words in (
            count["move"] and say(f"{count['move']} moved to {month:%B}"), count["day"] and say(f"{count['day']} on the calendar"),
            count["someday"] and say(f"{count['someday']} on your someday list"), count["drop"] and say(f"{count['drop']} dropped"),
            steps and say(f"{len(steps)} goal step{'' if len(steps) == 1 else 's'} done")) if words)
        left = len(waiting(g.together, now))
        if left:
            flash(f"Saved: {said}. {left} still to go through, whenever you like." if said else f"Saved. {left} still to go through, whenever you like.")
        elif g.store.settings()["confetti"]:
            session["won"] = " ".join(filter(None, (say(f"All set for {month:%B}!"), said and f"{said}.")))
        else:
            flash(" ".join(filter(None, (say(f"All set for {month:%B}."), said and f"{said}."))))
        return redirect(url_for("reset_page"))

    @app.post("/reset/skip")
    def skip_reset():
        """The Calendar page stops asking this month. The reset page still works."""
        month = month_for(today())
        if month not in g.store.resets.all():
            g.store.resets.save(month, "")
        return redirect(url_for("index"))

    @app.post("/reset/<month>/remove")
    def remove_focus(month):
        if month in {f"{m:%Y-%m}" for m in g.store.resets.all()}:
            g.store.resets.save(date.fromisoformat(month + "-01"), "")
        return redirect(url_for("reset_page"))
