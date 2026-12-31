"""Period tracking, for someone who turned it on.

Kept apart on purpose: these days are never events, so nothing that draws, shares, prints, counts or announces events
can reach them. Only the Period tracking page reads this table. Keep it that way, because the privacy page promises it.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from statistics import median_low

from .vault import sqlite3  # the kind that encrypts

TABLES = """
    CREATE TABLE IF NOT EXISTS periods (first TEXT PRIMARY KEY, last TEXT NOT NULL DEFAULT '');  -- days. No last one yet is empty.
"""
LONGEST = 30  # days in one period, to catch a wrong month
STILL = 10  # days without an end before the page stops assuming it's still going
RECENT = 6  # how many cycles the next one is guessed from
MOST = 1000


class Periods:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[tuple[date, date | None]]:
        """First and last day of each, oldest first."""
        with self.db() as db:
            rows = db.execute("SELECT first, last FROM periods ORDER BY first").fetchall()
        return [(date.fromisoformat(r["first"]), date.fromisoformat(r["last"]) if r["last"] else None) for r in rows]

    def save(self, first: date, last: date | None, today: date, instead_of: date | None = None) -> None:
        """Add one, or change the one that began on `instead_of`. Raises ValueError if it can't be right."""
        if first > today or last and last > today:
            raise ValueError("Use days up to today. The ones ahead are worked out for you.")
        if first.year < 1970:
            raise ValueError("Check the year.")
        if last and last < first:
            raise ValueError("The last day is before the first one.")
        if last and (last - first).days >= LONGEST:
            raise ValueError(f"That's more than {LONGEST} days. Check the months.")
        others = [p for p in self.all() if p[0] != instead_of]
        if len(others) >= MOST:
            raise ValueError("That's the most this page can hold. Remove an old one first.")
        for a, b in others:
            if b is None and first > a:
                raise ValueError("The one before has no last day yet. Add that first.")
            if a <= (last or first) and first <= (b or a):
                raise ValueError("Those days overlap with one that's already here. Change that one instead.")
            if not last and a > first:
                raise ValueError("There's a later one already, so this one needs a last day.")
        with self.db() as db:
            if instead_of:
                db.execute("DELETE FROM periods WHERE first = ?", (instead_of.isoformat(),))
            try:
                db.execute("INSERT INTO periods VALUES (?, ?)", (first.isoformat(), last.isoformat() if last else ""))
            except sqlite3.IntegrityError:  # the button was pressed twice
                raise ValueError("That one is already here.") from None

    def remove(self, first: str) -> None:
        with self.db() as db:
            db.execute("DELETE FROM periods WHERE first = ?", (first,))

    def clear(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM periods")


def outlook(saved: list[tuple[date, date | None]], today: date) -> dict:
    """What the page says about now and what's next. A guess from this person's own days, and nothing else.

    `day` is which day of a period it is, or 0. `expected` is the first and last day of the next one, or None with fewer
    than two to go by, or when it's so late that one probably wasn't added. `open` is one without a last day."""
    found = {"day": 0, "open": None, "expected": None, "cycle": 0, "low": 0, "high": 0, "cycles": []}
    if not saved:
        return found
    starts = [first for first, _ in saved]
    found["cycles"] = gaps = [(b - a).days for a, b in zip(starts, starts[1:])]
    first, last = saved[-1]
    if last is None:
        found["open"] = first
    if today <= (last or first + timedelta(STILL - 1)):
        found["day"] = (today - first).days + 1
    if recent := gaps[-RECENT:]:
        cycle = median_low(recent)  # one that wasn't added makes a gap twice as long, which would throw off an average
        lengths = [(b - a).days + 1 for a, b in saved if b][-RECENT:]
        found |= {"cycle": cycle, "low": min(recent), "high": max(recent)}
        start = first + timedelta(cycle)
        if (today - start).days <= cycle:
            found["expected"] = start, start + timedelta((median_low(lengths) if lengths else 5) - 1)
    return found


def months(saved: list[tuple[date, date | None]], expected: tuple[date, date] | None, today: date, first_weekday: int) -> list[dict]:
    """Last month, this one and the next, with each day's kind: "on", "maybe" or empty."""
    on = set()
    for a, b in saved:
        end = b or min(today, a + timedelta(STILL - 1))
        on |= {a + timedelta(i) for i in range((end - a).days + 1)}
    maybe = {expected[0] + timedelta(i) for i in range((expected[1] - expected[0]).days + 1)} if expected else set()
    middle, found = today.replace(day=1), []
    for start in ((middle - timedelta(1)).replace(day=1), middle, (middle + timedelta(32)).replace(day=1)):
        weeks = calendar.Calendar(first_weekday).monthdatescalendar(start.year, start.month)
        found.append({"start": start, "weeks": [[d.month == start.month and {
            "date": d, "kind": "on" if d in on else "maybe" if d in maybe and d >= today else ""} for d in week] for week in weeks]})
    return found
