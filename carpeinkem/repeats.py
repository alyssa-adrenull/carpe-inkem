"""How events repeat: every so many days, weeks, months or years, on certain days.

A saved event has a kind from REPEATS, a step (2 is every other one) and a pattern:
- weekly: the days of the week as "0,2,4", Monday being 0, or empty for the day it starts on. They're in the
  order of the week, so the first one also says where weeks begin when only some of them count.
- monthly and yearly: "nth" for the first to fourth Monday (or whichever day it starts on), "last" for the
  last one, or empty for the date.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta

from .languages import current, say
from .languages.dates import part

REPEATS = {"none": "Never", "daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "yearly": "Yearly"}
UNITS = {"daily": "day", "weekly": "week", "monthly": "month", "yearly": "year"}
DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
NTHS = ("first", "second", "third", "fourth")
MOST = 99  # the largest step


def weekdays(pattern: str) -> list[int]:
    return [int(d) for d in pattern.split(",")] if pattern else []


def in_order(days: set[int], week_start: int = 0) -> str:
    """The pattern for days of the week. A weekend stays together, even where weeks start on Sunday."""
    if days == {5, 6}:
        week_start = 0
    return ",".join(map(str, sorted(days, key=lambda d: (d - week_start) % 7)))


def is_last(day: date) -> bool:
    """Whether it's the last Monday, or whichever day it is, of its month."""
    return day.day + 7 > calendar.monthrange(day.year, day.month)[1]


def nth_day(year: int, month: int, weekday: int, nth: int) -> date:
    """The first Monday of a month is weekday 0 and nth 1. The last one is nth 0."""
    if nth:
        return date(year, month, 1 + (weekday - date(year, month, 1).weekday()) % 7 + 7 * (nth - 1))
    end = date(year, month, calendar.monthrange(year, month)[1])
    return end - timedelta((end.weekday() - weekday) % 7)


