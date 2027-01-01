"""Events typed in Spanish, such as "dentista martes 3pm", for quick.py, which reads English.

The words for days, times and repeats are put in English and the rest is left alone. What quick.py had no use for is
put back the way it was typed, so none of this ends up in a title.
"""
from __future__ import annotations

import re
import unicodedata

from .dates import ENGLISH

NUMBERS = {w: n for n, w in enumerate("un dos tres cuatro cinco seis siete ocho nueve diez once doce".split(), 1)} | {"una": 1, "uno": 1, "quince": 15}
N = rf"(?:\d{{1,3}}|{'|'.join(NUMBERS)})"
DAYS = {"lunes": 0, "martes": 1, "miercoles": 2, "jueves": 3, "viernes": 4, "sabados": 5, "sabado": 5, "domingos": 6, "domingo": 6,
        "lun": 0, "mie": 2, "jue": 3, "vie": 4, "sab": 5, "dom": 6}  # mar is also the sea, and March
DAY = rf"(?:{'|'.join(DAYS)})\b\.?"
MONTHS = ("ene(?:ro)?", "feb(?:rero)?", "mar(?:zo)?", "abr(?:il)?", "may(?:o)?", "jun(?:io)?", "jul(?:io)?", "ago(?:sto)?", "sep(?:t|tiembre)?|setiembre", "oct(?:ubre)?", "nov(?:iembre)?", "dic(?:iembre)?")
MONTH = rf"(?:{'|'.join(MONTHS)})\b\.?"
WHICH = {"primer": "first", "segundo": "second", "tercer": "third", "cuarto": "fourth", "ultimo": "last"}
UNITS = {"dia": "day", "semana": "week", "mes": "month", "ano": "year", "trimestre": "quarter", "hora": "hour", "minuto": "minute", "min": "minute", "h": "hour"}
UNIT = r"(dia|semana|mes|ano|trimestre)(?:e?s)?\b"
LENGTH = r"(hora|minuto|min|h)s?\b"
EVERY = r"(?:cada|todos\s+los|todas\s+las)"
NTH = r"(?:\.?º|\.?°|ro|o)?"
AFTER = r"(?=\s*(?:$|[,;.\d@]|a\s+las?\b|a\s+(?:mediodia|medianoche)|al\s+mediodia|de\s+\d|desde\b|hasta\b|por\b|en\b))"  # what can come after "el 5"


def day(word: str) -> str:
    return ENGLISH["%A"][DAYS[word.rstrip(".")]]


def month(word: str) -> str:
    return ENGLISH["%B"][next(i for i, m in enumerate(MONTHS) if re.fullmatch(m, word.rstrip(".")))]


def number(word: str) -> int:
    return NUMBERS.get(word) or int(word)


def nth(n: str) -> str:
    return n + ("th" if n in ("11", "12", "13") else {"1": "st", "2": "nd", "3": "rd"}.get(n[-1], "th"))


def clock(m: re.Match) -> str:
    """3, 3:30, 3 y media, 3 menos cuarto, 15 h, and which part of the day."""
    hour, minute, said = int(m["h"]), m["m"] or "", m["more"] or ""
    if "menos" in said:
        hour, minute = (hour - 1) or 12, "45" if "cuarto" in said else f"{60 - int(re.search(r'[0-9]+', said)[0]):02}"
    elif said:
        minute = "30" if "media" in said else "15" if "cuarto" in said else f"{int(re.search(r'[0-9]+', said)[0]):02}"
    half, part = (m["half"] or "")[:1], m["part"] or ""
    if "noche" in part and hour == 12:
        return "midnight"
    if part and not half and hour <= 12:
        half = "a" if "manana" in part or "madrugada" in part or "noche" in part and hour < 5 else "p"
    if m["hs"] and not minute:
        minute = "00"
    return f"{hour}{minute and ':' + minute}{half and half + 'm'}"


PART = r"(?:\s*(?:de\s+la|por\s+la|en\s+la|del)\s+(?P<part>manana|madrugada|tarde|noche|mediodia)\b)?"
TIME = (r"(?P<h>\d{1,2})(?:[:.](?P<m>\d\d))?(?P<more>\s+y\s+(?:media|cuarto|\d{1,2})\b(?!\s+(?:de|personas))|\s+menos\s+(?:cuarto|\d{1,2})\b)?"
        r"(?:\s*(?P<hs>h(?:oras|rs?|s)?)\b\.?)?(?:\s*(?P<half>[ap])\s?\.?\s?m\b\.?)?(?:\s+en\s+punto\b)?" + PART)
