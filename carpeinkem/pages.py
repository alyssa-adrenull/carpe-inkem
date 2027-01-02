"""Every page of the site, for the menu, the More page and the keyboard shortcuts.

A new page only needs a line in GROUPS, and starts on the More page. People can move it to their menu, or hide it. In simple
mode, which new people start in, it waits on the More page until they turn it on, unless it's in "Set up" or START. Period tracking is left out on purpose, so no list shows that someone uses it.
"""
from __future__ import annotations

from typing import NamedTuple

from flask import flash, g, redirect, render_template, request, url_for

from .forms import telling


class Page(NamedTuple):
    name: str
    about: str
    endpoint: str
    key: str = ""  # opens it after g, or empty for none
    anchor: str | None = None
    only: str = ""  # "shared" for people in a shared calendar, or "owner"
    short: str = ""  # what the menu calls it, when the name is long

    @property
    def id(self) -> str:
        """What the settings call it, so a page whose endpoint changes goes back to More for everyone."""
        return f"{self.endpoint}.{self.anchor}" if self.anchor else self.endpoint

    @property
    def url(self) -> str:
        return url_for(self.endpoint, _anchor=self.anchor)


GROUPS = {
    "Plan": [
        Page("Search", "Find anything you've saved, on any page.", "search_page", "/"),
        Page("Calendar", "The month, and everything on it.", "index", "c"),
        Page("Stickers and washi tape", "Decorate the days on your calendar.", "index", anchor="decorate", short="Stickers"),
        Page("Big days", "Birthdays, anniversaries and weddings, several at a time.", "big_days", "b"),
        Page("Trips", "Days, bookings and packing, with a countdown.", "trips_page"),
        Page("Shifts and timetables", "Work shifts and school weeks that fill in by themselves.", "schedules_page", short="Shifts"),
        Page("Countdowns to share", "A page that counts down to a wedding or a trip, for guests.", "countdowns_page", short="Countdowns"),
        Page("Someday", "Things to do that don't have a day yet.", "someday_page", "z"),
        Page("Gift ideas", "Saved on birthdays and other big days, only for you.", "gifts_page", "t", short="Gifts"),
        Page("Cards", "Birthday and other cards to print and fold, puns included.", "cards_page"),
        Page("Reminders", "Meetings, medication and doctor visits, with alerts.", "reminders", "r"),
        Page("Renewals and bills", "Subscriptions, free trials and bills, before they're due.", "bills_page", "n", short="Bills"),
        Page("Collections", "Your own lists: places to go, restaurants to try, anything.", "collections_page"),
        Page("Print a month", "One sheet of paper for the fridge.", "print_page", short="Print"),
        Page("Paper pages", "Everything else to print, filled in or empty.", "paper_page", "d", short="Paper"),
    ],
    "At home": [
        Page("To-dos and chores", "Check them off here or on your screen.", "widgets_page", anchor="todos", short="To-dos"),
        Page("Groceries", "Made for a phone at the store.", "groceries_page", "g"),
        Page("Dinners", "What's for dinner this week.", "widgets_page", anchor="dinner"),
        Page("Meal ideas", "Dinners you like, and what you can make now.", "meals_page", "m", short="Meals"),
        Page("Pets and plants", "Feeding, watering, medicine and vet visits, and who did what.", "pets_page", short="Pets"),
        Page("Sticky notes", "A few words beside the calendar.", "widgets_page", anchor="notes", short="Notes"),
        Page("Family", "One column per person.", "family_page", "f", only="shared"),
        Page("Shared calendars", "Plan together with your household or friends.", "shared_page", "h", short="Shared"),
    ],
    "Just for you": [
        Page("Journal", "One line a day, with a small question if you're stuck.", "journal_page", "j"),
        Page("Small wins", "The good things, however small.", "small_wins_page", "i"),
        Page("Goals", "A few for the year, in small steps.", "goals_page", "v"),
        Page("Moods", "A color for each day.", "moods_page", "o"),
        Page("Photos", "One picture a day, and your year as a grid.", "photos_page"),
        Page("Books, shows and movies", "What you've finished, with stars.", "shelf_page", "q", short="Shelf"),
        Page("Savings goals", "Jars that fill up as you save.", "savings_page", short="Savings"),
        Page("Check-in", "Sleep, energy and stress, if you turn it on.", "checkin_page", "k"),
        Page("Monthly reset", "Go through what's unfinished and pick a focus.", "reset_page", "x"),
        Page("Routines", "Morning and evening steps that start fresh each day.", "routines_page"),
        Page("Focus timer", "Time one thing, and see where your week went.", "focus_page", short="Focus"),
        Page("Habits", "Keep a streak going.", "widgets_page", anchor="habits"),
        Page("Last time I…", "How long it's been since you did something.", "last_times_page", "u"),
        Page("Badges", "Little rewards for keeping at it.", "badges_page"),
        Page("Month in review", "One month, day by day.", "month_page"),
        Page("Year in review", "The days you seized.", "year_page", "y"),
        Page("Your year as a book", "Journal, photos, moods, wins and shelf, to print and keep.", "book_page", short="Year book"),
    ],
    "Set up": [
        Page("Setup list", "What's done, and what you could still do.", "start_page"),
        Page("Settings", "Linked calendars, time zone, clock and holidays.", "settings_page", "e"),
        Page("Screen", "Put your calendar on a tablet, TV or e-ink screen.", "screen_page", "s"),
        Page("Widgets", "Choose what shows beside your calendar.", "widgets_page", "w"),
        Page("Phone alerts", "Reminders, time to leave and a morning summary.", "alerts_page", short="Alerts"),
        Page("Menu", "Pick what's in the menu, and hide what you never use.", "menu_page"),
        Page("Name your calendar", "Your own title at the top, with a little icon.", "look_page", anchor="name", short="Name"),
        Page("Look", "Colors, background, font, text size and calendar style.", "look_page", "l"),
        Page("Saved looks", "Switch in one click or by season, and send one to someone.", "looks_page"),
        Page("Account", "Password, two-step sign-in and signing out.", "account_page", "a"),
        Page("Download my data", "Save a copy of everything you've added.", "download_page", short="My data"),
        Page("Get the app", "Its own icon on your phone or computer.", "app_page"),
        Page("People", "Invite people, and see how backups are doing.", "people_page", "p", only="owner"),
    ],
}


