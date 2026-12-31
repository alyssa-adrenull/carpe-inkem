"""What people write for their widgets: to-dos, sticky notes, dinners, habits and photos.

It's all in the same encrypted file as their events.
"""
from __future__ import annotations

import hashlib
import io
from datetime import date, timedelta

from PIL import Image, ImageOps

from .model import week_start
from .widgets import Habit, Photo

TABLES = """
    CREATE TABLE IF NOT EXISTS todos (  -- every is 0 for once, or days until it comes back. done is a day, or empty.
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, every INTEGER NOT NULL DEFAULT 0, done TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS notes (  -- until is the last day it's up, or empty
        id INTEGER PRIMARY KEY, body TEXT NOT NULL, until TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS dinners (day TEXT PRIMARY KEY, title TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS habits (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS habit_days (habit INTEGER NOT NULL, day TEXT NOT NULL, PRIMARY KEY (habit, day));
    CREATE TABLE IF NOT EXISTS photos (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, jpeg BLOB NOT NULL);
"""
EVERY = {0: "Just once", 1: "Every day", 7: "Every week", 14: "Every 2 weeks", 30: "Every month"}
UP_FOR = {"": "Until I take it down", "0": "Just today", "6": "For a week"}  # days after today
MOST = {"todos": 200, "notes": 20, "habits": 20, "photos": 30}
LONGEST_NOTE = 300
STREAKS = (7, 14, 30, 50)  # days to celebrate, and after that every 100 days and every year
PHOTO_SIDE, PHOTO_PIXELS, PHOTO_BYTES = 1400, 25_000_000, 20 * 2**20


def shrink(data: bytes) -> bytes:
    """A photo as a smaller JPEG with only the picture in it: no place, camera or anything else phones add."""
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            image.draft("RGB", (PHOTO_SIDE, PHOTO_SIDE))  # reads a big JPEG at a smaller size, which saves memory
            if image.width * image.height > PHOTO_PIXELS:
                raise ValueError("That photo is too big. Try a smaller copy.")
            image.load()
            image = ImageOps.exif_transpose(image)
            image.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
            clean = Image.new("RGB", image.size, "white")
            clean.paste(image.convert("RGB"), mask=image.convert("RGBA").getchannel("A"))
    except ValueError:
        raise
    except Exception:  # a broken file can fail in many ways
        raise ValueError("That file can't be read as a photo. Use a JPEG, PNG or WebP.") from None
    buffer = io.BytesIO()
    clean.save(buffer, "JPEG", quality=82, optimize=True)
    return buffer.getvalue()


