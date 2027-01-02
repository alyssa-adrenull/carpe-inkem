"""One person's year or month in review: what they did, counted from what's already on their calendar, habits, journal, small wins, shelf and photos. Nothing new is saved."""
from __future__ import annotations

import calendar
from collections import Counter
from datetime import date, timedelta

from . import shelf
from .languages import say
from .languages.dates import write
from .model import Event

SHADES = (1, 2, 3, 5)  # how many things a day needs for each shade


def longest_run(days: set[date]) -> int:
    """The most days in a row."""
    best = 0
    for day in days:
        if day - timedelta(1) not in days:
            length = 1
            while day + timedelta(length) in days:
                length += 1
            best = max(best, length)
    return best


def words(count: int, one: str) -> str:
    return say(f"{count:,} {one}{'' if count == 1 else 's'}")


def review(year: int, today: date, events: list[Event], big_days: list[Event], holidays: list[Event],
           habits: list[tuple[str, set[date]]], lines: list[dict] = (), wins: list[date] = (), finished: list[dict] = (), photos: list[dict] = (), month: int | None = None) -> dict:
    """The year up to today, or one month of it. `wins` has the day of each small win, and `finished` is what's on the shelf for the year, and `photos` that year's. An event counts in the year or month it starts, and once if it's on two calendars."""
    first, end = date(year, month or 1, 1), date(year, month or 12, calendar.monthrange(year, month or 12)[1])
    last = min(today, end)
    seen, mine = {(e.title, e.start) for e in holidays}, []  # a linked calendar can have the holidays too
    for e in events:
        if (e.title, e.start) not in seen and not e.quiet:
            seen.add((e.title, e.start))
            mine.append(e)
    started = [e for e in mine if first <= e.first_day <= last]
    on, big = Counter(), Counter(e.first_day for e in big_days if first <= e.first_day <= last)
    for e in mine:
        begins, ends = max(e.first_day, first), min(e.last_day, last)
        on.update(begins + timedelta(i) for i in range((ends - begins).days + 1))
    kept = [(name, {d for d in days if first <= d <= last}) for name, days in habits]
    ticks = Counter(d for _, days in kept for d in days)
    lines = [l for l in lines if first <= l["day"] <= last]
    wrote = Counter(l["day"] for l in lines)
    won = Counter(d for d in wins if first <= d <= last)
    finished, photos = ([x for x in some if first <= x["day"] <= last] for some in (finished, photos))
    done = {}  # what was finished each day
    for t in finished:
        done.setdefault(t["day"], []).append(t)
    pictured = {p["day"] for p in photos}
    months, by_month = [], Counter(e.first_day.month for e in started)
    for m in [month] if month else range(1, 13):
        days = []
        for n in range(1, calendar.monthrange(year, m)[1] + 1):
            day = date(year, m, n)
            parts = [words(c[day], what) for c, what in ((on, "event"), (ticks, "habit"), (big, "big day"), (wrote, "line"), (won, "small win")) if c[day]]
            parts += [say(f"finished {shelf.counted(done[day])}")] if day in done else []
            parts += [say("a photo")] if day in pictured else []
            total = on[day] + ticks[day] + big[day] + wrote[day] + won[day] + len(done.get(day, ())) + (day in pictured)
            days.append({"shade": sum(total >= s for s in SHADES), "ahead": day > today,
                         "says": f"{write(day, '%B %-d')}: {', '.join(parts) or say('nothing')}"})
        months.append({"name": write(date(year, m, 1), "%B"), "days": days, "events": by_month[m]})
    weekdays, titles = Counter(e.first_day.weekday() for e in started), Counter(e.title for e in started)

    def top(counts: Counter, least: int):
        """The first with the most, if that's enough to be worth a mention."""
        found = max(counts, key=lambda k: (counts[k], -k if isinstance(k, int) else 0), default=None)
        return (found, counts[found]) if found is not None and counts[found] >= least else None

    return {
        "year": year, "over": last == end, "months": months, "events": len(started),
        "seized": len(on.keys() | ticks.keys() | big.keys() | wrote.keys() | won.keys() | done.keys() | pictured),
        "month": top(by_month, 2), "weekday": top(weekdays, 3), "often": top(titles, 3),
        "day": max(((d, n) for d, n in on.items() if n > 1), key=lambda x: (x[1], -x[0].toordinal()), default=None),
        "habits": sorted(({"name": name, "days": len(days), "run": longest_run(days)} for name, days in kept if days),
                         key=lambda h: (-h["run"], -h["days"])),
        "photos": photos, "finished": finished, "finished_says": shelf.counted(finished), "loved": [t for t in finished if t["stars"] == shelf.MOST_STARS],
        "wins": won.total(), "win_days": len(won),
        "lines": len(lines), "lines_run": longest_run(set(wrote)), "starred": [l for l in lines if l["star"]],
        "big_days": sorted((e for e in big_days if first <= e.first_day <= last), key=lambda e: e.start),
    }
