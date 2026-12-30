"""Public holidays, worked out on this machine. Nothing is downloaded."""
from __future__ import annotations

import re
import warnings
from datetime import date, datetime, time, timedelta
from functools import lru_cache

import holidays as library
from holidays.registry import COUNTRIES as REGISTRY

from .model import Event

warnings.filterwarnings("ignore", "Requested Holidays are available only")  # some lists only cover some years

# Days people in the US expect on a calendar, though they aren't public holidays.
US_EXTRAS = {
    "Valentine's Day", "Easter Sunday", "Mother's Day", "Father's Day", "Halloween",
    "Christmas Eve", "New Year's Eve",
}
US_NAMES = {
    "Washington's Birthday": "Presidents' Day",
    "Juneteenth National Independence Day": "Juneteenth",
}
CALENDAR = -1  # the last color, since linked calendars count up from the first


def _countries() -> dict[str, str]:
    """Two-letter codes and names, by name. The library only has names like "UnitedStates"."""
    names = {code: re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name) for name, code, *_ in REGISTRY.values()}
    names = {code: re.sub(r" (And|Of|The)\b", lambda m: m[0].lower(), name) for code, name in names.items()}
    names |= {"CD": "DR Congo", "HM": "Heard Island and McDonald Islands"}
    return dict(sorted(names.items(), key=lambda x: x[1]))


COUNTRIES = _countries()


@lru_cache(maxsize=256)
def in_year(country: str, year: int) -> tuple[tuple[date, str], ...]:
    """Each holiday on its real date, without the extra days off when one falls on a weekend."""
    kind = getattr(library, country)
    language = "en_US" if "en_US" in kind.supported_languages else None

    def look_up(**kw):
        found = library.country_holidays(country, years=year, observed=False, language=language, **kw)
        return [(day, name) for day in found if day.year == year for name in found.get_list(day)]

    days = look_up()
    if country == "US":
        days = [(day, US_NAMES.get(name, name)) for day, name in days]
        days += [(day, name) for day, name in look_up(categories="unofficial") if name in US_EXTRAS]
    return tuple(sorted(days))


def between(country: str, start: date, end: date) -> list[Event]:
    """All-day events in [start, end). No country means no holidays."""
    if country not in COUNTRIES:
        return []
    events = []
    for year in range(start.year, end.year + 1):
        for day, name in in_year(country, year):
            if start <= day < end:
                midnight = datetime.combine(day, time())
                events.append(Event(name, midnight, midnight + timedelta(1), True, "", CALENDAR))
    return events
