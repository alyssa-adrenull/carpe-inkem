"""One box that finds anything someone saved: events, lists, journal lines, meals, gift ideas and the rest.

It only looks when someone who's signed in asks, in what they can already open on the other pages: their own things, and
what's on the shared calendars they're in. Nothing else may use it, such as a screen or an alert, and what someone searches
for is never saved. It's sent in a form and not in the address, which servers keep in their logs.

To add a page, write a function below that yields everything on it as `Thing`s, with `@finds` naming the heading and the
tables it reads. A table that isn't for searching goes in LEFT_OUT with the reason, so tests/test_search.py notices new ones.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Callable, NamedTuple
from zoneinfo import ZoneInfo

from flask import g, render_template, request, url_for
from markupsafe import Markup, escape

from . import bills, pages, schedules as rotas
from .care import KINDS as CREATURES
from .countdowns import Countdowns
from .languages import say, shown
from .languages.dates import write
from .languages.pages import Typed
from .lists import EVERY
from .repeats import days_of, words as repeat_words
from .routines import PARTS
from .shared import moved
from .shelf import KINDS
from .store import AHEAD, BACK, Store
from .trip_plans import dates

LONGEST = 100  # letters to search for
FIRST, MOST = 5, 100  # shown under each heading before "more", and altogether
SNIPPET = 140  # letters of a longer text, around what was found
NEXT, BEFORE = 2, 3  # how often an event from a linked or Google calendar comes up, since each of its days is an event there
LEFT_OUT = {
    "period_box": "It's locked, so the server can't read it. That has to stay so.",
    "checkins": "Only numbers.", "moods": "Only colors.", "decor": "Only stickers and tape.", "backdrops": "Only pictures.", "savings_moves": "Only amounts.",
    "last_times": "Only days. What they're for is in last_things.", "habit_days": "Only days.", "turned_down": "Only numbers.", "trips": "Only minutes.",
    "care_done": "Only days and times.", "vet_visits": "Found as the reminders they are.",
    "book_left_out": "Only which things they are. Each is found on its own page.",
    "photos": "No words in them.", "settings": "Not something people wrote down to find again.", "google_accounts": "Keys and addresses.", "saved_looks": "All on one page, and mostly settings.",
    "parties": "Found as the event they're for.", "guests": "Other people's names and messages, which stay on the invite's page.",
}


class Thing(NamedTuple):
    """Something to find. `text` and `more` are searched, and `says` is only shown with it."""
    text: str
    page: str  # the endpoint of the page it's on, and what goes in its address
    at: dict = {}
    more: str = ""
    says: str = ""
    day: date | None = None  # what's coming up is listed first, and then the latest


class Place(NamedTuple):
    heading: str
    tables: tuple[str, ...]
    things: Callable
    folded: bool  # only says how many there are until someone opens it


PLACES: list[Place] = []


def finds(heading: str, *tables: str, folded: bool = False):
    def add(things):
        PLACES.append(Place(heading, tables, things, folded))
        return things
    return add


# Matching words, whatever the capitals, accents and apostrophes.

def _letter(letter: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", letter).casefold() if not unicodedata.combining(c) and c not in "'’")


def fold(text: str) -> str:
    return text.lower().replace("'", "") if text.isascii() else "".join(map(_letter, text))


class Words:
    """What someone typed. All of it has to be there, in any order."""

    def __init__(self, typed: str):
        folded = fold(typed[:LONGEST])
        self.each = list(dict.fromkeys(re.findall(r"\w+", folded) or folded.split()))  # or an emoji
        if len(self.each) == 1 and self.each[0].isascii() and len(self.each[0]) < 2:
            self.each = []  # one letter finds nearly everything
        self._starts = [re.compile(rf"(?<!\w){re.escape(w)}") for w in self.each]

    def rank(self, *texts: str) -> int | None:
        """0 if every word begins one in the text, 1 if some are only inside one, and None if any is missing."""
        text, worst = fold("\n".join(texts)), 0
        for word, start in zip(self.each, self._starts):
            if word not in text:
                return None
            if not start.search(text):
                if len(word) < 3 and word.isascii():
                    return None
                worst = 1
        return worst

    def mark(self, text: str) -> Markup:
        """The text with what was found marked, and only the part around it if it's long."""
        folded, place = "", []  # which letter of the text each folded one comes from
        for i, letter in enumerate(text):
            some = _letter(letter)
            folded += some
            place += [i] * len(some)
        hit = set()
        for word, start in zip(self.each, self._starts):
            found = [m.start() for m in start.finditer(folded)]
            if not found and (len(word) > 2 or not word.isascii()):
                found = [m.start() for m in re.finditer(re.escape(word), folded)]
            hit |= {i for f in found for i in range(place[f], place[f + len(word) - 1] + 1)}
        begin, end = 0, len(text)
        if len(text) > SNIPPET:
            begin = max(0, min(hit, default=0) - SNIPPET // 3)
            if begin:
                begin = text.find(" ", begin, begin + 20) + 1 or begin
            end = min(len(text), begin + SNIPPET)
        parts, i = [Markup("…") if begin else Markup()], begin
        while i < end:
            j = i
            while j < end and (j in hit) == (i in hit):
                j += 1
            parts.append(Markup("<mark>{}</mark>").format(text[i:j]) if i in hit else escape(text[i:j]))
            i = j
        return Typed(Markup().join(parts) + ("…" if end < len(text) else ""))


class Look:
    """One search: the words, where to look, and what the functions below need to say when something is.

    `stores` are someone's own and then the ones of the shared calendars they're in, each with that calendar's name and number."""

    def __init__(self, words: Words, stores: list[tuple[Store, str, int | None]], today: date, zone: ZoneInfo, time, names: list[str]):
        self.words, self.stores, self.today, self.zone, self.time, self.names = words, stores, today, zone, time, names

    def fits(self, *texts: str) -> bool:
        """For what takes work to put into words, to leave out early what won't be found."""
        return self.words.rank(*texts) is not None

    def on(self, day: date) -> str:
        return write(day, "%a, %b %-d" if day.year == self.today.year else "%a, %b %-d, %Y")

    def when(self, event) -> str:
        return self.on(event.first_day) + (f" {say('to')} {self.on(event.last_day)}" if event.last_day > event.first_day and event.all_day else "") + (
            "" if event.all_day else f", {self.time(event.start)}")


def _and(*parts: str) -> str:
    return " · ".join(map(shown, filter(None, parts)))


# Everything there is to find, in the order it's listed.

@finds("On the calendar", "events", "links", "google_calendars", "big_days")
def events(look: Look):
    def one(event, *says: str):
        day = max(event.first_day, min(look.today, event.last_day))  # today, for one that's going on
        return Thing(event.title, "index", {"month": f"{event.first_day:%Y-%m}", "day": event.first_day}, event.location, _and(look.when(event), *says), day)

    alone = len([n for n in look.names if n]) < 3  # theirs and the holidays
    for (store, name, cal), zone in zip(look.stores, [look.zone, *(ZoneInfo(c["timezone"]) for c in g.shared)]):
        for row in store.own_rows():
            if not look.fits(row["title"], row["location"]):
                continue
            first = date.fromisoformat(row["first_day"])
            length = date.fromisoformat(row["last_day"]) - first
            day = next(days_of(row, look.today - length, date(2200, 1, 1)), None) or max(days_of(row, first, look.today), default=first)
            found = one(moved(Store.as_event(row, day), zone, look.zone), repeat_words(row), name)
            # Daily ones aren't in the month, and reminders have a page of their own.
            yield found._replace(page="reminders", at={"event_id": row["id"], "cal": cal}) if row["reminder"] else found

    start, end = look.today - BACK, look.today + AHEAD
    linked = g.store.linked_events(start, end, look.zone)
    if g.google:
        linked += [e for e, _ in g.store.google.events(start, end, look.zone, len(g.store.links()) + len(g.shared) + 1)]
    series = {}
    for e in linked:
        series.setdefault((e.calendar, e.title, e.location), []).append(e)
    for (calendar, title, location), some in series.items():
        if look.fits(title, location):
            some.sort(key=lambda e: e.start)
            ahead = [e for e in some if e.last_day >= look.today]
            for e in ahead[:NEXT] + some[:len(some) - len(ahead)][-BEFORE:]:
                yield one(e, "" if alone else look.names[calendar])

    for b in g.store.big_days():
        if look.fits(b["title"]):
            day, title = next(g.store.big_day_dates(b, look.today, date(2200, 1, 1)), None) or (date(b["year"], b["month"], b["day"]), b["title"])
            # Searched by its own name, since "turns" and the age are only in some years.
            yield Thing(b["title"], "big_days", {"big_day_id": b["id"]}, says=_and(look.on(day), title if title != b["title"] else ""), day=day)

    holidays = {}
    for e in g.store.holiday_events(look.today, look.today + timedelta(366)):
        holidays.setdefault(e.title, e)
    for e in holidays.values():
        yield one(e, say("Holiday"))


@finds("To-dos", "todos")
def todos(look: Look):
    for t in g.together.todos(look.today):
        yield Thing(t["title"], "widgets_page", {"_anchor": "todos"}, ", ".join(t["turns"]), _and("" if t["open"] else say("Done"), EVERY[t["every"]] if t["every"] else "", t["on"]))


@finds("Groceries", "groceries")
def groceries(look: Look):
    for t in g.together.groceries(look.today):
        yield Thing(t["title"], "groceries_page", {"cal": t["cal"]}, says=_and(say("Got it") if t["got"] else "", t["on"]))


@finds("Dinners and meal ideas", "dinners", "meals")
def meals(look: Look):
    for store, name, cal in look.stores:
        for day, title in store.lists.dinners().items():
            if day >= look.today:
                yield Thing(title, "widgets_page", {"dinners": cal, "_anchor": "dinner"}, says=_and(say(f"Dinner on {look.on(day)}"), name), day=day)
        for m in store.lists.meals():
            yield Thing(m["title"], "meals_page", {"cal": cal, "_anchor": f"meal-{m['id']}"}, ", ".join(m["items"]), _and(say("Meal idea"), name))


@finds("Renewals and bills", "bills")
def renewals(look: Look):
    for store, name, cal in look.stores:
        for b in store.bills.all():
            if look.fits(b["title"]):
                day = bills.upcoming(b, look.today)
                yield Thing(b["title"], "bills_page", {"bill_id": b["id"], "cal": cal}, says=_and(bills.KINDS[b["kind"]], look.on(day) if day else say("Over"), name), day=day)


@finds("Pets and plants", "pets", "care")
def pets(look: Look):
    for store, name, cal in look.stores:
        for p in store.care.all(look.today, history=False):
            at = {"_anchor": f"pet{cal or ''}-{p['id']}"}
            yield Thing(p["name"], "pets_page", at, p["note"], _and(CREATURES[p["kind"]], name))
            for c in p["care"]:
                yield Thing(c["title"], "pets_page", at, c["note"], _and(say("For {name}", name=p["name"]), name))


@finds("Sticky notes", "notes")
def notes(look: Look):
    for n in g.store.lists.notes(look.today):
        yield Thing(n["body"], "widgets_page", {"_anchor": "notes"})


@finds("Someday", "someday")
def someday(look: Look):
    for i in g.store.someday.all():
        yield Thing(i["title"], "someday_page", {"_anchor": f"someday-{i['id']}"})


@finds("Collections", "collections", "collected")
def collections(look: Look):
    for store, name, cal in look.stores:
        for c in store.collections.all():
            at = {"collection_id": c["id"], "cal": cal}
            yield Thing(c["name"], "collection_page", at, says=_and(say(f"{c['count']} thing{'' if c['count'] == 1 else 's'}"), name))
            for t in store.collections.things(c["id"]):
                yield Thing(t["title"], "collection_page", at | {"_anchor": f"thing-{t['id']}"}, _and(t["note"], t["site"]), _and(say("On {name}", name=c["name"]), name))


@finds("Countdowns to share", "shared_countdowns")
def shared_countdowns(look: Look):
    for c in Countdowns.all(g.store):
        yield Thing(c["title"], "countdown_page", {"number": c["id"]}, c["note"], look.on(day := date.fromisoformat(c["day"])), day)


@finds("Trips", "trip_plans", "trip_days", "trip_bookings", "trip_packing")
def trips(look: Look):
    for store, name, cal in look.stores:
        for t in store.trip_plans.all():
            at, on = {"trip_id": t["id"], "cal": cal}, say("On {name}", name=t["title"])
            yield Thing(t["title"], "trip_page", at, t["note"], _and(dates(t), name), t["first_day"] if t["last_day"] < look.today else max(t["first_day"], look.today))
            for part, says in (("plans", "Plan"), ("bookings", "Booking"), ("packing", "To pack")):
                for x in store.trip_plans.things(t["id"], part):
                    day = x.get("day")
                    yield Thing(x["title"], "trip_page", at | {"_anchor": f"{part}-{x['id']}"}, _and(x.get("code", ""), x.get("note", "")), _and(say(says), look.on(day) if day else "", on, name), day)


@finds("Shifts and timetables", "schedules", "schedule_parts", "schedule_changes")
def schedules(look: Look):
    for store, name, cal in look.stores:
        for s in store.schedules.all():
            at = {"schedule_id": s["id"], "cal": cal}
            nearest = rotas.coming(s, look.today) if look.fits(s["title"]) else None
            yield Thing(s["title"], "schedule_page", at, says=_and(say(rotas.KINDS[s["kind"]]), name), day=nearest and nearest.day)
            for p in s["parts"]:
                yield Thing(p["title"], "schedule_page", at | {"_anchor": f"part-{p['id']}"}, p["place"],
                            _and(say("Shift") if s["kind"] == "shifts" else rotas.spot_name(s, p["day"]), say("On {name}", name=s["title"]), name))
            for c in s["changes"]:
                if c["note"]:
                    yield Thing(c["note"], "schedule_page", at | {"_anchor": "changes"}, says=_and(look.on(c["first_day"]), say("On {name}", name=s["title"]), name), day=c["first_day"])


# Folded, like on its own page: whoever it's for may be looking along when someone types their name.
@finds("Gift ideas", "gifts", folded=True)
def gifts(look: Look):
    big_days = {b["id"]: b["title"] for b in g.store.big_days()}
    for x in g.store.gifts.all():
        if x["big_day"] in big_days:
            yield Thing(x["idea"], "gifts_page", {"day": x["big_day"]}, big_days[x["big_day"]], say("Got it") if x["got"] else "")


@finds("Journal", "journal")
def journal(look: Look):
    mine = g.store.journal
    for line in (line for year in mine.years() for line in mine.year(year)):
        yield Thing(line["line"], "journal_page", {"day": line["day"]}, says=look.on(line["day"]), day=line["day"])


@finds("Photos", "day_photos")
def photos(look: Look):
    mine = g.store.photos
    for p in (p for year in mine.years() for p in mine.year(year) if p["caption"]):
        yield Thing(p["caption"], "photos_page", {"day": p["day"]}, says=look.on(p["day"]), day=p["day"])


@finds("Small wins", "small_wins")
def small_wins(look: Look):
    for w in g.store.small_wins.between(date.min, date.max):
        yield Thing(w["title"], "small_wins_page", {"month": f"{w['day']:%Y-%m}", "_anchor": f"win-{w['id']}"}, says=look.on(w["day"]), day=w["day"])


@finds("Goals", "goals", "goal_steps")
def goals(look: Look):
    for year in range(look.today.year + 1, (g.store.goals.first_year() or look.today.year + 2) - 1, -1):
        for goal in g.store.goals.for_year(year):
            at = {"year": year, "_anchor": f"goal-{goal['id']}"}
            yield Thing(goal["title"], "goals_page", at, goal["why"], _and(str(year), say("Done") if goal["done"] else ""))
            for s in goal["steps"]:
                yield Thing(s["title"], "goals_page", at, says=_and(say(f"A step of {goal['title']}"), str(year), say("Done") if s["done"] else ""))


@finds("Monthly reset", "resets")
def focuses(look: Look):
    for month, focus in g.store.resets.all().items():
        yield Thing(focus, "reset_page", says=say(f"Focus for {month:%B} {month.year}"), day=month)


@finds("Books, shows and movies", "shelf")
def shelf(look: Look):
    mine = g.store.shelf
    for t in (t for year in mine.years() for t in mine.year(year)):
        yield Thing(t["title"], "shelf_page", {"year": t["day"].year, "_anchor": f"t{t['id']}"}, _and(t["who"], t["note"]),
                    _and(KINDS[t["kind"]], look.on(t["day"]), "★" * t["stars"]), t["day"])


@finds("Your year as a book", "books")
def books(look: Look):
    for year, front in g.store.books.fronts().items():
        yield Thing(front["title"] or say(f"{year} as a book"), "choose_for_book", {"year": year}, _and(front["name"], front["opening"]), str(year))


@finds("Savings goals", "savings")
def savings(look: Look):
    for j in g.store.savings.all():
        yield Thing(j["title"], "savings_page", {"_anchor": f"jar{j['id']}"})


@finds("Habits", "habits")
def habits(look: Look):
    for _, name, _ in g.store.lists.habit_days():
        yield Thing(name, "widgets_page", {"_anchor": "habits"})


@finds("Routines", "routine_steps")
def routines(look: Look):
    for part, steps in g.store.routines.all(look.today).items():
        for s in steps:
            yield Thing(s["title"], "routines_page", {"_anchor": part}, says=say(PARTS[part]))


@finds("Focus timer", "focus_times")
def focus_times(look: Look):
    for title, day in g.store.focus.titles():
        yield Thing(title, "focus_page", {"week": str(day), "_anchor": "week"}, says=look.on(day), day=day)


@finds("Last time I…", "last_things")
def last_times(look: Look):
    for t in g.store.last_times.all():
        yield Thing(t["title"], "last_times_page", {"open": t["id"], "_anchor": f"last-{t['id']}"}, says=look.on(t["days"][0]) if t["days"] else "")


@finds("Pages")
def site_pages(look: Look):
    for some in pages.groups().values():
        for p in some:
            if p.endpoint != "search_page":
                yield Thing(say(p.name), p.endpoint, {"_anchor": p.anchor}, say(p.about))


def everything(look: Look) -> list[dict]:
    """What was found under each heading, the best first."""
    found = []
    for place in PLACES if look.words.each else ():
        hits = []
        for t in place.things(look):
            rank = look.words.rank(t.text, t.more)
            if rank is not None:
                away = (t.day - look.today).days if t.day else 0
                hits.append(((rank, away < 0, abs(away)), t))
        hits.sort(key=lambda h: h[0])
        if hits:
            shown = [{"text": look.words.mark(t.text), "more": look.words.mark(t.more), "says": t.says,
                      "url": url_for(t.page, **{k: v for k, v in t.at.items() if v is not None})} for _, t in hits[:MOST]]
            found.append({"heading": place.heading, "folded": place.folded, "count": len(hits),
                          "first": [] if place.folded else shown[:FIRST], "rest": shown if place.folded else shown[FIRST:]})
    return found


def register(app, accounts, today, zone, show_time, calendars):
    @app.route("/search", methods=["GET", "POST"])
    def search_page():
        typed = " ".join(request.form.get("words", "").split())[:LONGEST]
        stores = [(g.store, "", None)] + [(accounts.shared.store(c), c["name"], c["id"]) for c in g.shared]
        look = Look(Words(typed), stores, today(), zone(), show_time(), list(calendars().values()))
        return render_template("search.html", page="search", typed=typed, searched=bool(look.words.each), found=everything(look), longest=LONGEST, most=MOST)
