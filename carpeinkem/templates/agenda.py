"""A plain list of what is coming up, day by day."""
from datetime import timedelta

from carpeinkem.templates._parts import day_name, when


def render(c, v):
    u, m = c.u, c.u(16)
    c.text(m, u(12), f"{v.today:%A}, {v.today:%B} {v.today.day}", 26, "bold")
    c.line(m, u(50), c.w - m, u(50), width=u(2))

    n_cols = max(1, round(c.w / c.scale / 400))
    gap = u(24)
    col_w = (c.w - 2 * m - gap * (n_cols - 1)) / n_cols
    top, bottom = u(62), c.h - m
    col, y = 0, top
    head_h, line_h = u(24), u(21)

    days = [v.today + timedelta(i) for i in range(int(v.options.get("days", 14)))]
    days = [(d, v.on(d)) for d in days]
    days = [(d, es) for d, es in days if es]
    if not days:
        c.text(m, top, "Nothing coming up", 18, "semibold")
    for day, events in days:
        heading = True
        for e in events:
            if y + (head_h if heading else 0) + line_h > bottom:
                col, y, heading = col + 1, top, True
                if col == n_cols:
                    return
            x = round(m + col * (col_w + gap))
            if heading:
                c.text(x, y, day_name(day, v.today), 15, "bold", c.highlight if day == v.today else (0, 0, 0))
                c.text(x + col_w, y, f"{day:%b} {day.day}", 13, anchor="ra")
                c.line(x, y + u(20), round(x + col_w), y + u(20))
                y += head_h
                heading = False
            c.rect(x, y + u(1), x + u(3), y + u(16), fill=c.accent(e.calendar))
            c.text(x + u(9), y, when(e, v, day), 13, "semibold")
            c.text(x + u(78), y, e.title, 14, max_px=round(col_w) - u(78))
            y += line_h
        y += u(8)
