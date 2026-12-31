"""Invites to an event, which people answer from a link without an account.

An invite and its replies are kept beside the event, in the same database, and go when the event does. The accounts
only keep which calendar each link leads to, so a link that's left over finds nothing.
"""
from __future__ import annotations

import hashlib
import secrets
import time as clock
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import icalendar

from .store import GONE, Store

ANSWERS = {"yes": "I'm coming", "maybe": "Maybe", "no": "Can't make it"}
MAX_REPLIES, MAX_PEOPLE = 200, 20  # for one invite, and in one reply
KEPT_DAYS = 30  # after the event, until the invite and its replies are deleted
FULL = "This invite can't take any more replies. Tell whoever sent it to you."


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def ends(event: dict, zone: ZoneInfo) -> datetime:
    last = date.fromisoformat(event["last_day"])
    if event["end_time"]:
        return datetime.combine(last, time.fromisoformat(event["end_time"]), zone)
    return datetime.combine(last + timedelta(1), time(), zone)


def is_over(event: dict, zone: ZoneInfo) -> bool:
    # Compared as moments. Two times in the same zone would be compared by what the clock says.
    return ends(event, zone).timestamp() <= clock.time()


def check_event(event: dict, zone: ZoneInfo) -> None:
    """Raises ValueError if people can't be invited to it."""
    if event["reminder"]:
        raise ValueError("Reminders are only for you, so they can't have an invite. Add it as an event instead.")
    if event["repeat"] != "none":
        raise ValueError("Invites are for events that happen once. Add this one as an event of its own to invite people.")
    if is_over(event, zone):
        raise ValueError("That event is already over.")


def read_reply(f) -> dict:
    name = " ".join(f.get("name", "").split())[:60]
    if not name:
        raise ValueError("Add your name, so they know who's replying.")
    answer, people = f.get("answer"), f.get("people", "").strip() or "1"
    if answer not in ANSWERS:
        raise ValueError("Pick whether you're coming.")
    if answer == "no":
        people = "1"
    if not (people.isascii() and people.isdecimal() and 1 <= int(people) <= MAX_PEOPLE):
        raise ValueError(f"Between 1 and {MAX_PEOPLE} people can come on one reply.")
    return {"name": name, "answer": answer, "people": int(people), "words": f.get("words", "").strip()[:300]}


def calendar_file(party: dict, link: str) -> bytes:
    """The event for a guest's own calendar."""
    event, made = icalendar.Event(), icalendar.Calendar()
    row, zone = party["event"], party["zone"]
    first, last = date.fromisoformat(row["first_day"]), date.fromisoformat(row["last_day"])
    if row["start_time"]:
        start, end = (datetime.combine(d, time.fromisoformat(t), zone).astimezone(ZoneInfo("UTC"))
                      for d, t in ((first, row["start_time"]), (last, row["end_time"])))
    else:
        start, end = first, last + timedelta(1)
    event.add("uid", f"{_hash(party['token'])[:32]}@carpeinkem")
    event.add("dtstamp", datetime.now(ZoneInfo("UTC")))
    event.add("dtstart", start)
    event.add("dtend", end)
    event.add("summary", row["title"])
    if row["location"]:
        event.add("location", row["location"])
    event.add("description", "\n\n".join(filter(None, (party["note"], link))))
    made.add("prodid", "-//Carpe Inkem//EN")
    made.add("version", "2.0")
    made.add_component(event)
    return made.to_ical()


