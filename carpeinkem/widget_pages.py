"""The Widgets pages: one to use them every day, and one to pick which are on and where they go."""
from __future__ import annotations

import base64
import calendar
import io
import re
import threading
import time as clock
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from functools import lru_cache

from flask import Response, abort, flash, g, redirect, render_template, request, session, url_for
from PIL import Image
from werkzeug.exceptions import RequestEntityTooLarge

from . import daily, habits, lists, memories, moods, puns, routines, sky, weather, widgets, zodiac
from .care import SCREEN
from .cli import WEEKDAYS
from .forms import telling
from .languages import say
from .lists import Lists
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


def named(todo: dict) -> str:
    """A to-do with whose turn it is, for a display. A chore that's done is waiting for the next person, so it doesn't say."""
    return f"{todo['title']} ({todo['who']})" if todo["who"] and todo["open"] else todo["title"]


def contents(store, together, now: datetime, zone, live: bool, readings, past, due, away, caring, keep: bool = False,
             picks: dict | None = None) -> tuple[dict, dict]:
    """What the widgets that are on show: the ones tucked into the calendar, and the rest for widgets.arrange.

    `keep` is for the e-ink screen's own download, as in Store.weather. `picks` are ones that aren't saved yet, with the `birthday` beside them.
    `together` is a lists.Together, for what's shared. `readings` gets the zodiac readings everyone shares, `past` the memories for "On this day" on each of some days, `due` the renewals and bills that are close, `away` the countdowns to trips, and `caring` what there is to do for pets and plants."""
    s, day, mine = store.settings(), now.date(), store.lists

    def dinner():
        planned = {d: meal for d, meal in together.dinners().items() if day <= d < day + timedelta(7)}
        idea = together.idea(day, s["last_list"].get("dinner", "")) if s["dinner_ideas"] else None
        return widgets.Dinners(planned, idea, together.saved_for(day)) if planned or idea else None

    def photo():
        found = mine.photo_id_for(day)
        return mine.photo(found) if found else None

    def routine():
        part = routines.part_of(now, s["evening_from"])
        steps = store.routines.all(routines.day_of(now))[part]
        return widgets.Routine(routines.PARTS[part], tuple(widgets.Todo(t["id"], t["title"]) for t in steps if not t["done"])) if steps else None

    picks = picks or widgets.picks(s, live)
    birthday = picks.get("birthday", s["birthday"])
    get = {
        "todos": lambda: [widgets.Todo(t["key"], named(t)) for t in together.todos(day) if t["open"]],
        "groceries": lambda: [widgets.Todo(i["key"], i["title"]) for i in together.groceries(day) if not i["got"]],
        "care": lambda: [widgets.Task(t["key"], t["title"], t["when"], t["done"]) for t in caring()],
        "notes": lambda: [n["body"] for n in mine.notes(day)],
        "dinner": dinner,
        "habits": lambda: mine.habits(day, WEEKDAYS.index(s["week_starts"])),
        "routines": routine,
        "photo": photo,
        "weather": lambda: store.weather(now, steady=not live, keep=keep),
        "sky": lambda: sky.for_day(day, zone, s["weather_place"]),
        "countdowns": lambda: store.countdowns(day, away()),
        "bills": due,
        "past": lambda: past([day])[0],
        "word": lambda: daily.word_for(day),
        "quote": lambda: daily.quote_for(day),
        "zodiac": lambda: zodiac.reading_for(birthday, day, readings()) if birthday else None,
        "pun": lambda: puns.for_day(day),
    }
    tucked = {k: get[k]() for k, spot in picks["on"] if spot == "in"}
    placed = {spot: [(k, get[k]()) for k, at in picks["on"] if at == spot] for spot in ("left", "right", "bottom")}
    return tucked, placed | {"sizes": picks["sizes"]}


def wins(store, together, now: datetime) -> dict[str, str]:
    """What a live display can celebrate: only what's in the widgets it shows."""
    s = store.settings()
    if not s["confetti"]:
        return {}
    on = dict(widgets.picks(s, True)["on"])
    return together.wins(now.date(), on) | (store.routines.wins(routines.day_of(now)) if "routines" in on else {})


