"""The calendar site, and the picture the screen downloads from it."""
from __future__ import annotations

import calendar
import gc
import gzip
import hashlib
import hmac
import io
import ipaddress
import os
import re
import secrets
import threading
import time as clock
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from flask import Flask, Response, abort, flash, g, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from markupsafe import Markup

from . import alerts, backdrops, backup, badges, bills, book, cards, care, checkins, collections_page, countdowns, decor, download, emoji, family, find, focus, gifts, goals, google, holidays, journal, last_times, lettering, looks, mail, memories, moods, morning, naming, pages, palettes, paper, parties, photos, push, questions, quick, repeats, resets, routines, saved_looks, savings, schedules, screens, search, shelf, showers, sky, small_wins, someday, start, style, templates, trip_plans, trips, twostep, weather, welcome, widget_pages, widgets, year as year_review
from .accounts import EMAILED_HOURS, INVITE_DAYS, MIN_PASSWORD, Accounts
from .canvas import clean, default_scale
from .cli import WEEKDAYS, draw, make_image
from .forms import UNKNOWN_ZONE, ZONES, known_zone, telling
from .languages import LANGUAGES, best, current, mark_words, say, speaking, use as speak
from .languages.pages import Site
from .lists import LONGEST_NOTE, UP_FOR, Together
from .model import month_grid, sort_events
from .repeats import REPEATS, days_of
from .store import AHEAD, ALERTS, BACK, BIG_DAYS, DEFAULTS, REMINDERS

SCREENS = {
    "1600x1200 color6": "13.3 inch color, wide (reTerminal E1004)",
    "1200x1600 color6": "13.3 inch color, tall (reTerminal E1004)",
    "1600x1200 bw": "13.3 inch, black and white only, wide",
    "1872x1404 gray16": "10.3 inch gray, wide (reTerminal E1003)",
    "1404x1872 gray16": "10.3 inch gray, tall (reTerminal E1003)",
    "800x480 gray4": "7.5 inch gray (reTerminal E1001)",
    "800x480 color6": "7.3 inch color (reTerminal E1002)",
}
DISPLAYS = {
    "eink": ("E-ink screen", "Downloads a picture, then sleeps to save its battery."),
    "live": ("Tablet, monitor or TV", "Keeps a web page open, in full color."),
}
TEXT_SIZES = {"normal": 1, "large": 1.25, "largest": 1.5}
CODE_MINUTES = 10  # to type in a code after the password
MAX_WRONG_CODES = 20  # from an app, a day, for each account
COLORS_FOR = {"theme": "theme_colors", "live_theme": "live_colors", "site_theme": "site_colors"}  # settings
SHADE_FOR = {"theme": "theme_shade", "live_theme": "live_shade", "site_theme": "site_shade"}
MORE_SHADES = {"site_theme": {"auto": "Match my device"}, "live_theme": {"sun": "Dark at sunset"}}  # besides light and dark
SITE_TEXT = {"normal": 1, "large": 1.15, "largest": 1.3}
LIVE_SIDE = range(240, 3841)  # pixels, each way
NIGHT_MODES = {  # what a live display does at night, and how much of its brightness is left
    "bright": ("Stay bright", 100), "dim": ("Dim", 25), "low": ("Very dim", 10), "black": ("Go black", 0),
}
YEARS = range(1970, 2101)
PAPERS = {"letter": ("Letter", 11, 8.5), "a4": ("A4", 11.69, 8.27), "half": ("Half letter", 8.5, 5.5), "a5": ("A5", 8.27, 5.83)}  # inches, on its side
SHAPES = {"wide": "Wide", "tall": "Tall"}
CHOICES = {  # settings that are one of a few words
    "display": DISPLAYS, "live_text": TEXT_SIZES, "live_dim": NIGHT_MODES, "site_text": SITE_TEXT, "alert_text": ("private", "full"), "morning": morning.SAYS,
    "language": LANGUAGES, "font": lettering.FONTS, "week_starts": WEEKDAYS, "holidays": ("", *holidays.COUNTRIES), "weather_units": weather.UNITS, **style.SETTINGS,
    "shower": showers.NAMES, "shower_amount": showers.AMOUNTS,
}
SHRINKS = ("text/html", "application/json", "application/manifest+json")  # sent compressed
# What to call a device, by a word in what its browser says it is.
DEVICES = {"SmartTV": "TV", "SMART-TV": "TV", "Web0S": "TV", "CrKey": "TV", "BRAVIA": "TV", "iPhone": "iPhone", "iPad": "iPad", "Android": "Android", "CrOS": "Chromebook",
           "Windows": "Windows computer", "Macintosh": "Mac", "Linux": "Linux computer"}
OPEN = ("login", "login_code", "sample_picture", "shower_file", "join", "forgot", "font", "app_file", "manifest", "screen", "live_page", "live_pair", "live_picture", "live_lists", "live_check", "invitation", "invitation_file", "shared_countdown", None)  # no sign-in needed
ABOUT = ("terms", "privacy", "credits", "app_page")  # none needed here either, but they look the way someone who's signed in likes


def enough(theme: palettes.Theme, amount: float, least: float, on: palettes.RGB | None = None) -> palettes.RGB:
    """The paper with this much of the ink in it, or more if it takes more to be seen on the paper, or on a fill."""
    mixes = (theme.mix(min(1, amount + n / 50)) for n in range(51))
    return next((c for c in mixes if palettes.contrast(c, on or theme.paper) >= least), theme.ink)


def css_colors(theme: palettes.Theme) -> dict[str, str]:
    """A theme as the CSS colors the pages use. Only ever numbers from the theme, never text someone typed."""
    colors = {
        "ink": theme.ink, "paper": theme.paper, "highlight": theme.highlight, "on-highlight": palettes.text_on(theme.highlight),
        "faint": theme.mix(.03), "soft": theme.mix(.055), "softer": theme.mix(.1), "line": theme.mix(.2),
        "quiet": enough(theme, .72, 4.5, theme.mix(.1)), "edge": enough(theme, .3, 3), "pressed": theme.mix(.85),
        "focus": theme.accents[0] if palettes.contrast(theme.accents[0], theme.paper) >= 3 else theme.ink,
    } | {f"c{i}": c for i, c in enumerate(theme.accents)} | {f"on-c{i}": palettes.text_on(c) for i, c in enumerate(theme.accents)}
    return {k: palettes.to_hex(v) for k, v in colors.items()} | {
        "scheme": "light" if palettes.text_on(theme.paper) == palettes.BLACK else "dark"}


def night_left(now: datetime, start: time, end: time) -> int:
    """Seconds until the night is over, or 0 during the day."""
    t = now.time()
    if not (start <= t < end if start < end else t >= start or t < end):
        return 0
    morning = datetime.combine(now.date() + timedelta(t >= end), end, now.tzinfo)
    return max(1, int(morning.timestamp() - now.timestamp()))  # timestamps, for the nights the clocks change


def night_mode(settings: dict) -> str:
    """One of NIGHT_MODES. It was only on or off at first, and is still saved that way for some."""
    return {True: "dim", False: "bright"}.get(settings["live_dim"], settings["live_dim"])


