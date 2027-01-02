"""The widgets: what they are, where each one goes, and how they're drawn.

A widget is either in a column left or right of the calendar, in a row along the bottom, or, for the ones that were
here first, tucked into the calendar where the events leave room. Beside and along the bottom, the calendar gets
a little smaller, so widgets always have a place. One with nothing to show takes up no room.
"""
from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache, partial
from math import cos, pi, radians, sin
from typing import Callable

from PIL import Image, ImageDraw

from .bills import Due
from .care import Task
from .languages import say, shown
from .languages.dates import heading
from .memories import Memory
from .palettes import BLACK, contrast
from .sky import Sky
from .templates import View
from .templates._extras import CREDIT, days_until, icon
from .zodiac import Reading

WIDGETS = {  # in the order they start out in
    "todos": ("To-dos", "Things to do, and chores that come back."),
    "groceries": ("Groceries", "What to get, to tick off at the store."),
    "notes": ("Sticky notes", "Write one on your phone and it shows up here."),
    "dinner": ("Tonight's dinner", "From the meals you fill in for the week."),
    "care": ("Pets and plants", "Who's been fed and watered today, and by whom."),
    "habits": ("Habit streaks", "This week, and how long you've kept it up."),
    "routines": ("Routines", "Your morning or evening steps, fresh each day."),
    "photo": ("Photo of the day", "A different one of your photos each day."),
    "weather": ("Weather", "Today and the days ahead."),
    "sky": ("Moon and sun", "The moon's phase, sunrise and sunset."),
    "countdowns": ("Countdowns", "Days until your next big days and trips."),
    "bills": ("Renewals and bills", "What's about to renew or come due, without the amounts."),
    "past": ("On this day", "Something you did a year ago, or a few months back."),
    "word": ("Word of the day", "A good word and what it means."),
    "quote": ("Quote of the day", "A line from a classic book or play."),
    "zodiac": ("Daily zodiac", "A reading for your sign, from your birthday."),
    "pun": ("Pun of the day", "Sorry in advance."),
}
SPOTS = {"left": "On the left", "right": "On the right", "bottom": "Along the bottom", "in": "Tucked into the calendar"}
TUCKED = {"weather": "weather", "countdowns": "countdowns", "pun": "puns"}  # and the older on and off setting for each
SIZES = {"small": "Small", "medium": "Medium", "large": "Large"}
SCALE = {"small": .85, "large": 1.3}  # of its words and pictures
SHARE = {"small": .85, "large": 1.5}  # of the row along the bottom, next to ones of medium size
FEW = 3  # how many rows a small one shows


def picks(settings: dict, live: bool) -> dict:
    """Which widgets someone wants on one type of display.

    `on` has [widget, spot] in order, and `sizes` the ones that aren't medium. `tucked` is the side where the Calendar
    page shows the ones tucked into the calendar, since it has no room for them there."""
    saved = settings["live_widgets" if live else "widgets"]
    # Until someone picks, it's what they had before there was a picker.
    saved = saved or {"tucked": "right", "on": [[k, "in"] for k, old in TUCKED.items() if settings[old]]}
    if "side" in saved:  # from when there was one column, with the tucked weather on top of it and the others at its end
        side = saved["side"]
        on = sorted(saved["on"], key=lambda p: (p[1] == "in") * (-1 if p[0] == "weather" else 1))
        saved = {"tucked": side, "on": [[k, side if spot == "beside" else spot] for k, spot in on]}
    return {"sizes": {}} | saved


def clean_picks(on: list[tuple[str, str]], sizes: dict[str, str], tucked: str = "right") -> dict:
    """Someone's picks, without anything that isn't a widget, a spot it can go in, or a size."""
    kept = {k: spot for k, spot in on if k in WIDGETS and spot in SPOTS and (spot != "in" or k in TUCKED)}
    return {"tucked": tucked, "on": [list(p) for p in kept.items()], "sizes": {k: sizes[k] for k in kept if sizes.get(k) in SCALE}}


