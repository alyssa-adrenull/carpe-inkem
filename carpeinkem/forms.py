"""Small pieces that every page with a form uses."""
from __future__ import annotations

from contextlib import contextmanager
from zoneinfo import ZoneInfo, available_timezones

from flask import flash

# The ones named after a place, for a list to pick from. Any other name still works.
ZONES = sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "posix/", "right/")))
UNKNOWN_ZONE = "That time zone isn't one I know. Use a name like America/New_York."


@contextmanager
def telling():
    """Shows someone what's wrong with what they typed, and carries on after the `with` block."""
    try:
        yield
    except ValueError as error:
        flash(str(error))


def known_zone(name: str) -> bool:
    try:
        ZoneInfo(name)
        return True
    except Exception:  # it raises several kinds
        return False
