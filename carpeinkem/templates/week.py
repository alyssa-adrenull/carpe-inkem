"""Seven days side by side on an hour timeline, showing busy and free time."""
from datetime import datetime, time, timedelta

from carpeinkem.languages import say
from carpeinkem.languages.dates import heading
from carpeinkem.model import lay_out_row
from carpeinkem.palettes import text_on
from carpeinkem.templates._decor import beside_number, row_shift, tapes
from carpeinkem.templates._extras import day_weather, icon, strip
from carpeinkem.templates._parts import week_days


def columns(events):
    """Give overlapping events their own column. Yields event, column, column count."""
    groups, group, busy_until = [], [], None
    for e in sorted(events, key=lambda e: (e.start, -(e.end - e.start))):
        if group and e.start >= busy_until:
            groups.append(group)
            group, busy_until = [], None
        group.append(e)
        end = max(e.end, e.start + timedelta(minutes=30))
        busy_until = max(busy_until or end, end)
    if group:
        groups.append(group)
    for group in groups:
        ends, placed = [], []
        for e in group:
            k = next((i for i, end in enumerate(ends) if end <= e.start), len(ends))
            ends[k:k + 1] = [max(e.end, e.start + timedelta(minutes=30))]
            placed.append((e, k))
        for e, k in placed:
            yield e, k, len(ends)


def render(c, v):
    u, m = c.u, c.u(8)
    days = week_days(v)
    gutter = u(34)
    col = (c.w - m - gutter) / 7
    xs = [round(gutter + col * i) for i in range(8)]

    # The weather goes beside the date, or under it when the columns are narrow.
    beside = col / 2 - c.width("30", 24, "bold") / 2 >= u(30)
    for i, day in enumerate(days):
        mid = (xs[i] + xs[i + 1]) / 2
        fill = None
        if day == v.today:
            c.rect(xs[i] + u(2), u(6), xs[i + 1] - u(2), u(52), fill=c.highlight, radius=u(4))
            fill = text_on(c.highlight)
        kwargs = {"fill": fill} if fill else {}
        space = (xs[i + 1] - xs[i] - c.width(str(day.day), 24, "bold")) / 2 - u(6)
        beside_number(c, v, day, mid - c.width(str(day.day), 24, "bold") / 2 - u(3), u(29), space)
        c.text(mid, u(17), heading(day, "%a"), 12, "semibold", anchor="mm", **kwargs)
        w = v.weather.get(day) if day >= v.today else None
        if w and beside:
            x = xs[i + 1] - u(17)
            icon(c, w.kind, x - u(10), u(19), 20, **kwargs)
            c.text(x, u(40), f"{w.high}°", 12, "semibold", anchor="mm", **kwargs)
        elif w:
            day_weather(c, v, day, mid + (u(17) + c.width(f"{w.high}°", 11)) / 2, u(63), u(24) + c.width(f"{w.high}°", 11))
        c.text(mid, u(37), day.day, 24, "bold", anchor="mm", **kwargs)
    c.text(u(6), u(37), heading(v.today, "%b"), 12, "semibold", anchor="lm")

    row = lay_out_row([e for e in v.events if e.is_bar], days, 3)
    line_h, top = c.space(17), u(57) if beside or not v.weather else u(74)
    shift, *_ = row_shift(c, v, days)
    tapes(c, v, days, xs, top - u(2), shift)
    top += shift
    for e, s, a, b in row.bars:
        c.bar(xs[a] + u(2), top + s * line_h, xs[b + 1] - u(2), top + (s + 1) * line_h - u(2), e.title, e.calendar, long=b > a)
    for i, n in enumerate(row.hidden):
        if n:
            c.text(xs[i] + u(4), top + 2.5 * line_h, say(f"+{n} more"), 10, "semibold", anchor="lm")
    used = max([s + 1 for _, s, _, _ in row.bars] + [3 if any(row.hidden) else 0])
    top += used * line_h + u(3)

    timed = [e for e in v.events if not e.is_bar and days[0] <= e.first_day <= days[-1]]
    lo = min([v.options.get("from_hour", 8)] + [e.start.hour for e in timed])
    hi = max([v.options.get("to_hour", 18)] + [24 if e.end.date() > e.first_day else -(-(e.end - datetime.combine(e.first_day, time())).seconds // 3600) for e in timed])
    bottom = c.h - u(8)
    bottom -= strip(c, v, xs[0], c.w - m, c.h - u(4), credit=bool(v.weather))
    hour_h = (bottom - top) / (hi - lo)

    def y_at(t):
        return round(top + (t.hour + t.minute / 60 - lo) * hour_h)

    every = next(s for s in (1, 2, 3, 4, 6) if s * hour_h >= u(18) or s == 6)
    for h in range(lo, hi + 1):
        y = round(top + (h - lo) * hour_h)
        if h in (lo, hi):
            if not c.rounded:
                c.ruled(xs[0], y, xs[7], y)
        else:
            for x in range(xs[0], xs[7], u(5)):
                c.line(x, y, x + 1, y)
        if h < hi and (h - lo) % every == 0:
            c.text(gutter - u(5), y, v.time(datetime.combine(v.today, time(h)), short=True), 10, anchor="ra")
    for i, x in enumerate(xs):
        if not c.rounded:
            c.ruled(x, top, x, bottom, 0)
        elif i < 7:
            c.day_box(x, round(top), xs[i + 1], round(bottom))

    for i, day in enumerate(days):
        for e, k, n in columns([e for e in timed if e.first_day == day]):
            w = (xs[i + 1] - xs[i] - u(3)) / n
            x0, x1 = round(xs[i] + u(2) + w * k), round(xs[i] + u(2) + w * (k + 1)) - u(2)
            y0 = y_at(e.start) + 1
            y1 = y_at(e.end) - 1 if e.last_day == day and e.end.date() == day else bottom - 1
            y1 = max(y1, min(y0 + u(16), bottom - 1))
            y0 = min(y0, y1 - u(16))
            # It keeps its edge in every style, since its height says how long it takes.
            kind, color = c.style.events, c.accent(e.calendar)
            c.rect(x0, y0, x1, y1, fill=color if kind == "block" else c.paper, outline=color, width=u(1), radius=u(5 if c.rounded else 2))
            tx, fill = x0 + u(6), text_on(color) if kind == "block" else c.ink
            if kind == "stripe":
                c.rect(x0, y0, x0 + u(3), y1, fill=color)
            elif kind == "dot":
                c.dot(x0 + u(4), y0 + u(9), u(6), color)
                tx += u(7)
            tx += c.emoji(e.calendar, tx, y0 + u(9), 11, fill)
            room = x1 - tx - u(2)
            lines = max(1, (y1 - y0 - u(2)) // u(13))
            wrapped = c.wrap(e.title, 11, "semibold", room, lines)
            if len(wrapped) < lines:
                wrapped.append(None)
            for j, text in enumerate(wrapped):
                yy = y0 + u(2) + j * u(13)
                if text is None:
                    c.text(tx, yy, v.time(e.start, short=True), 10, fill=fill, max_px=room)
                else:
                    c.text(tx, yy, text, 11, "semibold", fill)
