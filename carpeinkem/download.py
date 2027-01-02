"""Download my data: one zip with everything someone has put in, in files that open elsewhere.

SHEETS says what happens to every table in a person's database, and SITE to the ones about them in accounts.db. Anything
new that the site saves needs a line here: each column is either in the download or in `left`, with the reason.
tests/test_download.py fails until it is, and Start here.txt in the zip and the privacy page say what's left out.

Only rows that are theirs may get in. In a table that several people have rows in, `whose` is the column with the
account's number. What's on a shared calendar belongs to everyone on it, so it's only added when they ask, and nobody
else's travel times and no guest's reply come along.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import threading
import zipfile
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable, NamedTuple
from zoneinfo import ZoneInfo

import icalendar
from flask import Response, flash, g, redirect, render_template, request, url_for

from . import bills, care, checkins, decor, moods, repeats, schedules, shelf, trip_plans, trips
from .google import rule
from .languages import say, shown as in_words
from .languages.dates import write
from .store import BIG_DAYS, REMINDERS

AT_ONCE = 2  # downloads on the whole site, since each one keeps a thread busy until it's done
SECRET = "opens something, like a password"
NUMBER = "only a number the site uses"
UPKEEP = "only for the site's own upkeep"


class Sheet(NamedTuple):
    """What the download has of one table. Everything.json gets the columns as they're saved. The spreadsheet gets the ones with
    a heading, as they are or the way a function of the value and a Names writes them."""

    table: str
    name: str  # of the spreadsheet, or empty to be only in Everything.json
    about: str
    columns: dict[str, str | tuple[str, Callable]]
    left: dict[str, str] = {}  # columns that stay out, and why
    order: str = "rowid"
    whose: str = ""  # the column with the account's number, where several people have rows
    private: bool = False  # stays out of the copy of a shared calendar
    # Each row's JPEG gets a file of its own: the column it's in, or for one kept outside the database, a function of the store and the row.
    picture: str | Callable = ""
    picture_name: Callable = lambda row: row["name"].rsplit(".", 1)[0]  # without the ending


def called(table: str) -> Callable:
    """Writes the number of a row somewhere else as its name."""
    return lambda value, names: names.get(table, value)


def yes(value, _) -> str:
    return say("Yes") if value else ""


def money(cents, _):
    return "" if cents is None else cents / 100


def sign(look: str, _) -> str:
    return look.replace("#", "").strip()


def listed(text: str, _) -> str:
    return ", ".join(map(str, json.loads(text))) if text else ""


SHEETS = (
    Sheet("events", "Events", "Your events and reminders. They're also in Calendar.ics.", {
        "id": "", "title": "Event", "location": "Place", "first_day": "First day", "last_day": "Last day", "start_time": "Starts", "end_time": "Ends",
        "repeat": ("Repeats", lambda v, _: repeats.REPEATS[v] if v != "none" else ""), "step": "", "pattern": "", "until": "Until",
        "reminder": ("Reminder", lambda v, _: REMINDERS.get(v, v)), "alert": "",
        "who": ("For", lambda v, names: ", ".join(names.get("people", key) for key in json.loads(v)) if v else "")}, order="first_day, id"),
    Sheet("big_days", "Big days", "Birthdays, anniversaries and other big days. They're also in Calendar.ics.", {
        "id": "", "kind": "Kind", "name": "Name", "month": "Month", "day": "Day", "year": ("Year, if it's only once", lambda v, _: v or ""),
        "since": ("First year", lambda v, _: v or "")}, order="month, day"),
    Sheet("gifts", "Gift ideas", "What you saved for big days.", {
        "id": "", "big_day": ("Big day", called("big_days")), "idea": "Idea", "got": "Got it for"}),
    Sheet("parties", "Invites", "The events you invited people to, and what the invite says.", {
        "event": ("Event", called("events")), "host": "From", "note": "Note"},
        {"token": "is the invite's link, and anyone who has it can open the invite", "clock": UPKEEP}),
    Sheet("guests", "Guests", "Replies to your invites.", {
        "id": "", "event": ("Event", called("events")), "name": "Name", "answer": "Coming", "people": "People", "words": "Message",
        "at": ("Replied", lambda v, names: names.moment(v))}, {"token": SECRET, "seen": UPKEEP}, private=True),
    Sheet("shared_countdowns", "Countdowns", "The countdowns you made to share, and what each page says.", {
        "id": "", "title": "Name", "day": "Day", "start": "Time", "zone": "Time zone", "icon": "Picture", "note": "Note", "host": "From", "theme": "Colors"},
        {"token": "is the countdown's link, and anyone who has it can open it"}, order="day, id"),
    Sheet("trips", "Travel times", "How many minutes away you said an event is.", {
        "event": ("Event", called("trips")), "minutes": "Minutes"}, {"account": NUMBER}, whose="account"),
    Sheet("bills", "Renewals and bills", "Subscriptions, free trials and bills.", {
        "id": "", "kind": ("Kind", lambda v, _: bills.KINDS.get(v, v)), "title": "Name", "cents": ("Price", money), "money": ("Currency", sign),
        "first_day": "Date", "repeat": ("Repeats", lambda v, _: bills.REPEATS.get(v, v)), "step": "", "pattern": "", "until": "Until",
        "ahead": ("Heads-up", lambda v, _: bills.AHEAD.get(v, v)), "handled": "", "paid": "Last paid"}, order="first_day, id"),
    Sheet("pets", "Pets and plants", "Your pets and plants. Vet visits are with your events.", {"id": "", "kind": ("Kind", lambda v, _: care.KINDS.get(v, v)), "name": "Name", "note": "Good to know"}),
    Sheet("care", "Pet and plant care", "What each pet and plant needs, and when.", {
        "id": "", "pet": ("For", called("pets")), "title": "What", "note": "How much", "step": "Every", "repeat": ("Days, weeks, months or years", lambda v, _: care.REPEATS.get(v, v)),
        "times": ("At", listed), "next": "Due, or the first day", "until": "Last day", "alert": ("Alert", lambda v, _: care.ALERTS.get(v, v))}, order="pet, id"),
    Sheet("care_done", "Pet and plant care done", "Each time something was checked off. It doesn't say by whom.", {
        "care": ("What", called("care")), "day": "Day", "slot": "For", "at": ("Checked off", lambda v, names: names.moment(v))}, {"who": NUMBER, "was": UPKEEP}, order="day, slot"),
    Sheet("vet_visits", "", "", {"event": "", "pet": ""}),
    Sheet("todos", "To-dos", "To-dos and chores.", {
        "id": "", "title": "To-do", "every": ("Every so many days", lambda v, _: v or ""), "done": "Last done", "turns": ("Whose turn, next one first", listed),
        "moved": "", "moves": ""}),
    Sheet("groceries", "Groceries", "Your grocery list.", {"id": "", "title": "Item", "got": "Got it on"}),
    Sheet("notes", "Sticky notes", "The notes beside your calendar.", {"id": "", "body": "Note", "until": "Up until", "down": "Taken down"}),
    Sheet("dinners", "Dinners", "What's for dinner, for the days the site still has.", {"day": "Day", "title": "Dinner"}, order="day"),
    Sheet("meals", "Meal ideas", "Dinners you like and what goes in them.", {
        "id": "", "title": "Meal", "items": ("Ingredients", listed), "had": "Last had"}),
    Sheet("turned_down", "", "", {"day": "", "meal": ""}),
    Sheet("habits", "Habits", "Your habits, the app each one opens, and when it nudges you.", {"id": "", "name": "Habit", "opens": "Opens", "nudge": "Nudge at"}),
    Sheet("habit_days", "Habit days", "A line for each day you ticked a habit.", {"habit": ("Habit", called("habits")), "day": "Day"}, order="habit, day"),
    Sheet("routine_steps", "Routines", "The steps of your morning and evening routines.", {
        "id": "", "part": ("Routine", lambda v, _: v.capitalize()), "spot": "", "title": "Step", "done": "Last done"}, order="part DESC, spot, id"),
    Sheet("focus_times", "Focus timer", "How long you worked on what.", {
        "id": "", "day": "Day", "title": "What", "secs": ("Minutes", lambda v, _: round(v / 60)), "planned": ("Minutes planned", lambda v, _: v or ""), "todo": "", "over": ""},
        {"since": UPKEEP}, order="day, id"),
    Sheet("photos", "", "", {"id": "", "name": ""}, picture="jpeg"),
    Sheet("journal", "Journal", "Your journal, one line a day.", {
        "day": "Day", "line": "Line", "star": ("Starred", yes), "ask": "The question it answers"}, order="day"),
    Sheet("moods", "Moods", "The color you gave each day.", {"day": "Day", "color": ("Mood", called("moods"))}, order="day"),
    Sheet("day_photos", "Photo a day", "The words with each day's photo. The photos themselves are in the Photos folder.", {"day": "Day", "caption": "Words"},
          {"name": UPKEEP, "width": UPKEEP, "height": UPKEEP}, order="day",
          picture=lambda store, row: store.photos.picture(date.fromisoformat(row["day"])), picture_name=lambda row: row["day"]),
    Sheet("backdrops", "", "", {"id": "", "name": ""}, picture=lambda store, row: store.backdrops.picture(row["name"]), picture_name=lambda row: f"Background {row['id']}"),
    Sheet("decor", "Stickers and washi tape", "How you decorated each day.", {
        "day": "Day", "stickers": ("Stickers", lambda v, _: ", ".join(decor.STICKERS.get(s, s) for s in v.split())), "tape": "Tape"}, order="day", private=True),
    Sheet("small_wins", "Small wins", "Your small wins.", {"id": "", "day": "Day", "title": "Win"}, order="day, id"),
    Sheet("someday", "Someday", "Things to do that don't have a day yet.", {"id": "", "title": "To do"}),
    Sheet("goals", "Goals", "Your goals for each year.", {"id": "", "year": "Year", "title": "Goal", "why": "Why", "done": "Reached"}, order="year, id"),
    Sheet("goal_steps", "Goal steps", "The steps of each goal.", {"id": "", "goal": ("Goal", called("goals")), "title": "Step", "done": "Done"}, order="goal, id"),
    Sheet("resets", "Monthly resets", "The focus you picked for each month.", {"month": "Month", "focus": "Focus"}, order="month"),
    Sheet("shelf", "Books, shows and movies", "What you've finished, with your stars.", {
        "id": "", "kind": ("Kind", lambda v, _: shelf.KINDS.get(v, v)), "title": "Title", "who": "By", "day": "Finished",
        "stars": ("Stars", lambda v, _: v or ""), "note": "What you thought"}, order="day, id"),
    Sheet("books", "Your year as a book", "What you wrote at the front of each year's book.", {
        "year": "Year", "title": "Title", "name": "Name on the cover", "opening": "Opening words"}, order="year"),
    Sheet("book_left_out", "", "", {"what": ""}),
    Sheet("savings", "Savings goals", "What you're saving for.", {
        "id": "", "title": "Goal", "cents": ("Amount", money), "money": ("Currency", sign), "until": "By", "color": "", "fill": "", "ball": ""}),
    Sheet("savings_moves", "Savings, in and out", "What you put in each jar. Less than 0 is what you took out.", {
        "id": "", "jar": ("Goal", called("savings")), "day": "Day", "cents": ("Amount", money)}, order="jar, day, id"),
    Sheet("checkins", "Wellbeing check-ins", "Your answers, from 1 to 5. More is always better.", {
        "day": "Day", "pace": ("How often", lambda v, _: checkins.PACES.get(v, v)), "ask": ("About", lambda v, _: checkins.ASKS[v][0] if v in checkins.ASKS else v),
        "answer": "Answer"}, order="day"),
    Sheet("collections", "", "", {"id": "", "name": "", "checks": ""}),
    Sheet("collected", "Collections", "Your own lists, with everything on them.", {
        "id": "", "collection": ("Collection", called("collections")), "title": "Thing", "note": "Note", "link": "Link", "done": ("Checked off", yes)}, order="collection, id"),
    Sheet("trip_plans", "Trips", "Your trips and their dates.", {
        "id": "", "title": "Trip", "first_day": "First day", "last_day": "Last day", "note": "Note", "shown": ("On the calendar", yes)}, order="first_day, id"),
    Sheet("trip_days", "Trip plans", "What you planned for each day of a trip.", {
        "id": "", "trip": ("Trip", called("trip_plans")), "day": "Day", "time": "Time", "title": "Plan", "note": "Place or note"}, order="trip, day, time, id"),
    Sheet("trip_bookings", "Trip bookings", "Your bookings, with their confirmation codes.", {
        "id": "", "trip": ("Trip", called("trip_plans")), "kind": ("Kind", lambda v, _: trip_plans.KINDS[v].name if v in trip_plans.KINDS else v), "title": "Name",
        "day": "Starts on", "time": "Starts at", "until": "Ends on", "until_time": "Ends at", "code": "Code", "link": "Link", "note": "Address or note"}, order="trip, day, time, id"),
    Sheet("trip_packing", "Trip packing", "What to pack for each trip.", {
        "id": "", "trip": ("Trip", called("trip_plans")), "title": "Thing", "done": ("Packed", yes)}, order="trip, id"),
    Sheet("schedules", "Shifts and timetables", "Your work shifts and school timetables. The days they come to aren't saved, only the pattern.", {
        "id": "", "kind": ("Kind", lambda v, _: schedules.KINDS.get(v, v)), "title": "Name", "first_day": "First day", "until": "Last day", "length": "Days until it starts over",
        "turns": ("Only school days count", yes), "pattern": ("Shift on each day", lambda v, names: ", ".join(names.get("schedule_parts", i) or say(schedules.OFF) for i in json.loads(v))),
        "shown": "", "alert": ("Alert", lambda v, _: schedules.ALERTS.get(v, v)), "who": ("For", lambda v, names: ", ".join(names.get("people", key) for key in json.loads(v)) if v else "")}),
    Sheet("schedule_parts", "Shifts and lessons", "The kinds of shift, and the lessons on each day. Day 1 is a Monday where a timetable goes by the week.", {
        "id": "", "schedule": ("On", called("schedules")), "day": ("Day, for lessons", lambda v, _: v + 1), "title": "Name", "start_time": "Starts", "end_time": "Ends", "place": "Place"}, order="schedule, day, start_time, id"),
    Sheet("schedule_changes", "Days off and swaps", "Days off, breaks and swapped shifts.", {
        "id": "", "schedule": ("On", called("schedules")), "first_day": "First day", "last_day": "Last day", "part": ("Instead", lambda v, names: names.get("schedule_parts", v) or say(schedules.OFF)), "note": "Note"}, order="schedule, first_day, id"),
    Sheet("last_things", "", "", {"id": "", "title": ""}),
    Sheet("saved_looks", "", "", {"id": "", "name": "", "look": ""}),
    Sheet("last_times", "Last time I", "The days you did each thing.", {"thing": ("What", called("last_things")), "day": "Day"}, order="thing, day"),
    Sheet("links", "", "", {"id": "", "name": ""}, {
        "url": "is private, and anyone who has it can read that calendar", "events": "are in a calendar file of their own",
        "fetched": UPKEEP, "tried": UPKEEP, "error": UPKEEP}),
    Sheet("google_accounts", "", "", {"id": "", "name": ""}, {
        "refresh": SECRET, "access": SECRET, "expires": UPKEEP, "listed": UPKEEP, "stopped": UPKEEP}),
    Sheet("google_calendars", "", "", {"id": "", "account": "", "google_id": "", "name": "", "writable": "", "shown": ""}, {
        "events": "are in a calendar file of their own", "edits": UPKEEP, "fetched": UPKEEP, "tried": UPKEEP, "error": UPKEEP}),
)
# Tables that stay out as a whole, and why.
LEFT_OUT = {
    "settings": "is under “settings” in Everything.json",
    "period_box": "is locked, and its own page has a button that saves the dates once they're unlocked",
}
# The same for accounts.db. Every one of these needs `whose`.
SITE = (
    Sheet("accounts", "", "", {"name": "", "joined": "", "owner": ""}, {"id": NUMBER, "password": SECRET, "screen_key": SECRET}, whose="id"),
    Sheet("emails", "", "", {"email": "", "pending": ""}, {"account": NUMBER, "code": SECRET, "expires": UPKEEP, "tries": UPKEEP}, whose="account"),
    Sheet("screens", "", "", {"kind": "", "name": "", "added": "", "seen": ""}, {"id": NUMBER, "account": NUMBER, "key": SECRET}, whose="account"),
    Sheet("phones", "", "", {"name": "", "added": ""}, {
        "id": NUMBER, "account": NUMBER, "token": SECRET, "endpoint": SECRET, "p256dh": SECRET, "auth": SECRET, "site": UPKEEP, "checked": UPKEEP}, whose="account"),
    Sheet("members", "", "", {"calendar": "", "joined": "", "shows": ""}, {"account": NUMBER}, whose="account"),
    Sheet("sent_looks", "", "", {"name": "", "look": "", "sent": ""}, {"id": NUMBER, "sender": NUMBER, "receiver": NUMBER}, whose="receiver"),
)
SITE_LEFT_OUT = {
    "invites": "has links that open an account", "party_links": "has the links of invites", "countdown_links": "has the links of countdowns", "two_step": SECRET, "backup_codes": SECRET,
    "meta": "is about the site, not a person", "shared": "belongs to everyone on a shared calendar",
    "relatives": "belongs to everyone on a shared calendar",
}


class Names:
    """What to call the rows of other tables."""

    TITLES = {"events": "title", "big_days": "name", "goals": "title", "habits": "name", "collections": "name", "last_things": "title", "savings": "title", "trip_plans": "title", "schedules": "title", "schedule_parts": "title", "pets": "name"}

    def __init__(self, store, zone: ZoneInfo, people: dict[str, str]):
        self.zone, self._found = zone, {"people": people}
        with store.db() as db:
            for table, column in self.TITLES.items():
                self._found[table] = dict(db.execute(f"SELECT id, {column} FROM {table}").fetchall())
            self._found["care"] = dict(db.execute("SELECT care.id, pets.name || ': ' || care.title FROM care JOIN pets ON pets.id = care.pet").fetchall())
        words = moods.NAMES | store.settings()["mood_names"]
        self._found["moods"] = {color: f"{word} ({color})" if word else color for color, word in words.items()}
        away = {str(k): title for k, title in self._found["events"].items()}
        for link in store.links():
            away |= {trips.in_link(link["id"], row[0], row[3]): row[0] for row in json.loads(link["events"] or "[]")}
        for c in google_calendars(store):
            away |= {trips.in_google(c["id"], e["id"], e["series"]): e["row"][0] for e in json.loads(c["events"] or "[]")}
        self._found["trips"] = away

    def get(self, table: str, key) -> str:
        return self._found[table].get(key, "")

    def moment(self, seconds: float) -> str:
        return datetime.fromtimestamp(seconds, self.zone).strftime("%Y-%m-%d %H:%M") if seconds else ""


def google_calendars(store) -> list[dict]:
    with store.db() as db:
        return [dict(r) for r in db.execute("SELECT id, name, events FROM google_calendars WHERE events IS NOT NULL ORDER BY id")]


def rows(db, sheet: Sheet, account_id: int) -> list[dict]:
    """The rows that are this person's, without what's left out."""
    where, values = (f"WHERE {sheet.whose} = ?", (account_id,)) if sheet.whose else ("", ())
    return [dict(r) for r in db.execute(f"SELECT {', '.join(sheet.columns)} FROM {sheet.table} {where} ORDER BY {sheet.order}", values)]


# Files

def safe(value):
    """A spreadsheet program runs text that starts like a formula, and some of it was typed by guests and others on a shared calendar."""
    return "'" + value if isinstance(value, str) and value.lstrip()[:1] in tuple("=+-@") else value


def spreadsheet(heads: list[str], lines: list[list]) -> bytes:
    text = io.StringIO()
    csv.writer(text).writerows([heads, *([safe(v) for v in line] for line in lines)])
    return text.getvalue().encode("utf-8-sig")  # the mark at the start is how Excel knows it's UTF-8


def sheet_file(sheet: Sheet, found: list[dict], names: Names) -> bytes:
    heads = {c: h if isinstance(h, tuple) else (h, lambda v, _: v) for c, h in sheet.columns.items()}
    shown = {c: h for c, h in heads.items() if h[0]}
    return spreadsheet([say(h) for h, _ in shown.values()], [[in_words(write(r[c], names)) for c, (_, write) in shown.items()] for r in found])


def file_name(name: str) -> str:
    """A name people typed, without what a computer can't have in a file's name."""
    return re.sub(r'[\s\x00-\x1f\x7f<>:"/\\|?*]+', " ", name).strip(" .")[:80] or say("Untitled")


def calendar_file(events: list[icalendar.Event], name: str, zones: bool = False) -> bytes:
    made = icalendar.Calendar()
    made.add("prodid", "-//Carpe Inkem//EN")
    made.add("version", "2.0")
    made.add("x-wr-calname", name)
    for event in events:
        made.add_component(event)
    if zones:
        made.add_missing_timezones()
    return made.to_ical()


def ics_event(uid: str, title: str, start, end, location: str = "") -> icalendar.Event:
    event = icalendar.Event()
    # The same each time, so bringing a newer download into a calendar program changes what's there instead of doubling it.
    event.add("uid", hashlib.sha256(uid.encode()).hexdigest()[:32] + "@carpeinkem")
    event.add("dtstamp", datetime.now(timezone.utc))
    event.add("summary", title)
    event.add("dtstart", start)
    if end != start:
        event.add("dtend", end)
    if location:
        event.add("location", location)
    return event


def own_calendar(events: list[dict], big_days: list[dict], zone: ZoneInfo, uid: str, name: str, today: date) -> bytes:
    """What was added here, with how it repeats and when it alerts."""
    made = []
    for r in events:
        first, last = date.fromisoformat(r["first_day"]), date.fromisoformat(r["last_day"])
        if r["start_time"]:
            start, end = (datetime.combine(d, time.fromisoformat(t), zone) for d, t in ((first, r["start_time"]), (last, r["end_time"])))
        else:
            start, end = first, last + timedelta(1)
        event = ics_event(f"{uid} event {r['id']}", r["title"], start, end, r["location"])
        for line in rule(r, zone):
            event.add("rrule", icalendar.vRecur.from_ical(line.removeprefix("RRULE:")))
        if r["reminder"]:
            event.add("categories", [REMINDERS.get(r["reminder"], r["reminder"])])
            if r["alert"] >= 0:
                alarm = icalendar.Alarm()
                alarm.add("action", "DISPLAY")
                alarm.add("description", r["title"])
                alarm.add("trigger", -timedelta(minutes=r["alert"]))
                event.add_component(alarm)
        made.append(event)
    for b in big_days:
        year = b["year"] or b["since"] or today.year
        if (b["month"], b["day"]) == (2, 29):
            year = next(y for y in range(year, year - 9, -1) if y % 4 == 0 and (y % 100 or y % 400 == 0))
        day = date(year, b["month"], b["day"])
        event = ics_event(f"{uid} big day {b['id']}", BIG_DAYS[b["kind"]][0].format(b["name"]), day, day + timedelta(1))
        if not b["year"]:
            event.add("rrule", icalendar.vRecur.from_ical(repeats.rule({"repeat": "yearly", "step": 1, "pattern": "", "first_day": day.isoformat()})))
        made.append(event)
    return calendar_file(made, name, zones=True)


def copied_calendar(found: list[list], uid: str, name: str) -> bytes:
    """A linked or Google calendar, from the copy the site has: rows from feed.expand, one for each time something happens."""
    made = []
    for title, s, e, location, *_ in found:
        start, end = (date.fromisoformat(t) if len(t) == 10 else datetime.fromisoformat(t) for t in (s, e))
        if len(s) == 10 and end <= start:
            end = start + timedelta(1)
        start, end = (t.astimezone(ZoneInfo("UTC")) if isinstance(t, datetime) and t.tzinfo else t for t in (start, end))
        made.append(ics_event(f"{uid} {title} {s}", title, start, end, location))
    return calendar_file(made, name)


class File(NamedTuple):
    name: str
    about: str  # for Start here.txt, or empty for none. One without data is only a line there, for a folder.
    data: bytes | Callable[[], bytes]  # photos are read one at a time, when it's their turn


START = """Your data from Carpe Inkem, saved on {day}

