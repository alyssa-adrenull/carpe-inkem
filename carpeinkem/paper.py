"""Pages to print for people who like to write by hand: empty ones to fill in, or the same ones with what they've saved.

Nothing here is saved, and only the person who's signed in gets to see their own. Period dates can't be filled in, because
the server can't read them and the privacy page promises they're never printed, so that page is always empty.
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, time, timedelta

from flask import abort, g, render_template, request

from . import care, checkins, goals as goals_, moods, repeats, resets, shelf
from .bills import upcoming, what_happens, written
from .languages import say, shown
from .languages.dates import heading, write
from .model import sort_events, week_start as start_of_week
from .palettes import HUES, fitted, to_hex
from .questions import question_for
from .repeats import days_of
from .routines import PARTS
from .savings import ball_worth, full, long_day, pile, share, stacked
from .schedules import OFF, days as scheduled, spot_name
from .trip_plans import KINDS as BOOKINGS, booked, by_day, dates

MARGIN = .45  # inches
HOLES = {"no": "Normal", "yes": "Room for holes"}
HOLES_MARGIN = .9
MOST = {"day": 31, "week": 26, "month": 12, "quarter": 4, "year": 5, "": 20}  # copies at once, by how much time one page covers
COMING = {"yes": "Yes", "maybe": "Maybe", "no": "No"}
COLUMNS = 7  # habits on one page
STEPS = 20  # lines on a savings jar
JARS = {"": "Lines"} | {str(n): f"{n} balls" for n in (20, 50, 100)}  # what an empty one can have
TIMES = 4  # days for each thing on the last time page, and at most half of them filled in
SPINES = 48  # on one bookshelf
GOALS = 3  # on one page
GROUPS = ("To write in", "How you're doing", "Around the house")


@dataclass(frozen=True)
class Page:
    name: str
    about: str
    group: int
    span: str = ""  # a key of MOST: how much time one page covers, or empty for one without dates
    saved: bool = True  # whether it can have what someone saved


PAGES = {
    "day": Page("Daily page", "Plans, to-dos, dinner and room to write", 0, "day"),
    "week": Page("Weekly page", "Seven days and space for notes", 0, "week"),
    "reset": Page("Monthly reset", "What's unfinished, what to do with it, and a focus", 0, "month"),
    "journal": Page("One line a day", "A month of short journal lines", 0, "month"),
    "questions": Page("A question a day", "Small things to be grateful for, a week at a time", 0, "week"),
    "goals": Page("Goals for the year", "A few big ones, broken into steps", 0, "year"),
    "lines": Page("Lined page", "For longer entries", 0, saved=False),
    "dots": Page("Dot grid", "For drawing your own layouts", 0, saved=False),
    "moods": Page("Year in color", "A square to color in for every day", 1, "year"),
    "wins": Page("Small wins", "The little things that went well", 1, "month"),
    "shelf": Page("Books, shows and movies", "What you finished, with stars to color in", 0, "year"),
    "bookshelf": Page("Bookshelf", "A spine to name and color for each one you finish", 0, "year"),
    "checkin": Page("Wellbeing check-in", "A few answers from 1 to 5, every day", 1, "month"),
    "habits": Page("Habits", "A month of boxes to tick", 1, "month"),
    "routines": Page("Morning and evening routines", "A week of boxes for each step", 1, "week"),
    "periods": Page("Period calendar", "A year to mark by hand", 1, "year", saved=False),
    "todos": Page("To-dos", "A list with boxes to tick", 2),
    "last": Page("Last time I…", "What you do now and then, and the days you did it", 2),
    "someday": Page("Someday", "Things to do that don't have a day yet", 2),
    "pets": Page("Pet and plant care", "A week of feeding, watering and medicine to tick off", 2, "week"),
    "dinners": Page("Dinners and groceries", "The week's meals and a shopping list", 2, "week"),
    "meals": Page("Meal ideas", "Dinners to make again, with what's in them", 2),
    "reminders": Page("Reminders", "Appointments, medication and more", 2),
    "timetable": Page("Shifts and timetables", "A school week, or the next 16 weeks of shifts", 2),
    "bigdays": Page("Big days", "Birthdays and anniversaries, month by month", 2),
    "gifts": Page("Gift ideas", "Who it's for, the idea, and whether you got it", 2, saved=False),
    "guests": Page("Guest list", "Who's invited, who's coming, and what they bring", 2),
    "bills": Page("Renewals and bills", "What's due, when, and what it costs", 2),
    "savings": Page("Savings jar", "A jar to color in as you save", 2),
    "trip": Page("Trip plan", "What to do each day, and what's booked", 2),
    "packing": Page("Packing list", "Boxes to tick before you go", 2),
    "collection": Page("Collection", "A list of your own, such as places to go", 2),
}


@dataclass(frozen=True)
class Column:
    name: str
    wide: float = 0  # inches, or 0 to share what's left
    look: str = ""  # a CSS class: box for one to tick, mid for centered, stars for five to color in


BOX = Column("", .32, "box")


def cut(rows: list, size: int) -> list[list]:
    return [rows[i:i + size] for i in range(0, len(rows), size)] or [[]]


def month_days(first: date) -> list[date]:
    return [first + timedelta(i) for i in range(calendar.monthrange(first.year, first.month)[1])]


def short(day: date) -> str:
    return write(day, "%b %-d")


def step(span: str, day: date, by: int) -> date:
    """The day that many pages later, from the first day of one."""
    if span in ("month", "quarter"):
        months = day.year * 12 + day.month - 1 + by * (3 if span == "quarter" else 1)
        return date(months // 12, months % 12 + 1, 1)
    if span == "year":
        return date(day.year + by, 1, 1)
    return day + timedelta(by * {"day": 1, "week": 7}.get(span, 0))


def table(title: str, columns: list[Column], rows: list | None = None, **more) -> dict:
    """A page that's one table. One without rows gets empty ones, as many as fit."""
    return {"kind": "table", "title": title, "columns": columns, "rows": rows or []} | more