# The menu until someone changes theirs. Calendar always comes before these, and More and the search after them.
USUAL = ("journal_page", "widgets_page", "groceries_page", "shared_page", "screen_page", "settings_page")
ALWAYS = ("index", "search_page")  # in every menu
KEPT = (*ALWAYS, "settings_page", "menu_page")  # can't be hidden, so there's always a way back
# Simple mode has these and what's in "Set up", except for LATER.
START = (*ALWAYS, "big_days", "reminders", "groceries_page", "shared_page")
LATER = ("widgets_page", "look_page.name", "looks_page")
# Pages that count as another one in the menu while they aren't in it themselves, by what they give base.html as `page`.
JOURNAL = ("small_wins", "routines", "focus", "moods", "photos", "goals", "reset", "shelf", "last_times", "savings", "checkin", "badges", "year", "month")
SETTINGS = ("look", "menu", "account", "people")
INSIDE = {"calendar": "index"} | dict.fromkeys(JOURNAL, "journal_page") | dict.fromkeys(SETTINGS, "settings_page")


def groups() -> dict[str, list[Page]]:
    """The pages that whoever is signed in can open."""
    allowed = {"": True, "shared": bool(g.shared), "owner": bool(g.user["owner"])}
    return {title: [p for p in pages if allowed[p.only]] for title, pages in GROUPS.items()}


def shortcuts() -> list[Page]:
    """Hidden pages keep their key, but the list leaves them out."""
    return [p for pages in groups().values() for p in pages if p.key]


def waiting() -> set[str]:
    """In simple mode, the pages that aren't turned on yet. They still open, for whoever finds them with the search or a link."""
    s = g.store.settings()
    if not s["simple"]:
        return set()
    on = {*START, *KEPT, *(p.id for p in GROUPS["Set up"] if p.id not in LATER), *s["simple_on"]}
    return {p.id for pages in GROUPS.values() for p in pages} - on


def hidden() -> set[str]:
    """What the lists of pages leave out."""
    return set(g.store.settings()["menu_hidden"]) - set(KEPT) | waiting()


def visiting() -> Page | None:
    """The page someone is on, if it isn't turned on yet."""
    later = waiting()
    here = [p for pages in groups().values() for p in pages if p.endpoint == request.endpoint]
    return here[0] if here and all(p.id in later for p in here) else None


def turn_on(id: str) -> Page:
    """Turn a page on in simple mode. It goes in the menu too, unless it's for setting up or a part of the Calendar page."""
    page = next((p for pages in groups().values() for p in pages if p.id == id), None)
    if not page:
        raise ValueError("That page isn't there.")
    in_menu = id in USUAL or page not in GROUPS["Set up"] and page.endpoint != "index"
    put(id, "menu" if in_menu else "more")
    return page