def a_side(picks: dict) -> str:
    """The side a new widget goes on: where the others are."""
    used = {spot for _, spot in picks["on"]}
    return "left" if "right" not in used and ("left" in used or picks["tucked"] == "left") else "right"


def move(picks: dict, name: str, spot: str, before: str = "") -> dict:
    """The picks with one widget in another place: ahead of another one, or last."""
    if dict(picks["on"])[name] == "in" and spot == picks["tucked"]:
        spot = "in"  # it only changed places in its column on the Calendar page, so the screen still tucks it in
    on = [p for p in picks["on"] if p[0] != name]
    at = next((i for i, (k, _) in enumerate(on) if k == before), len(on))
    return picks | {"on": [*on[:at], [name, spot], *on[at:]]}


@dataclass(frozen=True)
class Todo:
    id: int | str  # Together's key
    title: str


@dataclass(frozen=True)
class Idea:
    """A saved meal to suggest for a night with no dinner."""
    id: int
    title: str
    others: bool = False  # whether there's another one to suggest instead
    cal: int | None = None  # the shared calendar it's saved on, or None for someone's own
    items: int = 0  # how many ingredients it has


@dataclass(frozen=True)
class Dinners:
    planned: dict[date, str]
    idea: Idea | None = None  # for tonight, and only if nothing is planned
    saved: tuple[Idea, ...] = ()  # the saved meals among what's planned for tonight


@dataclass(frozen=True)
class Habit:
    name: str
    week: tuple[bool, ...]  # each day of this week
    streak: int
    id: int = 0
    today: int = 6  # which of them is today
    opens: str = ""  # an app's address, and when to nudge, as in habits.py. Neither is drawn.
    nudge: str = ""


@dataclass(frozen=True)
class Routine:
    name: str
    left: tuple[Todo, ...]  # the steps that aren't done yet


@dataclass(frozen=True)
class Photo:
    name: str  # changes with the picture, so a display can tell without comparing all of it
    jpeg: bytes = field(repr=False)


# How they're drawn. Each widget is a heading and some rows, and gives up rows from the end when room is short.

HEAD, MORE, GAP = 19, 15, 12
MOST_ROWS = 40  # of to-dos, which is more than any screen has room for


@dataclass
class Block:
    title: str
    rows: list[tuple[int, Callable]]  # the height of each, and what draws it at x, y
    keep: int = 0  # how many rows it can't do without, or 0 for all of them
    credit: str = ""
    count: bool = True  # say how many rows are missing
    beyond: int = 0  # how many more there are, past the rows
    picture: Image.Image | None = None  # a photo, instead of rows
    opens: str = ""  # the list that tapping it opens, "todos", "items" (groceries), "steps" (a routine), "cares" (pets and plants), "habits" or "notes". A row can add a spot of its own on top.

    size: str = "medium"
    scale: float = 1

    def steps(self, c, w: int) -> list[int]:
        """The heights it can use, smallest first: one for each number of rows that makes sense."""
        with c.zoomed(self.scale):
            return self._steps(c, w)

    def draw(self, c, x: int, y: int, w: int, h: int) -> None:
        with c.zoomed(self.scale):
            self._draw(c, x, y, w, h)

    def _steps(self, c, w: int) -> list[int]:
        if self.picture:
            most = min(round(w * self.picture.height / self.picture.width), round(w * (.6 if self.size == "small" else 1.4)))
            return [*range(min(c.u(70), most), most, c.u(15)), most]
        heights, tall = [], c.u(HEAD)
        for i, (h, _) in enumerate(self.rows, 1):
            tall += h
            if i >= (self.keep or len(self.rows)):
                heights.append(tall + (c.u(MORE) if self.count and i < len(self.rows) + self.beyond else 0))
        return heights

    def _draw(self, c, x: int, y: int, w: int, h: int) -> None:
        if self.picture:
            size = self.picture.size
            shrink = min(w / size[0], h / size[1])
            size = max(1, round(size[0] * shrink)), max(1, round(size[1] * shrink))
            c.photo(self.picture.resize(size, Image.Resampling.LANCZOS), round(x + (w - size[0]) / 2), y)
            return
        if self.opens:
            c.taps.append((self.opens, 0, x, y, w, h, 0))
        c.text(x, y + c.u(6), self.title, 11, "bold", c.strong, "lm", w)
        if self.credit and c.width(self.title, 11, "bold") + c.width(self.credit, 8) + c.u(8) <= w:
            c.text(x + w, y + c.u(6), self.credit, 8, anchor="rm")
        bottom, y = y + h, y + c.u(HEAD)
        for i, (height, draw) in enumerate(self.rows):
            whole = not self.beyond and y + sum(h for h, _ in self.rows[i:]) <= bottom
            if y + height + (c.u(MORE) if self.count and not whole else 0) > bottom:
                break
            draw(x, y)
            y += height
        else:
            i = len(self.rows)
        if self.count and (left := len(self.rows) - i + self.beyond):
            c.text(x, y + c.u(MORE) / 2, say(f"+{left} more"), 11, "semibold", anchor="lm")


