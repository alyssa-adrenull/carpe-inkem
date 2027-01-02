"""Calendars that several accounts add to together.

Each one keeps its events in its own folder, shared/<id>/. Who is in it is saved with the accounts.
People are invited by user name, and nothing shows up for them until they say yes.
"""
from __future__ import annotations

import shutil
import time as clock
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .forms import UNKNOWN_ZONE, known_zone
from .model import Event
from .store import Store

MAX_CALENDARS, MAX_PEOPLE = 20, 50


def moved(event: Event, here: ZoneInfo, there: ZoneInfo) -> Event:
    """The same moment on a clock in another time zone. All-day events stay on their day."""
    if event.all_day or here.key == there.key:
        return event
    start, end = (t.replace(tzinfo=here).astimezone(there).replace(tzinfo=None) for t in (event.start, event.end))
    return replace(event, start=start, end=end)


class Shared:
    def __init__(self, accounts):
        self.db, self.key, self.folder = accounts.db, accounts.key, accounts.folder / "shared"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS shared (  -- event times are in its own time zone
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                    manager INTEGER NOT NULL, timezone TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS members (  -- joined is 0 until they accept
                    calendar INTEGER NOT NULL, account INTEGER NOT NULL, joined REAL NOT NULL DEFAULT 0,
                    shows TEXT NOT NULL DEFAULT '',  -- one of family.SHOWS
                    PRIMARY KEY (calendar, account));
                CREATE TABLE IF NOT EXISTS relatives (  -- names in the family view of people without an account
                    id INTEGER PRIMARY KEY AUTOINCREMENT, calendar INTEGER NOT NULL, name TEXT NOT NULL);
            """)
            if "shows" not in {r["name"] for r in db.execute("PRAGMA table_info(members)")}:
                db.execute("ALTER TABLE members ADD COLUMN shows TEXT NOT NULL DEFAULT ''")

    def home(self, calendar_id: int) -> Path:
        return self.folder / str(calendar_id)

    def store(self, calendar: dict) -> Store:
        return Store(self.home(calendar["id"]), self.key)

    def of(self, account_id: int, joined: bool = True) -> list[dict]:
        """The calendars someone is in, or the ones they're invited to."""
        with self.db() as db:
            return [dict(r) for r in db.execute(f"""
                SELECT shared.*, accounts.name AS manager_name FROM shared
                JOIN members ON members.calendar = shared.id AND members.account = ?
                JOIN accounts ON accounts.id = shared.manager
                WHERE members.joined {'>' if joined else '='} 0 ORDER BY shared.id""", (account_id,))]

    def people(self, calendar: dict) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("""
                SELECT accounts.id, accounts.name, members.joined FROM members JOIN accounts ON accounts.id = members.account
                WHERE members.calendar = ? ORDER BY members.joined = 0, members.joined, accounts.name""", (calendar["id"],))]

    def events(self, calendar: dict, start: date, end: date, zone: ZoneInfo, once: bool = False) -> list[tuple[Event, dict]]:
        """Events in [start, end) on the reader's clock, with the rows they came from. Shifts and lessons are in it too, unless it's `once`."""
        here = ZoneInfo(calendar["timezone"])
        first, last = datetime.combine(start, datetime.min.time()), datetime.combine(end, datetime.min.time())
        store = self.store(calendar)
        found = store.own_events(start - timedelta(1), end + timedelta(1), once)
        if not once:
            found += store.schedules.events(start - timedelta(1), end + timedelta(1))
        found = [(moved(e, here, zone), row | {"cal": calendar["id"]}) for e, row in found]
        return [(e, row) for e, row in found if e.start < last and (e.end > first or e.start >= first)]

    # Changes

    def _check(self, name: str, timezone: str) -> tuple[str, str]:
        name = name.strip()[:60]
        if not name:
            raise ValueError("Give the calendar a name.")
        if not known_zone(timezone):
            raise ValueError(UNKNOWN_ZONE)
        return name, timezone

    def create(self, account: dict, name: str, timezone: str) -> int:
        name, timezone = self._check(name, timezone or "UTC")
        with self.db() as db:
            made = db.execute("INSERT INTO shared (name, manager, timezone) VALUES (?, ?, ?)",
                              (name, account["id"], timezone)).lastrowid
            db.execute("INSERT INTO members (calendar, account, joined) VALUES (?, ?, ?)", (made, account["id"], clock.time()))
            self._room(db, account["id"])
            self.home(made).mkdir(parents=True, exist_ok=True, mode=0o700)
        return made

    def _room(self, db, account_id: int) -> None:
        if db.execute("SELECT COUNT(*) FROM members WHERE account = ? AND joined > 0", (account_id,)).fetchone()[0] > MAX_CALENDARS:
            raise ValueError(f"You can be in up to {MAX_CALENDARS} shared calendars.")

    def change(self, calendar: dict, name: str, timezone: str) -> None:
        with self.db() as db:
            db.execute("UPDATE shared SET name = ?, timezone = ? WHERE id = ?", (*self._check(name, timezone), calendar["id"]))

    def invite(self, calendar: dict, name: str) -> str:
        name = name.strip().lower()
        with self.db() as db:
            person = db.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()
            if not person:
                raise ValueError("Nobody here has that user name. They need an account on this site first.")
            if not db.execute("INSERT OR IGNORE INTO members (calendar, account) VALUES (?, ?)",
                              (calendar["id"], person["id"])).rowcount:
                raise ValueError(f"{name} is already in {calendar['name']} or invited to it.")
            if db.execute("SELECT COUNT(*) FROM members WHERE calendar = ?", (calendar["id"],)).fetchone()[0] > MAX_PEOPLE:
                raise ValueError(f"A shared calendar can have up to {MAX_PEOPLE} people.")
        return name

    def accept(self, calendar_id: int, account_id: int) -> None:
        with self.db() as db:
            db.execute("UPDATE members SET joined = ? WHERE calendar = ? AND account = ? AND joined = 0",
                       (clock.time(), calendar_id, account_id))
            self._room(db, account_id)

    def leave(self, calendar_id: int, account_id: int) -> None:
        """Take someone out, or say no for them. Someone else takes over from a manager who
        leaves, and a calendar with nobody left in it is deleted."""
        with self.db() as db:
            db.execute("DELETE FROM members WHERE calendar = ? AND account = ?", (calendar_id, account_id))
            left = db.execute("SELECT account FROM members WHERE calendar = ? AND joined > 0 ORDER BY joined", (calendar_id,)).fetchone()
            if left:
                db.execute("UPDATE shared SET manager = ? WHERE id = ? AND manager = ?", (left["account"], calendar_id, account_id))
        if not left:
            self.delete(calendar_id)
        elif self.home(calendar_id).exists():
            store = Store(self.home(calendar_id), self.key)
            store.forget_trips(account_id)
            store.care.forget(account_id)

    def delete(self, calendar_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM members WHERE calendar = ?", (calendar_id,))
            db.execute("DELETE FROM relatives WHERE calendar = ?", (calendar_id,))
            db.execute("DELETE FROM shared WHERE id = ?", (calendar_id,))
        shutil.rmtree(self.home(calendar_id), ignore_errors=True)

    def forget(self, account_id: int) -> None:
        for joined in (True, False):
            for calendar in self.of(account_id, joined):
                self.leave(calendar["id"], account_id)
