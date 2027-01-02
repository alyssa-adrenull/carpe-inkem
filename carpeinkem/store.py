"""One person's saved data: their own events, linked calendars and settings.

Each account has its own folder and database, so one person's pages have no way
to reach another person's events.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time as clock
from contextlib import closing
from datetime import date, datetime, time, timedelta
from functools import partial
from pathlib import Path

from . import backdrops, bills, book, care, checkins, collections_page, countdowns, decor, focus, gifts, goals, google, holidays, journal, last_times, looks, moods, periods, photos, resets, routines, saved_looks, shelf, savings, schedules, small_wins, someday, trip_plans, trips, vault, weather, widgets
from .languages import say
from .model import Event
from .feed import expand_safely, to_events
from .lists import TABLES, Lists
from .repeats import days_of, occurrences
from .sources import download
from .vault import sqlite3  # the kind that encrypts

DEFAULTS = {
    # The "live" settings are for tablets, monitors and TVs, and the rest of the screen ones for e-ink.
    "display": "eink", "live_template": "desk", "live_picked": 0, "live_text": "normal", "live_dim": "bright",
    "live_night_from": "22:00", "live_night_until": "07:00",  # when live_dim counts, on the person's clock
    "title": "", "title_icon": "",  # the calendar's own name, and one of decor.STICKERS or empty, see naming.py
    "language": "en",  # one of languages.LANGUAGES, for the site, alerts, emails and every screen
    "timezone": "", "week_starts": "sunday", "clock": 12, "template": "desk",
    "width": 1872, "height": 1404, "palette": "gray16",
    # Colors: a theme each for e-ink, live displays and the site, and the colors picked for "own" ones.
    "theme": "classic", "theme_colors": {}, "live_theme": "classic", "live_colors": {},
    "site_theme": "classic", "site_colors": {}, "site_text": "normal",
    "font": "inter",  # one of lettering.FONTS, for the site, every screen and paper
    # What's behind the calendar on each of those: a pattern, "photo:" and a name, or nothing. See backdrops.py.
    "backdrop": "", "backdrop_strength": "soft", "live_backdrop": "", "live_backdrop_strength": "soft",
    "site_backdrop": "", "site_backdrop_strength": "soft",
    # Light or dark, auto for the site, or sun for live displays. Empty until someone picks, for what palettes.settle makes of it.
    "theme_shade": "", "live_shade": "", "site_shade": "",
    # By calendar, as in place_calendars: the colors picked, from palettes.HUES or "#rrggbb", and which of a theme's own the others get.
    "calendar_colors": {}, "calendar_slots": {},
    "calendar_emoji": {},  # by calendar too: what goes in front of its events, from emoji.EMOJI
    "calendar_boxes": "square", "calendar_lines": "medium", "calendar_spacing": "medium", "event_style": "stripe",  # from style.SETTINGS, for the site, screens and the printed month
    "alert_text": "private",  # or full, for what a phone alert says
    "morning": "off", "morning_at": "07:00",  # the morning summary: one of morning.SAYS, and when, on the person's clock
    "holidays": "US",  # a two-letter country code, or empty for none
    "dress_up": True, "confetti": True,  # for holidays and birthdays, and for finished to-dos and habit streaks
    "badges": True,  # the Badges page, and a word when there's a new one
    "shower": "confetti", "shower_amount": "full",  # what falls for those, one of showers.NAMES, and how much, one of showers.AMOUNTS
    # What widgets.picks reads for e-ink and for live displays, or None until someone picks. Until then, these three count.
    "widgets": None, "live_widgets": None, "countdowns": True, "puns": True, "weather": True,
    "family": 0,  # the number of the shared calendar in the family view, or 0 for the first one
    "tour": False,  # whether the quick tour still has to open by itself, only ever true for new accounts
    "setup": False,  # whether the Calendar page still points at the setup list, also only for new accounts
    "steps": [],  # the ones in the setup list that were skipped or checked
    "folded": [],  # the widgets folded down to their heading on the Calendar page
    "menu": None, "menu_hidden": [],  # by Page.id in pages.py: what's in the menu, in order, or None until someone changes it, and what's off the lists
    "simple": False, "simple_on": [],  # simple mode, which new accounts start in, and the pages turned on since, by Page.id too
    "widgets_open": [],  # the parts of the Widgets page left open, by the name in their address
    "checkin": "", "checkin_asks": list(checkins.USUAL),  # wellbeing check-ins: a pace from checkins.PACES, or empty when they're off, and what they ask
    "birthday": "",  # month and day, "MM-DD", for the zodiac
    "mood_palette": "theme", "mood_colors": {},  # or one of moods.PALETTES, or "own" for the colors they mixed
    "mood_names": {},  # the words someone changed, by color, as in moods.NAMES
    "past_hidden": [],  # words that keep an event out of "On this day"
    "evening_from": "15:00",  # when the evening routine takes over from the morning one, on the person's clock
    "focus_length": 25, "focus_sound": True,  # the focus timer: the minutes picked last, or 0 for no end, and whether it makes a sound
    "dinner_ideas": True,  # suggest a saved meal for a night without a dinner
    "last_list": {},  # whose "groceries" and "dinner" (meal ideas too) were changed last: a shared calendar's number, or empty for their own
    "questions": True,  # offer a small question a day on the Journal page
    "today_row": True,  # write in the journal from the Calendar page: the row for today, and a line in the window of each day
    "look_before": {},  # what the last switch to a saved look replaced
    # Which saved look each season switches to, by its number, whether the seasons are the southern ones, or None to go by the weather's place, and the last season that was dealt with.
    "season_looks": {}, "seasons_south": None, "season_seen": "",
    "weather_units": "f", "weather_place": None,  # a name, "lat" and "lon"
}
MAX_EVENTS, MAX_LINKS, MAX_BIG_DAYS = 2000, 10, 1000
ALERTS = {0: "At the time", 10: "10 minutes before", 30: "30 minutes before", 60: "1 hour before",
          120: "2 hours before", 1440: "1 day before", -1: "No alert"}  # minutes before
REMINDERS = {"meeting": "Meeting", "medication": "Medication", "doctor": "Doctor visit", "vet": "Vet visit", "other": "Other"}
# Each kind of big day: what the calendar calls it, and whether it comes back every year.
BIG_DAYS = {
    "birthday": ("{}'s birthday", True), "anniversary": ("{}'s anniversary", True), "wedding": ("{}'s wedding", False),
    "yearly": ("{}", True), "once": ("{}", False),
}
# Noted in each database once this run of the site has checked its tables. That takes a while, and one page can open a store dozens of times.
# An update starts a new run, so new tables and columns always get there.
RUN = secrets.randbelow(2**31 - 1) + 1
GONE = "That event isn't there anymore, so nothing was changed."
# How far each side of today linked calendars are kept.
BACK, AHEAD = timedelta(days=400), timedelta(days=800)


def counted(big_day: dict, years: int) -> str:
    """The title in a year when we know how many years it has been."""
    if years < 1:
        return big_day["title"]
    if big_day["kind"] == "birthday":
        return say("{name} turns {n}", name=big_day["name"], n=years)
    ending = "th" if years % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(years % 10, "th")
    return say("{name}'s {n}{ending} anniversary", name=big_day["name"], n=years, ending=ending)


class Store:
    def __init__(self, folder: Path, key: str):
        self.folder, self.key = folder, key
        self.path = folder / "carpeinkem.db"
        self.keep_settings, self._settings = False, None  # whether to read them only once, for showing a page, which asks for them all the time
        self.lists = Lists(self.db)  # what the widgets show
        self.google = google.Google(self.db)
        self.bills = bills.Bills(self.db)
        self.care = care.Care(self.db)
        self.gifts = gifts.Gifts(self.db)
        # Besides the pages named here, search.py finds what's in most of these, for the person it belongs to.
        self.collections = collections_page.Collections(self.db)  # only for their own pages and paper
        self.trip_plans = trip_plans.TripPlans(self.db)  # calendars and countdowns only get names and dates
        self.schedules = schedules.Schedules(self.db)
        self.decor = decor.Decor(self.db)  # on their own calendar, screens and printed month, never on a shared calendar
        self.journal = journal.Journal(self.db)  # only for its own page and the year in review
        self.periods = periods.Periods(self.db)  # only for its own page
        self.moods = moods.Moods(self.db)  # only for its owner's own pages
        self.photos = photos.Photos(self.db, folder / "photos", key)  # only for its owner's own pages
        self.backdrops = backdrops.Backdrops(self.db, folder / "backdrops", key)  # for behind the calendar, and on displays if they're picked for those
        self.books = book.Books(self.db)  # what's written at the front of a printed year, and what stays out of it
        self.small_wins = small_wins.SmallWins(self.db)  # only for their own page, and counted in the year in review
        self.someday = someday.Someday(self.db)  # only for its own page
        self.goals = goals.Goals(self.db)  # only for their own page, the monthly reset, and the year in review once they're reached
        self.resets = resets.Resets(self.db)  # only for its owner's own pages
        self.shelf = shelf.Shelf(self.db)  # only for its owner's own pages
        self.savings = savings.Savings(self.db)  # only for their own page
        self.checkins = checkins.Checkins(self.db)  # only for its own page
        self.routines = routines.Routines(self.db)
        self.focus = focus.Focus(self.db)  # only for its own page
        self.saved_looks = saved_looks.SavedLooks(self.db)
        self.last_times = last_times.LastTimes(self.db)  # only for its own page
        with self.db() as db:
            if db.execute("PRAGMA user_version").fetchone()[0] == RUN:
                return
            db.executescript("""
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY, title TEXT NOT NULL, location TEXT NOT NULL DEFAULT '',
                    first_day TEXT NOT NULL, last_day TEXT NOT NULL,
                    start_time TEXT, end_time TEXT, repeat TEXT NOT NULL DEFAULT 'none', until TEXT,
                    reminder TEXT NOT NULL DEFAULT '',  -- a kind from REMINDERS, or empty
                    alert INTEGER NOT NULL DEFAULT 0,  -- one of ALERTS, for reminders
                    step INTEGER NOT NULL DEFAULT 1, pattern TEXT NOT NULL DEFAULT '',  -- see repeats.py
                    who TEXT NOT NULL DEFAULT '');  -- on a shared calendar, a list of the people it's for from family.py, or empty for everyone
                CREATE TABLE IF NOT EXISTS links (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL,
                    events TEXT, fetched REAL NOT NULL DEFAULT 0, tried REAL NOT NULL DEFAULT 0, error TEXT);
                CREATE TABLE IF NOT EXISTS big_days (  -- year is 0 for every year, since is the first year or 0
                    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL,
                    year INTEGER NOT NULL, month INTEGER NOT NULL, day INTEGER NOT NULL,
                    since INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (kind, name, year, month, day));
                CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS parties (  -- events with an invite, see parties.py
                    event INTEGER PRIMARY KEY, token TEXT NOT NULL UNIQUE, host TEXT NOT NULL, note TEXT NOT NULL,
                    clock INTEGER NOT NULL);  -- 12 or 24 hours, for the times guests see
                CREATE TABLE IF NOT EXISTS guests (  -- replies to those, and people is how many come on one
                    id INTEGER PRIMARY KEY AUTOINCREMENT, event INTEGER NOT NULL, token TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL, answer TEXT NOT NULL, people INTEGER NOT NULL, words TEXT NOT NULL,
                    at REAL NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
                -- However an event goes, its invite goes too. Otherwise the link would show whichever event gets its number next.
                CREATE TRIGGER IF NOT EXISTS event_gone AFTER DELETE ON events BEGIN
                    DELETE FROM guests WHERE event = OLD.id;
                    DELETE FROM parties WHERE event = OLD.id;
                END;
            """ + TABLES + google.TABLES + bills.TABLES + care.TABLES + gifts.TABLES + journal.TABLES + periods.TABLES + moods.TABLES + photos.TABLES + small_wins.TABLES + someday.TABLES + savings.TABLES + shelf.TABLES + goals.TABLES + resets.TABLES + trips.TABLES + trip_plans.TABLES + schedules.TABLES + checkins.TABLES + collections_page.TABLES + last_times.TABLES + routines.TABLES + focus.TABLES + book.TABLES + decor.TABLES + backdrops.TABLES + saved_looks.TABLES + countdowns.TABLES)
        self.path.chmod(0o600)  # calendar links are private
        self._upgrade()
        with self.db() as db:
            db.execute(f"PRAGMA user_version = {RUN}")

    def _upgrade(self) -> None:
        for table, column, kind in (("events", "reminder", "TEXT NOT NULL DEFAULT ''"),
                                    ("events", "alert", "INTEGER NOT NULL DEFAULT 0"),
                                    ("events", "step", "INTEGER NOT NULL DEFAULT 1"),
                                    ("events", "pattern", "TEXT NOT NULL DEFAULT ''"),
                                    ("events", "who", "TEXT NOT NULL DEFAULT ''"),
                                    ("big_days", "since", "INTEGER NOT NULL DEFAULT 0"),
                                    ("todos", "turns", "TEXT NOT NULL DEFAULT ''"),
                                    ("notes", "down", "TEXT NOT NULL DEFAULT ''"),
                                    ("todos", "moved", "TEXT NOT NULL DEFAULT ''"),
                                    ("todos", "moves", "INTEGER NOT NULL DEFAULT 0"),
                                    ("meals", "had", "TEXT NOT NULL DEFAULT ''"),
                                    ("habits", "opens", "TEXT NOT NULL DEFAULT ''"),
                                    ("habits", "nudge", "TEXT NOT NULL DEFAULT ''"),
                                    ("journal", "ask", "TEXT NOT NULL DEFAULT ''"),
                                    ("savings", "color", "TEXT NOT NULL DEFAULT ''"),
                                    ("savings", "fill", "TEXT NOT NULL DEFAULT 'liquid'"),
                                    ("savings", "ball", "INTEGER NOT NULL DEFAULT 0")):
            with self.db() as db:
                def missing():
                    return column not in {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}

                if missing():
                    db.execute("BEGIN IMMEDIATE")  # two requests can get here at once
                    if missing():
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        # The first version kept each linked calendar's file instead of its events.
        with self.db() as db:
            columns = {r["name"] for r in db.execute("PRAGMA table_info(links)")}
            if "events" in columns:
                return
            old = [dict(r) for r in db.execute("SELECT id, data FROM links")]
        kept = []
        for link in old:
            try:
                kept.append((json.dumps(self._expand(link["data"])) if link["data"] else None, link["id"]))
            except Exception:
                kept.append((None, link["id"]))
        with self.db() as db:
            db.execute("ALTER TABLE links ADD COLUMN events TEXT")
            db.executemany("UPDATE links SET events = ?, data = NULL, tried = 0 WHERE id = ?", kept)

    def db(self):
        return Connection(self.path, self.key)

    # Settings

    def settings(self) -> dict:
        if self._settings is None or not self.keep_settings:
            with self.db() as db:
                self._settings = DEFAULTS | {k: json.loads(v) for k, v in db.execute("SELECT key, value FROM settings")}
        return dict(self._settings)

    def save_settings(self, **values) -> None:
        if "live_template" in values:
            values["live_picked"] = clock.time()  # replaces what was picked on a display itself
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                           [(k, json.dumps(v)) for k, v in values.items()])
        self._settings = None

    def place_calendars(self, keys: list[str]) -> list[tuple[int, str]]:
        """Which of a theme's colors each calendar gets, and the one picked instead, or empty. Holidays are last.

        A calendar keeps its place when others come and go, and a new one gets the first that's free."""
        s = self.settings()
        slots, picked = s["calendar_slots"], s["calendar_colors"]
        others = keys[1:-1]  # their own is always first
        if set(slots) != set(others):
            slots = {k: n for k, n in slots.items() if k in others}
            for key in others:
                if key not in slots:
                    slots[key] = next(n for n in range(1, len(others) + 1) if n not in slots.values())
            # The number of a removed link can be used again, and shouldn't bring its color or emoji back.
            picked = {k: c for k, c in picked.items() if k in keys or not k.startswith("link")}
            emoji = {k: e for k, e in s["calendar_emoji"].items() if k in keys or not k.startswith("link")}
            self.save_settings(calendar_slots=slots, calendar_colors=picked, calendar_emoji=emoji)
        return [(slot, picked.get(k, "")) for k, slot in zip(keys, (0, *(slots[k] for k in others), holidays.CALENDAR))]

    # Our own events

    def save_event(self, values: dict, event_id: int | None = None) -> int:
        """Add an event, or change the one with this number. Returns its number."""
        cols = ("title", "location", "first_day", "last_day", "start_time", "end_time", "repeat", "until", "step", "pattern")
        values = {"step": 1, "pattern": ""} | values
        if "reminder" in values:  # otherwise a reminder stays one
            cols += ("reminder", "alert")
            values = {"alert": 0} | values
        if "who" in values:  # the same goes for who it's for
            cols += ("who",)
        row = [values.get(c) for c in cols]
        with self.db() as db:
            if event_id is None:
                if db.execute("SELECT COUNT(*) FROM events").fetchone()[0] >= MAX_EVENTS:
                    raise ValueError(f"That's the most events one calendar can hold ({MAX_EVENTS}).")
                return db.execute(f"INSERT INTO events ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", row).lastrowid
            changed = db.execute(f"UPDATE events SET {', '.join(c + ' = ?' for c in cols)} WHERE id = ?", (*row, event_id))
            if not changed.rowcount:  # on a shared calendar, someone else can get there first
                raise ValueError(GONE)
            return event_id

    def delete_event(self, event_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM events WHERE id = ?", (event_id,))
            db.execute("DELETE FROM trips WHERE event = ?", (str(event_id),))  # the number can be used again

    def own_row(self, event_id: int) -> dict:
        with self.db() as db:
            row = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not row:
            raise ValueError(GONE)
        return dict(row)

    def own_rows(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM events")]

    def own_events(self, start: date, end: date, once: bool = False) -> list[tuple[Event, dict]]:
        """Events with their rows. `once` leaves out the ones that repeat."""
        found = []
        first, last = start.isoformat(), end.isoformat()
        for r in self.own_rows():
            if r["repeat"] == "none" and not (r["last_day"] >= first and r["first_day"] < last) or once and r["repeat"] != "none":
                continue
            length = date.fromisoformat(r["last_day"]) - date.fromisoformat(r["first_day"])
            found += [(self.as_event(r, day), r) for day in days_of(r, start - length, end)]
        return found

    def mark(self) -> str:
        """Changes along with anything here that server.all_past goes through. Much quicker than going through it."""
        found = hashlib.sha256()
        with self.db() as db:
            for sql in ("SELECT * FROM events", "SELECT * FROM big_days", "SELECT title, first_day, last_day, shown FROM trip_plans",
                        "SELECT id, events FROM links", "SELECT id, shown, writable, events FROM google_calendars"):
                found.update(repr([tuple(r) for r in db.execute(sql + " ORDER BY id")]).encode())
        return found.hexdigest()

    @staticmethod
    def as_event(r: dict, day: date) -> Event:
        """A row as the event that starts on this day."""
        last = day + (date.fromisoformat(r["last_day"]) - date.fromisoformat(r["first_day"]))
        if r["start_time"]:
            s, e = datetime.combine(day, time.fromisoformat(r["start_time"])), datetime.combine(last, time.fromisoformat(r["end_time"]))
        else:
            s, e = datetime.combine(day, time()), datetime.combine(last + timedelta(1), time())
        return Event(r["title"], s, e, not r["start_time"], r["location"], 0,
                     bool(r["reminder"]) and r["repeat"] == "daily" and r["step"] == 1, trip=str(r["id"]))

    # Travel times, as in trips.py

    def trips(self, account_id: int) -> dict[str, int]:
        """Someone's minutes of travel, by what each is saved under."""
        with self.db() as db:
            return {r["event"]: r["minutes"] for r in db.execute("SELECT event, minutes FROM trips WHERE account = ?", (account_id,))}

    def travelers(self, event_id: int) -> dict[int, int]:
        """Everyone's minutes for one of our own events."""
        with self.db() as db:
            return {r["account"]: r["minutes"] for r in db.execute("SELECT account, minutes FROM trips WHERE event = ?", (str(event_id),))}

    def save_trip(self, trip: str, account_id: int, minutes: int) -> None:
        """0 minutes forgets it."""
        with self.db() as db:
            db.execute("DELETE FROM trips WHERE event = ? AND account = ?", (trip, account_id))
            if minutes:
                db.execute("INSERT INTO trips VALUES (?, ?, ?)", (trip, account_id, minutes))
                if db.execute("SELECT COUNT(*) FROM trips WHERE account = ?", (account_id,)).fetchone()[0] > trips.MOST:
                    raise ValueError(f"That's the most travel times one calendar can hold ({trips.MOST}).")

    def forget_trips(self, account_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM trips WHERE account = ?", (account_id,))

    # Big days and holidays

    def big_days(self) -> list[dict]:
        with self.db() as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM big_days ORDER BY year, month, day, name")]
        return [r | {"title": say(BIG_DAYS[r["kind"]][0]).format(r["name"])} for r in rows]

    def add_big_days(self, rows: list[tuple[str, str, int, int, int, int]]) -> None:
        """Kind, name, year (0 for every year), month, day and first year (0 if unknown) of each.

        One that's already saved isn't added twice, but gets the first year if there is one."""
        with self.db() as db:
            db.executemany("""INSERT INTO big_days (kind, name, year, month, day, since) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT DO UPDATE SET since = excluded.since WHERE excluded.since""", rows)
            if db.execute("SELECT COUNT(*) FROM big_days").fetchone()[0] > MAX_BIG_DAYS:
                raise ValueError(f"That's the most big days one calendar can hold ({MAX_BIG_DAYS}).")

    @staticmethod
    def big_day_dates(b: dict, start: date, end: date):
        """When a big day is in [start, end), and its title each time."""
        # Counted from a leap year, so February 29 is kept, and shown on the 28th in other years.
        first = date(b["year"] or b["since"] or 1904, b["month"], b["day"])
        for day in occurrences(first, "none" if b["year"] else "yearly", start, end):
            yield day, counted(b, day.year - b["since"]) if b["since"] else b["title"]

    def countdowns(self, today: date, trips: list[tuple[int, str]] = (), most: int = 3) -> list[tuple[str, int]]:
        """The next big days and trips and how many days away they are, soonest first. `trips` are from TripPlans.countdowns.

        Ones that happen once count down for a year, and the ones that come back for the last 60 days.
        The next one that happens once always has a spot, however many birthdays come before it."""
        found = [(days, title, True) for days, title in trips]
        for b in self.big_days():
            ahead = timedelta(366 if b["year"] else 61)
            for day, title in self.big_day_dates(b, today + timedelta(1), today + ahead):
                found.append(((day - today).days, title, bool(b["year"])))
        found.sort()
        shown = found[:most]
        once = next((f for f in found if f[2]), None)
        if once and once not in shown:
            shown[-1] = once
        return [(title, days) for days, title, _ in shown]

    def change_big_day(self, big_day_id: int, row: tuple[str, str, int, int, int, int]) -> None:
        try:
            with self.db() as db:
                db.execute("""UPDATE big_days SET kind = ?, name = ?, year = ?, month = ?, day = ?, since = ?
                    WHERE id = ?""", (*row, big_day_id))
        except sqlite3.IntegrityError:
            raise ValueError("That one is already saved.") from None

    def delete_big_day(self, big_day_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM big_days WHERE id = ?", (big_day_id,))
            db.execute("DELETE FROM gifts WHERE big_day = ?", (big_day_id,))  # the next big day can get the same number

    def big_day_events(self, start: date, end: date, once: bool = False) -> list[Event]:
        """`once` leaves out the ones that come back every year."""
        events = []
        for b in self.big_days():
            if once and not b["year"]:
                continue
            for day, title in self.big_day_dates(b, start, end):
                midnight = datetime.combine(day, time())
                events.append(Event(title, midnight, midnight + timedelta(1), True))
        return events

    def holiday_events(self, start: date, end: date) -> list[Event]:
        return holidays.between(self.settings()["holidays"], start, end)

    def dress(self, day: date) -> looks.Dress | None:
        """How the calendar dresses up for this day's holidays and big days, if it should."""
        s = self.settings()
        if not s["dress_up"]:
            return None
        found = [(b["kind"], b["name"]) for b in self.big_days() if any(self.big_day_dates(b, day, day + timedelta(1)))]
        if s["birthday"] and "birthday" not in dict(found):  # their own, which has no name with it
            month, born = map(int, s["birthday"].split("-"))
            if any(occurrences(date(1904, month, born), "yearly", day, day + timedelta(1))):
                found.append(("birthday", ""))
        return looks.for_day(day, s["holidays"], found)

    def shows(self, widget: str) -> bool:
        """Whether a widget is on, on either type of display."""
        s = self.settings()
        return any(widget == k for live in (False, True) for k, _ in widgets.picks(s, live)["on"])

    def wants_readings(self) -> bool:
        return bool(self.settings()["birthday"]) and self.shows("zodiac")

    # Weather. A forecast is kept with the place it's for, so one for an old place is never shown.

    def _forecast(self, key: str, place: dict | None) -> dict | None:
        saved = self.settings().get(key)
        return saved if place and saved and saved["place"] == [place["lat"], place["lon"]] else None

    def refresh_weather(self) -> None:
        """Get a new forecast if it's time. A failed try keeps the last one."""
        s = self.settings()
        place = s["weather_place"]
        if not (place and (self.shows("weather") or s["morning"] != "off")):
            return
        last = self._forecast("forecast", place) or {"fetched": 0, "tried": 0, "days": {}}
        now = clock.time()
        if now - last["fetched"] < weather.EVERY or now - last["tried"] < weather.RETRY:
            return
        try:
            new = {"fetched": now, "days": weather.fetch(place)}
        except Exception:
            new = {"fetched": last["fetched"], "days": last["days"]}
        if self.settings()["weather_place"] != place:  # changed or removed while we waited
            return
        self.save_settings(forecast=new | {"tried": now, "place": [place["lat"], place["lon"]]})

    def weather(self, now: datetime, steady: bool = False, keep: bool = False) -> dict[date, weather.Weather]:
        """The forecast to draw, or nothing.

        `steady` is for e-ink, where every change costs a redraw. It moves to a newer forecast only
        twice a day: with the date, when the picture changes anyway, and once after noon. `keep`
        remembers that forecast, and is for the screen itself rather than previews."""
        s = self.settings()
        found = self._forecast("forecast", s["weather_place"])
        if steady:
            part = f"{now:%Y-%m-%d} {'am' if now.hour < 12 else 'pm'}"
            held = self._forecast("forecast_shown", s["weather_place"])
            if held and held["part"] == part:
                found = held
            elif keep and found and found["days"]:
                self.save_settings(forecast_shown=found | {"part": part})
        if not found or clock.time() - found["fetched"] > weather.OLDEST:
            return {}
        return weather.read(found["days"], s["weather_units"])

    # Linked calendars

    def links(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM links ORDER BY id")]

    def add_link(self, name: str, url: str) -> int:
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM links").fetchone()[0] >= MAX_LINKS:
                raise ValueError(f"You can link up to {MAX_LINKS} calendars.")
            return db.execute("INSERT INTO links (name, url) VALUES (?, ?)", (name, url)).lastrowid

    def delete_link(self, link_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM links WHERE id = ?", (link_id,))
            db.execute("DELETE FROM trips WHERE event LIKE ?", (f"l{link_id}:%",))

    def _expand(self, data: bytes) -> list:
        return expand_safely(data, date.today() - BACK, date.today() + AHEAD)

    def refresh(self, max_age: float = 0) -> None:
        """Download linked calendars again. A failed download keeps the last good copy."""
        for link in self.links():
            if clock.time() - link["tried"] < max_age:
                continue
            try:
                events = json.dumps(self._expand(download(link["url"])))
                values = (events, clock.time(), clock.time(), None)
            except Exception as error:
                # Never keep the message itself: it can contain the private link.
                reason = f"error {error.code}" if hasattr(error, "code") else type(error).__name__
                values = (link["events"], link["fetched"], clock.time(), reason)
            with self.db() as db:
                db.execute("UPDATE links SET events = ?, fetched = ?, tried = ?, error = ? WHERE id = ? AND url = ?",
                           (*values, link["id"], link["url"]))  # a new link can get the number of one removed just now

    def linked_events(self, start: date, end: date, tz) -> list[Event]:
        events = []
        for i, link in enumerate(self.links(), 1):
            if link["events"]:
                events += to_events(json.loads(link["events"]), start, end, tz, i, partial(trips.in_link, link["id"]))
        return events


class Connection:
    """Open, commit and close around a `with` block."""

    def __init__(self, path, key):
        self.path, self.key = path, key

    def __enter__(self):
        self.conn = vault.connect(self.path, self.key)
        self.conn.row_factory = sqlite3.Row
        return self.conn

    def __exit__(self, kind, *_):
        with closing(self.conn):
            if kind is None:
                self.conn.commit()