def create_app(folder: Path, password: str = "", https: bool = False, name: str = "owner",
               mailer: mail.Mailer | None = None, client: google.Client | None = None, practice: bool = False) -> Flask:
    """`password` and `name` are for the first account, and only used until it exists.
    Without a `mailer`, nobody is offered a password reset by email, and without a `client`, nobody can connect Google.
    `practice` marks every page of a copy that was made to try out a backup."""
    accounts = Accounts(folder, password, name)
    accounts.google = client
    app = Site(__name__, template_folder="web", static_folder=None)
    app.accounts = accounts
    app.secret_key = accounts.session_key()
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=https,
        PERMANENT_SESSION_LIFETIME=timedelta(days=90), MAX_CONTENT_LENGTH=256 * 1024,
    )
    speak("en")
    mark_words()
    app.jinja_env.trim_blocks = app.jinja_env.lstrip_blocks = True
    app.jinja_env.globals["LANGUAGES"] = LANGUAGES
    app.jinja_env.filters["t"] = say  # for words that come from the code, see languages/pages.py
    guard, failures = threading.Lock(), {}  # wrong passwords, by address
    asked, mailed = {}, {}  # reset links asked for, by address, and emails sent, by account
    replying = {}  # replies to invites, by address
    pairing = {}  # screens that asked for a code to show, by address
    wrong_codes = {}  # for two-step sign-in, by account
    loading = threading.BoundedSemaphore(3)  # calendar links being tried at once
    testing = threading.BoundedSemaphore(2)  # test alerts being sent at once
    looked_up = {}  # what "On this day" found, and from what, by account
    started = clock.time_ns()  # an update can change how pictures are drawn

    # g.user is the account a request is for, g.store is that account's data, g.shared the shared calendars it's in,
    # and g.google the Google calendars it shows.
    # g.together has the account's lists with the ones on those.

    def use(account: dict) -> None:
        g.user, g.store = account, accounts.store(account)
        g.store.keep_settings = request.method == "GET"
        speak(g.store.settings()["language"])
        g.shared = accounts.shared.of(account["id"])
        g.google = g.store.google.shown() if client else []
        g.together = Together(g.store.lists, g.shared, lambda c: accounts.shared.store(c).lists)
        saved_looks.turn(g.store, today())

    def stamp(account: dict) -> str:
        """Changes with the password, which signs out every other device."""
        return hmac.new(app.secret_key.encode(), account["password"].encode(), "sha256").hexdigest()

    def start_session(account: dict) -> None:
        session.clear()
        session.permanent = True
        session.update(user=account["id"], ok=stamp(account))
        with guard:
            wrong_codes.pop(account["id"], None)

    def zone() -> ZoneInfo:
        return ZoneInfo(g.store.settings()["timezone"] or "UTC")

    def today() -> date:
        return datetime.now(zone()).date()

    def show_time():
        """What writes a time the way this person likes it."""
        hours = int(g.store.settings()["clock"])
        return lambda t: templates.clock_words(t, hours)

    def own_templates() -> Path | None:
        """Template files are code, so only the owner's account gets the extra ones on the server."""
        return folder / "templates" if g.user["owner"] else None

    def all_events(start: date, end: date):
        """Every event with the row it came from, or None when it can't be changed on the calendar page."""
        return accounts.events(g.store, g.shared, start, end, zone())

    def calendars() -> dict[str, str]:
        """The name of everything that has a color, in the order all_events numbers them."""
        found = {"own": say("Only you") if g.shared or g.google else say("My calendar")}
        for kind, some in (("link", g.store.links()), ("shared", g.shared), ("google", g.google)):
            found |= {f"{kind}{c['id']}": c["name"] for c in some}
        country = holidays.COUNTRIES.get(g.store.settings()["holidays"])
        return found | {"holidays": say("Holidays ({x})", x=say(country)) if country else ""}

    def color_places() -> list[tuple[int, str]]:
        return g.store.place_calendars(list(calendars()))

    def calendar_emoji() -> list[str]:
        """What goes in front of each calendar's events, or empty, in the same order."""
        color_places()  # drops what was picked for a link that's gone
        picked = g.store.settings()["calendar_emoji"]
        return [picked.get(key, "") for key in calendars()]

    def past(days: list[date]) -> list[list[memories.Memory]]:
        """What "On this day" says on each of these days. Going through years of events is slow, so it's kept until any of them changes."""
        s = g.store.settings()
        made_from = (today(), zone().key, current(), s["past_hidden"], s["holidays"], g.store.mark(), [(c["id"], c["timezone"], accounts.shared.store(c).mark()) for c in g.shared])
        before, known = looked_up.get(g.user["id"], (None, {}))
        if before != made_from:
            known = {}
        if missing := [d for d in days if d not in known]:
            everything = all_past()
            known = known | {d: everything.on(d) for d in missing}
            looked_up[g.user["id"]] = made_from, known
        return [known[d] for d in days]

    def all_past() -> memories.Past:
        """What "On this day" picks from: everything that's kept, and years back for events that were added here.
        `past` has to notice when any of it changes, so something new in here goes in Store.mark or its `made_from` too."""
        first, kept, end = date(YEARS[0], 1, 1), today() - BACK, today() + AHEAD
        found = [(e, row) for e, row in all_events(kept, end) if not (row and (row.get("big_day") or row.get("bill") or row.get("schedule")))]
        found += g.store.own_events(first, kept, once=True) + g.store.trip_plans.events(first, kept)
        for shared in g.shared:
            found += accounts.shared.events(shared, first, kept, zone(), once=True)
            found += accounts.shared.store(shared).trip_plans.events(first, kept)
        found += [(e, None) for e in g.store.big_day_events(first, today(), once=True)]
        return memories.Past(found, g.store.settings()["past_hidden"], {e.title for e in g.store.holiday_events(kept, end)})

    def due() -> list[bills.Due]:
        """The renewals and bills that are close, soonest first."""
        found = [d for store in (g.store, *map(accounts.shared.store, g.shared)) for d in store.bills.close(today())]
        return [one for _, one in sorted(found, key=lambda x: (x[0], x[1].title))]

    def away() -> list[tuple[int, str]]:
        """How many days until each trip, also ones on shared calendars."""
        return [t for store in (g.store, *map(accounts.shared.store, g.shared)) for t in store.trip_plans.countdowns(today())]

    def in_shared(calendar_id: int) -> dict:
        """A shared calendar, if this person is in it."""
        return next((c for c in g.shared if c["id"] == calendar_id), None) or abort(404)

    def store_for(calendar_id: str | None):
        """Where events are kept: a shared calendar's number, or empty for the person's own."""
        if not calendar_id:
            return g.store
        return accounts.shared.store(in_shared(int(calendar_id) if calendar_id.isdecimal() else 0))

    def put_event(values: dict, event_id: int | None = None) -> None:
        """Save to the calendar picked in the form. ?cal= in the address is the one the event is on now."""
        now = request.args.get("cal", "")
        to = request.form.get("calendar", now)
        source, minutes = store_for(now), trips.read(request.form)
        if to.startswith("g"):
            return put_in_google(values, int(to[1:]) if to[1:].isdecimal() else 0, source, event_id)
        target = store_for(to)
        if event_id is not None and values["repeat"] != "none" and accounts.parties.has(source, event_id):
            raise ValueError("People are invited to this event, so it can't repeat. Turn its invite off first.")
        if "for" in request.form:  # sent with the names, since none of them ticked sends nothing
            values = values | {"who": accounts.family.mark(in_shared(int(to)), request.form.getlist("who")) if to else ""}
        travelers = {}
        if event_id is None or source.path == target.path:
            saved = target.save_event(values, event_id)
        else:
            before = source.own_row(event_id)
            saved = target.save_event({"reminder": before["reminder"], "alert": before["alert"]} | values)
            accounts.parties.move(source, event_id, target, saved, int(to or 0), g.user["id"])
            # Travel times move along, for whoever is on the other calendar too.
            there = {g.user["id"]} | {p["id"] for p in (accounts.shared.people(in_shared(int(to))) if to else ()) if p["joined"]}
            travelers = {k: v for k, v in source.travelers(event_id).items() if k in there}
            source.delete_event(event_id)
        for account_id, n in (travelers | ({} if minutes is None else {g.user["id"]: minutes})).items():
            target.save_trip(str(saved), account_id, n)

    def put_in_google(values: dict, calendar_id: int, source, event_id: int | None) -> None:
        """Add an event to Google Calendar, or move one of ours there."""
        if not client:
            abort(404)
        if values.get("reminder") or event_id is not None and source.own_row(event_id)["reminder"]:
            raise ValueError("Reminders stay on Carpe Inkem, so it can alert you.")
        if event_id is not None and accounts.parties.has(source, event_id):
            raise ValueError("People are invited to this event, so it stays on Carpe Inkem. Turn its invite off first to move it.")
        minutes = trips.read(request.form)
        if minutes is None and event_id is not None:
            minutes = source.travelers(event_id).get(g.user["id"])
        made = g.store.google.add(client, calendar_id, values, zone())
        if event_id is not None:
            source.delete_event(event_id)
        if minutes and made:
            g.store.save_trip(trips.in_google(calendar_id, made), g.user["id"], minutes)
        catch_up()

    def catch_up() -> None:
        """Get what just changed in Google. If too much is going on, the background round does it soon."""
        if loading.acquire(blocking=False):
            try:
                g.store.google.refresh(client, date.today() - BACK, date.today() + AHEAD, max_age=60)
            finally:
                loading.release()

    def scene(template: str | None = None, live: tuple[int, int, float] | None = None, keep: bool = False,
              picks: dict | None = None):
        """What make_image needs. `live` is a browser window's size, and its pixels per unit of that size.
        `keep` is for the e-ink screen's own download, as in Store.weather. `picks` are widgets that aren't saved yet."""
        s, day = g.store.settings(), today()
        look = {"width": s["width"], "height": s["height"], "palette": s["palette"],
                "theme": s["theme"], "own_colors": s["theme_colors"], "shade": s["theme_shade"]}
        if live:
            w, h, ratio = live
            shade = s["live_shade"]
            if shade == "sun":
                shade = "dark" if sky.is_dark(datetime.now(zone()), s["weather_place"]) else "light"
            # Sharper screens get the same size text, drawn with more pixels.
            look = {"width": round(w * ratio), "height": round(h * ratio), "palette": "full",
                    "theme": s["live_theme"], "own_colors": s["live_colors"], "shade": shade,
                    "scale": default_scale(w, h) * ratio * TEXT_SIZES[s["live_text"]]}
        look |= {"calendars": color_places(), "font": s["font"], "style": style.saved(s, calendar_emoji())}
        behind = backdrops.for_screen(g.store, s, "live_theme" if live else "theme", look["palette"])
        events = [e for e, _ in all_events(day - timedelta(45), day + timedelta(60))]
        extra = own_templates()
        tucked, placed = widget_pages.contents(g.store, g.together, datetime.now(zone()), zone(), bool(live), accounts.readings, past, due, away, lambda: caring(), keep, picks)
        name = template or s["live_template" if live else "template"]
        if name == "family" and (calendar := accounts.family.chosen(g.shared, s)):
            holiday = g.store.holiday_events(day, day + timedelta(family.AHEAD + 1))
            tucked = tucked | {"family": accounts.family.for_screen(calendar, day, zone(), holiday)}
        config = {
            "language": s["language"], "template": name, "template_dir": extra and str(extra.resolve()),
            "screen": look, "extras": tucked | {"decor": g.store.decor.between(day - timedelta(45), day + timedelta(60))}, "widgets": placed, "dress": g.store.dress(day), "titled": naming.of(s), "backdrop": behind,
            "calendar": {"timezone": s["timezone"] or "UTC", "week_starts": s["week_starts"], "clock": s["clock"]},
        }
        return config, folder, day, events

    def picture(*args):
        return make_image(*scene(*args))

    def theme_settings(kind: str, s: dict) -> tuple[str, str, dict, str]:
        """What palettes.settle and pick_theme need, for one kind of page or screen."""
        return s["palette"] if kind == "theme" else "full", s[kind], s[COLORS_FOR[kind]], s[SHADE_FOR[kind]]

    def saved_theme(kind: str) -> palettes.Theme:
        return palettes.pick_theme(*theme_settings(kind, g.store.settings()))

    def dark_too(s: dict) -> palettes.Theme | None:
        """The site's dark theme, for someone whose device picks between light and dark."""
        palette, name, own, shade = theme_settings("site_theme", s)
        return palettes.pick_theme(palette, name, own, "dark") if palettes.settle(palette, name, own, shade)[1] == "auto" else None

    def all_colors(theme: palettes.Theme) -> dict[str, str]:
        """css_colors, with one for each calendar."""
        each = palettes.for_calendars("full", theme, color_places())
        return css_colors(theme) | {f"cal{i}": palettes.to_hex(c) for i, c in enumerate(each)} | {f"on-cal{i}": palettes.to_hex(palettes.text_on(c)) for i, c in enumerate(each)}

    @app.context_processor
    def look() -> dict:
        """How the site looks for whoever is signed in. Everyone else gets the usual one."""
        s = g.store.settings() if "store" in g else DEFAULTS
        dark = dark_too(s)
        colors = all_colors if "store" in g else css_colors
        return {
            "language": current(), "menu": pages.menu, "marked": pages.marked, "hidden_pages": pages.hidden, "waiting_pages": pages.waiting, "visiting": pages.visiting,
            "look": colors(palettes.pick_theme(*theme_settings("site_theme", s))), "look_dark": dark and colors(dark),
            "look_print": colors(replace(palettes.pick_theme(*theme_settings("site_theme", s)[:3], "light"), paper=palettes.WHITE)),
            "style_classes": style.classes(s), "emoji": calendar_emoji() if "store" in g else [],
            "zoom": SITE_TEXT[s["site_text"]], "font": lettering.get(s["font"]), "usual_font": lettering.FONTS[lettering.USUAL], "looks_waiting": lambda: accounts.sent_looks.waiting(g.user["id"]), "shortcuts": pages.shortcuts, "can_mail": bool(mailer),
            "cheer": cheer, "can_google": bool(client), "practice": practice, "backups_stopped": "user" in g and bool(g.user["owner"]) and backup.stopped(),
        }

    def backdrop_choices(kind: str) -> dict:
        s = g.store.settings()
        return backdrops.choices(g.store, s, kind, s["palette"] if kind == "theme" else "full", saved_theme(kind), dark_too(s) if kind == "site_theme" else None)

    def theme_choices(kind: str) -> dict:
        """What the color picker for one kind of page or screen needs."""
        s = g.store.settings()
        palette, *_ = saved = theme_settings(kind, s)
        chosen, shade = palettes.settle(*saved)
        now = palettes.pick_theme(*saved)
        ready = palettes.themes(palette, shade if shade in palettes.SHADES else "light")
        shows = [[], [], [], []]  # what each of the four calendar colors is for
        for name, (slot, color) in zip((calendars() | {"own": say("Your events")}).values(), color_places()):
            if name and not color:
                shows[slot % 4].append(name)
        # Colors picked before come back, and otherwise it starts from the theme in use.
        start = palettes.own_theme(palette, s[COLORS_FOR[kind]]) if s[COLORS_FOR[kind]] and palettes.can_mix(palette) else now
        return {
            "kind": kind, "chosen": chosen, "ready": ready, "shade_kind": SHADE_FOR[kind], "shade": shade,
            "shades": palettes.SHADES | MORE_SHADES.get(kind, {}),
            "dark": palettes.themes(palette, "dark") if shade not in palettes.SHADES else None,  # to show beside the light ones
            "changed": chosen == "own" and shade in palettes.SHADES and start.shade != shade, "css": css_colors, "can_mix": palettes.can_mix(palette),
            "own": palettes.colors_of(start), "own_css": css_colors(start),
            "labels": {"paper": say("Background"), "highlight": say("Today")} | {
                f"c{i}": ", ".join(names) or say(f"Spare color {i + 1}") for i, names in enumerate(shows)},
            "only": {n: palettes.to_hex(c) for n, c in palettes.SIX_NAMES.items()} if palette == "color6" else None,
        }

    def png(image) -> Response:
        buffer = io.BytesIO()
        image.save(buffer, "PNG", optimize=True)
        response = Response(buffer.getvalue(), mimetype="image/png")
        response.set_etag(hashlib.sha256(buffer.getvalue()).hexdigest()[:32])
        response.headers["Cache-Control"] = "private, no-cache"
        return response.make_conditional(request)

    def signed_in() -> dict | None:
        account = accounts.get(session.get("user"))
        return account if account and hmac.compare_digest(session.get("ok", ""), stamp(account)) else None

    @app.before_request
    def check_request():
        # Until it's known who this is: what they picked at the bottom of a page, or what their browser asks for.
        asked_for = request.args.get("lang", "")
        if asked_for in LANGUAGES and request.endpoint != "shared_countdown":  # which promises guests no cookies
            g.language_cookie = asked_for
        speak(asked_for if asked_for in LANGUAGES else request.cookies.get("language") or best(request.headers.get("Accept-Language", "")))
        # A form on some other website can't act as someone who's signed in here.
        if request.method == "POST" and request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            abort(403)
        if request.endpoint in OPEN:
            return None
        account = signed_in()
        if not account:
            if request.endpoint in ABOUT:
                return None
            if session:  # or a visitor who never had a cookie gets one that clears it
                session.clear()
            return welcome_page() if request.endpoint == "index" else redirect(url_for("login"))
        use(account)
        return None

    def owner_only():
        if not g.user["owner"]:
            abort(404)

    @app.after_request
    def headers(response):
        response.headers["Referrer-Policy"] = "same-origin"
        # The Calendar page's full screen button shows the display page inside it. No other site can.
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if request.endpoint == "live_page" else "DENY"
        if "screen_cookie" in g:
            keep_key(response, g.screen_cookie)
        if "language_cookie" in g:
            response.set_cookie("language", g.language_cookie, max_age=365 * 86400, secure=https, httponly=True, samesite="Lax")
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Text gets a lot smaller, which slow connections notice. Not on the search page: it repeats what's in its address next to private things,
        # and then the size of the answer says something about those.
        if response.mimetype in SHRINKS and response.status_code == 200 and not response.direct_passthrough and request.endpoint != "search_page":
            response.vary.add("Accept-Encoding")
            if request.accept_encodings["gzip"] and not response.headers.get("Content-Encoding"):
                response.set_data(gzip.compress(response.get_data(), 5))
                response.headers["Content-Encoding"] = "gzip"
        if request.endpoint != "font":
            response.headers.setdefault("Cache-Control", "private, no-store")
        if https:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    def visitor() -> str:
        """Who to count wrong passwords against. One IPv6 customer has a whole /64."""
        ip = ipaddress.ip_address(request.remote_addr)
        return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)

    def too_many(now: float) -> bool:
        """Counted per address, so a stranger guessing can't lock anyone else out."""
        for address in list(failures):
            failures[address] = [t for t in failures[address] if t > now - 900]
            if not failures[address]:
                del failures[address]
        return len(failures.get(visitor(), ())) >= 10

    def allow(times: dict, key, most: int, seconds: int) -> bool:
        """Whether this is within `most` times in that many seconds. Counts it if so."""
        with guard:
            now = clock.time()
            for k in list(times):
                times[k] = [t for t in times[k] if t > now - seconds]
                if not times[k]:
                    del times[k]
            if len(times.get(key, ())) >= most:
                return False
            times.setdefault(key, []).append(now)
            return True

    def guess(check):
        """What `check()` finds, unless this visitor has guessed wrong too often. A guess that finds nothing is counted."""
        with guard:
            if too_many(clock.time()):
                abort(429)
            # Counted first, so many guesses at once can't slip past the limit.
            failures.setdefault(visitor(), []).append(now := clock.time())
        found = check()
        if found:
            with guard:
                if now in failures.get(visitor(), ()):
                    failures[visitor()].remove(now)
        return found

    def confirm(name: str, given: str) -> dict | None:
        """The account, if the password is right."""
        return guess(lambda: accounts.sign_in(name, given[:200]))

    def check_code(account: dict, given: str) -> str:
        """For two-step sign-in. Raises ValueError if the code is wrong, and returns what to tell the person if it's right.
        Codes from an app are short, so wrong ones are counted per account too, for someone who knows the password and
        guesses from many addresses. Backup codes are too long to guess, so those keep working and nobody is locked out."""
        given, key = given[:50], account["id"]
        if twostep.from_app(given) and not allow(wrong_codes, key, MAX_WRONG_CODES, 86400):
            raise ValueError("Too many wrong codes for this account today. Use a backup code, or try again tomorrow.")
        if not guess(lambda: accounts.two_step.use(key, given)):
            raise ValueError("That code isn't right. Each one works once, so wait for the app to show a new one.")
        if twostep.from_app(given):
            return ""
        left = accounts.two_step.codes_left(key)
        return say(f"That backup code is used up. You have {left} left.") + (" " + say("Make new ones on the Account page.") if left < 4 else "")

    def check_password() -> None:
        """For changes that take more than an open browser. Raises ValueError if the current password is wrong."""
        if not confirm(g.user["name"], request.form.get("current", "")):
            raise ValueError("That isn't your current password.")

    @app.errorhandler(404)
    def missing(error):
        """A page people can read, for a browser that opens one. Screens and scripts get the short answer."""
        if request.method != "GET" or "text/html" not in request.headers.get("Accept", "") or request.path.startswith("/party/"):
            return error
        if "user" not in g and (account := signed_in()):
            use(account)
        return render_template("missing.html", page="missing" if "user" in g else ""), 404

    @app.errorhandler(429)
    def slow_down(_):
        flash("Too many tries. Wait 15 minutes and try again.")
        return render_template("login.html", ask_name=True), 429

    @app.route("/login", methods=["GET", "POST"])
    def login():
        everyone = accounts.all()
        alone = len(everyone) == 1  # then the password says enough
        if request.method == "POST":
            name = everyone[0]["name"] if alone else request.form.get("name", "")
            account = confirm(name, request.form.get("password", ""))
            if account and accounts.two_step.on(account["id"]):
                session.clear()
                session.permanent = True  # so it's still there after a look at the authenticator app
                session.update(half=account["id"], half_ok=stamp(account), half_at=clock.time())
                return redirect(url_for("login_code"))
            if account:
                start_session(account)
                return redirect(url_for("index"))
            flash("That password isn't right." if alone else "That user name and password don't match.")
        return render_template("login.html", ask_name=not alone)

    @app.route("/login/code", methods=["GET", "POST"])
    def login_code():
        """The second step, for someone who just gave the right password."""
        account = accounts.get(session.get("half"))
        if (not account or not hmac.compare_digest(session.get("half_ok", ""), stamp(account))
                or session.get("half_at", 0) < clock.time() - CODE_MINUTES * 60):
            return redirect(url_for("login"))
        if request.method == "POST":
            with telling():
                news = check_code(account, request.form.get("code", ""))
                start_session(account)
                if news:
                    flash(news)
                return redirect(url_for("index"))
        return render_template("login_code.html", owner=account["owner"])

    def send_reset(address: str) -> None:
        """Runs after the page is sent. Only a confirmed address gets anything."""
        people = [a for a in accounts.with_email(address) if allow(mailed, a["id"], 5, 86400)]
        if not people:
            return
        with speaking(accounts.store(people[0]).settings()["language"]):
            links = "\n\n".join(say("For {name}:", name=a["name"]) + f"\n{mailer.site}/join/{accounts.make_link(a['id'], emailed=True)}" for a in people)
            mailer.deliver(address, say("Set a new password for Carpe Inkem"), (
                say(f"Someone, hopefully you, asked to set a new password on {mailer.host}. Open this to choose one:") + f"\n\n{links}\n\n"
                + say(f"It works once, within {EMAILED_HOURS} hour. If you didn't ask for it, you can ignore this email. Your password stays the same.") + "\n"))

    @app.route("/forgot", methods=["GET", "POST"])
    def forgot():
        if not mailer:
            abort(404)
        if request.method == "POST":
            if not allow(asked, visitor(), 5, 900):
                abort(429)
            # The page is the same whether or not anyone has this address, and so is the time it takes.
            mailer.later(send_reset, request.form.get("email", "").strip()[:200])
        return render_template("forgot.html", sent=request.method == "POST", hours=EMAILED_HOURS)

    def send_code(account: dict, address: str) -> None:
        """Email a code that proves the address is theirs. Raises ValueError if it can't."""
        address = mail.clean(address)
        if not allow(mailed, account["id"], 5, 86400):
            raise ValueError("That's a lot of emails for one day. Try again tomorrow.")
        code = accounts.start_email(account["id"], address)
        if mailer.deliver(address, say("Your code for Carpe Inkem"), "\n\n".join((
                say(f"Your code is {code}"),
                say(f"Type it in on the Account page of {mailer.host} within {EMAILED_HOURS} hour, so {account['name']} can reset a forgotten password with this address."),
                say("If you didn't ask for it, you can ignore this email."))) + "\n"):
            accounts.cancel_email(account["id"])
            raise ValueError("The email couldn't be sent. Check the address, or try again later.")
        flash(f"A code is on its way to {address}. Type it in below.")

    @app.route("/join/<token>", methods=["GET", "POST"])
    def join(token):
        found = accounts.look_up(token)
        # A link to a new password only stands in for the password, so two-step sign-in still asks for a code.
        person = accounts.get(found["account"]) if found and found["account"] else None
        needs_code = bool(person and accounts.two_step.on(person["id"]))
        if found and request.method == "POST":
            try:
                if request.form.get("password") != request.form.get("again"):
                    raise ValueError("The two passwords don't match.")
                accounts.check(None, request.form.get("password", ""))
                address = request.form.get("email", "").strip() if mailer and not found["account"] else ""
                if address:
                    mail.clean(address)
                # Last, so a mistake in the rest doesn't use one up.
                news = check_code(person, request.form.get("code", "")) if needs_code else ""
                account = accounts.use_link(token, request.form.get("name", ""), request.form.get("password", ""))
                start_session(account)
                if not found["account"]:
                    accounts.store(account).save_settings(language=current())
                if news:
                    flash(news)
                if address:
                    with telling():
                        send_code(account, address)
                    return redirect(url_for("account_page"))
                return redirect(url_for("index"))
            except ValueError as error:
                flash(str(error))
                found = accounts.look_up(token)
        return render_template("join.html", found=found, person=person, needs_code=needs_code, shortest=MIN_PASSWORD), 200 if found else 404

    @app.post("/logout")
    def logout():
        if phone := this_phone():
            accounts.remove_phone(g.user["id"], phone["id"])
        session.clear()
        return redirect(url_for("login"))

    @app.get("/font/<name>")
    def font(name):
        if name not in lettering.SERVED:
            abort(404)
        return send_from_directory(lettering.FILES, name, max_age=86400 * 30)

    # What lets a phone keep the site on its Home Screen and get alerts. Nothing here is private.

    @app.get("/<any('sw.js', 'icon-192.png', 'icon-512.png', 'icon-round-192.png', 'icon-round-512.png', 'badge.png'):name>")
    def app_file(name):
        return send_from_directory(Path(__file__).parent / "web", name, max_age=0 if name == "sw.js" else 86400)

    @app.get("/manifest.webmanifest")
    def manifest():
        response = app.json.response({
            "name": "Carpe Inkem", "short_name": "Carpe Inkem", "id": "/", "start_url": "/", "scope": "/", "display": "standalone",
            "background_color": "#ffffff", "theme_color": "#ffffff",
            # Phones cut the square ones to their own shape. Computers show the round ones as they are.
            "icons": [{"src": f"/icon-{'round-' if p == 'any' else ''}{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": p}
                      for n in (192, 512) for p in ("any", "maskable")],
            "shortcuts": [{"name": say("Groceries"), "url": url_for("groceries_page")}],
        })
        response.mimetype = "application/manifest+json"
        return response

    @app.get("/app")
    def app_page():
        return render_template("app.html", page="app" if "user" in g else "", qr=Markup(twostep.picture(url_for("app_page", _external=True))))

    welcome_page = welcome.register(app, accounts, css_colors)

    # Terms, privacy and credits. What the privacy page says has to stay true to the code.

    @app.get("/terms")
    def terms():
        return about_page("terms.html")

    @app.get("/privacy")
    def privacy():
        return about_page("privacy.html")

    @app.get("/credits")
    def credits():
        return about_page("credits.html")

    def about_page(name: str):
        user = g.get("user")
        return render_template(name, page="about" if user else "", about=accounts.about(), owner=bool(user and user["owner"]),
                               backups=backup.status())

    # The screen

    def use_key(eink: bool = False) -> None:
        """Lets in a screen, by the key that its kind has: in a cookie, a header, or an e-ink screen's address.
        Full screen on the Calendar page asks for whoever is signed in, so it ends when they sign out and isn't one of their screens."""
        if not eink and "X-Screen-Mine" in request.headers:
            return use(signed_in() or abort(403))
        given = request.headers.get("X-Screen-Key") or (request.args.get("key", "") if eink else "")
        if given:
            screen = accounts.screens.find(given, screens.EINK if eink else screens.PI)
        else:
            screen = None if eink else accounts.screens.find(request.cookies.get("screen", ""), screens.PAIRED)
        use((accounts.get(screen["account"]) if screen else accounts.by_shared_key(given)) or abort(403))
        if screen and accounts.screens.saw(screen) and screen["kind"] == screens.PAIRED:
            g.screen_cookie = request.cookies["screen"]  # browsers drop one that isn't renewed

    def keep_key(response, key: str):
        """In a cookie, which pages can't read and which isn't in any address."""
        response.set_cookie("screen", key, max_age=400 * 86400, secure=https, httponly=True, samesite="Strict")
        return response

    def device() -> str:
        """What to call the device that a request comes from."""
        agent = request.headers.get("User-Agent", "")
        return next((name for word, name in DEVICES.items() if word in agent), say("Browser"))

    @app.get("/screen.png")
    def screen():
        """What the display downloads. It sends back the last ETag and gets an
        empty 304 answer when the picture is the same, so it can skip the redraw."""
        use_key(eink=True)
        image = picture(None, None, True)
        turn = request.args.get("turn", "0")
        if turn not in ("0", "90", "180", "270"):
            abort(400)
        if turn != "0":  # for a display hung on its side
            image = image.rotate(-int(turn), expand=True)
        return png(image)

    @app.get("/display")
    def live_page():
        """The page a tablet, monitor or TV keeps open. It holds nothing private until the screen is paired."""
        screen = accounts.screens.find(request.cookies.get("screen", ""), screens.PAIRED)
        if whose := accounts.get(screen["account"]) if screen else signed_in():
            speak(accounts.store(whose).settings()["language"])
        return render_template("display.html")

    @app.post("/display/pair")
    def live_pair():
        """A code for a screen to show. Its key works once someone types that in on their Screen page."""
        if not allow(pairing, visitor(), 30, 900):
            return Response(status=429)
        try:
            key, code = accounts.screens.start_pairing(device())
        except ValueError:
            return Response(status=503)
        # The QR code only opens the page. With the code in it, a link could trick someone into letting in a stranger's screen.
        where = url_for("screen_page", _external=True)
        return keep_key(jsonify(code=code, seconds=screens.PAIR_MINUTES * 60, where=where.split("//")[1],
                                qr=twostep.picture(where + "#screens")), key)

    @app.get("/display.png")
    def live_picture():
        use_key()
        try:
            w, h, ratio = int(request.args["w"]), int(request.args["h"]), float(request.args.get("ratio", 1))
        except ValueError:
            abort(400)
        if not (0 < w <= 10000 and 0 < h <= 10000 and 0.1 <= ratio <= 8
                and round(w * ratio) in LIVE_SIDE and round(h * ratio) in LIVE_SIDE):
            abort(400)
        s = g.store.settings()
        # The view that was picked on the display itself. It lasts until one is picked on the site, even the same one again.
        views = [n for n in templates.available(own_templates()) if n != "family" or g.shared or s["live_template"] == n]
        since, view = str(s["live_picked"]), request.args.get("view", "")
        if view not in views or request.args.get("since") != since:
            view = s["live_template"]
        drawing = scene(view, (w, h, ratio))
        look = drawing[0]["screen"]
        # Named after what goes into it, so the usual "nothing changed" answer skips the drawing.
        path = templates.available(own_templates()).get(drawing[0]["template"])
        made_from = (started, path and path.stat().st_mtime_ns, drawing)
        response = Response(mimetype="image/png")
        response.set_etag(hashlib.sha256(repr(made_from).encode()).hexdigest()[:32])
        response.headers["Cache-Control"] = "private, no-cache"
        left = night_left(datetime.now(zone()), *(time.fromisoformat(s[k]) for k in ("live_night_from", "live_night_until")))
        brightness = NIGHT_MODES[night_mode(s)][1] if left else 100
        response.headers["X-Paper"] = palettes.to_hex(palettes.pick_theme("full", look["theme"], look["own_colors"], look["shade"]).paper)
        response.headers["X-Font"] = lettering.get(s["font"]).file("semibold")
        response.headers["X-Brightness"] = str(brightness)
        response.headers["X-Night-Left"] = str(left)  # so a display that loses the site still wakes up
        response.headers["X-Dim"] = "1" if brightness < 100 else "0"  # all that older Raspberry Pi programs know
        response.headers["X-Views"] = ",".join(map(quote, views))
        response.headers["X-View"], response.headers["X-View-Since"] = quote(view), since
        response.headers["X-Won"] = ",".join(sorted(widget_pages.wins(g.store, g.together, datetime.now(zone()))))
        if response.get_etag()[0] not in request.if_none_match:
            buffer = io.BytesIO()
            image, layout = draw(*drawing)
            image.save(buffer, "PNG", compress_level=3)
            response.headers["X-Taps"] = ";".join(",".join(map(str, tap)) for tap in layout.taps)
            response.set_data(buffer.getvalue())
        return response.make_conditional(request)

    @app.get("/preview/<name>.png")
    def preview(name):
        if name not in templates.available(own_templates()):
            abort(404)
        live = g.store.settings()["display"] == "live"
        return png(picture(name, (1920, 1080, 2 / 3) if live else None))

    # The calendar

    def decoration(first: date, last: date) -> dict:
        """What web/_decor.html needs to show the stickers and tape on these days."""
        return {"decorated": g.store.decor.between(first, last), "stickers": decor.STICKERS, "decor_version": started}

    @app.get("/decor/<name>.png")
    def decor_file(name):
        """A sticker or a pattern of tape. They're the same for everyone, and the address changes when they might."""
        if name not in decor.STICKERS and name not in decor.TAPES:
            abort(404)
        response = Response(decor.file(name), mimetype="image/png")
        response.headers["Cache-Control"] = "private, max-age=2592000"
        return response

    def shower_parts(names) -> list[dict]:
        return showers.for_page(names, lambda picture: url_for("shower_file", picture=picture, v=started))

    def cheer() -> dict:
        """What _confetti.html shows when something is finished: what falls, what's in a small burst, and how much of it.

        What falls is the day's own on a special day, unless holidays are kept plain. Nothing in a list stands for confetti."""
        s, dress = g.store.settings(), g.store.dress(today())
        mine = shower_parts([s["shower"]])
        return {"showers": shower_parts(dress.showers) if dress and dress.showers else mine, "small": mine, "share": showers.AMOUNTS[s["shower_amount"]]}

    @app.get("/shower/<picture>.png")
    def shower_file(picture):
        """A balloon or a snowflake, say. Displays need them too, and they're the same for everyone."""
        if picture not in showers.PICTURES:
            abort(404)
        response = Response(showers.file(picture), mimetype="image/png")
        response.headers["Cache-Control"] = "public, max-age=2592000"
        return response

    @app.post("/decorate")
    def decorate_day():
        """Everything on one day, in place of what was there."""
        try:
            day = date.fromisoformat(request.form.get("day", ""))
            what = decor.read(request.form.get("stickers", ""), request.form.get("tape", ""))
        except ValueError:
            abort(400)
        # A month's grid reaches into the years around it.
        if not YEARS[0] - 1 <= day.year <= YEARS[-1] + 1:
            abort(400)
        g.store.decor.save(day, what)
        return "", 204

    def garland(day: date) -> dict | None:
        """What dresses up the Calendar page, in colors that show up on this person's."""
        dress = g.store.dress(day)
        if not dress:
            return None
        tile = lambda theme: looks.tile(dress.motifs, palettes.PALETTES["full"], theme.paper, theme.ink)
        dark = dark_too(g.store.settings())
        return {"greeting": dress.greeting, "wide": len(dress.motifs) * looks.SPACE, "high": looks.HIGH,
                "tile": tile(saved_theme("site_theme")), "tile_dark": dark and tile(dark)}

    def asked_month(now: date, s: dict) -> tuple[date, list[date], date, date]:
        """The first of the month in the address, or of this one, the days in its grid, and a day in the months on each side."""
        try:
            shown = date.fromisoformat(request.args.get("month", "") + "-01")
            if shown.year not in YEARS:
                raise ValueError
        except ValueError:
            shown = now.replace(day=1)
        start, weeks = month_grid(shown, WEEKDAYS.index(s["week_starts"]))
        return shown, [start + timedelta(i) for i in range(weeks * 7)], shown - timedelta(1), shown + timedelta(31)

    def worth_a_look(shown: date, found: list) -> bool:
        """Whether a month has anything in it yet to look back on."""
        if shown > today():
            return False
        past = looked_back(shown.year, shown.month, found)
        return bool(past["r"]["seized"] or past["moods"]["total"])

    @app.get("/")
    def index(typed: str = ""):
        """`typed` is what someone wrote in the quick add box, when it needs another look."""
        s, now = g.store.settings(), today()
        shown, days, earlier, later = asked_month(now, s)
        found = all_events(days[0], days[-1] + timedelta(1))
        travel = accounts.trips(g.user["id"], g.store, g.shared)

        def for_editor(e, row):
            """The row with this person's travel time. Events that can't be changed here get one too, if they can have a travel time."""
            if not e.trip or not row and e.all_day:
                return row
            extra = {"trip": e.trip, "travel": travel.get(((row or {}).get("cal", 0), e.trip), 0)}
            return row | extra if row else google.as_form(e) | extra | {"fixed": True}

        rows = {id(e): for_editor(e, row) for e, row in found}
        by_day = {d: sort_events(e for e, _ in found if e.on(d) and not e.quiet) for d in days}
        # An event that was just typed is shown once, so it can be changed or undone.
        new = session.pop("added", None)
        added = next((r for r in g.store.own_rows() if r["id"] == new), None) if new else None
        return render_template(
            "calendar.html", days=days, by_day=by_day, rows=rows, key=id, shown=shown, month_names=calendar.month_name[1:], today=now,
            earlier=earlier, later=later, time=show_time(),
            up_for=UP_FOR, longest_note=LONGEST_NOTE,
            phones=len(accounts.phones(g.user["id"])), clock=int(s["clock"]),
            journal_row=journal_row(shown, days), needs_timezone=not s["timezone"], zone=zone().key, invited=bool(accounts.shared.of(g.user["id"], joined=False)), links=g.store.links(), repeats=REPEATS, week_start=week_start(), page="calendar",
            calendars=list(calendars().values()), typed=typed, behind=backdrops.for_page(g.store, s, saved_theme("site_theme"), dark_too(s)),
            invites=accounts.parties.summaries(g.store, g.shared),
            google_stopped=bool(client) and g.store.google.stopped(), close=gifts.waiting(g.store, now),
            titled=naming.of(s),
            families={c["id"]: accounts.family.people(c) for c in g.shared}, around=on_calendar(), has_screen=has_screen(), setup=setup_left(), dress=garland(now), cheers=s["confetti"], won=session.pop("won", ""), burst=session.pop("burst", ""), review=worth_a_look(shown, found), focus=g.store.resets.focus(shown), reset_due=g.store.resets.due(g.together, now), checkin_due=g.store.checkins.due(s["checkin"], now, week_start()), added=added, added_when=added and quick.describe(added, now, show_time()),
            has_someday=bool(g.store.someday.all()), beyond=not date.today() - BACK <= days[0] <= days[-1] <= date.today() + AHEAD,
            # By itself, the tour waits for a plain visit, and for the page to have sent the time zone and loaded again.
            **decoration(days[0], days[-1]), tapes=decor.TAPES, hues=shown_colors(palettes.HUES), most_stickers=decor.MOST,
            tour="tour" in request.args or s["tour"] and s["timezone"] and not request.args and not typed, tour_new=s["tour"],
        )

    def journal_row(shown: date, days: list[date]) -> dict | None:
        """What the Calendar page needs to write in the journal there, or None for someone who hid that."""
        now, s = today(), g.store.settings()
        if not s["today_row"] or "journal_page" in pages.waiting():
            return None
        return {"lines": {str(x["day"]): {"line": x["line"], "ask": x["ask"]} for x in g.store.journal.between(days[0], days[-1])},
                "here": (shown.year, shown.month) == (now.year, now.month), "longest": journal.LONGEST, "photo": g.store.photos.on(now), "longest_caption": photos.LONGEST, "longest_win": small_wins.LONGEST,
                "names": moods.words(s), "called": moods.called, "colors": mood_colors(), "mood": g.store.moods.between(now, now).get(now),
                "wins": len(g.store.small_wins.between(now, now + timedelta(1)))}

    @app.post("/journal/row")
    def show_journal_row():
        on = request.form.get("on") == "1"
        g.store.save_settings(today_row=on)
        flash("Your calendar has the row for today again." if on else "The row for today is hidden. You can bring it back at the bottom of your Journal page.")
        return redirect(url_for("journal_page" if on else "index"))

    @app.post("/tour/seen")
    def tour_seen():
        g.store.save_settings(tour=False)
        return "", 204

    def pick_paper(more: dict[str, tuple[dict, str]]) -> tuple[dict, dict, palettes.Theme]:
        """What someone picked for printing, the themes to pick from, and the theme for the page.
        `more` has other things to pick, each with its choices and the usual one. All of it is remembered in the session."""
        s = g.store.settings()
        themes = {k: t.name for k, t in palettes.themes("full").items()} | ({"own": say("Your own")} if s["site_theme"] == "own" else {})
        _, name, own, shade = theme_settings("site_theme", s)
        # Letter is the paper of North America, and nearly everyone else has A4.
        usual = {"paper": "letter" if zone().key.startswith(("America/", "US/", "Canada/", "Pacific/Honolulu")) else "a4",
                 "colors": palettes.settle("full", name, own, shade)[0]} | {k: v for k, (_, v) in more.items()}
        allowed = {"paper": PAPERS, "colors": themes} | {k: v for k, (v, _) in more.items()}
        asked = {k: v for k in usual if (v := request.args.get(k)) in allowed[k]}
        kept = session.get("print", {})
        picked = usual | {k: v for k, v in kept.items() if v in allowed.get(k, ())} | asked
        # Only what differs from the usual, so a new theme on the Look page still changes this one.
        keep = {k: v for k, v in kept.items() if k not in usual} | {k: v for k, v in picked.items() if v != usual[k]}
        if keep != kept:
            session["print"] = keep
        # The light version, on white: a colored page would take a lot of ink.
        return picked, themes, replace(palettes.pick_theme("full", picked["colors"], own, "light"), paper=palettes.WHITE)

    @app.get("/print")
    def print_page():
        """One month on one sheet of paper. What someone picks is in the address, and the paper is remembered for next time."""
        shown, days, earlier, later = asked_month(today(), g.store.settings())
        picked, themes, theme = pick_paper({"shape": (SHAPES, "wide")})

        start, end = days[0], days[-1] + timedelta(1)
        holiday = set(g.store.holiday_events(start, end))
        names = calendars()
        groups = {"holidays" if key == "holidays" else str(i): (say("Holidays") if key == "holidays" else name, i)
                  for i, (key, name) in enumerate(names.items()) if name}
        on = groups.keys() & request.args.getlist("show") if "some" in request.args else set(groups)
        events = [e for e, _ in all_events(start, end)
                  if not e.quiet and ("holidays" if e in holiday else str(e.calendar)) in on]
        decor_on = "some" not in request.args or "decor" in request.args.getlist("show")
        titled = naming.of(g.store.settings())
        name_on = "some" not in request.args or "name" in request.args.getlist("show")
        _, long, short = PAPERS[picked["paper"]]
        return render_template(
            "print.html", **decoration(days[0], days[-1]) | ({} if decor_on else {"decorated": {}}), has_decor=g.store.decor.any(), decor_on=decor_on, titled=titled, name_on=name_on, hues=hue_colors(theme), page="print", shown=shown, days=days, by_day={d: sort_events(e for e in events if e.on(d)) for d in days},
            earlier=earlier, later=later, time=show_time(), groups=groups, on=on, picked=picked, themes=themes, shapes=SHAPES,
            papers={k: p[0] for k, p in PAPERS.items()}, size=(long, short) if picked["shape"] == "wide" else (short, long),
            sheet_colors=all_colors(theme), calendars=len(names), strong=palettes.to_hex(theme.strong), rest={k: request.args.getlist(k) for k in ("paper", "shape", "colors", "some", "show")},
        )

    def week_start() -> int:
        return WEEKDAYS.index(g.store.settings()["week_starts"])

    def read_event_form(f) -> dict:
        title = f.get("title", "").strip()[:200]
        if not title:
            raise ValueError("Give the event a title.")
        try:
            first = date.fromisoformat(f.get("first_day", ""))
            last = date.fromisoformat(f.get("last_day") or f["first_day"])
            start = end = None
            if not f.get("all_day"):
                start = time.fromisoformat(f.get("start_time", "")).replace(tzinfo=None)
                end = time.fromisoformat(f.get("end_time") or f["start_time"]).replace(tzinfo=None)
            until = date.fromisoformat(f["until"]) if f.get("until") else None
        except ValueError:
            raise ValueError("Check the dates and times.") from None
        if any(d.year not in YEARS for d in (first, last, until or first)):
            raise ValueError(f"Use a year from {YEARS[0]} to {YEARS[-1]}.")
        repeat, length = f.get("repeat", "none"), last - first
        step, pattern, first = repeats.read(repeat, f.get("step", ""), f.get("pattern", ""), first, week_start())
        last = first + length
        if (last, end or time()) < (first, start or time()):
            raise ValueError("The event ends before it starts.")
        if length.days > repeats.gap(repeat, step, pattern):
            raise ValueError("The event is longer than the time between its repeats." if repeat != "none" else "An event can last up to a year.")
        if until and until < first:
            raise ValueError("The event stops repeating before it starts.")
        return {
            "title": title, "location": f.get("location", "").strip()[:200],
            "first_day": first.isoformat(), "last_day": last.isoformat(),
            "start_time": start and start.strftime("%H:%M"), "end_time": end and end.strftime("%H:%M"),
            "repeat": repeat, "until": until and until.isoformat() if repeat != "none" else None,
            "step": step, "pattern": pattern,
        }

    def read_typed() -> tuple[dict, dict | None, str]:
        """The quick add box as form fields, as an event if it's ready to save, and what's unclear if it isn't."""
        fields, problem = quick.read(request.form.get("text", ""), datetime.now(zone()).replace(tzinfo=None))
        try:
            return fields, None if problem else read_event_form(fields), say(problem)
        except ValueError as error:
            return fields, None, say(str(error))

    @app.post("/quick/read")
    def quick_read():
        """What the box understood so far. It's a POST so the words stay out of server logs."""
        fields, event, problem = read_typed()
        return {"fields": fields, "problem": problem, "title": fields["title"],
                "when": quick.describe(event, today(), show_time()) if event else ""}

    @app.route("/quick", methods=["GET", "POST"])
    def quick_add():
        if request.method == "GET":  # someone came back to the address
            return redirect(url_for("index"))
        _, event, _ = read_typed()
        if not event:  # the box keeps the words, and says what's missing
            return index(request.form.get("text", "")[:quick.LONGEST])
        try:
            session["added"] = g.store.save_event(event)
        except ValueError as error:
            flash(str(error))
            return index(request.form.get("text", "")[:quick.LONGEST])
        return redirect(url_for("index", month=event["first_day"][:7]))

    @app.post("/events")
    @app.post("/events/<int:event_id>")
    def save_event(event_id=None):
        try:
            values = read_event_form(request.form)
            put_event(values, event_id)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("index"))
        if request.form.get("back") == "family":
            return redirect(url_for("family_page", cal=request.form.get("calendar"), day=values["first_day"]))
        return redirect(url_for("index", month=values["first_day"][:7]))

    @app.post("/travel")
    def save_travel():
        """A travel time for an event on a calendar that's kept somewhere else."""
        with telling():
            put_trip(request.form.get("trip", ""), trips.read(request.form))
        return redirect(url_for("index", month=request.form.get("month")))

    def put_trip(trip: str, minutes: int | None) -> None:
        if minutes is None:
            return
        known = [f"l{c['id']}:" for c in g.store.links()] + [f"g{c['id']}:" for c in g.google]
        if len(trip) > 1100 or not trip.startswith(tuple(known)):
            raise ValueError("That calendar isn't there anymore, so nothing was changed.")
        g.store.save_trip(trip, g.user["id"], minutes)

    @app.post("/events/<int:event_id>/delete")
    def delete_event(event_id):
        store_for(request.args.get("cal")).delete_event(event_id)
        return redirect(url_for("index"))

    # Invites to an event. Everyone who can change the event can see and change its invite.

    def invited_event(event_id: int) -> tuple:
        """The event in the address, as (its store, its row, its time zone, the number of its shared calendar or 0)."""
        cal = request.args.get("cal", "")
        store = store_for(cal)
        return store, store.own_row(event_id), ZoneInfo(in_shared(int(cal))["timezone"]) if cal else zone(), int(cal or 0)

    def when_words(event: dict, there: ZoneInfo, hours: int) -> str:
        when = quick.describe(event | {"location": ""}, datetime.now(there).date(), lambda t: templates.clock_words(t, hours))
        return when + (" " + say(f"({there.key.split('/')[-1].replace('_', ' ')} time)") if event["start_time"] else "")

    @app.route("/events/<int:event_id>/invite", methods=["GET", "POST"])
    def party_page(event_id):
        with telling():
            store, event, there, cal = invited_event(event_id)
            here = url_for("party_page", event_id=event_id, cal=cal or None)
            party, typed = accounts.parties.of_event(store, event_id, there, bool(cal)), None
            if not party:
                parties.check_event(event, there)
            if request.method == "POST":
                typed = request.form
                with telling():  # what was typed stays on the page
                    accounts.parties.save(store, event_id, cal, g.user["id"], typed.get("host", ""), typed.get("note", ""),
                                          int(g.store.settings()["clock"]))
                    if party:
                        flash("Saved. The invite shows it now.")
                    return redirect(here)
            replies = accounts.parties.replies(party) if party else []
            return render_template(
                "party.html", page="calendar", event=event, party=party, when=when_words(event, there, int(g.store.settings()["clock"])),
                form=typed or party or {"host": g.user["name"], "note": ""}, cal=cal or None, month=event["first_day"][:7], replies=replies, answers=parties.ANSWERS,
                count={a: sum(r["people"] for r in replies if r["answer"] == a) for a in parties.ANSWERS}, kept=parties.KEPT_DAYS,
                link=party and url_for("invitation", token=party["token"], _external=True))
        return redirect(url_for("index"))

    @app.post("/events/<int:event_id>/invite/off")
    def party_off(event_id):
        with telling():
            store, event, *_ = invited_event(event_id)
            accounts.parties.end(store, event_id)
            flash(f"The invite to {event['title']} is off, and its replies are deleted. The event is still on your calendar.")
            return redirect(url_for("index", month=event["first_day"][:7]))
        return redirect(url_for("index"))

    @app.post("/events/<int:event_id>/invite/<int:reply_id>/remove")
    def remove_reply(event_id, reply_id):
        accounts.parties.remove_reply(store_for(request.args.get("cal")), event_id, reply_id)
        return redirect(url_for("party_page", event_id=event_id, cal=request.args.get("cal")))

    @app.route("/party/<token>", methods=["GET", "POST"])
    def invitation(token):
        """What a guest sees. They have no account, so nothing here may use g.user, and messages go straight on the page
        because flash() would give them a cookie."""
        party = accounts.parties.find(token)
        if not party:
            return render_template("invitation.html", party=None), 404
        guest, problem, status = request.cookies.get("guest", "")[:100], "", 200
        path = url_for("invitation", token=token)
        if request.method == "POST" and not party["over"]:
            try:
                if not allow(replying, visitor(), 30, 900):
                    status = 429
                    raise ValueError("That's a lot of replies from one place. Wait 15 minutes and try again.")
                response = redirect(path)
                if "take_back" in request.form:
                    accounts.parties.take_back(party, guest)
                    response.delete_cookie("guest", path=path, secure=https, httponly=True, samesite="Lax")
                    return response
                guest = accounts.parties.reply(party, guest, parties.read_reply(request.form))
                left = parties.ends(party["event"], party["zone"]).timestamp() - clock.time()
                response.set_cookie("guest", guest, max_age=int(left) + parties.KEPT_DAYS * 86400, path=path, secure=https, httponly=True, samesite="Lax")
                return response
            except ValueError as error:
                problem, status = str(error), status if status != 200 else 400
        mine = accounts.parties.reply_of(party, guest) if guest else None
        return render_template(
            "invitation.html", party=party, event=party["event"], when=when_words(party["event"], party["zone"], party["clock"]),
            mine=mine, form=request.form if problem else mine or {}, problem=problem, answers=parties.ANSWERS,
            most=parties.MAX_PEOPLE, kept=parties.KEPT_DAYS), status

    @app.get("/party/<token>/event.ics")
    def invitation_file(token):
        party = accounts.parties.find(token) or abort(404)
        return Response(parties.calendar_file(party, url_for("invitation", token=token, _external=True)), mimetype="text/calendar",
                        headers={"Content-Disposition": 'attachment; filename="event.ics"'})

    # Google calendars

    @app.post("/google/connect")
    def connect_google():
        if not client:
            abort(404)
        session["google"] = secrets.token_urlsafe(24)  # shows that whoever comes back is who left
        return redirect(client.sign_in(session["google"]))

    @app.get("/google/back")
    def google_back():
        """Where Google sends people after they said yes or no."""
        if not client:
            abort(404)
        expected, there = session.pop("google", None), redirect(url_for("settings_page", _anchor="google"))
        if not expected or not hmac.compare_digest(expected.encode(), request.args.get("state", "").encode()):
            flash("That didn't start here, or took too long. Try connecting again.")
        elif not request.args.get("code"):
            flash("Google isn't connected, and nothing was changed.")
        else:
            with telling():
                name = g.store.google.connect(client, request.args["code"])
                catch_up()
                flash(f"{name} is connected. Your main calendar shows now, and you can pick others.")
        return there

    @app.post("/google/<int:account_id>/calendars")
    def pick_google(account_id):
        if not client:
            abort(404)
        g.store.google.show(account_id, {int(n) for n in request.form.getlist("show") if n.isdecimal()})
        catch_up()
        return redirect(url_for("settings_page", _anchor="google"))

    @app.post("/google/<int:account_id>/disconnect")
    def disconnect_google(account_id):
        if not client:
            abort(404)
        g.store.google.disconnect(client, account_id)
        flash("That Google account is disconnected. Nothing in Google Calendar changed.")
        return redirect(url_for("settings_page", _anchor="google"))

    @app.post("/google/events/<int:calendar_id>/<event_id>")
    @app.post("/google/events/<int:calendar_id>/<event_id>/delete", endpoint="delete_google_event")
    def save_google_event(calendar_id, event_id):
        if not client:
            abort(404)
        f, month = request.form, None
        which = {"every": f.get("every") == "1", "tell": f.get("tell") == "1"}
        with telling():
            if request.endpoint == "delete_google_event":
                g.store.google.delete(client, calendar_id, event_id, **which)
            else:
                values, minutes = read_event_form(f), trips.read(f)
                month = values["first_day"][:7]
                g.store.google.change(client, calendar_id, event_id, values, zone(), f.get("updated", ""), **which)
                if f.get("trip", "").startswith(f"g{calendar_id}:"):
                    put_trip(f["trip"], minutes)
        catch_up()
        return redirect(url_for("index", month=month))

    @app.route("/reminders", methods=["GET", "POST"])
    @app.route("/reminders/<int:event_id>", methods=["GET", "POST"])
    def reminders(event_id=None):
        """Reminders are events with a kind, so they show on the calendar and the screen like any other."""
        saved = [r | {"calendar": ""} for r in g.store.own_rows() if r["reminder"]]
        for c in g.shared:
            saved += [r | {"calendar": str(c["id"]), "on": c} for r in accounts.shared.store(c).own_rows() if r["reminder"]]
        form = next((r | {"times": [r["start_time"]], "travel": store_for(r["calendar"]).travelers(r["id"]).get(g.user["id"])} for r in saved
                     if r["id"] == event_id and r["calendar"] == request.args.get("cal", "")), None)
        if event_id is not None and not form:
            return redirect(url_for("reminders"))
        now = today()
        form = form or {"reminder": "meeting", "first_day": now.isoformat(), "repeat": "none", "times": []}
        if request.method == "POST":
            f = request.form
            form = f.to_dict() | {"times": f.getlist("times")}
            with telling():  # everything typed stays on the page
                kind = f.get("reminder")
                if kind not in REMINDERS:
                    raise ValueError("Pick what kind of reminder it is.")
                values = f.to_dict() | {"last_day": "", "end_time": ""}
                values["title"] = f.get("title", "").strip() or (REMINDERS[kind] if kind != "other" else "")
                times = sorted({t for t in form["times"] if t}) or [None]
                rows = [read_event_form(values | ({"start_time": t, "all_day": ""} if t else {"all_day": "1"})) for t in times]
                alert = f.get("alert", "0")
                if alert not in map(str, ALERTS):
                    raise ValueError("Pick when to be alerted.")
                for row in rows:
                    put_event(row | {"reminder": kind, "alert": int(alert)}, event_id)
                return redirect(url_for("reminders"))
        for r in saved:
            r["today"] = datetime.now(ZoneInfo(r["on"]["timezone"])).date() if "on" in r else now
            r["at"] = r["start_time"] and time.fromisoformat(r["start_time"])
            r["next"] = next(days_of(r, r["today"], date(YEARS[-1] + 1, 1, 1)), None)
        saved.sort(key=lambda r: (r["next"] is None, r["next"] or now, r["start_time"] or "", r["title"]))
        return render_template(
            "reminders.html", page="calendar", form=form, editing=event_id, saved=saved, kinds=REMINDERS,
            repeats=REPEATS, week_start=week_start(), words=repeats.words, today=now, zone=zone().key, time=show_time(),
            alerts=ALERTS, phones=len(accounts.phones(g.user["id"])),
        )

    @app.post("/reminders/<int:event_id>/delete")
    def delete_reminder(event_id):
        store_for(request.args.get("cal")).delete_event(event_id)
        return redirect(url_for("reminders"))

    # Alerts for reminders

    def this_phone() -> dict | None:
        """The device this request comes from, if this person has alerts on there."""
        token = request.cookies.get("phone")
        return next((p for p in accounts.phones(g.user["id"]) if p["token"] == token), None)

    @app.get("/alerts")
    def alerts_page():
        return render_template(
            "alerts.html", page="calendar", s=g.store.settings(), phones=accounts.phones(g.user["id"]), here=this_phone(),
            summary={says: morning.message(accounts, g.user["id"], datetime.now(zone()), says)["body"] for says in ("private", "full")},
            zone=zone().key, key=push.public_key(accounts.push_key()), ago=lambda t: datetime.fromtimestamp(t, zone()),
        )

    @app.post("/alerts")
    def add_phone():
        f, response = request.form, redirect(url_for("alerts_page"))
        moved, token = this_phone(), secrets.token_urlsafe(24)
        if f.get("moved") and not moved:  # a browser's new address, after alerts were turned off
            abort(404)
        # A device that was in use keeps its cookie, so one that moves isn't listed twice.
        token = moved["token"] if moved else token
        try:
            accounts.add_phone(g.user["id"], token, f.get("endpoint", ""), f.get("p256dh", ""), f.get("auth", ""),
                               request.host_url.rstrip("/"), device())
        except ValueError as error:
            flash(str(error))
            return response
        if not g.store.settings()["timezone"] and known_zone(f.get("timezone", "")):
            g.store.save_settings(timezone=f["timezone"])  # otherwise the calendar page asks for it
        if not f.get("moved"):
            flash("Alerts are on for this device. Send a test to see one.")
        response.set_cookie("phone", token, max_age=86400 * 400, httponly=True, secure=https, samesite="Lax")
        return response

    @app.post("/alerts/<int:phone_id>/test")
    def test_alert(phone_id):
        phone = next((p for p in accounts.phones(g.user["id"]) if p["id"] == phone_id), None)
        if phone and testing.acquire(blocking=False):
            try:
                says = g.store.settings()["morning"]
                summary = "morning" in request.form and says != "off"
                result = push.send(accounts.push_key(), phone, morning.message(accounts, g.user["id"], datetime.now(zone()), says) if summary else {
                    "title": say("It works!"), "body": say("Your alerts will show up like this."), "tag": "test"})
            finally:
                testing.release()
            if result == "gone":
                accounts.remove_phone(g.user["id"], phone_id)
            flash({"sent": f"Sent to {phone['name']}. It should show up within a minute.",
                   "gone": f"{phone['name']} has stopped taking alerts, so it's off the list. Turn them on there again.",
                   }.get(result, "That didn't go through. Try again in a few minutes."))
        elif phone:
            flash("Another test is being sent. Try again in a moment.")
        return redirect(url_for("alerts_page"))

    @app.post("/alerts/<int:phone_id>/delete")
    def delete_phone(phone_id):
        accounts.remove_phone(g.user["id"], phone_id)
        return redirect(url_for("alerts_page"))

    @app.route("/big-days", methods=["GET", "POST"])
    @app.route("/big-days/<int:big_day_id>", methods=["GET", "POST"])
    def big_days(big_day_id=None):
        saved, typed = g.store.big_days(), []
        editing = next((b for b in saved if b["id"] == big_day_id), None)
        if big_day_id is not None and not editing:
            return redirect(url_for("big_days"))
        if editing:
            year = editing["year"] or editing["since"] or ""
            typed = [[editing["kind"], editing["name"], *(str(v) for v in (editing["month"], editing["day"], year))]]
        if request.method == "POST":
            f = request.form
            columns = [f.getlist(k) for k in ("kind", "name", "month", "day", "year")]
            typed = [[v.strip()[:100] for v in row] for row in zip(*columns)]
            typed = typed[:1] if editing else [row for row in typed if any(row[1:])]
            with telling():  # everything typed stays on the page
                rows = [read_big_day(*row) for row in typed]
                if editing and rows:
                    g.store.change_big_day(big_day_id, rows[0])
                elif not editing:
                    g.store.add_big_days(rows)
                return redirect(url_for("big_days"))
        return render_template(
            "big_days.html", page="calendar", saved=saved, editing=editing, months=list(calendar.month_name),
            typed=typed + [["birthday", "", "", "", ""]] * (0 if editing else max(1, 6 - len(typed))),
            once=[kind for kind, (_, yearly) in BIG_DAYS.items() if not yearly],
        )

    def read_big_day(kind: str, name: str, month: str, day: str, year: str) -> tuple[str, str, int, int, int, int]:
        if kind not in BIG_DAYS:
            raise ValueError("Pick what kind of day it is.")
        if not name:
            raise ValueError("One of the days needs a name.")
        yearly, counts = BIG_DAYS[kind][1], kind in ("birthday", "anniversary") and year
        if not yearly and not year:
            raise ValueError(f"Add the year for {name}, since it happens once.")
        try:
            found = date(int(year) if counts or not yearly else 2024, int(month), int(day))  # 2024 has a February 29
        except ValueError:
            raise ValueError(f"Check the date for {name}.") from None
        if counts and not 1900 <= found.year <= today().year:
            raise ValueError(f"For {name}, use the year it started, from 1900 to {today().year}, or leave it empty.")
        if not yearly and found.year not in YEARS:
            raise ValueError(f"Use a year from {YEARS[0]} to {YEARS[-1]}.")
        return kind, name, 0 if yearly else found.year, found.month, found.day, found.year if counts else 0

    @app.post("/big-days/<int:big_day_id>/delete")
    def delete_big_day(big_day_id):
        if "sure" not in request.form and any(r["big_day"] == big_day_id for r in g.store.gifts.all()):
            return redirect(url_for("gifts_page", remove=big_day_id))  # a year of ideas shouldn't go without asking
        g.store.delete_big_day(big_day_id)
        return redirect(url_for("big_days"))

    @app.route("/gifts", methods=["GET", "POST"])
    def gifts_page():
        """The only page that shows gift ideas. See gifts.py for why."""
        f = request.form
        chosen, typed = f.get("day", request.args.get("day", type=int), type=int), f.get("idea", "")
        days = gifts.by_day(g.store, today())
        if request.method == "POST":
            with telling():
                if not any(d["id"] == chosen for d in days):
                    raise ValueError("Pick which big day it's for.")
                g.store.gifts.add(chosen, typed)
                return redirect(url_for("gifts_page", day=chosen))
        remove = request.args.get("remove", type=int)
        return render_template("gifts.html", page="calendar", days=days, open=chosen, typed=typed, longest=gifts.LONGEST,
                               removing=next((d for d in days if d["id"] == remove), None))

    @app.post("/gifts/<int:gift_id>")
    def change_gift(gift_id):
        gift = next((r for r in g.store.gifts.all() if r["id"] == gift_id), None)
        if not gift:
            return redirect(url_for("gifts_page"))
        what = request.form.get("do")
        if what == "got":
            day = next((d["next"] for d in gifts.by_day(g.store, today()) if d["id"] == gift["big_day"]), None)
            g.store.gifts.mark(gift_id, day or today())
        elif what == "undo":
            g.store.gifts.mark(gift_id, None)
        elif what == "remove":
            g.store.gifts.remove(gift_id)
        return redirect(url_for("gifts_page", day=gift["big_day"]))

    def looked_back(year: int, month: int | None = None, found: list | None = None) -> dict:
        """A year or one of its months, for its review. `found` is what all_events gave for it, if that's known."""
        now, start = today(), date(year, month or 1, 1)
        end = small_wins.month_after(start) if month else date(year + 1, 1, 1)
        if found is None:
            found = all_events(start, end)
        events = [e for e, row in found if not (row and (row.get("big_day") or row.get("bill") or row.get("schedule")))]
        kept = date.today() - BACK
        return {
            "r": year_review.review(
                year, now, events, g.store.big_day_events(start, end), g.store.holiday_events(start, end),
                [(name, days) for _, name, days in g.store.lists.habit_days()], g.store.journal.between(start, end - timedelta(1)),
                [w["day"] for w in g.store.small_wins.between(start, end)], g.store.shelf.year(year), g.store.photos.year(year), month),
            "moods": moods.in_color(year, now, g.store.moods.between(start, end - timedelta(1)), moods.words(g.store.settings())),
            "cut": kept if (g.store.links() or g.google) and start < kept else None,
        }

    @app.get("/year")
    @app.get("/year/<int:year>")
    def year_page(year=None):
        """The year so far, or in January the one that just ended."""
        now = today()
        year = year or now.year - (now.month == 1)
        if not YEARS[0] <= year <= now.year:
            abort(404)
        return render_template(
            "year.html", page="year", goals=g.store.goals.for_year(year), today=now, first=YEARS[0], weekdays=calendar.day_name,
            habits=g.store.lists.habit_days(), mood_colors=mood_colors(), **looked_back(year),
            ahead=sorted(g.store.big_day_events(now + timedelta(1), now + timedelta(366)), key=lambda e: e.start)[:3]
            if year >= (now - timedelta(31)).year else [],
        )

    @app.get("/month")
    @app.get("/month/<month>")
    def month_page(month=None):
        """The month so far, or in its first week the one that just ended."""
        now = today()
        try:
            shown = date.fromisoformat(month + "-01") if month else (now - timedelta(7)).replace(day=1)
        except ValueError:
            abort(404)
        if not date(YEARS[0], 1, 1) <= shown <= now:
            abort(404)
        start, weeks = month_grid(shown, WEEKDAYS.index(g.store.settings()["week_starts"]))
        return render_template(
            "month.html", page="month", shown=shown, today=now, mood_colors=mood_colors(), **looked_back(shown.year, shown.month),
            goals=[x for x in g.store.goals.for_year(shown.year) if x["done"] and (x["done"].year, x["done"].month) == (shown.year, shown.month)],
            one_day=timedelta(1), names=[start + timedelta(i) for i in range(7)], skip=(shown - start).days,
            earlier=shown - timedelta(1) if shown > date(YEARS[0], 1, 1) else None, later=small_wins.month_after(shown),
        )

    # Moods: a color for each day. See moods.py for where these may show.

    def mood_colors() -> dict:
        """Each color with the one for words on it, in the site's theme and in its dark one if the device picks."""
        s = g.store.settings()

        def both(theme):
            return {k: (c, palettes.to_hex(palettes.text_on(palettes.rgb(c)))) for k, c in moods.shown(s, hue_colors(theme)).items()}

        dark = dark_too(s)
        return {"light": both(saved_theme("site_theme")), "dark": dark and both(dark)}

    def mood_day(typed: str | None) -> date:
        try:
            day = date.fromisoformat(typed or "")
        except ValueError:
            abort(400)
        if day.year not in YEARS or day > today():
            abort(400)
        return day

    @app.get("/moods")
    def moods_page():
        now, s = today(), g.store.settings()
        day = mood_day(request.args["day"]) if request.args.get("day") else now
        start, weeks = month_grid(day, WEEKDAYS.index(s["week_starts"]))
        days, first = [start + timedelta(i) for i in range(weeks * 7)], day.replace(day=1)
        return render_template(
            "moods.html", page="moods", today=now, day=day, days=days, names=moods.words(s), called=moods.called, longest=moods.LONGEST,
            picked=g.store.moods.between(days[0], days[-1]), started=g.store.moods.any(), mood_colors=mood_colors(),
            chosen=s["mood_palette"], ready={"theme": (say("Match the site"), {k: hue_colors(saved_theme("site_theme"))[k] for k in moods.NAMES})} | moods.PALETTES,
            own=s["mood_colors"], earlier=first - timedelta(1) if first > date(YEARS[0], 1, 1) else None, later=(first + timedelta(31)).replace(day=1),
        )

    @app.post("/moods")
    def pick_mood():
        day, color = mood_day(request.form.get("day")), request.form.get("color", "")
        if color and color not in moods.NAMES:
            abort(400)
        g.store.moods.pick(day, color)
        if request.form.get("back") == "widgets":
            return redirect(url_for("widgets_page", _anchor="mood"))
        if request.form.get("back") == "calendar":
            return redirect(url_for("index"))
        if request.form.get("back") == "journal":
            return redirect(url_for("journal_page", _anchor="mood"))
        return redirect(url_for("moods_page", day=None if day == today() else day))

    @app.post("/moods/look")
    def change_moods():
        names = {c: " ".join(request.form.get(c, "").split())[:moods.LONGEST] for c in moods.NAMES}
        with telling():
            if not any(names.values()):
                raise ValueError("Keep a word for at least one color.")
            palette = request.form.get("palette", "theme")
            if palette not in ("theme", "own", *moods.PALETTES):
                abort(400)
            # Mixed colors stay saved when someone tries a ready-made palette.
            mixed = {"mood_colors": moods.clean_colors(request.form)} if palette == "own" else {}
            g.store.save_settings(mood_palette=palette, mood_names={c: n for c, n in names.items() if n != moods.NAMES[c]}, **mixed)
            flash("Your colors and words are saved.")
        return redirect(url_for("moods_page"))

    @app.post("/moods/clear")
    def clear_moods():
        g.store.moods.clear()
        flash("Every mood is deleted.")
        return redirect(url_for("moods_page"))

    # The journal

    def written_day(typed: str) -> date:
        """A day someone can write about: today or before."""
        try:
            day = date.fromisoformat(typed)
        except ValueError:
            abort(404)
        return day if date(YEARS[0], 1, 1) <= day <= today() else abort(404)

    @app.get("/journal")
    def journal_page(typed: str | None = None, day: date | None = None, ask: str = ""):
        """`typed` is what someone wrote for a day when it wasn't saved, and `ask` the question it was for."""
        now, mine = today(), g.store.journal
        day = day or (written_day(request.args["day"]) if "day" in request.args else now)
        line, s = mine.line(day), g.store.settings()
        home = day == now and {  # the newest from the pages around this one
            "mood": g.store.moods.between(now, now).get(now), "names": moods.words(s), "called": moods.called, "colors": mood_colors(),
            "wins": g.store.small_wins.between(now - timedelta(30), now + timedelta(1))[:3], "longest_win": small_wins.LONGEST,
            "goals": g.store.goals.for_year(now.year, unfinished=True), "shelf": g.store.shelf.year(now.year)[:-4:-1],
        }
        return render_template(
            "journal.html", page="journal", home=home, row=s["today_row"], today=now, day=day, one_day=timedelta(1), first=YEARS[0], line=line,
            typed=line if typed is None else typed, longest=journal.LONGEST, before=mine.before(day), lines=mine.year(day.year), years=mine.years(),
            ask=mine.ask(day) if typed is None else ask, question=questions.question_for(day), questions=questions.every_question(), offer=s["questions"],
        )

    def back_to_journal(day: date, anchor: str | None = None):
        return redirect(url_for("journal_page", day=None if day == today() else day, _anchor=anchor))

    # Messages are kept in a cookie for a moment, so they never repeat a line.

    @app.post("/journal/<day>")
    def save_line(day):
        day, line = written_day(day), " ".join(request.form.get("line", "").split())[:journal.LONGEST]
        ask = request.form.get("ask", "")
        if ask not in questions.every_question() and ask != g.store.journal.ask(day):  # one that was since reworded can stay
            ask = ""
        if not line:
            flash("Write something first. To take a line away, use Remove.")
            return back_to_journal(day)
        if not g.store.journal.save(day, line, request.form.get("seen", ""), ask):
            flash("There's already another line for this day, maybe from another device. It's in the list below. Save again to replace it with this one.")
            return journal_page(line, day, ask)
        if request.form.get("back") == "calendar":
            return redirect(url_for("index", month=request.form.get("month")))
        flash("Saved.")
        return back_to_journal(day)

    @app.post("/journal/questions")
    def offer_questions():
        on = request.form.get("on") == "1"
        g.store.save_settings(questions=on)
        flash("There's a small question for each day now." if on else "The questions are hidden. You can bring them back at the bottom of this page.")
        return redirect(url_for("journal_page"))

    @app.post("/journal/<day>/star")
    def star_line(day):
        day = written_day(day)
        g.store.journal.star(day, request.form.get("on") == "1")
        return redirect(url_for("journal_page", day=f"{day.year}-12-31" if day.year < today().year else None, _anchor=f"d{day}"))

    @app.post("/journal/<day>/remove")
    def remove_line(day):
        day = written_day(day)
        g.store.journal.remove(day)
        flash("Removed.")
        return back_to_journal(day)

    # Period tracking. All that comes here is a box locked in the browser: see periods.py for what that promises.

    @app.get("/periods")
    def periods_page():
        return render_template("periods.html", page="periods", saved=g.store.periods.saved(), zone=zone().key, week_start=week_start(), backups=backup.status())

    @app.post("/periods")
    def save_periods():
        sent = request.get_json()
        try:
            kept = g.store.periods.save(sent["box"], int(sent["rev"]))
        except (KeyError, TypeError, ValueError):
            abort(400)
        return "", 204 if kept else 409

    @app.post("/periods/off")
    def periods_off():
        g.store.periods.clear()
        if "again" in request.form:
            flash("Your dates are deleted.")
            return redirect(url_for("periods_page"))
        flash("Period tracking is off, and everything on its page is deleted.")
        return redirect(url_for("account_page", _anchor="periods"))

    # Wellbeing check-ins. Only this page and its paper version may show an answer: see checkins.py.

    @app.get("/checkin")
    def checkin_page():
        s, now = g.store.settings(), today()
        pace, days = s["checkin"], [now - timedelta(n) for n in reversed(range(checkins.DAYS_BACK + 1))]
        day = g.store.checkins.day_for(pace, now, week_start())
        if pace == "day" and "day" in request.args:
            day = next((d for d in days if d.isoformat() == request.args["day"]), now)
        return render_template(
            "checkin.html", page="checkin", pace=pace, picked=s["checkin_asks"], all=checkins.ASKS, paces=checkins.PACES, today=now, day=day, days=days,
            answers=g.store.checkins.answers(pace, day), done=g.store.checkins.done(pace, days[0], now),
            back=g.store.checkins.look_back(now, week_start()) if pace else None)

    def checkin_day() -> tuple[str, date]:
        """The check-in that was sent. The page may have been open since yesterday, so it says which one it was for."""
        now, pace = today(), g.store.settings()["checkin"]
        try:
            day = date.fromisoformat(request.form.get("day", ""))
        except ValueError:
            abort(400)
        if not pace or not now - timedelta(checkins.DAYS_BACK + 1) <= day <= now:
            abort(400)
        if request.form.get("pace") != pace:  # changed on another device since
            abort(409)
        return pace, g.store.checkins.day_for(pace, day, week_start())

    @app.post("/checkin")
    def save_checkin():
        pace, day = checkin_day()
        with telling():
            g.store.checkins.save(pace, day, request.form)
            flash("Checked in. Thanks for asking yourself." if pace == "week" or day == today() else say(f"Saved for {day:%A}."))
        return redirect(url_for("checkin_page", day=day if pace == "day" and day != today() else None))

    @app.post("/checkin/remove")
    def remove_checkin():
        pace, day = checkin_day()
        g.store.checkins.remove(pace, day)
        flash("That check-in is deleted.")
        return redirect(url_for("checkin_page", day=day if pace == "day" and day != today() else None))

    @app.post("/checkin/settings")
    def checkin_settings():
        with telling():
            pace, asks = checkins.read_picks(request.form.get("pace", ""), request.form.getlist("ask"))
            g.store.save_settings(checkin=pace, checkin_asks=asks)
        return redirect(url_for("checkin_page"))

    @app.post("/checkin/off")
    def checkin_off():
        g.store.checkins.clear()
        g.store.save_settings(checkin="", checkin_asks=list(checkins.USUAL))
        flash("Check-ins are off, and your answers are deleted.")
        return redirect(url_for("account_page", _anchor="checkins"))

    # Shared calendars

    def managed(calendar_id: int) -> dict:
        calendar = in_shared(calendar_id)
        return calendar if calendar["manager"] == g.user["id"] else abort(403)

    @app.route("/shared", methods=["GET", "POST"])
    def shared_page():
        typed = request.form.get("name", "")
        if request.method == "POST":
            with telling():
                accounts.shared.create(g.user, typed, zone().key)
                return redirect(url_for("shared_page"))
        return render_template(
            "shared.html", page="shared", typed=typed, invitations=accounts.shared.of(g.user["id"], joined=False),
            calendars=[c | {"people": accounts.shared.people(c)} for c in g.shared],
        )

    @app.post("/shared/<int:calendar_id>/invite")
    def invite_to_shared(calendar_id):
        with telling():
            name = accounts.shared.invite(managed(calendar_id), request.form.get("name", ""))
            flash(f"{name} is invited, and can join from the Shared page.")
        return redirect(url_for("shared_page"))

    @app.post("/shared/<int:calendar_id>/accept")
    def accept_shared(calendar_id):
        with telling():
            accounts.shared.accept(calendar_id, g.user["id"])
        return redirect(url_for("shared_page"))

    @app.post("/shared/<int:calendar_id>/leave")
    def leave_shared(calendar_id):
        if any(c["id"] == calendar_id for c in g.shared + accounts.shared.of(g.user["id"], joined=False)):
            accounts.shared.leave(calendar_id, g.user["id"])
        return redirect(url_for("shared_page"))

    @app.post("/shared/<int:calendar_id>/remove/<int:account_id>")
    def remove_from_shared(calendar_id, account_id):
        if managed(calendar_id)["manager"] != account_id:
            accounts.shared.leave(calendar_id, account_id)
        return redirect(url_for("shared_page"))

    @app.post("/shared/<int:calendar_id>/change")
    def change_shared(calendar_id):
        with telling():
            accounts.shared.change(managed(calendar_id), request.form.get("name", ""), request.form.get("timezone", ""))
        return redirect(url_for("shared_page"))

    @app.post("/shared/<int:calendar_id>/delete")
    def delete_shared(calendar_id):
        calendar = managed(calendar_id)
        if request.form.get("name", "").strip().lower() == calendar["name"].lower():
            accounts.shared.delete(calendar_id)
            flash(f"{calendar['name']} is deleted.")
        else:
            flash("Nothing was deleted, because the name didn't match.")
        return redirect(url_for("shared_page"))

    on_calendar = widget_pages.register(app, accounts, store_for, today, zone, scene, draw, png, loading, use_key, past, due, away, lambda: caring(), lambda: mood_colors(), cheer)

    family.register(app, accounts, in_shared, today, zone, show_time)
    find.register(app, accounts, in_shared, today, zone, show_time)
    setup_left, finish_step = start.register(app, accounts, client, WEEKDAYS)
    bills.register(app, accounts, store_for, today, zone, week_start, read_event_form)
    caring = care.register(app, accounts, store_for, zone, show_time, read_event_form, ALERTS, YEARS,
                           lambda: "care" in dict(widgets.picks(g.store.settings(), g.store.settings()["display"] == "live")["on"]))
    small_wins.register(app, today, YEARS[0])
    someday.register(app, today, zone, read_event_form, put_event)
    savings.register(app, today, lambda picked: shown_colors(picked))
    last_times.register(app, today, YEARS[0])
    routines.register(app, zone)
    focus.register(app, accounts, today, week_start)
    for_look_page = saved_looks.register(app, accounts, today, css_colors)
    shelf.register(app, today, YEARS[0])
    backdrops.register(app)
    photos.register(app, today, written_day, YEARS[0])
    goals.register(app, today, YEARS[0])
    badges.register(app)
    resets.register(app, store_for, today, YEARS[-1])
    collections_page.register(app, accounts, store_for)
    trip_plans.register(app, accounts, store_for, today, show_time, YEARS)
    schedules.register(app, accounts, store_for, in_shared, today, show_time, week_start, YEARS)
    countdowns.register(app, accounts, today, zone, away, css_colors)
    book.register(app, today, lambda **more: pick_paper(more), all_colors, PAPERS, YEARS[0])
    cards.register(app, today, lambda **more: pick_paper(more), all_colors, PAPERS, started)
    download.register(app, accounts, check_password, check_code, zone, today)
    pages.register(app)
    search.register(app, accounts, today, zone, show_time, calendars)
    paper.register(app, accounts, today, zone, week_start, show_time, all_events, lambda **more: pick_paper(more), all_colors, PAPERS, YEARS)

    # How the site looks

    @app.get("/look")
    def look_page():
        hues, hues_dark = shown_colors(palettes.HUES)
        return render_template(
            "look.html", page="look", s=g.store.settings(), text_sizes=SITE_TEXT, fonts=lettering.FONTS, picker=theme_choices("site_theme"), backdrop=backdrop_choices("site_theme"), calendars=calendar_choices(),
            icons=decor.STICKERS, decor_version=started, longest_name=naming.LONGEST,
            hues=hues, hues_dark=hues_dark, styles=style.SETTINGS, emojis=emoji.EMOJI, show_time=show_time(), six=time(18, 30), amounts=showers.AMOUNTS,
            falls=[{"name": n, "label": showers.SHOWERS[n][0] if n in showers.SHOWERS else say("Confetti"), "parts": shower_parts([n]),
                    "icon": url_for("shower_file", picture=showers.ICONS[n], v=started)} for n in showers.NAMES], **for_look_page(),
        )

    def hue_colors(theme: palettes.Theme, picked=palettes.HUES) -> dict[str, str]:
        return {color: palettes.to_hex(palettes.fitted("full", theme, color)) for color in picked}

    def shown_colors(picked) -> tuple[dict[str, str], dict[str, str] | None]:
        """How the site shows colors someone picked, and how it does in the dark if their device decides that."""
        dark = dark_too(g.store.settings())
        return hue_colors(saved_theme("site_theme"), picked), dark and hue_colors(dark, picked)

    def calendar_choices() -> list[dict]:
        """Each calendar with its color, for the Look page."""
        theme, found, front = saved_theme("site_theme"), [], calendar_emoji()
        for i, ((key, name), (slot, color)) in enumerate(zip(calendars().items(), places := color_places())):
            if name:
                now = color if color.startswith("#") else palettes.to_hex(palettes.for_calendars("full", theme, places)[i])
                usual = palettes.to_hex(theme.accents[slot % len(theme.accents)])
                found.append({"key": key, "name": name, "place": i, "color": color, "now": now, "usual": usual, "emoji": front[i]})
        return found

    @app.post("/look/calendars")
    def save_calendar_colors():
        picked, front = (dict(g.store.settings()[k]) for k in ("calendar_colors", "calendar_emoji"))
        for key in calendars():
            mark = request.form.get(f"{key}-emoji")
            if mark == "":
                front.pop(key, None)
            elif mark in emoji.EMOJI:
                front[key] = mark
            color = request.form.get(key)
            if color == "own":
                color = request.form.get(f"{key}-own", "").lower()
            if color == "":
                picked.pop(key, None)
            elif color in palettes.HUES or re.fullmatch("#[0-9a-f]{6}", color or ""):
                picked[key] = color
        g.store.save_settings(calendar_colors=picked, calendar_emoji=front)
        return redirect(url_for("look_page", _anchor="calendars"))

    # Settings, linked calendars and what screens show

    @app.get("/settings")
    def settings_page():
        links = g.store.links()
        return render_template(
            "settings.html", s=g.store.settings(), page="settings", weekdays=WEEKDAYS, countries=holidays.COUNTRIES, zones=ZONES, links=links,
            google_accounts=g.store.google.accounts() if client else [], doubles=g.store.google.doubles(links) if client else [],
            ago=lambda t: datetime.fromtimestamp(t, zone()),
        )

    @app.get("/screen")
    def screen_page(new: dict | None = None):
        s, extra = g.store.settings(), own_templates()
        current = f"{s['width']}x{s['height']} {s['palette']}"
        return render_template(
            "screen.html", s=s, page="screen", screens=SCREENS, current=current,
            templates={n: (templates.load(n, extra).__doc__ or "").strip().split("\n")[0] for n in templates.available(extra)},
            displays=DISPLAYS, text_sizes=TEXT_SIZES, live=s["display"] == "live",
            night_modes={k: name for k, (name, _) in NIGHT_MODES.items()}, night_mode=night_mode(s),
            sun=sky.for_day(today(), zone(), s["weather_place"]), no_place=(sky.DARK_FROM, sky.DARK_UNTIL), show_time=show_time(),
            picker=theme_choices("live_theme" if s["display"] == "live" else "theme"), backdrop=backdrop_choices("live_theme" if s["display"] == "live" else "theme"), stamp=int(clock.time()), ago=lambda t: datetime.fromtimestamp(t, zone()),
            own_screens=accounts.screens.of(g.user["id"]), new=new, shared_key=not g.user["screen_key"].startswith(screens.OFF),
        )

    @app.post("/settings")
    def save_settings():
        f, values = request.form, {}
        for field in ("template", "live_template"):
            if f.get(field) in templates.available(own_templates()):
                values[field] = f[field]
        values |= {field: f[field] for field, allowed in CHOICES.items() if f.get(field) in allowed}
        values |= {field: f[field] == "1" for field in ("dress_up", "confetti") if f.get(field) in ("0", "1")}
        values |= backdrops.read(f, g.store)
        if "title" in f:
            typed, name = " ".join(f["title"].split()), naming.read(f["title"])
            if typed and not name:
                flash("That name only has emoji in it, and screens can't show those, so it wasn't saved. Type a word or two, and pick an icon to go with it.")
            else:
                values["title"] = name
                if f.get("title_icon", "") in ("", *decor.STICKERS):
                    values["title_icon"] = f.get("title_icon", "")
                if clean(typed) != typed:
                    flash("Screens can't show emoji, so the name was saved without them. You can pick an icon instead.")
        if "shower_amount" in f:
            values["confetti"] = f["shower_amount"] != "off"  # which leaves how much there was, for when it's back on
        if "morning_at" in f:
            try:
                values["morning_at"] = time.fromisoformat(f["morning_at"]).strftime("%H:%M")
            except ValueError:
                values.pop("morning", None)
                flash("Pick a time for the morning summary.")
        if "live_night_from" in f:
            try:
                start, end = (time.fromisoformat(f.get(k, "")).strftime("%H:%M") for k in ("live_night_from", "live_night_until"))
            except ValueError:
                flash("Night mode needs a time to start and a time to end.")
            else:
                if start == end:
                    flash("Night mode can't start and end at the same time, so the times weren't changed.")
                else:
                    values |= {"live_night_from": start, "live_night_until": end}
        for kind, colors in COLORS_FOR.items():
            palette, *saved = theme_settings(kind, g.store.settings())
            shade = palettes.settle(palette, *saved)[1]
            if f.get(kind) in ("own", *palettes.themes("full")):
                # A ready-made theme comes in the shade that's in use, and new colors just as they were picked.
                values |= {kind: f[kind], SHADE_FOR[kind]: shade if f[kind] != "own" or shade not in palettes.SHADES else ""}
            if f.get(SHADE_FOR[kind]) in palettes.SHADES | MORE_SHADES.get(kind, {}):
                values[SHADE_FOR[kind]] = f[SHADE_FOR[kind]]
            if f.get(kind) == "own":
                picked = {k: f.get(k, "").lower() for k in palettes.OWN_COLORS}
                values[colors] = {k: v for k, v in picked.items() if re.fullmatch("#[0-9a-f]{6}", v)}
        if f.get("screen") in SCREENS:
            size, values["palette"] = f["screen"].split()
            values["width"], values["height"] = map(int, size.split("x"))
        if f.get("clock") in ("12", "24"):
            values["clock"] = int(f["clock"])
        if f.get("timezone"):
            if known_zone(f["timezone"]):
                values["timezone"] = f["timezone"]
            elif f.get("back") == "index" and not g.store.settings()["timezone"]:  # from the browser, which would send it again and again until there is one
                values["timezone"] = "UTC"
                flash("I couldn't tell your time zone, so times are in UTC for now. Pick yours in Settings.")
            else:
                flash(UNKNOWN_ZONE)
        g.store.save_settings(**values)
        if f.get("back") == "start" and "timezone" in values:
            finish_step("dates")
        return redirect({
            "index": url_for("index"), "look": url_for("look_page", _anchor="background" if any(k in f for k in backdrops.SETTINGS.values()) else None), "font": url_for("look_page", _anchor="font"), "style": url_for("look_page", _anchor="style"), "alerts": url_for("alerts_page"), "widgets": url_for("pick_widgets"),
            "settings": url_for("settings_page", _anchor="dates"), "start": url_for("start_page"), "wall": url_for("screen_page", _anchor="background"), "screens": url_for("screen_page", _anchor="screens"),
        }.get(f.get("back"), url_for("screen_page")))

    @app.post("/links")
    def add_link():
        url, name = request.form.get("url", "").strip()[:2000], request.form.get("name", "").strip()[:60]
        if not url.lower().startswith(("https://", "webcal://")):
            flash("A calendar link starts with https:// or webcal://")
            return redirect(url_for("settings_page", _anchor="linked"))
        try:
            link_id = g.store.add_link(name or say("Calendar"), url)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("settings_page", _anchor="linked"))
        if loading.acquire(blocking=False):  # otherwise the background round gets it
            try:
                g.store.refresh(max_age=60)
            finally:
                loading.release()
            if any(link["id"] == link_id and link["error"] for link in g.store.links()):
                flash("That link was saved, but no calendar could be read from it. Check that it's the iCal link.")
        return redirect(url_for("settings_page", _anchor="linked"))

    @app.post("/links/<int:link_id>/delete")
    def delete_link(link_id):
        g.store.delete_link(link_id)
        return redirect(url_for("settings_page", _anchor="linked"))

    # Connecting screens

    def has_screen() -> bool:
        return bool(accounts.screens.of(g.user["id"]))

    def to_screens():
        return redirect(url_for("screen_page", _anchor="screens"))

    @app.post("/screens/pair")
    def pair_screen():
        """Lets in the tablet, monitor or TV that shows this code."""
        code, name = request.form.get("code", "")[:20], request.form.get("name", "")
        with telling():
            called = guess(lambda: accounts.screens.pair(g.user["id"], code, name))
            if not called:
                raise ValueError("No screen is showing that code. Check it, or wait for the screen to show a new one.")
            flash(f"“{called}” is connected. Your calendar shows there in a few seconds.")
        return to_screens()

    @app.post("/screens/here")
    def screen_here():
        """Makes this browser one of the screens, without a code."""
        found = accounts.screens.find(request.cookies.get("screen", ""), screens.PAIRED)
        response = redirect(url_for("live_page"))
        if not found or found["account"] != g.user["id"]:
            try:
                keep_key(response, accounts.screens.add(g.user["id"], screens.PAIRED, device()))
            except ValueError as error:
                flash(str(error))
                return to_screens()
        return response

    @app.post("/screens/add")
    def add_screen():
        """An address for an e-ink screen or a Raspberry Pi. It's on the answer to this and never again."""
        kind = request.form.get("kind")
        if kind not in (screens.EINK, screens.PI):
            abort(400)
        name = request.form.get("name", "").strip() or (say("E-ink screen") if kind == screens.EINK else "Raspberry Pi")
        try:
            key = accounts.screens.add(g.user["id"], kind, name)
        except ValueError as error:
            flash(str(error))
            return to_screens()
        return screen_page({"name": name[:40], "address": url_for("screen", key=key, _external=True) if kind == screens.EINK
                            else url_for("live_page", _external=True, _anchor=key)})

    @app.post("/screens/<int:screen_id>/remove")
    def remove_screen(screen_id):
        accounts.screens.remove(g.user["id"], screen_id)
        flash("That screen is removed. It stops showing your calendar the next time it checks.")
        return to_screens()

    @app.post("/screens/shared-address/off")
    def shared_address_off():
        accounts.shared_key_off(g.user["id"])
        flash("The old address no longer works.")
        return to_screens()

    # Accounts

    @app.get("/account")
    def account_page():
        return render_template("account.html", page="account", checkin=g.store.settings()["checkin"], periods=bool(g.store.periods.saved()), user=g.user, shortest=MIN_PASSWORD, two_step=accounts.two_step.on(g.user["id"]),
                               codes_left=accounts.two_step.codes_left(g.user["id"]), **accounts.email(g.user["id"]))

    @app.post("/account/name")
    def change_name():
        with telling():
            accounts.rename(g.user["id"], request.form.get("name", ""))
            flash("Your user name is changed.")
        return redirect(url_for("account_page"))

    @app.post("/account/password")
    def change_password():
        with telling():
            check_password()
            if request.form.get("password") != request.form.get("again"):
                raise ValueError("The two new passwords don't match.")
            accounts.set_password(g.user["id"], request.form.get("password", ""), request.cookies.get("phone", ""))
            start_session(accounts.get(g.user["id"]))
            flash("Your password is changed. Other devices are signed out.")
        return redirect(url_for("account_page"))

    @app.post("/account/email")
    def change_email():
        if not mailer:
            abort(404)
        with telling():
            # Whoever gets this mail can get into the account, so it takes more than an open browser.
            check_password()
            send_code(g.user, request.form.get("email", ""))
        return redirect(url_for("account_page"))

    @app.post("/account/email/code")
    def confirm_email():
        with telling():
            accounts.confirm_email(g.user["id"], request.form.get("code", ""))
            flash("Your email address is confirmed. You can use it if you forget your password.")
        return redirect(url_for("account_page"))

    @app.post("/account/email/remove")
    def remove_email():
        accounts.remove_email(g.user["id"])
        flash("Your email address is removed.")
        return redirect(url_for("account_page"))

    # Two-step sign-in. Changes take the password, so an open browser isn't enough to lock someone out.

    def show_codes(codes: list[str], new: bool = False):
        return render_template("backup_codes.html", page="account", codes=codes, new=new)

    @app.route("/account/two-step", methods=["GET", "POST"])
    def two_step():
        """Turns it on, or moves it to a new phone."""
        if request.method == "POST":
            with telling():
                check_password()
                codes = accounts.two_step.finish(g.user["id"], request.form.get("code", ""))
                accounts.sign_out_others(g.user["id"], request.form.get("current", "")[:200], request.cookies.get("phone", ""))
                start_session(accounts.get(g.user["id"]))
                return show_codes(codes, new=True)
        secret = accounts.two_step.start(g.user["id"])
        link = twostep.address(g.user["name"], secret)
        return render_template("two_step.html", page="account", on=accounts.two_step.on(g.user["id"]), link=link,
                               qr=Markup(twostep.picture(link)), secret=" ".join(re.findall("....", secret)))

    @app.post("/account/two-step/codes")
    def new_backup_codes():
        with telling():
            check_password()
            if accounts.two_step.on(g.user["id"]):
                return show_codes(accounts.two_step.new_codes(g.user["id"]))
        return redirect(url_for("account_page"))

    @app.post("/account/two-step/off")
    def two_step_off():
        with telling():
            check_password()
            accounts.two_step.turn_off(g.user["id"])
            flash("Two-step sign-in is off. Your password is enough to sign in now.")
        return redirect(url_for("account_page"))

    def remove_account(account: dict) -> None:
        if not account["owner"]:  # the owner's can't be deleted
            accounts.store(account).google.disconnect(client)
        accounts.remove(account)

    @app.post("/account/delete")
    def delete_account():
        try:
            check_password()
            remove_account(g.user)
        except ValueError as error:
            flash(str(error))
            return redirect(url_for("account_page"))
        session.clear()
        flash("Your account and everything in it are deleted.")
        return redirect(url_for("login"))

    def people(link: str | None = None, about: dict | None = None):
        return render_template(
            "people.html", page="people", people=accounts.all(), link=link, about=about, user=g.user,
            site=accounts.about(), invites=accounts.open_invites(), days=INVITE_DAYS, joined=lambda t: datetime.fromtimestamp(t, zone()),
            backups=backup.status(), clock=show_time(), two_step=accounts.two_step.everyone(),
        )

    @app.get("/people")
    def people_page():
        owner_only()
        return people()

    @app.post("/people/about")
    def save_about():
        owner_only()
        with telling():
            accounts.set_about(request.form.get("name", ""), request.form.get("contact", ""))
            flash("Saved. The welcome, terms and privacy pages show it now.")
        return redirect(url_for("people_page"))

    @app.post("/people/invite")
    def invite():
        owner_only()
        return people(url_for("join", token=accounts.make_link(), _external=True))

    @app.post("/people/cancel")
    def cancel_invites():
        owner_only()
        accounts.cancel_invites()
        return redirect(url_for("people_page"))

    def other(account_id: int) -> dict:
        owner_only()
        account = accounts.get(account_id)
        if not account or account["owner"]:
            abort(404)
        return account

    @app.post("/people/<int:account_id>/reset")
    def reset(account_id):
        account = other(account_id)
        return people(url_for("join", token=accounts.make_link(account_id), _external=True), account)

    @app.post("/people/<int:account_id>/two-step-off")
    def two_step_off_for(account_id):
        account = other(account_id)
        accounts.two_step.turn_off(account_id)
        flash(f"Two-step sign-in is off for {account['name']}. Their password is enough to sign in now.")
        return redirect(url_for("people_page"))

    @app.post("/people/<int:account_id>/remove")
    def remove(account_id):
        account = other(account_id)
        if request.form.get("name", "").strip().lower() == account["name"]:
            remove_account(account)
            flash(f"{account['name']} and their calendar are deleted.")
        else:
            flash("Nothing was deleted, because the name didn't match.")
        return redirect(url_for("people_page"))

    return app


