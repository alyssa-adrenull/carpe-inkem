"""One column per person, so everyone can see their own day. Set it up with a shared calendar."""
from datetime import timedelta

from carpeinkem.family import AHEAD, Column
from carpeinkem.languages import say
from carpeinkem.languages.dates import heading
from carpeinkem.palettes import text_on
from carpeinkem.templates._decor import stickers_after, tape_line
from carpeinkem.templates._extras import corner, corner_width, strip
from carpeinkem.templates._parts import day_name, when


def today_event(c, v, e, color, x, y, w, bottom):
    """An event of today's, if it fits. Returns the height used, or 0."""
    u = c.u
    if e.is_bar and when(e, v, v.today) == say("All day"):
        if y + u(19) > bottom:
            return 0
        c.bar(x, y, x + w, y + u(19), e.title, e.calendar, 12, color=color, pad=5)
        return u(19) + c.gap(5)
    edge = 0 if c.style.events == "stripe" else u(3)
    left, room = x + u(9) + edge, w - u(9) - 2 * edge
    lines = c.wrap(e.title, 14, "semibold", room, 2)
    h = u(15) + len(lines) * u(17) + (u(14) if e.location else 0)
    if y + h > bottom:
        return 0
    left, _, fill = c.mark(x, y, x + w, y + h, color, 4, left, y + u(7), u(2))
    until = " " + say("to {time}", time=v.time(e.end)) if e.end > e.start and e.end.date() == e.start.date() == v.today else ""
    whole = when(e, v, v.today) + until
    c.text(left, y, whole if c.width(whole, 11) <= room else when(e, v, v.today), 11, fill=fill, max_px=room)
    for i, line in enumerate(lines):
        c.text(left, y + u(14) + i * u(17), line, 14, "semibold", fill)
    if e.location:
        c.text(left, y + u(14) + len(lines) * u(17), e.location, 11, fill=fill, max_px=room)
    return h + c.gap(8)


def column(c, v, one):
    """Fills a canvas with one person's day and what's ahead. Returns whether all of it fit."""
    u, x, y, w, bottom = c.u, 0, 0, c.w, c.h
    color = c.ink if one.everyone else c.theme.accents[one.color % len(c.theme.accents)]
    c.rect(x, y, x + w, y + u(25), fill=color, radius=u(6 if c.rounded else 3))
    c.text(x + u(8), y + u(12.5), one.name, 15, "bold", text_on(color), "lm", w - u(16))
    y += u(33)

    todays = [e for e in one.events if e.on(v.today)]
    ahead, seen = [], set(todays)
    for n in range(1, AHEAD + 1):
        day = v.today + timedelta(n)
        new = [e for e in one.events if e.on(day) and e not in seen]  # a trip is named on its first day only
        seen.update(new)
        if new:
            ahead.append((day, new))

    if not todays and not one.chores:
        c.text(x, y, say("Nothing planned"), 12, max_px=w)
        y += u(22)
    for i, e in enumerate(todays):
        left = len(todays) - i
        used = today_event(c, v, e, color, x, y, w, bottom - (u(16) if left > 1 else 0))
        if not used:
            c.text(x, y, say(f"+{left} more"), 12, "semibold", max_px=w)
            return False
        y += used
    for i, chore in enumerate(one.chores):
        left = len(one.chores) - i
        if y + u(16) * (2 if left > 1 else 1) > bottom:
            if y + u(14) <= bottom:
                c.text(x, y, say(f"+{left} to do"), 12, "semibold", max_px=w)
            return False
        c.rect(x, y + u(1), x + u(12), y + u(13), outline=c.ink, width=u(1), radius=u(2))
        c.text(x + u(18), y, chore, 12, max_px=w - u(18))
        y += u(18)

    y += u(4)
    for n, (day, events) in enumerate(ahead):
        if y + u(40) > bottom:
            return False
        if n == 0:
            c.ruled(x, y, x + w, y, 0)
            y += u(7)
        c.text(x, y, day_name(day, v.today), 11, "semibold", max_px=w)
        y += u(15)
        for i, e in enumerate(events):
            left = len(events) - i
            if y + u(16) * (2 if left > 1 else 1) > bottom:
                if y + u(14) <= bottom:
                    c.text(x, y, say(f"+{left} more"), 11, "semibold", max_px=w)
                return False
            start = "" if e.is_bar else v.time(e.start, short=True) + " "
            c.text(x, y, start + e.title, 12, max_px=w)
            y += u(16)
        y += u(5)
    return True


def render(c, v):
    u, m = c.u, c.u(16)
    title = heading(v.today, "%A, %B %-d")
    size = c.size_for(title, 26, c.w - 2 * m, 12)
    c.text(m, u(29), title, size, "bold", anchor="lm")
    left = m + c.width(title, size, "bold")
    room = c.w - m - left - u(20)  # the stickers take what the weather and the rest leave
    left += stickers_after(c, v, v.today, left + u(8), u(29), room - corner_width(c, v, room), 28)
    shown = corner(c, v, left + u(20), c.w - m, u(9), u(34))
    c.ruled(m, u(50), c.w - m, u(50), 2)
    tape_line(c, v, v.today, m, c.w - m, u(50), 9)
    top, bottom, gap = u(62), c.h - m, u(14)
    if not shown:
        bottom -= strip(c, v, m, c.w - m, bottom)

    # Someone who shares no calendar gets their own day.
    people = [p for p in v.family if p.events or not p.everyone] or [Column(say("You"), tuple(v.on(v.today) + [e for e in v.events if e.first_day > v.today]))]
    fit = max(1, int((c.w - 2 * m + gap) / (u(112) + gap)))
    rows = max(1, min(-(-len(people) // fit), int((bottom - top + gap) / (u(150) + gap))))
    left = len(people) - rows * fit
    if left > 0:
        bottom -= u(18)
        c.text(m, bottom + u(4), say(f"+{left} more {'person' if left == 1 else 'people'}"), 12, "semibold")
        people = people[:rows * fit]
    across = -(-len(people) // rows)
    w, h = (c.w - 2 * m + gap) / across - gap, (bottom - top + gap) / rows - gap
    # Quiet days get bigger text, as long as nobody loses anything to it.
    for bigger in (1.4, 1.2, 1):
        parts = [c.part(int(w), int(h)) for _ in people]
        for part in parts:
            part.scale = c.scale * bigger
        if bigger == 1 or w >= u(112) * bigger:
            fits = [column(part, v, one) for part, one in zip(parts, people)]
            if all(fits):
                break
    for i, part in enumerate(parts):
        x, y = m + i % across * (w + gap), top + i // across * (h + gap)
        if i % across:
            c.ruled(x - gap / 2, y, x - gap / 2, y + h, 0)
        c.place(part, round(x), round(y))
