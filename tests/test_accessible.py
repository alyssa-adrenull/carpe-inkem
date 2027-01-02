"""Every page works with a screen reader, a keyboard and low vision: the parts that can be checked without a browser."""
import re
from collections import Counter
from datetime import timedelta
from html.parser import HTMLParser

import pytest

from carpeinkem import palettes
from carpeinkem.server import css_colors
from test_carpeinkem import app, client, event, household, today  # noqa: F401

EMPTY = {"area", "br", "col", "hr", "img", "input", "link", "meta", "source", "path", "circle", "rect", "line", "stop", "wbr"}
NO_CHOICE = {"/screen.png", "/display.png", "/display", "/display/lists", "/google/back"}  # pictures and data. The display page is a picture on a wall.
QUIET = ("hidden", "submit", "button", "image")


class Page(HTMLParser):
    """What a page has, as a list of (tag, attributes, words, the tags it's in, whether it's hidden)."""
    def __init__(self, text):
        super().__init__()
        self.all, self.open = [], []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        one = (tag, dict(attrs), [], [t for t, *_ in self.open], self.unseen(attrs))
        self.all.append(one)
        if tag == "img" and dict(attrs).get("alt"):
            self.handle_data(dict(attrs)["alt"])
        if tag not in EMPTY:
            self.open.append(one)

    def handle_startendtag(self, tag, attrs):
        self.all.append((tag, dict(attrs), [], [t for t, *_ in self.open], self.unseen(attrs)))

    def unseen(self, attrs):
        """A script shows it later, often with its words, or it's only there for looks."""
        return any(one[4] for one in self.open) or "hidden" in dict(attrs) or dict(attrs).get("aria-hidden") == "true"

    def handle_endtag(self, tag):
        if tag in [t for t, *_ in self.open]:
            while self.open.pop()[0] != tag:
                pass

    def handle_data(self, data):
        for _, _, words, *_ in self.open:
            words.append(data)


def problems(text: str) -> list[str]:
    page = Page(text)
    found, ids = [], Counter(a["id"] for _, a, *_ in page.all if "id" in a)
    found += [f"two things have the id {i}" for i, n in ids.items() if n > 1]
    labels = {a["for"] for t, a, *_ in page.all if t == "label" and "for" in a}
    tags = Counter(t for t, *_ in page.all)
    if tags["h1"] != 1 or tags["main"] != 1 or not re.search(r"<title>\s*\S", text) or '<html lang="' not in text:
        found.append("it needs one h1, one main, a title and a language")
    if 'id="skip"' not in text or not ids["content"]:
        found.append("the link that skips the menu is gone")
    level = 0
    for tag, a, words, inside, unseen in page.all:
        if unseen:
            continue
        said = "".join(words).strip() or a.get("aria-label") or a.get("title") or a.get("aria-labelledby")
        where = f"<{tag} {' '.join(f'{k}={v!r}' for k, v in a.items() if k in ('id', 'class', 'name', 'href', 'type'))}>"
        if tag in ("button", "a", "summary", "legend") and not said:
            found.append(f"{where} says nothing")
        if tag in ("select", "textarea") or tag == "input" and a.get("type") not in QUIET:
            if "label" not in inside and not a.get("aria-label") and not a.get("aria-labelledby") and a.get("id") not in labels:
                found.append(f"{where} has no label")
        if tag == "img" and "alt" not in a:
            found.append(f"{where} has no alt")
        if tag == "dialog" and not (a.get("aria-label") or a.get("aria-labelledby") or a.get("id") == "big"):  # big gets its name when it opens
            found.append(f"{where} has no name")
        for name in "aria-labelledby", "aria-describedby", "aria-controls":
            found += [f"{where} points at {i}, which isn't there" for i in (a.get(name) or "").split() if not ids[i]]
        if re.fullmatch("h[1-6]", tag) and "dialog" not in inside:
            now = int(a.get("aria-level") or tag[1])
            if now > level + 1:
                found.append(f"{where} skips from heading level {level} to {now}")
            level = now
        if int(a.get("tabindex") or 0) > 0:
            found.append(f"{where} changes the order of the Tab key")
    return found


