"""Who can sign in. Each account's calendar lives in its own folder, users/<id>/.

New people join with an invite link that works once. To set a new password from
the server itself: `python -m carpeinkem.accounts NAME`
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import sqlite3
import sys
import time as clock
from contextlib import closing
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash

from .shared import Shared
from .store import Connection, Store

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{1,29}")
MIN_PASSWORD = 10
INVITE_DAYS, RESET_DAYS = 7, 1
# Checked when there's no such user, so a wrong name takes as long as a wrong password.
_NOBODY = generate_password_hash(secrets.token_urlsafe())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Accounts:
    def __init__(self, folder: Path, first_password: str = "", first_name: str = "owner"):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "accounts.db"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
                    owner INTEGER NOT NULL DEFAULT 0, screen_key TEXT NOT NULL UNIQUE, joined REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS invites (
                    token TEXT PRIMARY KEY, account INTEGER REFERENCES accounts(id), expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('session_key', ?)", (secrets.token_urlsafe(32),))
        self.path.chmod(0o600)
        self.shared = Shared(self)
        if not self.all():
            self._first_account(first_name, first_password)

    def db(self):
        return Connection(self.path)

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
            with closing(sqlite3.connect(earlier)) as old, closing(sqlite3.connect(part)) as new:
                old.backup(new)
                row = new.execute("SELECT value FROM settings WHERE key = 'screen_key'").fetchone()
                key = row and row[0].strip('"')
                new.execute("DELETE FROM settings WHERE key IN ('screen_key', 'session_key')")
                new.commit()
            os.replace(part, home / "carpeinkem.db")
        self._insert(name, generate_password_hash(password), owner=True, key=key)
        if earlier.exists():
            earlier.rename(self.folder / "before-accounts.db")

    def _insert(self, name: str, password_hash: str, owner: bool = False, key: str | None = None) -> int:
        with self.db() as db:
            return db.execute(
                "INSERT INTO accounts (name, password, owner, screen_key, joined) VALUES (?, ?, ?, ?, ?)",
                (name, password_hash, owner, key or secrets.token_urlsafe(24), clock.time())).lastrowid

    def session_key(self) -> str:
        with self.db() as db:
            return db.execute("SELECT value FROM meta WHERE key = 'session_key'").fetchone()[0]

    def all(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM accounts ORDER BY id")]

    def _one(self, column: str, value) -> dict | None:
        with self.db() as db:
            row = db.execute(f"SELECT * FROM accounts WHERE {column} = ?", (value,)).fetchone()
        return dict(row) if row else None

    def get(self, account_id) -> dict | None:
        return self._one("id", account_id)

    def by_screen_key(self, key: str) -> dict | None:
        return self._one("screen_key", key) if key else None

    def home(self, account: dict) -> Path:
        return self.folder / "users" / str(account["id"])

    def store(self, account: dict) -> Store:
        return Store(self.home(account))

    def sign_in(self, name: str, password: str) -> dict | None:
        account = self._one("name", name.strip().lower())
        good = check_password_hash(account["password"] if account else _NOBODY, password)
        return account if account and good else None

    # Changes

    def _check(self, name: str | None, password: str | None) -> None:
        if name is not None and not NAME.fullmatch(name):
            raise ValueError("A user name is 2 to 30 letters, numbers, dots, dashes or underscores.")
        if password is not None and not MIN_PASSWORD <= len(password) <= 200:
            raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters.")

    def rename(self, account_id: int, name: str) -> None:
        name = name.strip().lower()
        self._check(name, None)
        try:
            with self.db() as db:
                db.execute("UPDATE accounts SET name = ? WHERE id = ?", (name, account_id))
        except sqlite3.IntegrityError:
            raise ValueError("That user name is taken.") from None

    def set_password(self, account_id: int, password: str) -> None:
        self._check(None, password)
        with self.db() as db:
            db.execute("UPDATE accounts SET password = ? WHERE id = ?", (generate_password_hash(password), account_id))
            db.execute("DELETE FROM invites WHERE account = ?", (account_id,))

    def new_screen_key(self, account_id: int) -> None:
        with self.db() as db:
            db.execute("UPDATE accounts SET screen_key = ? WHERE id = ?", (secrets.token_urlsafe(24), account_id))

    def remove(self, account: dict) -> None:
        if account["owner"]:
            raise ValueError("The owner's account can't be deleted.")
        self.shared.forget(account["id"])
        with self.db() as db:
            db.execute("DELETE FROM invites WHERE account = ?", (account["id"],))
            db.execute("DELETE FROM accounts WHERE id = ? AND owner = 0", (account["id"],))
        shutil.rmtree(self.home(account), ignore_errors=True)

    # Links that let someone join, or set a new password. Only a hash is kept.

    def make_link(self, account_id: int | None = None) -> str:
        token = secrets.token_urlsafe(24)
        days = INVITE_DAYS if account_id is None else RESET_DAYS
        with self.db() as db:
            db.execute("DELETE FROM invites WHERE expires < ?", (clock.time(),))
            if account_id is not None:
                db.execute("DELETE FROM invites WHERE account = ?", (account_id,))
            db.execute("INSERT INTO invites VALUES (?, ?, ?)", (_hash(token), account_id, clock.time() + days * 86400))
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
            raise ValueError("That link has been used or has expired.")
        name = name.strip().lower()
        self._check(name if found["account"] is None else None, password)
        hashed = generate_password_hash(password)
        try:
            with self.db() as db:
                # Deleting it first means two people can't use the same link.
                if not db.execute("DELETE FROM invites WHERE token = ?", (found["token"],)).rowcount:
                    raise ValueError("That link has been used or has expired.")
                if found["account"] is None:
                    account_id = db.execute(
                        "INSERT INTO accounts (name, password, screen_key, joined) VALUES (?, ?, ?, ?)",
                        (name, hashed, secrets.token_urlsafe(24), clock.time())).lastrowid
                    (self.folder / "users" / str(account_id)).mkdir(parents=True, exist_ok=True, mode=0o700)
                else:
                    account_id = found["account"]
                    db.execute("UPDATE accounts SET password = ? WHERE id = ?", (hashed, account_id))
        except sqlite3.IntegrityError:
            raise ValueError("That user name is taken.") from None
        return self.get(account_id)


def main() -> int:
    folder = Path(os.environ.get("CARPEINKEM_DATA", "data"))
    if len(sys.argv) != 2 or not (folder / "accounts.db").exists():
        print(f"Usage: CARPEINKEM_DATA=folder python -m carpeinkem.accounts NAME (no accounts found in {folder})"
              if len(sys.argv) == 2 else "Usage: python -m carpeinkem.accounts NAME")
        return 1
    accounts = Accounts(folder)
    account = accounts._one("name", sys.argv[1].lower())
    if not account:
        print("No such user. These exist: " + ", ".join(a["name"] for a in accounts.all()))
        return 1
    password = secrets.token_urlsafe(12)
    accounts.set_password(account["id"], password)
    print(f"New password for {account['name']}: {password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