class Parties:
    def __init__(self, accounts):
        self.accounts, self.db = accounts, accounts.db
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS party_links (  -- calendar is a shared one, or 0 for the account's own
                token TEXT PRIMARY KEY, calendar INTEGER NOT NULL, account INTEGER NOT NULL)""")

    def _home(self, calendar: int, account: int) -> tuple[Store, ZoneInfo] | None:
        """Where a link leads, if that's still there."""
        if calendar:
            with self.db() as db:
                shared = db.execute("SELECT id, timezone FROM shared WHERE id = ?", (calendar,)).fetchone()
            return (self.accounts.shared.store(dict(shared)), ZoneInfo(shared["timezone"])) if shared else None
        owner = self.accounts.get(account)
        if not owner:
            return None
        store = self.accounts.store(owner)
        return store, ZoneInfo(store.settings()["timezone"] or "UTC")

    def of_event(self, store: Store, event_id: int, zone: ZoneInfo, shared: bool) -> dict | None:
        """The invite to an event, with everything its pages show."""
        with store.db() as db:
            party = db.execute("SELECT * FROM parties WHERE event = ?", (event_id,)).fetchone()
            event = db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        if not party or not event:
            return None
        event = dict(event)
        return dict(party) | {"event": event, "store": store, "zone": zone, "shared": shared, "over": is_over(event, zone)}

    def find(self, token: str) -> dict | None:
        """The invite a link leads to."""
        with self.db() as db:
            link = db.execute("SELECT * FROM party_links WHERE token = ?", (token,)).fetchone()
        home = link and self._home(link["calendar"], link["account"])
        if not home:
            return None
        store, zone = home
        with store.db() as db:
            row = db.execute("SELECT event FROM parties WHERE token = ?", (token,)).fetchone()
        return self.of_event(store, row["event"], zone, bool(link["calendar"])) if row else None

    def summaries(self, store: Store, shared: list[dict]) -> list[dict]:
        """How each invite on these calendars is doing, for the calendar page."""
        found = []
        for cal, one in [("", store), *((c["id"], self.accounts.shared.store(c)) for c in shared)]:
            with one.db() as db:
                found += [dict(r) | {"cal": cal} for r in db.execute("""
                    SELECT events.id, events.title, COUNT(guests.id) AS replies, COALESCE(SUM(guests.seen = 0), 0) AS new,
                        COALESCE(SUM(CASE WHEN guests.answer = 'yes' THEN guests.people END), 0) AS coming
                    FROM parties JOIN events ON events.id = parties.event LEFT JOIN guests ON guests.event = parties.event
                    GROUP BY parties.event ORDER BY events.first_day""")]
        return found

    # Changes

    def save(self, store: Store, event_id: int, calendar: int, account: int, host: str, note: str, hours: int) -> None:
        """Make an invite, or change what it says. Its link stays the same."""
        host = " ".join(host.split())[:60]
        if not host:
            raise ValueError("Say who the invite is from.")
        with store.db() as db:
            made = db.execute("""INSERT INTO parties (event, token, host, note, clock) SELECT id, ?, ?, ?, ? FROM events WHERE id = ?
                ON CONFLICT (event) DO UPDATE SET host = excluded.host, note = excluded.note""",
                              (secrets.token_urlsafe(18), host, note.strip()[:1000], hours, event_id)).rowcount
            if not made:
                raise ValueError(GONE)
            token = db.execute("SELECT token FROM parties WHERE event = ?", (event_id,)).fetchone()["token"]
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO party_links VALUES (?, ?, ?)", (token, calendar, 0 if calendar else account))

    def end(self, store: Store, event_id: int) -> None:
        """Turn an invite off, and delete its replies."""
        with store.db() as db:
            row = db.execute("SELECT token FROM parties WHERE event = ?", (event_id,)).fetchone()
            db.execute("DELETE FROM guests WHERE event = ?", (event_id,))
            db.execute("DELETE FROM parties WHERE event = ?", (event_id,))
        if row:
            with self.db() as db:
                db.execute("DELETE FROM party_links WHERE token = ?", (row["token"],))

    @staticmethod
    def has(store: Store, event_id: int) -> bool:
        with store.db() as db:
            return bool(db.execute("SELECT 1 FROM parties WHERE event = ?", (event_id,)).fetchone())

    def move(self, source: Store, event_id: int, target: Store, new_id: int, calendar: int, account: int) -> None:
        """Take the invite along to the calendar its event is moving to, so the link that was sent out keeps working."""
        with source.db() as db:
            party = db.execute("SELECT token, host, note, clock FROM parties WHERE event = ?", (event_id,)).fetchone()
            guests = db.execute("SELECT token, name, answer, people, words, at, seen FROM guests WHERE event = ? ORDER BY id", (event_id,)).fetchall()
        if not party:
            return
        with target.db() as db:
            db.execute("INSERT INTO parties (event, token, host, note, clock) VALUES (?, ?, ?, ?, ?)", (new_id, *party))
            db.executemany("INSERT INTO guests (event, token, name, answer, people, words, at, seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           [(new_id, *g) for g in guests])
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO party_links VALUES (?, ?, ?)", (party["token"], calendar, 0 if calendar else account))

    def tidy(self) -> None:
        """Delete invites a while after their event, and links that lead nowhere."""
        with self.db() as db:
            links = db.execute("SELECT * FROM party_links").fetchall()
        for link in links:
            try:
                party = self.find(link["token"])
                if not party:
                    with self.db() as db:
                        db.execute("DELETE FROM party_links WHERE token = ?", (link["token"],))
                elif ends(party["event"], party["zone"]).timestamp() < clock.time() - KEPT_DAYS * 86400:
                    self.end(party["store"], party["event"]["id"])
            except Exception as error:  # such as an account deleted a moment ago
                print(f"carpeinkem: {type(error).__name__} while tidying up an invite")

    # Replies. A guest's browser keeps a token in a cookie, so they can change theirs.

    @staticmethod
    def replies(party: dict) -> list[dict]:
        """In the order of ANSWERS, for the people who have the event. Marks them as seen."""
        with party["store"].db() as db:
            found = [dict(r) for r in db.execute("SELECT * FROM guests WHERE event = ? ORDER BY at", (party["event"]["id"],))]
            if any(not r["seen"] for r in found):
                db.execute("UPDATE guests SET seen = 1 WHERE event = ? AND at <= ?", (party["event"]["id"], found[-1]["at"]))
        return sorted(found, key=lambda r: list(ANSWERS).index(r["answer"]))

    @staticmethod
    def reply_of(party: dict, guest: str) -> dict | None:
        with party["store"].db() as db:
            row = db.execute("SELECT * FROM guests WHERE event = ? AND token = ?", (party["event"]["id"], _hash(guest))).fetchone()
        return dict(row) if row else None

    @staticmethod
    def reply(party: dict, guest: str, values: dict) -> str:
        """Save a reply, or change the one this guest sent before. Returns the guest's token."""
        event_id, row = party["event"]["id"], (values["name"], values["answer"], values["people"], values["words"], clock.time())
        with party["store"].db() as db:
            db.execute("BEGIN IMMEDIATE")  # so the count is right, and the invite can't go away halfway
            if not db.execute("SELECT 1 FROM parties WHERE token = ?", (party["token"],)).fetchone():
                raise ValueError("This invite was just turned off.")
            if guest and db.execute("UPDATE guests SET name = ?, answer = ?, people = ?, words = ?, at = ?, seen = 0 WHERE event = ? AND token = ?",
                                    (*row, event_id, _hash(guest))).rowcount:
                return guest
            if db.execute("SELECT COUNT(*) FROM guests WHERE event = ?", (event_id,)).fetchone()[0] >= MAX_REPLIES:
                raise ValueError(FULL)
            guest = secrets.token_urlsafe(18)
            db.execute("INSERT INTO guests (name, answer, people, words, at, event, token) VALUES (?, ?, ?, ?, ?, ?, ?)", (*row, event_id, _hash(guest)))
        return guest

    @staticmethod
    def take_back(party: dict, guest: str) -> None:
        with party["store"].db() as db:
            db.execute("DELETE FROM guests WHERE event = ? AND token = ?", (party["event"]["id"], _hash(guest)))

    @staticmethod
    def remove_reply(store: Store, event_id: int, reply_id: int) -> None:
        with store.db() as db:
            db.execute("DELETE FROM guests WHERE event = ? AND id = ?", (event_id, reply_id))