def fill(app, client):  # noqa: F811
    """Something on as many pages as possible, since an empty list hides what's wrong with a full one."""
    now, s = today(), app.store
    client.post("/tour/seen")  # its script fills in the words
    client.post("/events", data=event(title="Lunch", first_day=str(now + timedelta(1)), last_day=str(now + timedelta(1))))
    client.post("/reminders", data={"reminder": "medication", "title": "Vitamins", "first_day": str(now), "times": ["08:00"], "repeat": "daily", "alert": "0"})
    client.post("/bills", data={"kind": "subscription", "title": "News", "first_day": str(now + timedelta(3)), "repeat": "monthly", "ahead": "7"})
    client.post("/pets", data={"name": "Miso", "kind": "cat"})
    client.post("/moods", data={"day": str(now), "color": "blue"})
    client.post("/checkin/settings", data={"pace": "daily"})
    for more in {"kind": "shifts", "title": "Ward", "rota": "4-4"}, {"kind": "school", "title": "School", "cycle": "w1"}:
        client.post("/schedules", data=more | {"first_day": str(now)})
    client.post("/schedules/2/parts", data={"title": "Math", "start_time": "08:00", "end_time": "09:00", "day": "0"})
    client.post("/countdowns", data={"title": "Wedding", "day": str(now + timedelta(40)), "start": "", "zone": "America/New_York", "icon": "💍", "theme": "rose", "note": "", "host": "Me"})
    client.post("/focus", data={"title": "Read", "minutes": "45"})
    client.post("/looks", data={"name": "Cozy", "parts": ["colors", "font"]})
    client.post("/screens/add", data={"kind": "eink", "name": "Desk"})
    s.add_big_days([("birthday", "Robin", 0, 5, 1, 1990)])
    s.gifts.add(s.big_days()[0]["id"], "Map")
    s.lists.add_todo("Stamps", 0)
    s.lists.add_groceries(["milk"])
    s.lists.save_dinners({now: "Curry"}, now)
    s.lists.save_meal("Pilau", ["rice"])
    s.lists.add_note("Hello", None)
    s.lists.add_habit("Read")
    s.routines.add("morning", ["Stretch"])
    s.someday.add("Dive")
    s.collections.add("Places", True, [{"title": "Stone Town", "note": ""}])
    s.trip_plans.add({"title": "Lisbon", "first_day": now, "last_day": now + timedelta(2), "note": "", "shown": 1}, ["Passport"])
    s.journal.save(now, "A good day", "")
    s.small_wins.add(now, "Booked it")
    s.goals.add(now.year, "Swim", "", ["Buy goggles"])
    s.shelf.add({"kind": "book", "title": "Paradise", "who": "", "day": str(now), "stars": 4, "note": ""})
    s.savings.add("Bike", 100000, "$#", None, 2500, now)
    s.last_times.add("Swam", now)


def test_every_page(app, client, household):  # noqa: F811
    """If this fails for a new page, the message says what someone with a screen reader would miss."""
    fill(app, client)
    paths = sorted({r.rule for r in app.url_map.iter_rules() if "GET" in r.methods and not r.arguments} - NO_CHOICE)
    paths += ["/trips/1", "/collections/1", "/find/1", "/events/1/invite", "/schedules/1", "/schedules/2", "/countdowns/1", "/cards/birthday", f"/year/{today().year}", "/nothing-here"]
    wrong, seen = {}, 0
    for path in paths:
        answer = client.get(path, headers={"Accept": "text/html"})
        if answer.mimetype != "text/html" or answer.status_code in (301, 302):
            assert not re.search(r"/\d", path), path  # it should have been filled in
            continue
        seen += 1
        if found := problems(answer.text):
            wrong[path] = found
    visitor = app.test_client()
    for path in "/", "/login", "/terms":
        if found := problems(visitor.get(path).text):
            wrong[f"{path}, signed out"] = found
    assert not wrong and seen > 50, (seen, wrong)


def test_the_checks_notice_what_is_wrong(client):  # noqa: F811
    page = client.get("/someday").text
    assert not problems(page)
    for bad, says in (('<input name="x">', "no label"), ('<button><svg></svg></button>', "says nothing"), ('<img src="x">', "no alt"), ("<h1>Two</h1>", "one h1"),
                      ("<h4>Deep</h4>", "skips"), ('<p id="content"></p>', "two things"), ('<p aria-labelledby="gone"></p>', "isn't there")):
        assert says in str(problems(page.replace("</main>", bad + "</main>"))), bad


def test_days_say_their_date_and_events_their_calendar(client, household):  # noqa: F811
    now = today()
    client.post("/events", data=event(title="Lunch", calendar="1"))
    page = client.get("/").text
    assert f'aria-label="{now:%A, %B} {now.day}, today"' in page and page.count('aria-current="date"') == 1
    assert re.search(r'Lunch<span class="sr">, Household</span>', page)


def test_messages_are_said_out_loud(client):  # noqa: F811
    page = client.post("/account/password", data={"current": "no", "password": "x", "again": "x"}, follow_redirects=True).text
    assert 'class="flash" role="alert">' in page and 'id="announce" role="status"' in page


def test_a_missing_page_helps(app, client):  # noqa: F811
    page = client.get("/nothing-here", headers={"Accept": "text/html"})
    assert page.status_code == 404 and "your calendar" in page.text and "Sign out" in page.text
    assert "front page" in app.test_client().get("/nothing-here", headers={"Accept": "text/html"}).text
    assert "nothing here" not in client.get("/nothing-here").text  # a script


def made(paper, highlight="#c80000"):
    return palettes.own_theme("full", {"paper": paper, "highlight": highlight})


@pytest.mark.parametrize("theme", [t for shade in palettes.SHADES for t in palettes.themes("full", shade).values()] + [made(p) for p in ("#777777", "#808080", "#2040c0", "#ffe000", "#a05050")],
                         ids=lambda t: f"{t.name} {palettes.to_hex(t.paper)}")
def test_small_words_and_edges_show_in_every_theme(theme):
    c = {k: palettes.rgb(v) for k, v in css_colors(theme).items() if v.startswith("#")}
    most = palettes.contrast(theme.ink, c["softer"])  # on someone's own paper, the text color itself may not reach it
    for on in "paper", "soft", "softer":
        assert palettes.contrast(c["quiet"], c[on]) >= min(4.5, most), on
    assert palettes.contrast(c["edge"], theme.paper) >= 3 and palettes.contrast(c["focus"], theme.paper) >= 3
