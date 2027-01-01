"""Turns something typed, like "dentist Tuesday 3pm", into an event.

It works out the day, time, length, repeats and place, and whatever is left is the title. When it
can't be sure, it says what's missing rather than guessing. It reads English, where 1/5 is January 5, and
languages/typed.py puts other languages in English first.
"""
from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, datetime, time, timedelta

from . import repeats
from .languages import current, say, typed
from .languages.dates import write
from .repeats import DAY_NAMES

LONGEST = 300
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
NUMBERS = {w: n for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)} | {"a": 1, "an": 1}
# Hours used for a part of the day when no time is given.
PARTS = {"morning": 9, "afternoon": 14, "evening": 18, "night": 19}

WEEKDAY_NAME = (r"(?:monday|mon|tuesday|tues|tue|wednesday|weds|wed|thursday|thurs|thur|thu|friday|fri"
           r"|saturday|(?<!the )sat|sunday|(?<!the )sun)")
WEEKDAY = WEEKDAY_NAME + r"\b(?!['’])"
MONTH = (r"(?:january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug"
         r"|september|sept|sep|october|oct|november|nov|december|dec)\b\.?")
NUMBER = rf"(?:\d{{1,3}}|{'|'.join(NUMBERS)})"
NTH = r"(?:st|nd|rd|th)"
# For repeats: every other week, every Monday and Wednesday, the first Monday of the month.
STEPS = {"other": 2, "second": 2, "third": 3, "fourth": 4} | NUMBERS
STEP = rf"(?P<step>\d{{1,2}}{NTH}?|{'|'.join(STEPS)})"
REPEAT_DAY = r"(?:mon|tues?|wed(?:nes)?|thu(?:rs?)?|fri|sat(?:ur)?|sun)(?:days?)?\b(?!['’])"
WHICH = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "last": 0}
WHICH_DAY = rf"(?P<which>{'|'.join(WHICH)})\s+(?P<name>{WEEKDAY_NAME})s?\b(?!['’])"
DAY = rf"\d{{1,2}}(?!\d)(?:{NTH}\b)?(?!\s*[ap]\.?m\b|:\d|/)"  # not the start of a time
YEAR = r"(?:,?\s+(?P<year>(?:19|20)\d\d)\b)?"
TO = r"\s*(?:-|\bto\b|\bthrough\b|\bthru\b|\buntil\b|\btill?\b)\s*"
CLOCK = r"(?:noon|midday|midnight|\d{1,2}(?:[:.]\d\d)?\s*(?:[ap]\.m\.|[ap]m\b|p\b)|\d{1,2}(?::\d\d)?ish\b|\d{1,2}:\d\d|\d{1,2})(?![\w:/%]|\.\d)"
CUT = "\0"  # left where something was understood and taken out

DATES = [  # how it's written, and how sure we are that it's meant as the day
    ("iso", r"(?<![\w-])(?P<y>\d{4})-(?P<m>\d\d)-(?P<d>\d\d)(?![\w-])", 4),
    ("month", rf"\b(?P<month>{MONTH})\s*(?:the\s+)?(?P<day>{DAY})(?:\s*(?:-|to\b)\s*(?P<last>{DAY})(?!\s*(?:{MONTH})))?{YEAR}", 4),
    ("month", rf"(?<![\w:/.-])(?:the\s+)?(?P<day>{DAY})(?:\s*(?:-|to\b)\s*(?P<last>{DAY}))?\s*(?:of\s+)?(?P<month>{MONTH}){YEAR}", 4),
    ("slashes", r"(?<![\w/.$])(?!24/7)(?P<m>\d{1,2})/(?P<d>\d{1,2})(?:/(?P<y>\d{4}|\d\d))?(?![\w/])", 4),
    ("nth", rf"(?:\bthe\s+|(?<=day )|(?<=day, ))(?P<day>\d{{1,2}}){NTH}\b(?=\s*(?:$|[,;.\0@\d]|at\b|from\b|noon|until\b))", 4),
    ("from", rf"\b(?P<n>{NUMBER})\s+weeks?\s+from\s+(?P<of>today|tomorrow|{WEEKDAY})", 4),
    ("in", rf"\bin\s+(?P<n>{NUMBER})\s+(?P<unit>day|week|month|year)s?\b(?!['’])", 4),
    ("near", r"\b(?P<near>(?:the\s+)?day after tomorrow|today|tonight|tomorrow|tmrw|tmrow|tmr|tomorow|tommorow|tommorrow)\b(?!['’])", 3),
    ("weekend", r"\b(?P<which>this|next|the)\s+weekend\b(?!['’])", 3),
    ("weekday", rf"\b(?:next week,?\s+(?:on\s+)?(?P<early>{WEEKDAY})|(?:(?P<which>this|next|coming)\s+)?(?P<name>{WEEKDAY})\.?(?P<late>,?\s+next week\b)?)", 2),
]


