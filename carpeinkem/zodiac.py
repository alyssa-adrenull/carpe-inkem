"""A daily reading for each sign of the zodiac, and which sign someone's birthday makes them.

The readings come from FreeHoroscopeAPI (freehoroscopeapi.com). One download holds every sign for a day, so they're never
told who uses it, or anyone's sign or birthday. Their terms ask for a "Powered by FreeHoroscopeAPI" link that people can
see, and say a credits page is a good place for it. It's on ours, so keep it there.

When there's no reading for a day, such as when their site is down, one of our own fills in. Theirs are in English, so in any
other language it's always one of ours.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from .languages import USUAL, current
from .sources import download

FEED = "https://freehoroscopeapi.com/api/v1/get-horoscope/all?period=daily&date="
RETRY = 30 * 60  # seconds after a download that failed
# The days to have, from today in UTC. They have up to two ahead, and yesterday is still today west of there.
DAYS = (0, 1, 2, -1)
LONGEST = 2000  # characters

SIGNS = {  # the name, and the month and day it starts
    "capricorn": ("Capricorn", (12, 22)), "aquarius": ("Aquarius", (1, 20)), "pisces": ("Pisces", (2, 19)),
    "aries": ("Aries", (3, 21)), "taurus": ("Taurus", (4, 20)), "gemini": ("Gemini", (5, 21)),
    "cancer": ("Cancer", (6, 21)), "leo": ("Leo", (7, 23)), "virgo": ("Virgo", (8, 23)),
    "libra": ("Libra", (9, 23)), "scorpio": ("Scorpio", (10, 23)), "sagittarius": ("Sagittarius", (11, 22)),
}


@dataclass(frozen=True)
class Reading:
    sign: str  # its name, such as Leo
    parts: tuple[str, ...]  # its sentences


def clean_birthday(month: str, day: str) -> str:
    """A birthday as "MM-DD", or empty if it isn't one. The year isn't needed, so it's never asked for."""
    try:
        return f"{date(2024, int(month), int(day)):%m-%d}"  # 2024 has a February 29
    except ValueError:
        return ""


def sign_for(birthday: str) -> str:
    """The sign for a birthday from `clean_birthday`."""
    born = tuple(map(int, birthday.split("-")))
    started = [sign for sign, (_, start) in SIGNS.items() if start <= born]
    return max(started, key=lambda sign: SIGNS[sign][1], default="capricorn")  # early January is still Capricorn


def read_day(data: bytes, day: str) -> dict[str, str]:
    """The reading for each sign in a download."""
    found = json.loads(data)["data"]
    readings = {r["sign"].lower(): " ".join(r["horoscope"].split())[:LONGEST] for r in found["horoscopes"]}
    if found["date"] != day or readings.keys() != SIGNS.keys() or not all(readings.values()):
        raise ValueError("not the readings for that day")
    return readings


def refresh(saved: dict, now: datetime) -> dict | None:
    """The readings to save after downloading the days that are missing, or None when it isn't time to.

    That's one download a day after the first time, and a reading that's here never changes."""
    today = now.astimezone(timezone.utc).date()
    wanted = [(today + timedelta(n)).isoformat() for n in DAYS]
    days = {day: found for day, found in saved.get("days", {}).items() if day >= min(wanted)}
    missing = [day for day in wanted if day not in days]
    if not missing or now.timestamp() - saved.get("tried", 0) < RETRY:
        return None
    for day in missing:
        try:
            days[day] = read_day(download(FEED + day), day)
        except Exception:
            break  # the rest can wait for the next try too
    return {"tried": now.timestamp(), "days": days}


def reading_for(birthday: str, day: date, saved: dict) -> Reading:
    sign = sign_for(birthday)
    text = saved.get("days", {}).get(day.isoformat(), {}).get(sign)
    if text and current() == USUAL:  # theirs are only in English
        return Reading(SIGNS[sign][0], tuple(re.split(r"(?<=[.!?]) (?=[A-Z])", text)))
    # Signs are five of ours apart, so each has its own, and all of them move on by one every day.
    return Reading(SIGNS[sign][0], (OURS[(day.toordinal() + 5 * list(SIGNS).index(sign)) % len(OURS)],))


# Ours, for days without one of theirs.
OURS = (
    "Start with the thing you've been avoiding. It's smaller than it looks from here.",
    "Someone notices your effort today, even if they forget to say so.",
    "Leave a gap in your plans. Something better may want the space.",
    "A short message to an old friend goes further than you expect.",
    "Your patience pays off, but not before it's tested once more.",
    "Say yes to the odd invitation. The stories come from those.",
    "Today favors finishing over starting. Close one open loop.",
    "You already know the answer. Asking again won't change it.",
    "A small kindness finds its way back to you by evening.",
    "Take the longer way home. There's something worth seeing on it.",
    "Let someone else have the last word. You'll enjoy the quiet.",
    "An idea you gave up on deserves a second look.",
    "Your energy is contagious today. Be careful what you're spreading.",
    "Rest counts as progress. Treat it like an appointment.",
    "Something lost turns up, probably in the second place you look.",
    "Ask one more question than usual. The good part comes after it.",
    "A change of plans works in your favor. Try not to look too pleased.",
    "The stars suggest a snack. Who are we to argue?",
    "Speak plainly and you'll save yourself a week of guessing.",
    "Someone needs your sense of humor more than your advice.",
    "Tidy one drawer. You'll feel strangely powerful.",
    "Trust your first impression, then check it over lunch.",
    "A good day to learn the name of something you see all the time.",
    "Your calm is the strongest thing in the room. Lend it out.",
    "Don't confuse busy with important. One of them can wait.",
    "A compliment is heading your way. Practice saying thank you.",
    "The slow approach wins today, and it's nicer to look at too.",
    "You're closer than you think. Look back at how far you've come.",
    "Let the phone ring out once. The world will cope.",
    "A conversation you've been dreading goes better than you rehearsed.",
    "Curiosity leads somewhere good this afternoon. Follow it a little.",
    "Set one boundary today and watch how little falls apart.",
    "Your taste is excellent today. Pick the music.",
    "Something you planted a while ago is about to show.",
    "Forgive a small thing. It was getting heavy anyway.",
    "Today rewards the early start, or at least a confident late one.",
    "Write it down. Future you is grateful and slightly forgetful.",
    "An unexpected laugh resets the whole day. Stay near funny people.",
    "Make room on your wall, your shelf or your mind for something new.",
    "Good news travels slowly today. Give it until evening.",
    "Your stubborn streak is useful for once. Aim it well.",
    "Ask for help before you need it. It feels better that way round.",
    "Wear the good socks. There's no occasion, and that's the point.",
    "What feels like a detour is the route. Enjoy the view.",
    "Listen for what isn't being said, then ask about it gently.",
    "Today is lighter than yesterday. Carry less to match.",
    "Your instincts and your to-do list disagree. Hear them both out.",
    "Someone will take your side without being asked.",
    "Fix one tiny thing that has annoyed you for months.",
    "Being early gives you ten quiet minutes. Spend them on nothing.",
    "A little mystery suits you today. No need to explain everything.",
    "Share the credit and you'll end up with more of it.",
    "Water something: a plant, a friendship or yourself.",
    "Your next good idea arrives while you're doing the dishes.",
    "Be brave for about twenty seconds. That's usually enough.",
    "An old habit is ready to go. Wave it off kindly.",
    "You'll be right about something small. Resist the victory lap.",
    "Make the plan, then hold it loosely.",
    "A stranger's good mood is up for grabs. Smile first.",
    "End the day the way you'd like tomorrow to begin.",
)
