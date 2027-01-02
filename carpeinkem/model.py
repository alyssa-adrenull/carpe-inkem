from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta


@dataclass(frozen=True)
class Event:
    """One event, already converted to the calendar's local time (naive datetimes).

    `end` is exclusive, so an all-day event on the 5th ends at 00:00 on the 6th.
    `calendar` is the position of the source it came from, used to pick a color. The last one, -1, is for holidays.
    `quiet` events, such as daily medication, are left out of month grids so they don't fill every day.
    `overnight` ones, such as night shifts, only show on the day they start, though they end the next one.
    `trip` is what a travel time for it is saved under, or empty if it can't have one. See trips.py.
    `private` ones were marked that way in the calendar they're from. They show as usual, but never come up again later.
    """

    title: str
    start: datetime
    end: datetime
    all_day: bool = False
    location: str = ""
    calendar: int = 0
    quiet: bool = False
    private: bool = False
    overnight: bool = False
    trip: str = field(default="", compare=False)

    @property
    def first_day(self) -> date:
        return self.start.date()

    @property
    def last_day(self) -> date:
        if self.end <= self.start or self.overnight:
            return self.first_day
        return (self.end - timedelta(microseconds=1)).date()

    @property
    def is_bar(self) -> bool:
        """True for events drawn as a bar across whole days."""
        return self.all_day or self.first_day != self.last_day

    def on(self, day: date) -> bool:
        return self.first_day <= day <= self.last_day


def sort_events(events) -> list[Event]:
    return sorted(events, key=lambda e: (not e.is_bar, e.start, e.end, e.title, e.calendar))


def week_start(day: date, first_weekday: int) -> date:
    """first_weekday: 0 is Monday, 6 is Sunday."""
    return day - timedelta(days=(day.weekday() - first_weekday) % 7)


def month_grid(day: date, first_weekday: int) -> tuple[date, int]:
    """The first day to show in a grid of the month `day` is in, and how many weeks it takes."""
    first = day.replace(day=1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    start = week_start(first, first_weekday)
    return start, (last - start).days // 7 + 1


@dataclass
class Row:
    """Where each event goes when a run of days is drawn as side-by-side cells."""

    bars: list[tuple[Event, int, int, int]]  # event, slot, first column, last column
    timed: list[list[tuple[Event, int]]]  # per column: event, slot
    hidden: list[int]  # per column: how many events did not fit


def lay_out_row(events: list[Event], days: list[date], slots: int) -> Row:
    n = len(days)
    taken: list[set[int]] = [set() for _ in days]
    bars = []
    spans = [e for e in events if e.is_bar and e.first_day <= days[-1] and e.last_day >= days[0]]
    # Longest first within a day keeps the bars tidy.
    for e in sorted(spans, key=lambda e: (max(e.first_day, days[0]), -(e.end - e.start), e.title)):
        a = max(0, (e.first_day - days[0]).days)
        b = min(n - 1, (e.last_day - days[0]).days)
        slot = 0
        while any(slot in taken[c] for c in range(a, b + 1)):
            slot += 1
        for c in range(a, b + 1):
            taken[c].add(slot)
        bars.append((e, slot, a, b))
    timed = []
    for c, day in enumerate(days):
        col = []
        slot = 0
        for e in sort_events(x for x in events if not x.is_bar and x.on(day)):
            while slot in taken[c]:
                slot += 1
            taken[c].add(slot)
            col.append((e, slot))
        timed.append(col)
    # A column that overflows gives up its last slot to a "+2 more" note.
    limit = [slots if max(t, default=-1) < slots else slots - 1 for t in taken]
    hidden = [0] * n
    shown_bars = []
    for bar in bars:
        _, slot, a, b = bar
        if all(slot < limit[c] for c in range(a, b + 1)):
            shown_bars.append(bar)
        else:
            for c in range(a, b + 1):
                hidden[c] += 1
    shown_timed = []
    for c, col in enumerate(timed):
        shown_timed.append([x for x in col if x[1] < limit[c]])
        hidden[c] += len(col) - len(shown_timed[c])
    return Row(shown_bars, shown_timed, hidden)
