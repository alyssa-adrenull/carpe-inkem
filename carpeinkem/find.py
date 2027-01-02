"""Find a time: when everyone picked on a shared calendar is free, without saying what anyone is doing.

It only uses the times of people who already let the others see when they're busy, as chosen in the family view, and
leaves everyone else out and says so. The person asking can always count their own, since nobody else sees the answer.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import g, render_template, request, url_for

from .family import busy_times
from .languages import say
from .languages.dates import write
from .shared import moved

UTC = ZoneInfo("UTC")
LENGTHS = {15: "15 minutes", 30: "30 minutes", 60: "1 hour", 90: "1½ hours", 120: "2 hours", 180: "3 hours", 240: "4 hours", 480: "8 hours"}
SPANS = {7: "7 days", 14: "14 days", 30: "30 days"}
DAYS = {"any": ("Any day", range(7)), "week": ("Monday to Friday", range(5)), "weekend": ("Weekends", range(5, 7))}
FROM, UNTIL = time(9), time(21)

Span = tuple[datetime, datetime]  # in UTC without saying so, the way events have their times


def awake(zone: ZoneInfo, first: date, days: int, weekdays, start: time, end: time) -> list[Span]:
    """The hours to look at on someone's own clock. An end that isn't after the start is on the next day."""
    found = []
    for day in (first + timedelta(i) for i in range(days)):
        if day.weekday() in weekdays:
            ends = datetime.combine(day + timedelta(end <= start), end, zone)
            s, e = (t.astimezone(timezone.utc).replace(tzinfo=None) for t in (datetime.combine(day, start, zone), ends))
            if found and s <= found[-1][1]:
                found[-1] = (found[-1][0], e)
            else:
                found.append((s, e))
    return found


def both(some: list[Span], others: list[Span]) -> list[Span]:
    """Where two lists of times overlap."""
    found = [(max(a, c), min(b, d)) for a, b in some for c, d in others]
    return sorted((s, e) for s, e in found if s < e)


def without(free: list[Span], busy: list[Span]) -> list[Span]:
    """What's left of the free times. The busy ones are in order and don't overlap."""
    for start, end in busy:
        free = [part for s, e in free for part in ((s, min(e, start)), (max(s, end), e)) if part[0] < part[1]]
    return free


def quarter(now: datetime) -> datetime:
    """The next quarter of an hour, so a free time doesn't start at 2:07."""
    return now + (datetime.min - now) % timedelta(minutes=15)


class Finder:
    def __init__(self, accounts):
        self.shared, self.family = accounts.shared, accounts.family

    def people(self, calendar: dict, asking: int) -> list[dict]:
        """Everyone in the calendar, with why they can't be included, or an empty `why`."""
        columns = {p["key"]: p for p in self.family.people(calendar)}
        found = []
        for p in self.shared.people(calendar):
            key = f"a{p['id']}"
            shows = columns.pop(key, {}).get("shows", "")
            why = say("hasn't joined yet") if not p["joined"] else "" if shows in ("busy", "all") or p["id"] == asking else say("hasn't turned on “when I'm busy”")
            found.append({"key": key, "account": p["id"], "name": p["name"][:1].upper() + p["name"][1:], "why": why,
                          "agreed": shows in ("busy", "all"), "me": p["id"] == asking})
        return found + [{"key": k, "account": None, "name": p["name"], "why": "", "agreed": True, "me": False} for k, p in columns.items()]

    def busy(self, calendar: dict, people: list[dict], first: date, end: date) -> list[Span]:
        """When any of them is, as one list, so it doesn't matter who or why."""
        keys, here = {p["key"] for p in people}, {p["key"] for p in self.family.people(calendar)}
        events = []
        for event, row in self.shared.events(calendar, first, end, UTC):
            marked = here & set(json.loads(row["who"] or "[]"))
            if not marked or marked & keys:
                events.append(event)
        for p in people:
            if p["account"]:
                theirs = self.family.clock(p["account"])
                events += [moved(e, theirs, UTC) for e in self.family.own(p["account"], first, end, theirs, 0)]
        return [(e.start, e.end) for e in busy_times(events, 0)]

    def free(self, calendar: dict, people: list[dict], reader: ZoneInfo, now: datetime, first: date, days: int,
             weekdays, start: time, end: time, length: timedelta) -> list[Span]:
        """When all of them are free for at least that long, between those hours on everyone's own clock. `now` is in UTC too."""
        found = [(quarter(now), datetime.max)]
        for clock in {self.family.clock(p["account"]) for p in people if p["account"]} or {reader}:
            found = both(found, awake(clock, first, days, weekdays, start, end))
        found = without(found, self.busy(calendar, people, first - timedelta(2), first + timedelta(days + 3)))
        return [(s, e) for s, e in found if e - s >= length]


