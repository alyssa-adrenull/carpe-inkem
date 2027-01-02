"""Goals for the year: a few things someone wants to do, each broken into steps to tick.

They belong to one person. Only their own pages show them: this one, the Journal page, the monthly reset, the year in review for the ones they reached,
and the paper page if they ask for it. No screen, shared calendar, alert or printed month does.
"""
from __future__ import annotations

from datetime import date

from flask import abort, g, redirect, render_template, request, session, url_for

from .forms import telling
from .languages import say

TABLES = """
    CREATE TABLE IF NOT EXISTS goals (  -- done is the day it was reached, or empty
        id INTEGER PRIMARY KEY AUTOINCREMENT, year INTEGER NOT NULL, title TEXT NOT NULL, why TEXT NOT NULL DEFAULT '', done TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS goal_steps (
        id INTEGER PRIMARY KEY AUTOINCREMENT, goal INTEGER NOT NULL, title TEXT NOT NULL, done TEXT NOT NULL DEFAULT '');
    CREATE INDEX IF NOT EXISTS goal_steps_goal ON goal_steps (goal);
    CREATE TRIGGER IF NOT EXISTS goal_gone AFTER DELETE ON goals BEGIN DELETE FROM goal_steps WHERE goal = OLD.id; END;
"""
LONGEST, LONGEST_WHY = 120, 240
MOST, MOST_STEPS = 20, 40  # goals in a year, and steps in a goal
GONE = "That goal isn't there anymore, so nothing was changed."


def _row(r) -> dict:
    return dict(r) | {"done": date.fromisoformat(r["done"]) if r["done"] else None}


