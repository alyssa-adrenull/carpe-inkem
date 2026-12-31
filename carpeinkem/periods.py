"""Period tracking, for someone who turned it on.

The dates are locked in the browser (web/periods.js) with a passphrase that never comes here, so all this keeps is a box
it can't open. Nothing else on the site may use it, and no page may ever send the passphrase, the recovery code or a date
here: the privacy page promises that nobody but the person can read them.
"""
from __future__ import annotations

import base64
import json

TABLES = """
    CREATE TABLE IF NOT EXISTS period_box (  -- one row at most. rev goes up with every change, so two devices can't undo each other's.
        id INTEGER PRIMARY KEY CHECK (id = 1), box TEXT NOT NULL, rev INTEGER NOT NULL);
"""
PAGE = 4096  # locked dates are padded to a multiple of this, so the size doesn't say how many there are
MOST_PAGES = 12
TAG = 16  # what AES-GCM adds
KEY = {"salt": 16, "iv": 12, "key": 32 + TAG}  # bytes


def check(box) -> str:
    """The box as text to save. Raises ValueError for anything that isn't locked the way periods.js does it."""
    def sizes(part, names) -> dict[str, int]:
        if not isinstance(part, dict) or part.keys() != set(names):
            raise ValueError("That isn't a locked box.")
        return {k: len(base64.b64decode(v, validate=True)) for k, v in part.items()}

    try:
        if box.keys() != {"v", "pass", "code", "dates"} or box["v"] != 1:
            raise ValueError("That isn't a locked box.")
        dates = sizes(box["dates"], ("iv", "data"))
        pages, rest = divmod(dates["data"] - TAG, PAGE)
        if sizes(box["pass"], KEY) != KEY or sizes(box["code"], KEY) != KEY or dates["iv"] != 12 or rest or not 1 <= pages <= MOST_PAGES:
            raise ValueError("That isn't a locked box.")
    except (AttributeError, TypeError):
        raise ValueError("That isn't a locked box.") from None
    return json.dumps(box)


class Periods:
    def __init__(self, db):
        self.db = db

    def saved(self) -> dict | None:
        """The box and its rev, or None when period tracking is off."""
        with self.db() as db:
            row = db.execute("SELECT box, rev FROM period_box").fetchone()
        return {"box": json.loads(row["box"]), "rev": row["rev"]} if row else None

    def save(self, box, rev: int) -> bool:
        """Put a new box in place of number `rev`, or of none if it's 0. False if that isn't the one here anymore."""
        text = check(box)
        with self.db() as db:
            if rev == 0:
                return bool(db.execute("INSERT OR IGNORE INTO period_box VALUES (1, ?, 1)", (text,)).rowcount)
            return bool(db.execute("UPDATE period_box SET box = ?, rev = rev + 1 WHERE rev = ?", (text, rev)).rowcount)

    def clear(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM period_box")
