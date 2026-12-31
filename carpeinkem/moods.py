"""How each day felt, as a color. Private to one person: only the Moods page, their Widgets page and their year in review
may use this, never a screen, a shared calendar, an alert or a printed page. The privacy page says so."""
from __future__ import annotations

import calendar
from collections import Counter
from datetime import date

from .palettes import HUES

TABLES = """
    CREATE TABLE IF NOT EXISTS moods (day TEXT PRIMARY KEY, color TEXT NOT NULL);  -- one of palettes.HUES
"""
# What each color means until someone writes their own words. One without a word isn't offered.
NAMES = {"yellow": "Happy", "orange": "Excited", "pink": "Loved", "green": "Calm", "teal": "", "gray": "Tired",
         "blue": "Sad", "purple": "Anxious", "red": "Angry", "brown": ""}
LONGEST = 20


def words(settings: dict) -> dict[str, str]:
    """What each color means to this person, or empty for one they don't use."""
    return NAMES | settings["mood_names"]


def called(color: str, names: dict[str, str]) -> str:
    """A color's word. Days keep a color that lost its word, so those go by the color itself."""
    return names[color] or color.capitalize()


def in_color(year: int, today: date, days: dict[date, str], names: dict[str, str]) -> dict:
    """A year of moods, for the year in review."""
    def counts(found) -> list[tuple[str, str, int]]:
        return [(color, called(color, names), n) for color, n in sorted(Counter(found).items(), key=lambda c: (-c[1], HUES.index(c[0])))]

    months = []
    for m in range(1, 13):
        month = [date(year, m, n) for n in range(1, calendar.monthrange(year, m)[1] + 1)]
        summary = ", ".join(f"{name} {n}" for _, name, n in counts(days[d] for d in month if d in days))
        months.append({"name": calendar.month_name[m], "says": summary or "nothing picked", "days": [
            {"color": days.get(d), "ahead": d > today, "says": f"{d:%B} {d.day}: {called(days[d], names) if d in days else 'nothing picked'}"} for d in month]})
    picked = [c for d, c in days.items() if d.year == year]
    return {"months": months, "counts": counts(picked), "total": len(picked)}


class Moods:
    def __init__(self, db):
        self.db = db

    def any(self) -> bool:
        with self.db() as db:
            return db.execute("SELECT 1 FROM moods LIMIT 1").fetchone() is not None

    def between(self, first: date, last: date) -> dict[date, str]:
        with self.db() as db:
            rows = db.execute("SELECT day, color FROM moods WHERE day BETWEEN ? AND ? ORDER BY day", (str(first), str(last)))
            return {date.fromisoformat(r["day"]): r["color"] for r in rows}

    def pick(self, day: date, color: str) -> None:
        """Set a day's color, or take it off if it's empty."""
        with self.db() as db:
            if color:
                db.execute("INSERT OR REPLACE INTO moods VALUES (?, ?)", (str(day), color))
            else:
                db.execute("DELETE FROM moods WHERE day = ?", (str(day),))

    def clear(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM moods")
