"""Templates. Each one is a file with a `render(canvas, view)` function.

Built-in templates live beside this file. Your own go in any folder you name
with `template_dir` in the config, and one with the same name replaces a built-in.
"""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path

from ..decor import Day
from ..model import Event, sort_events
from ..weather import Weather

BUILT_IN = Path(__file__).parent


def clock_words(t: datetime | time, clock: int, short: bool = False) -> str:
    """A time as 3:30 pm, 15:30 on a 24-hour clock, or 3:30p where room is tight."""
    if clock == 24:
        return f"{t:%H:%M}"
    hour = t.hour % 12 or 12
    minutes = "" if t.minute == 0 else f":{t.minute:02}"
    half = "a" if t.hour < 12 else "p"
    return f"{hour}{minutes}{half}" if short else f"{hour}{minutes} {half}m"


@dataclass
class View:
    """What a template gets to draw. It has no clock on purpose: a picture that
    changed every minute would make the screen redraw every minute."""

    today: date
    events: list[Event]
    first_weekday: int = 6
    clock: int = 12
    options: dict = field(default_factory=dict)
    weather: dict[date, Weather] = field(default_factory=dict)  # empty when it's off, as are the next two
    countdowns: list[tuple[str, int]] = field(default_factory=list)  # big days and how many days away, soonest first
    pun: str = ""
    family: tuple = ()  # a Column from family.py for everyone and then each person, only for the family template
    decor: dict[date, Day] = field(default_factory=dict)  # stickers and tape, see decor.py

    def on(self, day: date) -> list[Event]:
        return sort_events(e for e in self.events if e.on(day))

    @property
    def grid_events(self) -> list[Event]:
        """What belongs in a month grid: everything except quiet events."""
        return [e for e in self.events if not e.quiet]

    def time(self, t, short: bool = False) -> str:
        return clock_words(t, self.clock, short)


def available(extra: Path | None = None) -> dict[str, Path]:
    found = {}
    for folder in filter(None, (BUILT_IN, extra)):
        for path in sorted(folder.glob("*.py")):
            if not path.stem.startswith("_"):
                found[path.stem] = path
    return found


def load(name: str, extra: Path | None = None):
    found = available(extra)
    if name not in found:
        raise ValueError(f"No template called {name!r}. Available: {', '.join(found)}")
    # Built-ins keep their package name so their relative imports work.
    module_name = f"carpeinkem.templates.{name}" if found[name].parent == BUILT_IN else f"carpeinkem_custom_{name}"
    spec = importlib.util.spec_from_file_location(module_name, found[name])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "render", None)):
        raise ValueError(f"{found[name]} has no render(canvas, view) function")
    return module