def words(c, w: int, text: str, size: float, weight: str = "regular", most: int = 20, line: float = 1.3, fill=None):
    """One row for each line of some text."""
    def draw(line_text, x, y):
        c.text(x, y, line_text, size, weight, fill)

    return [(c.u(size * line), partial(draw, t)) for t in c.wrap(text, size, weight, w, most)]


def join(rows, gap: int = 0):
    """Several rows as one, so they stay together."""
    def draw(x, y):
        for h, one in rows:
            one(x, y)
            y += h

    return sum(h for h, _ in rows) + gap, draw


def _checklist(c, items: list[Todo], w, kind: str):
    """A row with a box for each. The first ones only, which is more than there's room for."""
    def row(todo):
        box, left = c.u(10), c.u(17)
        lines = words(c, w - left, todo.title, 12.5, most=2) or words(c, w - left, say("(no words)"), 12.5)

        def draw(x, y):
            c.rect(x, y + c.u(2), x + box, y + c.u(2) + box, outline=c.ink, width=c.u(1), radius=c.u(2))
            join(lines)[1](x + left, y)
            c.taps.append((kind, todo.id, x, y, w, high, 0))

        high = join(lines)[0] + c.u(5)
        return high, draw

    return {"rows": [row(t) for t in items[:MOST_ROWS]], "keep": 1, "beyond": len(items[MOST_ROWS:]), "opens": f"{kind}s"}


def todos(c, v, items: list[Todo], w):
    parts = _checklist(c, items, w, "todo")
    return Block(say("To do"), **parts | {"rows": parts["rows"] or words(c, w, say("All done!"), 13, "semibold")})


def groceries(c, v, items: list[Todo], w):
    return Block(say("Groceries"), **_checklist(c, items, w, "item")) if items else None


def routines(c, v, now: Routine | None, w):
    if not now:
        return None
    parts = _checklist(c, list(now.left), w, "step")
    return Block(now.name, **parts | {"rows": parts["rows"] or words(c, w, say("All done!"), 13, "semibold")})


def care(c, v, items: list[Task], w):
    """What's done stays, with a mark and by whom, since that's what people look for. Only what isn't can be tapped."""
    def row(task):
        box, left = c.u(10), c.u(17)
        lines = words(c, w - left, task.title, 12.5, "regular" if task.done else "semibold", most=2)
        lines += words(c, w - left, task.below, 10.5, most=1) if task.below else []

        def draw(x, y):
            c.rect(x, y + c.u(2), x + box, y + c.u(2) + box, fill=c.strong if task.done else None, outline=c.strong if task.done else c.ink, width=c.u(1), radius=c.u(2))
            join(lines)[1](x + left, y)
            if not task.done:
                c.taps.append(("care", task.id, x, y, w, high, 0))

        high = join(lines)[0] + c.u(5)
        return high, draw

    return Block(say("Pets and plants"), [row(t) for t in items[:MOST_ROWS]], 1, beyond=len(items[MOST_ROWS:]), opens="cares") if items else None


