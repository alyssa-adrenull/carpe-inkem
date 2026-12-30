"""Pieces shared by several templates."""
import calendar
from datetime import timedelta

from carpeinkem.model import week_start
from carpeinkem.palettes import text_on


def mini_month(c, v, x, y, width, day_h=17):
    u = c.u
    first = v.today.replace(day=1)
    start = week_start(first, v.first_weekday)
    weeks = ((first + timedelta(calendar.monthrange(first.year, first.month)[1] - 1)) - start).days // 7 + 1
    step, h = width / 7, u(day_h)
    for i in range(7):
        c.text(x + step * (i + .5), y + h / 2, f"{start + timedelta(i):%a}"[0], 10, "semibold", anchor="mm")
    for n in range(weeks * 7):
        day = start + timedelta(n)
        if day.month != first.month:
            continue
        cx, cy = x + step * (n % 7 + .5), y + h * (n // 7 + 1.5)
        if day == v.today:
            c.rect(cx - u(10), cy - h / 2, cx + u(10), cy + h / 2 - 1, fill=c.highlight, radius=u(3))
            c.text(cx, cy, day.day, 11, "bold", text_on(c.highlight), "mm")
        else:
            c.text(cx, cy, day.day, 11, "bold" if any(not e.quiet for e in v.on(day)) else "regular", anchor="mm")
    return y + h * (weeks + 1)


def day_name(day, today):
    return {0: "Today", 1: "Tomorrow"}.get((day - today).days, f"{day:%A}")


def when(e, v, day):
    """The time to show for an event on one particular day."""
    if e.all_day:
        return "All day"
    if e.first_day < day:
        return "All day" if e.last_day > day else f"to {v.time(e.end)}"
    return v.time(e.start)
