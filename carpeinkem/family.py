"""The family view: one column per person in a shared calendar, each with their own day.

There's a column for everyone who joined, and for names typed in for people without an account, such as kids.
Events on the shared calendar can be marked for some of them, and the rest are for everyone. What's on someone's
own calendar stays off unless they turn it on themselves, and then it looks the same to everyone, them included.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from flask import abort, flash, g, redirect, render_template, request, url_for

from .forms import telling
from .languages import say
from .lists import read_turns
from .model import Event, sort_events
from .shared import moved

SHOWS = {  # what someone lets the others see in their column, from the most private
    "out": "No column for me", "": "Only events marked for me", "busy": "Those, and when I'm busy", "all": "Those, and my own calendar",
}
MOST_NAMES = 12
AHEAD = 7  # days after today that a screen shows


@dataclass(frozen=True)
class Column:
    """What a template gets for one person, or for everyone. `color` is a number for Canvas.accent, and its events have it too."""

    name: str
    events: tuple[Event, ...]
    chores: tuple[str, ...] = ()
    color: int = 0
    everyone: bool = False


def busy_times(events: list[Event], color: int) -> list[Event]:
    """Only when the timed ones are, with ones that touch or overlap as one. All-day ones say little about being busy."""
    found = []
    for e in sorted((e for e in events if not e.all_day and e.end > e.start), key=lambda e: e.start):
        if found and e.start <= found[-1].end:
            found[-1] = replace(found[-1], end=max(found[-1].end, e.end))
        else:
            found.append(Event(say("Busy"), e.start, e.end, calendar=color))
    return found


class Family:
    def __init__(self, accounts):
        self.accounts, self.db = accounts, accounts.db

    def people(self, calendar: dict) -> list[dict]:
        """Everyone with a column. `key` is what an event is marked with: a and an account's number, or n and a typed name's."""
        with self.db() as db:
            joined = db.execute("""
                SELECT accounts.id, accounts.name, members.shows FROM members JOIN accounts ON accounts.id = members.account
                WHERE members.calendar = ? AND members.joined > 0 AND members.shows != 'out' ORDER BY members.joined""", (calendar["id"],))
            found = [{"key": f"a{r['id']}", "account": r["id"], "name": r["name"][:1].upper() + r["name"][1:], "shows": r["shows"]} for r in joined]
            typed = db.execute("SELECT id, name FROM relatives WHERE calendar = ? ORDER BY id", (calendar["id"],))
            return found + [{"key": f"n{r['id']}", "id": r["id"], "account": None, "name": r["name"], "shows": ""} for r in typed]

    def add_names(self, calendar: dict, names: list[str]) -> None:
        if not names:
            raise ValueError("Type a name first.")
        there = {p["name"].casefold() for p in self.people(calendar)}
        for name in names:
            if name.casefold() in there:
                raise ValueError(f"{name} already has a column.")
        with self.db() as db:
            db.executemany("INSERT INTO relatives (calendar, name) VALUES (?, ?)", [(calendar["id"], n) for n in names])
            if db.execute("SELECT COUNT(*) FROM relatives WHERE calendar = ?", (calendar["id"],)).fetchone()[0] > MOST_NAMES:
                raise ValueError(f"There's room for {MOST_NAMES} names, besides the people with an account.")

    def remove_name(self, calendar: dict, name_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM relatives WHERE calendar = ? AND id = ?", (calendar["id"], name_id))

    def shows(self, calendar: dict, account_id: int) -> str:
        with self.db() as db:
            return db.execute("SELECT shows FROM members WHERE calendar = ? AND account = ?", (calendar["id"], account_id)).fetchone()["shows"]

    def set_shows(self, calendar: dict, account_id: int, shows: str) -> None:
        with self.db() as db:
            db.execute("UPDATE members SET shows = ? WHERE calendar = ? AND account = ?", (shows, calendar["id"], account_id))

    def mark(self, calendar: dict, keys: list[str]) -> str:
        """Who an event is for, the way it's saved. Empty is everyone."""
        there = [p["key"] for p in self.people(calendar) if p["key"] in keys]
        return json.dumps(there) if there else ""

    def clock(self, account_id: int) -> ZoneInfo:
        return ZoneInfo(self.accounts.store({"id": account_id}).settings()["timezone"] or "UTC")

    def own(self, account_id: int, start: date, end: date, zone: ZoneInfo, color: int) -> list[Event]:
        """Someone's own calendar, on the reader's clock. Never their reminders, which can be about their health, big days or trips."""
        store = self.accounts.store({"id": account_id})
        theirs = self.clock(account_id)
        found = [moved(e, theirs, zone) for e, row in store.own_events(start - timedelta(1), end + timedelta(1)) if not row["reminder"]]
        found += [moved(e, theirs, zone) for e, _ in store.schedules.events(start - timedelta(1), end + timedelta(1))]
        found += store.linked_events(start, end, zone)
        if self.accounts.google:
            found += [e for e, _ in store.google.events(start, end, zone, 0)]
        return [replace(e, calendar=color) for e in found if e.first_day < end and e.last_day >= start]

    def columns(self, calendar: dict, start: date, end: date, zone: ZoneInfo, today: date, holidays: list[Event]) -> list[dict]:
        """Everyone's column first, then one per person: their events in [start, end) with the shared rows they came from, and chores
        that are their turn today."""
        people = self.people(calendar)
        found = [{"key": "", "name": say("Everyone"), "items": [(replace(e, calendar=0), None) for e in holidays], "chores": []}]
        found += [p | {"items": [], "chores": []} for p in people]
        for event, row in self.accounts.shared.events(calendar, start, end, zone):
            marked = json.loads(row["who"] or "[]")
            # One that's only for people who aren't here anymore is everyone's again, so it can't get lost.
            for i in [i for i, c in enumerate(found) if i and c["key"] in marked] or [0]:
                found[i]["items"].append((replace(event, calendar=i), row))
        found[0]["items"] += self.accounts.shared.store(calendar).trip_plans.events(start, end, 0, calendar["id"])
        turns = {}
        for t in self.accounts.shared.store(calendar).lists.todos(today):
            if t["open"] and t["who"]:
                turns.setdefault(t["who"].casefold(), []).append(t["title"])
        for i, c in enumerate(found[1:], 1):
            c["chores"] = turns.get(c["name"].casefold(), [])
            if c["account"] and c["shows"] in ("busy", "all"):
                own = self.own(c["account"], start, end, zone, i)
                c["items"] += [(e, None) for e in (own if c["shows"] == "all" else busy_times(own, i))]
        return found

    def chosen(self, shared: list[dict], settings: dict) -> dict | None:
        """The shared calendar whose family goes on someone's screen."""
        return next((c for c in shared if c["id"] == settings["family"]), shared[0] if shared else None)

    def for_screen(self, calendar: dict, today: date, zone: ZoneInfo, holidays: list[Event]) -> tuple[Column, ...]:
        found = self.columns(calendar, today, today + timedelta(AHEAD + 1), zone, today, holidays)
        return tuple(Column(c["name"], tuple(sort_events(e for e, _ in c["items"])), tuple(c["chores"]), i, not c["key"]) for i, c in enumerate(found))


