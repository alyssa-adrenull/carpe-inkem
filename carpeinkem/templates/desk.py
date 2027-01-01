"""The month, today beside it, and this week along the bottom."""
from datetime import timedelta

from carpeinkem.model import lay_out_row, month_grid
from carpeinkem.palettes import text_on
from carpeinkem.templates._decor import in_cell, row_shift, stickers, tapes
from carpeinkem.templates._extras import Footer, day_weather, today_weather
from carpeinkem.templates._parts import week_days, when


def month(c, v, x0, y0, x1, y1):
    """Month grid. Events show as titles where there is room, otherwise as marks."""
    u = c.u
    first = v.today.replace(day=1)
    start, weeks = month_grid(first, v.first_weekday)
    c.text(x0, y0, f"{first:%B}", 26, "bold")
    c.text(x0 + c.width(f"{first:%B} ", 26, "bold"), y0, first.year, 26)
    names = y0 + u(35)
    top = names + u(17)
    col, row_h = (x1 - x0) / 7, (y1 - top) / weeks
    xs = [round(x0 + col * i) for i in range(8)]
    for i in range(7):
        c.text(xs[i] + u(4), names, f"{start + timedelta(i):%a}", 11, "semibold")
    usual_h, usual_num_h = u(13), u(19)
    for w in range(weeks):
        a, b = round(top + row_h * w), round(top + row_h * (w + 1))
        days = [start + timedelta(w * 7 + i) for i in range(7)]
        c.line(x0, a, x1, a, width=u(1))
        inside = [d for d in days if d.month == first.month]
        offset = days.index(inside[0])
        shift, line_h, tight = row_shift(c, v, inside, b - a - usual_num_h - u(1), usual_h, 2, 4)
        tapes(c, v, inside, xs[offset:], a, shift)
        num_h = usual_num_h - tight
        top_y, a = a, a + shift
        mid = a + u(10.5) - tight / 2  # of the line with the numbers
        heads = {}
        for i, day in enumerate(days):
            if day.month != first.month:
                c.shade(xs[i] + 1, top_y + u(1) + 1, xs[i + 1] - 1, b - 1)
                continue
            heads[day] = xs[i + 1] - xs[i] - c.width(str(day.day), 13, "bold") - u(16)
            if day == v.today:
                width = c.width(str(day.day), 13, "bold") + u(10)
                c.rect(xs[i] + u(2), mid - u(7.5) + tight / 2, xs[i] + u(2) + width, mid + u(7.5) - tight / 2, fill=c.highlight, radius=u(3))
                c.text(xs[i] + u(2) + width / 2, mid, day.day, 13, "bold", text_on(c.highlight), "mm")
            else:
                c.text(xs[i] + u(5), mid, day.day, 13, "semibold", anchor="lm")
        slots = int((b - a - num_h - u(1)) // line_h)
        if slots < 2:
            # Too tight for words: one mark per event beside the number.
            for i, day in enumerate(days):
                if day in inside:
                    for k, e in enumerate([e for e in v.on(day) if not e.quiet][:4]):
                        x = xs[i] + u(4) + k * u(8)
                        c.rect(x, b - u(9), x + u(5), b - u(4), fill=c.accent(e.calendar))
                    in_cell(c, v, day, xs[i], xs[i + 1], a + num_h, b - (u(10) if v.on(day) else 0), mid, heads[day], xs[i + 1] - u(3), 14 if tight else 16)
            continue
        row = lay_out_row(v.grid_events, inside, slots)
        for e, s, p, q in row.bars:
            y = a + num_h + s * line_h
            c.bar(xs[p + offset] + u(2), y, xs[q + offset + 1] - u(2), y + line_h - u(2), e.title, e.calendar, 9)
        for i in range(len(inside)):
            x = xs[i + offset]
            for e, s in row.timed[i]:
                y = a + num_h + s * line_h
                c.rect(x + u(3), y + u(1), x + u(5), y + line_h - u(2), fill=c.accent(e.calendar))
                c.text(x + u(8), y + line_h / 2, e.title, 9.5, anchor="lm", max_px=xs[i + offset + 1] - x - u(10))
            if row.hidden[i]:
                c.text(x + u(4), a + num_h + (slots - .5) * line_h, f"+{row.hidden[i]} more", 9, "semibold", anchor="lm")
            used = max([s + 1 for _, s, p, q in row.bars if p <= i <= q] + [s + 1 for _, s in row.timed[i]] + [slots if row.hidden[i] else 0])
            in_cell(c, v, inside[i], x, xs[i + offset + 1], a + num_h + used * line_h, b, mid, heads[inside[i]], xs[i + offset + 1] - u(3), 14 if tight else 16)
    c.line(x0, y1, x1, y1, width=u(1))


def today(c, v, x0, y0, x1, y1):
    u = c.u
    number = c.width(str(v.today.day), 72, "bold")
    c.text(x0, y0 + u(28), v.today.day, 72, "bold", c.strong, "lm")
    c.text(x0 + number + u(12), y0 + u(12), "Today", 13, anchor="lm")
    stickers(c, v, v.today, x1, y0 + u(12), x1 - x0 - number - u(18) - c.width("Today", 13), 24)
    room = x1 - x0 - number - u(12)
    size = c.size_for(f"{v.today:%A}", 20, room, 10)
    c.text(x0 + number + u(12), y0 + u(35), f"{v.today:%A}", size, "bold", anchor="lm", max_px=room)
    y = y0 + u(66)
    c.line(x0, y, x1, y, width=u(2))
    y += u(9)
    used = today_weather(c, v, x0, y - u(2), x1 - x0)
    y += used + u(8) if used else 0
    events = v.on(v.today)
    titles = [c.wrap(e.title, 15, "bold", x1 - x0 - u(10), 2) for e in events]
    # Whatever the events leave free is for the countdowns and the pun.
    needed = sum(u(18) * len(lines) + u(24) for lines in titles) or u(26)
    footer = Footer(c, v, x1 - x0).fit(y1 - y - needed)
    footer.draw(x0, y1)
    y1 -= footer.height()
    if not events:
        c.text(x0, y, "Nothing planned", 15, "semibold")
    for i, (e, lines) in enumerate(zip(events, titles)):
        detail = when(e, v, v.today) + (f", {e.location}" if e.location else "")
        h = u(18) * len(lines) + u(16)
        left = len(events) - i
        if y + h + (u(18) if left > 1 else 0) > y1:
            c.text(x0, y, f"+{left} more", 13, "semibold")
            return
        c.rect(x0, y + u(1), x0 + u(4), y + h - u(1), fill=c.accent(e.calendar))
        for k, line in enumerate(lines):
            c.text(x0 + u(10), y + k * u(18), line, 15, "bold")
        c.text(x0 + u(10), y + len(lines) * u(18), detail, 12, max_px=x1 - x0 - u(10))
        y += h + u(8)


def week(c, v, x0, y0, x1, y1):
    u = c.u
    days = week_days(v)
    col = (x1 - x0) / 7
    xs = [round(x0 + col * i) for i in range(8)]
    head = u(23)
    names = [f"{day:%a} {day.day}" for day in days]
    room = min(xs[i + 1] - xs[i] - c.width(name, 13, "bold") for i, name in enumerate(names)) - u(16)
    for i, day in enumerate(days):
        fill = {}
        if day == v.today:
            c.rect(xs[i], y0, xs[i + 1], y0 + head, fill=c.highlight)
            fill = {"fill": text_on(c.highlight)}
        c.text(xs[i] + u(6), y0 + head / 2, names[i], 13, "bold", anchor="lm", **fill)
        day_weather(c, v, day, xs[i + 1] - u(5), y0 + head / 2, room, 10.5, low=False, **fill)
    c.rect(x0, y0, x1, y1, outline=c.ink, width=u(1))
    c.line(x0, y0 + head, x1, y0 + head, width=u(1))
    for x in xs[1:-1]:
        c.line(x, y0, x, y1, width=u(1))
    shift, *_ = row_shift(c, v, days)
    tapes(c, v, days, xs, y0 + head + u(1), shift)
    line_h, top = u(15), y0 + head + shift + u(4)
    bars = lay_out_row([e for e in v.events if e.is_bar], days, max(1, (y1 - top) // line_h - 2))
    for e, s, a, b in bars.bars:
        c.bar(xs[a] + u(3), top + s * line_h, xs[b + 1] - u(3), top + (s + 1) * line_h - u(2), e.title, e.calendar, 10)
    tops = [top + line_h * max([s + 1 for _, s, a, b in bars.bars if a <= i <= b], default=0) for i in range(7)]
    timed = [[e for e in v.on(day) if not e.is_bar] for day in days]

    # With room to spare, each time gets its own line above the title.
    def stacked(e, room):
        return c.wrap(e.title, 12, "regular", room, 3)

    gap = u(5)
    roomy = all(
        tops[i] + sum((1 + len(stacked(e, xs[i + 1] - xs[i] - u(13)))) * line_h + gap for e in timed[i])
        + (line_h if bars.hidden[i] else 0) <= y1
        for i in range(7)
    )
    for i in range(7):
        x, y, room = xs[i] + u(5), tops[i], xs[i + 1] - xs[i] - u(13)
        left = bars.hidden[i]
        for k, e in enumerate(timed[i]):
            if roomy:
                lines = stacked(e, room)
                c.rect(x, y + u(1), x + u(3), y + (1 + len(lines)) * line_h - u(1), fill=c.accent(e.calendar))
                c.text(x + u(8), y + line_h / 2, v.time(e.start), 11, "bold", anchor="lm")
                for n, line in enumerate(lines):
                    c.text(x + u(8), y + (n + 1.5) * line_h, line, 12, anchor="lm")
                y += (1 + len(lines)) * line_h + gap
                continue
            remaining = len(timed[i]) - k + bars.hidden[i]
            if y + line_h * (2 if remaining > 1 else 1) > y1:
                left = remaining
                break
            time = v.time(e.start, short=True)
            indent = c.width(time + " ", 11, "bold") + u(8)
            c.rect(x, y + u(1), x + u(3), y + line_h - u(2), fill=c.accent(e.calendar))
            c.text(x + u(8), y + line_h / 2, time, 11, "bold", anchor="lm")
            c.text(x + indent, y + line_h / 2, e.title, 11, anchor="lm", max_px=room + u(8) - indent)
            y += line_h
        if left:
            c.text(x, y + line_h / 2, f"+{left} more", 11, "semibold", anchor="lm")
        else:
            in_cell(c, v, days[i], xs[i], xs[i + 1], y, y1, 0, 0, 0)


def render(c, v):
    u, m = c.u, c.u(14)
    if c.w >= c.h:
        # On a small wide screen the week gets a little less, so the month stays readable.
        split = round(c.h * (.68 if c.w / c.h < 1.5 else .7))
        side = round(c.w * (.68 if c.w / c.h < 1.5 else .66))
    else:
        split, side = round(c.h * .62), round(c.w * .62)
    month(c, v, m, m, side - u(8), split - u(8))
    today(c, v, side + u(10), m, c.w - m, split - u(8))
    week(c, v, m, split + u(4), c.w - m, c.h - m)