def register(app, accounts, today, zone, week_start, show_time, all_events, pick_paper, all_colors, papers, years):
    """The last few are what server.create_app uses for its own pages."""

    def everywhere():
        """This person's own data, and that of the shared calendars they're in."""
        return [g.store] + [accounts.shared.store(c) for c in g.shared]

    def events(start: date, end: date) -> dict[date, list]:
        found = [e for e, _ in all_events(start, end + timedelta(1)) if not e.quiet]
        return {day: sort_events(e for e in found if e.on(day)) for day in (start + timedelta(i) for i in range((end - start).days + 1))}

    # Each of these gives the sheets for one page. `day` is the first day it's for, and `fill` is whether to put in what's saved.

    def a_day(day, fill):
        plans, todos = [], []
        if fill:
            plans = events(day, day)[day]
            todos = [t["title"] for t in g.together.todos(today()) if t["open"]] if day == today() else []
        return [{"kind": "day", "title": heading(day, "%A"), "sub": write(day, "%B %-d, %Y"), "plans": plans, "todos": todos,
                 "dinner": g.together.dinners().get(day, "") if fill else "", "line": g.store.journal.line(day) if fill else "", "ask": g.store.journal.ask(day) if fill else ""}]

    def a_week(day, fill):
        last = day + timedelta(6)
        plans = events(day, last) if fill else {}
        return [{"kind": "week", "title": write(day, "%B %-d"), "sub": say("to {x}", x=write(last, '%B %-d, %Y')),
                 "days": [(d, plans.get(d, [])) for d in (day + timedelta(i) for i in range(7))]}]

    def a_journal(day, fill):
        lines = {l["day"]: (l["ask"] + " " if l["ask"] else "") + l["line"] for l in g.store.journal.year(day.year)} if fill else {}
        return [table(heading(day, "%B"), [Column("", .62, "date"), Column(say("One line a day"))], [[heading(d, "%a %-d"), lines.get(d, "")] for d in month_days(day)], sub=day.year)]

    def a_reset(day, fill):
        now, focuses = today(), g.store.resets.all() if fill else {}
        left = resets.waiting(g.together, now) if fill and day == resets.month_for(now) else []
        ahead = [f"{goal['title']}: {goal['next'][0]['title']}" if goal["next"] else goal["title"] for goal in resets.goals_for(g.store, day)] if fill else []
        return [table(heading(day, "%B"), [Column(say("Unfinished")), Column(say("Move"), .6, "tick"), Column(say("On a day"), 1.1), Column(say("Drop"), .6, "tick")], [[t["title"], False, "", False] for t in left],
                      sub=say(f"{day.year} reset"), room=True, above=[(say(f"{step('month', day, -1):%B}'s focus"), focuses.get(step("month", day, -1), "")), (say("What went well"), ""), (say("What I'm letting go of"), "")],
                      below=[(say("My goals: what's next"), ahead, 3), (say(f"My focus for {day:%B}"), [focuses[day]] if focuses.get(day) else [], 2)])]

    def a_question_week(day, fill):
        """The same questions as on the Journal page. A saved line only goes here if it answers one."""
        days, answers = [day + timedelta(i) for i in range(7)], {}
        for year in {d.year for d in days} if fill else ():
            answers |= {l["day"]: l for l in g.store.journal.year(year) if l["ask"]}
        return [{"kind": "questions", "title": write(day, "%B %-d"), "sub": say("to {x}", x=write(days[-1], '%B %-d, %Y')),
                 "days": [(d, answers[d]["ask"], answers[d]["line"]) if d in answers else (d, question_for(d), "") for d in days]}]

    def lines(day, fill):
        return [{"kind": "lines"}]

    def dots(day, fill):
        return [{"kind": "dots"}]

    def a_year(day, **more):
        return {"kind": "year", "title": more.pop("title"), "sub": day.year, "marks": {}, "months": [month_days(date(day.year, m, 1)) for m in range(1, 13)]} | more

    def a_mood_year(day, fill):
        names = moods.words(g.store.settings())
        marks = g.store.moods.between(day, date(day.year, 12, 31)) if fill else {}
        used = set(marks.values())
        return [a_year(day, title=say("Year in color"), marks=marks, words=[(c, moods.called(c, names)) for c in moods.NAMES if names[c] or c in used])]

    def wins(day, fill):
        found = list(reversed(g.store.small_wins.between(day, step("month", day, 1)))) if fill else []
        rows, last = [], None
        for w in sorted(found, key=lambda w: (w["day"], w["id"])):
            rows.append(["" if w["day"] == last else heading(w['day'], "%a %-d"), w["title"]])
            last = w["day"]
        return [table(heading(day, "%B"), [Column(say("Day"), .62, "date"), Column(say("What went well"))], rows, sub=day.year, room=True)]

    def goals(day, fill):
        found = g.store.goals.for_year(day.year) if fill else []
        return [{"kind": "goals", "title": say("Goals"), "sub": say(f"for {day.year}"), "goals": some + [None] * (GOALS - len(some))} for some in cut(found, GOALS)]

    def a_shelf(day, fill):
        rows = [[f"{t['title']}, {t['who']}" if t["who"] else t["title"], shelf.KINDS[t["kind"]], short(t["day"]), t["stars"]] for t in g.store.shelf.year(day.year)] if fill else []
        return [table(say("Books, shows and movies"), [Column(say("Title, and who it's by")), Column(say("Kind"), .55), Column(say("Finished"), .65), Column(say("Stars"), .8, "stars")], rows, sub=day.year, room=True)]

    def a_bookshelf(day, fill):
        found = [t["title"] for t in g.store.shelf.year(day.year)] if fill else []
        return [{"kind": "shelf", "title": say("Bookshelf"), "sub": day.year, "rows": cut(some + [""] * (SPINES - len(some)), 12)} for some in cut(found, SPINES)]

    def a_checkin(day, fill):
        s = g.store.settings()
        pace, asks = (s["checkin"], s["checkin_asks"]) if s["checkin"] else ("day", checkins.USUAL)
        if pace == "week":  # the weeks that start in these three months, each with the day it was done
            weeks = [d for d in (day + timedelta(i) for i in range((step("quarter", day, 1) - day).days)) if d == start_of_week(d, week_start())]
            days, title = [(short(d), g.store.checkins.day_for(pace, d, week_start())) for d in weeks], say("{%B} to {x}", x=write(step("quarter", day, 1) - timedelta(1), "%B %Y"), **{"%B": f"{day:%B}"})
        else:
            days, title = [(heading(d, "%a %-d"), d) for d in month_days(day)], heading(day, "%B %Y")
        rows = []
        for said, d in days:
            answers = g.store.checkins.answers(pace, d) if fill and s["checkin"] else {}
            rows.append([said] + [answers.get(a, "") for a in asks])
        key = [say("{name}: 1 is {low}, 5 is {high}.", name=name, low=low.lower(), high=high.lower()) for name, _, _, low, high in (map(say, checkins.ASKS[a]) for a in asks)]
        return [table(say("Check-in"), [Column(say("Week of") if pace == "week" else "", .7, "date")] + [Column(checkins.ASKS[a][0], look="mid") for a in asks], rows, sub=title, key=key)]

    def habits(day, fill):
        found = [(name, days) for _, name, days in g.store.lists.habit_days()] if fill else []
        sheets = []
        for some in cut(found, COLUMNS):
            some = some + [("", set())] * (0 if len(found) > COLUMNS else max(0, 5 - len(some)))
            rows = [[heading(d, "%a %-d")] + [d in days for _, days in some] for d in month_days(day)]
            sheets.append(table(say("Habits"), [Column("", .62, "date")] + [Column(name, look="tick") for name, _ in some], rows, sub=heading(day, "%B %Y"), named=True))
        return sheets

    def routines(day, fill):
        """Without any ticks, since only today's are kept."""
        days, every = [day + timedelta(i) for i in range(7)], g.store.routines.all(day) if fill else {}
        return [{"kind": "routines", "title": say("Routines"), "sub": say("{x} to {y}", x=write(day, "%B %-d"), y=write(days[-1], "%B %-d")), "days": days,
                 "parts": [(name, [s["title"] for s in every.get(part, ())]) for part, name in PARTS.items()]}]

    def periods(day, fill):
        return [a_year(day, title=say("Period calendar"), key=[say("Mark each day in your own way, such as a dot for light and a full square for heavy.")])]

    def todos(day, fill):
        found = [t for t in g.together.todos(today()) if t["open"]] if fill else []
        rows = [["", t["title"], ", ".join(x for x in (t["who"] and say(f"{t['who']}'s turn"), t["on"]) if x)] for t in found]
        return [table(say("To-dos"), [BOX, Column(say("What")), Column(say("Who or when"), 1.5)], rows, room=True)]

    def last(day, fill):
        now, rows = today(), []
        for t in g.store.last_times.all() if fill else ():
            said = [short(d) + ("" if d.year == now.year else f", {d.year}") for d in reversed(t["days"][:TIMES // 2])]
            rows.append([t["title"]] + said + [""] * (TIMES - len(said)))
        return [table(say("Last time I…"), [Column(say("What"))] + [Column(say("When"), .75, "mid")] * TIMES, rows, room=True)]

    def someday(day, fill):
        rows = [["", i["title"], ""] for i in g.store.someday.all()] if fill else []
        return [table(say("Someday"), [BOX, Column(say("What")), Column(say("Picked a day?"), 1.5)], rows, room=True)]

    def pets(day, fill):
        """One row for each time something has to be done. What's for now and then says when it's due."""
        days, rows, said = [day + timedelta(i) for i in range(7)], [], show_time()
        for p in (p for one in everywhere() for p in one.care.all(today())) if fill else ():
            for c in (c for c in p["care"] if not c["over"]):
                done = {(d["day"], d["slot"]) for d in c["log"]}
                daily = care.every_day(c)
                for slot in care.slots(c):
                    at = slot or (c["times"] or [""])[0]
                    when = [said(time.fromisoformat(at)) if at else "", "" if daily else say("due {x}", x=short(c["next"])), c["note"]]
                    rows.append([f"{p['name']}: {c['title']}", ", ".join(x for x in when if x)] + [(d.isoformat(), slot) in done for d in days])
        return [table(write(day, "%B %-d"), [Column(say("Who and what")), Column(say("When, and how much"), 1.9)] + [Column(heading(d, "%a"), .42, "tick") for d in days], rows, sub=say("Pet and plant care"), room=True)]

    def dinners(day, fill):
        planned = g.together.dinners() if fill else {}
        return [{"kind": "dinners", "title": write(day, "%B %-d"), "sub": say("Dinners and groceries"), "days": [(d, planned.get(d, "")) for d in (day + timedelta(i) for i in range(7))],
                 "groceries": [i["title"] for i in g.together.groceries(today()) if not i["got"]] if fill else []}]

    def meals(day, fill):
        found = {m["title"].casefold(): m for one in everywhere() for m in one.lists.meals()} if fill else {}
        return [table(say("Meal ideas"), [Column(say("Dinner"), 2), Column(say("What's in it"))], [[m["title"], ", ".join(m["items"])] for _, m in sorted(found.items())], room=True, tall=2)]

    def reminders(day, fill):
        now, said, rows = today(), show_time(), []
        for r in (r for one in everywhere() for r in one.own_rows() if r["reminder"]) if fill else ():
            following = next(days_of(r, now, date(years[-1] + 1, 1, 1)), None)
            if following:
                how = repeats.words(r)
                when = " ".join(x for x in (how[:1].upper() + how[1:] if r["repeat"] == "daily" else short(following), r["start_time"] and said(time.fromisoformat(r["start_time"]))) if x)
                rows.append((following, r["start_time"] or "", ["", r["title"], when, r["location"]]))
        return [table(say("Reminders"), [BOX, Column(say("What")), Column(say("When"), 1.5), Column(say("Place or note"), 1.7)], [r[2] for r in sorted(rows)], room=True)]

    def big_days(day, fill):
        months = {m: [] for m in range(1, 13)}
        for b in sorted(g.store.big_days(), key=lambda b: (b["month"], b["day"])) if fill else ():
            if not b["year"] or b["year"] >= today().year:
                since = b["year"] or b["since"]
                months[b["month"]].append((b["day"], b["title"] + (f" ({since})" if since else "")))
        return [{"kind": "months", "title": say("Big days"), "months": [(heading(date(day.year, m, 1), "%B"), some) for m, some in months.items()]}]

    def gifts(day, fill):
        return [table(say("Gift ideas"), [Column(say("For"), 1.4), Column(say("Idea")), Column(say("Got it"), .6, "mid")])]

    def guests(day, fill):
        def one(**more):
            columns = [Column(say("Name"), 1.8), Column(say("Coming?"), .9, "mid"), Column(say("How many"), .8, "mid"), Column(say("Bringing or note"))]
            return table(say("Guest list"), columns, more.pop("rows", None), room=True, **more)

        sheets, stores = [], {"": g.store} | {c["id"]: accounts.shared.store(c) for c in g.shared}
        for invite in accounts.parties.summaries(g.store, g.shared) if fill else ():
            party = accounts.parties.of_event(stores[invite["cal"]], invite["id"], zone(), bool(invite["cal"]))
            if party and not party["over"]:
                event = party["event"]
                rows = [[r["name"], COMING[r["answer"]], "" if r["answer"] == "no" else r["people"], r["words"]] for r in accounts.parties.replies(party)]
                when = write(date.fromisoformat(event["first_day"]), "%A, %B %-d")
                sheets.append(one(rows=rows, above=[(say("What"), event["title"]), (say("When"), when + (f", {show_time()(time.fromisoformat(event['start_time']))}" if event["start_time"] else "")), (say("Where"), event["location"])]))
        return sheets or [one(above=[(say("What"), ""), (say("When"), ""), (say("Where"), "")])]

    def bills(day, fill):
        now, rows = today(), []
        for b in (b for one in everywhere() for b in one.bills.all()) if fill else ():
            due = upcoming(b, now)
            if due:
                rows.append((due, b["title"].casefold(), [b["title"], what_happens(b, due, now), repeats.words(b), written(b["cents"], b["money"]), ""]))
        return [table(say("Renewals and bills"), [Column(say("What")), Column(say("Next"), 1.6), Column(say("How often"), 1.3), Column(say("Price"), .8), Column(say("Paid"), .5, "mid")], [r[2] for r in sorted(rows)], room=True)]

    def each(kind: str) -> dict[str, tuple]:
        """Each of their `collections`, `schedules` or `trip_plans`, or ones shared with them, by what ?of= calls it, with where it's kept."""
        every = [("", g.store)] + [(f"{c['id']}-", accounts.shared.store(c)) for c in g.shared]
        return {f"{cal}{c['id']}": (c, one) for cal, one in every for c in getattr(one, kind).all()}

    def picked_trips(fill) -> list[tuple]:
        """The one in the address, or every one that isn't over."""
        found = each("trip_plans") if fill else {}
        return [found[request.args["of"]]] if request.args.get("of") in found else [(t, one) for t, one in found.values() if t["last_day"] >= today()]

    def trip(day, fill):
        said, sheets = show_time(), []
        at = lambda t: said(time.fromisoformat(t)) if t else ""  # noqa: E731
        columns = [Column(say("Day"), 1.15, "date"), Column(say("Time"), .75), Column(say("What")), Column(say("Place or note"), 2)]
        for t, one in picked_trips(fill):
            bookings, rows = one.trip_plans.things(t["id"], "bookings"), []
            for d, items in by_day(t, one.trip_plans.things(t["id"], "plans"), bookings).items():
                for n, i in enumerate(items or [{"time": "", "what": "", "title": "", "note": "", "until": ""}]):
                    note = ", ".join(x for x in (shown(i["what"]), i["until"] and f"{i['ends'] if i['what'] else say('until')} {at(i['until'])}") if x) or i["note"]
                    rows.append([write(d, "%a, %b %-d") if not n else "", at(i["time"]), i["title"], note])
            booking_lines = [" · ".join(x for x in (f"{shown(BOOKINGS[b['kind']].name)}: {b['title']}", booked(b, at), b["code"] and say(f"Code {b['code']}"), b["note"]) if x) for b in bookings]
            sheets.append(table(t["title"], columns, rows, room=True, above=[(say("When"), dates(t))], below=[(say("Bookings"), booking_lines, max(3, len(bookings)))]))
        return sheets or [table(say("Trip plan"), columns, room=True, above=[(say("Where to"), ""), (say("When"), "")], below=[(say("Bookings"), [], 6)])]

    def timetable(day, fill):
        said, sheets, found = lambda t: show_time()(time.fromisoformat(t)), [], each("schedules") if fill else {}
        for s, _ in [found[request.args["of"]]] if request.args.get("of") in found else found.values():
            if s["kind"] == "shifts":
                first = start_of_week(max(today(), s["first_day"]), week_start())
                on = {d.day: d for d in scheduled(s, first, first + timedelta(112))}
                rows = [[short(w)] + [", ".join(p["title"] for p in on[d].parts) or say(OFF) if d in on else "" for d in (w + timedelta(i) for i in range(7))] for w in (first + timedelta(7 * i) for i in range(16))]
                sheets.append(table(s["title"], [Column(say("Week of"), .7, "date")] + [Column(heading(first + timedelta(i), "%a"), look="mid") for i in range(7)], rows,
                                    key=[f"{p['title']}: " + say("{start} to {end}", start=said(p["start_time"]), end=said(p["end_time"])) + (f", {p['place']}" if p["place"] else "") for p in s["parts"]]))
                continue
            # A page for each week, or for every five days that take turns.
            for spots in cut(list(range(s["length"])), 5 if s["turns"] else 7):
                spots = [i for i in spots if s["turns"] or i % 7 < 5 or any(p["day"] == i for p in s["parts"])]
                here = [p for p in s["parts"] if p["day"] in spots]
                slots = sorted({(p["start_time"], p["end_time"]) for p in here})
                cell = lambda slot, i: " / ".join(p["title"] + (f", {p['place']}" if p["place"] else "") for p in here if p["day"] == i and (p["start_time"], p["end_time"]) == slot)  # noqa: E731, B023
                sheets.append(table(s["title"], [Column("", 1.05)] + [Column(spot_name(s, i, short=True), look="mid") for i in spots],
                                    [[say("{start} to {end}", start=said(a), end=said(b))] + [cell((a, b), i) for i in spots] for a, b in slots], room=True, tall=1.6))
        return sheets or [table(say("Timetable"), [Column(say("Time"), .95)] + [Column(spot_name({"turns": 0, "length": 7}, i, short=True), look="mid") for i in range(5)], room=True, tall=1.6, above=[(say("Whose"), "")])]

    def packing(day, fill):
        def pairs(things):
            """Down the left side first, then the right."""
            half = (len(things) + 1) // 2
            return [[*a, *b] for a, b in zip(things[:half], things[half:] + [(False, "")] * (len(things) % 2))]

        columns = [BOX, Column(say("What")), BOX, Column("")]
        return [table(t["title"], columns, pairs([(p["done"], p["title"]) for p in one.trip_plans.things(t["id"], "packing")]), sub=say("Packing list"), room=True)
                for t, one in picked_trips(fill)] or [table(say("Packing list"), columns, room=True, above=[(say("For"), "")])]

    def collection(day, fill):
        found = each("collections") if fill else {}
        sheets = []
        for c, one in [found[request.args["of"]]] if request.args.get("of") in found else found.values():
            rows = [[t["done"], t["title"], " · ".join(x for x in (t["note"], t["site"]) if x)] for t in one.collections.things(c["id"])]
            sheets.append(table(c["name"], [BOX, Column(say("What")), Column(say("Note"), 2.6)] if c["checks"] else [Column(say("What")), Column(say("Note"), 2.6)],
                                rows if c["checks"] else [r[1:] for r in rows], room=True))
        return sheets or [table("", [BOX, Column(say("What")), Column(say("Note"), 2.6)], room=True, above=[(say("Collection"), "")])]

    def savings(day, fill):
        jars, only = g.store.savings.all() if fill else [], request.args.get("only", type=int)
        # One that's picked can be full too, to hang up.
        picked = [j for j in jars if j["id"] == only] or [j for j in jars if not full(j)]
        balls = int(request.args["balls"]) if request.args.get("balls") and request.args["balls"] in JARS else 0
        return [{"kind": "jar", "title": say("Savings jar"), "share": share(j), "color": j["color"], "pile": pile(j) if j["fill"] == "balls" else None, "above": [(say("Saving for"), j["title"]), (say("Goal"), written(j["cents"], j["money"])), (say("By"), long_day(j["until"]) if j["until"] else "")] + ([(say("Each ball is"), written(ball_worth(j), j["money"]))] if j["fill"] == "balls" else []),
                 "totals": [written(min(n * ball_worth(j), j["cents"]), j["money"]) for n in range(1, pile(j)["count"] + 1)],
                 # Whole amounts, unless the goal is a small one.
                 "steps": [written(j["cents"] if i == STEPS else int(round(j["cents"] * i / STEPS, 0 if j["cents"] < 10_000 else -2)), j["money"]) for i in range(1, STEPS + 1)]}
                for j in picked] or [{"kind": "jar", "title": say("Savings jar"), "share": 0, "above": [(say("Saving for"), ""), (say("Goal"), ""), (say("By"), "")] + ([(say("Each ball is"), "")] if balls else []),
                                    "pile": {"count": balls, "in": 0, "part": 0} if balls else None, "steps": [""] * STEPS}]

    make = {"day": a_day, "week": a_week, "journal": a_journal, "reset": a_reset, "questions": a_question_week, "lines": lines, "dots": dots, "moods": a_mood_year, "wins": wins, "shelf": a_shelf, "bookshelf": a_bookshelf, "goals": goals, "checkin": a_checkin, "habits": habits, "routines": routines,
            "periods": periods, "todos": todos, "someday": someday, "last": last, "pets": pets, "dinners": dinners, "meals": meals, "reminders": reminders, "bigdays": big_days, "gifts": gifts, "guests": guests, "bills": bills, "savings": savings, "trip": trip, "packing": packing, "timetable": timetable, "collection": collection}

    @app.get("/paper")
    def paper_page():
        return render_template("paper.html", page="paper", groups=[(name, [(k, p) for k, p in PAGES.items() if p.group == i]) for i, name in enumerate(GROUPS)])

    @app.get("/paper/<name>")
    def paper_sheet(name):
        if name not in PAGES:
            abort(404)
        one, now = PAGES[name], today()
        span = "quarter" if name == "checkin" and g.store.settings()["checkin"] == "week" else one.span
        try:
            day = date.fromisoformat(request.args.get("day", ""))
        except ValueError:
            day = date(goals_.usual_year(g.store.goals, now), 1, 1) if name == "goals" else resets.month_for(now) if name == "reset" else now
        if day.year not in years[1:-1]:  # so the pages before and after are fine too
            day = now
        day = {"week": start_of_week(day, week_start()), "month": day.replace(day=1), "quarter": day.replace(day=1), "year": day.replace(month=1, day=1)}.get(span, day)
        fill = one.saved and request.args.get("fill") == "1"
        picked, themes, theme = pick_paper(holes=(HOLES, "no"))
        # What's saved and has no dates would only be the same page again.
        most = MOST[span] if span or not fill else 1
        count = min(max(request.args.get("count", 1, type=int), 1), most)
        sheets = []
        for i in range(count):
            start = step(span, day, i)
            if start.year in years:
                sheets += make[name](start, fill)
        _, tall, wide = papers[picked["paper"]]
        rest = {k: request.args[k] for k in ("fill", "of", "balls", "count", "paper", "colors", "holes") if k in request.args}
        kind, title, every = {"collection": ("collections", "name", say("All of them")), "timetable": ("schedules", "title", say("All of them"))}.get(name) or ("trip_plans", "title", say("All that are coming up"))
        of = {k: c[title] for k, (c, _) in each(kind).items()} if name in ("collection", "trip", "packing", "timetable") and fill else {}
        return render_template(
            "paper_sheet.html", of=of and {"": every} | of, chosen=request.args.get("of", ""), page="paper", key=name, one=one, sheets=sheets, span=span, day=day, earlier=step(span, day, -1), later=step(span, day, 1), rest=rest,
            fill=fill, count=count, most=most, picked=picked, themes=themes, papers={k: p[0] for k, p in papers.items()}, holes=HOLES, now=now, time=show_time(),
            size=(wide, tall), margin=MARGIN, left=HOLES_MARGIN if picked["holes"] == "yes" else MARGIN, sheet_colors=all_colors(theme), strong=to_hex(theme.strong),
            jars=JARS, stacked=stacked, jar_color=lambda color: to_hex(fitted("full", theme, color)) if color else "var(--c0)",
            mood_colors=moods.shown(g.store.settings(), {h: to_hex(fitted("full", theme, h)) for h in HUES}))
