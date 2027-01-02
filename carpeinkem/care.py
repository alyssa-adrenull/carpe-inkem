"""Pets and plants: feeding, watering, medicine and vet visits, and who already did what.

Each is kept on someone's own calendar or a shared one, like to-dos. What's different from a chore is that it can come
several times a day, and that it remembers who did it and when, so nobody feeds the cat twice. Days and times are on
the clock of the calendar it's on, so everyone in a household means the same "today".

Vet visits are ordinary reminders. Only which pet they're for is saved here.
"""
from __future__ import annotations

import json
import time as clock
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import flash, g, redirect, render_template, request, url_for

from . import repeats
from .forms import telling
from .languages import Words, say
from .languages.dates import write
from .repeats import days_of, occurrences

TABLES = """
    CREATE TABLE IF NOT EXISTS pets (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, name TEXT NOT NULL, note TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS care (
        id INTEGER PRIMARY KEY AUTOINCREMENT, pet INTEGER NOT NULL, title TEXT NOT NULL, note TEXT NOT NULL,
        repeat TEXT NOT NULL, step INTEGER NOT NULL,  -- as in repeats.py
        times TEXT NOT NULL,  -- a list of times like 07:00. Only what's for every day can have more than one.
        next TEXT NOT NULL,  -- the day it's due. For every day, the first one.
        until TEXT,  -- the last day, or nothing
        alert INTEGER NOT NULL);  -- one of ALERTS
    CREATE TABLE IF NOT EXISTS care_done (  -- slot is one of its times, or empty. at is 0 for a day that was filled in later.
        care INTEGER NOT NULL, day TEXT NOT NULL, slot TEXT NOT NULL, who INTEGER NOT NULL, at REAL NOT NULL,
        was TEXT NOT NULL DEFAULT '',  -- what care.next was before, to go back to
        PRIMARY KEY (care, day, slot));
    CREATE TABLE IF NOT EXISTS vet_visits (event INTEGER PRIMARY KEY, pet INTEGER NOT NULL);
    CREATE TRIGGER IF NOT EXISTS visit_gone AFTER DELETE ON events BEGIN DELETE FROM vet_visits WHERE event = OLD.id; END;
"""
KINDS = {"cat": "Cat", "dog": "Dog", "other": "Other pet", "plant": "Plant"}
REPEATS = {k: Words(w) for k, w in {"daily": "days", "weekly": "weeks", "monthly": "months", "yearly": "years"}.items()}
ALERTS = {-1: "No alert", 0: "When it's time", 30: "If it's not done 30 minutes later", 60: "If it's not done 1 hour later", 120: "If it's not done 2 hours later"}
VISIT_ALERTS = (1440, 120, 60, -1)  # of store.ALERTS
# What the form starts with for each kind, and what it suggests.
FIRST = {"plant": {"title": "Water", "repeat": "weekly", "step": 1, "times": []}}
USUAL = {"title": "Food", "repeat": "daily", "step": 1, "times": ["07:00", "18:00"]}
IDEAS = {"plant": ("Water", "Plant food", "Mist", "Turn", "Repot"), "": ("Food", "Water", "Walk", "Medicine", "Flea treatment", "Litter box", "Brush", "Nail trim")}
MOST, MOST_CARE, MOST_TIMES = 50, 20, 4
NAG = 2  # days an alert comes back for what isn't done
KEPT = 400  # days that what's done every day is remembered
RECENT = 15  # of what's been done, on the page
SCREEN, LEFT = 0, -1  # for `who`: checked off on a display, and someone who isn't on the calendar anymore
NINE = "09:00"  # when something without a time alerts
END = date(2101, 1, 1)
GONE = "That isn't there anymore, so nothing was changed."


def below(when: str, done: str) -> str:
    """What goes under its name, such as "7 am: done 7:42 am, sam"."""
    return say(f"{when}: done {done}" if when else f"Done {done}") if done else when


@dataclass(frozen=True)
class Task:
    """One thing for the widget."""
    id: str  # a number, with the shared calendar's in front, as in Together's keys
    title: str  # Miso: Food
    when: str
    done: str  # when it was done and by whom, or empty

    @property
    def below(self) -> str:
        return below(self.when, self.done)


def every_day(c: dict) -> bool:
    return c["repeat"] == "daily" and c["step"] == 1


def slots(c: dict) -> list[str]:
    """What there is to check off on a day it's due. Only what's for every day has one for each time."""
    return c["times"] or [""] if every_day(c) else [""]


