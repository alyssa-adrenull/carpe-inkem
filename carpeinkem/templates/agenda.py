"""A plain list of what is coming up, day by day."""
from datetime import timedelta

from carpeinkem.languages import say
from carpeinkem.languages.dates import heading, write
from carpeinkem.templates._decor import stickers_after, tape_line
from carpeinkem.templates._extras import corner, corner_width, day_weather, strip
from carpeinkem.templates._parts import day_name, when


def render(c, v):
    u, m = c.u, c.u(16)
    title = heading(v.today, "%A, %B %-d")
    c.text(m, u(12), title, 26, "bold")
    left = m + c.width(title, 26, "bold")
    room = c.w - m - left - u(20)  # the stickers take what the weather and the rest leave
    put = stickers_after(c, v, v.today, left + u(8), u(28), room - corner_width(c, v, room), 28)
    left += put
    shown = corner(c, v, left + u(20), c.w - m, u(9), u(34))
    c.ruled(m, u(50), c.w - m, u(50), 2)
    tape_line(c, v, v.today, m, c.w - m, u(50), 9)

    n_cols = max(1, round(c.w / c.scale / 400))
    gap = u(24)
    col_w = (c.w - 2 * m - gap * (n_cols - 1)) / n_cols
    top, bottom = u(62), c.h - m
    if not shown:
        bottom -= strip(c, v, m, c.w - m, bottom)
    col, y = 0, top
    head_h, line_h = u(24), c.space(21)

    days = [v.today + timedelta(i) for i in range(int(v.options.get("days", 14)))]
    days = [(d, v.on(d)) for d in days]
    days = [(d, es) for d, es in days if es]
    if not days:
        c.text(m, top, say("Nothing coming up"), 18, "semibold")
    for day, events in days:
        named = True
        for e in events:
            if y + (head_h if named else 0) + line_h > bottom:
                col, y, named = col + 1, top, True
                if col == n_cols:
                    return
            x = round(m + col * (col_w + gap))
            if named:
                c.text(x, y, day_name(day, v.today), 15, "bold", c.strong if day == v.today else None)
                label = write(day, "%b %-d")
                c.text(x + col_w, y, label, 13, anchor="ra")
                used = c.width(label, 13) + u(12)
                room = round(col_w) - used - c.width(day_name(day, v.today), 15, "bold") - u(12)
                sky = day_weather(c, v, day, x + round(col_w) - used, y + u(9), room, 12)
                c.ruled(x, y + u(20), round(x + col_w), y + u(20), 0)
                if day != v.today or not put:  # today's are at the top, if they fit there
                    stickers_after(c, v, day, x + c.width(day_name(day, v.today), 15, "bold") + u(8), y + u(9), room - sky, 18)
                if day != v.today:
                    tape_line(c, v, day, x, round(x + col_w), y + u(21), 6)
                y += head_h
                named = False
            at, end, fill = c.mark(x, y + u(1), x + round(col_w), y + u(16), c.accent(e.calendar), 3, x + u(9), y + u(8.5), u(1))
            c.text(at, y, when(e, v, day), 13, "semibold", fill)
            at += u(69)
            at += c.emoji(e.calendar, at, y + u(8.5), 14, fill)
            c.text(at, y, e.title, 14, fill=fill, max_px=end - at)
            y += line_h
        y += c.gap(8)