def occurrences(first: date, repeat: str, start: date, end: date, until: date | None = None, step: int = 1, pattern: str = ""):
    """Start dates of a repeating event in [start, end), in order. The 31st falls back to a shorter month's last day."""
    if repeat == "none":
        if start <= first < end:
            yield first
        return
    if until:
        end = min(end, until + timedelta(1))
    begin, offsets = first, [0]
    if repeat == "weekly" and pattern:
        days = weekdays(pattern)
        begin -= timedelta((first.weekday() - days[0]) % 7)
        offsets = [(d - days[0]) % 7 for d in days]
    length = step * {"daily": 1, "weekly": 7, "monthly": 1, "yearly": 12}[repeat]  # in days, or in months
    nth = 0 if pattern == "last" else (first.day - 1) // 7 + 1
    n = 0
    if first < start:  # skip ahead
        if repeat in ("daily", "weekly"):
            n = (start - begin).days // length
        else:
            n = max(0, ((start.year - first.year) * 12 + start.month - first.month) // length - 1)
    while True:
        if repeat in ("daily", "weekly"):
            block = begin + timedelta(n * length)
            found = [block + timedelta(o) for o in offsets]
        else:
            months = first.month - 1 + n * length
            year, month = first.year + months // 12, months % 12 + 1
            found = [nth_day(year, month, first.weekday(), nth) if pattern
                     else date(year, month, min(first.day, calendar.monthrange(year, month)[1]))]
        for day in found:
            if day >= end:
                return
            if day >= start and day >= first:
                yield day
        n += 1


def days_of(row: dict, start: date, end: date):
    """The days in [start, end) that a saved event starts on."""
    until = date.fromisoformat(row["until"]) if row["until"] else None
    return occurrences(date.fromisoformat(row["first_day"]), row["repeat"], start, end, until,
                       row.get("step") or 1, row.get("pattern") or "")


def read(repeat: str, step: str, pattern: str, first: date, week_start: int = 0) -> tuple[int, str, date]:
    """Checks what a form says. Returns the step, the pattern, and the first day, which moves ahead to one of the picked days."""
    if repeat not in REPEATS:
        raise ValueError("Pick how often it repeats.")
    if repeat == "none":
        return 1, "", first
    step = step.strip() or "1"
    if not (step.isascii() and step.isdecimal() and 1 <= int(step) <= MOST):
        raise ValueError(f"An event can repeat every 1 to {MOST} {UNITS[repeat]}s.")
    if repeat == "weekly" and pattern:
        days = set(pattern.split(","))
        if not days <= set("0123456"):
            raise ValueError("Pick the days of the week it repeats on.")
        days = {int(d) for d in days}
        first += timedelta(min((d - first.weekday()) % 7 for d in days))
        pattern = in_order(days, week_start) if len(days) > 1 else ""
    elif repeat in ("monthly", "yearly") and pattern:
        if pattern not in ("nth", "last"):
            raise ValueError("Pick the day of the month it repeats on.")
        if pattern == "last" and not is_last(first):
            raise ValueError(f"{first:%B} {first.day} isn't the last {DAY_NAMES[first.weekday()]} of the month. Check the start date.")
        if first.day > 28:  # not every month has a fifth one
            pattern = "last"
    else:
        pattern = ""
    return int(step), pattern, first


def gap(repeat: str, step: int, pattern: str) -> int:
    """The most days an event can last without running into its next one."""
    if repeat == "weekly" and pattern:
        days = weekdays(pattern)
        offsets = [(d - days[0]) % 7 for d in days] + [7 * step]
        return min(b - a for a, b in zip(offsets, offsets[1:]))
    return {"daily": 1, "weekly": 7, "monthly": 31, "yearly": 366}.get(repeat, 366) * step


def listed(words: list[str]) -> str:
    return f" {say('and')} ".join(filter(None, (", ".join(words[:-1]), words[-1])))


def words(row: dict) -> str:
    """How it repeats, such as "every other week on Monday and Thursday"."""
    repeat, step, pattern = row["repeat"], int(row.get("step") or 1), row.get("pattern") or ""
    if repeat == "none":
        return ""
    unit = UNITS[repeat]
    every = f"every {unit}" if step == 1 else f"every other {unit}" if step == 2 else f"every {step} {unit}s"
    if not pattern:
        return say(every)
    if repeat == "weekly":
        days = weekdays(pattern)
        if step == 1 and set(days) in ({0, 1, 2, 3, 4}, {5, 6}):
            return say("every weekend" if 5 in days else "every weekday")
        return say("{every} on {listed}", every=every, listed=listed([part(DAY_NAMES[d], current()) for d in days]))
    first = date.fromisoformat(row["first_day"])
    which = "last" if pattern == "last" else NTHS[(first.day - 1) // 7]
    if repeat == "yearly":
        return say("{every} on the {which} {%A} of {%B}", every=every, which=which, **{"%A": f"{first:%A}", "%B": f"{first:%B}"})
    return say("{every} on the {which} {%A}", every=every, which=which, **{"%A": f"{first:%A}"})


def rule(row: dict) -> str:
    """The same in the words calendar programs share (RFC 5545), without when it ends."""
    repeat, step, pattern = row["repeat"], int(row.get("step") or 1), row.get("pattern") or ""
    first = date.fromisoformat(row["first_day"])
    text = f"FREQ={repeat.upper()}" + (f";INTERVAL={step}" if step > 1 else "")
    code = lambda d: DAY_NAMES[d][:2].upper()
    if repeat == "weekly" and pattern:
        days = weekdays(pattern)
        text += f";BYDAY={','.join(map(code, days))}" + (f";WKST={code(days[0])}" if step > 1 else "")
    elif pattern:
        text += f";BYMONTH={first.month}" if repeat == "yearly" else ""
        text += f";BYDAY={-1 if pattern == 'last' else (first.day - 1) // 7 + 1}{code(first.weekday())}"
    elif repeat == "monthly" and first.day > 28:  # a month without a 31st uses its last day
        text += f";BYMONTHDAY={','.join(map(str, range(28, first.day + 1)))};BYSETPOS=-1"
    elif repeat == "yearly" and (first.month, first.day) == (2, 29):
        text += ";BYMONTH=2;BYMONTHDAY=28,29;BYSETPOS=-1"
    return text
