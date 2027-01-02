"""Wellbeing check-ins, for someone who turned them on: a few questions answered from 1 to 5, every day or once a week.

They're for the person alone. Only the check-in page, and the paper version they can print, may show the answers: the privacy page promises that. All the Calendar
page gets to know is whether there's one to do. Mood isn't asked here, because it has a page of its own.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from .languages import say
from .model import week_start

TABLES = """
    CREATE TABLE IF NOT EXISTS checkins (  -- a weekly one is saved on the day it was done. pace is a key of PACES
        day TEXT NOT NULL, pace TEXT NOT NULL, ask TEXT NOT NULL, answer INTEGER NOT NULL,
        PRIMARY KEY (day, pace, ask));
"""
PACES = {"day": "Every day", "week": "Once a week"}
# Each question: its name, what it asks for a day and for a week, and what 1 and 5 mean. More is always better, so they read alike.
ASKS = {
    "sleep": ("Sleep", "How did you sleep last night?", "How did you sleep?", "Badly", "Really well"),
    "energy": ("Energy", "How much energy did you have?", "How much energy did you have?", "Running on empty", "Plenty"),
    "calm": ("Calm", "How calm did you feel?", "How calm did you feel?", "Very stressed", "Very calm"),
    "body": ("Body", "How did your body feel?", "How did your body feel?", "Rough", "Great"),
    "moving": ("Moving", "Did you move as much as you'd like?", "Did you move as much as you'd like?", "Not at all", "Yes, plenty"),
    "people": ("People", "How connected did you feel to others?", "How connected did you feel to others?", "Alone", "Very connected"),
    "time": ("Time for you", "Did you get time for yourself?", "Did you get time for yourself?", "None", "Plenty"),
}
USUAL = ("sleep", "energy", "calm")  # ticked to start with
DAYS_BACK = 6  # how far back a missed day can still be filled in
WEEKS = 12  # how many the look back shows
SAME = 0.25  # a smaller change than this between two weeks isn't worth a mention


def read_picks(pace: str, asks: list[str]) -> tuple[str, list[str]]:
    """What someone chose on the page. Raises ValueError with what's wrong."""
    if pace not in PACES:
        raise ValueError("Pick every day or once a week.")
    picked = [a for a in ASKS if a in asks]
    if not picked:
        raise ValueError("Pick at least one question.")
    return pace, picked


class Checkins:
    def __init__(self, db):
        self.db = db

    def day_for(self, pace: str, day: date, first_weekday: int) -> date:
        """The day a check-in is saved on: for a weekly one, the day that week's was done, if it was."""
        if pace == "week":
            start = week_start(day, first_weekday)
            with self.db() as db:
                done = db.execute("SELECT MAX(day) FROM checkins WHERE pace = 'week' AND day BETWEEN ? AND ?",
                                  (start.isoformat(), (start + timedelta(6)).isoformat())).fetchone()[0]
            return date.fromisoformat(done) if done else day
        return day

    def answers(self, pace: str, day: date) -> dict[str, int]:
        with self.db() as db:
            return dict(db.execute("SELECT ask, answer FROM checkins WHERE pace = ? AND day = ?", (pace, day.isoformat())).fetchall())

    def done(self, pace: str, start: date, end: date) -> set[date]:
        """The days from start to end with a check-in."""
        with self.db() as db:
            return {date.fromisoformat(r[0]) for r in db.execute("SELECT DISTINCT day FROM checkins WHERE pace = ? AND day BETWEEN ? AND ?",
                                                                 (pace, start.isoformat(), end.isoformat()))}

    def due(self, pace: str, day: date, first_weekday: int) -> bool:
        return pace in PACES and not self.answers(pace, self.day_for(pace, day, first_weekday))

    def save(self, pace: str, day: date, given: dict[str, str]) -> None:
        """Put these answers in place of the ones to the same questions. Raises ValueError if there's nothing to save."""
        answers = {a: int(given[a]) for a in ASKS if given.get(a) in ("1", "2", "3", "4", "5")}
        if not answers:
            raise ValueError("Pick an answer first. You can skip the others.")
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO checkins VALUES (?, ?, ?, ?)", [(day.isoformat(), pace, a, n) for a, n in answers.items()])

    def remove(self, pace: str, day: date) -> None:
        with self.db() as db:
            db.execute("DELETE FROM checkins WHERE pace = ? AND day = ?", (pace, day.isoformat()))

    def clear(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM checkins")

    def look_back(self, today: date, first_weekday: int) -> dict:
        """The last WEEKS weeks: for each question with an answer, every week's average, and how the latest compares."""
        now = week_start(today, first_weekday)
        starts = [now - timedelta(7 * n) for n in reversed(range(WEEKS))]
        found = defaultdict(list)
        with self.db() as db:
            for day, ask, answer in db.execute("SELECT day, ask, answer FROM checkins WHERE day BETWEEN ? AND ?", (starts[0].isoformat(), today.isoformat())):
                found[ask, week_start(date.fromisoformat(day), first_weekday)].append(answer)
        average = {k: sum(v) / len(v) for k, v in found.items()}
        rows = []
        for ask, (name, *_) in ASKS.items():
            weeks = [average.get((ask, s)) for s in starts]
            if any(w is not None for w in weeks):
                rows.append({"name": name, "weeks": weeks, "says": compare(weeks[-1], weeks[-2])})
        return {"starts": starts, "rows": rows}


def compare(now: float | None, before: float | None) -> str:
    if now is None:
        return say("Nothing yet this week")
    if before is None:
        return say("This week")
    change = now - before
    return say("About the same as last week" if abs(change) < SAME else f"{'Up' if change > 0 else 'Down'} from {before:.1f} last week")