PARTS = {"todos", "notes", "dinner", "habits", "mood", "stars", "past", "photo"}  # of the Widgets page, which can each be folded


def register(app, accounts, store_for, today, zone, scene, draw, png, loading, use_key, past, due, away, caring, mood_colors, cheer):
    """The last few are what server.create_app uses for its own pages. Returns `on_calendar`, for the Calendar page.

    To-dos, groceries, dinners and meal ideas can be on a shared calendar. As with events, ?cal= in the address says which."""

    def is_live() -> bool:
        return g.store.settings()["display"] == "live"

    def week() -> list[date]:
        start = week_start(today(), WEEKDAYS.index(g.store.settings()["week_starts"]))
        return [start + timedelta(i) for i in range(7)]

    def picked():
        """The lists to change: the person's own, or a shared calendar's that they're in."""
        return store_for(request.args.get("cal")).lists

    def back(part: str):
        if request.form.get("back") == "calendar":
            return redirect(url_for("index", month=request.form.get("month") or None, _anchor=f"w-{part}"))
        if request.form.get("back") == "focus":
            return redirect(url_for("focus_page"))
        if part == "groceries":
            return redirect(url_for("groceries_page", cal=request.args.get("cal")))
        if part == "routines":
            return redirect(url_for("routines_page"))
        if part == "care":
            return redirect(url_for("pets_page"))
        if part == "meals":
            return redirect(url_for("meals_page", cal=request.args.get("cal")))
        return redirect(url_for("widgets_page", dinners=request.args.get("cal") if part == "dinner" else None, _anchor=part))

    def pick_list(kind: str, asked: str | None, has) -> dict:
        """Which list a page opens: the one asked for, or changed last, or the first with something on it, shared ones first."""
        every = [{"id": None, "name": say("Only you"), "lists": g.store.lists}]
        every = [c | {"lists": one} for c, one in g.together.each() if c["id"]] + every
        for c in every:
            c["people"] = [p["name"] for p in accounts.shared.people(c) if p["joined"] and p["id"] != g.user["id"]] if c["id"] else []
        if asked is not None:
            return next((c for c in every if str(c["id"] or "") == asked), None) or abort(404)
        last = g.store.settings()["last_list"].get(kind)
        return next((c for c in every if last == str(c["id"] or "")), None) or next((c for c in every if has(c["lists"])), every[-1])

    def remember(kind: str) -> None:
        g.store.save_settings(last_list=g.store.settings()["last_list"] | {kind: request.args.get("cal", "")})

    def plan_dinners(meals: dict[date, str]) -> None:
        now = today()
        picked().save_dinners(meals, now - timedelta(1) if request.args.get("cal") else now)  # it may still be yesterday for someone else
        remember("dinner")

    @contextmanager
    def cheering(small: str = ""):
        """Around a change to the to-dos or habits. If it finished something, the next page celebrates.

        If not, `small` is the box that gets a little burst of its own, as in its data-box."""
        mine, on = g.together, g.store.settings()["confetti"]
        before = mine.wins(today()) if on else {}
        yield
        new = [words for key, words in (mine.wins(today()) if on else {}).items() if key not in before]
        if new:
            session["won"] = " ".join(new)
        elif on and small:
            session["burst"] = small

    def text(field: str, most: int, what: str) -> str:
        typed = " ".join(request.form.get(field, "").split())[:most]
        if not typed:
            raise ValueError(what)
        return typed

    def routine_now() -> dict:
        """The routine for this time of day, with the steps that are done too."""
        at = datetime.now(zone())
        part = routines.part_of(at, g.store.settings()["evening_from"])
        return {"name": routines.PARTS[part], "steps": g.store.routines.all(routines.day_of(at))[part]}

    def on_calendar() -> dict | None:
        """The widgets on someone's screen, in the same places around the Calendar page. Nothing if none has anything to show."""
        now, mine, undo = today(), g.store.lists, session.pop("note_down", None)
        tucked, placed = contents(g.store, g.together, datetime.now(zone()), zone(), is_live(), accounts.readings, past, due, away, caring)

        def ready(items):
            for name, data in items:
                if name == "todos":
                    yield name, sorted(g.together.todos_today(now), key=lambda t: not t["open"])
                elif name == "groceries":
                    if items := g.together.groceries(now):
                        yield name, items
                elif name == "care":
                    if items := caring():
                        yield name, items
                elif name == "notes":
                    notes = mine.notes(now, down=True)
                    up, gone = [n for n in notes if not n["down"]], [n for n in notes if n["down"] and n["id"] == undo]
                    yield name, {"up": up, "gone": gone}  # also without any, since a new one is written there
                elif name == "routines" and data:
                    yield name, routine_now()
                elif name == "photo" and data:
                    yield name, mine.photo_id_for(now)
                elif data and (name != "weather" or now in data):
                    yield name, data

        # What's tucked into the calendar on the screen goes in a column here.
        picks = widgets.picks(g.store.settings(), is_live())
        data = tucked | {k: v for spot in ("left", "right", "bottom") for k, v in placed[spot]}
        at = {spot: list(ready([(k, data[k]) for k, where in picks["on"] if (picks["tucked"] if where == "in" else where) == spot]))
              for spot in ("left", "right", "bottom")}
        if not any(at.values()):
            return None
        return at | {"shown": {k for items in at.values() for k, _ in items}, "sizes": picks["sizes"], "few": widgets.FEW, "icon": weather_icon, "moon": moon, "one_day": timedelta(1), "live": is_live(),
                "app_name": habits.app_name, "names": {k: name for k, (name, _) in widgets.WIDGETS.items()}, "folded": g.store.settings()["folded"]}

    # Using them

    @app.post("/widgets/<name>/fold")
    def fold_widget(name):
        if name not in widgets.WIDGETS or request.form.get("folded") not in ("0", "1"):
            abort(400)
        others = [k for k in g.store.settings()["folded"] if k != name]
        g.store.save_settings(folded=others + [name] * (request.form["folded"] == "1"))
        return back(name)

    @app.post("/widgets/open")
    def unfold_parts():
        """Which parts of the Widgets page are open. The rest are folded down to their heading."""
        g.store.save_settings(widgets_open=sorted(PARTS & set(request.form.getlist("open"))))
        return "", 204

    @app.get("/widgets")
    def widgets_page():
        mine, now = g.store.lists, today()
        plan = pick_list("dinner", request.args.get("dinners"), Lists.dinners)
        meals, taken = plan["lists"].dinners(), g.together.dinners()
        s = g.store.settings()
        on, coming, ahead = dict(widgets.picks(s, is_live())["on"]), {}, [now + timedelta(i) for i in range(7)]
        for d, found in zip(ahead, past(ahead)):
            for m in found:
                coming.setdefault(m.title, (d, m.when))  # the first day it's up
        return render_template(
            "widgets.html", unfolded=s["widgets_open"], past=coming, past_hidden=s["past_hidden"], page="widgets", today=now, on=on, live=is_live(), every=lists.EVERY, up_for=lists.UP_FOR,
            todos=g.together.todos(now), plan=plan, people=[c | {'people': [p['name'] for p in accounts.shared.people(c) if p['joined']]} for c in g.shared], notes=mine.notes(now), taken_down=[n for n in mine.notes(now, down=True) if n["down"]], habits=mine.habits(now, week()[0].weekday()), week=week(),
            apps=habits.APPS, app_name=habits.app_name, evening=habits.EVENING, alerts_on=bool(accounts.phones(g.user["id"])), clock=int(s["clock"]),
            ideas={m["title"].casefold(): m for m in plan["lists"].meals()}, dinners=[(d, meals.get(d, "")) for d in (now + timedelta(i) for i in range(7))],
            suggest=s["dinner_ideas"], suggested={d: i for d, i in plan["lists"].ideas(now).items() if d not in taken} if s["dinner_ideas"] else {},
            stars=zodiac.reading_for(s["birthday"], now, accounts.readings()) if s["birthday"] else None,
            photos=mine.photo_ids(), photo_today=mine.photo_id_for(now), mood=g.store.moods.between(now, now).get(now), mood_names=moods.words(s), mood_called=moods.called, mood_colors=mood_colors, most=lists.MOST, longest_note=lists.LONGEST_NOTE,
            won=session.pop("won", ""), burst=session.pop("burst", ""),
        )

    @app.post("/widgets/todos")
    def add_todo():
        with telling():
            every = int(request.form.get("every", "0"))
            if every not in lists.EVERY:
                raise ValueError("Pick how often it comes back.")
            turns = lists.read_turns(request.form.get("turns", ""))
            if turns and not every:
                raise ValueError("Pick how often it comes back, so people can take turns.")
            store_for(request.form.get("calendar")).lists.add_todo(text("title", 200, "Write what there is to do."), every, turns)
        return back("todos")

    @app.post("/widgets/todos/<int:todo_id>")
    def tick_todo(todo_id):
        done, cal = request.form.get("done") == "1", request.args.get("cal")
        with cheering(f"todo/{f'{cal}-' if cal else ''}{todo_id}" if done else ""):
            picked().tick(todo_id, done, today())
        return back("todos")

    @app.post("/widgets/todos/<int:todo_id>/skip")
    def skip_turn(todo_id):
        picked().skip(todo_id, request.form.get("who", ""))
        return back("todos")

    @app.post("/widgets/todos/clear")
    def clear_todos():
        g.together.clear_done()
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
            if request.form.get("show") == "1":  # the Calendar page said it would
                turn_on("notes")
        return back("notes")

    @app.post("/widgets/notes/<int:note_id>")
    def take_down_note(note_id):
        """From the Calendar page. The next page it shows has a way to undo it."""
        down = request.form.get("down") == "1"
        g.store.lists.take_down(note_id, today() if down else None)
        if down and request.form.get("back") == "calendar":
            session["note_down"] = note_id
        return back("notes")

    @app.post("/widgets/dinners")
    def save_dinners():
        now, meals = today(), {}
        days, titles, before = (request.form.getlist(k) for k in ("day", "title", "before"))
        for day, title, old in zip(days, titles, before or [None] * len(days)):
            try:
                day = date.fromisoformat(day)
            except ValueError:
                abort(400)
            title = " ".join(title.split())[:100]
            # The page may have been open since yesterday. What wasn't changed on it isn't saved, since someone else may have.
            if now <= day < now + timedelta(8) and title != old:
                meals[day] = title
        answer = request.form.get("idea")
        if meals or not answer:  # what's typed is saved too when someone answers a suggestion
            plan_dinners(meals)
            flash("Dinners saved.")
        if answer:
            with telling():
                answer_idea(answer)
        return back("dinner")

    def answer_idea(answer: str) -> None:
        """What someone clicked at a suggestion: yes, other or no, then the day and the meal's number."""
        now, found = today(), re.fullmatch(r"(yes|other|no)/([\d-]{10})/(\d{1,9})", answer, re.ASCII)
        try:
            kind, day, meal_id = found[1], date.fromisoformat(found[2]), int(found[3])
        except (TypeError, ValueError):
            abort(400)
        if not now <= day < now + timedelta(7):
            raise ValueError("That day isn't in the coming week anymore.")
        if kind == "no":
            picked().turn_down(day)
            return
        meal = next((m for m in picked().meals() if m["id"] == meal_id), None)
        if not meal:
            raise ValueError("That meal isn't there anymore, so nothing was changed.")
        if kind == "other":
            picked().turn_down(day, meal_id)
            return
        when = "tonight" if day == now else day.strftime("%A")
        if there := g.together.dinners().get(day):  # someone planned it since the page was opened
            raise ValueError(f"{there} is already planned for {when}, so that stays.")
        plan_dinners({day: meal["title"]})
        flash(f"{meal['title']} planned for {when}.")

    @app.post("/widgets/dinners/ideas")
    def suggest_dinners():
        g.store.save_settings(dinner_ideas=request.form.get("on") == "1")
        return back("dinner")

    @app.post("/widgets/past/hide")
    def hide_past():
        with telling():
            typed, hidden = text("words", 300, "Write what to leave out."), g.store.settings()["past_hidden"]
            if len(hidden) >= memories.MOST_HIDDEN:
                raise ValueError(f"There's room for {memories.MOST_HIDDEN}. Remove one first.")
            if typed not in hidden:
                g.store.save_settings(past_hidden=[*hidden, typed])
            flash(f"“{typed}” won't come up again.")
        return back("past")

    @app.post("/widgets/past/unhide")
    def unhide_past():
        g.store.save_settings(past_hidden=[h for h in g.store.settings()["past_hidden"] if h != request.form.get("words")])
        return back("past")

    # Meal ideas go with the dinners and groceries of the same list

    @app.get("/meals")
    def meals_page():
        now = today()
        chosen = pick_list("dinner", request.args.get("cal"), lambda one: one.meals() or one.dinners())
        planned = chosen["lists"].dinners()
        days = [(d, planned.get(d, "")) for d in (now + timedelta(i) for i in range(7))]
        free = [d for d, meal in days if not meal]
        return render_template("meals.html", page="widgets", today=now, chosen=chosen, meals=chosen["lists"].meals(), days=days, same=lists.same,
                               free=next((d for d in free if str(d) == request.args.get("day")), free[0] if free else None),
                               listed={i["title"].casefold() for i in chosen["lists"].groceries(now) if not i["got"]})

    @app.get("/meals/cook")
    def cook_page():
        """Check what's in the kitchen, and see which meals that makes. The page does the matching, so nothing is saved."""
        chosen, names, meals = pick_list("dinner", request.args.get("cal"), lambda one: one.meals() or one.dinners()), {}, []
        for m in chosen["lists"].meals():
            needs = {lists.same(i): lists.plain(i) for i in m["items"]}
            for key, name in needs.items():
                names.setdefault(key, name)
            if needs:
                meals.append({"id": m["id"], "title": m["title"], "needs": list(needs.items())})
        return render_template("cook.html", page="widgets", chosen=chosen, meals=meals, names=sorted(names.items(), key=lambda n: n[1].casefold()))

    @app.post("/meals")
    @app.post("/meals/<int:meal_id>")
    def save_meal(meal_id=None):
        with telling():
            title = text("title", 100, "Give the meal a name.")
            picked().save_meal(title, lists.read_items(request.form.get("items", "")), meal_id)
            flash(f"{title} is saved.")
        return back("meals")

    @app.post("/meals/<int:meal_id>/plan")
    def plan_meal(meal_id):
        """Put it on a day, the ingredients someone doesn't `have` on the grocery list, or both."""
        with telling():
            now, mine, done = today(), picked(), []
            meal = next((m for m in mine.meals() if m["id"] == meal_id), None)
            if not meal:
                raise ValueError("That meal isn't there anymore, so nothing was changed.")
            try:
                day = date.fromisoformat(request.form["day"]) if request.form.get("day") else None
            except ValueError:
                abort(400)
            if day and not now <= day < now + timedelta(7):
                raise ValueError("That day isn't in the coming week anymore. Pick another one.")
            have = request.form.getlist("have")
            items = [i for i in meal["items"] if i not in have]
            if not items and meal["items"]:
                done.append(say("you have everything for it") if day else say(f"You have everything for {meal['title']}"))
            elif not day and not items:
                raise ValueError(f"Pick a day for {meal['title']}, or add its ingredients first.")
            if items:  # first, since the list can be full
                mine.add_groceries(items)
                remember("groceries")
                done.append(say(f"{len(items)} ingredient{'' if len(items) == 1 else 's'} on the grocery list"))
            if day:
                old = mine.dinners().get(day)
                plan_dinners({day: meal["title"]})
                planned = f"{meal['title']} planned for {'tonight' if day == now else day.strftime('%A')}"
                done.insert(0, say(f"{planned} instead of {old}" if old and old != meal["title"] else planned))
            flash(f", {say('and')} ".join(done) + ".")
        return back("meals")

    # Groceries have a page of their own, made for a phone at the store

    @app.get("/groceries")
    def groceries_page():
        now = today()
        chosen = pick_list("groceries", request.args.get("cal"), lambda one: one.groceries(now))
        items, meals = chosen["lists"].groceries(now), g.together.dinners()
        return render_template(
            "groceries.html", page="groceries", today=now, chosen=chosen, items=items, live=is_live(),
            on=dict(widgets.picks(g.store.settings(), is_live())["on"]), days=[(d, meals.get(d)) for d in (now + timedelta(i) for i in range(7))],
        )

    @app.post("/groceries")
    def add_groceries():
        with telling():
            items = lists.read_groceries(request.form.get("items", ""))
            if not items:
                raise ValueError("Write what to get.")
            picked().add_groceries(items)
            remember("groceries")
        return back("groceries")

    @app.post("/groceries/<int:item_id>")
    def got_grocery(item_id):
        picked().get(item_id, today() if request.form.get("done") == "1" else None)
        return back("groceries")

    @app.post("/groceries/clear")
    def clear_groceries():
        picked().clear_got()
        return back("groceries")

    @app.post("/widgets/habits")
    def add_habit():
        with telling():
            g.store.lists.add_habit(*read_habit())
        return back("habits")

    @app.post("/widgets/habits/<int:habit_id>/change")
    def change_habit(habit_id):
        with telling():
            g.store.lists.change_habit(habit_id, *read_habit())
            flash("Habit saved.")
        return back("habits")

    def read_habit() -> tuple[str, str, str]:
        f = request.form
        return text("name", 60, "Give the habit a name."), habits.read_app(f.get("opens", "")), habits.read_nudge(f)

    @app.post("/widgets/habits/<int:habit_id>")
    def mark_habit(habit_id):
        try:
            day = date.fromisoformat(request.form.get("day", ""))
        except ValueError:
            abort(400)
        if timedelta(0) <= today() - day < timedelta(8):
            done = request.args.get("done") == "1"
            with cheering(f"{habit_id}/{day}" if done else ""):
                g.store.lists.mark(habit_id, day, done)
        return back("habits")

    @app.post("/widgets/photos")
    def add_photos():
        request.max_content_length = lists.PHOTO_BYTES
        try:
            files = [f for f in request.files.getlist("photo") if f.filename]
            if not files:
                raise ValueError("Pick a photo first.")
            for file in files:
                with lists.SHRINKING:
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

    @app.post("/widgets/<any(todos, groceries, meals, notes, habits, photos):table>/<int:row_id>/delete")
    def remove_from_widget(table, row_id):
        picked().remove(table, row_id)
        return back({"photos": "photo"}.get(table, table))

    # Checking things off on a display. The key in its address is enough, but only for the lists it shows.

    def on_display() -> dict:
        """The to-dos, groceries, habits, notes, current routine, and care for pets and plants, if they're on the display."""
        now, mine = today(), g.store.lists
        on, found = dict(widgets.picks(g.store.settings(), True)["on"]), {"won": wins(g.store, g.together, datetime.now(zone()))}
        found["bursts"] = g.store.settings()["confetti"]  # whether each to-do and habit gets a little one
        if found["bursts"]:
            found |= cheer()
        if "todos" in on:
            found["todos"] = [{"id": t["key"], "name": named(t), "done": not t["open"]} for t in g.together.todos_today(now)]
        if "groceries" in on:
            found["items"] = [{"id": i["key"], "name": i["title"], "done": bool(i["got"])} for i in g.together.groceries(now)]
        if "routines" in on:
            routine = routine_now()
            found |= {"routine": routine["name"], "steps": [{"id": t["id"], "name": t["title"], "done": t["done"]} for t in routine["steps"]]}
        if "care" in on:
            found["cares"] = [{"id": t["key"], "name": " · ".join(x for x in (t["title"], t["below"]) if x), "done": bool(t["done"])} for t in caring()]
        if "habits" in on:
            found["habits"] = [{"id": h.id, "name": h.name, "week": h.week, "streak": h.streak} for h in mine.habits(now, week()[0].weekday())]
            found |= {"days": [d.isoformat() for d in week()], "today": week().index(now)}
        if "notes" in on:
            found["notes"] = [{"id": n["id"], "name": n["body"], "done": bool(n["down"])} for n in mine.notes(now, down=True)]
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
            cal, row = re.fullmatch(r"(?:(\d{1,9})-)?(\d{1,9})", f["id"]).groups()
            day = date.fromisoformat(f.get("day") or now.isoformat())
        except (AttributeError, ValueError):
            abort(400)
        kind, done = f.get("kind"), f.get("done") == "1"
        if kind not in ("todo", "item", "habit", "note", "care", "step") or not timedelta(0) <= now - day < timedelta(8):
            abort(400)
        if f["id"] not in [str(r["id"]) for r in shown.get(f"{kind}s", ())]:
            abort(404)
        if kind == "care":
            one, care = next(t for t in caring() if t["key"] == f["id"]), store_for(cal).care
            if done:
                care.mark(one["care"], one["day"], one["slot"], SCREEN, clock.time())
            else:
                care.unmark(one["care"], one["day"], one["slot"])
            return on_display()
        mine, row = store_for(cal).lists, int(row)
        if kind == "todo":
            mine.tick(row, done, now)
        elif kind == "item":
            mine.get(row, now if done else None)
        elif kind == "step":
            g.store.routines.mark(row, routines.day_of(datetime.now(zone())), done)
        elif kind == "note":
            mine.take_down(row, now if done else None)
        else:
            mine.mark(row, day, done)
        return on_display()

    # Picking them

    def save(picks: dict) -> None:
        g.store.save_settings(**{"live_widgets" if is_live() else "widgets": picks})

    def read_picks(f) -> dict:
        order = f.getlist("order")
        return widgets.clean_picks([(k, f.get(f"spot_{k}", "")) for k in order], {k: f.get(f"size_{k}", "") for k in order},
                                   widgets.picks(g.store.settings(), is_live())["tucked"])

    def read_birthday(f) -> str:
        return zodiac.clean_birthday(f.get("birth_month", ""), f.get("birth_day", ""))

    def turn_on(name: str) -> None:
        picks = widgets.picks(g.store.settings(), is_live())
        if name in widgets.WIDGETS and name not in dict(picks["on"]):
            save(picks | {"on": [*picks["on"], [name, widgets.a_side(picks)]]})

    @app.post("/widgets/show/<name>")
    def show_widget(name):
        """Turn one on from the page where it's filled in."""
        turn_on(name)
        return back(name)

    @app.post("/widgets/arrange")
    def arrange_widget():
        """One widget that someone dragged to another place on the Calendar page, or gave another size there."""
        f, picks = request.form, widgets.picks(g.store.settings(), is_live())
        name, spot, size = f.get("name"), f.get("spot"), f.get("size")
        if name not in dict(picks["on"]):  # turned off since the page was opened
            abort(404)
        if size in widgets.SIZES:
            save(picks | {"sizes": {k: v for k, v in picks["sizes"].items() if k != name} | ({name: size} if size != "medium" else {})})
            return back(name)  # with more or less of it
        if spot not in ("left", "right", "bottom"):
            abort(400)
        save(widgets.move(picks, name, spot, f.get("before", "")))
        return "", 204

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
            "widgets_pick.html", page="widgets", s=s, live=live, on=on, size=picks["sizes"], sizes=widgets.SIZES, spots=widgets.SPOTS,
            tucked=widgets.TUCKED, widgets=widgets.WIDGETS, order=[*on, *(k for k in widgets.WIDGETS if k not in on)],
            months=list(calendar.month_name), born=[int(n) for n in s["birthday"].split("-")] if s["birthday"] else [0, 0],
            sign=zodiac.SIGNS[zodiac.sign_for(s["birthday"])][0] if s["birthday"] else "", units=weather.UNITS, places=places, arrangeable=bool(on), has_weather=bool(g.store.weather(datetime.now(zone()))),
            filled=("todos", "groceries", "notes", "dinner", "habits", "routines", "photo"),
        )

    @app.get("/widgets/preview.png")
    def preview_widgets():
        """The picture with picks that aren't saved yet, or with `saved` the ones that are, and which of them don't fit."""
        live = (1920, 1080, 2 / 3) if is_live() else None
        image, layout = draw(*scene(None, live, False, None if request.args.get("saved") else read_picks(request.args) | {"birthday": read_birthday(request.args)}))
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
