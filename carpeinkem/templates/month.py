"""The whole month in a grid, with events in each day."""
import calendar
from datetime import timedelta

from carpeinkem.model import lay_out_row, week_start
from carpeinkem.palettes import text_on
from carpeinkem.templates._extras import corner, day_weather, strip


def render(c, v):
    u, m = c.u, c.u(10)
    first = v.today.replace(day=1)
    last = first.replace(day=calendar.monthrange(first.year, first.month)[1])
    start = week_start(first, v.first_weekday)
    weeks = (last - start).days // 7 + 1

    c.text(m, u(8), f"{first:%B}", 28, "bold")
    c.text(m + c.width(f"{first:%B} ", 28, "bold"), u(8), first.year, 28)
    shown = corner(c, v, m + c.width(f"{first:%B} {first.year}", 28, "bold") + u(20), c.w - m, u(6), u(34))

    top, names_h = u(46), u(18)
    col = (c.w - 2 * m) / 7
    xs = [round(m + col * i) for i in range(8)]
    for i in range(7):
        c.text(xs[i] + u(4), top, f"{start + timedelta(i):%a}", 12, "semibold")
    grid_top = top + names_h
    bottom = c.h - m - (0 if shown else strip(c, v, m, c.w - m, c.h - m))
    row_h = (bottom - grid_top) / weeks
    line_h, num_h = u(15), u(20)

    for w in range(weeks):
        y0, y1 = round(grid_top + row_h * w), round(grid_top + row_h * (w + 1))
        days = [start + timedelta(w * 7 + i) for i in range(7)]
        for i, day in enumerate(days):
            if day.month != first.month:
                c.shade(xs[i] + 1, y0 + 1, xs[i + 1] - 1, y1 - 1)
        c.line(xs[0], y0, xs[7], y0, width=u(1))
        for i, day in enumerate(days):
            if i:
                c.line(xs[i], y0, xs[i], y1)
            label = f"{day:%b} {day.day}" if day.day == 1 and w else str(day.day)
            day_weather(c, v, day, xs[i + 1] - u(5), y0 + u(10), round(col) - c.width("May 1", 13, "bold") - u(22), 10, low=False)
            if day == v.today:
                width = c.width(label, 13, "bold") + u(12)
                c.rect(xs[i] + u(2), y0 + u(2), xs[i] + u(2) + width, y0 + u(18), fill=c.highlight, radius=u(3))
                c.text(xs[i] + u(2) + width / 2, y0 + u(10), label, 13, "bold", text_on(c.highlight), "mm")
            else:
                weight = "semibold" if day.month == first.month else "regular"
                c.text(xs[i] + u(5), y0 + u(10), label, 13, weight, anchor="lm")

        slots = max(1, (y1 - y0 - num_h) // line_h)
        row = lay_out_row(v.grid_events, days, slots)

        def slot_y(s):
            return y0 + num_h + s * line_h

        for e, s, a, b in row.bars:
            c.bar(xs[a] + u(2), slot_y(s), xs[b + 1] - u(2), slot_y(s) + line_h - u(2), e.title, e.calendar)
        for i in range(7):
            for e, s in row.timed[i]:
                x, y = xs[i] + u(3), slot_y(s)
                c.rect(x, y, xs[i + 1] - u(2), y + line_h - u(2), fill=c.paper)
                c.rect(x, y + u(1), x + u(2), y + line_h - u(3), fill=c.accent(e.calendar))
                time = v.time(e.start, short=True)
                x += u(5)
                c.text(x, y + line_h / 2 - u(1), time, 10, "semibold", anchor="lm")
                x += c.width(time, 10, "semibold") + u(3)
                c.text(x, y + line_h / 2 - u(1), e.title, 11, anchor="lm", max_px=xs[i + 1] - x - u(2))
            if row.hidden[i]:
                c.text(xs[i] + u(5), slot_y(slots - 1) + line_h / 2 - u(1), f"+{row.hidden[i]} more", 10, "semibold", anchor="lm")
    c.line(xs[0], round(grid_top + row_h * weeks), xs[7], round(grid_top + row_h * weeks), width=u(1))
