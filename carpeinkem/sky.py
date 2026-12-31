"""The moon's phase and the times of sunrise and sunset, worked out here, so nobody has to be asked.

From Jean Meeus, "Astronomical Algorithms", with the small terms left out. The moon is right to within about
ten minutes, and the sun to within about a minute or two, except near the poles.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from math import acos, asin, cos, degrees, radians, sin, tan
from zoneinfo import ZoneInfo

QUARTERS = {0: "New moon", 90: "First quarter", 180: "Full moon", 270: "Last quarter"}
DARK_FROM, DARK_UNTIL = time(19), time(7)  # on the clock, for someone who hasn't said where they are
BETWEEN = ("Waxing crescent", "Waxing gibbous", "Waning gibbous", "Waning crescent")


@dataclass(frozen=True)
class Sky:
    phase: str
    angle: int  # how far the moon is ahead of the sun, in degrees: 0 is new, 180 is full
    sunrise: datetime | None = None  # on the person's clock
    sunset: datetime | None = None
    sun: str = ""  # said instead, when it doesn't rise or set
    south: bool = False  # where the moon looks upside down


def _centuries(t: datetime) -> float:
    return (t - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400 / 36525


def _sun(t: float) -> tuple[float, float, float]:
    """The sun's longitude, mean longitude and mean anomaly, in degrees."""
    mean = 280.46646 + 36000.76983 * t
    anomaly = 357.52911 + 35999.05029 * t
    m = radians(anomaly)
    return mean + (1.914602 - .004817 * t) * sin(m) + .019993 * sin(2 * m) + .000289 * sin(3 * m), mean, anomaly


def moon_angle(when: datetime) -> float:
    """How far the moon is ahead of the sun, from 0 to 360 degrees."""
    t = _centuries(when)
    d, f = radians(297.8501921 + 445267.1114034 * t), radians(93.2720950 + 483202.0175233 * t)
    m, a = radians(357.5291092 + 35999.0502909 * t), radians(134.9633964 + 477198.8675055 * t)
    moon = 218.3164477 + 481267.88123421 * t + sum(size * sin(angle) for size, angle in (
        (6.288774, a), (1.274027, 2 * d - a), (.658314, 2 * d), (.213618, 2 * a), (-.185116, m), (-.114332, 2 * f),
        (.058793, 2 * d - 2 * a), (.057066, 2 * d - m - a), (.053322, 2 * d + a), (.045758, 2 * d - m),
        (-.040923, m - a), (-.034720, d), (-.030383, m + a), (.015327, 2 * d - 2 * f), (-.012528, a + 2 * f),
        (.010980, a - 2 * f), (.010675, 4 * d - a), (.010034, 3 * a), (.008548, 4 * d - 2 * a),
        (-.007888, 2 * d + m - a), (-.006766, 2 * d + m), (-.005163, d - a), (.004987, d + m), (.004036, 2 * d - m + a)))
    return (moon - _sun(t)[0]) % 360


def sun_times(day: date, lat: float, lon: float) -> tuple[datetime, datetime] | str:
    """Sunrise and sunset in UTC, or what the sun does instead."""
    noon = datetime.combine(day, time(12), timezone.utc) - timedelta(minutes=4 * lon)
    found = []
    for side in (-1, 1):
        at = noon
        for _ in range(3):  # the sun moves a little between noon and then
            t = _centuries(at)
            longitude, mean, anomaly = _sun(t)
            tilt, bent = radians(23.43929 - .0130042 * t), .016708634 - .000042037 * t
            s = radians(longitude - .00569)
            height = asin(sin(tilt) * sin(s))
            y, l, m = tan(tilt / 2) ** 2, radians(mean), radians(anomaly)
            early = 4 * degrees(y * sin(2 * l) - 2 * bent * sin(m) + 4 * bent * y * sin(m) * cos(2 * l)
                                - y * y / 2 * sin(4 * l) - 1.25 * bent * bent * sin(2 * m))  # minutes a sundial is ahead
            # 0.833 is for the air bending light, and the sun's edge showing before its middle.
            turn = (sin(radians(-.833)) - sin(radians(lat)) * sin(height)) / (cos(radians(lat)) * cos(height) or 1e-9)
            if abs(turn) > 1:
                return "Up all day" if turn < 0 else "Down all day"
            at = noon + timedelta(minutes=side * 4 * degrees(acos(turn)) - early)
        found.append(at)
    return found[0], found[1]


def is_dark(now: datetime, place: dict | None = None) -> bool:
    """Whether the sun is down. Without a place, the night is from DARK_FROM until DARK_UNTIL."""
    if not place:
        return not DARK_UNTIL <= now.time() < DARK_FROM
    # The day by the sun there, which can be another one than on the person's clock.
    day = (now.astimezone(timezone.utc) + timedelta(minutes=4 * place["lon"])).date()
    times = sun_times(day, place["lat"], place["lon"])
    if isinstance(times, str):
        return times == "Down all day"
    return not times[0] <= now < times[1]


def for_day(day: date, zone: ZoneInfo, place: dict | None = None) -> Sky:
    """What to draw. It's the same all day, so it never causes an extra redraw."""
    start = datetime.combine(day, time(), zone)
    end = datetime.combine(day + timedelta(1), time(), zone)
    first, last = moon_angle(start), moon_angle(end)
    angle = moon_angle(start + (end - start) / 2)
    phase = BETWEEN[int(angle // 90)]
    for quarter, name in QUARTERS.items():
        if (quarter - first) % 360 < (last - first) % 360:  # it gets there today
            phase, angle = name, quarter
    if not place:
        return Sky(phase, round(angle))
    south = place["lat"] < 0
    times = sun_times(day, place["lat"], place["lon"])
    if isinstance(times, str):
        return Sky(phase, round(angle), sun=times, south=south)
    rise, set_ = ((t + timedelta(seconds=30)).astimezone(zone).replace(second=0, microsecond=0, tzinfo=None) for t in times)
    return Sky(phase, round(angle), rise, set_, south=south)
