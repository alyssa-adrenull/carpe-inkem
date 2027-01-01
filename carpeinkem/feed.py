"""Reading calendar feeds that other people wrote.

Run as its own process (`python -m carpeinkem.feed START END < calendar.ics`) with
limits on time and memory, so one broken or hostile calendar can't stall the site.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from itertools import islice
from pathlib import Path
from zoneinfo import ZoneInfo

from .model import Event

MAX_EVENTS = 20_000
SECONDS = 15


def expand(data: bytes, start: date, end: date) -> list[list]:
    """Every occurrence between two dates, as [title, start, end, location], and True at the end if it's marked private.

    Times are text: a date for all-day events, ending in +00:00 when the feed
    gave a time zone, and plain when it didn't.
    """
    import icalendar
    import recurring_ical_events

    def text(value) -> str:
        if isinstance(value, datetime) and value.tzinfo:
            value = value.astimezone(timezone.utc)
        return value.isoformat()

    calendar = icalendar.Calendar.from_ical(data)
    rows = []
    for item in islice(recurring_ical_events.of(calendar).between(start, end), MAX_EVENTS):
        if str(item.get("STATUS", "")).upper() == "CANCELLED":
            continue
        s = item["DTSTART"].dt
        e = item["DTEND"].dt if "DTEND" in item else s
        rows.append([
            str(item.get("SUMMARY", "")).strip()[:300] or "(no title)", text(s), text(e),
            str(item.get("LOCATION", "")).strip()[:300],
        ] + [True] * (str(item.get("CLASS", "")).upper() in ("PRIVATE", "CONFIDENTIAL")))
    return rows


def expand_safely(data: bytes, start: date, end: date) -> list[list]:
    """`expand`, in a separate process that is stopped if it takes too much."""
    result = subprocess.run(
        [sys.executable, "-m", "carpeinkem.feed", start.isoformat(), end.isoformat()],
        input=data, capture_output=True, timeout=SECONDS + 5, cwd=Path(__file__).parents[1],
        env={"PYTHONDONTWRITEBYTECODE": "1"},  # keeps the site's settings out of it
    )
    if result.returncode:
        raise ValueError("not a calendar")
    return json.loads(result.stdout)


def to_events(rows: list[list], start: date, end: date, tz: ZoneInfo, index: int, trip=lambda title, location: "") -> list[Event]:
    """Rows from `expand` as events in local time, between start and end. `trip` says what a travel time for one is saved under."""
    # Most are far from a month that's shown. Times in the rows can be a day off from ours, so this leaves some slack.
    first_near, last_near = (start - timedelta(2)).isoformat(), (end + timedelta(2)).isoformat()

    def local(text: str) -> datetime:
        if len(text) == 10:
            return datetime.combine(date.fromisoformat(text), time())
        value = datetime.fromisoformat(text)
        return value.astimezone(tz).replace(tzinfo=None) if value.tzinfo else value

    events = []
    for title, s, e, location, *private in rows:
        if s[:10] > last_near or max(s, e)[:10] < first_near:
            continue
        first, last = local(s), local(e)
        all_day = len(s) == 10
        if all_day and last <= first:
            last = first + timedelta(days=1)
        event = Event(title, first, last, all_day, location, index, private=bool(private), trip=trip(title, location))
        if event.first_day < end and event.last_day >= start:
            events.append(event)
    return events


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (SECONDS, SECONDS))
    resource.setrlimit(resource.RLIMIT_AS, (400 * 2**20, 400 * 2**20))
    first, last = map(date.fromisoformat, sys.argv[1:3])
    json.dump(expand(sys.stdin.buffer.read(), first, last), sys.stdout)