def refresh_all(accounts: Accounts, max_age: float = 300) -> None:
    """Download everyone's linked calendars again, a few people at a time."""

    def one(account) -> bool:
        """Whether this person needs the zodiac readings, which everyone shares."""
        try:
            store = accounts.store(account)
            store.refresh(max_age)
            if accounts.google:
                store.google.refresh(accounts.google, date.today() - BACK, date.today() + AHEAD, max_age)
            store.refresh_weather()
            return store.wants_readings()
        except Exception as error:  # such as an account deleted a moment ago
            print(f"carpeinkem: couldn't refresh account {account['id']}: {type(error).__name__}")
            return False

    with ThreadPoolExecutor(3) as pool:
        wanted = list(pool.map(one, accounts.all()))
    if any(wanted):  # otherwise nobody is asked for them
        accounts.refresh_readings()


def keep_fresh(accounts: Accounts) -> None:
    tidied = 0.0
    while True:
        try:
            if clock.time() - tidied > 3600:
                tidied = clock.time()
                accounts.parties.tidy()
                accounts.countdowns.tidy()
            accounts.drop_stale_emails()
            accounts.two_step.drop_unfinished()
            refresh_all(accounts)
        except Exception as error:
            print(f"carpeinkem: {type(error).__name__} while refreshing calendars")
        clock.sleep(30)