class Lists:
    def __init__(self, db):
        self.db = db

    def _rows(self, sql: str, *values) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute(sql, values)]

    def _add(self, table: str, **values) -> None:
        with self.db() as db:
            if db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] >= MOST[table]:
                raise ValueError(f"There's room for {MOST[table]}. Remove one first.")
            db.execute(f"INSERT INTO {table} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", tuple(values.values()))

    def remove(self, table: str, row_id: int) -> None:
        with self.db() as db:
            db.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
            if table == "habits":
                db.execute("DELETE FROM habit_days WHERE habit = ?", (row_id,))

    # To-dos

    def todos(self, today: date) -> list[dict]:
        """All of them, each with `open`, and the day `back` for a chore that's done for now."""
        rows = self._rows("SELECT * FROM todos ORDER BY id")
        for r in rows:
            r["back"] = date.fromisoformat(r["done"]) + timedelta(r["every"]) if r["done"] and r["every"] else None
            r["open"] = not r["done"] or bool(r["back"] and r["back"] <= today)
        return rows

    def todos_today(self, today: date) -> list[dict]:
        """The open ones, and those done today, so a wrong click is easy to undo."""
        return [t for t in self.todos(today) if t["open"] or t["done"] == today.isoformat()]

    def add_todo(self, title: str, every: int) -> None:
        self._add("todos", title=title, every=every)

    def tick(self, todo_id: int, day: date | None) -> None:
        """Done on this day, or not done after all."""
        with self.db() as db:
            db.execute("UPDATE todos SET done = ? WHERE id = ?", (day.isoformat() if day else "", todo_id))

    def clear_done(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM todos WHERE done != '' AND every = 0")

    # Sticky notes

    def notes(self, today: date) -> list[dict]:
        """Newest first. One that has been up long enough is deleted."""
        rows = self._rows("SELECT * FROM notes ORDER BY id DESC")
        kept = [r | {"until": r["until"] and date.fromisoformat(r["until"])} for r in rows if not r["until"] or r["until"] >= today.isoformat()]
        if len(kept) < len(rows):
            with self.db() as db:
                db.execute("DELETE FROM notes WHERE until != '' AND until < ?", (today.isoformat(),))
        return kept

    def add_note(self, body: str, until: date | None) -> None:
        self._add("notes", body=body, until=until.isoformat() if until else "")

    # Dinners

    def dinners(self) -> dict[date, str]:
        return {date.fromisoformat(r["day"]): r["title"] for r in self._rows("SELECT * FROM dinners ORDER BY day")}

    def save_dinners(self, meals: dict[date, str], today: date) -> None:
        """Change these days, and forget the ones that are over."""
        with self.db() as db:
            db.execute("DELETE FROM dinners WHERE day < ?", (today.isoformat(),))
            for day, title in meals.items():
                if title:
                    db.execute("INSERT OR REPLACE INTO dinners VALUES (?, ?)", (day.isoformat(), title))
                else:
                    db.execute("DELETE FROM dinners WHERE day = ?", (day.isoformat(),))

    # Habits

    def habit_days(self) -> list[tuple[int, str, set[date]]]:
        """Each habit's number, name and all the days it was ticked."""
        days = {}
        for r in self._rows("SELECT * FROM habit_days"):
            days.setdefault(r["habit"], set()).add(date.fromisoformat(r["day"]))
        return [(r["id"], r["name"], days.get(r["id"], set())) for r in self._rows("SELECT * FROM habits ORDER BY id")]

    def habits(self, today: date, first_weekday: int = 6) -> list[Habit]:
        """Each for the week today is in, which starts as in model.week_start. A streak still counts while today isn't ticked yet."""
        start, found = week_start(today, first_weekday), []
        for habit_id, name, done in self.habit_days():
            day = today if today in done else today - timedelta(1)
            streak = 0
            while day - timedelta(streak) in done:
                streak += 1
            found.append(Habit(name, tuple(start + timedelta(i) in done for i in range(7)), streak, habit_id, (today - start).days))
        return found

    def add_habit(self, name: str) -> None:
        self._add("habits", name=name)

    def mark(self, habit_id: int, day: date, done: bool) -> None:
        with self.db() as db:
            if not done:
                db.execute("DELETE FROM habit_days WHERE habit = ? AND day = ?", (habit_id, day.isoformat()))
            elif db.execute("SELECT 1 FROM habits WHERE id = ?", (habit_id,)).fetchone():
                db.execute("INSERT OR IGNORE INTO habit_days VALUES (?, ?)", (habit_id, day.isoformat()))

    def wins(self, today: date, on=("todos", "habits")) -> dict[str, str]:
        """What there is to celebrate in these widgets, in words. A new key means something was just reached."""
        found = {}
        todos = self.todos_today(today) if "todos" in on else []
        if todos and not any(t["open"] for t in todos):
            found["todos"] = "Everything's done. Nice work!"
        for h in self.habits(today) if "habits" in on else ():
            reached = max(0, *(n for n in STREAKS if n <= h.streak), h.streak // 100 * 100, h.streak // 365 * 365)
            if reached:
                found[f"habit{h.id}-{reached}"] = f"{h.name}: {h.streak} days in a row!"
        return found

    # Photos

    def photo_ids(self) -> list[int]:
        return [r["id"] for r in self._rows("SELECT id FROM photos ORDER BY id")]

    def photo(self, photo_id: int) -> Photo | None:
        rows = self._rows("SELECT name, jpeg FROM photos WHERE id = ?", photo_id)
        return Photo(rows[0]["name"], rows[0]["jpeg"]) if rows else None

    def photo_id_for(self, day: date) -> int | None:
        """The same one all day, unless photos are added or removed."""
        ids = self.photo_ids()
        return ids[day.toordinal() % len(ids)] if ids else None

    def add_photo(self, data: bytes) -> None:
        jpeg = shrink(data)
        self._add("photos", name=hashlib.sha256(jpeg).hexdigest()[:32], jpeg=jpeg)
