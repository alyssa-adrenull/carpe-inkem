"""Saved looks: how everything looks, kept under a name to switch back to in one click, by season, or to send to someone.

A setting joins with its name in PARTS. A look only has the parts that were ticked when it was saved, and switching leaves
everything else alone. Looks from before a part existed don't have it either.
"""
from __future__ import annotations

import json
import time as clock
from datetime import date
from typing import NamedTuple

from flask import flash, g, redirect, render_template, request, url_for

from . import palettes, style
from .forms import telling
from .languages import say

TABLES = """
    CREATE TABLE IF NOT EXISTS saved_looks (  -- look is the settings in it, as JSON
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, look TEXT NOT NULL);
"""


class Part(NamedTuple):
    name: str
    settings: tuple[str, ...]  # from store.DEFAULTS
    # Whether it goes along to someone else: "yes" and "ask" are ticked and unticked to start with, and "never" isn't offered.
    # Anything private has to be "ask" or "never".
    sends: str


PARTS = {
    "colors": Part("Colors of this site", ("site_theme", "site_shade", "site_colors"), "yes"),
    "wall": Part("Colors on your wall", ("theme", "theme_shade", "theme_colors", "live_theme", "live_shade", "live_colors"), "yes"),
    "background": Part("Background", ("site_backdrop", "site_backdrop_strength", "live_backdrop", "live_backdrop_strength", "backdrop", "backdrop_strength"), "yes"),
    "calendars": Part("Calendar colors and emoji", ("calendar_colors", "calendar_emoji"), "never"),  # by calendar, and someone else has other ones
    "style": Part("Calendar and event style", tuple(style.SETTINGS), "yes"),
    "font": Part("Font", ("font",), "yes"),
    "text": Part("Text size", ("site_text", "live_text"), "ask"),  # some people need theirs
    "festive": Part("Garland and celebrations", ("dress_up", "confetti", "shower", "shower_amount"), "yes"),
}
BY_CALENDAR = ("calendar_colors", "calendar_emoji")  # settings with something for each calendar, by the names in Store.place_calendars
STAYS = ("photo:",)  # a setting whose value starts with one of these never goes to someone else, whatever its part says
MIXED = {"site_colors": "site_theme", "theme_colors": "theme", "live_colors": "live_theme"}  # only count when that theme is "own"
SEASONS = {"winter": "Winter", "spring": "Spring", "summer": "Summer", "fall": "Fall"}
MONTHS = {False: ("December", "March", "June", "September"), True: ("June", "September", "December", "March")}  # when each starts, and True is south of the equator
MOST, LONGEST = 50, 40  # looks, and letters in a name
MOST_WAITING, MOST_TO_ONE = 30, 5  # sent to someone who hasn't answered, and by the same person
GONE = "That look isn't there anymore, so nothing was changed."


def south(s: dict) -> bool:
    """Whether the seasons are the ones south of the equator, going by the weather's place until someone picks."""
    if s["seasons_south"] is None:
        return bool(s["weather_place"]) and s["weather_place"]["lat"] < 0
    return s["seasons_south"]


