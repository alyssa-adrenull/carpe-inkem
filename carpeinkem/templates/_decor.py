"""Stickers and washi tape for templates.

Events always come first. Tape gets a strip of its own, above the day, and stickers go where nothing is written. What doesn't fit is left out.
"""
from carpeinkem.decor import MOST, TILTS, lay_tape, sticker

TAPE = 8  # units high, with the space under it


def row_shift(c, v, days, room=None, line_h=0, least=1):
    """How far a row of days moves down for its tape, or 0 if it has none, and the height of a line of events after that.

    With the room for events and the height of a line, the tape never takes a line from them. It gets thinner, then the
    lines move a bit closer together, and if that isn't enough it's left out. With fewer lines than `least`, events are only
    marks at the bottom, and need little room."""
    if not any(v.decor[d].tape for d in days if d in v.decor):
        return 0, line_h
    full, thin = c.u(TAPE), max(4, c.u(4))
    if not line_h:
        return full, line_h
    lines = int(room // line_h)
    if lines < least:
        return next((h for h in (full, thin) if h <= room - c.u(10)), 0), line_h
    spare = int(room - lines * line_h)
    if spare >= thin:
        return min(spare, full), line_h
    closer = int((room - thin) // lines)
    return (thin, closer) if closer >= line_h * .85 and room // closer == lines else (0, line_h)


def tapes(c, v, days, xs, y, high):
    """The tape along the top of a row of days. The same tape on days beside each other is one strip."""
    start = 0
    for i in range(1, len(days) + 1):
        now = v.decor[days[start]].tape if days[start] in v.decor else ""
        if i < len(days) and now == (v.decor[days[i]].tape if days[i] in v.decor else ""):
            continue
        if now:
            lay_tape(c, now, xs[start] + c.u(1), xs[i] - c.u(1), y, max(3, high - c.u(1)))
        start = i


def tape_line(c, v, day, x0, x1, y, high=5):
    """Tape over the line under a heading, centered on y."""
    if day in v.decor and v.decor[day].tape:
        lay_tape(c, v.decor[day].tape, x0, x1, y - c.u(high) / 2, max(4, c.u(high)))


def stickers(c, v, day, right, y, room, size):
    """A day's stickers in a row that ends at `right`, with their middle at y: as many as fit. Returns the width used."""
    names = v.decor[day].stickers if day in v.decor else ()
    px = c.u(size)
    names = names[:max(0, int(room // px))]
    for i, name in enumerate(names):
        one = sticker(name, px, c.palette_name, TILTS[i % MOST])
        c.image.paste(one, (round(right - px * (len(names) - i)), round(y - px / 2)), one)
    return px * len(names)


def stickers_after(c, v, day, left, y, room, size):
    """The same, in a row that starts at `left`."""
    names = v.decor[day].stickers if day in v.decor else ()
    return stickers(c, v, day, left + c.u(size) * min(len(names), int(max(0, room) // c.u(size))), y, room, size)


def beside_number(c, v, day, right, y, room):
    """A day's stickers to the left of a large number, on more lines if they need it, with the middle of it all at y."""
    names = v.decor[day].stickers if day in v.decor else ()
    size = next((n for n in (22, 20, 17, 14) if room >= c.u(n)), 0)
    if not names or not size:
        return
    px = c.u(size)
    across = max(1, min(int(room // px), 2 if len(names) > 2 else 3))
    if across == 1 and len(names) == 3:  # one above the other
        px = min(px, c.u(15))
    names = names[:across * (2 if px > c.u(15) else 3)]
    lines = -(-len(names) // across)
    for i, name in enumerate(names):
        one = sticker(name, px, c.palette_name, TILTS[i % MOST])
        c.image.paste(one, (round(right - px * (across - i % across)), round(y + px * (i // across - lines / 2))), one)


def in_cell(c, v, day, x0, x1, top, bottom, head, head_room, head_right):
    """A day's stickers in a grid: big in the space under its events, or else small beside its number. `top` is where that
    space starts, `head` the middle of the line with the number, and `head_room` the space that ends at `head_right`."""
    names = v.decor[day].stickers if day in v.decor else ()
    if not names:
        return
    wide, high = (x1 - x0 - c.u(4)) / len(names), bottom - top - c.u(2)
    size = min(wide, high, c.u(40))
    if size >= c.u(17):
        size /= c.scale
        stickers(c, v, day, x1 - c.u(2), bottom - c.u(1) - c.u(size) / 2, x1 - x0, size)
    else:  # a bit smaller if that shows more of them
        stickers(c, v, day, head_right, head, head_room, max(13, min(16, head_room / c.scale / len(names))))
