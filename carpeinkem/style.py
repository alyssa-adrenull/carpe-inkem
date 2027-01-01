"""How a calendar is drawn, apart from its colors: the boxes and lines around the days, the space between events, and the
shape of an event. One pick counts for the site, what's on the wall and the printed month. Templates get it from the
canvas, and pages from web/_style.html."""
from __future__ import annotations

from dataclasses import dataclass

BOXES = {"square": "Square", "rounded": "Rounded"}
LINES = {"thin": "Thin", "medium": "Medium", "bold": "Bold"}
SPACING = {"compact": "Compact", "medium": "Medium", "roomy": "Roomy"}
EVENTS = {"stripe": "Stripe", "block": "Filled", "dot": "Dot", "outline": "Outline"}
SETTINGS = {"calendar_boxes": BOXES, "calendar_lines": LINES, "calendar_spacing": SPACING, "event_style": EVENTS}


@dataclass(frozen=True)
class Style:
    boxes: str = "square"
    lines: str = "medium"
    spacing: str = "medium"
    events: str = "stripe"
    emoji: tuple[str, ...] = ()  # what goes in front of each calendar's events, or empty


def saved(settings: dict, emoji: list[str]) -> dict:
    """What someone picked, as the fields of a Style."""
    return {k.split("_")[1] if k != "event_style" else "events": settings[k] for k in SETTINGS} | {"emoji": tuple(emoji)}


def classes(settings: dict) -> str:
    """The same for web/_style.html, as classes for whatever holds the days and events."""
    return " ".join(f"{'event' if k == 'event_style' else k.split('_')[1]}-{settings[k]}" for k in SETTINGS)
