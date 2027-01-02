"""Who can sign in. Each account's calendar lives in its own folder, users/<id>/.

New people join with an invite link that works once. To set a new password from
the server itself: `python -m carpeinkem.accounts NAME`. With `--two-step-off`, it turns off
two-step sign-in for them instead.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import sys
import time as clock
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from werkzeug.security import check_password_hash, generate_password_hash

from . import push, screens, vault, zodiac
from .family import Family
from .mail import clean
from .model import Event
from .countdowns import Countdowns
from .parties import Parties
from .saved_looks import SentLooks
from .shared import Shared
from .store import Connection, Store
from .twostep import TwoStep
from .vault import sqlite3  # the kind that encrypts

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{1,29}")
MIN_PASSWORD = 10
INVITE_DAYS, RESET_DAYS = 7, 1
EMAILED_HOURS = 1  # how long a link or code sent by email works
MAX_CODE_TRIES = 5
MAX_PHONES = 10  # per account
NEW = {"tour": True, "setup": True, "simple": True}  # settings that new people start with, and nobody from before
USED = "That link has been used or has expired."
# Checked when there's no such user, so a wrong name takes as long as a wrong password.
_NOBODY = generate_password_hash(secrets.token_urlsafe())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, folder: Path, first_password: str = "", first_name: str = "owner"):
        self.folder, self.google = folder, None  # a google.Client, once the site has one
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "accounts.db"
        self.key = vault.load_key(folder)
        if count := vault.encrypt(folder, self.key):  # from before the site did this
            print(f"carpeinkem: encrypted {count} saved databases")
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
                    owner INTEGER NOT NULL DEFAULT 0, screen_key TEXT NOT NULL UNIQUE, joined REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS invites (
                    token TEXT PRIMARY KEY, account INTEGER REFERENCES accounts(id), expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS phones (  -- phones and browsers that get alerts
                    id INTEGER PRIMARY KEY AUTOINCREMENT, account INTEGER NOT NULL REFERENCES accounts(id),
                    token TEXT NOT NULL UNIQUE, endpoint TEXT NOT NULL UNIQUE, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
                    site TEXT NOT NULL, name TEXT NOT NULL, added REAL NOT NULL,
                    checked REAL NOT NULL);  -- alerts due up to then are dealt with
                CREATE TABLE IF NOT EXISTS emails (  -- for password resets, only if someone adds one
                    account INTEGER PRIMARY KEY REFERENCES accounts(id), email TEXT NOT NULL DEFAULT '',
                    pending TEXT NOT NULL DEFAULT '', code TEXT NOT NULL DEFAULT '',  -- not used until the code is typed in
                    expires REAL NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('session_key', ?)", (secrets.token_urlsafe(32),))
            db.execute("INSERT OR IGNORE INTO meta VALUES ('push_key', ?)", (push.new_key(),))
        self.path.chmod(0o600)
        self.shared, self.family = Shared(self), Family(self)
        self.parties = Parties(self)
        self.countdowns = Countdowns(self)
        self.sent_looks = SentLooks(self.db)
        self.two_step = TwoStep(self.db)
        self.screens = screens.Screens(self.db)
        if not self.all():
            self._first_account(first_name, first_password)

    def db(self):
        return Connection(self.path, self.key)

    def _first_account(self, name: str, password: str) -> None:
        if not password:
            raise ValueError("Set CARPEINKEM_PASSWORD to the first account's password")
        # The first version had one shared calendar. It becomes the owner's.
        earlier, key = self.folder / "carpeinkem.db", None
        home = self.folder / "users" / "1"
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        if earlier.exists():
            part = home / "moving.db"
            part.unlink(missing_ok=True)
            shutil.copyfile(earlier, part)
            with Connection(part, self.key) as new:
                row = new.execute("SELECT value FROM settings WHERE key = 'screen_key'").fetchone()
                key = row and row[0].strip('"')
                new.execute("DELETE FROM settings WHERE key IN ('screen_key', 'session_key')")
            os.replace(part, home / "carpeinkem.db")
        with self.db() as db:
            owner = self._insert(db, name, generate_password_hash(password), owner=True, key=key)
        if earlier.exists():
            earlier.rename(self.folder / "before-accounts.db")
        else:
            self.store(self.get(owner)).save_settings(**NEW)

    def _insert(self, db, name: str, password_hash: str, owner: bool = False, key: str | None = None) -> int:
        return db.execute(
            "INSERT INTO accounts (name, password, owner, screen_key, joined) VALUES (?, ?, ?, ?, ?)",
            (name, password_hash, owner, key or screens.no_shared_key(), clock.time())).lastrowid

    def _meta(self, key: str) -> str:
        with self.db() as db:
            return db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()[0]

    def session_key(self) -> str:
        return self._meta("session_key")

    def push_key(self) -> str:
        """Private. Phones only accept alerts signed with it, so a new one would turn everyone's off."""
        return self._meta("push_key")

    # Who runs the site, for the terms and privacy pages. Empty until the owner fills it in.

    def about(self) -> dict[str, str]:
        with self.db() as db:
            saved = dict(db.execute("SELECT key, value FROM meta WHERE key IN ('about_name', 'about_contact')").fetchall())
        return {"name": saved.get("about_name", ""), "contact": saved.get("about_contact", "")}

    def set_about(self, name: str, contact: str) -> None:
        name, contact = " ".join(name.split())[:80], contact.strip()
        if contact:
            clean(contact)
        with self.db() as db:
            db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", [("about_name", name), ("about_contact", contact)])

    # Zodiac readings, the same ones for everyone.

    def readings(self) -> dict:
        with self.db() as db:
            row = db.execute("SELECT value FROM meta WHERE key = 'readings'").fetchone()
        return json.loads(row["value"]) if row else {}

    def refresh_readings(self) -> None:
        new = zodiac.refresh(self.readings(), datetime.now(timezone.utc))
        if new:
            with self.db() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('readings', ?)", (json.dumps(new),))

    def all(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM accounts ORDER BY id")]

    def _one(self, column: str, value) -> dict | None:
        with self.db() as db:
            row = db.execute(f"SELECT * FROM accounts WHERE {column} = ?", (value,)).fetchone()
        return dict(row) if row else None

    def get(self, account_id) -> dict | None:
        return self._one("id", account_id)

    def by_shared_key(self, key: str) -> dict | None:
        """For screens from before each had a key of its own."""
        return self._one("screen_key", key) if key and not key.startswith(screens.OFF) else None

    def home(self, account: dict) -> Path:
        return self.folder / "users" / str(account["id"])

    def store(self, account: dict) -> Store:
        return Store(self.home(account), self.key)

    def events(self, store: Store, shared: list[dict], start: date, end: date, zone: ZoneInfo) -> list[tuple[Event, dict | None]]:
        """Everything on someone's calendar in [start, end), with the row it came from, or None when it can't be changed on the calendar page.
        `shared` are the shared calendars they're in."""
        found = store.own_events(start, end) + store.schedules.events(start, end)
        found += [(e, {"big_day": True}) for e in store.big_day_events(start, end)] + store.bills.events(start, end) + store.trip_plans.events(start, end)
        found += [(e, None) for e in store.holiday_events(start, end)]
        links = len(store.links())
        for i, calendar in enumerate(shared, links + 1):
            found += [(replace(e, calendar=i), row) for e, row in self.shared.events(calendar, start, end, zone)]
            there = self.shared.store(calendar)
            found += there.bills.events(start, end, i, calendar["id"]) + there.trip_plans.events(start, end, i, calendar["id"])
        if self.google:
            found += store.google.events(start, end, zone, links + len(shared) + 1)
        return found + [(e, None) for e in store.linked_events(start, end, zone)]

    def trips(self, account_id: int, store: Store, shared: list[dict]) -> dict[tuple[int, str], int]:
        """Someone's minutes of travel, by shared calendar (0 for everything else) and what each is saved under."""
        found = {(0, trip): minutes for trip, minutes in store.trips(account_id).items()}
        for c in shared:
            found |= {(c["id"], trip): minutes for trip, minutes in self.shared.store(c).trips(account_id).items()}
        return found

    def sign_in(self, name: str, password: str) -> dict | None:
        account = self._one("name", name.strip().lower())
        good = check_password_hash(account["password"] if account else _NOBODY, password)
        return account if account and good else None

    # Changes

    def check(self, name: str | None, password: str | None) -> None:
        if name is not None and not NAME.fullmatch(name):
            raise ValueError("A user name is 2 to 30 letters, numbers, dots, dashes or underscores.")
        if password is not None and not MIN_PASSWORD <= len(password) <= 200:
            raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters.")

    def rename(self, account_id: int, name: str) -> None:
        name = name.strip().lower()
        self.check(name, None)
        try:
            with self.db() as db:
                db.execute("UPDATE accounts SET name = ? WHERE id = ?", (name, account_id))
        except sqlite3.IntegrityError:
            raise ValueError("That user name is taken.") from None

    def set_password(self, account_id: int, password: str, keep_phone: str = "") -> None:
        """Signs out every other device, so alerts stop on those too."""
        self.check(None, password)
        self.sign_out_others(account_id, password, keep_phone)

    def sign_out_others(self, account_id: int, password: str, keep_phone: str = "") -> None:
        """Saves the password with a new hash, even if it's the same one. Sessions and links from before stop working."""
        with self.db() as db:
            db.execute("UPDATE accounts SET password = ? WHERE id = ?", (generate_password_hash(password), account_id))
            db.execute("DELETE FROM invites WHERE account = ?", (account_id,))
            db.execute("DELETE FROM phones WHERE account = ? AND token != ?", (account_id, keep_phone))

    def shared_key_off(self, account_id: int) -> None:
        with self.db() as db:
            db.execute("UPDATE accounts SET screen_key = ? WHERE id = ?", (screens.no_shared_key(), account_id))

    def remove(self, account: dict) -> None:
        if account["owner"]:
            raise ValueError("The owner's account can't be deleted.")
        self.shared.forget(account["id"])
        self.sent_looks.forget(account["id"])
        self.two_step.turn_off(account["id"])
        self.screens.forget(account["id"])
        with self.db() as db:
            db.execute("DELETE FROM invites WHERE account = ?", (account["id"],))
            db.execute("DELETE FROM phones WHERE account = ?", (account["id"],))
            db.execute("DELETE FROM emails WHERE account = ?", (account["id"],))
            db.execute("DELETE FROM accounts WHERE id = ? AND owner = 0", (account["id"],))
        shutil.rmtree(self.home(account), ignore_errors=True)

    # Email addresses, for password resets. One only counts once its owner has typed in the code
    # sent there, so a typo can't hand an account to a stranger.

    def email(self, account_id: int) -> dict[str, str]:
        with self.db() as db:
            row = db.execute("SELECT * FROM emails WHERE account = ?", (account_id,)).fetchone()
        if not row:
            return {"email": "", "pending": ""}
        waiting = row["expires"] > clock.time() and row["tries"] < MAX_CODE_TRIES
        return {"email": row["email"], "pending": row["pending"] if waiting else ""}

    def start_email(self, account_id: int, address: str) -> str:
        """The code to send there. The address saved before stays until it's typed in."""
        address, code = clean(address), f"{secrets.randbelow(10 ** 6):06}"
        with self.db() as db:
            db.execute("""INSERT INTO emails (account, pending, code, expires) VALUES (?, ?, ?, ?)
                ON CONFLICT (account) DO UPDATE SET pending = excluded.pending, code = excluded.code, expires = excluded.expires, tries = 0""",
                       (account_id, address, _hash(code), clock.time() + EMAILED_HOURS * 3600))
        return code

    def confirm_email(self, account_id: int, code: str) -> None:
        with self.db() as db:
            # Counted first, so many guesses at once can't slip past the limit.
            db.execute("UPDATE emails SET tries = tries + 1 WHERE account = ?", (account_id,))
            done = db.execute("""UPDATE emails SET email = pending, pending = '', code = '', expires = 0
                WHERE account = ? AND pending != '' AND code = ? AND expires > ? AND tries <= ?""",
                              (account_id, _hash("".join(code.split())), clock.time(), MAX_CODE_TRIES)).rowcount
            if done:  # links sent to an earlier address stop working
                db.execute("DELETE FROM invites WHERE account = ?", (account_id,))
        if not done:
            raise ValueError("That code isn't right, or it's too old." if self.email(account_id)["pending"] else
                             "That code no longer works. Add the address again to get a new one.")

    def cancel_email(self, account_id: int) -> None:
        """Forget an address that was never confirmed."""
        with self.db() as db:
            db.execute("UPDATE emails SET pending = '', code = '', expires = 0 WHERE account = ?", (account_id,))
            db.execute("DELETE FROM emails WHERE account = ? AND email = ''", (account_id,))

    def drop_stale_emails(self) -> None:
        """Forget every address that wasn't confirmed in time."""
        with self.db() as db:
            db.execute("UPDATE emails SET pending = '', code = '' WHERE pending != '' AND expires < ?", (clock.time(),))
            db.execute("DELETE FROM emails WHERE email = '' AND pending = ''")

    def remove_email(self, account_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM emails WHERE account = ?", (account_id,))
            db.execute("DELETE FROM invites WHERE account = ?", (account_id,))

    def with_email(self, address: str) -> list[dict]:
        """Accounts with this confirmed address. A family can share one."""
        address = address.strip().lower()
        with self.db() as db:
            found = db.execute("SELECT account, email FROM emails WHERE email != ''").fetchall()
        return [a for a in (self.get(r["account"]) for r in found if r["email"].lower() == address) if a]

    # Phones and browsers that get alerts. Each has a token, kept in a cookie there.

    def phones(self, account_id: int | None = None) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute(
                "SELECT * FROM phones WHERE ? IS NULL OR account = ? ORDER BY id", (account_id, account_id))]

    def add_phone(self, account_id: int, token: str, endpoint: str, p256dh: str, auth: str, site: str, name: str) -> None:
        """Replaces what was saved for the same device, whoever was signed in on it then."""
        push.check(endpoint, p256dh, auth)
        now = clock.time()
        with self.db() as db:
            db.execute("DELETE FROM phones WHERE token = ? OR endpoint = ?", (token, endpoint))
            if db.execute("SELECT COUNT(*) FROM phones WHERE account = ?", (account_id,)).fetchone()[0] >= MAX_PHONES:
                raise ValueError(f"Alerts can go to up to {MAX_PHONES} devices. Turn one off first.")
            db.execute("""INSERT INTO phones (account, token, endpoint, p256dh, auth, site, name, added, checked)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""", (account_id, token, endpoint, p256dh, auth, site, name, now, now))

    def remove_phone(self, account_id: int, phone_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM phones WHERE account = ? AND id = ?", (account_id, phone_id))

    def checked(self, phone_id: int, when: float) -> None:
        with self.db() as db:
            db.execute("UPDATE phones SET checked = ? WHERE id = ?", (when, phone_id))

    # Links that let someone join, or set a new password. Only a hash is kept.

    def make_link(self, account_id: int | None = None, emailed: bool = False) -> str:
        token = secrets.token_urlsafe(24)
        seconds = EMAILED_HOURS * 3600 if emailed else 86400 * (INVITE_DAYS if account_id is None else RESET_DAYS)
        with self.db() as db:
            db.execute("DELETE FROM invites WHERE expires < ?", (clock.time(),))
            if account_id is not None and not emailed:  # anyone can ask for an email, so that leaves other links alone
                db.execute("DELETE FROM invites WHERE account = ?", (account_id,))
            db.execute("INSERT INTO invites VALUES (?, ?, ?)", (_hash(token), account_id, clock.time() + seconds))
        return token

    def open_invites(self) -> int:
        with self.db() as db:
            return db.execute("SELECT COUNT(*) FROM invites WHERE account IS NULL AND expires > ?", (clock.time(),)).fetchone()[0]

    def cancel_invites(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM invites WHERE account IS NULL")

    def look_up(self, token: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM invites WHERE token = ? AND expires > ?", (_hash(token), clock.time())).fetchone()
        return dict(row) if row else None

    def use_link(self, token: str, name: str, password: str) -> dict:
        """Join with an invite, or set the new password a reset link allows."""
        found = self.look_up(token)
        if not found:
            raise ValueError(USED)
        name = name.strip().lower()
        self.check(name if found["account"] is None else None, password)
        hashed = generate_password_hash(password)
        try:
            with self.db() as db:
                # Deleting it first means two people can't use the same link.
                if not db.execute("DELETE FROM invites WHERE token = ?", (found["token"],)).rowcount:
                    raise ValueError(USED)
                if found["account"] is None:
                    account_id = self._insert(db, name, hashed)
                    (self.folder / "users" / str(account_id)).mkdir(parents=True, exist_ok=True, mode=0o700)
                else:
                    account_id = found["account"]
                    db.execute("UPDATE accounts SET password = ? WHERE id = ?", (hashed, account_id))
                    db.execute("DELETE FROM phones WHERE account = ?", (account_id,))
                    db.execute("DELETE FROM invites WHERE account = ?", (account_id,))
        except sqlite3.IntegrityError:
            raise ValueError("That user name is taken.") from None
        account = self.get(account_id)
        if found["account"] is None:
            self.store(account).save_settings(**NEW)
        return account


def main() -> int:
    folder = Path(os.environ.get("CARPEINKEM_DATA", "data"))
    names = [a for a in sys.argv[1:] if a != "--two-step-off"]
    if len(names) != 1 or names[0].startswith("-") or not (folder / "accounts.db").exists():
        print(f"Usage: CARPEINKEM_DATA=folder python -m carpeinkem.accounts NAME [--two-step-off] (no accounts found in {folder})"
              if len(names) == 1 and not names[0].startswith("-") else "Usage: python -m carpeinkem.accounts NAME [--two-step-off]")
        return 1
    try:
        accounts = Accounts(folder)
    except ValueError as error:
        print(f"carpeinkem: {error}")
        return 1
    account = accounts._one("name", names[0].lower())
    if not account:
        print("No such user. These exist: " + ", ".join(a["name"] for a in accounts.all()))
        return 1
    if "--two-step-off" in sys.argv:
        accounts.two_step.turn_off(account["id"])
        print(f"Two-step sign-in is off for {account['name']}. The password is still the same.")
        return 0
    password = secrets.token_urlsafe(12)
    accounts.set_password(account["id"], password)
    print(f"New password for {account['name']}: {password}")
    if accounts.two_step.on(account["id"]):
        print("Two-step sign-in is still on. To turn it off, run this again with --two-step-off at the end.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
