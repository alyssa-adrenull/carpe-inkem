"""Cards to print and fold for the birthdays, anniversaries and weddings under Big days, puns included.

What someone writes on a card stays in their browser: it's never sent here, so there's nothing to save, and nobody it's
for can come across it. Gift ideas are never mentioned either, since that person may see the page or the paper.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import NamedTuple

from flask import Response, abort, g, render_template, url_for

from . import decor
from .languages import own, say
from .languages.dates import write
from .palettes import HUES, WHITE, fitted, to_hex

LATE = timedelta(14)  # how long after a big day there's still a card for that one, not for next year's
FOLDS = {"four": "In four", "half": "In half"}
LONGEST = {"front": 60, "inside": 120, "greeting": 80, "message": 600, "from": 80}
PICTURE = 720  # pixels, for a sharp one on paper


class Pun(NamedTuple):
    front: str
    inside: str
    picture: str  # one of decor.STICKERS
    color: str  # one of palettes.HUES


BIRTHDAY = (
    Pun("You take the cake.", "Just save a slice for me.", "cake", "pink"),
    Pun("Your presence is a present.", "But here's a card, just in case.", "present", "purple"),
    Pun("Here's the scoop:", "you get sweeter every year.", "icecream", "pink"),
    Pun("You want a pizza this birthday?", "Too bad. Every slice of it is yours.", "pizza", "orange"),
    Pun("Avo great birthday!", "Holy guacamole, another year already.", "avocado", "green"),
    Pun("Have a purr-fect birthday.", "I'm not kitten. You're the cat's whiskers.", "cat", "orange"),
    Pun("You're paw-some.", "Hope your birthday is a real treat.", "paw", "brown"),
    Pun("Thanks a latte for being born.", "Life would be a lot more bitter without you.", "coffee", "brown"),
    Pun("I'm rooting for you.", "Keep growing. It suits you.", "plant", "green"),
    Pun("Another trip around the sun!", "No wonder you're glowing.", "sun", "yellow"),
    Pun("I've taken note of your birthday.", "Here's to a year without treble.", "music", "purple"),
    Pun("Here's to a new chapter.", "I can't wait to see how it reads.", "book", "blue"),
    Pun("Lights, camera, another year!", "And you still steal every scene.", "movie", "yellow"),
    Pun("Picture this:", "a whole day that's all about you. Say cheesecake!", "camera", "blue"),
    Pun("How do you plan a birthday in space?", "You planet. Have one that's out of this world.", "moon", "purple"),
    Pun("Another year stronger.", "Things really worked out for you.", "dumbbell", "blue"),
    Pun("You're never too old for cake.", "And that's the tooth.", "tooth", "teal"),
    Pun("This card makes perfect cents.", "Have a rich and happy birthday.", "money", "green"),
    Pun("Caution: candles ahead.", "Please blow responsibly.", "alert", "yellow"),
    Pun("You're egg-stra special.", "Have a cracking good birthday.", "egg", "teal"),
    Pun("Another year? Un-be-leaf-able.", "You haven't aged a day. I'd never lie-f to you.", "leaf", "orange"),
)
LOVE = (
    Pun("You two can't be beat.", "Two hearts, still right in time.", "heart", "red"),
    Pun("You two go together a latte.", "You've bean good for each other from the start.", "coffee", "brown"),
    Pun("I'm in tiers.", "Tiers of joy, obviously. Pass the cake.", "cake", "pink"),
    Pun("Look how your love has grown.", "I've always be-leafed in you two.", "plant", "green"),
    Pun("You two are in perfect harmony.", "Here's to many more duets.", "music", "purple"),
    Pun("What a purr-fect match.", "I'm feline the love from here.", "cat", "orange"),
    Pun("You have a pizza my heart.", "Both of you. Extra cheese included.", "pizza", "red"),
    Pun("Yours is my favorite love story.", "You were clearly made to be on the same page.", "book", "blue"),
    Pun("Avo lovely day, you two.", "You guac each other's world.", "avocado", "green"),
    Pun("You two are a bright idea.", "No wonder everyone warms to you.", "sun", "yellow"),
)
ANY = (
    Pun("No time like the present.", "So let's celebrate right now.", "present", "purple"),
    Pun("Things are looking up.", "And you lift everyone with you.", "balloon", "blue"),
    Pun("You're a star.", "Shine on. Today is all yours.", "star", "yellow"),
    Pun("Have a blast!", "You've earned every spark of it.", "burst", "red"),
    Pun("Lucky me.", "Of all the people to celebrate, I get you.", "shamrock", "green"),
    Pun("Well done!", "That's rare. You really are a cut above.", "check", "green"),
)
KINDS = {  # by the kinds in store.BIG_DAYS: the puns, the greeting with and without a name, and the joke on the back
    "birthday": (BIRTHDAY + ANY, "Happy birthday, {}!", "Happy birthday!", "Carpe cakem"),
    "anniversary": (LOVE + ANY, "Happy anniversary, {}!", "Happy anniversary!", "Carpe kissem"),
    "wedding": (LOVE + ANY, "Congratulations, {}!", "Congratulations!", "Carpe kissem"),
    "yearly": (ANY, "Happy {}!", "Congratulations!", "Carpe yayem"),
    "once": (ANY, "Congratulations!", "Congratulations!", "Carpe yayem"),
}


FOR = {"birthday": "birthday", "anniversary": "love", "wedding": "love"}  # which puns a kind gets besides the ones for anything, in languages/es/own/cards.txt


def puns_for(kind: str) -> tuple[Pun, ...]:
    """Puns rarely survive a translation, so another language has its own."""
    mine = own("cards")
    return tuple(Pun(*rest) for who, *rest in mine if who in (FOR.get(kind), "any")) or KINDS[kind][0]


def coming(store, b: dict, today: date) -> date | None:
    """The day a card is for: the next one, or one that was less than two weeks ago. None if it's over."""
    return next((day for day, _ in store.big_day_dates(b, today - LATE, today + timedelta(366 * 25 if b["year"] else 367))), None)