def notes(c, v, items: list[str], w):
    def row(text):
        lines = [r for part in text.splitlines() for r in words(c, w - c.u(16), part, 12.5, most=8)][:8]
        inside = join(lines)

        def draw(x, y):
            high, fold = inside[0] + c.u(12), c.u(9)
            # A sheet with its corner turned up.
            c.draw.polygon([(x, y), (x + w - 1, y), (x + w - 1, y + high - fold), (x + w - 1 - fold, y + high), (x, y + high)],
                           fill=c.theme.light, outline=c.ink, width=c.u(1))
            c.draw.polygon([(x + w - 1, y + high - fold), (x + w - 1 - fold, y + high - fold), (x + w - 1 - fold, y + high)],
                           fill=c.paper, outline=c.ink, width=c.u(1))
            inside[1](x + c.u(8), y + c.u(5))

        return inside[0] + c.u(19), draw

    return Block(say("Notes"), [row(t) for t in items], 1, opens="notes") if items else None


def dinner(c, v, data: Dinners | None, w):
    if not data:
        return None
    days = data.planned
    coming = sorted(d for d in days if d > v.today)
    if data.idea and v.today not in days:  # in lighter letters than a plan, and as a question
        tonight = words(c, w, say("Nothing planned. How about"), 11.5, most=2) + words(c, w, say("{x}?", x=data.idea.title), 16, most=3)
    else:
        tonight = words(c, w, days.get(v.today) or say("Nothing planned"), 16, "bold", most=3)
    rows = [join(tonight, c.u(5))]
    for day in coming[:2]:
        name = heading(day, "%a: ")
        rows.append(join(words(c, w, name + days[day], 11.5, most=1)))
    return Block(say("Tonight's dinner"), rows, 1, count=False)