def following(day: date, c: dict) -> date:
    """When it's due again after it was done on this day."""
    return next(occurrences(day, c["repeat"], day + timedelta(1), date.max, None, c["step"]))


def later(slot: str, minutes: int) -> str:
    h, m = divmod(min(int(slot[:2]) * 60 + int(slot[3:]) + minutes, 1439), 60)
    return f"{h:02}:{m:02}"


class Care:
    def __init__(self, db):
        self.db = db

    def all(self, today: date, history: bool = True) -> list[dict]:
        """The pets and plants by name. Each has its `care`, and each of those its `slots` for today: a time or nothing,
        and the row that says it's done, or None. Without `history`, what was done earlier is left out."""
        with self.db() as db:
            pets = [dict(r) | {"care": []} for r in db.execute("SELECT * FROM pets")]
            if not pets:
                return []
            by_id, found = {p["id"]: p for p in pets}, {}
            for r in db.execute("SELECT * FROM care ORDER BY id"):
                c = dict(r) | {"times": json.loads(r["times"]), "log": []}
                c["next"], c["until"] = date.fromisoformat(c["next"]), c["until"] and date.fromisoformat(c["until"])
                by_id[c["pet"]]["care"].append(c)
                found[c["id"]] = c
            since = today if not history else today - timedelta(KEPT)
            for r in db.execute("SELECT * FROM care_done WHERE day >= ? ORDER BY day DESC, slot DESC", (since.isoformat(),)):
                found[r["care"]]["log"].append(dict(r))
        for c in found.values():
            done = {d["slot"]: d for d in c["log"] if d["day"] == today.isoformat()}
            c["over"] = bool(c["until"] and max(c["next"], today) > c["until"]) and not done
            on = c["next"] <= today or bool(done)
            c["slots"] = [(s, done.get(s)) for s in slots(c)] if on and not c["over"] else []
            c["left"] = sum(not d for _, d in c["slots"])
        return sorted(pets, key=lambda p: (p["kind"] == "plant", p["name"].casefold()))

    def _add(self, table: str, most: int, what: str, where: str = "1", value: tuple = (), **row) -> int:
        with self.db() as db:
            if db.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", value).fetchone()[0] >= most:
                raise ValueError(f"There's room for {most} {what}. Remove one first.")
            return db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values())).lastrowid

    def add_pet(self, kind: str, name: str, note: str) -> int:
        return self._add("pets", MOST, "pets and plants", kind=kind, name=name, note=note)

    def pet(self, pet_id: int) -> dict:
        with self.db() as db:
            row = db.execute("SELECT * FROM pets WHERE id = ?", (pet_id,)).fetchone()
        if not row:
            raise ValueError(GONE)
        return dict(row)

    def change_pet(self, pet_id: int, kind: str, name: str, note: str) -> None:
        self.pet(pet_id)
        with self.db() as db:
            db.execute("UPDATE pets SET kind = ?, name = ?, note = ? WHERE id = ?", (kind, name, note, pet_id))

    def remove_pet(self, pet_id: int) -> None:
        """Its vet visits stay on the calendar."""
        with self.db() as db:
            db.execute("DELETE FROM care_done WHERE care IN (SELECT id FROM care WHERE pet = ?)", (pet_id,))
            db.execute("DELETE FROM care WHERE pet = ?", (pet_id,))
            db.execute("DELETE FROM vet_visits WHERE pet = ?", (pet_id,))
            db.execute("DELETE FROM pets WHERE id = ?", (pet_id,))

    def move(self, pet_id: int, to: Care) -> int:
        """To another calendar, with its care and what was done."""
        pet = self.pet(pet_id)
        with self.db() as db:
            care = [dict(r) for r in db.execute("SELECT * FROM care WHERE pet = ? ORDER BY id", (pet_id,))]
            done = {c["id"]: [dict(r) for r in db.execute("SELECT * FROM care_done WHERE care = ?", (c["id"],))] for c in care}
        new = to.add_pet(pet["kind"], pet["name"], pet["note"])
        with to.db() as db:
            def put(table, row):
                return db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values())).lastrowid

            for c in care:
                number = put("care", {k: v for k, v in c.items() if k != "id"} | {"pet": new})
                for d in done[c["id"]]:
                    put("care_done", d | {"care": number})
        self.remove_pet(pet_id)
        return new

    def one(self, care_id: int) -> dict:
        with self.db() as db:
            row = db.execute("SELECT * FROM care WHERE id = ?", (care_id,)).fetchone()
        if not row:
            raise ValueError(GONE)
        return dict(row) | {"times": json.loads(row["times"]), "next": date.fromisoformat(row["next"])}

    def save_care(self, values: dict, today: date, pet_id: int | None = None, care_id: int | None = None) -> None:
        """Add it to this pet, or change the one with this number."""
        row = values | {"times": json.dumps(values["times"]), "next": values["next"].isoformat(), "until": values["until"] and values["until"].isoformat()}
        if care_id is None:
            self.pet(pet_id)
            self._add("care", MOST_CARE, "kinds of care for each", "pet = ?", (pet_id,), pet=pet_id, **row)
            return
        before = self.one(care_id)
        with self.db() as db:
            last = db.execute("SELECT MAX(day) FROM care_done WHERE care = ?", (care_id,)).fetchone()[0]
            if last and not every_day(values):
                if values["next"] == before["next"] and (values["repeat"], values["step"]) != (before["repeat"], before["step"]):
                    row["next"] = following(date.fromisoformat(last), values).isoformat()
                elif values["next"] != before["next"] and row["next"] <= last:
                    raise ValueError("That's already done for that day. Pick a later one for the next time.")
                elif row["next"] <= last:  # it was for every day until now
                    row["next"] = following(date.fromisoformat(last), values).isoformat()
            if not db.execute(f"UPDATE care SET {', '.join(f'{k} = :{k}' for k in row)} WHERE id = :id", row | {"id": care_id}).rowcount:
                raise ValueError(GONE)
            # When only the times move, or how often it comes, what's done today stays done.
            old, new = slots(before), slots(values)
            if old != new and len(old) == len(new):
                moved = [dict(r) for r in db.execute("SELECT * FROM care_done WHERE care = ? AND day = ?", (care_id, today.isoformat()))]
                db.execute("DELETE FROM care_done WHERE care = ? AND day = ?", (care_id, today.isoformat()))
                for r in moved:
                    slot = dict(zip(old, new)).get(r["slot"], r["slot"])
                    db.execute("INSERT OR IGNORE INTO care_done VALUES (?, ?, ?, ?, ?, ?)", (care_id, r["day"], slot, r["who"], r["at"], r["was"]))

    def remove_care(self, care_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM care_done WHERE care = ?", (care_id,))
            db.execute("DELETE FROM care WHERE id = ?", (care_id,))

    def mark(self, care_id: int, day: date, slot: str, who: int, at: float) -> dict | None:
        """Someone did it. If it was already done, nothing changes, and this returns the row that says by whom."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")  # two people can do this at once, and only the first counts
            row = db.execute("SELECT * FROM care WHERE id = ?", (care_id,)).fetchone()
            c = row and dict(row) | {"times": json.loads(row["times"])}
            if not c or slot not in slots(c):
                raise ValueError(GONE)
            there = db.execute("SELECT * FROM care_done WHERE care = ? AND day = ? AND slot = ?", (care_id, day.isoformat(), slot)).fetchone()
            if there:
                return dict(there)
            was = ""
            if every_day(c):
                db.execute("DELETE FROM care_done WHERE care = ? AND day < ?", (care_id, (day - timedelta(KEPT)).isoformat()))
            elif not db.execute("SELECT 1 FROM care_done WHERE care = ? AND day > ?", (care_id, day.isoformat())).fetchone():
                was = c["next"]
                db.execute("UPDATE care SET next = ? WHERE id = ?", (following(day, c).isoformat(), care_id))
            db.execute("INSERT INTO care_done VALUES (?, ?, ?, ?, ?, ?)", (care_id, day.isoformat(), slot, who, at, was))
        return None

    def unmark(self, care_id: int, day: date, slot: str) -> None:
        """It wasn't done after all. What isn't for every day is due again when it was before."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT was FROM care_done WHERE care = ? AND day = ? AND slot = ?", (care_id, day.isoformat(), slot)).fetchone()
            if not row:
                return
            db.execute("DELETE FROM care_done WHERE care = ? AND day = ? AND slot = ?", (care_id, day.isoformat(), slot))
            if row["was"] and not db.execute("SELECT 1 FROM care_done WHERE care = ? AND day > ?", (care_id, day.isoformat())).fetchone():
                db.execute("UPDATE care SET next = ? WHERE id = ?", (row["was"], care_id))

    def forget(self, account_id: int) -> None:
        """Someone left, so what they did stays without their name."""
        with self.db() as db:
            db.execute("UPDATE care_done SET who = ? WHERE who = ?", (LEFT, account_id))

    # Vet visits

    def add_visit(self, pet_id: int, event_id: int) -> None:
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO vet_visits VALUES (?, ?)", (event_id, pet_id))

    def visits(self) -> dict[int, list[dict]]:
        """The reminders for each pet."""
        found = {}
        with self.db() as db:
            for r in db.execute("SELECT events.*, vet_visits.pet FROM vet_visits JOIN events ON events.id = vet_visits.event"):
                found.setdefault(r["pet"], []).append(dict(r))
        return found

    # Alerts

    def alerts(self, now: datetime | None = None) -> list[dict]:
        """As rows for alerts.due. `says` gives the words for one of the days, or nothing if it's done."""
        with self.db() as db:
            rows = [dict(r) for r in db.execute("SELECT care.*, pets.name FROM care JOIN pets ON pets.id = care.pet WHERE alert >= 0")]
            done = {(r["care"], r["day"], r["slot"]) for r in db.execute("SELECT care, day, slot FROM care_done")} if rows else set()

        def says(c, slot, title):
            return lambda day: "" if (c["id"], day.isoformat(), slot) in done else title

        found = []
        for c in rows:
            c["times"] = json.loads(c["times"])
            title = f"{c['name']}: {c['title']}"
            title = say(f"{title} isn't checked off") if c["alert"] else title
            last = c["until"]
            if not every_day(c):  # again for a few days, until someone does it
                nag = (date.fromisoformat(c["next"]) + timedelta(NAG)).isoformat()
                last = min(nag, last or nag)
            for slot in slots(c):
                at = later(slot or (c["times"] or [NINE])[0], c["alert"])
                found.append({"reminder": "care", "alert": 0, "title": title, "location": c["note"], "first_day": c["next"], "repeat": "daily",
                              "step": 1, "pattern": "", "until": last, "start_time": at, "says": says(c, slot, title)})
        return found