class Goals:
    def __init__(self, db):
        self.db = db

    def for_year(self, year: int, unfinished: bool = False) -> list[dict]:
        """Each with its id, year, title, why, done (a day or None) and steps, which have an id, title and done. Unfinished ones first."""
        with self.db() as db:
            found = [_row(r) | {"steps": []} for r in db.execute("SELECT * FROM goals WHERE year = ? ORDER BY done != '', id", (year,))]
            by_id = {f["id"]: f for f in found}
            for s in db.execute("SELECT s.* FROM goal_steps s JOIN goals g ON g.id = s.goal WHERE g.year = ? ORDER BY s.id", (year,)):
                by_id[s["goal"]]["steps"].append(_row(s))
        return [f for f in found if not (unfinished and f["done"])]

    def year_of(self, goal_id: int) -> int | None:
        with self.db() as db:
            row = db.execute("SELECT year FROM goals WHERE id = ?", (goal_id,)).fetchone()
        return row["year"] if row else None

    def goal_of(self, step_id: int) -> int | None:
        with self.db() as db:
            row = db.execute("SELECT goal FROM goal_steps WHERE id = ?", (step_id,)).fetchone()
        return row["goal"] if row else None

    def first_year(self) -> int | None:
        with self.db() as db:
            return db.execute("SELECT MIN(year) FROM goals").fetchone()[0]

    def _room(self, db, year: int) -> None:
        if db.execute("SELECT COUNT(*) FROM goals WHERE year = ?", (year,)).fetchone()[0] >= MOST:
            raise ValueError(f"{year} already has {MOST} goals, which is all there's room for. Finish or delete one first.")

    def _add_steps(self, db, goal_id: int, steps: list[str]) -> None:
        if db.execute("SELECT COUNT(*) FROM goal_steps WHERE goal = ?", (goal_id,)).fetchone()[0] + len(steps) > MOST_STEPS:
            raise ValueError(f"A goal has room for {MOST_STEPS} steps. Try fewer, bigger ones, or make it two goals.")
        db.executemany("INSERT INTO goal_steps (goal, title) VALUES (?, ?)", [(goal_id, s) for s in steps])

    def add(self, year: int, title: str, why: str = "", steps: list[str] = ()) -> int:
        with self.db() as db:
            self._room(db, year)
            goal_id = db.execute("INSERT INTO goals (year, title, why) VALUES (?, ?, ?)", (year, title, why)).lastrowid
            self._add_steps(db, goal_id, list(steps))
        return goal_id

    def add_steps(self, goal_id: int, steps: list[str]) -> None:
        with self.db() as db:
            if not db.execute("SELECT 1 FROM goals WHERE id = ?", (goal_id,)).fetchone():
                raise ValueError(GONE)
            self._add_steps(db, goal_id, steps)

    def change(self, goal_id: int, title: str, why: str, steps: dict[int, str]) -> None:
        """`steps` has new words by id. A step with none is removed, and one that's left out stays the same."""
        with self.db() as db:
            if not db.execute("UPDATE goals SET title = ?, why = ? WHERE id = ?", (title, why, goal_id)).rowcount:
                raise ValueError(GONE)
            db.executemany("UPDATE goal_steps SET title = ? WHERE id = ? AND goal = ?", [(words, i, goal_id) for i, words in steps.items() if words])
            db.executemany("DELETE FROM goal_steps WHERE id = ? AND goal = ?", [(i, goal_id) for i, words in steps.items() if not words])

    def reach(self, goal_id: int, day: date | None) -> str:
        """Marks it as reached that day, or not yet. Returns what it's called."""
        with self.db() as db:
            row = db.execute("SELECT title FROM goals WHERE id = ?", (goal_id,)).fetchone()
            if not row:
                raise ValueError(GONE)
            db.execute("UPDATE goals SET done = ? WHERE id = ?", (str(day or ""), goal_id))
        return row["title"]

    def tick(self, step_id: int, day: date | None) -> None:
        with self.db() as db:
            if not db.execute("UPDATE goal_steps SET done = ? WHERE id = ?", (str(day or ""), step_id)).rowcount:
                raise ValueError("That step isn't there anymore, so nothing was changed.")

    def move(self, goal_id: int, year: int) -> None:
        with self.db() as db:
            self._room(db, year)
            if not db.execute("UPDATE goals SET year = ? WHERE id = ? AND done = ''", (year, goal_id)).rowcount:
                raise ValueError(GONE)

    def remove(self, goal_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM goals WHERE id = ?", (goal_id,))


def usual_year(goals: Goals, now: date) -> int:
    """This year, or in December the next one, unless there's still something to finish."""
    return now.year + (now.month == 12 and not goals.for_year(now.year, unfinished=True))


def moves_to(year: int, now: date) -> int | None:
    """Where a goal that isn't finished can go on, once its year is over or nearly is."""
    return now.year if year < now.year else year + 1 if year == now.year and now.month == 12 else None


def tidy(words: str, longest: int) -> str:
    return " ".join(words.split())[:longest].strip()


def lines(words: str) -> list[str]:
    return [line for line in (tidy(l, LONGEST) for l in words.splitlines()) if line]


def register(app, today, first_year: int):
    def back(year: int | None, goal_id: int | None = None):
        return redirect(url_for("goals_page", year=year, _anchor=f"goal-{goal_id}" if year and goal_id else None))

    def named() -> tuple[str, str]:
        title = tidy(request.form.get("title", ""), LONGEST)
        if not title:
            raise ValueError("Write what the goal is.")
        return title, tidy(request.form.get("why", ""), LONGEST_WHY)

    def on() -> date | None:
        return today() if request.form.get("done") == "1" else None

    @app.get("/goals")
    def goals_page():
        now, mine = today(), g.store.goals
        year = request.args.get("year", type=int) or usual_year(mine, now)
        if not first_year <= year <= now.year + 1:
            abort(404)
        found = mine.for_year(year)
        earliest = min(mine.first_year() or now.year, now.year)
        return render_template(
            "goals.html", page="goals", today=now, year=year, goals=found, reached=sum(bool(f["done"]) for f in found), next_year=moves_to(year, now),
            before=year - 1 if year > earliest else None, after=year + 1 if year <= now.year else None,
            longest=LONGEST, longest_why=LONGEST_WHY, won=session.pop("goal_won", ""), burst=session.pop("burst", ""))

    @app.post("/goals")
    def add_goal():
        now = today()
        year = request.form.get("year", type=int) or usual_year(g.store.goals, now)
        if year not in (now.year, now.year + 1):
            abort(400)
        goal_id = None
        with telling():
            goal_id = g.store.goals.add(year, *named(), lines(request.form.get("steps", "")))
        return back(year, goal_id)

    @app.post("/goals/<int:goal_id>")
    def change_goal(goal_id):
        with telling():
            title, why = named()
            steps = {int(k[5:]): tidy(words, LONGEST) for k, words in request.form.items() if k.startswith("step-") and k[5:].isdecimal()}
            g.store.goals.change(goal_id, title, why, steps)
        return back(g.store.goals.year_of(goal_id), goal_id)

    @app.post("/goals/<int:goal_id>/steps")
    def add_goal_steps(goal_id):
        with telling():
            steps = lines(request.form.get("steps", ""))
            if not steps:
                raise ValueError("Write what the step is.")
            g.store.goals.add_steps(goal_id, steps)
        return back(g.store.goals.year_of(goal_id), goal_id)

    @app.post("/goals/steps/<int:step_id>")
    def tick_goal_step(step_id):
        with telling():
            g.store.goals.tick(step_id, on())
            if on() and g.store.settings()["confetti"]:
                session["burst"] = f"goal-step/{step_id}"
        goal_id = g.store.goals.goal_of(step_id)
        # The monthly reset has the same boxes, and wants to stay where it is.
        if request.form.get("back") == "reset" and "reset_page" in app.view_functions:
            return redirect(url_for("reset_page"))
        return back(g.store.goals.year_of(goal_id) if goal_id else None, goal_id)

    @app.post("/goals/<int:goal_id>/reached")
    def reach_goal(goal_id):
        with telling():
            title = g.store.goals.reach(goal_id, on())
            if on() and g.store.settings()["confetti"]:
                session["goal_won"] = say(f"You did it! {title}{'' if title[-1] in '.!?' else '.'}")
        return back(g.store.goals.year_of(goal_id), goal_id)

    @app.post("/goals/<int:goal_id>/move")
    def move_goal(goal_id):
        year = g.store.goals.year_of(goal_id)
        with telling():
            to = moves_to(year, today()) if year else None
            if not to:
                raise ValueError(GONE)
            g.store.goals.move(goal_id, to)
            year = to
        return back(year, goal_id)

    @app.post("/goals/<int:goal_id>/delete")
    def delete_goal(goal_id):
        year = g.store.goals.year_of(goal_id)
        g.store.goals.remove(goal_id)
        return back(year)
