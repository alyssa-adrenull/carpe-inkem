"""The site in Spanish, and what any language after it has to get right."""
import dataclasses
import re
import sys
from datetime import date, datetime

import pytest
from test_accessible import NO_CHOICE, fill, problems
from test_carpeinkem import app, client, household, today  # noqa: F401

from carpeinkem import cards, daily, decor, holidays, memories, palettes, puns, quick
from carpeinkem.languages import FILES, LANGUAGES, PLACE, USUAL, Words, best, dates, find, in_scripts, mark_words, own, say, sentences, speaking, typed, use
from carpeinkem.languages import pages
from carpeinkem.languages.pages import script_words

OTHERS = [code for code in LANGUAGES if code != USUAL]
TAG = re.compile(r"</?[a-z]+\d*>")


@pytest.fixture(autouse=True)
def english_again():
    """A request here leaves its language behind, which the next one on the real site would replace."""
    use(USUAL)
    yield
    use(USUAL)


@pytest.fixture
def spanish(client):  # noqa: F811
    client.post("/settings", data={"language": "es", "back": "settings"})
    return client


# The files


@pytest.mark.parametrize("language", OTHERS)
def test_every_sentence_has_a_translation(language):
    assert find.lacks(language) == {}


@pytest.mark.parametrize("language", OTHERS)
def test_a_translation_fills_in_the_same_things(language):
    for key, text in [*sentences(language).items(), *in_scripts(language).items()]:
        places, filled = ({n for n, _ in PLACE.findall(t)} for t in (key, text))
        # A date can leave a part out, and {%A} says where a whole one goes.
        assert {n for n in filled if "%" not in n} <= places, key
        assert {n for n in places - filled if "%" not in n} <= {"s", "ending", "get"}, key  # of a plural, or of a number like 3rd
        assert sorted(TAG.findall(key)) == sorted(TAG.findall(text)), key
    assert not any("!}" in text for text in in_scripts(language).values())


# What's in the tables of the code but isn't shown as it is, or has its own version in each language.
SKIP = {"TABLES", "FIELDS", "REGISTRY", "_NOBODY", "KEY_FILE", "OF_THIS_SERVER", "COMMANDS", "TIDY_GOOGLE", "CALENDARS", "OCCASIONS", "LEFT_OUT", "SITE_LEFT_OUT", "ZONES",
        "STEP", "WHICH_DAY", "YEAR", "DATES", "_HUES", "_READY", "BY_SITE", "PUNS", "SPECIAL", "QUOTES", "WORDS", "BIRTHDAY", "LOVE", "ANY", "LANGUAGES", "DEFAULTS", "WEIGHTS", "COUNTRIES", "FILES", "DEVICES"}
SAME = {"A4", "A5", "Atkinson Hyperlegible", "Atkinson", "Playpen", "Courier"}


def words_in(value, deep=0):
    if isinstance(value, Words):
        yield value
    elif isinstance(value, dict) and deep < 7:
        for v in value.values():
            yield from words_in(v, deep + 1)
    elif isinstance(value, (list, tuple)) and deep < 7:
        for v in value:
            yield from words_in(v, deep + 1)
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        for f in dataclasses.fields(value):
            yield from words_in(getattr(value, f.name), deep + 1)


@pytest.mark.parametrize("language", OTHERS)
def test_every_word_in_the_tables_of_the_code_has_a_translation(app, language):  # noqa: F811
    mark_words()
    known, lacking = sentences(language), set()
    puns_on_cards = set(words_in([cards.BIRTHDAY, cards.LOVE, cards.ANY]))
    with speaking(language):
        for name, module in list(sys.modules.items()):
            if name.startswith("carpeinkem.") and ".languages" not in name:
                for key, value in vars(module).items():
                    if key.isupper() and key not in SKIP and not (key == "CHOICES" and name.endswith("server")):
                        lacking |= {f"{key}: {w}" for w in words_in(value) if w not in known and f"{w.about}: {w}" not in known and say(w) == w and w not in SAME | puns_on_cards}
    assert lacking == set()


@pytest.mark.parametrize("language", OTHERS)
def test_what_a_language_has_of_its_own(language):
    with speaking(language):
        assert all(len(line[-1]) <= 80 for line in own("puns"))
        assert all(len(line) == 2 for line in own("quotes")) and all(len(line) == 3 for line in own("words"))
        for who, front, inside, picture, color in own("cards"):
            assert who in ("birthday", "love", "any") and picture in decor.STICKERS and color in palettes.HUES
            assert len(front) <= cards.LONGEST["front"] and len(inside) <= cards.LONGEST["inside"]
        assert len(own("puns")) >= 40 and len(own("cards")) >= 20
        for day in (date(2027, 1, 1), date(2027, 5, 9)):
            assert puns.for_day(day) in {line[-1] for line in own("puns")}
            assert daily.word_for(day) in own("words") and daily.quote_for(day) in own("quotes")


