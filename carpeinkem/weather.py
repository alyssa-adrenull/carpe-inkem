"""The forecast, from Open-Meteo (open-meteo.com), which needs no account or key.

It's sent a rounded position and nothing else: no names, events or accounts.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

from .languages import say
from .sources import download

FORECAST = "https://api.open-meteo.com/v1/forecast?"
SEARCH = "https://geocoding-api.open-meteo.com/v1/search?"
DAILY = ("weather_code", "temperature_2m_max", "temperature_2m_min", "precipitation_probability_max")
DAYS = 10  # more than a week, so the week still has a forecast when an update is late
EVERY, RETRY = 3 * 3600, 15 * 60  # seconds between forecasts, and after one that failed
OLDEST = 48 * 3600  # an older one isn't shown at all
UNITS = {"f": "Fahrenheit (°F)", "c": "Celsius (°C)"}

# Open-Meteo's weather codes: which picture, and what to call it.
KINDS = {
    0: ("sun", "Clear"), 1: ("sun", "Mostly clear"), 2: ("partly", "Partly cloudy"), 3: ("cloud", "Cloudy"),
    45: ("fog", "Fog"), 48: ("fog", "Freezing fog"),
    51: ("rain", "Drizzle"), 53: ("rain", "Drizzle"), 55: ("rain", "Drizzle"),
    56: ("rain", "Freezing drizzle"), 57: ("rain", "Freezing drizzle"),
    61: ("rain", "Light rain"), 63: ("rain", "Rain"), 65: ("rain", "Heavy rain"),
    66: ("rain", "Freezing rain"), 67: ("rain", "Freezing rain"),
    71: ("snow", "Light snow"), 73: ("snow", "Snow"), 75: ("snow", "Heavy snow"), 77: ("snow", "Snow"),
    80: ("rain", "Showers"), 81: ("rain", "Showers"), 82: ("rain", "Heavy showers"),
    85: ("snow", "Snow showers"), 86: ("snow", "Snow showers"),
    95: ("storm", "Thunderstorms"), 96: ("storm", "Thunderstorms"), 97: ("storm", "Thunderstorms"), 99: ("storm", "Thunderstorms"),
}


@dataclass(frozen=True)
class Weather:
    """One day's weather, in the units someone picked."""

    kind: str  # sun, partly, cloud, fog, rain, snow or storm
    words: str
    high: int
    low: int
    chance: int = 0  # of rain or snow, in tens of percent so small changes don't cause a redraw


def find_places(text: str) -> list[dict]:
    """Places with this name or postal code, best match first."""
    def search(name: str) -> list[dict]:
        found = json.loads(download(SEARCH + urlencode({"name": name, "count": 8})))
        return [place(r) for r in found.get("results") or []]

    def place(r: dict) -> dict:
        parts = dict.fromkeys(p for p in (r["name"], r.get("admin1"), r.get("country")) if p)
        return clean_place(", ".join(parts), r["latitude"], r["longitude"])

    text = " ".join(text.split())[:100]
    found = search(text)
    if not found and "," in text:  # it knows "Paris, France" but not every short form after the comma
        found = search(text.split(",")[0].strip())
    return found


def clean_place(name, latitude, longitude) -> dict:
    """A place to save. The position is rounded to about a kilometer, which is plenty for a forecast."""
    lat, lon = float(latitude), float(longitude)
    if not (math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180):
        raise ValueError("That isn't a place on Earth.")
    return {"name": " ".join(str(name).split())[:120] or say("Your place"), "lat": round(lat, 2), "lon": round(lon, 2)}


def fetch(place: dict) -> dict[str, list]:
    """The next days as {date: [code, high, low, chance]}, in Celsius."""
    data = json.loads(download(FORECAST + urlencode({
        "latitude": place["lat"], "longitude": place["lon"], "daily": ",".join(DAILY),
        "timezone": "auto", "forecast_days": DAYS,
    }, safe=",")))["daily"]
    days = {}
    for day, code, high, low, chance in zip(data["time"], *(data[k] for k in DAILY)):
        if None not in (code, high, low):  # the last days can be missing
            days[date.fromisoformat(day).isoformat()] = [int(code), float(high), float(low), float(chance or 0)]
    if not days:
        raise ValueError("no forecast")
    return days


def read(days: dict[str, list], units: str) -> dict[date, Weather]:
    """What `fetch` gave, ready to draw."""
    def degrees(celsius: float) -> int:
        return math.floor((celsius * 9 / 5 + 32 if units == "f" else celsius) + .5)

    return {date.fromisoformat(day): Weather(*KINDS.get(code, ("cloud", "Cloudy")), degrees(high), degrees(low),
                                             math.floor(chance / 10 + .5) * 10)
            for day, (code, high, low, chance) in days.items()}
