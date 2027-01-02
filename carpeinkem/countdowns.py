"""Countdowns to send to people, such as to a wedding or a trip. They open from a link, without an account.

Each is a copy of a name and a day that its owner typed or picked, kept in their own database, so a link never leads to
anything else on their calendar. The accounts only keep whose each link is, so a link that's left over finds nothing.
"""
from __future__ import annotations

import secrets
import time as clock
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from flask import flash, g, redirect, render_template, request, url_for

from . import palettes, templates
from .emoji import EMOJI
from .languages import say
from .languages.dates import heading
from .forms import UNKNOWN_ZONE, ZONES, known_zone, telling

TABLES = """
    CREATE TABLE IF NOT EXISTS shared_countdowns (  -- start is empty for a whole day, and zone is where the day or time is
        id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL UNIQUE, title TEXT NOT NULL, host TEXT NOT NULL, note TEXT NOT NULL,
        day TEXT NOT NULL, start TEXT NOT NULL, zone TEXT NOT NULL, icon TEXT NOT NULL, theme TEXT NOT NULL);
"""
LONGEST = {"title": 100, "host": 60, "note": 500}
MOST = 50
KEPT_DAYS = 30  # after the day, until a countdown is deleted
YEARS = 10  # how far ahead one can be
GONE = "That countdown isn't there anymore, so nothing was changed."


def read(f, today: date, before: str = "") -> dict:
    """What someone typed. `before` is the day it had, which can stay even if it's over."""
    row = {"title": " ".join(f.get("title", "").split())[:LONGEST["title"]], "host": " ".join(f.get("host", "").split())[:LONGEST["host"]],
           "note": f.get("note", "").strip()[:LONGEST["note"]], "zone": f.get("zone", "").strip(),
           "icon": f.get("icon", "") if f.get("icon") in EMOJI else "", "theme": f.get("theme", "")}
    if not row["title"]:
        raise ValueError("Write what you're counting down to.")
    try:
        day = date.fromisoformat(f.get("day", ""))
        start = f"{time.fromisoformat(f['start']):%H:%M}" if f.get("start") else ""
    except ValueError:
        raise ValueError("Check the day and time.") from None
    if day < today and str(day) != before:
        raise ValueError("Pick today or a later day.")
    if day > today + timedelta(366 * YEARS):
        raise ValueError(f"Pick a day in the next {YEARS} years.")
    if not known_zone(row["zone"]):
        raise ValueError(UNKNOWN_ZONE)
    if row["theme"] not in palettes.themes("full"):
        row["theme"] = "classic"
    return row | {"day": str(day), "start": start}


def count(row: dict, now: float) -> dict:
    """Where a countdown is: "counting", "here" for the rest of its day, or "over". `left` is the seconds until that changes, or until the number of days does."""
    zone, day = ZoneInfo(row["zone"]), date.fromisoformat(row["day"])
    today = datetime.fromtimestamp(now, zone).date()
    at = datetime.combine(day, time.fromisoformat(row["start"] or "00:00"), zone).timestamp()
    midnight = datetime.combine(today + timedelta(1), time(), zone).timestamp()
    days = (day - today).days
    found = {"days": abs(days), "at": int(at), "timed": bool(row["start"]), "state": "counting" if days > 0 else "over" if days < 0 else "here", "left": midnight - now}
    if row["start"] and days >= 0 and at > now:
        found |= {"state": "counting", "left": at - now}
    return found


