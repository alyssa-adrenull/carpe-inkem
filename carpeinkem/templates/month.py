"""The whole month in a grid, with events in each day."""
from datetime import timedelta

from carpeinkem.languages import say
from carpeinkem.languages.dates import heading, write
from carpeinkem.model import lay_out_row, month_grid
from carpeinkem.palettes import text_on
from carpeinkem.templates._decor import in_cell, row_shift, tapes
from carpeinkem.templates._extras import corner, day_weather, strip


def render(c, v):
    u, m = c.u, c.u(10)
    first = v.today.replace(day=1)
    start, weeks = month_grid(first, v.first_weekday)

    c.text(m, u(8), heading(first, "%B"), 28, "bold")
    c.text(m + c.width(heading(first, "%B "), 28, "bold"), u(8), first.year, 28)
    shown = corner(c, v, m + c.width(heading(first, "%B %Y"), 28, "bold") + u(20), c.w - m, u(6), u(34))

    top, names_h = u(46), u(18)
    col = (c.w - 2 * m) / 7
    xs = [round(m + col * i) for i in range(8)]
    for i in range(7):
        c.text(xs[i] + u(4), top, heading(start + timedelta(i), "%a"), 12, "semibold")
    grid_top = top + names_h
    bottom = c.h - m - (0 if shown else strip(c, v, m, c.w - m, c.h - m))
    row_h = (bottom - grid_top) / weeks
    usual_h, usual_num_h = c.space(15), u(20)

    for w in range(weeks):
        y0, y1 = round(grid_top + row_h * w), round(grid_top + row_h * (w + 1))
        days = [start + timedelta(w * 7 + i) for i in range(7)]
        shift, line_h, tight = row_shift(c, v, days, y1 - y0 - usual_num_h, usual_h, slack=5)
        num_h, mid = usual_num_h - tight, y0 + shift + u(10) - tight / 2  # mid is the middle of the line with the numbers
        for i, day in enumerate(days):
            if c.rounded:
                c.day_box(xs[i], y0, xs[i + 1], y1, day.month != first.month)
            elif day.month != first.month:
                c.shade(xs[i] + 1, y0 + 1, xs[i + 1] - 1, y1 - 1)
        if not c.rounded:
            c.ruled(xs[0], y0, xs[7], y0)
        tapes(c, v, days, xs, y0, shift)
        heads = []  # how far the number reaches, and where the weather starts
        for i, day in enumerate(days):
            if i and not c.rounded:
                c.ruled(xs[i], y0, xs[i], y1, 0)
            label = write(day, "%b %-d") if day.day == 1 and w else str(day.day)
            sky = day_weather(c, v, day, xs[i + 1] - u(5), mid, round(col) - c.width("May 1", 13, "bold") - u(22), 10, low=False)
            if day == v.today:
                width = c.width(label, 13, "bold") + u(12)
                c.rect(xs[i] + u(2), y0 + shift + u(2), xs[i] + u(2) + width, y0 + shift + u(18) - tight, fill=c.highlight, radius=u(3))
                c.text(xs[i] + u(2) + width / 2, mid, label, 13, "bold", text_on(c.highlight), "mm")
            else:
                weight = "semibold" if day.month == first.month else "regular"
                c.text(xs[i] + u(5), mid, label, 13, weight, anchor="lm")
            heads.append((xs[i] + u(8) + c.width(label, 13, "bold") + (u(6) if day == v.today else 0), xs[i + 1] - u(4) - (sky + u(4) if sky else 0)))

        slots = max(1, (y1 - y0 - num_h - shift) // line_h)
        row = lay_out_row(v.grid_events, days, slots)

        def slot_y(s):
            return y0 + shift + num_h + s * line_h

        for e, s, a, b in row.bars:
            c.bar(xs[a] + u(2), slot_y(s), xs[b + 1] - u(2), slot_y(s) + line_h - u(2), e.title, e.calendar, long=b > a)
        for i in range(7):
            for e, s in row.timed[i]:
                x, y = xs[i] + u(3), slot_y(s)
                c.rect(x, y, xs[i + 1] - u(2), y + line_h - u(2), fill=c.paper)
                time, middle = v.time(e.start, short=True), y + line_h / 2 - u(1)
                x, end, fill = c.mark(x, y + u(1), xs[i + 1] - u(2), y + line_h - u(3), c.accent(e.calendar), 2, x + u(5), middle, u(1))
                x += c.emoji(e.calendar, x, middle, 10, fill)
                c.text(x, middle, time, 10, "semibold", fill, "lm")
                x += c.width(time, 10, "semibold") + u(3)
                c.text(x, middle, e.title, 11, fill=fill, anchor="lm", max_px=end - x)
            if row.hidden[i]:
                c.text(xs[i] + u(5), slot_y(slots - 1) + line_h / 2 - u(1), say(f"+{row.hidden[i]} more"), 10, "semibold", anchor="lm")
            used = max([s + 1 for _, s, a, b in row.bars if a <= i <= b] + [s + 1 for _, s in row.timed[i]] + [slots if row.hidden[i] else 0])
            in_cell(c, v, days[i], xs[i], xs[i + 1], slot_y(used), y1, mid, heads[i][1] - heads[i][0], heads[i][1], 14 if tight else 16)
    if not c.rounded:
        c.ruled(xs[0], round(grid_top + row_h * weeks), xs[7], round(grid_top + row_h * weeks))