def register(app, accounts, in_shared, today, zone, show_time):
    finder = Finder(accounts)

    def asked(name: str, choices: dict, usual):
        """What was picked from a dropdown, or the usual one."""
        return next((k for k in choices if str(k) == request.args.get(name)), usual)

    def asked_time(name: str, usual: time) -> time:
        try:
            return time.fromisoformat(request.args.get(name, "")).replace(second=0, microsecond=0, tzinfo=None)
        except ValueError:
            return usual

    @app.get("/find/<int:calendar_id>")
    def find_page(calendar_id):
        calendar, reader, time_words = in_shared(calendar_id), zone(), show_time()
        people = finder.people(calendar, g.user["id"])
        able = [p for p in people if not p["why"]]
        picked = [p for p in able if p["key"] in request.args.getlist("who")] if "length" in request.args else able
        length, days, on = asked("length", LENGTHS, 60), asked("days", SPANS, 14), asked("on", DAYS, "any")
        start, end = asked_time("from", FROM), asked_time("until", UNTIL)
        try:
            first = date.fromisoformat(request.args.get("day", ""))
            if not timedelta() <= first - today() <= timedelta(400):
                raise ValueError
        except ValueError:
            first = today()

        found = finder.free(calendar, picked, reader, datetime.now(timezone.utc).replace(tzinfo=None), first, days,
                            DAYS[on][1], start, end, timedelta(minutes=length)) if picked else []
        clocks = [(p["name"], finder.family.clock(p["account"])) for p in picked if p["account"] and not p["me"]]

        def words(s: datetime, e: datetime, day: date) -> str:
            """From when to when, with the day wherever it isn't clear from the heading or the start."""
            def named(t):
                return f"{write(t, '%A')} {time_words(t)}" if abs(t.date() - day) < timedelta(7) else f"{write(t, '%B %-d')}, {time_words(t)}"
            same = (e - timedelta(microseconds=1)).date() == s.date()  # midnight ends the day before
            return f"{time_words(s) if s.date() == day else named(s)} {say('to')} {time_words(e) if same else named(e)}"

        # Marked for the ones picked, unless that's everyone who could be.
        whose = [p["key"] for p in picked] if len(picked) < len(able) else []
        by_day = {}
        for s, e in found:
            on_clock = lambda z: [t.replace(tzinfo=UTC).astimezone(z).replace(tzinfo=None) for t in (s, e)]
            mine = on_clock(reader)
            day = mine[0].date()
            others = {}
            for name, clock in clocks:
                if (theirs := on_clock(clock)) != mine:
                    others.setdefault(words(*theirs, day), []).append(name)
            # An event on the calendar is written on the calendar's own clock.
            at, _ = on_clock(ZoneInfo(calendar["timezone"]))
            to = at + timedelta(minutes=length)
            add = url_for("index", month=f"{at:%Y-%m}", add=at.date(), last=to.date(), at=f"{at:%H:%M}", to=f"{to:%H:%M}", cal=calendar["id"], who=whose)
            by_day.setdefault(day, []).append({"when": words(*mine, day), "others": others, "add": add})
        return render_template(
            "find.html", page="calendar", calendar=calendar, people=people, picked=picked, by_day=by_day, today=today(),
            left_out=[p for p in people if p not in picked], names=lambda some: ", ".join(say("you") if p["me"] else p["name"] for p in some), me=next(p for p in people if p["me"]),
            lengths=LENGTHS, spans=SPANS, kinds={k: name for k, (name, _) in DAYS.items()},
            form={"length": length, "days": days, "on": on, "day": first, "from": f"{start:%H:%M}", "until": f"{end:%H:%M}"})
