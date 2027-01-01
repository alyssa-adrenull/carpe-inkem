"""Travel times, and the alert when it's time to leave.

A travel time belongs to one person, also on a shared calendar, so nobody else sees it or gets its alert. It's saved
beside the event: in the shared calendar for an event there, and otherwise in the person's own file. What it's saved
under is the event's `trip`: the number of one of our own, `g<calendar>:<id>` for Google's, where all repeats have the
same, and `l<link>:<name and place>` for linked calendars, which don't keep a number for each event.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .languages import say
from .languages.dates import write
from .model import Event
from .morning import short
from .templates import clock_words

TABLES = """
    CREATE TABLE IF NOT EXISTS trips (
        event TEXT NOT NULL, account INTEGER NOT NULL, minutes INTEGER NOT NULL, PRIMARY KEY (event, account));
"""
LONGEST, MOST = 1440, 2000  # minutes of travel, and travel times in one file
# After a Google calendar is gone, so are the travel times for it.
TIDY_GOOGLE = """DELETE FROM trips WHERE event LIKE 'g%'
    AND CAST(substr(event, 2, instr(event, ':') - 2) AS INTEGER) NOT IN (SELECT id FROM google_calendars)"""


def in_google(calendar_id: int, event_id: str, series: bool = False) -> str:
    """Each repeat's id is the first one's, with its day after it."""
    return f"g{calendar_id}:{event_id.rsplit('_', 1)[0] if series else event_id}"


def in_link(link_id: int, title: str, location: str) -> str:
    name = hashlib.sha256(f"{title}\0{location}".encode()).hexdigest()[:32]
    return f"l{link_id}:{name}"


def read(form) -> int | None:
    """The minutes in a form, 0 for none, or None if the form doesn't ask."""
    if "travel" not in form:
        return None
    text = form["travel"].strip() or "0"
    if not (text.isascii() and text.isdecimal() and len(text) < 6 and int(text) <= LONGEST):
        raise ValueError(f"Give the travel time in minutes, up to {LONGEST} (a day).")
    return int(text)


def due(accounts, account_id: int, store, shared: list[dict], tz: ZoneInfo, after: float, now: float) -> list[tuple[float, list[tuple[Event, int]]]]:
    """What to leave for in (after, now], as (when, [(event, minutes)]), in order. Nothing for what has already begun."""
    times = accounts.trips(account_id, store, shared)
    if not times:
        return []
    first, last = (datetime.fromtimestamp(t, tz).date() for t in (after, now + LONGEST * 60))
    found = {}
    for e, row in accounts.events(store, shared, first, last + timedelta(1), tz):
        minutes = times.get(((row or {}).get("cal", 0), e.trip))
        if not minutes or e.all_day:
            continue
        begins = e.start.replace(tzinfo=tz).timestamp()
        # A moment early, so it's never at the same time as a reminder or the morning summary, and each is tried again by itself.
        when = begins - minutes * 60 - .002
        if after < when <= now < begins:
            found.setdefault(when, {})[e.title, e.start] = e, minutes  # the same one on two calendars counts once
    return [(when, list(some.values())) for when, some in sorted(found.items())]


def message(when: float, leaving: list[tuple[Event, int]], settings: dict, tz: ZoneInfo) -> dict:
    """What the phone shows. As with reminders, it only says what it's for if the person chose that."""
    today: date = datetime.fromtimestamp(when, tz).date()

    def at(e: Event) -> str:
        day = "" if e.first_day == today else write(e.start, "%a, %b %-d, ")
        return day + clock_words(e.start, int(settings["clock"]))

    leaving = sorted(leaving, key=lambda x: (x[0].start, x[0].title))
    title, says = say("Time to leave"), settings["alert_text"] == "full"
    if says and len(leaving) == 1 and not leaving[0][0].private:
        (e, minutes), = leaving
        title = say(f"Time to leave for {short(e.title)}")
        body = f"{at(e)} · " + say("1 minute away" if minutes == 1 else f"{minutes} minutes away") + (f" · {short(e.location, 100)}" if e.location else "")
    elif says and len(leaving) > 1:
        body = "\n".join(f"{at(e)}: {say('Private event') if e.private else short(e.title)}" for e, _ in leaving[:5])
    else:
        times = " · ".join(dict.fromkeys(at(e) for e, _ in leaving[:5]))
        body = say(f"To be there at {times}")
    return {"title": title, "body": body, "tag": f"leave-{int(when)}", "url": "/"}
