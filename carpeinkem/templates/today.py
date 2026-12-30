"""Today in large type, with a small month and what is coming up."""
from datetime import timedelta

from carpeinkem.templates._extras import Footer, day_weather, strip, today_weather
from carpeinkem.templates._parts import day_name, mini_month, when


def event_row(c, v, e, day, x, y, right, size):
    u = c.u
    h = u(size * 2.6 if e.location else size * 1.8)
    time_w = u(size * 4.6)
    c.rect(x, y, x + u(4), y + h - u(6), fill=c.accent(e.calendar))
    c.text(x + u(12), y, when(e, v, day), size * .85, "semibold")
    c.text(x + u(12) + time_w, y, e.title, size, "bold", max_px=right - x - u(12) - time_w)
    if e.location:
        c.text(x + u(12) + time_w, y + u(size * 1.25), e.location, size * .75, max_px=right - x - u(12) - time_w)
    return h


def render(c, v):
    u, m = c.u, c.u(18)
    if c.w >= c.h:
        side = round(c.w * .32)
        c.text(side / 2, u(34), f"{v.today:%A}", 24, "semibold", anchor="mm")
        c.text(side / 2, u(118), v.today.day, 130, "bold", c.strong, "mm")
        c.text(side / 2, u(200), f"{v.today:%B %Y}", 18, anchor="mm")
        mini = c.h - u(17) * 7 - m
        mini_month(c, v, m, mini, side - 2 * m)
        y = u(222)
        used = today_weather(c, v, m, y, side - 2 * m)
        y += used + u(10) if used else 0
        footer = Footer(c, v, side - 2 * m).fit(mini - u(12) - y)
        footer.draw(m, y + footer.height())
        c.line(side, m, side, c.h - m, width=u(1))
        x, y = side + m, m
    else:
        c.text(m, u(88), v.today.day, 130, "bold", c.strong, "lm")
        c.text(m, u(160), f"{v.today:%A}", 24, "semibold")
        mini_month(c, v, c.w * .5, m, c.w * .5 - m, 21)
        c.text(c.w * .75, u(176), f"{v.today:%B %Y}", 14, anchor="mm")
        c.line(m, u(202), c.w - m, u(202), width=u(1))
        x, y = m, u(218)
        used = today_weather(c, v, x, y - u(6), c.w - 2 * m)
        y += used + u(8) if used else 0
    right, bottom = c.w - m, c.h - m
    if c.w < c.h:
        bottom -= strip(c, v, m, right, bottom)

    todays = v.on(v.today)
    # Today gets most of the space; the days ahead get at least a few lines.
    limit = bottom - (u(110) if any(v.on(v.today + timedelta(i)) for i in range(1, 8)) else 0)
    if not todays:
        c.text(x, y, "Nothing planned today", 20, "semibold")
        y += u(40)
    for i, e in enumerate(todays):
        need = u(20 * (2.6 if e.location else 1.8))
        left = len(todays) - i
        if y + need + (u(18) if left > 1 else 0) > limit:
            c.text(x + u(12), y, f"+{left} more today", 14, "semibold")
            y += u(24)
            break
        y += event_row(c, v, e, v.today, x, y, right, 20)

    y += u(4)
    for n in range(1, 8):
        day = v.today + timedelta(n)
        events = v.on(day)
        if not events or y + u(48) > bottom:
            continue
        c.line(x, y, right, y)
        c.text(x, y + u(8), day_name(day, v.today), 14, "bold")
        day_weather(c, v, day, right, y + u(17), (right - x) // 2, 12)
        y += u(28)
        for i, e in enumerate(events):
            left = len(events) - i
            if y + u(20) * (2 if left > 1 else 1) > bottom:
                c.text(x + u(10), y, f"+{left} more", 13, "semibold")
                y += u(20)
                break
            c.rect(x, y + u(1), x + u(3), y + u(15), fill=c.accent(e.calendar))
            c.text(x + u(10), y, when(e, v, day), 13, "semibold")
            c.text(x + u(80), y, e.title, 13, max_px=right - x - u(80))
            y += u(20)
        y += u(4)