class Unclear(ValueError):
    """What to tell someone when their words need another look."""


def number(word: str) -> int:
    return NUMBERS.get(word.lower()) or int(word)


def weekday(word: str) -> int:
    return DAYS.index(word.lower()[:3])


def add_months(day: date, n: int) -> date:
    months = day.month - 1 + n
    year, month = day.year + months // 12, months % 12 + 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


def on_or_after(day: date, month: int, number: int) -> date:
    """The next time a date like February 29 comes around."""
    for year in range(day.year, day.year + 9):
        try:
            if (found := date(year, month, number)) >= day:
                return found
        except ValueError:
            continue
    raise Unclear(f"There's no {MONTHS[month - 1].capitalize()} {number}. Check the date.")


def exactly(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:
        raise Unclear("That date doesn't exist. Check the day and month.") from None


def resolve(kind: str, m: re.Match, base: date) -> tuple[date, date]:
    """First and last day of one written date, looking ahead from `base`."""
    if kind == "iso":
        first = last = exactly(int(m["y"]), int(m["m"]), int(m["d"]))
    elif kind == "slashes":
        month, day = int(m["m"]), int(m["d"])
        if month > 12:  # can only be day first
            month, day = day, month
        year = m["y"] and int(m["y"]) + (2000 if len(m["y"]) == 2 else 0)
        first = last = exactly(year, month, day) if year else on_or_after(base, month, day)
    elif kind == "month":
        month = MONTHS.index(m["month"].lower()[:3]) + 1
        day, end = (d and int(re.match(r"\d+", d)[0]) for d in (m["day"], m["last"]))
        first = exactly(int(m["year"]), month, day) if m["year"] else on_or_after(base, month, day)
        last = exactly(first.year, month, end) if end else first
    elif kind == "nth":
        day = int(m["day"])
        if not 1 <= day <= 31:
            raise Unclear("That date doesn't exist. Check the day.")
        months = (add_months(base.replace(day=1), n) for n in range(4))
        first = last = next(d for d in (x.replace(day=day) for x in months if day <= monthrange(x.year, x.month)[1]) if d >= base)
    elif kind == "from":
        of = m["of"].lower()
        start = base + timedelta(of == "tomorrow") if of in ("today", "tomorrow") else coming(base, weekday(of))
        first = last = start + timedelta(weeks=number(m["n"]))
    elif kind == "in":
        n, unit = number(m["n"]), m["unit"].lower()
        first = last = base + timedelta(n * (7 if unit == "week" else 1)) if unit in ("day", "week") else add_months(base, n * (12 if unit == "year" else 1))
    elif kind == "near":
        near = m["near"].lower()
        first = last = base + timedelta(2 if "after" in near else near not in ("today", "tonight"))
    elif kind == "weekend":
        last = base + timedelta(6 - base.weekday() + 7 * (m["which"].lower() == "next"))
        first = max(last - timedelta(1), base)
    else:
        name, which = weekday(m["early"] or m["name"]), (m["which"] or "").lower()
        if m["early"] or m["late"] or which == "next":  # in the week that starts next Monday
            first = base + timedelta(7 - base.weekday() + name)
        elif which == "this" and name == base.weekday():
            first = base
        else:
            first = coming(base, name)
        last = first
    return first, last


def coming(base: date, name: int) -> date:
    """The next one after `base`. Said on a Tuesday, "Tuesday" is a week away, since otherwise it's "today"."""
    return base + timedelta((name - base.weekday() - 1) % 7 + 1)


def find_dates(text: str) -> list[tuple[int, int, str, re.Match, int]]:
    """Every written date in order, as start, end, kind, match and how sure we are."""
    found = []
    for kind, pattern, sure in DATES:
        for m in re.finditer(pattern, text, re.I):
            if kind == "slashes" and not (1 <= min(int(m["m"]), int(m["d"])) <= 12 and max(int(m["m"]), int(m["d"])) <= 31):
                continue
            if any(s < m.end() and m.start() < e for s, e, *_ in found):
                continue
            if kind == "weekday" and (m["name"] or "").lower() in ("sat", "sun", "wed") and not m["which"]:
                sure = 1  # also ordinary words
            found.append((m.start(), m.end(), kind, m, sure))
    return sorted(found, key=lambda f: f[0])


class Reader:
    def __init__(self, text: str, now: datetime):
        self.text = re.sub(r"\s+", " ", re.sub("[\u2012-\u2015]", "-", text.replace(CUT, " "))).strip()[:LONGEST]
        self.now, self.today = now, now.date()
        self.repeat, self.until = "none", None
        self.step, self.pattern = 1, ""  # see repeats.py
        self.which = None  # the first Monday of the month is 1, 0, and the last one 0, 0
        self.first = self.last = None
        self.start = self.end = None  # minutes after midnight, and the end can run into later days
        self.part = None
        self.problems = []

    def cut(self, start: int, end: int, before: str = "") -> None:
        """Take out what was understood, with a word such as "on" just before it."""
        if before and (m := re.search(rf"(?:^|(?<=[\s\0])){before}\s*$", self.text[:start], re.I)):
            start = m.start()
        self.text = f"{self.text[:start]} {CUT} {self.text[end:]}"

    def take(self, pattern: str) -> re.Match | None:
        if m := re.search(pattern, self.text, re.I):
            self.cut(*m.span())
        return m

    def read(self) -> None:
        for step in (self.read_repeat, self.read_until, self.read_soon, self.read_date, self.read_part, self.read_time, self.settle):
            try:
                step()
            except Unclear as problem:
                self.problems.append(str(problem))
        if self.problems:
            self.until = None  # it may not have been worked out

    def read_repeat(self) -> None:
        every = r"\b(?:every|each)\s+"
        if re.search(rf"{every}(?:few|{NUMBER})\s*(?:minutes?|mins?|hours?|hrs?)\b|{every}few\b|\b(?:hourly|twice a)\b", self.text, re.I):
            raise Unclear("Events can repeat every so many days, weeks, months or years, but not that way.")
        self.read_which(every)
        self.read_step(every)
        if self.which is None:
            self.read_days(every)
        if self.repeat == "weekly":  # the day after it is read with the dates
            self.text = re.sub(rf"(?:\bon\s+)?{every}(?={WEEKDAY})", "", self.text, count=1, flags=re.I)
        if self.repeat != "none":
            return
        if m := re.search(rf"(?:\bon\s+)?{every}(?={WEEKDAY}|(?:{MONTH})\s*\d|the\s+\d)", self.text, re.I):
            after = self.text[m.end():]
            self.repeat = "weekly" if re.match(WEEKDAY, after, re.I) else "monthly" if after.lower().startswith("the") else "yearly"
            self.text = self.text[:m.start()] + after
        elif m := re.search(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)s\b", self.text, re.I):
            self.repeat = "weekly"
            self.text = self.text[:m.end() - 1] + self.text[m.end():]
        else:
            # "Monthly report Friday" is a report, but "report monthly" or "rent monthly on the 1st" repeats.
            for m in re.finditer(r"(?<=\s)(daily|weekly|monthly|yearly|annually)\b", self.text, re.I):
                rest = re.sub(r"^\s*(?:on|from|at|starting|,)?\s*", "", self.text[m.end():], flags=re.I)
                if not rest or re.match(rf"until\b|till?\b|for\b|{CLOCK}", rest, re.I) or any(f[0] == 0 for f in find_dates(rest)):
                    self.repeat = {"annually": "yearly"}.get(m[1].lower(), m[1].lower())
                    self.cut(*m.span())
                    break

    def read_which(self, every: str) -> None:
        """The first Monday of the month, every last Friday, or monthly on the second Tuesday."""
        if re.search(rf"\b(?:{'|'.join(WHICH)})\s*(?:,|/|&|and\b)\s*(?:the\s+)?{WHICH_DAY}", self.text, re.I):
            raise Unclear("That's more than one day of the month. Add them one at a time.")
        m = re.search(rf"(?:\bon\s+)?(?P<every>{every})?(?:\bthe\s+)?\b{WHICH_DAY}(?P<of>\s+(?:of|in)\s+(?:the\s+month\b|(?={every})))?", self.text, re.I)
        if not m:
            if re.search(rf"\b(?:fifth|5th)\s+{WEEKDAY}", self.text, re.I):
                raise Unclear("Not every month has a fifth one. Try the last one of the month.")
            return
        which, rest = m["which"].lower(), self.text[m.end():]
        by_month = rf"{every}(?:{STEP}\s+)?(?:months?|quarter)\b"
        if not m["of"]:
            if re.match(rf"\s+(?:of|in)\s+(?:{MONTH}|next\b|this\b)", rest, re.I):
                raise Unclear("Add the date, like Jan 5, or pick how it repeats with the Change button.")
            monthly = re.search(r"\bmonthly\s+$", self.text[:m.start()], re.I) or re.match(r"\s+monthly\b", rest, re.I)
            if monthly:
                start = m.end() if monthly.re.pattern.startswith(r"\s") else 0
                self.text = self.text[:start + monthly.start()] + " " * len(monthly[0]) + self.text[start + monthly.end():]
            elif not re.search(rf"{by_month}|\bquarterly\b", self.text, re.I):
                if m["every"] and WHICH[which] > 2:
                    raise Unclear(f"Every {WHICH[which]} weeks, or the {which} one of the month? Add which one.")
                if not m["every"] or WHICH[which] == 2:  # every second Tuesday is every other one
                    return
        self.repeat, self.which = "monthly", (WHICH[which], weekday(m["name"]))
        self.cut(*m.span())

    def read_step(self, every: str) -> None:
        """Every day, every other week, every 3 months, every other Tuesday, biweekly or quarterly."""
        def step(word: str | None) -> int:
            n = 1 if not word else STEPS.get(word.lower()) or int(re.match(r"\d+", word)[0])
            if not n:
                raise Unclear("How often does it repeat? Every 2 weeks, for example.")
            return n

        units = {"day": "daily", "week": "weekly", "month": "monthly", "year": "yearly", "quarter": "monthly"}
        if m := re.search(rf"(?:\b(?:of|on)\s+)?{every}(?:{STEP}\s+)?(?P<unit>day|week|month|quarter|year|morning|afternoon|evening|night)s?\b(?!['’])", self.text, re.I):
            unit = m["unit"].lower()
            repeat, self.step = units.get(unit, "daily"), step(m["step"]) * (3 if unit == "quarter" else 1)
            if unit not in units:
                self.part = unit
            self.cut(*m.span())
        elif m := re.search(r"\b(?:(?P<two>bi-?weekly|fortnightly|every fortnight)|quarterly)\b", self.text, re.I):
            # A quarterly report is a report, like a monthly one.
            if not m.start() and not re.match(rf"\s+(?:on\b|{WEEKDAY})", self.text[m.end():], re.I):
                return
            repeat, self.step = ("weekly", 2) if m["two"] else ("monthly", 3)
            self.cut(*m.span())
        elif m := re.search(rf"{every}(?P<gap>{STEP}\s+)(?={REPEAT_DAY}|weekends?\b)", self.text, re.I):
            repeat, self.step = "weekly", step(m["step"])
            self.text = self.text[:m.start("gap")] + self.text[m.end("gap"):]  # leaves "every Tuesday"
        else:
            return
        if self.which and repeat != "monthly":
            self.which = None
            raise Unclear("That repeats in two ways. Pick one with the Change button.")
        self.repeat = repeat

    def read_days(self, every: str) -> None:
        """Every weekday, every weekend, or every Monday and Wednesday."""
        if m := re.search(rf"(?:\bon\s+)?(?:{every}(?P<one>weekday|weekend)s?|\b(?P<many>weekday|weekend)s)\b(?!['’])", self.text, re.I):
            days = {5, 6} if (m["one"] or m["many"]).lower() == "weekend" else {0, 1, 2, 3, 4}
        elif m := re.search(rf"(?:\bon\s+)?{every}(?P<a>{REPEAT_DAY})\s*(?:-|to\b|through\b|thru\b)\s*(?P<b>{REPEAT_DAY})", self.text, re.I):
            a, b = weekday(m["a"]), weekday(m["b"])
            days = {(a + n) % 7 for n in range((b - a) % 7 + 1)}
        elif m := re.search(rf"(?:\bon\s+)?(?P<every>{every})?(?P<days>{REPEAT_DAY}(?:\s*(?:,|/|&|\+|and\b|or\b)\s*(?:(?:and|&)\s+)?(?:{every})?{REPEAT_DAY})+)", self.text, re.I):
            names = re.findall(REPEAT_DAY, m["days"], re.I)
            weekly = re.search(r"(?<=\s)weekly\s+$", self.text[:m.start()], re.I)
            if re.search(r"\bor\b", m["days"], re.I) or not (m["every"] or weekly or self.repeat == "weekly" or all(n.lower().endswith("days") for n in names)):
                raise Unclear("That's more than one day. Add them one at a time, or say every Monday and Wednesday.")
            days = {weekday(n) for n in names}
            if weekly:
                self.cut(weekly.start(), m.end())
                self.repeat, self.pattern = "weekly", repeats.in_order(days)
                return
        else:
            return
        if self.repeat not in ("none", "weekly"):
            raise Unclear("That repeats in two ways. Pick one with the Change button.")
        self.repeat, self.pattern = "weekly", repeats.in_order(days)
        self.cut(*m.span())

    def read_until(self) -> None:
        """When a repeat stops. Without a repeat, "until" is the end of the event."""
        if self.repeat == "none":
            return
        for start, end, kind, m, _ in find_dates(self.text):
            if before := re.search(r"\b(?:until|till?|through|thru|ending)\s+(?:on\s+)?$", self.text[:start], re.I):
                self.until = kind, m  # worked out once it's known when it starts
                self.cut(before.start(), end)
                return

    def read_soon(self) -> None:
        if m := self.take(rf"\bin\s+(?:(?P<half>half an)|(?P<n>{NUMBER}))\s*(?P<unit>minutes?|mins?|hours?|hrs?)\b"):
            minutes = 30 if m["half"] else number(m["n"]) * (60 if m["unit"].lower().startswith("h") else 1)
            then = self.now + timedelta(minutes=minutes)
            self.first = self.last = then.date()
            self.start = then.hour * 60 + then.minute

    def read_date(self) -> None:
        found = find_dates(self.text)
        if self.first or not found:
            return
        # The surest one, and the last of those, since the day usually comes after the title.
        best = max(range(len(found)), key=lambda i: (found[i][4], i))
        start, end, kind, m, _ = found[best]
        said = None  # a day of the week next to a date, which has to match it
        if kind != "weekday":
            if best and found[best - 1][2] == "weekday" and re.fullmatch(r"[\s,.]*(?:(?:starting|from|on)\s+)*", self.text[found[best - 1][1]:start], re.I):
                said = found[best - 1]
            elif best + 1 < len(found) and found[best + 1][2] == "weekday" and re.fullmatch(r"[\s,(]*", self.text[end:found[best + 1][0]]):
                said = found[best + 1]
        # Two joined by a dash or "to" are the first and last day.
        other = None
        for i in (best - 1, best):
            if 0 <= i < len(found) - 1 and re.fullmatch(TO, self.text[found[i][1]:found[i + 1][0]], re.I):
                (start, _, kind, m, _), other, said = found[i], found[i + 1], None
        base = self.today
        if self.repeat == "weekly" and kind == "weekday" and not m["which"]:
            base -= timedelta(1)  # "every Tuesday" can start today
        spans = [(start, end)] + [(f[0], f[1]) for f in (said, other) if f]
        if kind == "near" and m["near"].lower() == "tonight":
            self.part = "night"
        alone = not other and re.search(r"\b(?:until|till?|through|thru)\s+$", self.text[:start], re.I)
        self.cut(min(s for s, _ in spans), max(e for _, e in spans),
                 r"(?:until|till?|through|thru)" if alone else r"(?:between|starting(?: on)?|from)" if kind == "near"
                 else r"(?:starting on|starting|from|on|by|for)")
        self.first, self.last = resolve(kind, m, base)
        if other:
            self.last = resolve(other[2], other[3], self.first)[1]
        if alone:
            self.first = self.today
        if self.last < self.first:
            self.last = self.first
            raise Unclear("It ends before it starts. Check the dates.")
        if said:
            name = weekday(said[3]["early"] or said[3]["name"])
            if self.repeat == "weekly":  # every Tuesday from January 1 starts on the first Tuesday
                self.first = self.last = self.first + timedelta((name - self.first.weekday()) % 7)
            elif self.first.weekday() != name:
                raise Unclear(f"{self.first:%B} {self.first.day}, {self.first.year} is a {DAY_NAMES[self.first.weekday()]}, not a {DAY_NAMES[name]}.")

    def read_part(self) -> None:
        if m := re.search(r"(?:(?P<cut>\0)\s*|\b(?P<this>this)\s+|\b(?:in the|at)\s+)(?P<part>morning|afternoon|evening|night)\b(?!['’])", self.text, re.I):
            self.part = m["part"].lower()
            if m["this"] and not self.first:
                self.first = self.last = self.today
            self.cut(*m.span())

    def clock(self, written: str) -> tuple[int, int, str] | None:
        """Hour, minute and how it was written: am, pm, exact, or empty when it could be either."""
        w = written.lower().replace(".m.", "m").replace(" ", "").removesuffix("ish")
        if w in ("noon", "midday"):
            return 12, 0, "exact"
        if w == "midnight":
            return 24, 0, "exact"  # the end of the day it's said with
        m = re.fullmatch(r"(\d{1,2})(?:[:.](\d\d))?(am|pm|p)?", w)
        hour, minute, half = int(m[1]), int(m[2] or 0), (m[3] or "")[:1]
        if minute > 59 or hour > 23 or half and not 1 <= hour <= 12:
            return None
        if half:
            return hour % 12 + (12 if half == "p" else 0), minute, half + "m"
        return hour, minute, "exact" if hour > 12 or w.startswith("0") else ""

    def guess(self, hour: int) -> int:
        """Which half of the day a bare hour is in."""
        if self.part == "morning":
            return hour % 12
        if self.part == "night" and (hour == 12 or hour < 5):
            return 24 + hour % 12
        if self.part:
            return hour % 12 + 12
        return hour + 12 if 1 <= hour <= 7 else hour

    def read_time(self) -> None:
        if self.start is not None:
            return self.read_length()
        self.text = re.sub(r"\0\s*-\s*(?=\d)", CUT + " ", self.text)  # Jan 5-8pm
        lead = r"(?:\bfrom\s+|\bat\s+|\bbetween\s+|(?<!\w)@\s*)"
        street = r"(?!\s+(?:\w+\s+){1,2}(?:street|st|avenue|ave|road|rd|drive|dr|lane|ln|blvd|way)\b)"
        ends = r"(?=\s*(?:$|[,;.\0]))"
        for m in re.finditer(rf"(?P<lead>{lead}|\0\s*)?(?<![\w:/.$#-])(?P<a>{CLOCK})(?:{TO}|\s+and\s+)(?P<b>{CLOCK})", self.text, re.I):
            a, b = self.clock(m["a"]), self.clock(m["b"])
            plain = re.fullmatch(r"\d+\s*-\s*\d+|\d+ \w+ \d+", self.text[m.start("a"):m.end("b")])
            by_words = m["lead"] and (CUT not in m["lead"] or re.match(ends, self.text[m.end():]))
            if not a or not b or plain and not by_words or " and " in m[0] and "between" not in m[0].lower():
                continue
            start, end = a[0], b[0]
            if not b[2] and not a[2]:
                start = self.guess(start)
            elif not a[2] and b[2] in ("am", "pm"):  # 3-5pm, but 11-1pm starts in the morning
                start = start % 12 + (12 if b[2] == "pm" else 0)
                if start * 60 + a[1] >= end * 60 + b[1]:
                    start = (start + 12) % 24
            elif not a[2]:
                start = self.guess(start)
            self.start, self.end = start * 60 + a[1], end * 60 + b[1]
            while self.end <= self.start:
                self.end += 24 * 60 if b[2] else 12 * 60
            self.cut(*m.span())
            return self.read_length()
        for m in re.finditer(rf"(?P<lead>{lead}|\bby\s+|\0\s*)?(?<![\w:/.$#-])(?P<a>{CLOCK}){street}", self.text, re.I):
            a = self.clock(m["a"])
            at = m["lead"] and (re.match("at|@", m["lead"], re.I) or CUT in m["lead"] and re.match(ends, self.text[m.end():]))
            if not a or m["a"].strip().isdigit() and not at or re.search(r"\b(?:until|till?)\s+$", self.text[:m.start("a")], re.I):
                continue
            hour = a[0] if a[2] else self.guess(a[0])
            if self.part == "night" and a[2] == "am" and hour < 5:
                hour += 24  # 1 am tonight is tomorrow's date
            self.start = hour * 60 + a[1]
            self.cut(*m.span())
            break
        self.read_length()

    def read_length(self) -> None:
        if self.start is None and self.part:
            self.start = PARTS[self.part] * 60
        if self.end is None and (m := re.search(rf"\b(?:until|till?)\s+(?P<b>{CLOCK})", self.text, re.I)) and (b := self.clock(m["b"])):
            self.cut(*m.span())
            if self.start is None:
                self.start = self.now.hour * 60 + self.now.minute
                self.first = self.last = self.first or self.today
            self.end = b[0] * 60 + b[1]
            while self.end <= self.start:
                self.end += 24 * 60 if b[2] else 12 * 60
        if self.end is None and self.start is not None:
            for_ = "" if re.search(r"\d\s*(?:h|hrs?|hours?|m|mins?|minutes?)\b", self.text, re.I) else r"for\s+"
            if m := self.take(rf"\b(?:for\s+|{for_})(?:(?P<half>half an\s+)|(?P<n>\d{{1,3}}(?:\.\d+)?|{'|'.join(NUMBERS)})(?:\s*|-))(?P<unit>hours?|hrs?|h|minutes?|mins?)\b"):
                n = 0.5 if m["half"] else NUMBERS.get(m["n"].lower()) or float(m["n"])
                self.end = self.start + max(1, round(n * (60 if m["unit"].lower().startswith("h") else 1)))
        if self.first and self.first == self.last and (m := self.take(rf"\bfor\s+(?P<n>{NUMBER})\s+(?P<unit>day|night|week)s?\b")):
            n, unit = number(m["n"]), m["unit"].lower()
            if n:
                self.last = self.first + timedelta({"day": n - 1, "night": n, "week": 7 * n - 1}[unit])

    def start_on_a_day(self, after: int) -> None:
        """Without one date to go by, it starts on the first of its days that's still ahead."""
        first = self.first or self.today
        first += timedelta(first == self.today and self.start is not None and self.start <= after)
        if self.pattern:
            first += timedelta(min((d - first.weekday()) % 7 for d in repeats.weekdays(self.pattern)))
        else:
            nth, name = self.which
            self.pattern = "nth" if nth else "last"
            months = (add_months(first.replace(day=1), n) for n in range(2))
            first = next(d for d in (repeats.nth_day(x.year, x.month, name, nth) for x in months) if d >= first)
        self.first, self.last = first, first + ((self.last or first) - (self.first or first))

    def settle(self) -> None:
        vague = re.search(r"\b(?:next|this)\s+(?:week|month|year)\b(?!['’])", self.text, re.I)
        clock = self.now.hour * 60 + self.now.minute
        if (self.pattern or self.which) and not vague:
            self.start_on_a_day(clock)
        elif not self.first:
            if vague or self.repeat not in ("none", "daily") or self.start is None and self.repeat == "none":
                example = "the 1st" if self.repeat == "monthly" else "Jan 5" if self.repeat == "yearly" else "Tuesday or Jan 5"
                self.first = self.last = self.today
                raise Unclear(f"Which day? Add one, like {example}.")
            else:  # only a time, so the next time the clock says that
                self.first = self.last = self.today + timedelta(self.start is not None and self.start <= clock)
        elif self.repeat == "weekly" and self.first == self.last == self.today and self.start is not None and self.start <= clock:
            self.first = self.last = self.first + timedelta(7)
        until, self.until = self.until, None
        if until:
            self.until = resolve(*until, self.first)[1]

    def values(self) -> dict:
        """The same fields as the event form."""
        first, last, start, end = self.first or self.today, self.last or self.today, self.start, self.end
        if start is not None:
            end = start + 60 if end is None else end
            # Days after midnight move to the next date.
            first, last = first + timedelta(start // 1440), last + timedelta(end // 1440)
        clock = lambda m: "" if m is None else time(m // 60 % 24, m % 60).strftime("%H:%M")
        title, location = self.words()
        return {
            "title": title[:200], "location": location[:200], "first_day": first.isoformat(), "last_day": last.isoformat(),
            "all_day": "1" if start is None else "", "start_time": clock(start), "end_time": clock(end),
            "repeat": self.repeat, "until": self.until.isoformat() if self.until else "",
            "step": str(self.step), "pattern": self.pattern,
        }

    def words(self) -> tuple[str, str]:
        """What's left is the title. "at" or "@" and a name is the place, but "look at houses" isn't."""
        text, location = self.text, ""
        if m := re.search(r"\s(?:at\s+(?=(?:the\s+)?[A-Z0-9])|@\s*(?=\w))(.+?)(?=\s*(?:\0|,|$|\s(?:with|for|con|para)\s))", text):
            location, text = m[1], text[:m.start()] + text[m.end():]
        title = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(text.replace(CUT, " ").split()))
        title = re.sub(r"([,;:])[,;:.\s]*(?=[,;:.])", "", title).strip(" ,;:-")
        title = title[:-1] if title.endswith(".") and title.count(".") == 1 else title
        first = title.split(" ")[0]
        return (title[:1].upper() + title[1:] if first.islower() else title), location.strip(" .")


def read(text: str, now: datetime) -> tuple[dict, str]:
    """The event as form fields, and what's unclear about it, if anything."""
    changed = []
    if current() == "es":
        text, changed = typed.in_english(text[:LONGEST])
    reader = Reader(text, now)
    try:
        reader.read()
        values = reader.values()
        values |= {k: typed.put_back(values[k], changed) for k in ("title", "location")}
    except (OverflowError, ValueError):  # a year nobody has a calendar for
        day = now.date().isoformat()
        return {"title": reader.text.replace(CUT, " ")[:200], "location": "", "first_day": day, "last_day": day, "all_day": "1",
                "start_time": "", "end_time": "", "repeat": "none", "until": "",
                "step": "1", "pattern": ""}, "That date is too far away."
    problems = reader.problems
    if not values["title"] and not problems:
        problems = ["What is it? Add a name, like dentist."]
    return values, problems[0] if problems else ""


def describe(values: dict, today: date, clock) -> str:
    """When and where an event is, in words. `clock` turns a datetime into a time such as 3 pm."""
    def day(text: str) -> str:
        d = date.fromisoformat(text)
        ahead = (d - today).days
        written = write(d, "%a, %b %-d" if d.year == today.year or 0 <= ahead < 300 else "%a, %b %-d, %Y")
        return f"{say('Today' if ahead == 0 else 'Tomorrow')} ({written})" if ahead in (0, 1) else written

    def at(text: str) -> str:
        return clock(datetime.combine(today, time.fromisoformat(text)))

    first, last = values["first_day"], values["last_day"]
    if values["start_time"]:
        when = f"{day(first)}, {at(values['start_time'])} {say('to')} " + ("" if first == last else f"{day(last)}, ") + at(values["end_time"])
    else:
        when = day(first) + (f", {say('all day')}" if first == last else f" {say('to')} {day(last)}")
    if values["repeat"] != "none":
        when += f", {repeats.words(values)}"
        when += f" {say('until')} {day(values['until'])}" if values["until"] else ""
    return when + (", " + say("at {x}", x=values["location"]) if values["location"] else "")