CLOCK_ENDS = r"(?![\w:/%])"


def times(m: re.Match) -> str:
    """From one time to another, which share the part of the day if only the last one says it."""
    a, b = (re.fullmatch(TIME, x.strip()) for x in (m["a"], m["b"]))
    if not a or not b:
        return m[0]
    return f"{'between' if m[0].startswith('entre') else 'from'} {clock(a)} {'and' if m[0].startswith('entre') else 'to'} {clock(b)}"


BARE = re.sub(r"\(\?P<\w+>", "(?:", TIME)  # without names, to be in a pattern twice
SOME_DAYS = rf"{DAY}(?:\s*(?:,|y|e)\s*(?:los\s+)?{DAY})*"


def some_days(text: str) -> str:
    return " and ".join(day(d) for d in re.findall(DAY, text))


# What's looked for, in order, and what takes its place. It's compared without accents and in small letters.
SWAPS = [
    # Repeats
    (rf"\b(?:el\s+|{EVERY}\s+)?(primer|segundo|tercer|cuarto|ultimo)\s+({DAY})\s+(?:de\s+(?:cada|todos\s+los)\s+mes(?:es)?|del\s+mes)\b", lambda m: f"every month on the {WHICH[m[1]]} {day(m[2])}"),
    (rf"\b{EVERY}\s+(primer|ultimo)\s+({DAY})", lambda m: f"every month on the {WHICH[m[1]]} {day(m[2])}"),
    (r"\b(?:(?:todos\s+)?(?:los\s+)?dias\s+(?:de\s+(?:la\s+)?semana|laborables|habiles)|entre\s+semana|(?:de\s+)?lunes\s+a\s+viernes)\b", lambda m: "every weekday"),
    (rf"\b(?:{EVERY}|los)\s+fin(?:es)?\s+de\s+semana\b", lambda m: "every weekend"),
    (rf"\bde\s+({DAY})\s+a\s+({DAY})", lambda m: f"every {day(m[1])} to {day(m[2])}"),
    (rf"\bcada\s+(?:otro|2|dos)\s+({DAY})", lambda m: f"every other {day(m[1])}"),
    (rf"\b(?:{EVERY}|los)\s+(?:dias\s+)?({SOME_DAYS})", lambda m: f"every {some_days(m[1])}"),
    (r"\b(?:cada\s+(?:quince|15)\s+dias|quincenalmente|cada\s+quincena)\b", lambda m: "every 2 weeks"),
    (r"\b(?:cada\s+tercer\s+dia|(?:un\s+)?dia\s+(?:si\s+y\s+(?:otro|un\s+dia)\s+no|por\s+medio))\b", lambda m: "every 2 days"),
    (r"\b(?:a\s+diario|diariamente)\b", lambda m: "every day"),
    (r"\b(semanal|mensual|anual|trimestral)mente\b", lambda m: {"semanal": "every week", "mensual": "every month", "anual": "every year", "trimestral": "every quarter"}[m[1]]),
    (rf"\b(?:el\s+)?(?:dia\s+)?(\d{{1,2}}){NTH}\s+de\s+(?:cada\s+mes|todos\s+los\s+meses)\b", lambda m: f"every month on the {nth(m[1])}"),
    (rf"\b(?:{EVERY})\s+(?:dias?\s+)?(\d{{1,2}}){NTH}\s+de\s+({MONTH})", lambda m: f"every {month(m[2])} {m[1]}"),
    (rf"\bcada\s+({N})\s+{UNIT}", lambda m: f"every {number(m[1])} {UNITS[m[2]]}s"),
    (rf"\b{EVERY}\s+{UNIT}", lambda m: f"every {UNITS[m[1]]}"),
    (rf"\b(?:cada|todos\s+los)\s+(?:dias?\s+)?(\d{{1,2}}){NTH}{AFTER}", lambda m: f"every month on the {nth(m[1])}"),
    # Lengths and how long from now
    (rf"\b(?:dentro\s+de|en)\s+media\s+hora\b", lambda m: "in half an hour"),
    (rf"\b(?:(?:por|durante)\s+)?una\s+hora\s+y\s+media\b", lambda m: "for 1.5 hours"),
    (rf"\b(?:(?:por|durante)\s+)?({N})\s+horas\s+y\s+media\b", lambda m: f"for {number(m[1])}.5 hours"),
    (rf"\b(?:por|durante)\s+media\s+hora\b", lambda m: "for half an hour"),
    (rf"\b(?:dentro\s+de|en)\s+({N})\s*{UNIT}", lambda m: f"in {number(m[1])} {UNITS[m[2]]}s"),
    (rf"\b(?:dentro\s+de|en)\s+({N})\s*{LENGTH}", lambda m: f"in {number(m[1])} {UNITS[m[2]]}s"),
    (rf"\b(?:por|durante)\s+({N})\s*{LENGTH}", lambda m: f"for {number(m[1])} {UNITS[m[2]]}s"),
    (rf"\b(?:por|durante)\s+({N})\s+(dia|semana|noche)s?\b", lambda m: f"for {number(m[1])} {(UNITS | {'noche': 'night'})[m[2]]}s"),
    # Dates
    (rf"\b(?:del?\s+|el\s+)?(\d{{1,2}}){NTH}\s*(?:al?|-)\s*(\d{{1,2}}){NTH}\s+(?:de\s+)?({MONTH})(?:\s*,?\s+(?:del?\s+)?((?:19|20)\d\d)\b)?", lambda m: f"{month(m[3])} {m[1]}-{m[2]}" + (f", {m[4]}" if m[4] else "")),
    (rf"\b(?:el\s+)?(?:dia\s+)?(primero|\d{{1,2}}){NTH}\s+(?:de\s+)?({MONTH})(?:\s*,?\s+(?:del?\s+)?((?:19|20)\d\d)\b)?", lambda m: f"{month(m[2])} {1 if m[1] == 'primero' else m[1]}" + (f", {m[3]}" if m[3] else "")),
    (rf"\b(enero|febrero|marzo|abril|mayo|junio|julio|agosto|sept?iembre|octubre|noviembre|diciembre)\s+(\d{{1,2}})\b(?![:/])", lambda m: f"{month(m[1])} {m[2]}"),
    (r"(?<![\w/.$-])(?:el\s+)?(\d{1,2})([/-])(\d{1,2})(?:\2(\d{4}|\d\d))?(?![\w/-])", lambda m: slashes(m)),
    (rf"\bel\s+(?:dia\s+)?(\d{{1,2}}){NTH}{AFTER}", lambda m: f"the {nth(m[1])}"),
    # Days
    (r"\bpasado\s+manana\b", lambda m: "day after tomorrow"),
    (r"\b(?:esta\s+noche|hoy\s+(?:en|por)\s+la\s+noche)\b", lambda m: "tonight"),
    (r"\besta\s+(manana|tarde)\b", lambda m: {"manana": "this morning", "tarde": "this afternoon"}[m[1]]),
    (r"\b(?:este|el)\s+fin\s+de\s+semana\b(?!\s+(?:que\s+viene|proximo))", lambda m: "this weekend"),
    (r"\b(?:el\s+)?(?:proximo\s+fin\s+de\s+semana|fin\s+de\s+semana\s+(?:que\s+viene|proximo))\b", lambda m: "next weekend"),
    (rf"\b(?:el\s+)?({DAY})\s+(?:de\s+)?(?:la\s+)?(?:proxima\s+semana|semana\s+(?:que\s+viene|proxima))\b", lambda m: f"{day(m[1])} next week"),
    (r"\b(?:la\s+)?(?:proxima\s+semana|semana\s+(?:que\s+viene|proxima))\b", lambda m: "next week"),
    (r"\b(?:el\s+)?(?:proximo\s+mes|mes\s+(?:que\s+viene|proximo))\b", lambda m: "next month"),
    (rf"\b(?:el\s+)?(?:proximo\s+({DAY})|({DAY})\s+(?:que\s+viene|proximo)\b)", lambda m: f"coming {day(m[1] or m[2])}"),
    (rf"\beste\s+({DAY})", lambda m: f"this {day(m[1])}"),
    (rf"\b(?:del|desde\s+el)\s+({DAY})\s+(?:al|hasta\s+el)\s+({DAY})", lambda m: f"{day(m[1])} to {day(m[2])}"),
    (rf"\b(?:a\s+partir\s+del|desde\s+el)\s+({DAY})", lambda m: f"starting {day(m[1])}"),
    (rf"\bhasta\s+(?:el\s+)?({DAY})", lambda m: f"until {day(m[1])}"),
    (rf"\b(?:el\s+)?({DAY})(?!\s*(?:santo|negro|de\s+ceniza|de\s+pascua|de\s+ramos))", lambda m: day(m[1])),
    (r"\bhoy\b", lambda m: "today"),
    # Times
    (rf"\b(?:de|desde|entre)\s+(?:las?\s+)?(?P<a>{BARE})\s*(?:a|y|hasta|-)\s+(?:las?\s+)?(?P<b>{BARE}){CLOCK_ENDS}", times),
    (r"\b(?:al?\s+(?:las\s+12\s+del\s+)?)mediodia\b", lambda m: "at noon"),
    (r"\ba\s+(?:la\s+)?medianoche\b", lambda m: "at midnight"),
    (rf"\bhasta\s+las?\s+{TIME}{CLOCK_ENDS}", lambda m: f"until {clock(m)}"),
    (rf"\b(?:a|desde)\s+las?\s+{TIME}{CLOCK_ENDS}", lambda m: f"at {clock(m)}"),
    (rf"(?<![\w:/.$#-]){TIME}{CLOCK_ENDS}", lambda m: clock(m) if m["hs"] or m["half"] or m["part"] or (m["m"] and m["more"]) else m[0]),
    (r"\b(?:por|en)\s+la\s+manana\b", lambda m: "in the morning"),
    (r"\b(?:por|en)\s+la\s+tarde\b", lambda m: "in the afternoon"),
    (r"\b(?:por|en)\s+la\s+noche\b", lambda m: "at night"),
    (r"\b(?<!la )manana\b", lambda m: "tomorrow"),
    (rf"\bhasta\s+(?:el\s+)?(?=(?:{'|'.join(ENGLISH['%B'])}|\d|the\b|tomorrow))", lambda m: "until "),
    (r"\b(?:a\s+partir\s+del?|desde(?:\s+el)?)\s+(?=(?:january|february|march|april|may|june|july|august|september|october|november|december|tomorrow|today)\b)", lambda m: "starting "),
]


