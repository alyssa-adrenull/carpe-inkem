"""Pieces shared by several templates."""
from datetime import timedelta

from carpeinkem.languages import say
from carpeinkem.languages.dates import heading
from carpeinkem.model import month_grid, week_start
from carpeinkem.palettes import text_on


def mini_month(c, v, x, y, width, day_h=17):
    u = c.u
    first = v.today.replace(day=1)
    start, weeks = month_grid(first, v.first_weekday)
    step, h = width / 7, u(day_h)
    for i in range(7):
        c.text(x + step * (i + .5), y + h / 2, heading(start + timedelta(i), "%a")[0], 10, "semibold", anchor="mm")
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


def week_days(v):
    """The seven days of a week view. The `rolling` option starts it today instead of at the start of the week."""
    first = v.today if v.options.get("rolling") else week_start(v.today, v.first_weekday)
    return [first + timedelta(i) for i in range(7)]


def day_name(day, today):
    return {0: say("Today"), 1: say("Tomorrow")}.get((day - today).days, heading(day, "%A"))


def when(e, v, day):
    """The time to show for an event on one particular day."""
    if e.all_day:
        return say("All day")
    if e.first_day < day:
        return say("All day") if e.last_day > day else say("to {time}", time=v.time(e.end))
    return v.time(e.start)
