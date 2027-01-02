"""The "On this day" widget: a line from someone's own past, such as "A year ago: Beach trip with Sam".

It can hang on a wall, so it's careful. Reminders, events marked private, and anything that sounds like a doctor,
a funeral, a court or money never come up, and people can hide more words. When in doubt, it leaves an event out.
"""
from __future__ import annotations

import calendar
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property

from .languages import say
from .model import Event

MOST, MOST_HIDDEN = 3, 200
LONGEST = timedelta(31)  # anything longer, such as a school term, isn't about one day
OFTEN = 3  # what's on this many days is a routine, not a memory

# For these, the start of a word is enough. The place is checked for them too.
SENSITIVE = re.compile(r"""\b(?: doctor|physician|clinic|hospital|medic|therap|chemo|counsel|psych|dentist|dental|orthodon|surg(?:ery|eon|ical)|biops|ultrasound|vaccin
    | gyn|obgyn|prenatal|pregnan|midwi|fertil|miscarr|abort|cancer|oncolog|cardiolog|dermatolog|neurolog|urolog|radiolog|\w+ologist|optometr
    | dialys|rehab|detox|addict|alcoholic|sober|prescri|pharmac|injection|infusion|mammogra|colonoscop|diagnos|symptom|ovulat|covid|emergenc
    | funeral|memorial|burial|cremat|hospice|death|euthan|suicid|veterinar|divorc|custody|mediation|lawyer|attorney|legal|probat|parole|police
    | immigration|interview|terminat|layoff|severance|mortgage|bankrupt|cancel )""", re.IGNORECASE | re.VERBOSE)
# And these are whole words, in the title only: an address can have a Dr or a Court in it.
WORDS = re.compile(r"""\b(?: dr|gp|mri|x[ -]?ray|er|icu|ivf|iud|std|sti|hiv|aids|aa|na|pt|scan|scans|blood|labs?|test\ results?|check-?\ ?ups?|physical|period|refill|shots?
    | planned\ parenthood|recovery|vet|vigil|died|dies|passed\ away|court|hearing|jail|prison|break-?\ ?up|separation|laid\ off|fired|hr
    | performance\ review|bank|loan|debt|tax|taxes|private|confidential|personal )\b""", re.IGNORECASE | re.VERBOSE)
DULL = re.compile(r"""\b(?: meetings?|sync|stand-?\ ?up|scrum|sprint|retro|1[:-]1|1\ on\ 1|one[ -](?:on|to)[ -]one|check-?\ ?in|calls?|deadline|due|busy|hold
    |blocked|focus\ time|out\ of\ office|ooo|shift|webinar|training|deploy|planning|no\ title)\b""", re.IGNORECASE | re.VERBOSE)


# The same in Spanish. Both are always checked, since plenty of people write in both.
SENSITIVE_ES = re.compile(r"""\b(?: m[eé]dic|cl[ií]nic|terap|psic|psiq|ortodon|ciru[gj]|operaci|ultrasonido|ecograf|vacun|ginec|embaraz|parter|f[eé]rtil|aborto
    | c[aá]ncer|quimio|di[aá]lisis|desintox|adicci|alcoh[oó]l|farmac|inyecci|mamograf|s[ií]ntoma|ovulaci|urgenc|entierro|velorio|sepelio|cremaci|muert|falleci
    | eutanas|divorci|custodia|mediaci|abogad|notar[ií]|juzgad|tribunal|juicio|polic[ií]|migraci|inmigraci|entrevista|despido|finiquito|hipotec|bancarrot|cancelar
    | \w+[oó]log[oa] )""", re.IGNORECASE | re.VERBOSE)
WORDS_ES = re.compile(r"""\b(?: dra|cita|resonancia|tomograf[ií]a|an[aá]lisis|sangre|examen|ex[aá]menes|regla|per[ií]odo|receta\ m[eé]dica|vih|diu|misa|luto|audiencia|c[aá]rcel
    | prisi[oó]n|separaci[oó]n|ruptura|pante[oó]n|cementerio|rr\.?hh|banco|pr[eé]stamo|deudas?|impuestos?|privad[oa]|confidencial )\b""", re.IGNORECASE | re.VERBOSE)
