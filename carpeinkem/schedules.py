"""Work shifts and school timetables: set up a pattern once, and it fills in the weeks.

Shifts go around every so many days from the first one, so day 1 of the pattern is the first day. A school timetable either goes
by the week, with up to four weeks that take turns, or has days that take turns: Day 1 to Day 6, for example, where weekends and
breaks don't count and it picks up where it left off. Both can have days off, and a shift can be swapped for another.

Only the pattern is saved, never the days it comes to. Each schedule is on someone's own calendar or a shared one, and its times
are on that calendar's clock.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta
from typing import NamedTuple

from flask import abort, flash, g, redirect, render_template, request, url_for

from .forms import telling
from .languages import say
from .languages.dates import write
from .model import Event, week_start as start_of_week
from .repeats import DAY_NAMES

TABLES = """
    CREATE TABLE IF NOT EXISTS schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,  -- shifts or school
        title TEXT NOT NULL, first_day TEXT NOT NULL, until TEXT,  -- the last day, or nothing
        length INTEGER NOT NULL,  -- days until it starts over
        turns INTEGER NOT NULL DEFAULT 0,  -- whether only school days count, for a timetable that doesn't go by the week
        pattern TEXT NOT NULL DEFAULT '[]',  -- for shifts, the number of the shift on each day, or 0 for a day off
        shown TEXT NOT NULL,  -- one of SHOWN
        alert INTEGER NOT NULL DEFAULT -1,  -- one of ALERTS
        who TEXT NOT NULL DEFAULT '');  -- as for events on a shared calendar
    CREATE TABLE IF NOT EXISTS schedule_parts (  -- a kind of shift, or a lesson on one day of the timetable, 0 being Monday or Day 1
        id INTEGER PRIMARY KEY AUTOINCREMENT, schedule INTEGER NOT NULL, title TEXT NOT NULL, place TEXT NOT NULL DEFAULT '',
        start_time TEXT NOT NULL, end_time TEXT NOT NULL, day INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS schedule_changes (  -- part is the shift instead, or 0 for days off
        id INTEGER PRIMARY KEY AUTOINCREMENT, schedule INTEGER NOT NULL, first_day TEXT NOT NULL, last_day TEXT NOT NULL,
        part INTEGER NOT NULL DEFAULT 0, note TEXT NOT NULL DEFAULT '');
    CREATE INDEX IF NOT EXISTS schedule_parts_of ON schedule_parts (schedule);
    CREATE INDEX IF NOT EXISTS schedule_changes_of ON schedule_changes (schedule);
"""
KINDS = {"shifts": "Work shifts", "school": "School timetable"}
SHOWN = {
    "shifts": {"each": "Every shift", "no": "Nothing, only this page"},
    "school": {"day": "When school starts and ends", "each": "Every lesson, in day and week views", "no": "Nothing, only this page"},
}
ALERTS = {-1: "No alert", 30: "30 minutes before", 60: "1 hour before", 120: "2 hours before", 720: "12 hours before", 1440: "1 day before"}
DAY, EVENING, NIGHT = ("Day", "07:00", "15:00"), ("Evening", "15:00", "23:00"), ("Night", "23:00", "07:00")
LONG_DAY, LONG_NIGHT = ("Day", "07:00", "19:00"), ("Night", "19:00", "07:00")


class Rota(NamedTuple):
    """A pattern to start from: the shifts, and which one is on each day, with 0 for a day off."""
    name: str
    shifts: tuple[tuple[str, str, str], ...]
    days: tuple[int, ...]
    weekly: bool = False  # starts on a Monday, whatever the first day is


ROTAS = {
    "week": Rota("Monday to Friday", (("Work", "09:00", "17:00"),), (1, 1, 1, 1, 1, 0, 0), True),
    "4-4": Rota("4 on, 4 off", (LONG_DAY,), (1,) * 4 + (0,) * 4),
    "4-4-nights": Rota("4 days, 4 off, 4 nights, 4 off", (LONG_DAY, LONG_NIGHT), (1,) * 4 + (0,) * 4 + (2,) * 4 + (0,) * 4),
    "2-2-3": Rota("2 on, 2 off, 3 on (2-2-3)", (LONG_DAY,), (1, 1, 0, 0, 1, 1, 1, 0, 0, 1, 1, 0, 0, 0)),
    "2-2-3-nights": Rota("2-2-3, two weeks of days and two of nights", (LONG_DAY, LONG_NIGHT),
                         (1, 1, 0, 0, 1, 1, 1, 0, 0, 1, 1, 0, 0, 0, 2, 2, 0, 0, 2, 2, 2, 0, 0, 2, 2, 0, 0, 0)),
    "two-weeks": Rota("A week of days, then a week of nights", (DAY, NIGHT), (1, 1, 1, 1, 1, 0, 0, 2, 2, 2, 2, 2, 0, 0), True),
    "three-weeks": Rota("Days, evenings and nights, a week each", (DAY, EVENING, NIGHT),
                        (1, 1, 1, 1, 1, 0, 0, 2, 2, 2, 2, 2, 0, 0, 3, 3, 3, 3, 3, 0, 0), True),
    "24-48": Rota("24 hours on, 48 off", (("On duty", "08:00", "08:00"),), (1, 0, 0)),
    "own": Rota("Something else, I'll fill it in", (DAY, EVENING, NIGHT), (0,) * 14),
}
CYCLES = {"w1": "The same every week", "w2": "Two weeks that take turns (A and B)", "w3": "Three weeks that take turns", "w4": "Four weeks that take turns"} | {
    f"d{n}": f"{n} days that take turns (Day 1 to Day {n})" for n in range(2, 11)}
MOST, MOST_SHIFTS, MOST_LESSONS, MOST_CHANGES, LONGEST = 30, 12, 300, 200, 56  # LONGEST is the days in a pattern
MOST_OFF = 366  # days of one change
NAME, TITLE, NOTE = 60, 60, 100  # letters
WEEKS = 5  # on the page at once
OFF = "Off"  # a day without a shift
GONE = "That one isn't there anymore, so nothing was changed."


def cycle(s: dict) -> str:
    """One of CYCLES."""
    return f"d{s['length']}" if s["turns"] else f"w{s['length'] // 7}"


def spot_name(s: dict, spot: int, short: bool = False) -> str:
    """What a day of the timetable is called, such as "Day 3", "Monday" or "Monday, week A"."""
    if s["turns"]:
        return say(f"Day {spot + 1}")
    name = say(DAY_NAMES[spot % 7])[:3 if short else None]
    name = name[0].upper() + name[1:]
    return name if s["length"] == 7 else say("{name}, week {letter}", name=name, letter="ABCD"[spot // 7])


def label(s: dict, spot: int) -> str:
    """Which day or week it is, or empty if they're all the same."""
    return say(f"Day {spot + 1}") if s["turns"] else say("week {letter}", letter="ABCD"[spot // 7]) if s["kind"] == "school" and s["length"] > 7 else ""


def is_night(part: dict) -> bool:
    """Whether it ends the next day. One that ends when it starts takes 24 hours."""
    return part["end_time"] <= part["start_time"]


class Day(NamedTuple):
    day: date
    spot: int | None  # which day of the pattern or timetable it is, or None for one that doesn't count
    parts: list[dict]  # the shift, or the lessons in order
    change: dict | None


def weekdays_between(start: date, end: date) -> int:
    """How many days from Monday to Friday there are in [start, end)."""
    weeks, rest = divmod((end - start).days, 7)
    return weeks * 5 + sum((start.weekday() + i) % 7 < 5 for i in range(rest))


def days(s: dict, start: date, end: date):
    """Every day in [start, end) that a schedule is going on."""
    first = s["first_day"]
    start, end = max(start, first), min(end, s["until"] + timedelta(1) if s["until"] else end)
    if start >= end:
        return
    changed = {}  # the last change that was added counts
    since = first if s["turns"] else start
    for c in s["changes"]:
        day, last = max(c["first_day"], since), min(c["last_day"], end - timedelta(1))
        while day <= last:
            changed[day] = c
            day += timedelta(1)
    by_id = {p["id"]: p for p in s["parts"]}
    count = weekdays_between(first, start) - sum(d < start and d.weekday() < 5 for d in changed) if s["turns"] else 0
    for day in (start + timedelta(i) for i in range((end - start).days)):
        change = changed.get(day)
        if s["kind"] == "shifts":
            spot = (day - first).days % s["length"]
            part = by_id.get(change["part"] if change else s["pattern"][spot])
            yield Day(day, spot, [part] if part else [], change)
            continue
        if not s["turns"]:
            spot = (day - start_of_week(first, 0)).days % s["length"]
        elif change or day.weekday() > 4:
            spot = None
        else:
            spot, count = count % s["length"], count + 1
        yield Day(day, spot, [] if change else [p for p in s["parts"] if p["day"] == spot], change)


def times(part: dict, day: date) -> tuple[datetime, datetime]:
    return (datetime.combine(day, time.fromisoformat(part["start_time"])),
            datetime.combine(day + timedelta(is_night(part)), time.fromisoformat(part["end_time"])))


def called(s: dict, d: Day) -> str:
    """What the calendar says for a whole day of school, such as "Leo's school (Day 3)"."""
    which = label(s, d.spot)
    return f"{s['title']} ({which})" if which else s["title"]


def coming(s: dict, today: date) -> Day | None:
    """The next day with something on it, looking about a year ahead."""
    return next((d for d in days(s, today, today + timedelta(400)) if d.parts), None)


class Schedules:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        """By name, each with its `parts` in the order of the day, and its `changes` in the order they were added."""
        with self.db() as db:
            found = [dict(r) | {"parts": [], "changes": []} for r in db.execute("SELECT * FROM schedules ORDER BY title COLLATE NOCASE, id")]
            if not found:
                return []
            by_id = {s["id"]: s for s in found}
            for r in db.execute("SELECT * FROM schedule_parts ORDER BY day, start_time, id"):
                by_id[r["schedule"]]["parts"].append(dict(r))
            for r in db.execute("SELECT * FROM schedule_changes ORDER BY id"):
                by_id[r["schedule"]]["changes"].append(dict(r) | {k: date.fromisoformat(r[k]) for k in ("first_day", "last_day")})
        for s in found:
            s["pattern"], s["first_day"] = json.loads(s["pattern"]), date.fromisoformat(s["first_day"])
            s["until"] = s["until"] and date.fromisoformat(s["until"])
            if s["kind"] == "shifts":
                s["parts"].sort(key=lambda p: p["id"])
        return found

    def one(self, schedule_id: int) -> dict:
        found = next((s for s in self.all() if s["id"] == schedule_id), None)
        if not found:
            raise ValueError(GONE)
        return found

    @staticmethod
    def _put(db, table: str, row: dict) -> int:
        row = {k: str(v) if isinstance(v, date) else v for k, v in row.items()}
        return db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values())).lastrowid

    def add(self, values: dict, parts: list[dict] = (), changes: list[dict] = ()) -> int:
        """`pattern` and the `part` of each change say which of the parts they mean by its `id` there."""
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM schedules").fetchone()[0] >= MOST:
                raise ValueError(f"There's room for {MOST} on one calendar. Remove one first.")
            new = self._put(db, "schedules", values | {"pattern": "[]"})
            ids = {0: 0} | {p["id"]: self._put(db, "schedule_parts", {k: v for k, v in p.items() if k != "id"} | {"schedule": new}) for p in parts}
            db.execute("UPDATE schedules SET pattern = ? WHERE id = ?", (json.dumps([ids.get(i, 0) for i in values["pattern"]]), new))
            for c in changes:
                self._put(db, "schedule_changes", {k: v for k, v in c.items() if k != "id"} | {"schedule": new, "part": ids.get(c["part"], 0)})
            return new

    def change(self, schedule_id: int, values: dict) -> None:
        row = {k: json.dumps(v) if k == "pattern" else str(v) if isinstance(v, date) else v for k, v in values.items()}
        with self.db() as db:
            if not db.execute(f"UPDATE schedules SET {', '.join(f'{k} = ?' for k in row)} WHERE id = ?", (*row.values(), schedule_id)).rowcount:
                raise ValueError(GONE)

    def move(self, schedule_id: int, values: dict, target: Schedules) -> int:
        """Change it and put it on another calendar. Returns its number there."""
        before = self.one(schedule_id)
        new = target.add({k: v for k, v in (before | values).items() if k not in ("id", "parts", "changes")}, before["parts"], before["changes"])
        self.remove(schedule_id)
        return new

    def remove(self, schedule_id: int) -> None:
        with self.db() as db:
            for table in ("schedule_parts", "schedule_changes"):
                db.execute(f"DELETE FROM {table} WHERE schedule = ?", (schedule_id,))
            db.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))

    def add_parts(self, schedule_id: int, parts: list[dict]) -> None:
        s = self.one(schedule_id)
        most, what = (MOST_SHIFTS, "kinds of shift") if s["kind"] == "shifts" else (MOST_LESSONS, "lessons")
        if len(s["parts"]) + len(parts) > most:
            raise ValueError(f"There's room for {most} {what}. Remove one first.")
        with self.db() as db:
            for p in parts:
                self._put(db, "schedule_parts", p | {"schedule": schedule_id})

    def change_part(self, schedule_id: int, part_id: int, part: dict) -> None:
        with self.db() as db:
            if not db.execute(f"UPDATE schedule_parts SET {', '.join(f'{k} = ?' for k in part)} WHERE id = ? AND schedule = ?",
                              (*part.values(), part_id, schedule_id)).rowcount:
                raise ValueError(GONE)

    def remove_part(self, schedule_id: int, part_id: int) -> None:
        """A kind of shift leaves days off behind, and its swaps go too."""
        s = self.one(schedule_id)
        with self.db() as db:
            db.execute("DELETE FROM schedule_parts WHERE id = ? AND schedule = ?", (part_id, schedule_id))
            db.execute("DELETE FROM schedule_changes WHERE part = ? AND schedule = ?", (part_id, schedule_id))
            db.execute("UPDATE schedules SET pattern = ? WHERE id = ?", (json.dumps([0 if i == part_id else i for i in s["pattern"]]), schedule_id))

    def add_change(self, schedule_id: int, change: dict) -> None:
        if len(self.one(schedule_id)["changes"]) >= MOST_CHANGES:
            raise ValueError(f"There's room for {MOST_CHANGES} changes. Remove some old ones first.")
        with self.db() as db:
            self._put(db, "schedule_changes", change | {"schedule": schedule_id})

    def remove_change(self, schedule_id: int, change_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM schedule_changes WHERE id = ? AND schedule = ?", (change_id, schedule_id))

    # What other pages use

    def events(self, start: date, end: date) -> list[tuple[Event, dict]]:
        """What's on in [start, end), on the calendar's own clock. A night shift that began the day before is in it too."""
        found, first, last = [], datetime.combine(start, time()), datetime.combine(end, time())
        for s in self.all():
            if s["shown"] == "no":
                continue
            row = {"schedule": s["id"], "cal": None, "who": s["who"]}
            for d in days(s, start - timedelta(1), end):
                if s["kind"] == "school" and s["shown"] == "day":
                    some = [Event(called(s, d), min(times(p, d.day)[0] for p in d.parts), max(times(p, d.day)[1] for p in d.parts))] if d.parts else []
                else:
                    some = [Event(f"{s['title']}: {p['title']}", *times(p, d.day), location=p["place"], quiet=s["kind"] == "school", overnight=is_night(p))
                            for p in d.parts]
                found += [(e, row) for e in some if e.start < last and e.end > first]
        return found

    def alerts(self, today: date) -> list[dict]:
        """As rows for alerts.due: one for the first thing of each day around today."""
        rows = []
        for s in self.all():
            for d in days(s, today - timedelta(2), today + timedelta(4)) if s["alert"] >= 0 else ():
                if d.parts:
                    first = min(d.parts, key=lambda p: p["start_time"])
                    title = called(s, d) if s["kind"] == "school" else f"{s['title']}: {first['title']}"
                    rows.append({"reminder": "schedule", "alert": s["alert"], "title": title, "location": first["place"], "first_day": str(d.day),
                                 "start_time": first["start_time"], "repeat": "none", "until": None})
        return rows


def register(app, accounts, store_for, in_shared, today, show_time, week_start, years):
    def everywhere() -> list[tuple[dict | None, Schedules]]:
        return [(None, g.store.schedules)] + [(c, accounts.shared.store(c).schedules) for c in g.shared]

    def here() -> Schedules:
        return store_for(request.args.get("cal")).schedules

    def to(schedule_id: int | None = None, **more):
        if schedule_id is None:
            return redirect(url_for("schedules_page"))
        return redirect(url_for("schedule_page", schedule_id=schedule_id, cal=request.args.get("cal") or None, **more))

    def line(field: str, most: int) -> str:
        return " ".join(request.form.get(field, "").split())[:most]

    def read_day(field: str) -> date | None:
        try:
            day = date.fromisoformat(request.form[field]) if request.form.get(field) else None
        except ValueError:
            raise ValueError("Check the dates.") from None
        if day and day.year not in years:
            raise ValueError(f"Use a year from {years[0]} to {years[-1]}.")
        return day

    def read_time(field: str) -> str:
        try:
            return time.fromisoformat(request.form.get(field, "")).strftime("%H:%M")
        except ValueError:
            raise ValueError("Fill in when it starts and ends.") from None

    def read_basics() -> dict:
        title, first, until = line("title", NAME), read_day("first_day"), read_day("until")
        if not title:
            raise ValueError("Give it a name, such as Work or Leo's school.")
        if not first:
            raise ValueError("Pick the day it starts.")
        if until and until < first:
            raise ValueError("The last day is before the first one.")
        return {"title": title, "first_day": first, "until": until}

    def read_cycle() -> dict:
        picked = request.form.get("cycle")
        if picked not in CYCLES:
            raise ValueError("Pick how the timetable goes around.")
        return {"turns": int(picked[0] == "d"), "length": int(picked[1:]) * (1 if picked[0] == "d" else 7)}

    def read_part(s: dict) -> dict:
        title = line("title", TITLE)
        if not title:
            raise ValueError("Give the shift a name, such as Night." if s["kind"] == "shifts" else "Write down which lesson it is.")
        part = {"title": title, "place": line("place", NOTE), "start_time": read_time("start_time"), "end_time": read_time("end_time")}
        if s["kind"] == "school" and is_night(part):
            raise ValueError("The lesson ends before it starts.")
        return part

    def read_spots(s: dict) -> list[int]:
        """The days of the timetable that a lesson is on."""
        picked = sorted({int(d) for d in request.form.getlist("day") if d.isascii() and d.isdecimal() and int(d) < s["length"]})
        if not picked:
            raise ValueError("Pick which days the lesson is on.")
        return picked

    @app.route("/schedules", methods=["GET", "POST"])
    def schedules_page():
        now, form = today(), {}
        if request.method == "POST":
            form = request.form.to_dict()
            if form.get("kind") not in KINDS:
                abort(400)
            with telling():  # everything typed stays on the page
                values, parts, cal = read_basics() | {"kind": form["kind"]}, [], request.form.get("calendar") or None
                if form["kind"] == "shifts":
                    if form.get("rota") not in ROTAS:
                        raise ValueError("Pick a pattern to start from.")
                    rota = ROTAS[form["rota"]]
                    skip = values["first_day"].weekday() if rota.weekly else 0
                    values |= {"length": len(rota.days), "pattern": [*rota.days[skip:], *rota.days[:skip]], "shown": "each"}
                    parts = [{"id": i, "title": say(t), "start_time": a, "end_time": b} for i, (t, a, b) in enumerate(rota.shifts, 1)]
                else:
                    values |= read_cycle() | {"pattern": [], "shown": "day"}
                new = store_for(cal).schedules.add(values, parts)
                return redirect(url_for("schedule_page", schedule_id=new, cal=cal))
        saved = []
        for c, some in everywhere():
            for s in some.all():
                saved.append(s | {"on": c, "cal": c and c["id"], "next": next_words(s, now), "over": bool(s["until"] and s["until"] < now)})
        saved.sort(key=lambda s: s["over"])
        return render_template("schedules.html", page="schedules", saved=saved, form=form, kinds=KINDS, rotas={k: r.name for k, r in ROTAS.items()}, cycles=CYCLES,
                               today=now, last=date(years[-1], 12, 31), longest=NAME)

    def hours(part: dict) -> str:
        at = show_time()
        return say("{start} to {end}", start=at(time.fromisoformat(part["start_time"])), end=at(time.fromisoformat(part["end_time"])))

    def near(day: date, now: date) -> str:
        gap = (day - now).days
        return say("today") if gap == 0 else say("tomorrow") if gap == 1 else write(day, "%a, %b %-d" if day.year == now.year else "%a, %b %-d, %Y")

    def next_words(s: dict, now: date) -> str:
        """Such as "Next: Night, tomorrow, 7 pm to 7 am"."""
        if s["until"] and s["until"] < now:
            return say("Ended {date}", date=near(s["until"], now))
        d = coming(s, now)
        if not d:
            return say("No lessons yet" if s["kind"] == "school" and not s["parts"] else "Nothing coming up")
        if s["kind"] == "shifts":
            return say("Next: {title}, {date}, {hours}", title=d.parts[0]["title"], date=near(d.day, now), hours=hours(d.parts[0]))
        which, lessons = label(s, d.spot), len(d.parts)
        told = say("{date} is {which}", date=near(d.day, now), which=which) if which else near(d.day, now)
        return say("Next: {date}, {n} lesson from {time}" if lessons == 1 else "Next: {date}, {n} lessons from {time}",
                   date=told, n=lessons, time=show_time()(time.fromisoformat(d.parts[0]["start_time"])))

    @app.get("/schedules/<int:schedule_id>")
    def schedule_page(schedule_id, form=None, part=""):
        """`form` is what someone typed to add to one `part` of the page, when it needs another look."""
        now, cal = today(), request.args.get("cal", "")
        s = None
        with telling():
            s = here().one(schedule_id)
        if not s:
            return to()

        def asked(field: str) -> date | None:
            try:
                day = date.fromisoformat(request.args.get(field, ""))
                return day if day.year in years[1:-1] else None
            except ValueError:
                return None

        begin = start_of_week(asked("from") or max(now, s["first_day"]), week_start())
        by_day = {d.day: d for d in days(s, begin, begin + timedelta(WEEKS * 7))}
        weeks = [[(day, by_day.get(day)) for day in (begin + timedelta(w * 7 + i) for i in range(7))] for w in range(WEEKS)]
        on = next((c for c in g.shared if str(c["id"]) == cal), None)
        lessons = {}
        for p in s["parts"] if s["kind"] == "school" else ():
            lessons.setdefault(p["day"], []).append(p)
        spots = [i for i in range(s["length"]) if s["turns"] or i % 7 < 5 or i in lessons]  # weekends only when there's something on them
        here_now = next(days(s, now, now + timedelta(1)), None)
        return render_template(
            "schedule.html", page="schedules", s=s, off=OFF, cal=cal or None, on=on, today=now, weeks=weeks, begin=begin, earlier=begin - timedelta(28), later=begin + timedelta(28),
            order=[p["id"] for p in s["parts"]], hours=hours, next=next_words(s, now), lessons=lessons, spots=spots, spot_name=spot_name, cycle=cycle(s), cycles=CYCLES,
            which=label(s, here_now.spot) if here_now and here_now.spot is not None and not here_now.change else "", near=lambda day: near(day, now), picked=asked("day"), longest_pattern=LONGEST,
            changes=sorted((c for c in s["changes"] if c["last_day"] >= now), key=lambda c: c["first_day"]), past=sorted((c for c in s["changes"] if c["last_day"] < now), key=lambda c: c["first_day"], reverse=True),
            shown=SHOWN[s["kind"]], alerts=ALERTS, phones=len(accounts.phones(g.user["id"])), people=accounts.family.people(on) if on else [], who=json.loads(s["who"] or "[]"),
            part=part, form=form or {}, last=date(years[-1], 12, 31), longest={"name": NAME, "title": TITLE, "note": NOTE})

    @app.post("/schedules/<int:schedule_id>")
    def change_schedule(schedule_id):
        source, cal = here(), request.args.get("cal", "")
        with telling():
            s, f = source.one(schedule_id), request.form
            if f.get("shown") not in SHOWN[s["kind"]]:
                raise ValueError("Pick what goes on the calendar.")
            if f.get("alert") not in map(str, ALERTS):
                raise ValueError("Pick when to be alerted.")
            values, goes = read_basics() | {"shown": f["shown"], "alert": int(f["alert"])}, f.get("calendar", cal)
            if s["kind"] == "school":
                values |= read_cycle()
                if any(p["day"] >= values["length"] for p in s["parts"]):
                    raise ValueError("Some lessons are on days that wouldn't be there anymore. Remove or move those first.")
            if s["kind"] == "shifts" and s["length"] == 7:  # one that goes by the week stays on the same weekdays
                by = (values["first_day"] - s["first_day"]).days % 7
                values["pattern"] = s["pattern"][by:] + s["pattern"][:by]
            if goes != cal:
                new = source.move(schedule_id, values | {"who": ""}, store_for(goes).schedules)
                return redirect(url_for("schedule_page", schedule_id=new, cal=goes or None))
            values["who"] = accounts.family.mark(in_shared(int(cal)), f.getlist("who")) if cal else ""
            source.change(schedule_id, values)
            flash("Saved.")
        return to(schedule_id)

    @app.post("/schedules/<int:schedule_id>/delete")
    def delete_schedule(schedule_id):
        here().remove(schedule_id)
        return to()

    @app.post("/schedules/<int:schedule_id>/pattern")
    def save_pattern(schedule_id):
        """The shift of each day in order. A longer pattern gets days off at the end, and a shorter one loses its last days."""
        with telling():
            mine = here()
            s, asked = mine.one(schedule_id), request.form.get("length", "")
            if s["kind"] != "shifts":
                abort(400)
            if not (asked.isascii() and asked.isdecimal() and 1 <= int(asked) <= LONGEST):
                raise ValueError(f"A pattern can have 1 to {LONGEST} days before it starts over.")
            length, there = int(asked), {str(p["id"]) for p in s["parts"]}
            pattern = [int(i) if i in there else 0 for i in request.form.getlist("shift")[:length]]
            mine.change(schedule_id, {"length": length, "pattern": pattern + [0] * (length - len(pattern))})
            flash("The pattern is saved. This is how it fills in the weeks.")
            return to(schedule_id)
        return to(schedule_id, _anchor="pattern")

    @app.post("/schedules/<int:schedule_id>/parts")
    def add_part(schedule_id):
        with telling():
            mine = here()
            s = mine.one(schedule_id)
            part = read_part(s)
            mine.add_parts(schedule_id, [part | {"day": d} for d in read_spots(s)] if s["kind"] == "school" else [part])
            # The next lesson on a day likely starts when this one ends.
            return to(schedule_id, _anchor="add-part", at=part["end_time"] if s["kind"] == "school" else None, on=request.form.getlist("day") or None)
        return schedule_page(schedule_id, request.form.to_dict() | {"days": request.form.getlist("day")}, "parts")

    @app.post("/schedules/<int:schedule_id>/parts/<int:part_id>")
    def change_part(schedule_id, part_id):
        with telling():
            mine = here()
            s = mine.one(schedule_id)
            mine.change_part(schedule_id, part_id, read_part(s) | ({"day": read_spots(s)[0]} if s["kind"] == "school" else {}))
        return to(schedule_id, _anchor=f"part-{part_id}")

    @app.post("/schedules/<int:schedule_id>/parts/<int:part_id>/delete")
    def remove_part(schedule_id, part_id):
        with telling():
            here().remove_part(schedule_id, part_id)
        return to(schedule_id, _anchor="parts")

    @app.post("/schedules/<int:schedule_id>/changes")
    def add_schedule_change(schedule_id):
        with telling():
            mine = here()
            s, first = mine.one(schedule_id), read_day("first_day")
            last, part = read_day("last_day") or first, request.form.get("part", "0")
            if not first:
                raise ValueError("Pick the day.")
            if last < first:
                raise ValueError("The last day is before the first one.")
            if (last - first).days >= MOST_OFF:
                raise ValueError("That's more than a year. To stop it for good, set its last day under Settings.")
            if part not in {"0", *(str(p["id"]) for p in s["parts"] if s["kind"] == "shifts")}:
                raise ValueError(GONE)
            mine.add_change(schedule_id, {"first_day": first, "last_day": last, "part": int(part), "note": line("note", NOTE)})
            return to(schedule_id, **{"from": first})
        return schedule_page(schedule_id, request.form.to_dict(), "changes")

    @app.post("/schedules/<int:schedule_id>/changes/<int:change_id>/delete")
    def remove_schedule_change(schedule_id, change_id):
        here().remove_change(schedule_id, change_id)
        return to(schedule_id, _anchor="changes")
