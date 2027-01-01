"""The site in other languages.

Pages, messages and pictures are written in English, in the code. When someone picks another language, `say` and
pages.py in this folder look up each sentence in that language's files, languages/es/*.txt for Spanish. Nothing that
someone typed is ever looked up, and a sentence that isn't in the files stays in English.

To add a language: a folder with the same files, a line in LANGUAGES, and its dates in dates.py. docs/languages.md has the rest.
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path

LANGUAGES = {"en": "English", "es": "Español"}
USUAL = "en"
FILES = Path(__file__).parent
ONLY_WHOLE = ("scripts",)  # files whose sentences are only for the text in scripts

_now = ContextVar("language", default=USUAL)


def current() -> str:
    return _now.get()


def use(language: str) -> None:
    """For the rest of this request."""
    _now.set(language if language in LANGUAGES else USUAL)


@contextmanager
def speaking(language: str):
    """For what's inside the `with`, such as an alert for someone who isn't here."""
    before = _now.set(language if language in LANGUAGES else USUAL)
    try:
        yield
    finally:
        _now.reset(before)


def best(accepted: str) -> str:
    """The language for a visitor, from what their browser says it reads, such as "es-MX,es;q=0.9,en;q=0.8"."""
    wanted = []
    for n, part in enumerate(accepted[:500].split(",")):
        name, _, q = part.partition(";q=")
        try:
            wanted.append((-float(q or 1), n, name.strip().lower().split("-")[0]))
        except ValueError:
            continue
    return next((name for q, _, name in sorted(wanted) if name in LANGUAGES and q < 0), USUAL)


def read(path: Path) -> dict[str, str]:
    """The sentences in one file: English on a line, the translation on the next, and an empty line after. # starts a comment."""
    found, waiting = {}, None
    for number, line in enumerate(path.read_text("utf-8").split("\n"), 1):
        if waiting is None:
            if line and not line.startswith("# "):
                waiting = line
        elif not line:
            raise ValueError(f"{path.name}:{number}: nothing for {waiting!r}")
        else:
            found[waiting], waiting = line.replace("\\n", "\n"), None
    if waiting:
        raise ValueError(f"{path.name}: nothing for {waiting!r}")
    return {k.replace("\\n", "\n"): v for k, v in found.items()}


@lru_cache(maxsize=None)
def sentences(language: str) -> dict[str, str]:
    """Everything but what's in ONLY_WHOLE."""
    return {k: v for path in sorted((FILES / language).glob("*.txt")) if path.stem not in ONLY_WHOLE for k, v in read(path).items()}


@lru_cache(maxsize=None)
def in_scripts(language: str) -> dict[str, str]:
    path = FILES / language / "scripts.txt"
    return read(path) if path.exists() else {}


# A sentence has a place for each thing that's filled in, such as "{n} things today". The name says what goes there, and a
# translation can put them in another order. {%B} and the like are parts of a date, which are turned into the language.
PLACE = re.compile(r"\{([^{}\s]+?)(!?)\}")
LOOKS_LIKE = {"year": r"\d{4}", "day": r"\d{1,2}", "n": r"\d[\d,]*"}


def looks_like(name: str) -> str:
    """What to expect in a place, as a pattern."""
    from .dates import names_pattern
    return names_pattern(name) if name.startswith("%") else LOOKS_LIKE.get(re.sub(r"(?<=\D)\d+$", "", name), ".+?")


@lru_cache(maxsize=None)
def _patterns(language: str) -> list[tuple[re.Pattern, tuple[str, ...], str, str]]:
    """The sentences with places in them, the most exact ones first, each with a bit of text that has to be there."""
    found = []
    for key, text in sentences(language).items():
        if "<" in key or not PLACE.search(key):
            continue
        parts = PLACE.split(key)  # text, name and mark, over and over
        fixed = parts[::3]
        pattern = "".join(re.escape(t) + (f"({looks_like(parts[i * 3 + 1])})" if i * 3 + 1 < len(parts) else "") for i, t in enumerate(fixed))
        names = tuple(parts[1::3])
        exact = sum(map(len, fixed)) + sum(3 for n in names if looks_like(n) != ".+?")
        found.append((exact, re.compile(pattern, re.S), names, max(fixed, key=len), text))
    return [rest for _, *rest in sorted(found, key=lambda f: -f[0])]


def fill(text: str, values: dict[str, str], language: str) -> str:
    """Put the values in a translation. {name!} looks up the value too, for when it's the site's own words."""
    from .dates import part
    return PLACE.sub(lambda m: part(values[m[1]], language) if m[1].startswith("%") else _say(values[m[1]], language) if m[2] else values[m[1]], text)


@lru_cache(maxsize=20_000)
def _say(text: str, language: str) -> str:
    known = sentences(language)
    if text in known:
        return known[text]
    for pattern, names, needs, translation in _patterns(language):
        if needs in text and (m := pattern.fullmatch(text)):
            return fill(translation, dict(zip(names, m.groups())), language)
    return text


def say(text) -> str:
    """One of the site's own sentences, with everything filled in, in the language of whoever it's for."""
    language = _now.get()
    return text if language == USUAL or not text else _say(str(text), language)


def lines(text: str) -> str:
    """`say` for each line."""
    return "\n".join(map(say, text.split("\n")))