DULL_ES = re.compile(r"""\b(?: juntas?|reuni[oó]n|reuniones|llamadas?|fecha\ l[ií]mite|entregar?|ocupad[oa]|bloquead[oa]|guardia|turno|capacitaci[oó]n|planeaci[oó]n|seguimiento
    | sin\ t[ií]tulo )\b""", re.IGNORECASE | re.VERBOSE)
NEVER = ((SENSITIVE, SENSITIVE_ES), (WORDS, DULL, WORDS_ES, DULL_ES))  # for the title and place, and for the title only


@dataclass(frozen=True)
class Memory:
    when: str  # "A year ago"
    title: str


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def hides(words: str, title: str) -> bool:
    """Whether a title has these words in it, whatever the capitals or punctuation."""
    plain = _plain(words)
    return f" {plain} " in f" {_plain(title)} " if plain else words.strip() == title.strip()


def earlier(day: date, months: int) -> date:
    """The same day some months before, or the last one of a shorter month."""
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _worth(e: Event) -> tuple:
    """What's nicest to look back on: days off and trips, then evenings and weekends, then the longest."""
    return e.is_bar, e.start.hour >= 17 or e.start.weekday() > 4, e.end - e.start, e.title


class Past:
    def __init__(self, found: list[tuple[Event, dict | None]], hidden: list[str] = (), holidays: set[str] = frozenset()):
        """`found` are events with their rows, as in server.all_events. They should go on past today, which shows what keeps coming back."""
        self.hidden, self.holidays = hidden, holidays
        self.first = min((e.first_day.year for e, _ in found), default=None)
        self.titles, self.starts, self.longer = defaultdict(set), defaultdict(list), []
        for e, row in found:
            day = e.first_day
            self.titles[e.title].add(day)
            if e.last_day == day:
                self.starts[day].append((e, row or {}))
            elif e.end - e.start <= LONGEST:
                self.longer.append((e, row or {}))

    @cached_property
    def days(self) -> dict[str, set[date]]:
        """When there's something with each title, however it's written."""
        found = defaultdict(set)
        for title, days in self.titles.items():
            found[_plain(title)] |= days
        return found

    def _fits(self, e: Event, row: dict) -> bool:
        return not (
            e.quiet or e.private or row.get("reminder") or row.get("series") or row.get("repeat", "none") != "none"
            or e.end - e.start > LONGEST or e.title in self.holidays or len(self.days[_plain(e.title)]) >= OFTEN
            or any(p.search(f"{e.title}\n{e.location}") for p in NEVER[0]) or any(p.search(e.title) for p in NEVER[1]) or any(hides(h, e.title) for h in self.hidden))

    def _best(self, day: date) -> Event | None:
        there = self.starts.get(day, []) + [(e, row) for e, row in self.longer if e.on(day)]
        return max((e for e, row in there if self._fits(e, row)), key=_worth, default=None)

    def on(self, today: date) -> list[Memory]:
        """One for each year with something on this day. If there's none, the closest thing to it, or nothing."""
        years = []
        for n in range(1, today.year - (self.first or today.year) + 1):
            if best := self._best(earlier(today, 12 * n)):
                years.append(Memory(say("A year ago") if n == 1 else say(f"{n} years ago"), best.title))
        if years:
            return years[:MOST]
        near = [("A year ago this week", earlier(today, 12) + timedelta(by)) for by in (-1, 1, -2, 2, -3, 3)]
        near += [(when, earlier(today, n)) for when, n in (("Six months ago", 6), ("Three months ago", 3), ("A month ago", 1))]
        return next(([Memory(say(when), best.title)] for when, day in near if (best := self._best(day))), [])