def season(day: date, south: bool) -> str:
    return tuple(SEASONS)[(day.month % 12 // 3 + 2 * south) % 4]


def capture(s: dict, parts=tuple(PARTS)) -> dict:
    """How everything in these parts looks now."""
    look = {k: s[k] for p in parts for k in PARTS[p].settings if k not in MIXED or s[MIXED[k]] == "own"}
    for k in look.keys() & set(BY_CALENDAR):  # the automatic ones too, so switching back makes them automatic again
        look[k] = dict.fromkeys(("own", *s["calendar_slots"], "holidays"), "") | s[k]
    return look


def settings_for(look: dict, s: dict) -> dict:
    """The settings to save to switch to a look."""
    known = {k for p in PARTS.values() for k in p.settings}
    values = {k: v for k, v in look.items() if k in known}
    for k in values.keys() & set(BY_CALENDAR):  # calendars added since keep theirs, and removed ones stay away
        here = {"own", *s["calendar_slots"], "holidays", *s[k]}
        values[k] = {name: picked for name, picked in (s[k] | values[k]).items() if picked and name in here}
    return values


def in_use(look: dict, s: dict) -> bool:
    return all(s[k] == v for k, v in settings_for(look, s).items())


def for_someone(look: dict, allowed: set[str]) -> dict:
    """What goes along when a look is sent."""
    return {k: v for k, v in look.items() if k in allowed and not (isinstance(v, str) and v.startswith(STAYS))}


def parts_of(look: dict) -> list[str]:
    return [key for key, part in PARTS.items() if part.settings[0] in look]


class SavedLooks:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) | {"look": json.loads(r["look"])} for r in db.execute("SELECT * FROM saved_looks ORDER BY name COLLATE NOCASE, id")]

    def one(self, look_id: int) -> dict:
        found = next((x for x in self.all() if x["id"] == look_id), None)
        if not found:
            raise ValueError(GONE)
        return found

    @staticmethod
    def _name(db, name: str, but: int = 0) -> str:
        name = " ".join(name.split())[:LONGEST]
        if not name:
            raise ValueError("Give your look a name, such as Cozy winter.")
        if db.execute("SELECT 1 FROM saved_looks WHERE name = ? COLLATE NOCASE AND id != ?", (name, but)).fetchone():
            raise ValueError(f"You already have a look called {name}. Pick another name.")
        return name

    def add(self, name: str, look: dict) -> int:
        if not look:
            raise ValueError("Pick at least one thing to keep in your look.")
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM saved_looks").fetchone()[0] >= MOST:
                raise ValueError(f"That's the most looks you can save ({MOST}). Delete one first.")
            return db.execute("INSERT INTO saved_looks (name, look) VALUES (?, ?)", (self._name(db, name), json.dumps(look))).lastrowid

    def free_name(self, name: str) -> str:
        """The name, with a number if there's one called that already."""
        taken, n, free = {x["name"].lower() for x in self.all()}, 1, name
        while free.lower() in taken:
            n += 1
            free = f"{name[:LONGEST - 4]} {n}"
        return free

    def rename(self, look_id: int, name: str) -> None:
        with self.db() as db:
            if not db.execute("UPDATE saved_looks SET name = ? WHERE id = ?", (self._name(db, name, look_id), look_id)).rowcount:
                raise ValueError(GONE)

    def replace(self, look_id: int, look: dict) -> None:
        with self.db() as db:
            db.execute("UPDATE saved_looks SET look = ? WHERE id = ?", (json.dumps(look), look_id))

    def remove(self, look_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM saved_looks WHERE id = ?", (look_id,))


class SentLooks:
    """Looks on their way to someone, until they keep them or say no. Saved with the accounts."""

    def __init__(self, db):
        self.db = db
        with db() as open_db:
            open_db.executescript("""
                CREATE TABLE IF NOT EXISTS sent_looks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, sender INTEGER NOT NULL, receiver INTEGER NOT NULL,
                    name TEXT NOT NULL, look TEXT NOT NULL, sent REAL NOT NULL);
            """)

    def send(self, account: dict, to: str, name: str, look: dict) -> str:
        to = to.strip().lower()
        if not look:
            raise ValueError("Pick at least one thing to send.")
        with self.db() as db:
            person = db.execute("SELECT id FROM accounts WHERE name = ?", (to,)).fetchone()
            if not person:
                raise ValueError("Nobody here has that user name. They need an account on this site first.")
            if person["id"] == account["id"]:
                raise ValueError("That's you. This look is already yours.")
            waiting = [r["sender"] for r in db.execute("SELECT sender FROM sent_looks WHERE receiver = ?", (person["id"],))]
            if len(waiting) >= MOST_WAITING or waiting.count(account["id"]) >= MOST_TO_ONE:
                raise ValueError(f"{to} has a few looks to answer first. Try again later.")
            db.execute("INSERT INTO sent_looks (sender, receiver, name, look, sent) VALUES (?, ?, ?, ?, ?)",
                       (account["id"], person["id"], name, json.dumps(look), clock.time()))
        return to

    def waiting(self, account_id: int) -> list[dict]:
        """What someone was sent and hasn't answered."""
        return self._with("sender", "receiver", account_id)

    def unanswered(self, account_id: int) -> list[dict]:
        """What someone sent that wasn't answered yet."""
        return self._with("receiver", "sender", account_id)

    def _with(self, other: str, mine: str, account_id: int) -> list[dict]:
        with self.db() as db:
            return [dict(r) | {"look": json.loads(r["look"])} for r in db.execute(f"""
                SELECT sent_looks.*, accounts.name AS person FROM sent_looks JOIN accounts ON accounts.id = sent_looks.{other}
                WHERE sent_looks.{mine} = ? ORDER BY sent_looks.id""", (account_id,))]

    def remove(self, sent_id: int, account_id: int) -> None:
        """For either of the two."""
        with self.db() as db:
            db.execute("DELETE FROM sent_looks WHERE id = ? AND ? IN (sender, receiver)", (sent_id, account_id))

    def forget(self, account_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM sent_looks WHERE ? IN (sender, receiver)", (account_id,))


def switch(store, look: dict, **more) -> None:
    """Make everything look like this. How it was is kept, for going back once."""
    s = store.settings()
    values = settings_for(look, s)
    if any(s[k] != v for k, v in values.items()):
        # With the colors someone mixed, even ones that aren't in use, since the new look can have others.
        values["look_before"] = capture(s) | {k: s[k] for k in MIXED}
    store.save_settings(**values, **more)


def turn(store, day: date) -> None:
    """Switch to the new season's look the first time anything shows after it starts. Whatever someone changes after that stays."""
    s = store.settings()
    if not s["season_looks"] or s["season_seen"] == (now := season(day, south(s))):
        return
    look = next((x["look"] for x in store.saved_looks.all() if x["id"] == s["season_looks"].get(now)), {})
    switch(store, look, season_seen=now)


def register(app, accounts, today, css_colors):
    def preview(look: dict, s: dict) -> dict:
        """The little picture of a look: its colors, and the dark ones too if the device picks."""
        s = s | {"site_colors": {}} | look
        saved = ("full", s["site_theme"], s["site_colors"])
        shade = palettes.settle(*saved, s["site_shade"])[1]
        return {"css": css_colors(palettes.pick_theme(*saved, shade)), "dark": css_colors(palettes.pick_theme(*saved, "dark")) if shade == "auto" else None,
                "parts": [say("Everything")] if len(parts_of(look)) == len(PARTS) else [PARTS[p].name for p in parts_of(look)]}

    def shown(found: list[dict], s: dict) -> list[dict]:
        return [x | preview(x["look"], s) | {"now": in_use(x["look"], s)} for x in found]

    def for_look_page() -> dict:
        s = g.store.settings()
        return {"saved": shown(g.store.saved_looks.all(), s), "parts": PARTS, "longest": LONGEST,
                "can_go_back": bool(s["look_before"]) and not in_use(s["look_before"], s)}

    def back():
        return redirect(url_for("look_page", _anchor="saved") if request.form.get("back") == "look" else url_for("looks_page"))

    def ticked() -> list[str]:
        return [p for p in PARTS if p in request.form.getlist("parts")]

    @app.get("/looks")
    def looks_page():
        s = g.store.settings()
        here = south(s)
        return render_template(
            "looks.html", page="look", **for_look_page(), waiting=shown(accounts.sent_looks.waiting(g.user["id"]), s),
            unanswered=accounts.sent_looks.unanswered(g.user["id"]), parts_of=parts_of, seasons=[(k, name, when) for (k, name), when in zip(SEASONS.items(), MONTHS[here])],
            season_looks=s["season_looks"], season=season(today(), here), south=here)

    @app.post("/looks")
    def save_look():
        with telling():
            name = request.form.get("name", "")
            g.store.saved_looks.add(name, capture(g.store.settings(), ticked()))
            flash(f"Saved. You can switch back to {' '.join(name.split())[:LONGEST]} at any time.")
        return back()

    @app.post("/looks/<int:look_id>/use")
    def use_look(look_id):
        with telling():
            switch(g.store, g.store.saved_looks.one(look_id)["look"])
        return back()

    @app.post("/looks/back")
    def look_back():
        if before := g.store.settings()["look_before"]:
            switch(g.store, before)
        return back()

    @app.post("/looks/<int:look_id>")
    def rename_look(look_id):
        with telling():
            g.store.saved_looks.rename(look_id, request.form.get("name", ""))
        return back()

    @app.post("/looks/<int:look_id>/update")
    def update_look(look_id):
        with telling():
            look = g.store.saved_looks.one(look_id)
            parts = ticked()
            if not parts:
                raise ValueError("Pick at least one thing to keep in your look.")
            g.store.saved_looks.replace(look_id, capture(g.store.settings(), parts))
            flash(f"{look['name']} is now how things look at the moment.")
        return back()

    @app.post("/looks/<int:look_id>/delete")
    def delete_look(look_id):
        g.store.saved_looks.remove(look_id)
        g.store.save_settings(season_looks={k: n for k, n in g.store.settings()["season_looks"].items() if n != look_id})
        return back()

    @app.post("/looks/seasons")
    def save_seasons():
        f, s = request.form, g.store.settings()
        mine = {x["id"]: x["look"] for x in g.store.saved_looks.all()}
        picked = {k: int(f[k]) for k in SEASONS if f.get(k, "").isdecimal() and int(f[k]) in mine}
        g.store.save_settings(season_looks=picked, seasons_south=f.get("south") == "1")
        now = season(today(), f.get("south") == "1")
        g.store.save_settings(season_seen=now)
        # Only when this season's look is new, so saving the others doesn't undo what was changed since it started.
        if now in picked and (picked[now] != s["season_looks"].get(now) or now != s["season_seen"]):
            switch(g.store, mine[picked[now]])
        flash("Saved. Your look changes by itself when the season does." if picked else "Saved. Your look stays the same all year.")
        return redirect(url_for("looks_page", _anchor="seasons"))

    @app.post("/looks/<int:look_id>/send")
    def send_look(look_id):
        with telling():
            look = g.store.saved_looks.one(look_id)
            # Only settings of the ticked parts, and never ones from a part that stays here, whatever the form says.
            allowed = {k for p in ticked() if PARTS[p].sends != "never" for k in PARTS[p].settings}
            to = accounts.sent_looks.send(g.user, request.form.get("to", ""), look["name"], for_someone(look["look"], allowed))
            flash(f"{look['name']} is on its way to {to}. They can keep it or say no.")
        return back()

    @app.post("/looks/sent/<int:sent_id>/keep")
    def keep_look(sent_id):
        with telling():
            sent = next((x for x in accounts.sent_looks.waiting(g.user["id"]) if x["id"] == sent_id), None)
            if not sent:
                raise ValueError(GONE)
            name = g.store.saved_looks.free_name(sent["name"])
            g.store.saved_looks.add(name, sent["look"])
            accounts.sent_looks.remove(sent_id, g.user["id"])
            flash(f"{name} is with your saved looks now. Nothing changes until you switch to it.")
        return back()

    @app.post("/looks/sent/<int:sent_id>/remove")
    def remove_sent_look(sent_id):
        accounts.sent_looks.remove(sent_id, g.user["id"])
        return back()

    return for_look_page
