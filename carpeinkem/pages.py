"""Every page of the site, for the More page and the keyboard shortcuts.

A new page only needs a line in GROUPS. Period tracking is left out on purpose, so no list shows that someone uses it.
"""
from __future__ import annotations

from typing import NamedTuple

from flask import g, url_for


class Page(NamedTuple):
    name: str
    about: str
    endpoint: str
    key: str = ""  # opens it after g, or empty for none
    anchor: str | None = None
    only: str = ""  # "shared" for people in a shared calendar, or "owner"

    @property
    def url(self) -> str:
        return url_for(self.endpoint, _anchor=self.anchor)


GROUPS = {
    "Plan": [
        Page("Search", "Find anything you've saved, on any page.", "search_page", "/"),
        Page("Calendar", "The month, and everything on it.", "index", "c"),
        Page("Stickers and washi tape", "Decorate the days on your calendar.", "index", anchor="decorate"),
        Page("Big days", "Birthdays, anniversaries and weddings, several at a time.", "big_days", "b"),
        Page("Trips", "Days, bookings and packing, with a countdown.", "trips_page"),
        Page("Someday", "Things to do that don't have a day yet.", "someday_page", "z"),
        Page("Gift ideas", "Saved on birthdays and other big days, only for you.", "gifts_page", "t"),
        Page("Reminders", "Meetings, medication and doctor visits, with alerts.", "reminders", "r"),
        Page("Renewals and bills", "Subscriptions, free trials and bills, before they're due.", "bills_page", "n"),
        Page("Collections", "Your own lists: places to go, restaurants to try, anything.", "collections_page"),
        Page("Print a month", "One sheet of paper for the fridge.", "print_page"),
        Page("Paper pages", "Everything else to print, filled in or empty.", "paper_page", "d"),
    ],
    "At home": [
        Page("To-dos and chores", "Check them off here or on your screen.", "widgets_page", anchor="todos"),
        Page("Groceries", "Made for a phone at the store.", "groceries_page", "g"),
        Page("Dinners", "What's for dinner this week.", "widgets_page", anchor="dinner"),
        Page("Meal ideas", "Dinners you like, and what you can make now.", "meals_page", "m"),
        Page("Pets and plants", "Feeding, watering, medicine and vet visits, and who did what.", "pets_page"),
        Page("Sticky notes", "A few words beside the calendar.", "widgets_page", anchor="notes"),
        Page("Family", "One column per person.", "family_page", "f", only="shared"),
        Page("Shared calendars", "Plan together with your household or friends.", "shared_page", "h"),
    ],
    "Just for you": [
        Page("Journal", "One line a day, with a small question if you're stuck.", "journal_page", "j"),
        Page("Small wins", "The good things, however small.", "small_wins_page", "i"),
        Page("Goals", "A few for the year, in small steps.", "goals_page", "v"),
        Page("Moods", "A color for each day.", "moods_page", "o"),
        Page("Photos", "One picture a day, and your year as a grid.", "photos_page"),
        Page("Books, shows and movies", "What you've finished, with stars.", "shelf_page", "q"),
        Page("Savings goals", "Jars that fill up as you save.", "savings_page"),
        Page("Check-in", "Sleep, energy and stress, if you turn it on.", "checkin_page", "k"),
        Page("Monthly reset", "Go through what's unfinished and pick a focus.", "reset_page", "x"),
        Page("Routines", "Morning and evening steps that start fresh each day.", "routines_page"),
        Page("Habits", "Keep a streak going.", "widgets_page", anchor="habits"),
        Page("Last time I…", "How long it's been since you did something.", "last_times_page", "u"),
        Page("Month in review", "One month, day by day.", "month_page"),
        Page("Year in review", "The days you seized.", "year_page", "y"),
        Page("Your year as a book", "Journal, photos, moods, wins and shelf, to print and keep.", "book_page"),
    ],
    "Set up": [
        Page("Setup list", "What's done, and what you could still do.", "start_page"),
        Page("Settings", "Linked calendars, time zone, clock and holidays.", "settings_page", "e"),
        Page("Screen", "Put your calendar on a tablet, TV or e-ink screen.", "screen_page", "s"),
        Page("Widgets", "Choose what shows beside your calendar.", "widgets_page", "w"),
        Page("Phone alerts", "Reminders, time to leave and a morning summary.", "alerts_page"),
        Page("Name your calendar", "Your own title at the top, with a little icon.", "look_page", anchor="name"),
        Page("Look", "Colors, background, font, text size and calendar style.", "look_page", "l"),
        Page("Saved looks", "Switch in one click or by season, and send one to someone.", "looks_page"),
        Page("Account", "Password, two-step sign-in and signing out.", "account_page", "a"),
        Page("Download my data", "Save a copy of everything you've added.", "download_page"),
        Page("Get the app", "Its own icon on your phone or computer.", "app_page"),
        Page("People", "Invite people, and see how backups are doing.", "people_page", "p", only="owner"),
    ],
}


def groups() -> dict[str, list[Page]]:
    """The pages that whoever is signed in can open."""
    allowed = {"": True, "shared": bool(g.shared), "owner": bool(g.user["owner"])}
    return {title: [p for p in pages if allowed[p.only]] for title, pages in GROUPS.items()}


def shortcuts() -> list[Page]:
    return [p for pages in groups().values() for p in pages if p.key]