def slashes(m: re.Match) -> str:
    """5/1 is the 5th of January. 1/25 can only be the other way around."""
    first, second, year = int(m[1]), int(m[3]), m[4]
    if m[2] == "-" and not year or not (1 <= min(first, second) <= 12 and max(first, second) <= 31):
        return m[0]
    if second <= 12:
        first, second = second, first
    return f"{first}/{second}" + (f"/{year}" if year else "")


def plain(text: str) -> str:
    """Without accents and in small letters, and just as long."""
    return "".join((unicodedata.normalize("NFD", c)[0].lower() + c)[0] for c in text)


def in_english(text: str) -> tuple[str, list[tuple[str, str]]]:
    """The text with its days and times in English, and what each of them was."""
    changed = []
    for pattern, turn in SWAPS:
        out, at = [], 0
        for m in re.finditer(pattern, plain(text), re.I):
            new = turn(m)
            if new == m[0] or not m[0]:
                continue
            out += [text[at:m.start()], new]
            changed.append((new, text[m.start():m.end()]))
            at = m.end()
        text = "".join(out) + text[at:]
    # A place is after "en", with a capital: "en la Clínica Sur".
    return re.sub(r"(?<=\s)en\s+(?:(?:el|la|los|las)\s+(?=[^\W\d_a-zñáéíóú])|(?=casa\s+de\b)|(?=[^\W\d_a-zñáéíóú]))", "@ ", text), changed


def put_back(text: str, changed: list[tuple[str, str]]) -> str:
    for new, was in reversed(changed):
        text = re.sub(rf"(?<!\w){re.escape(new.strip())}(?!\w)", lambda m: was.strip(), text, flags=re.I)
    return text
