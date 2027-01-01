"""Trips someone plans: the dates, what to do each day, bookings and a packing list.

A trip is private or on a shared calendar, and as with events, ?cal= in the address says which. Calendars, screens and
countdowns only get its name and dates, and not even those if it's hidden. Bookings, plans and packing lists only show on the
trip's own page and on paper. Times are the local ones wherever they happen, so nothing ever converts them.

Travel times to events are something else, in trips.py.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import NamedTuple

from flask import flash, g, redirect, render_template, request, url_for

from .collections_page import LINK, read_link, site
from .forms import telling
from .languages import say, shown
from .languages.dates import write
from .model import Event

TABLES = """
    CREATE TABLE IF NOT EXISTS trip_plans (  -- shown is whether its name is on calendars and in countdowns
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, first_day TEXT NOT NULL, last_day TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '', shown INTEGER NOT NULL DEFAULT 1);
    CREATE TABLE IF NOT EXISTS trip_days (  -- what to do on each day, with an empty time for any
        id INTEGER PRIMARY KEY AUTOINCREMENT, trip INTEGER NOT NULL, title TEXT NOT NULL, day TEXT NOT NULL,
        time TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS trip_bookings (  -- kind is one of KINDS, and days and times are empty if they didn't say
        id INTEGER PRIMARY KEY AUTOINCREMENT, trip INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
        day TEXT NOT NULL DEFAULT '', time TEXT NOT NULL DEFAULT '', until TEXT NOT NULL DEFAULT '', until_time TEXT NOT NULL DEFAULT '',
        code TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS trip_packing (
        id INTEGER PRIMARY KEY AUTOINCREMENT, trip INTEGER NOT NULL, title TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0);
    CREATE INDEX IF NOT EXISTS trip_days_of ON trip_days (trip);
    CREATE INDEX IF NOT EXISTS trip_bookings_of ON trip_bookings (trip);
    CREATE INDEX IF NOT EXISTS trip_packing_of ON trip_packing (trip);
"""
# The parts of a trip, by what the address calls them: the table of each, and what it has besides the trip and a number.
PARTS = {
    "plans": ("trip_days", ("title", "day", "time", "note")),
    "bookings": ("trip_bookings", ("kind", "title", "day", "time", "until", "until_time", "code", "link", "note")),
    "packing": ("trip_packing", ("title", "done")),
}


class Kind(NamedTuple):
    name: str
    starts: str  # what happens at each end of it
    ends: str
    two: bool = False  # whether the end is worth its own line on the day it's on, even if that's the same day


KINDS = {
    "flight": Kind("Flight", "Leaves", "Arrives"), "train": Kind("Train, bus or boat", "Leaves", "Arrives"),
    "stay": Kind("Place to stay", "Check in", "Check out", True), "car": Kind("Car", "Pick up", "Bring back", True),
    "ticket": Kind("Ticket or table", "Starts", "Ends"), "other": Kind("Something else", "Starts", "Ends"),
}
MOST, MOST_THINGS, MOST_DAYS = 200, 500, 100  # trips on one calendar, things in each part of a trip, and days of one
NAME, TITLE, NOTE, CODE = 60, 200, 500, 60  # letters
AHEAD = 366  # days that a countdown starts before
GONE = "That trip isn't there anymore, so nothing was changed."
THING_GONE = "That one isn't there anymore, so nothing was changed."


def short(day: date) -> str:
    return write(day, "%a, %b %-d")


def dates(trip: dict) -> str:
    """Such as "Fri, Mar 12 to Thu, Mar 18, 2027"."""
    first, last = trip["first_day"], trip["last_day"]
    if first == last:
        return write(first, "%a, %b %-d, %Y")
    return f" {say('to')} ".join((short(first) if first.year == last.year else write(first, "%a, %b %-d, %Y"), write(last, "%a, %b %-d, %Y")))


def away(trip: dict, today: date) -> str:
    """How long until it starts, or which day of it this is."""
    days = (trip["first_day"] - today).days
    if days > 0:
        return say("Tomorrow!" if days == 1 else f"{days} days to go")
    if today > trip["last_day"]:
        return say("Over")
    return say("Today!" if trip["first_day"] == trip["last_day"] else f"Day {1 - days} of {length(trip)}")


def length(trip: dict) -> int:
    return (trip["last_day"] - trip["first_day"]).days + 1


def by_day(trip: dict, plans: list[dict], bookings: list[dict]) -> dict[date, list[dict]]:
    """Plans and bookings together on every day of the trip, and on any day around it that has some.
    Each has its `time`, `title` and `note`, `what` happens, and either the `plan` or the `booking` it comes from."""
    found = {trip["first_day"] + timedelta(i): [] for i in range(length(trip))}
    for p in plans:
        found.setdefault(p["day"], []).append({"time": p["time"], "what": "", "title": p["title"], "note": p["note"], "until": "", "plan": p})
    for b in bookings:
        kind = KINDS[b["kind"]]
        if not b["day"]:
            continue
        apart = b["until"] and (kind.two or b["until"] != b["day"])
        says = apart or b["kind"] not in ("ticket", "other")  # those only need their name
        found.setdefault(b["day"], []).append({"time": b["time"], "what": kind.starts if says else "", "title": b["title"], "note": "",
                                               "until": "" if apart else b["until_time"], "ends": shown(kind.ends).lower(), "booking": b})
        if apart:
            found.setdefault(b["until"], []).append({"time": b["until_time"], "what": kind.ends, "title": b["title"], "note": "", "until": "", "booking": b})
    return {day: sorted(some, key=lambda i: i["time"]) for day, some in sorted(found.items())}


def booked(b: dict, clock) -> str:
    """When a booking is, such as "Mar 12, 3 pm to Mar 15"."""
    def at(day, when):
        return ", ".join(x for x in (write(day, "%b %-d") if day else "", when and clock(when)) if x)

    return f" {say('to')} ".join(x for x in (at(b["day"], b["time"]), at(b["until"] if b["until"] != b["day"] else None, b["until_time"])) if x)


class TripPlans:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        """In order, each with how many things to pack it has and how many of those are packed."""
        with self.db() as db:
            return [self._read(r) for r in db.execute("""
                SELECT trip_plans.*, COUNT(trip_packing.id) AS count, COALESCE(SUM(trip_packing.done), 0) AS done FROM trip_plans
                LEFT JOIN trip_packing ON trip_packing.trip = trip_plans.id GROUP BY trip_plans.id ORDER BY first_day, last_day, trip_plans.id""")]

    @staticmethod
    def _read(row) -> dict:
        return dict(row) | {k: date.fromisoformat(row[k]) if row[k] else None for k in ("first_day", "last_day", "day", "until") if k in row.keys()}

    def one(self, trip_id: int) -> dict | None:
        return next((t for t in self.all() if t["id"] == trip_id), None)

    def things(self, trip_id: int, part: str) -> list[dict]:
        """Everything in a part of a trip. What's packed comes last, and bookings without a day too."""
        order = {"plans": "day, time, id", "bookings": "day = '', day, time, id", "packing": "done, id"}[part]
        with self.db() as db:
            return [self._read(r) for r in db.execute(f"SELECT * FROM {PARTS[part][0]} WHERE trip = ? ORDER BY {order}", (trip_id,))]

    def add(self, trip: dict, packing: list[str] = ()) -> int:
        with self.db() as db:
            new = self._add(db, trip)
            self._put(db, new, "packing", [{"title": t, "done": 0} for t in packing])
            return new

    @staticmethod
    def _add(db, trip: dict) -> int:
        if db.execute("SELECT COUNT(*) FROM trip_plans").fetchone()[0] >= MOST:
            raise ValueError(f"That's the most trips one calendar can hold ({MOST}).")
        return db.execute("INSERT INTO trip_plans (title, first_day, last_day, note, shown) VALUES (:title, :first_day, :last_day, :note, :shown)",
                          trip | {k: str(trip[k]) for k in ("first_day", "last_day")}).lastrowid

    def change(self, trip_id: int, trip: dict) -> bool:
        """When a trip moves to other days and stays as long, its day plans move along. Returns whether they did."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM trip_plans WHERE id = ?", (trip_id,)).fetchone()
            if not row:
                raise ValueError(GONE)
            before = self._read(row)
            db.execute("UPDATE trip_plans SET title = :title, first_day = :first_day, last_day = :last_day, note = :note, shown = :shown WHERE id = :id",
                       trip | {k: str(trip[k]) for k in ("first_day", "last_day")} | {"id": trip_id})
            by = trip["first_day"] - before["first_day"]
            if not by or length(before) != length(trip):
                return False
            plans = db.execute("SELECT id, day FROM trip_days WHERE trip = ?", (trip_id,)).fetchall()
            db.executemany("UPDATE trip_days SET day = ? WHERE id = ?", [(str(date.fromisoformat(p["day"]) + by), p["id"]) for p in plans])
            return bool(plans)

    def move(self, trip_id: int, trip: dict, target: TripPlans) -> int:
        """Change it and put it on another calendar, with everything in it. Returns its number there."""
        if not self.one(trip_id):
            raise ValueError(GONE)
        everything = {part: sorted(self.things(trip_id, part), key=lambda t: t["id"]) for part in PARTS}
        with target.db() as db:
            new = target._add(db, trip)
            for part, things in everything.items():
                target._put(db, new, part, things)
        self.remove(trip_id)
        return new

    def remove(self, trip_id: int) -> None:
        with self.db() as db:
            for table, _ in PARTS.values():
                db.execute(f"DELETE FROM {table} WHERE trip = ?", (trip_id,))
            db.execute("DELETE FROM trip_plans WHERE id = ?", (trip_id,))

    @staticmethod
    def _put(db, trip_id: int, part: str, things: list[dict]) -> None:
        table, columns = PARTS[part]
        if db.execute(f"SELECT COUNT(*) FROM {table} WHERE trip = ?", (trip_id,)).fetchone()[0] + len(things) > MOST_THINGS:
            raise ValueError(f"That's more than one trip can hold ({MOST_THINGS}).")
        db.executemany(f"INSERT INTO {table} (trip, {', '.join(columns)}) VALUES (?{', ?' * len(columns)})",
                       [(trip_id, *(t[c] if isinstance(t[c], int) else str(t[c] or "") for c in columns)) for t in things])

    def put(self, trip_id: int, part: str, things: list[dict]) -> None:
        with self.db() as db:
            if not db.execute("SELECT 1 FROM trip_plans WHERE id = ?", (trip_id,)).fetchone():
                raise ValueError(GONE)
            self._put(db, trip_id, part, things)

    def change_thing(self, trip_id: int, part: str, thing_id: int, thing: dict) -> None:
        """What `thing` doesn't say stays as it is."""
        with self.db() as db:
            if not db.execute(f"UPDATE {PARTS[part][0]} SET {', '.join(f'{k} = ?' for k in thing)} WHERE id = ? AND trip = ?",
                              (*(str(v or "") for v in thing.values()), thing_id, trip_id)).rowcount:
                raise ValueError(THING_GONE)

    def remove_thing(self, trip_id: int, part: str, thing_id: int) -> None:
        with self.db() as db:
            db.execute(f"DELETE FROM {PARTS[part][0]} WHERE id = ? AND trip = ?", (thing_id, trip_id))

    def pack(self, trip_id: int, thing_id: int, done: bool) -> None:
        with self.db() as db:
            db.execute("UPDATE trip_packing SET done = ? WHERE id = ? AND trip = ?", (done, thing_id, trip_id))

    def unpack(self, trip_id: int) -> None:
        with self.db() as db:
            db.execute("UPDATE trip_packing SET done = 0 WHERE trip = ?", (trip_id,))

    # What other pages use: names and dates, of trips that aren't hidden

    def events(self, start: date, end: date, color: int = 0, cal: int | None = None) -> list[tuple[Event, dict]]:
        return [(Event(t["title"], datetime.combine(t["first_day"], time()), datetime.combine(t["last_day"] + timedelta(1), time()), True, calendar=color),
                 {"trip_plan": t["id"], "cal": cal}) for t in self.all() if t["shown"] and t["first_day"] < end and t["last_day"] >= start]

    def countdowns(self, today: date) -> list[tuple[int, str]]:
        """How many days away each one is."""
        return [(days, t["title"]) for t in self.all() if t["shown"] and 0 < (days := (t["first_day"] - today).days) <= AHEAD]


def register(app, accounts, store_for, today, show_time, years):
    def everywhere() -> list[tuple[dict | None, object]]:
        """This person's own data, and that of the shared calendars they're in."""
        return [(None, g.store)] + [(c, accounts.shared.store(c)) for c in g.shared]

    def here() -> TripPlans:
        return store_for(request.args.get("cal")).trip_plans

    def to(trip_id: int | None = None, **more):
        """A trip's page, or the one with all of them."""
        if trip_id is None:
            return redirect(url_for("trips_page"))
        return redirect(url_for("trip_page", trip_id=trip_id, cal=request.args.get("cal") or None, **more))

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
            return time.fromisoformat(request.form[field]).strftime("%H:%M") if request.form.get(field) else ""
        except ValueError:
            raise ValueError("Check the times.") from None

    def read() -> dict:
        title, first = line("title", NAME), read_day("first_day")
        if not title:
            raise ValueError("Give your trip a name, such as Lisbon.")
        if not first:
            raise ValueError("Pick the day it starts. A guess is fine, since you can change it.")
        last = read_day("last_day") or first
        if last < first:
            raise ValueError("The trip ends before it starts.")
        if (last - first).days >= MOST_DAYS:
            raise ValueError(f"A trip can last up to {MOST_DAYS} days here.")
        return {"title": title, "first_day": first, "last_day": last, "note": request.form.get("note", "").strip()[:NOTE], "shown": int(request.form.get("shown") == "1")}

    def read_plan() -> dict:
        title, day = line("title", TITLE), read_day("day")
        if not title:
            raise ValueError("Write down what the plan is.")
        if not day:
            raise ValueError("Pick which day it's on.")
        return {"title": title, "day": day, "time": read_time("time"), "note": line("note", NOTE)}

    def read_booking() -> dict:
        if request.form.get("kind") not in KINDS:
            raise ValueError("Pick what kind of booking it is.")
        title = line("title", TITLE)
        if not title:
            raise ValueError("Give the booking a name, such as the airline or hotel.")
        day, until, start, end = read_day("day"), read_day("until"), read_time("time"), read_time("until_time")
        if not day and (until or start or end):
            raise ValueError("Pick the day the booking starts too.")
        if end and not until:
            until = day
        # Only the days count, since a flight west can land before it took off.
        if until and until < day:
            raise ValueError("The booking ends before it starts.")
        return {"kind": request.form["kind"], "title": title, "day": day, "time": start, "until": until, "until_time": end,
                "code": line("code", CODE), "link": read_link(request.form.get("link", "")), "note": line("note", NOTE)}

    def read_packing() -> dict:
        title = line("title", TITLE)
        if not title:
            raise ValueError("Write down what to pack.")
        return {"title": title}

    reading = {"plans": read_plan, "bookings": read_booking, "packing": read_packing}

    def lists(but: tuple[str, int] | None = None) -> dict[str, str]:
        """What a packing list can be copied from: other trips, latest first, and collections."""
        found = {}
        for cal, store in everywhere():
            number = str(cal["id"]) if cal else ""
            on = f" ({cal['name']})" if cal else ""
            found |= {f"trip-{number}-{t['id']}": f"{t['title']}, {write(t['first_day'], '%b %Y')}{on}" for t in reversed(store.trip_plans.all()) if t["count"] and (number, t["id"]) != but}
            found |= {f"list-{number}-{c['id']}": f"{c['name']}{on}" for c in store.collections.all() if c["count"]}
        return found

    def on_list(picked: str) -> list[str]:
        if not picked:
            return []
        if picked not in lists():
            raise ValueError("That list isn't there anymore.")
        kind, cal, number = picked.split("-")
        store = store_for(cal)
        things = store.trip_plans.things(int(number), "packing") if kind == "trip" else store.collections.things(int(number))
        return [t["title"] for t in sorted(things, key=lambda t: t["id"])]

    @app.route("/trips", methods=["GET", "POST"])
    def trips_page():
        now, form = today(), {"shown": "1"}
        if request.method == "POST":
            form = request.form.to_dict()
            with telling():  # everything typed stays on the page
                cal = request.form.get("calendar") or None
                new = store_for(cal).trip_plans.add(read(), on_list(request.form.get("from", ""))[:MOST_THINGS])
                return redirect(url_for("trip_page", trip_id=new, cal=cal))
        saved = [t | {"on": on, "cal": on and on["id"], "dates": dates(t), "away": away(t, now)} for on, store in everywhere() for t in store.trip_plans.all()]
        saved.sort(key=lambda t: t["first_day"])
        return render_template("trips.html", page="trips", form=form, lists=lists(), longest={"title": NAME, "note": NOTE}, last=date(years[-1], 12, 31),
                               coming=[t for t in saved if t["last_day"] >= now], past=[t for t in reversed(saved) if t["last_day"] < now])

    @app.get("/trips/<int:trip_id>")
    def trip_page(trip_id, form=None, part=""):
        """`form` is what someone typed to add to one `part`, when it needs another look."""
        mine, now = here(), today()
        one = mine.one(trip_id)
        if not one:
            flash("That trip isn't there anymore.")
            return to()
        cal = request.args.get("cal", "")
        plans, bookings, packing = (mine.things(trip_id, p) for p in PARTS)
        days, clock = by_day(one, plans, bookings), show_time()
        try:  # the day of the last thing that was added, or the one that's most likely next
            usual = date.fromisoformat(request.args.get("day", ""))
        except ValueError:
            usual = max(one["first_day"], min(now, one["last_day"]))
        at = lambda t: clock(time.fromisoformat(t)) if t else ""  # noqa: E731
        return render_template(
            "trip.html", page="trips", one=one, dates=dates(one), away=away(one, now), length=length(one), today=now, days=days, bookings=[b | {"when": booked(b, at), "site": site(b["link"])} for b in bookings],
            packing=packing, kinds=KINDS, at=at, cal=cal or None, on=next((c for c in g.shared if str(c["id"]) == cal), None), usual=str(usual),
            part=part, form=form or {}, lists=lists((cal, trip_id)), last=date(years[-1], 12, 31), longest={"name": NAME, "title": TITLE, "note": NOTE, "code": CODE, "link": LINK})

    @app.post("/trips/<int:trip_id>")
    def change_trip(trip_id):
        source, cal = here(), request.args.get("cal", "")
        with telling():
            trip, goes = read(), request.form.get("calendar", cal)
            if goes != cal:
                new = source.move(trip_id, trip, store_for(goes).trip_plans)
                return redirect(url_for("trip_page", trip_id=new, cal=goes or None))
            if source.change(trip_id, trip):
                flash("Saved. Your day plans moved along with the trip. Bookings keep their own dates, so check those.")
        return to(trip_id)

    @app.post("/trips/<int:trip_id>/delete")
    def delete_trip(trip_id):
        here().remove(trip_id)
        return to()

    @app.post("/trips/<int:trip_id>/<any(plans, bookings, packing):part>")
    def add_to_trip(trip_id, part):
        with telling():
            thing = reading[part]()
            here().put(trip_id, part, [{"done": 0} | thing])
            return to(trip_id, _anchor=f"add-{part}", day=thing["day"] if part == "plans" else None)
        return trip_page(trip_id, request.form.to_dict(), part)

    @app.post("/trips/<int:trip_id>/<any(plans, bookings, packing):part>/<int:thing_id>")
    def change_in_trip(trip_id, part, thing_id):
        with telling():
            here().change_thing(trip_id, part, thing_id, reading[part]())
        return to(trip_id, _anchor=f"{part}-{thing_id}")

    @app.post("/trips/<int:trip_id>/<any(plans, bookings, packing):part>/<int:thing_id>/delete")
    def remove_from_trip(trip_id, part, thing_id):
        here().remove_thing(trip_id, part, thing_id)
        return to(trip_id, _anchor=part)

    @app.post("/trips/<int:trip_id>/packing/<int:thing_id>/check")
    def pack_thing(trip_id, thing_id):
        here().pack(trip_id, thing_id, request.form.get("done") == "1")
        return to(trip_id, _anchor="packing")

    @app.post("/trips/<int:trip_id>/packing/uncheck")
    def unpack_trip(trip_id):
        here().unpack(trip_id)
        return to(trip_id, _anchor="packing")

    @app.post("/trips/<int:trip_id>/packing/copy")
    def copy_packing(trip_id):
        """Add what's on another list and isn't on this one yet."""
        with telling():
            mine = here()
            there = {t["title"].casefold() for t in mine.things(trip_id, "packing")}
            new = [t for t in on_list(request.form.get("from", "")) if t.casefold() not in there]
            mine.put(trip_id, "packing", [{"title": t, "done": 0} for t in new])
            if not new:
                flash("Everything on that list is already on this one.")
        return to(trip_id, _anchor="packing")
