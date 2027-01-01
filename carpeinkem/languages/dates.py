"""The names of days and months, by language. Dates in the code are written with strftime, in English."""
from __future__ import annotations

import re
from datetime import date

ENGLISH = {
    "%A": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
    "%B": "January February March April May June July August September October November December".split(),
}
ENGLISH |= {"%a": [d[:3] for d in ENGLISH["%A"]], "%b": [m[:3] for m in ENGLISH["%B"]]}
NAMES = {
    "es": {
        "%A": "lunes martes miércoles jueves viernes sábado domingo".split(),
        "%B": "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(),
        "%a": "lun mar mié jue vie sáb dom".split(),
        "%b": "ene feb mar abr may jun jul ago sept oct nov dic".split(),
    },
}

# A whole date, where the order isn't the same as in English. %-d is the day without a zero in front.
ORDER = {
    "es": {
        "%B %-d": "%-d de %B", "%b %-d": "%-d %b", "%a, %b %-d": "%a %-d %b", "%A, %B %-d": "%A %-d de %B",
        "%B %-d, %Y": "%-d de %B de %Y", "%b %-d, %Y": "%-d %b %Y", "%a, %b %-d, %Y": "%a %-d %b %Y", "%A, %B %-d, %Y": "%A %-d de %B de %Y",
        "%B %Y": "%B de %Y",
    },
}


def names_pattern(name: str) -> str:
    return "|".join(ENGLISH[re.match(r"%\w", name)[0]])


def part(english: str, language: str) -> str:
    """The name of a day or a month, such as "Tuesday" or "Jan", in another language."""
    for kind, names in ENGLISH.items():
        if english in names and language in NAMES:
            return NAMES[language][kind][names.index(english)]
    return english


def write(day: date, pattern: str) -> str:
    """strftime in the language of whoever it's for."""
    from . import USUAL, current
    language = current()
    pattern = ORDER.get(language, {}).get(pattern, pattern).replace("%-d", str(day.day))
    if language == USUAL:
        return day.strftime(pattern)
    return "".join(part(day.strftime(bit), language) if bit in ENGLISH else day.strftime(bit) if "%" in bit else bit
                   for bit in re.split(r"(%[aAbB])", pattern) if bit)


def heading(day: date, pattern: str) -> str:
    """For the start of a line, with a capital in every language."""
    words = write(day, pattern)
    return words[:1].upper() + words[1:]