# Looking sentences up


def test_sentences_with_something_filled_in():
    with speaking("es"):
        assert say("4 years ago") == "Hace 4 años"
        assert say("On {name}", name="Today") == "En Today"  # what someone typed stays
        assert say("There is no such sentence here.") == "There is no such sentence here."
        assert dates.write(date(2027, 1, 5), "%A, %B %-d") == "martes 5 de enero"
        assert dates.heading(date(2027, 1, 5), "%A, %B %-d") == "Martes 5 de enero"
    assert say("4 years ago") == "4 years ago"
    assert dates.write(date(2027, 1, 5), "%A, %B %-d") == "Tuesday, January 5"


def test_scripts_keep_working():
    code = "const a = 'Copied', b = `That's ${f({ x: 'Copied' })} where you are.`; // Copied"
    out = script_words(code, "es")
    assert "'Copiado'" in out and "${f({ x: 'Copiado' })}" in out and out.endswith("// Copied")


def test_the_language_a_browser_asks_for():
    assert best("es-MX,es;q=0.9,en;q=0.8") == "es"
    assert best("en-US,en;q=0.9,es;q=0.1") == best("de-DE,de") == best("") == best("x;q=y, ;;,") == "en"
    assert best("de,es;q=0.5") == "es"


# The site


def test_choosing_a_language(app, client):  # noqa: F811
    assert '<html lang="en">' in client.get("/settings").text
    client.post("/settings", data={"language": "es", "back": "settings"})
    page = client.get("/settings").text
    assert '<html lang="es">' in page and "Ajustes" in page and ">Settings<" not in page
    client.post("/settings", data={"language": "xx", "back": "settings"})
    assert app.store.settings()["language"] == "es"


def test_visitors(app):  # noqa: F811
    guest = app.test_client()
    assert "Iniciar sesión" in guest.get("/login", headers={"Accept-Language": "es-MX,es;q=0.9"}).text
    page = guest.get("/login")
    assert "Sign in" in page.text and 'href="?lang=es"' in page.text and "Set-Cookie" not in page.headers
    picked = guest.get("/login?lang=es")
    assert "language=es" in picked.headers["Set-Cookie"] and "HttpOnly" in picked.headers["Set-Cookie"]
    assert "Iniciar sesión" in guest.get("/login").text  # from then on
    assert guest.get("/login?lang=<script>").status_code == 200


def test_what_someone_typed_is_never_translated(app, spanish):  # noqa: F811
    for title in ("Today", "Settings", "4 years ago", "Happy birthday!", "{name} <b>Sign out</b>"):
        spanish.post("/someday", data={"title": title})
    page = spanish.get("/someday").text
    assert all(f">{title}<" in page for title in ("Today", "Settings", "4 years ago", "Happy birthday!"))
    assert "{name} &lt;b&gt;Sign out&lt;/b&gt;" in page
    assert "Algún día" in page


def test_no_marks_are_left(app, spanish):  # noqa: F811
    spanish.post("/someday", data={"title": "a\ufdd0b\ufdd1c\ufdd2d\ufdd3e"})
    for path in ("/", "/someday", "/more", "/widgets", "/privacy", "/search?q=a", "/look"):
        page = spanish.get(path)
        assert page.status_code == 200 and not re.search("[\ufdd0-\ufdd3]", page.text), path


