"""How each day felt, as a color. Private to one person: only the Moods, Journal, Widgets and Calendar pages, their year in review and
what they can print for themselves (paper.py and book.py) may use this, never a screen, a shared calendar, an alert or a printed month. The privacy page says so."""
from __future__ import annotations

import calendar
import re
from collections import Counter
from datetime import date

from .languages import say, shown as in_words
from .languages.dates import write

TABLES = """
    CREATE TABLE IF NOT EXISTS moods (day TEXT PRIMARY KEY, color TEXT NOT NULL);  -- one of NAMES
"""
# What each color means, under the name it has in palettes.HUES, until someone writes their own words. One without a word isn't offered.
NAMES = {"yellow": "Happy", "orange": "Excited", "pink": "Loved", "green": "Calm", "teal": "", "gray": "Tired",
         "blue": "Sad", "purple": "Anxious", "red": "Angry", "brown": ""}
_READY = {  # in the order of NAMES. Each keeps its kind of color where it can, so changing palettes doesn't turn a happy year blue.
    "pastel": ("Pastel", "f7dc6f f5b27a f4a6c0 a8d8a0 9fd9d6 c4c8cf 9cc3ee c3aee8 ef8f8a cbb094"),
    "bright": ("Bright", "ffd400 ff7a00 ff3d9a 1fbf5c 00c2c7 8a94a6 1e7bff 8b3dff ff2b2b 9c5a2e"),
    "earthy": ("Earthy", "d9a93a c4713b c98d8a 6f7d45 5b8a80 9a9186 4f6d8a 75597a 9c3b2b 6b4a2e"),
    "jewel": ("Jewel", "d4a017 c8551b b8317a 0f7a55 0e7c86 5c6573 1f4fa3 5b2a91 a3142e 6b3f1d"),
    # Mostly the Okabe-Ito colors, made for people who are color blind.
    "clear": ("Easier to tell apart", "f0e442 e69f00 cc79a7 009e73 56b4e9 bbbbbb 0072b2 332288 d55e00 5a3a1e"),
}
PALETTES = {key: (name, dict(zip(NAMES, ("#" + c for c in colors.split())))) for key, (name, colors) in _READY.items()}
LONGEST = 20


def words(settings: dict) -> dict[str, str]:
    """What each color means to this person, or empty for one they don't use."""
    return NAMES | settings["mood_names"]


def shown(settings: dict, theme: dict[str, str]) -> dict[str, str]:
    """The colors in the palette this person picked. `theme` has the ones that go with the site's theme, for "theme"."""
    picked = settings["mood_palette"]
    return theme | settings["mood_colors"] if picked == "own" else PALETTES[picked][1] if picked in PALETTES else theme


def clean_colors(form) -> dict[str, str]:
    """Colors someone mixed themselves. Raises ValueError if one isn't a color."""
    colors = {c: form.get(f"color-{c}", "").lower() for c in NAMES}
    if not all(re.fullmatch("#[0-9a-f]{6}", v) for v in colors.values()):
        raise ValueError("One of those isn't a color, so nothing was changed.")
    return colors


def called(color: str, names: dict[str, str]) -> str:
    """A color's word. Days keep a color that lost its word, so those go by its place in the list."""
    return in_words(names[color]) or say(f"Color {list(NAMES).index(color) + 1}")


def in_color(year: int, today: date, days: dict[date, str], names: dict[str, str]) -> dict:
    """A year of moods, for the year in review."""
    def counts(found) -> list[tuple[str, str, int]]:
        return [(color, called(color, names), n) for color, n in sorted(Counter(found).items(), key=lambda c: (-c[1], list(NAMES).index(c[0])))]

    months = []
    for m in range(1, 13):
        month = [date(year, m, n) for n in range(1, calendar.monthrange(year, m)[1] + 1)]
        summary = ", ".join(f"{name} {n}" for _, name, n in counts(days[d] for d in month if d in days))
        months.append({"name": write(date(year, m, 1), "%B"), "says": summary or say("nothing picked"), "days": [
            {"color": days.get(d), "ahead": d > today, "says": f"{write(d, '%B %-d')}: {called(days[d], names) if d in days else say('nothing picked')}"} for d in month]})
    picked = [c for d, c in days.items() if d.year == year]
    return {"months": months, "counts": counts(picked), "total": len(picked)}


class Moods:
    def __init__(self, db):
        self.db = db

    def any(self) -> bool:
        with self.db() as db:
            return db.execute("SELECT 1 FROM moods LIMIT 1").fetchone() is not None

    def between(self, first: date, last: date) -> dict[date, str]:
        with self.db() as db:
            rows = db.execute("SELECT day, color FROM moods WHERE day BETWEEN ? AND ? ORDER BY day", (str(first), str(last)))
            return {date.fromisoformat(r["day"]): r["color"] for r in rows}

    def pick(self, day: date, color: str) -> None:
        """Set a day's color, or take it off if it's empty."""
        with self.db() as db:
            if color:
                db.execute("INSERT OR REPLACE INTO moods VALUES (?, ?)", (str(day), color))
            else:
                db.execute("DELETE FROM moods WHERE day = ?", (str(day),))

    def clear(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM moods")