def habits(c, v, items: list[Habit], w):
    def row(habit):
        def draw(x, y):
            streak = say(f"{habit.streak} day{'' if habit.streak == 1 else 's'}") if habit.streak else ""
            c.text(x + w, y, streak, 11, "bold", c.strong, "ra")
            c.text(x, y, habit.name, 12.5, "semibold", max_px=w - c.width(streak, 11, "bold") - c.u(8))
            size, step = c.u(11), c.u(16)
            for i, done in enumerate(habit.week):
                left, top = x + i * step, y + c.u(18)
                if i > habit.today:  # still to come, so there's no box to tick yet
                    dot, by = c.u(3), (size - c.u(3)) // 2
                    c.rect(left + by, top + by, left + by + dot, top + by + dot, fill=c.ink)
                    continue
                c.rect(left, top, left + size, top + size, fill=c.strong if done else None,
                       outline=c.strong if done else c.ink, width=c.u(1), radius=c.u(3))
            # The name and today's box check off today. The other boxes are too close together, so they open the list.
            left, done = max(0, habit.today * step - (step - size) // 2), int(habit.week[habit.today])
            c.taps += [("habit", habit.id, x, y, w, c.u(17), done),
                       ("habit", habit.id, x + left, y + c.u(17), step, c.u(37) - c.u(17), done)]

        return c.u(37), draw

    return Block(say("Habits"), [row(h) for h in items], 1, opens="habits") if items else None


def photo(c, v, one: Photo | None, w):
    return Block("", [], picture=Image.open(io.BytesIO(one.jpeg)).convert("RGB")) if one else None


def weather(c, v, days, w):
    now = days.get(v.today)
    if not now:
        return None

    def today(x, y):
        icon(c, now.kind, x, y + c.u(17), 33)
        left = x + c.u(42)
        c.text(left, y + c.u(9), f"{now.high}° / {now.low}°", 17, "bold", anchor="lm", max_px=w - c.u(42))
        wet = f", {now.chance}%" if now.chance >= 20 else ""
        c.text(left, y + c.u(27), shown(now.words) + wet, 11.5, anchor="lm", max_px=w - c.u(42))

    def row(day, x, y):
        one = days[day]
        c.text(x, y + c.u(9), heading(day, "%a"), 12, "semibold", anchor="lm")
        icon(c, one.kind, x + c.u(42), y + c.u(9), 17)
        c.text(x + w, y + c.u(9), f"{one.high}° / {one.low}°", 12, anchor="rm")

    ahead = sorted(d for d in days if d > v.today)[:4]
    return Block(say("Weather"), [(c.u(42), today)] + [(c.u(19), partial(row, d)) for d in ahead], 1, CREDIT, False)


@lru_cache(maxsize=16)
def _moon(angle: int, px: int, south: bool) -> Image.Image:
    """Where the moon is lit, drawn large and scaled down."""
    k = 6
    big = Image.new("L", (px * k, px * k))
    r = px * k / 2
    side = 1 if angle <= 180 else -1  # lit from the right until it's full, seen from the north
    edge = cos(radians(angle))  # how far the line between light and dark is from the middle
    curve = [(sin(pi * i / 60), -cos(pi * i / 60)) for i in range(61)]
    shape = [(side * x, y) for x, y in curve] + [(side * edge * x, y) for x, y in reversed(curve)]
    ImageDraw.Draw(big).polygon([(r + x * r, r + y * r) for x, y in shape], fill=255)
    if south:
        big = big.rotate(180)
    return big.resize((px, px), Image.Resampling.LANCZOS)


def sky(c, v, now: Sky, w):
    def draw(x, y):
        px = c.u(36)
        lit, dark = (c.paper, c.ink) if contrast(c.paper, BLACK) > contrast(c.ink, BLACK) else (c.ink, c.paper)
        mask = _moon(now.angle, px, now.south)
        if not c.palette.smooth:
            mask = mask.point(lambda p: 255 if p >= 128 else 0)
        c.draw.ellipse((x, y, x + px, y + px), fill=dark)
        c.image.paste(lit, (x, y), mask)
        c.draw.ellipse((x, y, x + px, y + px), outline=c.ink, width=c.u(1.3))
        left, room = x + px + c.u(9), w - px - c.u(9)
        if now.sunrise:
            lines = [say(f"Sunrise {v.time(now.sunrise)}"), say(f"Sunset {v.time(now.sunset)}")]
        else:
            lines = [say("Sun: {x}", x=now.sun.lower())] if now.sun else []
        size = c.size_for(now.phase, 13.5, room, 9, .5)
        y += (c.u(38) - c.u(16) - c.u(14) * len(lines)) / 2
        c.text(left, y, now.phase, size, "bold", max_px=room)
        for i, line in enumerate(lines):
            c.text(left, y + c.u(17) + i * c.u(14), line, 11, max_px=room)

    return Block(say("Moon and sun") if now.sunrise or now.sun else say("Moon"), [(c.u(42), draw)])


def countdowns(c, v, items: list[tuple[str, int]], w):
    def row(title, days):
        lines = words(c, w - c.u(46), title, 12, "semibold", most=2)

        def draw(x, y):
            size = c.size_for(str(days), 22, c.u(40), 10)
            c.text(x, y + (c.u(15) + join(lines)[0]) / 2, days, size, "bold", c.strong, "lm")
            c.text(x + c.u(46), y, days_until(days), 10.5)
            join(lines)[1](x + c.u(46), y + c.u(14))

        return c.u(20) + join(lines)[0], draw

    return Block(say("Coming up"), [row(*i) for i in items], 1, count=False) if items else None


def bills(c, v, items: list[Due], w):
    def row(one):
        return join(words(c, w, one.title, 13, "semibold", most=2) + words(c, w, one.when, 11), c.u(5))

    return Block(say("Renewals and bills"), [row(i) for i in items], 1) if items else None


def past(c, v, items: list[Memory], w):
    def row(one):
        return join(words(c, w, one.when, 10.5) + words(c, w, one.title, 13, "semibold", most=3), c.u(5))

    return Block(say("On this day"), [row(i) for i in items], 1, count=False) if items else None


def word(c, v, today: tuple[str, str, str], w):
    name, kind, meaning = today
    size = c.size_for(name, 17, w, 9, .5)
    return Block(say("Word of the day"), words(c, w, name, size, "bold", most=1) + words(c, w, kind, 10.5, line=1.5) + words(c, w, meaning, 12))


def quote(c, v, today: tuple[str, str], w):
    text, who = today
    return Block(say("Quote of the day"), [join(words(c, w, f"“{text}”", 12.5), c.u(3))] + words(c, w, who, 10, "semibold"))


def zodiac(c, v, today: Reading | None, w):
    if not today:
        return None
    # The first sentence always shows, and the others when there's room for all of one.
    parts = [join(words(c, w, part, 12), c.u(4)) for part in today.parts]
    first = join(words(c, w, today.sign, 16, "bold", most=1) + [parts[0]])
    return Block(say("Your stars today"), [first, *parts[1:]], 1, count=False)


def pun(c, v, text: str, w):
    return Block(say("Pun of the day"), words(c, w, text, 12.5)) if text else None


BUILD = {"todos": todos, "groceries": groceries, "care": care, "notes": notes, "dinner": dinner, "habits": habits, "routines": routines, "photo": photo, "weather": weather, "sky": sky,
         "countdowns": countdowns, "bills": bills, "past": past, "word": word, "quote": quote, "zodiac": zodiac, "pun": pun}


@dataclass
class Layout:
    calendar: tuple[int, int, int, int]  # x, y, width and height of what's left for the template
    cells: list[tuple[Block, int, int, int, int]] = field(default_factory=list)
    lines: list[tuple[int, int, int, int]] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)  # widgets there was no room for
    taps: list[tuple] = field(default_factory=list)  # what can be tapped: kind, number, x, y, width, height, and 1 if it's done

    def draw(self, c) -> None:
        for line in self.lines:
            c.line(*line, width=c.u(1))
        for block, x, y, w, h in self.cells:
            block.draw(c, x, y, w, h)
        self.taps = c.taps