def parts(seconds: float) -> dict[str, int]:
    minutes, s = divmod(int(seconds), 60)
    hours, m = divmod(minutes, 60)
    return {"days": hours // 24, "hours": hours % 24, "minutes": m, "seconds": s}


def when(row: dict, hours: int) -> str:
    day = date.fromisoformat(row["day"])
    words = heading(day, "%A, %B %-d, %Y")
    if row["start"]:
        words = say("{date} at {time} ({place} time)", date=words, time=templates.clock_words(time.fromisoformat(row["start"]), hours), place=row["zone"].split("/")[-1].replace("_", " "))
    return words


class Countdowns:
    def __init__(self, accounts):
        self.accounts, self.db = accounts, accounts.db
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS countdown_links (token TEXT PRIMARY KEY, account INTEGER NOT NULL)")

    @staticmethod
    def all(store) -> list[dict]:
        with store.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM shared_countdowns ORDER BY day, start, id")]

    @staticmethod
    def one(store, number: int) -> dict:
        with store.db() as db:
            row = db.execute("SELECT * FROM shared_countdowns WHERE id = ?", (number,)).fetchone()
        if not row:
            raise ValueError(GONE)
        return dict(row)

    def find(self, token: str) -> tuple[dict, int] | None:
        """The countdown a link leads to, and whether its owner's clock has 12 or 24 hours."""
        with self.db() as db:
            link = db.execute("SELECT account FROM countdown_links WHERE token = ?", (token,)).fetchone()
        owner = link and self.accounts.get(link["account"])
        if not owner:
            return None
        store = self.accounts.store(owner)
        with store.db() as db:
            row = db.execute("SELECT * FROM shared_countdowns WHERE token = ?", (token,)).fetchone()
        return (dict(row), int(store.settings()["clock"])) if row else None

    def add(self, store, account: int, row: dict) -> int:
        token = secrets.token_urlsafe(18)
        with store.db() as db:
            if db.execute("SELECT COUNT(*) FROM shared_countdowns").fetchone()[0] >= MOST:
                raise ValueError(f"There's room for {MOST} countdowns. Turn one off first.")
            number = db.execute("""INSERT INTO shared_countdowns (token, title, host, note, day, start, zone, icon, theme)
                VALUES (:token, :title, :host, :note, :day, :start, :zone, :icon, :theme)""", row | {"token": token}).lastrowid
        with self.db() as db:
            db.execute("INSERT INTO countdown_links VALUES (?, ?)", (token, account))
        return number

    @staticmethod
    def change(store, number: int, row: dict) -> None:
        with store.db() as db:
            if not db.execute("""UPDATE shared_countdowns SET title = :title, host = :host, note = :note, day = :day, start = :start,
                    zone = :zone, icon = :icon, theme = :theme WHERE id = :id""", row | {"id": number}).rowcount:
                raise ValueError(GONE)

    def end(self, store, number: int) -> None:
        with store.db() as db:
            row = db.execute("SELECT token FROM shared_countdowns WHERE id = ?", (number,)).fetchone()
            db.execute("DELETE FROM shared_countdowns WHERE id = ?", (number,))
        if row:
            with self.db() as db:
                db.execute("DELETE FROM countdown_links WHERE token = ?", (row["token"],))

    def tidy(self) -> None:
        """Delete countdowns a while after their day, and links that lead nowhere."""
        with self.db() as db:
            links = db.execute("SELECT * FROM countdown_links").fetchall()
        for link in links:
            try:
                found = self.find(link["token"])
                if not found:
                    with self.db() as db:
                        db.execute("DELETE FROM countdown_links WHERE token = ?", (link["token"],))
                elif (now := count(found[0], clock.time()))["state"] == "over" and now["days"] > KEPT_DAYS:
                    self.end(self.accounts.store(self.accounts.get(link["account"])), found[0]["id"])
            except Exception as error:  # such as an account deleted a moment ago
                print(f"carpeinkem: {type(error).__name__} while tidying up a countdown")


def register(app, accounts, today, zone, away, css_colors):
    mine = accounts.countdowns

    def page(row: dict | None = None):
        """All of them with a form for a new one, or one with its link."""
        if request.method == "POST":
            form = request.form
        elif row:
            form = row
        else:
            theme = g.store.settings()["site_theme"]
            form = {"host": g.user["name"], "zone": zone().key, "theme": theme if theme in palettes.themes("full") else "classic"}
        now, hours = clock.time(), int(g.store.settings()["clock"])
        known = [] if row else [(title, today() + timedelta(days)) for title, days in g.store.countdowns(today(), away(), 8)]
        return render_template(
            "countdowns.html", page="countdowns", row=row, form=form, known=known, icons=EMOJI, zones=ZONES, longest=LONGEST, kept=KEPT_DAYS, today=today(),
            themes={k: t.name for k, t in palettes.themes("full").items()}, when=row and when(row, hours), link=row and url_for("shared_countdown", token=row["token"], _external=True),
            saved=[] if row else [c | {"when": when(c, hours), "now": count(c, now)} for c in mine.all(g.store)])

    @app.route("/countdowns", methods=["GET", "POST"])
    def countdowns_page():
        if request.method == "POST":
            with telling():  # what was typed stays on the page
                number = mine.add(g.store, g.user["id"], read(request.form, today()))
                return redirect(url_for("countdown_page", number=number))
        return page()

    @app.route("/countdowns/<int:number>", methods=["GET", "POST"])
    def countdown_page(number):
        with telling():
            row = mine.one(g.store, number)
            if request.method == "POST":
                with telling():
                    mine.change(g.store, number, read(request.form, today(), row["day"]))
                    flash("Saved. The link shows it now.")
                    return redirect(url_for("countdown_page", number=number))
            return page(row)
        return redirect(url_for("countdowns_page"))

    @app.post("/countdowns/<int:number>/off")
    def countdown_off(number):
        mine.end(g.store, number)
        flash("That countdown is deleted, and its link stopped working.")
        return redirect(url_for("countdowns_page"))

    @app.get("/countdown/<token>")
    def shared_countdown(token):
        """What a guest sees. They have no account, so nothing here may use g.user or flash(), which would give them a cookie."""
        found = mine.find(token)
        if not found:
            return render_template("countdown.html", row=None), 404
        row, hours = found
        now = count(row, clock.time())
        light, dark = (css_colors(palettes.themes("full", shade)[row["theme"]]) for shade in ("light", "dark"))
        return render_template("countdown.html", row=row, now=now, parts=parts(now["left"]), when=when(row, hours), look=light, look_dark=dark)