def menu() -> list[Page]:
    """What's between Calendar and More for whoever is signed in, in their order."""
    picked, later = g.store.settings()["menu"], waiting()
    can_open = {p.id: p for pages in groups().values() for p in pages if p.id not in ALWAYS and p.id not in later}
    return [can_open[i] for i in (USUAL if picked is None else picked) if i in can_open]


def marked(page: str) -> str:
    """Which page in the menu someone is on, or the one it belongs to."""
    shown = {"index", *(p.id for p in menu())}
    for id in request.endpoint, f"{page}_page", INSIDE.get(page):
        if id in shown:
            return id
    return ""


def put(id: str, where: str) -> None:
    """Move a page to the end of the menu, to More, or out of sight."""
    if id not in {p.id for pages in groups().values() for p in pages} or id in ALWAYS or where not in ("menu", "more", "hide") or id in KEPT and where == "hide":
        raise ValueError("That page can't go there.")
    s = g.store.settings()
    now = list(USUAL if s["menu"] is None else s["menu"])
    if where != "menu":
        now = [i for i in now if i != id]
    elif id not in now:
        now.append(id)
    gone = [i for i in s["menu_hidden"] if i != id] + [id] * (where == "hide")
    on = [i for i in s["simple_on"] if i != id] + [id] * (where != "hide")
    g.store.save_settings(menu=now, menu_hidden=gone, **({"simple_on": on} if s["simple"] else {}))


def move(id: str, by: int) -> None:
    """Swap a page with the one before or after it in the menu. At the end of the row, nothing happens."""
    s, shown = g.store.settings(), [p.id for p in menu()]
    if id not in shown or not 0 <= (to := shown.index(id) + by) < len(shown):
        return
    now = list(USUAL if s["menu"] is None else s["menu"])  # it can have pages they can't open for now, which keep their place
    a, b = now.index(id), now.index(shown[to])
    now[a], now[b] = now[b], now[a]
    g.store.save_settings(menu=now)


def register(app) -> None:
    @app.get("/more")
    def more_page():
        out, later, every = hidden(), waiting(), groups()
        return render_template("more.html", page="more", groups={t: some for t, pages in every.items() if (some := [p for p in pages if p.id not in out])},
                               out=[p for pages in every.values() for p in pages if p.id in out - later],
                               simple=g.store.settings()["simple"], later={t: some for t, pages in every.items() if (some := [p for p in pages if p.id in later])})

    @app.post("/simple")
    def save_simple():
        """Switch simple mode on or off, or turn on one page in it."""
        s, mode = g.store.settings(), request.form.get("mode")
        if mode == "off":
            g.store.save_settings(simple=False)
            flash("Every page is on now. To go back to simple mode, look at the bottom of Menu.")
        elif mode == "on":
            # What they put in their menu themselves is something they use, so it stays.
            g.store.save_settings(simple=True, simple_on=list(dict.fromkeys([*s["simple_on"], *(s["menu"] or ())])))
            flash("Simple mode is on. Nothing was deleted, and you can turn pages on again below.")
        else:
            with telling():
                page = turn_on(request.form.get("page", ""))
                flash(f"{page.name}: turned on. " + ("It's in your menu now." if page.id in {p.id for p in menu()} else "You'll find it under More."))
                if request.form.get("back") == "there":
                    return redirect(page.url)
        return redirect(url_for("more_page"))

    @app.get("/menu")
    def menu_page():
        s = g.store.settings()
        return render_template("menu.html", page="menu", groups=groups(), picked=menu(), out=hidden(), always=ALWAYS, kept=KEPT,
                               usual=s["menu"] is None and not set(s["menu_hidden"]) - set(KEPT), simple=s["simple"])

    @app.post("/menu")
    def save_menu():
        """One button at a time: `put` or `move` with a place and a page, or `usual`."""
        id = ""
        if "usual" in request.form:
            g.store.save_settings(menu=None, menu_hidden=[])
        elif "move" in request.form:
            way, _, id = request.form["move"].partition(" ")
            move(id, -1 if way == "up" else 1)
            return redirect(url_for("menu_page"))
        else:
            where, _, id = request.form.get("put", "").partition(" ")
            with telling():
                put(id, where)
        return redirect(url_for("menu_page", _anchor=f"at-{id}" if id else None))