def arrange(c, v: View, chosen: dict | None) -> Layout:
    """Decide what goes where. `chosen` has what "left", "right" and "bottom" show, each as (widget, data) in order, and
    the "sizes" of the ones that aren't medium."""
    whole = Layout((0, 0, c.w, c.h))
    if not chosen:
        return whole
    sizes = chosen.get("sizes", {})
    columns, bottom = {side: list(chosen.get(side, ())) for side in ("left", "right")}, list(chosen.get("bottom", ()))
    x, w, h = 0, c.w, c.h
    side = round(min(max(c.w * .24, c.u(160)), c.u(230)))
    wide = {k: round(side * (1.25 if any(sizes.get(name) == "large" and data for name, data in items) else 1)) for k, items in columns.items() if items}
    room = c.w - c.u(400)
    if sum(wide.values()) > room:
        wide = dict.fromkeys(wide, side)
    if len(wide) > 1 and 2 * side > room:  # only one column fits
        columns, wide = {"right": columns["left"] + columns["right"]}, {"right": side}
    if c.w <= c.h or side > room:  # too narrow for a column, so that goes along the bottom too
        bottom, wide = [i for k in columns for i in columns[k]] + bottom, {}
    cells, lines, left_out = [], [], []
    if bottom:
        found, high, left_out = _bottom(c, v, bottom, sizes)
        if found:
            h -= high
            cells += [(b, bx, by + h, bw, bh) for b, bx, by, bw, bh in found]
            lines.append((c.u(14), h, c.w - c.u(14), h))
    for k, side in wide.items():
        found, missing = _column(c, v, columns[k], side - c.u(26), h - c.u(28), sizes)
        left_out = missing + left_out
        if found:
            w -= side
            at, edge = (c.u(14), side) if k == "left" else (c.w - side + c.u(12), c.w - side)
            x += side if k == "left" else 0
            cells += [(b, at, by + c.u(14), bw, bh) for b, by, bw, bh in found]
            lines.append((edge, c.u(14), edge, h - c.u(14)))
    return Layout((x, 0, w, h), cells, lines, left_out)


