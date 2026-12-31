"""The Widgets pages: one to use them every day, and one to pick which are on and where they go."""
from __future__ import annotations

import base64
import calendar
import io
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import lru_cache

from flask import Response, abort, flash, g, redirect, render_template, request, session, url_for
from PIL import Image
from werkzeug.exceptions import RequestEntityTooLarge

from . import daily, lists, puns, sky, weather, widgets, zodiac
from .cli import WEEKDAYS
from .forms import telling
from .model import week_start
from .templates._extras import _mask


def shape(mask: Image.Image) -> str:
    """One of the screen's little drawings, for a page to fill in with a color of its own."""
    image, buffer = Image.new("LA", mask.size), io.BytesIO()
    image.putalpha(mask)
    image.save(buffer, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


@lru_cache(maxsize=16)
def weather_icon(kind: str) -> str:
    return shape(_mask(kind, 96, True))


@lru_cache(maxsize=16)
def moon(angle: int, south: bool) -> str:
    return shape(widgets._moon(angle, 92, south))


def contents(store, now: datetime, zone, live: bool, readings, keep: bool = False,
             picks: dict | None = None) -> tuple[dict, dict]:
    """What the widgets that are on show: the ones tucked into the calendar, and the rest for widgets.arrange.

    `keep` is for the e-ink screen's own download, as in Store.weather. `picks` are ones that aren't saved yet, with the `birthday` beside them.
    `readings` gets the zodiac readings everyone shares."""
    s, day, mine = store.settings(), now.date(), store.lists

    def dinner():
        return {d: meal for d, meal in mine.dinners().items() if day <= d < day + timedelta(7)}

    def photo():
        found = mine.photo_id_for(day)
        return mine.photo(found) if found else None

    picks = picks or widgets.picks(s, live)
    birthday = picks.get("birthday", s["birthday"])
    get = {
        "todos": lambda: [widgets.Todo(t["id"], t["title"]) for t in mine.todos(day) if t["open"]],
        "notes": lambda: [n["body"] for n in mine.notes(day)],
        "dinner": dinner,
        "habits": lambda: mine.habits(day, WEEKDAYS.index(s["week_starts"])),
        "photo": photo,
        "weather": lambda: store.weather(now, steady=not live, keep=keep),
        "sky": lambda: sky.for_day(day, zone, s["weather_place"]),
        "countdowns": lambda: store.countdowns(day),
        "word": lambda: daily.word_for(day),
        "quote": lambda: daily.quote_for(day),
        "zodiac": lambda: zodiac.reading_for(birthday, day, readings()) if birthday else None,
        "pun": lambda: puns.for_day(day),
    }
    tucked = {k: get[k]() for k, spot in picks["on"] if spot == "in"}
    placed = {spot: [(k, get[k]()) for k, at in picks["on"] if at == spot] for spot in ("beside", "bottom")}
    return tucked, placed | {"side": picks["side"]}


def wins(store, day: date) -> dict[str, str]:
    """What a live display can celebrate: only what's in the widgets it shows."""
    s = store.settings()
    return store.lists.wins(day, dict(widgets.picks(s, True)["on"])) if s["confetti"] else {}


def register(app, accounts, today, zone, scene, draw, png, loading, use_key):
    """The last few are what server.create_app uses for its own pages. Returns `on_calendar`, for the Calendar page."""
    shrinking = threading.BoundedSemaphore(1)  # photos take a lot of memory for a moment

    def is_live() -> bool:
        return g.store.settings()["display"] == "live"

    def week() -> list[date]:
        start = week_start(today(), WEEKDAYS.index(g.store.settings()["week_starts"]))
        return [start + timedelta(i) for i in range(7)]

    def back(part: str):
        if request.form.get("back") == "calendar":
            return redirect(url_for("index", month=request.form.get("month") or None, _anchor=f"w-{part}"))
        return redirect(url_for("widgets_page", _anchor=part))

    @contextmanager
    def cheering():
        """Around a change to the to-dos or habits. If it finished something, the next page celebrates."""
        mine, on = g.store.lists, g.store.settings()["confetti"]
        before = mine.wins(today()) if on else {}
        yield
        new = [words for key, words in (mine.wins(today()) if on else {}).items() if key not in before]
        if new:
            session["won"] = " ".join(new)

    def text(field: str, most: int, what: str) -> str:
        typed = " ".join(request.form.get(field, "").split())[:most]
        if not typed:
            raise ValueError(what)
        return typed

    def on_calendar() -> dict | None:
        """The widgets on someone's screen, in the same places around the Calendar page. Nothing if none has anything to show."""
        now, mine = today(), g.store.lists
        tucked, placed = contents(g.store, datetime.now(zone()), zone(), is_live(), accounts.readings)

        def ready(items):
            for name, data in items:
                if name == "todos":
                    yield name, sorted(mine.todos_today(now), key=lambda t: not t["open"])
                elif name == "photo" and data:
                    yield name, mine.photo_id_for(now)
                elif data and (name != "weather" or now in data):
                    yield name, data

        # What's tucked into the calendar on the screen goes in the column: the weather on top, and the rest at the end.
        top = [(k, v) for k, v in tucked.items() if k == "weather"]
        end = [(k, v) for k, v in tucked.items() if k != "weather"]
        column, row = list(ready([*top, *placed["beside"], *end])), list(ready(placed["bottom"]))
        if not column and not row:
            return None
        return {"column": column, "row": row, "side": placed["side"], "icon": weather_icon, "moon": moon, "one_day": timedelta(1), "live": is_live()}

    # Using them

    @app.get("/widgets")
    def widgets_page():
        mine, now = g.store.lists, today()
        meals = mine.dinners()
        s = g.store.settings()
        on = dict(widgets.picks(s, is_live())["on"])
        return render_template(
            "widgets.html", page="widgets", today=now, on=on, live=is_live(), every=lists.EVERY, up_for=lists.UP_FOR,
            todos=mine.todos(now), notes=mine.notes(now), habits=mine.habits(now, week()[0].weekday()), week=week(),
            dinners=[(d, meals.get(d, "")) for d in (now + timedelta(i) for i in range(7))],
            stars=zodiac.reading_for(s["birthday"], now, accounts.readings()) if s["birthday"] else None,
            photos=mine.photo_ids(), photo_today=mine.photo_id_for(now), most=lists.MOST, longest_note=lists.LONGEST_NOTE,
            won=session.pop("won", ""),
        )

    @app.post("/widgets/todos")
    def add_todo():
        with telling():
            every = int(request.form.get("every", "0"))
            if every not in lists.EVERY:
                raise ValueError("Pick how often it comes back.")
            g.store.lists.add_todo(text("title", 200, "Write what there is to do."), every)
        return back("todos")

    @app.post("/widgets/todos/<int:todo_id>")
    def tick_todo(todo_id):
        with cheering():
            g.store.lists.tick(todo_id, today() if request.form.get("done") == "1" else None)
        return back("todos")

    @app.post("/widgets/todos/clear")
    def clear_todos():
        g.store.lists.clear_done()
        return back("todos")

    @app.post("/widgets/notes")
    def add_note():
        with telling():
            lines = (" ".join(line.split()) for line in request.form.get("body", "").splitlines())
            body = "\n".join(line for line in lines if line)[:lists.LONGEST_NOTE]
            if not body:
                raise ValueError("The note is empty.")
            days = request.form.get("until", "")
            g.store.lists.add_note(body, today() + timedelta(int(days)) if days and days in lists.UP_FOR else None)
        return back("notes")

    @app.post("/widgets/dinners")
    def save_dinners():
        now, meals = today(), {}
        for day, title in zip(request.form.getlist("day"), request.form.getlist("title")):
            try:
                day = date.fromisoformat(day)
            except ValueError:
                abort(400)
            if now <= day < now + timedelta(8):  # the page may have been open since yesterday
                meals[day] = " ".join(title.split())[:100]
        g.store.lists.save_dinners(meals, now)
        flash("Dinners saved.")
        return back("dinner")

    @app.post("/widgets/habits")
    def add_habit():
        with telling():
            g.store.lists.add_habit(text("name", 60, "Give the habit a name."))
        return back("habits")

    @app.post("/widgets/habits/<int:habit_id>")
    def mark_habit(habit_id):
        try:
            day = date.fromisoformat(request.form.get("day", ""))
        except ValueError:
            abort(400)
        if timedelta(0) <= today() - day < timedelta(8):
            with cheering():
                g.store.lists.mark(habit_id, day, request.args.get("done") == "1")
        return back("habits")

    @app.post("/widgets/photos")
    def add_photos():
        request.max_content_length = lists.PHOTO_BYTES
        try:
            files = [f for f in request.files.getlist("photo") if f.filename]
            if not files:
                raise ValueError("Pick a photo first.")
            for file in files:
                with shrinking:
                    g.store.lists.add_photo(file.read())
        except RequestEntityTooLarge:
            flash("That's too much at once. Add fewer photos at a time.")
            return redirect(url_for("widgets_page", _anchor="photo"))  # the form can't be read, so `back` can't either
        except ValueError as error:
            flash(str(error))
        return back("photo")

    @app.get("/widgets/photos/<int:photo_id>.jpg")
    def photo(photo_id):
        found = g.store.lists.photo(photo_id) or abort(404)
        return Response(found.jpeg, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/widgets/<any(todos, notes, habits, photos):table>/<int:row_id>/delete")
    def remove_from_widget(table, row_id):
        g.store.lists.remove(table, row_id)
        return back({"photos": "photo"}.get(table, table))

    # Checking things off on a display. The key in its address is enough, but only for the lists it shows.

    def on_display() -> dict:
        """The to-dos and habits, if they're on the display."""
        now, mine = today(), g.store.lists
        on, found = dict(widgets.picks(g.store.settings(), True)["on"]), {"won": wins(g.store, now)}
        if "todos" in on:
            found["todos"] = [{"id": t["id"], "name": t["title"], "done": not t["open"]} for t in mine.todos_today(now)]
        if "habits" in on:
            found["habits"] = [{"id": h.id, "name": h.name, "week": h.week, "streak": h.streak} for h in mine.habits(now, week()[0].weekday())]
            found |= {"days": [d.isoformat() for d in week()], "today": week().index(now)}
        return found

    @app.get("/display/lists")
    def live_lists():
        use_key()
        return on_display()

    @app.post("/display/check")
    def live_check():
        use_key()
        f, now, shown = request.form, today(), on_display()
        try:
            row, day = int(f["id"]), date.fromisoformat(f.get("day") or now.isoformat())
        except ValueError:
            abort(400)
        kind, done = f.get("kind"), f.get("done") == "1"
        if kind not in ("todo", "habit") or not timedelta(0) <= now - day < timedelta(8):
            abort(400)
        if row not in [r["id"] for r in shown.get(f"{kind}s", ())]:
            abort(404)
        if kind == "todo":
            g.store.lists.tick(row, now if done else None)
        else:
            g.store.lists.mark(row, day, done)
        return on_display()

    # Picking them

    def save(picks: dict) -> None:
        g.store.save_settings(**{"live_widgets" if is_live() else "widgets": picks})

    def read_picks(f) -> dict:
        return widgets.clean_picks(f.get("side", ""), [(k, f.get(f"spot_{k}", "")) for k in f.getlist("order")])

    def read_birthday(f) -> str:
        return zodiac.clean_birthday(f.get("birth_month", ""), f.get("birth_day", ""))

    @app.post("/widgets/show/<name>")
    def show_widget(name):
        """Turn one on from the page where it's filled in."""
        picks = widgets.picks(g.store.settings(), is_live())
        if name in widgets.WIDGETS and name not in dict(picks["on"]):
            save(picks | {"on": [*picks["on"], [name, "beside"]]})
        return back(name)

    @app.route("/widgets/pick", methods=["GET", "POST"])
    def pick_widgets():
        if request.method == "POST":
            save(read_picks(request.form))
            g.store.save_settings(birthday=read_birthday(request.form))
            load()
            if "zodiac" in dict(widgets.picks(g.store.settings(), is_live())["on"]) and not read_birthday(request.form):
                flash("Pick your birthday too, so the zodiac knows your sign.")
            flash("Saved. It's on the display within about a minute." if is_live() else
                  "Saved. The screen shows it the next time it checks for changes.")
            return redirect(url_for("pick_widgets"))
        return pick_page()

    def pick_page(places: list[dict] | None = None):
        """`places` are the ones to pick from after a search for the weather."""
        s, live = g.store.settings(), is_live()
        picks = widgets.picks(s, live)
        on = dict(picks["on"])
        return render_template(
            "widgets_pick.html", page="widgets", s=s, live=live, on=on, side=picks["side"], sides=widgets.SIDES, spots=widgets.SPOTS,
            tucked=widgets.TUCKED, widgets=widgets.WIDGETS, order=[*on, *(k for k in widgets.WIDGETS if k not in on)],
            months=list(calendar.month_name), born=[int(n) for n in s["birthday"].split("-")] if s["birthday"] else [0, 0],
            sign=zodiac.SIGNS[zodiac.sign_for(s["birthday"])][0] if s["birthday"] else "", units=weather.UNITS, places=places, has_weather=bool(g.store.weather(datetime.now(zone()))),
            filled=("todos", "notes", "dinner", "habits", "photo"),
        )

    @app.get("/widgets/preview.png")
    def preview_widgets():
        """The picture with picks that aren't saved yet, and which of them don't fit."""
        live = (1920, 1080, 2 / 3) if is_live() else None
        image, layout = draw(*scene(None, live, False, read_picks(request.args) | {"birthday": read_birthday(request.args)}))
        response = png(image)
        response.headers["X-Left-Out"] = ", ".join(widgets.WIDGETS[k][0] for k in layout.left_out)
        return response

    # A place, for the weather, sunrise and sunset

    @app.post("/weather/find")
    def find_place():
        if not loading.acquire(blocking=False):
            flash("The site is busy. Try again in a moment.")
            return redirect(url_for("pick_widgets"))
        try:
            places = weather.find_places(request.form.get("place", ""))
            if not places:
                flash("No place found with that name. Try just the city, or a postal code.")
        except Exception:
            places = []
            flash("Couldn't look up places just now. Try again in a few minutes.")
        finally:
            loading.release()
        return pick_page(places)

    @app.post("/weather/place")
    def save_place():
        f, response = request.form, redirect(url_for("pick_widgets", _anchor="place"))
        if f.get("remove"):  # nothing about where someone is stays behind
            g.store.save_settings(weather_place=None, forecast=None, forecast_shown=None)
            return response
        try:
            place = weather.clean_place(f.get("name", ""), f.get("lat", ""), f.get("lon", ""))
        except ValueError:
            abort(400)
        g.store.save_settings(weather_place=place, forecast=None, forecast_shown=None)
        load()
        return response

    def load() -> None:
        """Get the forecast and the zodiac readings now, if they're needed."""
        if loading.acquire(blocking=False):  # otherwise the background round gets it
            try:
                g.store.refresh_weather()
                if g.store.wants_readings():
                    accounts.refresh_readings()
            finally:
                loading.release()

    return on_calendar
