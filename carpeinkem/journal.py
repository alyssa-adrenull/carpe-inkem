"""One person's journal: a line a day at most.

It's personal, so only the Journal page, their own searches and year in review, and the pages they print for themselves (paper.py and book.py) read it.
Nothing that draws a screen, sends an alert, prints a month or shares a calendar may use it, and the privacy page promises that.
"""
from __future__ import annotations

from datetime import date

TABLES = """
    CREATE TABLE IF NOT EXISTS journal (day TEXT PRIMARY KEY, line TEXT NOT NULL, star INTEGER NOT NULL DEFAULT 0,  -- star is 1 for the year in review
        ask TEXT NOT NULL DEFAULT '');  -- the question it answers, from questions.py, or empty
"""
LONGEST = 280


class Journal:
    def __init__(self, db):
        self.db = db

    def year(self, year: int) -> list[dict]:
        """A year's lines, oldest first."""
        return self.between(date(year, 1, 1), date(year, 12, 31))

    def between(self, first: date, last: date) -> list[dict]:
        with self.db() as db:
            rows = db.execute("SELECT * FROM journal WHERE day BETWEEN ? AND ? ORDER BY day", (str(first), str(last)))
            return [{"day": date.fromisoformat(r["day"]), "line": r["line"], "star": bool(r["star"]), "ask": r["ask"]} for r in rows]

    def line(self, day: date) -> str:
        with self.db() as db:
            row = db.execute("SELECT line FROM journal WHERE day = ?", (str(day),)).fetchone()
        return row["line"] if row else ""

    def ask(self, day: date) -> str:
        """The question that day's line answers, or nothing."""
        with self.db() as db:
            row = db.execute("SELECT ask FROM journal WHERE day = ?", (str(day),)).fetchone()
        return row["ask"] if row else ""

    def years(self) -> list[int]:
        """The ones with something in them, newest first."""
        with self.db() as db:
            return [int(r[0]) for r in db.execute("SELECT DISTINCT substr(day, 1, 4) FROM journal ORDER BY 1 DESC")]

    def before(self, day: date) -> list[dict]:
        """What was written on the same day in earlier years, newest first."""
        with self.db() as db:
            rows = db.execute("SELECT day, line, ask FROM journal WHERE substr(day, 6) = ? AND day < ? ORDER BY day DESC",
                              (f"{day:%m-%d}", str(day)))
            return [{"day": date.fromisoformat(r["day"]), "line": r["line"], "ask": r["ask"]} for r in rows]

    def save(self, day: date, line: str, seen: str, ask: str = "") -> bool:
        """Write a day's line. `seen` is the one that was on the page. If another was saved since, it stays, and this is False."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT line FROM journal WHERE day = ?", (str(day),)).fetchone()
            if row and row["line"] not in (seen, line):
                return False
            db.execute("INSERT INTO journal (day, line, ask) VALUES (?, ?, ?) ON CONFLICT DO UPDATE SET line = excluded.line, ask = excluded.ask", (str(day), line, ask))
            return True

    def star(self, day: date, on: bool) -> None:
        with self.db() as db:
            db.execute("UPDATE journal SET star = ? WHERE day = ?", (int(on), str(day)))

    def remove(self, day: date) -> None:
        with self.db() as db:
            db.execute("DELETE FROM journal WHERE day = ?", (str(day),))