def code(slot: str) -> int:
    """A time as a number that never looks like having none."""
    return 1 + int(slot.replace(":", "")) if slot else 0


def near(day: date, today: date) -> str:
    gap = (day - today).days
    words = {0: "today", 1: "tomorrow", -1: "yesterday"}.get(gap)
    return say(words) if words else write(day, "%a, %b %-d" if day.year == today.year or abs(gap) < 180 else "%a, %b %-d, %Y")


def register(app, accounts, store_for, zone, show_time, read_event_form, visit_alerts, years, showing):
    """Returns `caring`, which gives what's to be done today for the widget. `showing` says whether that's on."""

    def everywhere():
        """Each calendar with its store and its clock: their own first, and the shared ones they're in."""
        yield None, g.store, zone()
        for c in g.shared:
            yield c, accounts.shared.store(c), ZoneInfo(c["timezone"])

    def asked():
        """The calendar that ?cal= in the address says, with its store and its clock."""
        store = store_for(request.args.get("cal"))  # checks that they're in it
        return next(x for x in everywhere() if x[1].path == store.path)

    def names(calendar: dict | None, you: str) -> dict[int, str]:
        others = {p["id"]: p["name"] for p in accounts.shared.people(calendar)} if calendar else {}
        return others | {g.user["id"]: you, SCREEN: say("on a screen"), LEFT: say("someone who left")}

    def said(done: dict, called: dict, show_day: str = "") -> str:
        """Such as "7:42 am, sam", on the reader's clock."""
        at = show_time()(datetime.fromtimestamp(done["at"], zone())) if done["at"] else ""
        return ", ".join(x for x in (show_day, at, called.get(done["who"], called[LEFT])) if x)

    def caring() -> list[dict]:
        """Everything for today, what's still to do first. Something for every day that's over isn't there anymore."""
        found, show = [], show_time()
        for c, store, tz in everywhere():
            today = datetime.now(tz).date()
            pets = store.care.all(today, history=False)
            called = names(c, g.user["name"] if c else "") if pets else {}
            for p in pets:
                for t in p["care"]:
                    for slot, done in t["slots"]:
                        time_of = slot or (t["times"] or [""])[0]
                        waiting = not done and not every_day(t) and t["next"] < today
                        when = say(f"Since {near(t['next'], today)}") if waiting else show(time.fromisoformat(time_of)) if time_of else ""
                        found.append({
                            "key": (f"{c['id']}-" if c else "") + str(t["id"] * 10000 + code(slot)), "cal": c and c["id"], "care": t["id"], "slot": slot, "day": today,
                            "title": f"{p['name']}: {t['title']}", "when": when, "done": said(done, called) if done else "", "below": below(when, said(done, called) if done else ""), "order": ("" if waiting else time_of or "~")})
        return sorted(found, key=lambda t: (bool(t["done"]), t["order"]))

    def read_pet(f) -> tuple[str, str, str]:
        name = " ".join(f.get("name", "").split())[:60]
        if not name:
            raise ValueError("Give it a name, such as Miso or the kitchen fern.")
        if f.get("kind") not in KINDS:
            raise ValueError("Pick what it is.")
        return f["kind"], name, "\n".join(" ".join(line.split()) for line in f.get("note", "").strip().splitlines())[:500]

    def read_care(f) -> dict:
        title = " ".join(f.get("title", "").split())[:60]
        if not title:
            raise ValueError("Write what there is to do, such as Food or Water.")
        if f.get("repeat") not in REPEATS:
            raise ValueError("Pick how often it comes back.")
        if f.get("alert") not in map(str, ALERTS):
            raise ValueError("Pick when to be alerted.")
        try:
            first = date.fromisoformat(f.get("next", ""))
            until = date.fromisoformat(f["until"]) if f.get("until") else None
            times = sorted({time.fromisoformat(t).strftime("%H:%M") for t in f.getlist("times") if t})
        except ValueError:
            raise ValueError("Check the dates and times.") from None
        if any(d.year not in years for d in (first, until or first)):
            raise ValueError(f"Use a year from {years[0]} to {years[-1]}.")
        if until and until < first:
            raise ValueError("The last day is before the first one.")
        step, _, _ = repeats.read(f["repeat"], f.get("step", ""), "", first)
        found = {"title": title, "note": " ".join(f.get("note", "").split())[:120], "repeat": f["repeat"], "step": step, "next": first, "until": until, "alert": int(f["alert"])}
        return found | {"times": times[:MOST_TIMES if every_day(found) else 1]}

    def read_number(pet_id: int) -> str:
        return f"{request.args.get('cal') or ''}-{pet_id}"

    def back(pet: str = "", opened: str = ""):
        if request.form.get("back") == "calendar":
            return redirect(url_for("index", month=request.form.get("month") or None, _anchor="w-care"))
        return redirect(url_for("pets_page", open=opened or None, _anchor=f"pet{pet}" if pet else None))

    @app.get("/pets")
    def pets_page():
        found, show, last = [], show_time(), None
        for c, store, tz in everywhere():
            now = datetime.now(tz)
            today, visits, called = now.date(), store.care.visits(), names(c, "you")
            for p in store.care.all(today):
                log = []
                for t in p["care"]:
                    log += [d | {"title": t["title"]} for d in t["log"]]
                    t["how"] = repeats.words(t | {"first_day": t["next"].isoformat()})
                    t["at"] = repeats.listed([show(time.fromisoformat(x)) for x in t["times"]]) if t["times"] else ""
                    t["daily"], t["due"] = every_day(t), near(t["next"], today)
                    t["late"] = not t["daily"] and t["next"] < today
                    t["today"] = [{"slot": slot, "at": show(time.fromisoformat(slot)) if slot else "", "done": done and said(done, called),
                                   "late": not done and bool(slot) and now.strftime("%H:%M") > later(slot, 30)} for slot, done in t["slots"]]
                    t["last"] = next((said(d, called, near(date.fromisoformat(d["day"]), today)) for d in t["log"] if d["day"] < today.isoformat()), "")
                log.sort(key=lambda d: (d["day"], d["at"], d["slot"]), reverse=True)
                coming, past = [], None
                for v in visits.get(p["id"], ()):
                    day = next(days_of(v, today, END), None)
                    if day:
                        coming.append(v | {"on": day, "words": near(day, today) + (f", {show(time.fromisoformat(v['start_time']))}" if v["start_time"] else "")})
                    else:
                        past = max(past or date.min, date.fromisoformat(v["first_day"]))
                found.append(p | {
                    "cal": c and c["id"], "on": c, "key": f"{c['id'] if c else ''}-{p['id']}", "today": today, "zone": tz.key if tz.key != zone().key else "",
                    "visits": sorted(coming, key=lambda v: (v["on"], v["start_time"] or "")), "visited": past and near(past, today), "left": sum(t["left"] for t in p["care"]),
                    "log": [(d["title"], show(time.fromisoformat(d["slot"])) if d["slot"] else "", said(d, called, near(date.fromisoformat(d["day"]), today)), d["care"], d["day"], d["slot"]) for d in log[:RECENT]],
                    "first": FIRST.get(p["kind"], USUAL) | {"next": today, "alert": 60}})
                last = c and c["id"]
        found.sort(key=lambda p: (p["kind"] == "plant", p["name"].casefold()))
        return render_template(
            "pets.html", page="more", showing=showing(), pets=found, left=sum(p["left"] for p in found), kinds=KINDS, repeats=REPEATS, alerts=ALERTS, ideas=IDEAS, most_times=MOST_TIMES,
            last=last or "", visit_alerts={k: visit_alerts[k] for k in VISIT_ALERTS}, opened=request.args.get("open", ""), phones=len(accounts.phones(g.user["id"])))

    @app.post("/pets")
    def add_pet():
        with telling():
            cal = request.form.get("calendar", "")
            key = f"{cal}-{store_for(cal).care.add_pet(*read_pet(request.form))}"
            return back(key, f"care{key}")
        return back()

    @app.post("/pets/<int:pet_id>")
    def change_pet(pet_id):
        key = read_number(pet_id)
        with telling():
            values, (_, source, tz) = read_pet(request.form), asked()
            source.care.change_pet(pet_id, *values)
            to = request.form.get("calendar", request.args.get("cal", ""))
            target = store_for(to)
            if target.path != source.path:
                coming = any(next(days_of(v, datetime.now(tz).date(), END), None) for v in source.care.visits().get(pet_id, ()))
                key = f"{to}-{source.care.move(pet_id, target.care)}"
                if coming:
                    flash(f"{values[1]} moved. Vet visits stay on the calendar they're on, and you can change that under Reminders.")
            return back(key)
        return back(key, f"change{key}")

    @app.post("/pets/<int:pet_id>/delete")
    def delete_pet(pet_id):
        asked()[1].care.remove_pet(pet_id)
        return back()

    @app.post("/pets/<int:pet_id>/care")
    @app.post("/pets/<int:pet_id>/care/<int:care_id>")
    def save_care(pet_id, care_id=None):
        key, (_, store, tz) = read_number(pet_id), asked()
        with telling():
            store.care.save_care(read_care(request.form), datetime.now(tz).date(), pet_id, care_id)
            return back(key)
        return back(key, f"task{request.args.get('cal') or ''}-{care_id}" if care_id else f"care{key}")

    @app.post("/pets/<int:pet_id>/care/<int:care_id>/delete")
    def delete_care(pet_id, care_id):
        asked()[1].care.remove_care(care_id)
        return back(read_number(pet_id))

    @app.post("/pets/care/<int:care_id>/done")
    def mark_care(care_id):
        """Done today or on an earlier day, or not after all."""
        f, (c, store, tz) = request.form, asked()
        now = datetime.now(tz)
        pet = ""
        with telling():
            try:
                day = date.fromisoformat(f["day"]) if f.get("day") else now.date()
            except ValueError:
                raise ValueError("Pick a day for it.") from None
            one = store.care.one(care_id)
            pet = read_number(one["pet"])
            if not now.date() - timedelta(KEPT) < day <= now.date():
                raise ValueError("Pick today or a day before it.")
            if f.get("done") != "1":
                store.care.unmark(care_id, day, f.get("slot", ""))
            elif there := store.care.mark(care_id, day, f.get("slot", ""), g.user["id"], clock.time() if day == now.date() else 0):
                if there["who"] != g.user["id"]:  # a page can be open for a while
                    flash(f"{store.care.pet(one['pet'])['name']}: {one['title']} was already done ({said(there, names(c, 'you'))}).")
        return back(pet)

    @app.post("/pets/<int:pet_id>/visit")
    def add_visit(pet_id):
        """A vet visit is a reminder on the same calendar, so it shows there and alerts like any other."""
        key, (_, store, _) = read_number(pet_id), asked()
        with telling():
            f, pet = request.form, store.care.pet(pet_id)
            if f.get("alert") not in map(str, VISIT_ALERTS):
                raise ValueError("Pick when to be alerted.")
            start = f.get("start_time", "")
            values = read_event_form({"title": f"{pet['name']}: {' '.join(f.get('title', '').split())[:100] or 'vet visit'}", "first_day": f.get("first_day", ""), "start_time": start,
                                      "all_day": "" if start else "1", "location": f.get("location", "")})
            store.care.add_visit(pet_id, store.save_event(values | {"reminder": "vet", "alert": int(f["alert"])}))
            return back(key)
        return back(key, f"visit{key}")

    return caring
