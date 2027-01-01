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


def names_pattern(name: str) -> str:
    return "|".join(ENGLISH[re.match(r"%\w", name)[0]])


def part(english: str, language: str) -> str:
    """The name of a day or a month, such as "Tuesday" or "Jan", in another language."""
    for kind, names in ENGLISH.items():
        if english in names:
            return NAMES[language][kind][names.index(english)]
    return english


def write(day: date, pattern: str) -> str:
    """strftime in the language of whoever it's for. Numbers stay as they are, and the order is up to the sentence around it."""
    from . import USUAL, current
    language = current()
    if language == USUAL:
        return day.strftime(pattern)
    return "".join(part(day.strftime(bit), language) if bit in ENGLISH else day.strftime(bit) if "%" in bit else bit
                   for bit in re.split(r"(%[aAbB])", pattern) if bit)
