"""Gift ideas: jotted down for a big day at any time of the year, and brought back two weeks before it.

The person a gift is for may see the writer's screens, phone or shared calendars. So the ideas are only ever shown on the
Gift ideas page and, folded, when the writer searches (search.py). What points there from the calendar or an alert doesn't say that it's about a gift.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .languages import say

AHEAD = timedelta(14)  # how long before a big day its ideas come back
AT = time(9)  # when the alert goes out
MAX_IDEAS, LONGEST = 1000, 300

TABLES = """
    CREATE TABLE IF NOT EXISTS gifts (
        id INTEGER PRIMARY KEY, big_day INTEGER NOT NULL, idea TEXT NOT NULL,
        got TEXT NOT NULL DEFAULT '');  -- the big day it was bought for, as a date, or empty while it's an idea
"""


class Gifts:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM gifts ORDER BY id")]

    def add(self, big_day: int, idea: str) -> None:
        idea = " ".join(idea.split())[:LONGEST]
        if not idea:
            raise ValueError("Write down the idea first.")
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM gifts").fetchone()[0] >= MAX_IDEAS:
                raise ValueError(f"That's the most gift ideas you can save ({MAX_IDEAS}).")
            # Nothing is added if the big day was removed a moment ago.
            db.execute("INSERT INTO gifts (big_day, idea) SELECT id, ? FROM big_days WHERE id = ?", (idea, big_day))

    def mark(self, gift_id: int, got: date | None) -> None:
        with self.db() as db:
            db.execute("UPDATE gifts SET got = ? WHERE id = ?", (got.isoformat() if got else "", gift_id))

    def remove(self, gift_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM gifts WHERE id = ?", (gift_id,))


def _sorted(rows: list[dict], today: date) -> dict:
    """Ideas still open, ones bought for a day that's still to come, and ones given before, latest first."""
    return {
        "ideas": [r for r in rows if not r["got"]],
        "got": [r for r in rows if r["got"] >= today.isoformat()],
        "given": sorted((r for r in rows if r["got"] and r["got"] < today.isoformat()), key=lambda r: r["got"], reverse=True),
    }


def by_day(store, today: date) -> list[dict]:
    """Every big day with its ideas and when it's next, soonest first. Ones that are over come last."""
    rows, found = {}, []
    for r in store.gifts.all():
        rows.setdefault(r["big_day"], []).append(r)
    for b in store.big_days():
        following = next((day for day, _ in store.big_day_dates(b, today, today + timedelta(366 * 25 if b["year"] else 367))), None)
        found.append({"id": b["id"], "title": b["title"], "next": following, "days": following and (following - today).days}
                     | _sorted(rows.get(b["id"], []), today))
    return sorted(found, key=lambda d: (d["next"] or date.max, d["title"]))


def waiting(store, today: date) -> list[dict]:
    """Big days that are close and have ideas, with nothing bought yet."""
    return [d for d in by_day(store, today) if d["next"] and d["next"] - today <= AHEAD and d["ideas"] and not d["got"]]


def due(store, tz: ZoneInfo, after: float, now: float) -> list[tuple[float, list[dict]]]:
    """When alerts in (after, now] were due, and the big days each is about."""
    found, day = [], datetime.fromtimestamp(after, tz).date()
    while day <= datetime.fromtimestamp(now, tz).date():
        # A moment early, so it's never at the same time as a reminder, the morning summary or a time to leave, and each is tried again by itself.
        when = datetime.combine(day, AT, tz).timestamp() - .003
        if after < when <= now and (days := [d for d in waiting(store, day) if d["next"] == day + AHEAD]):
            found.append((when, days))
        day += timedelta(1)
    return found


def message(days: list[dict], says: str) -> dict:
    """What the phone shows. Never an idea, or that there are any, since the person it's for may see the phone."""
    one = len(days) == 1
    title, body = say("A big day is two weeks away" if one else f"{len(days)} big days are two weeks away"), say("Tap to see what you saved.")
    if says == "full":
        if one:
            title = say(f"{days[0]['title']} is in two weeks")
        else:
            body = "\n".join(d["title"][:60] for d in days[:5]) + ("\n" + say(f"and {len(days) - 5} more") if len(days) > 5 else "")
    return {"title": title, "body": body, "tag": "big-day", "url": f"/gifts?day={days[0]['id']}" if one else "/gifts"}