def _block(c, v, name: str, data, w: int, sizes: dict) -> Block | None:
    """One widget for a space this wide, at its size. One that's too narrow for bigger words keeps the usual ones."""
    size = sizes.get(name, "medium")
    scale = SCALE.get(size, 1)
    if scale > 1:
        scale = min(scale, max(1, w / c.u(134)))
    with c.zoomed(scale):
        block = BUILD[name](c, v, data, w)
    if block:
        block.size, block.scale = size, scale
        if size == "small" and block.keep and len(block.rows) > FEW:
            block.beyond += len(block.rows) - FEW
            block.rows = block.rows[:FEW]
    return block


def _column(c, v, items, w: int, room: int, sizes: dict):
    """Widgets under each other. Each gets the least it needs, then shares what's left."""
    gap, spare, chosen, left_out = c.u(GAP), room, [], []
    for name, data in items:
        block = _block(c, v, name, data, w, sizes)
        if not block:
            continue
        steps = block.steps(c, w)
        need = steps[0] + (gap if chosen else 0)
        if need > spare:
            left_out.append(name)
            continue
        chosen.append((block, steps))
        spare -= need
    at, growing = [0] * len(chosen), True
    while growing:  # one more row for each in turn, as long as there's room
        growing = False
        for i, (_, steps) in enumerate(chosen):
            if at[i] + 1 < len(steps) and steps[at[i] + 1] - steps[at[i]] <= spare:
                spare -= steps[at[i] + 1] - steps[at[i]]
                at[i] += 1
                growing = True
    found, y = [], 0
    for (block, steps), i in zip(chosen, at):
        found.append((block, y, w, steps[i]))
        y += steps[i] + gap
    return found, left_out


def _bottom(c, v, items, sizes: dict):
    """Widgets next to each other, on one row, or up to three on a tall screen."""
    gap, m = c.u(20), c.u(14)
    room = round(c.h * (.45 if c.w <= c.h else .29)) - 2 * m
    across = max(1, min(6, (c.w - 2 * m + gap) // (c.u(140) + gap)))
    most, left_out = 3 if c.w <= c.h else 1, []

    def share(item) -> float:
        return SHARE.get(sizes.get(item[0]), 1)

    # Only ones with something to show count towards the width of the others.
    items = [i for i in items if _block(c, v, *i, c.u(140), sizes)]
    while True:
        rows = []
        for item in items:
            if not rows or sum(map(share, rows[-1])) + share(item) > across:
                rows.append([])
            rows[-1].append(item)
        left_out += [name for row in rows[most:] for name, _ in row]
        rows = rows[:most]
        items = [i for row in rows for i in row]
        if not items:
            return [], 0, left_out
        built, needs = [], []
        for row in rows:
            each = (c.w - 2 * m - gap * (len(row) - 1)) / sum(map(share, row))
            blocks = [(i[0], _block(c, v, *i, int(each * share(i)), sizes), int(each * share(i))) for i in row]
            built.append(blocks)
            needs.append(max(b.steps(c, w)[0] for _, b, w in blocks))
        tight = c.u(GAP) * (len(rows) - 1)
        if sum(needs) + tight <= room:
            break
        # Drop the tallest one of the row that needs the most, and try again.
        gone = max(reversed(built[needs.index(max(needs))]), key=lambda b: b[1].steps(c, b[2])[0])[0]
        left_out.append(gone)
        items = [i for i in items if i[0] != gone]
    spare, cells, y = room - sum(needs) - tight, [], m
    for blocks, need in zip(built, needs):
        want = max(min(b.steps(c, w)[-1], c.u(130 * b.scale)) if b.picture else b.steps(c, w)[-1] for _, b, w in blocks)
        more = max(0, min(want - need, spare))
        spare -= more
        x = m
        for _, b, w in blocks:
            cells.append((b, x, y, w, need + more))
            x += w + gap
        y += need + more + c.u(GAP)
    return cells, y - c.u(GAP) + m, left_out
