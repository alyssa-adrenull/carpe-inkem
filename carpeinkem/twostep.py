"""Two-step sign-in: a code from an authenticator app as well as the password.

The codes are the usual kind (TOTP, RFC 6238), so any authenticator app works. Backup codes
each work once, for when the phone is lost. If both are gone, someone who is still signed in can
turn it off with their password, the site's owner can do it on the People page, and the owner's
own is turned off on the server: `python -m carpeinkem.accounts NAME --two-step-off`
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time as clock
from urllib.parse import quote

import segno

EVERY = 30  # seconds each code lasts
SETUP_SECONDS = 3600  # how long an unfinished setup is kept
BACKUP_CODES = 10
LETTERS = "23456789abcdefghjkmnpqrstuvwxyz"  # none that look alike


def step_now() -> int:
    return int(clock.time()) // EVERY


def code_for(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), step.to_bytes(8, "big"), "sha1").digest()
    at = digest[-1] & 15
    return f"{(int.from_bytes(digest[at:at + 4], 'big') & 0x7fffffff) % 10 ** 6:06}"


def matching_step(secret: str, code: str) -> int:
    """When the code was made, or 0 if it's wrong. A phone's clock can be a bit off, so its neighbors count too."""
    now = step_now()
    return max((s for s in (now - 1, now, now + 1) if hmac.compare_digest(code_for(secret, s), code)), default=0)


def tidy(code: str) -> str:
    """Without the spaces and dashes people type, and in lowercase."""
    return "".join(c for c in code.lower() if c.isascii() and c.isalnum())


def from_app(code: str) -> bool:
    """Whether this looks like a code from an app, and not a backup code."""
    code = tidy(code)
    return len(code) == 6 and code.isdigit()


def address(name: str, secret: str) -> str:
    """What the QR code says. Opening it on a phone starts the authenticator app."""
    return f"otpauth://totp/{quote(f'Carpe Inkem:{name}')}?secret={secret}&issuer={quote('Carpe Inkem')}"


def picture(link: str) -> str:
    """The QR code as SVG. Always black on white, since some phones can't read it the other way around."""
    return segno.make(link, micro=False).svg_inline(omitsize=True, dark="#000", light="#fff", svgclass="qr")


def _hash(code: str) -> str:
    return hashlib.sha256(tidy(code).encode()).hexdigest()


class TwoStep:
    def __init__(self, db):
        self.db = db
        with db() as d:
            d.executescript("""
                CREATE TABLE IF NOT EXISTS two_step (
                    account INTEGER PRIMARY KEY REFERENCES accounts(id), secret TEXT NOT NULL DEFAULT '',  -- '' while it's off
                    used INTEGER NOT NULL DEFAULT 0,  -- when the last code used was made, so none works twice
                    pending TEXT NOT NULL DEFAULT '', expires REAL NOT NULL DEFAULT 0);  -- a phone being set up
                CREATE TABLE IF NOT EXISTS backup_codes (
                    account INTEGER NOT NULL REFERENCES accounts(id), code TEXT NOT NULL, PRIMARY KEY (account, code));
            """)

    def everyone(self) -> set[int]:
        """The accounts that have it on."""
        with self.db() as db:
            return {r["account"] for r in db.execute("SELECT account FROM two_step WHERE secret != ''")}

    def on(self, account_id: int) -> bool:
        return account_id in self.everyone()

    def codes_left(self, account_id: int) -> int:
        with self.db() as db:
            return db.execute("SELECT COUNT(*) FROM backup_codes WHERE account = ?", (account_id,)).fetchone()[0]

    def start(self, account_id: int) -> str:
        """The secret for a phone being set up. Stays the same until that's done or takes too long."""
        now = clock.time()
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO two_step (account) VALUES (?)", (account_id,))
            db.execute("UPDATE two_step SET pending = ?, expires = ? WHERE account = ? AND expires < ?",
                       (base64.b32encode(secrets.token_bytes(20)).decode(), now + SETUP_SECONDS, account_id, now))
            return db.execute("SELECT pending FROM two_step WHERE account = ?", (account_id,)).fetchone()["pending"]

    def finish(self, account_id: int, code: str) -> list[str]:
        """Turn it on, or move it to a new phone, once that phone gives a right code. Returns the backup codes."""
        with self.db() as db:
            row = db.execute("SELECT pending FROM two_step WHERE account = ? AND expires > ?", (account_id, clock.time())).fetchone()
            if not row:
                raise ValueError("That took too long. Scan the new code below and try again.")
            step = matching_step(row["pending"], tidy(code))
            if not step:
                raise ValueError("That code isn't right. Type the newest one from the app, and check that your phone sets its clock by itself.")
            db.execute("UPDATE two_step SET secret = pending, used = ?, pending = '', expires = 0 WHERE account = ?", (step, account_id))
            return self._new_codes(db, account_id)

    def _new_codes(self, db, account_id: int) -> list[str]:
        codes = ["-".join("".join(secrets.choice(LETTERS) for _ in range(5)) for _ in range(2)) for _ in range(BACKUP_CODES)]
        db.execute("DELETE FROM backup_codes WHERE account = ?", (account_id,))
        db.executemany("INSERT INTO backup_codes VALUES (?, ?)", [(account_id, _hash(c)) for c in codes])
        return codes

    def new_codes(self, account_id: int) -> list[str]:
        """The ones from before stop working."""
        with self.db() as db:
            return self._new_codes(db, account_id)

    def use(self, account_id: int, code: str) -> bool:
        """Whether the code is right. It won't be a second time."""
        with self.db() as db:
            if not from_app(code):
                return bool(db.execute("DELETE FROM backup_codes WHERE account = ? AND code = ?", (account_id, _hash(code))).rowcount)
            row = db.execute("SELECT secret FROM two_step WHERE account = ? AND secret != ''", (account_id,)).fetchone()
            step = matching_step(row["secret"], tidy(code)) if row else 0
            return bool(step and db.execute("UPDATE two_step SET used = ? WHERE account = ? AND used < ?", (step, account_id, step)).rowcount)

    def turn_off(self, account_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM two_step WHERE account = ?", (account_id,))
            db.execute("DELETE FROM backup_codes WHERE account = ?", (account_id,))

    def drop_unfinished(self) -> None:
        """Forget setups that nobody finished."""
        with self.db() as db:
            db.execute("UPDATE two_step SET pending = '', expires = 0 WHERE pending != '' AND expires < ?", (clock.time(),))
            db.execute("DELETE FROM two_step WHERE secret = '' AND pending = ''")
