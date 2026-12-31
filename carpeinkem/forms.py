"""Small pieces that every page with a form uses."""
from __future__ import annotations

from contextlib import contextmanager
from zoneinfo import ZoneInfo

from flask import flash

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