@pytest.mark.parametrize("language", OTHERS)
def test_every_page_works_and_has_nothing_left_out(app, client, household, language, monkeypatch):  # noqa: F811
    """Opens every page with something on it, and checks that each sentence was found, and that a screen reader gets its words too."""
    fill(app, client)
    client.post("/quick", data={"text": "Yoga every tuesday 7am"})
    client.post("/settings", data={"language": language, "back": "settings"})
    monkeypatch.setattr(pages, "missing", set())
    urls = ["/", "/?tour=1", *sorted({r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - NO_CHOICE), "/trips/1", "/collections/1", "/find/1",
            "/events/1/invite", "/schedules/1", "/schedules/2", "/countdowns/1", "/cards/birthday", f"/year/{today().year}", "/paper/timetable?fill=1", "/nothing-here"]
    wrong = {}
    for url in urls:
        answer = client.get(url, headers={"Accept": "text/html"})
        assert answer.status_code < 400 or answer.status_code == 404, url  # some pages are only there once the server is set up for them
        if answer.mimetype == "text/html" and answer.status_code not in (301, 302):
            if found := problems(answer.text) + unlike_its_label(answer.text) if "tour" not in url else []:  # a script fills in the tour
                wrong[url] = found
    assert not wrong, "\n".join(f"{url}: {w}" for url, found in wrong.items() for w in found)
    left = {k for k in pages.missing if re.search(r"[A-Za-z]{2} [a-z]{2}", re.sub(r"\{[^{}]*\}|<[^<>]*>", "", k))} - find.NOT_WORDS
    assert {k for k in left if not find.A_SELECTOR.search(k.removeprefix("script: "))} == set()


def unlike_its_label(page):
    """Someone who talks to their computer says the word they see on a button, so its label starts with that."""
    return [f"{seen!r} is called {label!r}" for label, seen in re.findall(r'<button [^>]*aria-label="([^"]*)"[^>]*>([^<>]*[a-z][^<>]*)</button>', page) if not label.lower().startswith(seen.strip().lower())]


def test_alerts_and_cards_are_in_someones_language(app, spanish):  # noqa: F811
    page = spanish.get("/cards/birthday").text
    assert "¡Feliz cumpleaños!" in page and own_front(page)
    spanish.post("/big-days", data={"kind": "birthday", "name": "Lucía", "month": "1", "day": "12", "year": "1990"})
    assert "Cumpleaños de Lucía" in spanish.get("/big-days").text


def own_front(page):
    with speaking("es"):
        return re.search(r'data-field="front">([^<]*)<', page)[1] in {line[1] for line in own("cards")}


def test_on_this_day_changes_with_the_language(app, client):  # noqa: F811
    day = memories.earlier(today(), 12)
    app.store.save_event({"title": "Picnic by the lake", "location": "", "first_day": str(day), "last_day": str(day), "start_time": None, "end_time": None, "repeat": "none", "until": None})
    client.post("/widgets/pick", data={})
    assert "A year ago" in client.get("/widgets").text
    client.post("/settings", data={"language": "es", "back": "settings"})
    page = client.get("/widgets").text
    assert "Hace un año" in page and "A year ago" not in page


@pytest.mark.parametrize("title", ["Cita con la doctora", "Médico", "Funeral de la abuela", "Junta con el banco", "Terapia", "Audiencia en el juzgado", "Ginecóloga", "Entrevista de trabajo"])
def test_on_this_day_leaves_out_the_same_things_in_spanish(title):
    assert any(p.search(title) for some in memories.NEVER for p in some)


@pytest.mark.parametrize("title", ["Picnic en el lago", "Cumpleaños de Leo", "Viaje a Oaxaca", "Cena con Sofía", "Fiesta de despedida", "Concierto"])
def test_on_this_day_keeps_the_nice_things_in_spanish(title):
    assert not any(p.search(title) for some in memories.NEVER for p in some)


def test_holidays():
    with speaking("es"):
        found = [e.title for e in holidays.between("MX", date(2027, 12, 1), date(2027, 12, 31))]
    assert any("Navidad" in name for name in found)


# Typing events in Spanish

NOW = datetime(2027, 1, 5, 10)  # a Tuesday
TYPED = {
    "dentista el martes a las 3 de la tarde": ("Dentista", "2027-01-12", "15:00"),
    "Cena con Ana mañana a las 8 de la noche": ("Cena con Ana", "2027-01-06", "20:00"),
    "pasado mañana reunión 10:30": ("Reunión", "2027-01-07", "10:30"),
    "cumpleaños de Sam 5 de mayo": ("Cumpleaños de Sam", "2027-05-05", ""),
    "viaje 25/12/2027": ("Viaje", "2027-12-25", ""),
    "cita el próximo lunes a las 4 y media": ("Cita", "2027-01-11", "16:30"),
    "película esta noche a las 9 menos cuarto": ("Película", "2027-01-05", "20:45"),
    "siesta mañana a las 3 por media hora": ("Siesta", "2027-01-06", "15:00"),
    "dentist tuesday 3pm": ("Dentist", "2027-01-12", "15:00"),  # English still works
}


@pytest.mark.parametrize("text", TYPED)
def test_typing_in_spanish(text):
    with speaking("es"):
        values, problem = quick.read(text, NOW)
    assert not problem
    assert (values["title"], str(values["first_day"]), values["start_time"] and str(values["start_time"])[:5]) == TYPED[text]


def test_more_typing_in_spanish():
    with speaking("es"):
        place, _ = quick.read("café en Café Luna con Ana el sábado a las 11", NOW)
        twice, _ = quick.read("yoga todos los lunes y miércoles a las 7 de la mañana", NOW)
        nothing, problem = quick.read("comprar pan", NOW)
    assert (place["title"], place["location"]) == ("Café con Ana", "Café Luna")
    assert twice["repeat"] == "weekly"
    assert problem
    values, _ = quick.read("dentista martes 3pm", NOW)  # only for people who read the site in Spanish
    assert "martes" in values["title"]
    assert typed.in_english("Programa de la mañana")[0] == "Programa de la mañana"


def test_the_guide_is_there():
    assert (FILES.parent.parent / "docs" / "languages.md").exists()
