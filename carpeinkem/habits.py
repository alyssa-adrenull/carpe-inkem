"""What a habit can have besides its ticks: an app to open, and a nudge in the evening while today isn't ticked.

An app is only a web address. Phones open many of those in the app itself when it's installed, and everywhere else it's the
website. This site never opens them, and can't tell whether someone did their lesson. The ticks are in lists.py.
"""
from __future__ import annotations

from datetime import datetime, time
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .collections_page import read_link, site
from .languages import say
from .morning import short
from .widgets import Habit

# Ones that can be typed by name. Any other app or website works with its link.
APPS = {
    "Babbel": "https://my.babbel.com", "Calm": "https://www.calm.com", "Duolingo": "https://www.duolingo.com/learn",
    "Fitbit": "https://www.fitbit.com", "Goodreads": "https://www.goodreads.com", "Headspace": "https://www.headspace.com",
    "Khan Academy": "https://www.khanacademy.org", "Kindle": "https://read.amazon.com", "Libby": "https://libbyapp.com",
    "MyFitnessPal": "https://www.myfitnesspal.com", "Spotify": "https://open.spotify.com", "Strava": "https://www.strava.com/dashboard",
    "YouTube": "https://www.youtube.com",
}
BY_NAME = {name.casefold(): link for name, link in APPS.items()}
BY_SITE = {urlsplit(link).hostname: name for name, link in APPS.items()}
EVENING = "19:00"  # what the time starts at when someone turns a nudge on
MOST = 5  # habits named in one alert


def read_app(typed: str) -> str:
    """The address for what someone typed, an app's name or a link. Raises ValueError with what's wrong."""
    typed = " ".join(typed.split())
    if link := BY_NAME.get(typed.casefold()):
        return link
    try:
        return read_link(typed)
    except ValueError:
        raise ValueError("I don't know that app by name. Paste a link to its website instead, such as https://example.com.") from None


def app_name(link: str) -> str:
    """What to call it on a button."""
    return BY_SITE.get(urlsplit(link).hostname) or site(link)


def read_nudge(form) -> str:
    """The time in a form as HH:MM, or empty if the nudge is off."""
    if form.get("nudge") != "1":
        return ""
    try:
        return time.fromisoformat(form.get("nudge_at", "")).strftime("%H:%M")
    except ValueError:
        raise ValueError("Pick a time for the nudge.") from None


def due(store, tz: ZoneInfo, after: float, now: float) -> list[tuple[float, list[Habit]]]:
    """When nudges in (after, now] were due, and the habits each is about. Only for today, and only ones not ticked yet."""
    today, found = datetime.fromtimestamp(now, tz).date(), {}
    for h in store.lists.habits(today):
        if h.nudge and not h.week[h.today]:
            # A moment early, so it's never at the same time as another kind of alert, and each is tried again by itself.
            when = datetime.combine(today, time.fromisoformat(h.nudge), tz).timestamp() - .004
            if after < when <= now:
                found.setdefault(when, []).append(h)
    return sorted(found.items())


def message(when: float, waiting: list[Habit], says: str) -> dict:
    """What the phone shows. As with reminders, it only names a habit if the person chose that."""
    one = len(waiting) == 1
    title = say("A habit is waiting" if one else f"{len(waiting)} habits are waiting")
    body = say("Still time to tick it off today." if one else "Still time to tick them off today.")
    if says == "full":
        if one:
            title = say(f"{short(waiting[0].name)}: not ticked yet")
            if (streak := waiting[0].streak) > 1:
                body = say(f"Keep your {streak} days in a row going.")
        else:
            body = "\n".join(short(h.name) for h in waiting[:MOST]) + ("\n" + say(f"and {len(waiting) - MOST} more") if len(waiting) > MOST else "")
    return {"title": title, "body": body, "tag": f"habit-{int(when)}", "url": "/widgets#habits"}
