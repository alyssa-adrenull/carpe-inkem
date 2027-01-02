"""The front page for people who aren't signed in, with a sample calendar. Everything on it is made up."""
from __future__ import annotations

import hashlib
import io
import threading
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from flask import Response, abort, render_template, request

from . import daily, palettes, puns, sky, sources, widgets
from .cli import make_image
from .languages import LANGUAGES, USUAL, current, say, speaking

SHAPES = {"wide": (1600, 1000, 1.65), "tall": (900, 1380, 2.1)}  # width, height and size of text. Phones get the tall one.
LOOKS = {"e-ink": "E-ink"} | {name: theme.name for name, theme in palettes.themes("full").items()}
drawing = threading.Lock()


def sample_widgets(day: date, few: bool) -> dict:
    week, today = tuple(i in (1, 2, 4) for i in range(7)), (day.weekday() + 1) % 7
    shown = [
        ("todos", [widgets.Todo(0, say(title)) for title in ("Water the plants", "Return library books", "Buy more ink")]),
        ("dinner", widgets.Dinners({day: say("Taco 'bout tasty"), day + timedelta(1): say("Dinner at Jo's"), day + timedelta(2): say("Chili at the cabin")})),
        ("habits", [widgets.Habit(say("Stretch"), tuple(i <= today for i in range(7)), 12, today=today),
                    widgets.Habit(say("Read a chapter"), tuple(did and i < today for i, did in enumerate(week)), 0, today=today)]),
        ("notes", [say("The cat has been fed. Don't believe the cat.")]), ("sky", sky.for_day(day, timezone.utc)), ("word", daily.word_for(day)),
    ]
    return {"right": shown[:3] if few else shown}


# There are only so many of these, so visitors can't keep the server busy: every look, light and dark, in each shape and language, for three days.
@lru_cache(maxsize=3 * len(LANGUAGES) * len(SHAPES) * len(palettes.SHADES) * len(LOOKS))
def sample_png(look: str, shade: str, shape: str, day: date, language: str) -> bytes:
    width, height, scale = SHAPES[shape]
    colors = {"palette": "gray16"} if look == "e-ink" else {"palette": "full", "theme": look}
    image = make_image({
        "language": language,
        "screen": {"width": width, "height": height, "scale": scale, "shade": shade} | colors,
        "extras": sources.sample_extras(day) | {"pun": puns.for_day(day)}, "widgets": sample_widgets(day, few=shape == "tall"),
    }, Path(), day, sources.sample(day))
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()


def register(app, accounts, css):
    """`css` is what server.create_app turns a theme into colors with. Returns the page, for the site's front door."""

    def utc_today() -> date:
        return datetime.now(timezone.utc).date()

    @app.get("/sample/<any(wide, tall):shape>/<any(light, dark):shade>/<look>.png")
    def sample_picture(shape, shade, look):
        if look not in LOOKS:
            abort(404)
        day = utc_today()
        try:  # it's already tomorrow, or still yesterday, for some visitors
            asked = date.fromisoformat(request.args.get("day", ""))
            day = asked if abs(asked - day) <= timedelta(1) else day
        except ValueError:
            pass
        words = request.args.get("words", USUAL)  # in the address, since copies of the picture are kept by it
        words = words if words in LANGUAGES else USUAL
        with drawing, speaking(words):
            data = sample_png(look, shade, shape, day, words)
        response = Response(data, mimetype="image/png")
        response.set_etag(hashlib.sha256(data).hexdigest()[:32])
        response.headers["Cache-Control"] = "public, max-age=3600"
        return response.make_conditional(request)

    def page():
        return render_template(
            "welcome.html", about=accounts.about(), day=utc_today(), words={} if current() == USUAL else {"words": current()}, looks=LOOKS, shapes=SHAPES, shades=palettes.SHADES,
            swatches={shade: {k: css(t) for k, t in ({"e-ink": palettes.themes("gray16", shade)["classic"]} | palettes.themes("full", shade)).items()}
                      for shade in palettes.SHADES})

    return page