def main() -> int:
    from waitress import serve

    # Python stops now and then to look for memory to clear. With thousands of events it did so many times for each page, always going through
    # everything the site has loaded too. Now it leaves that out and waits for more to pile up.
    gc.collect()
    gc.freeze()
    gc.set_threshold(50_000, 20, 20)
    folder = Path(os.environ.get("CARPEINKEM_DATA", "data"))
    host, port = os.environ.get("CARPEINKEM_HOST", "127.0.0.1"), int(os.environ.get("CARPEINKEM_PORT", "8080"))
    # Set when a web server on this machine handles HTTPS and passes requests on.
    https = os.environ.get("CARPEINKEM_HTTPS") == "1"
    if https and host != "127.0.0.1":
        print("carpeinkem: CARPEINKEM_HTTPS=1 needs CARPEINKEM_HOST=127.0.0.1, so nothing can skip the HTTPS server")
        return 1
    practice = os.environ.get("CARPEINKEM_PRACTICE") == "1"  # a copy, which must not send what the real site also sends
    try:
        app = create_app(folder, os.environ.get("CARPEINKEM_PASSWORD", ""), https, mailer=None if practice else mail.from_env(),
                         client=None if practice else google.from_env(), practice=practice)
        for job in () if practice else (keep_fresh, alerts.keep_sending):
            threading.Thread(target=job, args=(app.accounts,), daemon=True).start()
    except ValueError as error:
        print(f"carpeinkem: {error}")
        return 1
    print(f"Calendar site: http://{host}:{port}")
    proxy = {
        "trusted_proxy": "127.0.0.1", "trusted_proxy_count": 1, "clear_untrusted_proxy_headers": True,
        "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto", "x-forwarded-host"},
    } if https else {}
    # A download that's waiting for a slow connection would go in a file, where nothing is encrypted, so this keeps it in memory.
    # It never gets this big, because an answer stops at 16 MB until some of it has gone out.
    serve(app, host=host, port=port, ident="", threads=8, outbuf_overflow=64 * 2**20, **proxy)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
