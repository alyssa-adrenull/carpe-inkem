"""The screens that show someone's calendar. Each has a key of its own, so one can be removed without touching the rest.

A tablet, monitor or TV is paired: it shows a short code, and its owner types that in where they're signed in. Its key is
in a cookie that the page itself can't read, so there's no address to copy. E-ink screens and Raspberry Pis can't do that,
so they get an address with their key in it, shown once. Only a hash of each key is saved.

Before this, all of someone's screens shared one address. It works until they turn it off.
"""
from __future__ import annotations

import hashlib
import secrets
import threading
import time as clock

from .twostep import LETTERS, tidy

MAX_SCREENS = 20  # per account
PAIR_MINUTES = 10
MAX_PAIRING = 500  # screens showing a code at once, on the whole site
SEEN_EVERY = 600  # seconds between notes of when a screen was last there
OFF = "off:"  # what an account's old shared key starts with once it's off. Real ones never have a colon.
PAIRED, PI, EINK = "paired", "pi", "eink"


def no_shared_key() -> str:
    return OFF + secrets.token_urlsafe(24)


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class Screens:
    def __init__(self, db):
        self.db = db
        self._guard, self._pairing = threading.Lock(), {}  # screens showing a code: who they are isn't known yet, so nothing is saved
        with db() as d:
            d.executescript("""
                CREATE TABLE IF NOT EXISTS screens (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, account INTEGER NOT NULL REFERENCES accounts(id),
                    key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, name TEXT NOT NULL,
                    added REAL NOT NULL, seen REAL NOT NULL DEFAULT 0);
            """)

    def of(self, account_id: int) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM screens WHERE account = ? ORDER BY id", (account_id,))]

    def find(self, key: str, *kinds: str) -> dict | None:
        """The screen with this key, if it's one of these kinds."""
        if not key:
            return None
        with self.db() as db:
            row = db.execute("SELECT * FROM screens WHERE key = ?", (_hash(key),)).fetchone()
        return dict(row) if row and row["kind"] in kinds else None

    def saw(self, screen: dict) -> bool:
        """Note that it's there. Says whether it was time to."""
        now = clock.time()
        if now - screen["seen"] < SEEN_EVERY:
            return False
        with self.db() as db:
            db.execute("UPDATE screens SET seen = ? WHERE id = ?", (now, screen["id"]))
        return True

    def _add(self, account_id: int, hashed: str, kind: str, name: str) -> str:
        name = " ".join(name.split())[:40] or "Screen"
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM screens WHERE account = ?", (account_id,)).fetchone()[0] >= MAX_SCREENS:
                raise ValueError(f"You can have up to {MAX_SCREENS} screens. Remove one first.")
            db.execute("INSERT INTO screens (account, key, kind, name, added) VALUES (?, ?, ?, ?, ?)",
                       (account_id, hashed, kind, name, clock.time()))
        return name

    def add(self, account_id: int, kind: str, name: str) -> str:
        """A new screen's key, which can't be shown again."""
        key = secrets.token_urlsafe(24)
        self._add(account_id, _hash(key), kind, name)
        return key

    def start_pairing(self, device: str) -> tuple[str, str]:
        """A key for a screen, which does nothing yet, and the code that connects it to someone's calendar."""
        key, now = secrets.token_urlsafe(24), clock.time()
        with self._guard:
            self._pairing = {c: p for c, p in self._pairing.items() if p[2] > now}
            if len(self._pairing) >= MAX_PAIRING:
                raise ValueError("Too many screens are being connected right now.")
            code = ""
            while not code or code in self._pairing:
                code = "".join(secrets.choice(LETTERS) for _ in range(6))
            self._pairing[code] = _hash(key), device, now + PAIR_MINUTES * 60
        return key, f"{code[:3]}-{code[3:]}".upper()

    def pair(self, account_id: int, code: str, name: str) -> str:
        """Let in the screen that shows this code. Returns what it's called, or nothing if no screen does."""
        with self._guard:
            found = self._pairing.pop(tidy(code), None)
        if not found or found[2] < clock.time():
            return ""
        return self._add(account_id, found[0], PAIRED, name.strip() or found[1])

    def remove(self, account_id: int, screen_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM screens WHERE account = ? AND id = ?", (account_id, screen_id))

    def forget(self, account_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM screens WHERE account = ?", (account_id,))