def register(app, accounts, in_shared, today, zone, show_time):
    family = accounts.family

    def there(calendar: dict):
        return redirect(url_for("family_page", cal=calendar["id"], _anchor="who"))

    @app.get("/family")
    def family_page():
        s, now = g.store.settings(), today()
        if not g.shared:
            return render_template("family.html", page="calendar", calendar=None, day=now)
        asked = request.args.get("cal", "")
        calendar = in_shared(int(asked)) if asked.isdecimal() else family.chosen(g.shared, s)
        try:
            day = date.fromisoformat(request.args.get("day", ""))
            if abs(day - now) > timedelta(400):  # about as far back as linked calendars go
                raise ValueError
        except ValueError:
            day = now
        after = day + timedelta(1)
        columns = family.columns(calendar, day, after, zone(), now, g.store.holiday_events(day, after))
        for c in columns:
            rows = {id(e): row for e, row in c["items"]}
            c["items"] = [(e, rows[id(e)]) for e in sort_events(e for e, _ in c["items"])]
        live = s["display"] == "live"
        return render_template(
            "family.html", page="calendar", calendar=calendar, day=day, today=now, before=day - timedelta(1), after=after,
            columns=columns, time=show_time(), names=[p for p in family.people(calendar) if not p["account"]],
            shows=SHOWS, mine=family.shows(calendar, g.user["id"]), live=live,
            on_screen=s["live_template" if live else "template"] == "family" and family.chosen(g.shared, s)["id"] == calendar["id"],
        )

    @app.post("/family/<int:calendar_id>/names")
    def add_family_names(calendar_id):
        calendar = in_shared(calendar_id)
        with telling():
            family.add_names(calendar, read_turns(request.form.get("names", "")))
        return there(calendar)

    @app.post("/family/<int:calendar_id>/names/<int:name_id>/remove")
    def remove_family_name(calendar_id, name_id):
        calendar = in_shared(calendar_id)
        family.remove_name(calendar, name_id)
        return there(calendar)

    @app.post("/family/<int:calendar_id>/mine")
    def save_family_shows(calendar_id):
        calendar, shows = in_shared(calendar_id), request.form.get("shows")
        if shows not in SHOWS:
            abort(400)
        family.set_shows(calendar, g.user["id"], shows)
        flash("Saved. That's what everyone in it sees now.")
        return redirect(url_for("find_page", calendar_id=calendar_id)) if request.form.get("back") == "find" else there(calendar)

    @app.post("/family/<int:calendar_id>/screen")
    def put_family_on_screen(calendar_id):
        calendar = in_shared(calendar_id)
        live = g.store.settings()["display"] == "live"
        g.store.save_settings(**{"family": calendar["id"], "live_template" if live else "template": "family"})
        flash(f"Your {'display' if live else 'e-ink screen'} shows the family view the next time it updates. To change it back, pick another template on the Screen page.")
        return there(calendar)