def when(day: date | None, today: date) -> str:
    if not day:
        return say("Over")
    days = (day - today).days
    if abs(days) <= 1:
        return say(("Yesterday", "Today", "Tomorrow")[days + 1])
    return say(f"{-days} days ago") if days < 0 else say(f"In {days} days") if days <= 60 else write(day, "%B %-d")


def register(app, today, pick_paper, all_colors, papers, version):
    @app.get("/cards")
    def cards_page():
        now = today()
        found = sorted(((coming(g.store, b, now), b) for b in g.store.big_days()), key=lambda d: (d[0] or date.max, d[1]["title"]))
        return render_template("cards.html", page="calendar", days=[{"id": b["id"], "title": b["title"], "when": when(day, now)} for day, b in found])

    @app.get("/cards/<int:big_day>")
    @app.get("/cards/<kind>")
    def card_page(big_day=None, kind=""):
        """A card for a big day, or one of a kind for someone who isn't under Big days."""
        b = {"id": 0, "kind": kind, "name": "", "since": 0}
        if big_day is not None:
            b = next((b for b in g.store.big_days() if b["id"] == big_day), b)
        if b["kind"] not in KINDS:
            abort(404)
        now = today()
        day = coming(g.store, b, now) if b["id"] else None
        puns, (_, named, plain, motto) = puns_for(b["kind"]), KINDS[b["kind"]]
        named, plain = say(named), say(plain)
        picked, _, theme = pick_paper(fold=(FOLDS, "four"))
        hues = {h: fitted("full", theme, h) for h in HUES}
        return render_template(
            "card.html", page="calendar", kind=b["kind"], title=b.get("title") or plain.strip("¡!"), when=when(day, now) if b["id"] else "", puns=[p._asdict() for p in puns],
            # A different one each year, so nobody gets the same card twice in a row.
            first=(b["id"] + (day or now).year) % len(puns), greeting=named.format(b["name"]) if b["name"] else plain, motto=motto,
            years=max(0, day.year - b["since"]) if b["since"] and day else 0, longest=LONGEST, pictures=decor.STICKERS,
            files={name: url_for("card_picture", name=name, v=version) for name in decor.STICKERS},
            # The cover is pale enough for dark words on it, whatever the color.
            hues={h: {"strong": to_hex(c), "pale": to_hex(tuple(round(w + (v - w) * .2) for w, v in zip(WHITE, c)))} for h, c in hues.items()},
            folds=FOLDS, picked=picked, papers={k: p[0] for k, p in papers.items()}, sizes={k: p[1:] for k, p in papers.items()}, sheet_colors=all_colors(theme))

    @app.get("/cards/picture/<name>.png")
    def card_picture(name):
        """The same for everyone, and the address changes when it might."""
        if name not in decor.STICKERS:
            abort(404)
        response = Response(decor.file(name, PICTURE), mimetype="image/png")
        response.headers["Cache-Control"] = "private, max-age=2592000"
        return response