This is a copy. Nothing on the site changed, and nothing here updates by itself.
It isn't locked, so keep it somewhere only you can open.

WHAT'S HERE

{files}

The .ics files open in Google Calendar, Apple Calendar, Outlook and most other calendar programs. The .csv files open in
any spreadsheet program. Text that starts with =, +, - or @ has a ' in front there, so a program can't take it for a formula.

WHAT ISN'T HERE

- Passwords, keys, sign-in codes, and the addresses of your screens, invites and linked calendars. Each of those opens
  something, so they shouldn't be lying around in a file.
- Period tracking, if you use it. The site can't read those dates. To save them, open that page, unlock it, and choose
  "Save a copy of my dates".
- {shared}
"""
WITHOUT = "What's on calendars you share, apart from your own travel times. It belongs to everyone on them. You can add it when you download."
WITH = "On calendars you share: other people's travel times, and guests' replies to invites. Those are theirs."


def collect(accounts, account: dict, zone: ZoneInfo, today: date, shared: bool, site: str) -> list[File]:
    """Everything that goes in the zip. `shared` adds what's on the shared calendars they're in."""
    store, files, me = accounts.store(account), [], account["id"]
    settings = store.settings()
    calendars = accounts.shared.of(me)

    def take(source, folder: str, zone: ZoneInfo, people: dict, sheets, uid: str, name: str) -> dict[str, list[dict]]:
        found, names = {}, Names(source, zone, people)
        with source.db() as db:
            for sheet in sheets:
                found[sheet.table] = rows(db, sheet, me)
        for sheet in sheets:
            if sheet.name and found[sheet.table]:
                files.append(File(f"{folder}{say(sheet.name)}.csv", "" if folder else say(sheet.about), sheet_file(sheet, found[sheet.table], names)))
            if sheet.picture:
                for r in found[sheet.table]:
                    files.append(File(f"{folder}{say('Photos')}/{file_name(sheet.picture_name(r))}.jpg", "", picture(source, sheet, r)))
        if found.get("events") or found.get("big_days"):
            files.append(File(f"{folder}{say('Calendar')}.ics", "" if folder else say("Your events, reminders and big days, for a calendar program."),
                              own_calendar(found.get("events", []), found.get("big_days", []), zone, uid, name, today)))
        return found

    mine = take(store, "", zone, {}, SHEETS, f"{site} {account['joined']}", "Carpe Inkem")
    copies = [("Linked", l["id"], l["name"], json.loads(l["events"] or "[]")) for l in store.links()]
    copies += [("Google", c["id"], c["name"], [e["row"] for e in json.loads(c["events"])]) for c in google_calendars(store)]
    for kind, number, name, found in copies:
        if found:
            files.append(File(say(f"{kind} calendars") + f"/{file_name(name)}.ics", say(f"The site's copy of {name}, from about a year back to two years ahead."),
                              copied_calendar(found, f"{site} {account['joined']} {kind} {number}", name)))
    together = []
    for c in calendars:
        people = {p["key"]: p["name"] for p in accounts.family.people(c)}
        sheets = [s for s in SHEETS if (s.whose or shared) and not s.private]
        folder = f"{say('Shared calendars')}/{file_name(c['name'])} {c['id']}/"  # two can have the same name
        theirs = take(accounts.shared.store(c), folder, ZoneInfo(c["timezone"]), people, sheets, f"{site} shared {c['id']}", c["name"])
        if any(f.name.startswith(folder) for f in files):
            files.append(File(folder, say(f"What's on {c['name']}, including what others put there." if shared else f"Your travel times for {c['name']}."), b""))
        together.append({"name": c["name"], "timezone": c["timezone"], "you_manage_it": c["manager"] == me} | theirs)

    with accounts.db() as db:
        about = {s.table: rows(db, s, me) for s in SITE}
    two_step = accounts.two_step.on(me)
    clock = lambda t: datetime.fromtimestamp(t, zone).strftime("%Y-%m-%d")
    place = settings["weather_place"]
    facts = [("User name", account["name"]), ("Joined", clock(account["joined"])), ("Email", "".join(e["email"] for e in about["emails"])),
             ("Two-step sign-in", say("On") if two_step else say("Off")), ("Time zone", settings["timezone"]), ("Your birthday", settings["birthday"]),
             ("Place for the weather", place and place["name"])]
    facts += [("Screen", s["name"]) for s in about["screens"]] + [("Gets alerts", p["name"]) for p in about["phones"]]
    facts += [("Shared calendar", c["name"] + (f" {say('(you manage it)')}" if c["manager"] == me else "")) for c in calendars]
    facts += [("Invited to", c["name"]) for c in accounts.shared.of(me, joined=False)]
    files.append(File(f"{say('Account')}.csv", say("Your account, screens and devices, and the calendars you share."), spreadsheet([say("What"), say("Yours")], [[say(f[0]), f[1]] for f in facts if f[1]])))

    if any(f"/{say('Photos')}/" in f"/{f.name}" for f in files):
        files.append(File(f"{say('Photos')}/", say("Your photos, at the size the site keeps them."), b""))
    everything = {"saved_on": today.isoformat(), "account": about | {"two_step_sign_in": two_step}, "settings": settings_of(settings), "yours": mine, "shared_calendars": together}
    files.append(File(f"{say('Everything')}.json", say("All of it in one file, exactly as it's saved, settings too. Mostly useful to a program."),
                      json.dumps(everything, ensure_ascii=False, indent=1).encode()))
    guide = "\n".join(f"- {f.name}: {f.about}" for f in sorted(files, key=lambda f: ("/" in f.name, f.name)) if f.about)
    files.insert(0, File(f"{say('Start here')}.txt", "", say(START).format(day=write(today, "%B %-d, %Y"), files=guide, shared=say(WITH if shared else WITHOUT)).replace("\n", "\r\n").encode("utf-8-sig")))
    return [f for f in files if f.data]


def settings_of(settings: dict) -> dict:
    """Without the copies of the forecast, which are about the weather and not about them."""
    return {k: v for k, v in settings.items() if k not in ("forecast", "forecast_shown")}


def picture(store, sheet: Sheet, row: dict) -> Callable[[], bytes]:
    """Reads it later. Empty if it was removed a moment ago."""
    def read() -> bytes:
        if callable(sheet.picture):
            return sheet.picture(store, row) or b""
        with store.db() as db:
            found = db.execute(f"SELECT {sheet.picture} FROM {sheet.table} WHERE id = ?", (row["id"],)).fetchone()
        return found[0] if found else b""
    return read


class Pipe(io.RawIOBase):
    """Catches what the zip writes, so it goes out as it's made. It's never whole in memory, and never on the disk unlocked."""

    def __init__(self):
        self.waiting = []

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        self.waiting.append(bytes(data))
        return len(data)

    def take(self) -> bytes:
        found, self.waiting = b"".join(self.waiting), []
        return found


def zipped(files: list[File], now: datetime):
    pipe, used = Pipe(), set()
    with zipfile.ZipFile(pipe, "w") as made:
        for f in files:
            data = f.data() if callable(f.data) else f.data
            if not data:
                continue
            stem, dot, ending = f.name.rpartition(".")
            name, n = f.name, 1
            while name.casefold() in used:
                n += 1
                name = f"{stem} {n}{dot}{ending}"
            used.add(name.casefold())
            info = zipfile.ZipInfo(name, now.timetuple()[:6])
            info.external_attr = 0o600 << 16
            made.writestr(info, data, zipfile.ZIP_STORED if ending == "jpg" else zipfile.ZIP_DEFLATED)
            yield pipe.take()
    yield pipe.take()


def register(app, accounts, check_password, check_code, zone, today):
    room = threading.BoundedSemaphore(AT_ONCE)

    @app.route("/account/download", methods=["GET", "POST"])
    def download_page():
        two_step = accounts.two_step.on(g.user["id"])
        if request.method == "GET":
            return render_template("download.html", page="account", two_step=two_step, shared=g.shared)
        again = redirect(url_for("download_page"))
        # Before the code, which only works once.
        if not room.acquire(blocking=False):
            flash("Someone else is saving theirs right now. Try again in a minute.")
            return again
        try:
            # It's everything at once, so an open browser isn't enough.
            check_password()
            news = check_code(g.user, request.form.get("code", "")) if two_step else ""
        except ValueError as error:
            room.release()
            flash(str(error))
            return again
        except BaseException:
            room.release()
            raise
        try:
            files = collect(accounts, g.user, zone(), today(), "shared" in request.form, request.host)
        except BaseException:
            room.release()
            raise
        if news:
            flash(news)
        response = Response(zipped(files, datetime.now(zone())), mimetype="application/zip")
        response.headers["Content-Disposition"] = f'attachment; filename="carpe-inkem-{today()}.zip"'
        response.call_on_close(room.release)
        return response
