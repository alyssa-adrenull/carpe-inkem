"""What people write for their widgets: to-dos, groceries, sticky notes, dinners, meal ideas, habits and photos.

It's all in the same encrypted file as their events. A shared calendar has a file too, so its to-dos, groceries,
dinners and meal ideas are kept there, and `Together` puts them next to someone's own.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import threading
from dataclasses import replace
from datetime import date, timedelta

from PIL import Image, ImageOps

from .languages import say
from .model import week_start
from .widgets import Habit, Idea, Photo

TABLES = """
    CREATE TABLE IF NOT EXISTS todos (  -- every is 0 for once, or days until it comes back. done is a day, or empty.
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, every INTEGER NOT NULL DEFAULT 0, done TEXT NOT NULL DEFAULT '',
        turns TEXT NOT NULL DEFAULT '',  -- a list of names for a chore people take turns with, whoever is next first
        moved TEXT NOT NULL DEFAULT '', moves INTEGER NOT NULL DEFAULT 0);  -- the month a reset moved it to, and how many did, see resets.py
    CREATE TABLE IF NOT EXISTS groceries (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, got TEXT NOT NULL DEFAULT '');  -- a day, or empty
    CREATE TABLE IF NOT EXISTS notes (  -- until is the last day it's up, or empty. down is the day someone took it down, or empty.
        id INTEGER PRIMARY KEY, body TEXT NOT NULL, until TEXT NOT NULL DEFAULT '', down TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS dinners (day TEXT PRIMARY KEY, title TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS meals (  -- items is a list of what's in it. had is the last day it was for dinner, or empty.
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, items TEXT NOT NULL, had TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS turned_down (day TEXT NOT NULL, meal INTEGER NOT NULL, PRIMARY KEY (day, meal));  -- suggestions. Meal 0 is all of them.
    CREATE TABLE IF NOT EXISTS habits (  -- opens is an app's address, and nudge the time to ask about it, "HH:MM". Both can be empty, see habits.py.
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, opens TEXT NOT NULL DEFAULT '', nudge TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS habit_days (habit INTEGER NOT NULL, day TEXT NOT NULL, PRIMARY KEY (habit, day));
    CREATE TABLE IF NOT EXISTS photos (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, jpeg BLOB NOT NULL);
"""
EVERY = {0: "Just once", 1: "Every day", 7: "Every week", 14: "Every 2 weeks", 30: "Every month"}
UP_FOR = {"": "Until I take it down", "0": "Just today", "6": "For a week"}  # days after today
MOST = {"todos": 200, "groceries": 200, "meals": 200, "notes": 20, "habits": 20, "photos": 30}
LONGEST_NOTE = 300
STREAKS = (30, 50)  # days to celebrate, besides every week, every 100 days and every year
LONGEST_NAME, MOST_TURNS = 30, 12
MOST_ITEMS = 50  # in one meal
REST = 7  # days before a meal is suggested again
PHOTO_SIDE, PHOTO_PIXELS, PHOTO_BYTES = 1400, 25_000_000, 20 * 2**20
SHRINKING = threading.BoundedSemaphore(1)  # hold this around `shrink`: photos take a lot of memory for a moment


def shrink(data: bytes, most: int = 0) -> bytes:
    """A photo as a smaller JPEG with only the picture in it: no place, camera or anything else phones add.
    One that's still over `most` bytes is saved a little less sharp."""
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
    for quality in (82, 70, 55) if most else (82,):
        buffer = io.BytesIO()
        clean.save(buffer, "JPEG", quality=quality, optimize=True)
        if buffer.tell() <= most:
            break
    return buffer.getvalue()


def _once(names) -> list[str]:
    """Without the empty ones and repeats, whatever the capitals."""
    found = {}
    for name in names:
        if name:
            found.setdefault(name.casefold(), name)
    return list(found.values())


def read_turns(typed: str) -> list[str]:
    """Names in the order they take turns, from "Kim, Sam and Leo"."""
    names = (" ".join(n.split())[:LONGEST_NAME] for n in re.split(r",|\n|\s(?:and|&)\s", typed))
    return _once(names)[:MOST_TURNS]


def read_groceries(typed: str) -> list[str]:
    """Things from "milk, eggs" or one on each line. A comma in a number, as in "1,5 l", doesn't split it."""
    return _once(" ".join(i.split())[:100] for i in re.split(r"\n|(?<!\d),|,(?!\d)", typed))


def read_items(typed: str) -> list[str]:
    """A meal's ingredients. With one on each line, a comma is part of it, as in "1 onion, chopped"."""
    lines = [" ".join(line.split())[:100] for line in typed.splitlines() if line.strip()]
    return _once(lines) if len(lines) > 1 else read_groceries(typed)


AMOUNT = re.compile(r"""^(?:(?:about|an?|half|few|[\d¼½¾⅓⅔⅛.,/x–-]++)
    (?:(?:\s*(?:cups?|tbsp|tsp|tablespoons?|teaspoons?|oz|ounces?|lbs?|pounds?|kg|g|grams?|ml|l|liters?|cans?|jars?|cloves?|bunch(?:es)?|
    pinch(?:es)?|packs?|packages?|bags?|sticks?|slices?)\b\.?)++|(?=\s))\s*+(?:of\s++)?)++(?=\w)""", re.I | re.X)


def plain(item: str) -> str:
    """Just what it is, so "2 cans of black beans, drained" and "Black beans" count as the same."""
    name = AMOUNT.sub("", re.sub(r"\(.*?\)", " ", item).split(", ")[0].strip()).strip()
    return name[:1].upper() + name[1:] if name else item


def same(item: str) -> str:
    """What two names for one thing have in common, whatever the amount, capitals or a plural."""
    name = plain(item).casefold()
    if name.endswith("oes"):
        return name[:-2]
    return name[:-1] if name.endswith("s") and not name.endswith(("ss", "us")) else name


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
        """All of them, each with `open`, the day `back` for a chore that's done for now, and who does it next, if they take turns."""
        rows = self._rows("SELECT * FROM todos ORDER BY id")
        for r in rows:
            r["back"] = date.fromisoformat(r["done"]) + timedelta(r["every"]) if r["done"] and r["every"] else None
            r["open"] = not r["done"] or bool(r["back"] and r["back"] <= today)
            r["turns"] = json.loads(r["turns"] or "[]")
            r["who"] = r["turns"][0] if r["turns"] else ""
        return rows

    def todos_today(self, today: date) -> list[dict]:
        """The open ones, and those done today, so a wrong click is easy to undo."""
        return [t for t in self.todos(today) if t["open"] or t["done"] == today.isoformat()]

    def add_todo(self, title: str, every: int, turns: list[str] | tuple = ()) -> None:
        self._add("todos", title=title, every=every, turns=json.dumps(turns) if turns else "")

    def tick(self, todo_id: int, done: bool, today: date) -> None:
        """Done today, or not done after all. It's the next person's turn then, or the last one's again."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")  # two people can tick the same one at once, and only the first counts
            row = db.execute("SELECT every, done, turns FROM todos WHERE id = ?", (todo_id,)).fetchone()
            if not row:
                return
            was_done = bool(row["done"]) and not (row["every"] and date.fromisoformat(row["done"]) + timedelta(row["every"]) <= today)
            if was_done != done:
                self._turn(db, todo_id, row["turns"], 1 if done else -1)
                db.execute("UPDATE todos SET done = ? WHERE id = ?", (today.isoformat() if done else "", todo_id))

    @staticmethod
    def _turn(db, todo_id: int, turns: str, by: int) -> None:
        if turns:
            names = json.loads(turns)
            db.execute("UPDATE todos SET turns = ? WHERE id = ?", (json.dumps(names[by:] + names[:by]), todo_id))

    def skip(self, todo_id: int, who: str) -> None:
        """The next person does it this time. Nothing happens if it wasn't this one's turn anymore."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT turns FROM todos WHERE id = ?", (todo_id,)).fetchone()
            if row and row["turns"] and json.loads(row["turns"])[0] == who:
                self._turn(db, todo_id, row["turns"], 1)

    def move_todo(self, todo_id: int, month: str) -> None:
        """It goes along to this month, like 2027-01. Moving it there twice counts once."""
        with self.db() as db:
            db.execute("UPDATE todos SET moved = ?, moves = moves + 1 WHERE id = ? AND moved != ?", (month, todo_id, month))

    def clear_done(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM todos WHERE done != '' AND every = 0")

    # Groceries

    def groceries(self, today: date) -> list[dict]:
        """What's still to get, in the order it was added, and then what someone got. That's deleted after a day."""
        rows = self._rows("SELECT * FROM groceries ORDER BY got != '', id")
        # A day longer than it seems, since people who share a list can be a time zone apart.
        kept = [r for r in rows if not r["got"] or date.fromisoformat(r["got"]) >= today - timedelta(1)]
        if len(kept) < len(rows):
            with self.db() as db:
                db.execute("DELETE FROM groceries WHERE got != '' AND got < ?", ((today - timedelta(1)).isoformat(),))
        return kept

    def add_groceries(self, titles: list[str]) -> None:
        """One that's already on the list isn't added twice. One someone got before is needed again."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            there = {r["title"].casefold(): r["id"] for r in db.execute("SELECT id, title FROM groceries")}
            for title in titles:
                if title.casefold() in there:
                    db.execute("UPDATE groceries SET got = '' WHERE id = ?", (there[title.casefold()],))
                else:
                    db.execute("INSERT INTO groceries (title) VALUES (?)", (title,))
            if db.execute("SELECT COUNT(*) FROM groceries").fetchone()[0] > MOST["groceries"]:
                raise ValueError(f"There's room for {MOST['groceries']}. Remove some first.")

    def get(self, item_id: int, day: date | None) -> None:
        """Someone got it on this day, or it's still needed after all."""
        with self.db() as db:
            db.execute("UPDATE groceries SET got = ? WHERE id = ?", (day.isoformat() if day else "", item_id))

    def clear_got(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM groceries WHERE got != ''")

    # Sticky notes

    def notes(self, today: date, down: bool = False) -> list[dict]:
        """Newest first. With `down`, the ones taken down today are there too, so a wrong tap is easy to undo.

        One that has been up long enough is deleted, and so is one taken down before today."""
        rows = self._rows("SELECT * FROM notes ORDER BY id DESC")
        kept = [r | {"until": r["until"] and date.fromisoformat(r["until"])} for r in rows
                if (not r["until"] or r["until"] >= today.isoformat()) and (not r["down"] or r["down"] >= today.isoformat())]
        if len(kept) < len(rows):
            with self.db() as db:
                db.execute("DELETE FROM notes WHERE (until != '' AND until < :day) OR (down != '' AND down < :day)", {"day": today.isoformat()})
        return [n for n in kept if down or not n["down"]]

    def add_note(self, body: str, until: date | None) -> None:
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT COUNT(*) FROM notes WHERE down = ''").fetchone()[0] >= MOST["notes"]:
                raise ValueError(f"There's room for {MOST['notes']}. Remove one first.")
            db.execute("INSERT INTO notes (body, until) VALUES (?, ?)", (body, until.isoformat() if until else ""))

    def take_down(self, note_id: int, day: date | None) -> None:
        """Someone took it down on this day, or it goes back up after all."""
        with self.db() as db:
            db.execute("UPDATE notes SET down = ? WHERE id = ?", (day.isoformat() if day else "", note_id))

    # Dinners

    def dinners(self) -> dict[date, str]:
        return {date.fromisoformat(r["day"]): r["title"] for r in self._rows("SELECT * FROM dinners ORDER BY day")}

    def save_dinners(self, meals: dict[date, str], today: date) -> None:
        """Change these days, and forget the ones that are over."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            over = {r["title"].casefold(): r["day"] for r in db.execute("SELECT * FROM dinners WHERE day < ? ORDER BY day", (today.isoformat(),))}
            if over:  # a meal idea remembers when it was last had, so it isn't suggested again right away
                for r in db.execute("SELECT id, title, had FROM meals").fetchall():
                    if over.get(r["title"].casefold(), "") > r["had"]:
                        db.execute("UPDATE meals SET had = ? WHERE id = ?", (over[r["title"].casefold()], r["id"]))
            db.execute("DELETE FROM dinners WHERE day < ?", (today.isoformat(),))
            db.execute("DELETE FROM turned_down WHERE day < ?", (today.isoformat(),))
            for day, title in meals.items():
                if title:
                    db.execute("INSERT OR REPLACE INTO dinners VALUES (?, ?)", (day.isoformat(), title))
                else:
                    db.execute("DELETE FROM dinners WHERE day = ?", (day.isoformat(),))

    # Meal ideas

    def meals(self) -> list[dict]:
        """Dinners to make again, by name, each with its ingredients as `items`."""
        rows = [r | {"items": json.loads(r["items"])} for r in self._rows("SELECT * FROM meals")]
        return sorted(rows, key=lambda r: r["title"].casefold())

    def save_meal(self, title: str, items: list[str], meal_id: int | None = None) -> None:
        """Add one, or change the one with this number."""
        if len(items) > MOST_ITEMS:
            raise ValueError(f"There's room for {MOST_ITEMS} ingredients in a meal.")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            there = {r["id"]: r["title"].casefold() for r in db.execute("SELECT id, title FROM meals")}
            if any(name == title.casefold() for n, name in there.items() if n != meal_id):
                raise ValueError(f"{title} is already in your meal ideas.")
            if meal_id is None:
                if len(there) >= MOST["meals"]:
                    raise ValueError(f"There's room for {MOST['meals']}. Remove one first.")
                db.execute("INSERT INTO meals (title, items) VALUES (?, ?)", (title, json.dumps(items)))
            elif meal_id not in there:  # on a shared list, someone else can get there first
                raise ValueError("That meal isn't there anymore, so nothing was changed.")
            else:
                db.execute("UPDATE meals SET title = ?, items = ? WHERE id = ?", (title, json.dumps(items), meal_id))

    # Suggestions for nights without a dinner. They're never saved as one, so `dinners` only has what someone planned.

    def ideas(self, today: date) -> dict[date, Idea]:
        """A saved meal for each empty night of the coming week, as far as they go. It only changes when something here does, or with the date.

        None is suggested twice, or when it's planned this week or was had in the week before."""
        dinners, no, last = self.dinners(), {}, {}
        for r in self._rows("SELECT * FROM turned_down ORDER BY rowid"):
            no.setdefault(date.fromisoformat(r["day"]), []).append(r["meal"])
        for day, title in dinners.items():  # one that's over can still be there
            last[title.casefold()] = day
        meals = []
        for m in self.meals():
            had = max(last.get(m["title"].casefold(), date.min), date.fromisoformat(m["had"]) if m["had"] else date.min)
            if had < today:
                meals.append((m, had))
        found, used = {}, set()
        for day in (today + timedelta(i) for i in range(7)):
            turned_down = no.get(day, [])
            if day in dinners or 0 in turned_down:
                continue
            fit = [m for m, had in meals if m["id"] not in used and (day - had).days > REST]
            if fit:
                # In an order of its own for each day. After the last one, it's the one turned down longest ago again.
                one = min(fit, key=lambda m: (turned_down.index(m["id"]) if m["id"] in turned_down else -1,
                                              hashlib.sha256(f"{day}/{m['id']}".encode()).digest()))
                used.add(one["id"])
                found[day] = Idea(one["id"], one["title"], len(fit) > 1, items=len(one["items"]))
        return found

    def turn_down(self, day: date, meal_id: int = 0) -> None:
        """Suggest another one for this day, or nothing at all."""
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO turned_down VALUES (?, ?)", (day.isoformat(), meal_id))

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
        more = {r["id"]: r for r in self._rows("SELECT id, opens, nudge FROM habits")}
        for habit_id, name, done in self.habit_days():
            extra = more.get(habit_id, {})
            day = today if today in done else today - timedelta(1)
            streak = 0
            while day - timedelta(streak) in done:
                streak += 1
            found.append(Habit(name, tuple(start + timedelta(i) in done for i in range(7)), streak, habit_id, (today - start).days,
                               extra.get("opens", ""), extra.get("nudge", "")))
        return found

    def add_habit(self, name: str, opens: str = "", nudge: str = "") -> None:
        self._add("habits", name=name, opens=opens, nudge=nudge)

    def change_habit(self, habit_id: int, name: str, opens: str, nudge: str) -> None:
        with self.db() as db:
            db.execute("UPDATE habits SET name = ?, opens = ?, nudge = ? WHERE id = ?", (name, opens, nudge, habit_id))

    def mark(self, habit_id: int, day: date, done: bool) -> None:
        with self.db() as db:
            if not done:
                db.execute("DELETE FROM habit_days WHERE habit = ? AND day = ?", (habit_id, day.isoformat()))
            elif db.execute("SELECT 1 FROM habits WHERE id = ?", (habit_id,)).fetchone():
                db.execute("INSERT OR IGNORE INTO habit_days VALUES (?, ?)", (habit_id, day.isoformat()))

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


class Together:
    """Someone's own to-dos, groceries and dinners with the ones on the shared calendars they're in.

    Every row gets the calendar it's from as `cal`, None for their own, with its name as `on`, and a `key` that's different for each."""

    def __init__(self, own: Lists, shared: list[dict], lists_of):
        self.own, self.shared, self._lists_of = own, shared, lists_of

    def each(self):
        yield {"id": None, "name": ""}, self.own
        for calendar in self.shared:
            yield calendar, self._lists_of(calendar)

    def _all(self, rows) -> list[dict]:
        return [r | {"cal": c["id"], "on": c["name"], "key": f"{c['id']}-{r['id']}" if c["id"] else r["id"]}
                for c, one in self.each() for r in rows(one)]

    def todos(self, today: date) -> list[dict]:
        return self._all(lambda one: one.todos(today))

    def todos_today(self, today: date) -> list[dict]:
        return self._all(lambda one: one.todos_today(today))

    def wins(self, today: date, on=("todos", "habits")) -> dict[str, str]:
        """What there is to celebrate in these widgets, shared to-dos included, in words. A new key means something was just reached."""
        found = {}
        todos = self.todos_today(today) if "todos" in on else []
        if todos and not any(t["open"] for t in todos):
            found["todos"] = say("Everything's done. Nice work!")
        for h in self.own.habits(today) if "habits" in on else ():
            reached = max(0, *(n for n in STREAKS if n <= h.streak), h.streak // 7 * 7, h.streak // 100 * 100, h.streak // 365 * 365)
            if reached:
                found[f"habit{h.id}-{reached}"] = say(f"{h.name}: {h.streak} days in a row!")
        return found

    def groceries(self, today: date) -> list[dict]:
        return sorted(self._all(lambda one: one.groceries(today)), key=lambda r: bool(r["got"]))

    def dinners(self) -> dict[date, str]:
        """Every plan in one. Two dinners on a day are both named."""
        found = {}
        for _, one in self.each():
            for day, meal in one.dinners().items():
                if meal not in found.setdefault(day, []):
                    found[day].append(meal)
        return {day: ", ".join(meals) for day, meals in found.items()}

    def idea(self, today: date, last: str = "") -> Idea | None:
        """What to suggest for tonight, if nothing is planned on any of the lists.

        It comes from a shared list if one has meals, starting with the one with number `last`, so what's on a screen
        at home is from everyone's own meals. Someone's private ones are for when they share none."""
        if today in self.dinners():
            return None
        for c, one in sorted(self.each(), key=lambda pair: (pair[0]["id"] is None, str(pair[0]["id"]) != last)):
            if one.meals():
                found = one.ideas(today).get(today)
                return found and replace(found, cal=c["id"])
        return None

    def saved_for(self, day: date) -> tuple[Idea, ...]:
        """The dinners planned for this day that are saved as a meal, for their ingredients."""
        planned = [(c, one, title.casefold()) for c, one in self.each() if (title := one.dinners().get(day))]
        return tuple(Idea(m["id"], m["title"], cal=c["id"], items=len(m["items"]))
                     for c, one, title in planned for m in one.meals() if m["title"].casefold() == title)

    def clear_done(self) -> None:
        for _, one in self.each():
            one.clear_done()
