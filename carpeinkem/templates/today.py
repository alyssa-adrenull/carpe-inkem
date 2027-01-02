"""Today in large type, with a small month and what is coming up."""
from datetime import timedelta

from carpeinkem.languages import say
from carpeinkem.languages.dates import heading
from carpeinkem.model import month_grid
from carpeinkem.templates._decor import stickers, stickers_after, tape_line
from carpeinkem.templates._extras import Footer, day_weather, strip, today_weather
from carpeinkem.templates._parts import day_name, mini_month, when


def row_height(c, e, size):
    """Of an event, with the space under it."""
    return c.u(size * 2.6 if e.location else size * 1.8) + c.gap(6) - c.u(6)


def event_row(c, v, e, day, x, y, right, size):
    u = c.u
    h = row_height(c, e, size)
    time_w = u(size * 4.6)
    x, right, fill = c.mark(x, y, right, y + u(size * 2.6 if e.location else size * 1.8) - u(6), c.accent(e.calendar), 4, x + u(12), y + u(size * .62), u(3))
    c.text(x, y, when(e, v, day), size * .85, "semibold", fill)
    x += time_w
    x += c.emoji(e.calendar, x, y + u(size * .62), size, fill)
    c.text(x, y, e.title, size, "bold", fill, max_px=right - x)
    if e.location:
        c.text(x, y + u(size * 1.25), e.location, size * .75, fill=fill, max_px=right - x)
    return h


def beside_events(c, v, x, room):
    """The date, the weather and a small month, one under the other. On a short screen, such as a phone
    held sideways, the date gets smaller, and the month is left out where its numbers would touch."""
    u, middle = c.u, x + room / 2
    bottom = c.h - x
    forecast = u(46) if v.weather.get(v.today) else 0
    # At size 130 the weather starts 222 units down, and .87 of a unit higher for each size smaller.
    over = max(0, u(222) + forecast + u(17) * 7 - bottom)
    size = min(c.size_for(str(v.today.day), 130, room, 40, 2), 130 - over / (.87 * c.scale))
    if size >= 80:
        up = 130 - size
        c.text(middle, u(34), heading(v.today, "%A"), 24, "semibold", anchor="mm")
        c.text(middle, u(118 - up * .51), v.today.day, size, "bold", c.strong, "mm")
        c.text(middle, u(200 - up * .87), heading(v.today, "%B %Y"), 18, anchor="mm")
        y, day_h, rows = u(222 - up * .87), 17, 7
    else:
        # The number with the words next to it, as in the desk template.
        tight = room < u(130)
        big = 40 if tight else 60
        number = c.width(str(v.today.day), big, "bold") + u(10)
        words = room - number
        c.text(x, u(38), v.today.day, big, "bold", c.strong, "lm")
        for at, line, most, weight in ((27, heading(v.today, "%a") if tight else heading(v.today, "%A"), 20, "bold"),
                                       (49, heading(v.today, "%b") if tight else heading(v.today, "%b %Y"), 14, "regular")):
            c.text(x + number, u(at), line, c.size_for(line, most, words, 9), weight, anchor="lm", max_px=words)
        y, rows = u(68), month_grid(v.today.replace(day=1), v.first_weekday)[1] + 1
        day_h = min(17, (bottom - y - forecast) / rows / c.scale)
    used = today_weather(c, v, x, y, room)
    y += used + u(10) if used else 0
    if day_h >= 13 and room >= u(15) * 7:
        mini = bottom - u(day_h) * rows
        mini_month(c, v, x, mini, room, day_h)
        bottom = mini - u(12)
    # Today's stickers come before the countdowns and the pun.
    names = v.decor[v.today].stickers if v.today in v.decor else ()
    size = min(44, room / max(1, len(names)) / c.scale, (bottom - y) / c.scale - 4)
    if names and size >= 20:
        wide = u(size) * len(names)
        stickers(c, v, v.today, middle + wide / 2, y + u(size) / 2, wide, size)
        y += u(size) + u(6)
    footer = Footer(c, v, room).fit(bottom - y)
    footer.draw(x, y + footer.height())


def render(c, v):
    u, m = c.u, c.u(18)
    if c.w >= c.h:
        side = round(min(max(c.w * .32, u(200)), c.w * .4))
        beside_events(c, v, m, side - 2 * m)
        c.ruled(side, m, side, c.h - m)
        x, y = side + m, m
    else:
        size = c.size_for(str(v.today.day), 130, c.w * .5 - m - u(12), 40, 2)
        c.text(m, u(88), v.today.day, size, "bold", c.strong, "lm")
        c.text(m, u(160), heading(v.today, "%A"), 24, "semibold")
        mini_month(c, v, c.w * .5, m, c.w * .5 - m, 21)
        c.text(c.w * .75, u(176), heading(v.today, "%B %Y"), 14, anchor="mm")
        named = m + c.width(heading(v.today, "%A"), 24, "semibold") + u(10)
        stickers_after(c, v, v.today, named, u(176), c.w * .75 - c.width(heading(v.today, "%B %Y"), 14) / 2 - u(6) - named, 28)
        c.ruled(m, u(202), c.w - m, u(202))
        x, y = m, u(218)
        used = today_weather(c, v, x, y - u(6), c.w - 2 * m)
        y += used + u(8) if used else 0
    right, bottom = c.w - m, c.h - m
    if c.w < c.h:
        bottom -= strip(c, v, m, right, bottom)

    tape_line(c, v, v.today, x, right, m / 2, 8)
    todays = v.on(v.today)
    # Today gets most of the space; the days ahead get at least a few lines.
    limit = bottom - (u(110) if any(v.on(v.today + timedelta(i)) for i in range(1, 8)) else 0)
    if not todays:
        c.text(x, y, say("Nothing planned today"), 20, "semibold")
        y += u(40)
    for i, e in enumerate(todays):
        need = row_height(c, e, 20)
        left = len(todays) - i
        if y + need + (u(18) if left > 1 else 0) > limit:
            c.text(x + u(12), y, say(f"+{left} more today"), 14, "semibold")
            y += u(24)
            break
        y += event_row(c, v, e, v.today, x, y, right, 20)

    y += u(4)
    line_h = c.space(20)
    for n in range(1, 8):
        day = v.today + timedelta(n)
        events = v.on(day)
        if not events or y + u(48) > bottom:
            continue
        c.ruled(x, y, right, y, 0)
        c.text(x, y + u(8), day_name(day, v.today), 14, "bold")
        sky, named = day_weather(c, v, day, right, y + u(17), (right - x) // 2, 12), x + c.width(day_name(day, v.today), 14, "bold") + u(8)
        stickers_after(c, v, day, named, y + u(17), right - sky - u(8) - named, 18)
        tape_line(c, v, day, x, right, y)
        y += u(28)
        for i, e in enumerate(events):
            left = len(events) - i
            if y + line_h * (2 if left > 1 else 1) > bottom:
                c.text(x + u(10), y, say(f"+{left} more"), 13, "semibold")
                y += line_h
                break
            at, end, fill = c.mark(x, y + u(1), right, y + u(15), c.accent(e.calendar), 3, x + u(10), y + u(8), u(1))
            c.text(at, y, when(e, v, day), 13, "semibold", fill)
            at += u(70)
            at += c.emoji(e.calendar, at, y + u(8), 13, fill)
            c.text(at, y, e.title, 13, fill=fill, max_px=end - at)
            y += line_h
        y += u(4)
