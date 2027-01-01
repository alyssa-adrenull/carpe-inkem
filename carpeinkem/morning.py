"""The morning summary: one alert a day with what's planned, the weather, dinner and a pun.

It goes to every phone and browser where someone has alerts on, at the time they picked, and is off until they do.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import puns
from .holidays import CALENDAR as HOLIDAYS
from .languages import say
from .languages.dates import heading
from .lists import Together
from .model import sort_events
from .templates import clock_words

SAYS = ("off", "private", "full")
MOST, LONGEST = 5, 60  # plans, and characters of each, so it fits in an alert


def due(settings: dict, tz: ZoneInfo, after: float, now: float) -> float | None:
    """When the summary in (after, now] was due, if there is one. The last one, if there are more."""
    if settings["morning"] == "off":
        return None
    day, at = datetime.fromtimestamp(now, tz).date(), time.fromisoformat(settings["morning_at"])
    for day in (day, day - timedelta(1)):
        # A moment early, so it's never at the same time as a reminder, and each is tried again by itself.
        when = datetime.combine(day, at, tz).timestamp() - .001
        if after < when <= now:
            return when
    return None


def short(text: str, most: int = LONGEST) -> str:
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def message(accounts, account_id: int, now: datetime, says: str) -> dict:
    """What the phone shows. `now` has the person's time zone. `private` counts the plans, and `full` names them."""
    store, day = accounts.store({"id": account_id}), now.date()
    s, shared = store.settings(), accounts.shared.of(account_id)
    found = {}  # the same one on two calendars counts once
    for e, row in accounts.events(store, shared, day, day + timedelta(1), now.tzinfo):
        if e.on(day) and not e.quiet and not (row and row.get("done")):  # daily medication has its own alerts, and paid bills are done
            found.setdefault((e.title, e.start, e.end), (e, row or {}))
    rows = {e: row for e, row in found.values()}
    holidays = [e.title for e in rows if e.calendar == HOLIDAYS]
    plans = sort_events(e for e in rows if e.calendar != HOLIDAYS and e.title not in holidays)

    def name(e) -> str:
        if e.private:
            return say("Private event")
        # Reminders can be about someone's health, and bills about their money, so they stay hidden here unless their own alerts may say it.
        return say("Reminder") if (rows[e].get("reminder") or rows[e].get("bill")) and s["alert_text"] != "full" else short(e.title)

    def begins(e) -> str:
        return clock_words(e.start, int(s["clock"]))

    lines = list(dict.fromkeys(holidays))
    timed = [e for e in plans if not e.all_day and e.first_day == day]
    if not plans:
        lines.append(say("Nothing planned today"))
    elif says != "full":
        count = "1 thing" if len(plans) == 1 else f"{len(plans)} things"
        lines.append(say(f"{count} today{f', at {begins(timed[0])}' if len(plans) == 1 else f', the first at {begins(timed[0])}'}" if timed else f"{count} today"))
    else:
        lines += [f"{begins(e)}: {name(e)}" if e in timed else name(e) for e in plans[:MOST]]
        if len(plans) > MOST:
            lines.append(say(f"and {len(plans) - MOST} more"))
    if w := store.weather(now).get(day):
        wet = ", " + say(f"{w.chance}% chance of snow" if w.kind == "snow" else f"{w.chance}% chance of rain") if w.chance >= 20 else ""
        lines.append(f"{say(w.words)}, {w.high}° / {w.low}°{wet}")
    if dinner := Together(store.lists, shared, lambda c: accounts.shared.store(c).lists).dinners().get(day):
        lines.append(say(f"Dinner: {short(dinner, 100)}"))
    lines.append(puns.for_day(day))
    return {"title": heading(day, "%A, %B %-d"), "body": "\n".join(lines), "tag": "morning", "url": "/"}
