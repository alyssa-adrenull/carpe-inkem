"""Little badges for keeping something up, such as a month of journal lines.

They're counted from what's already saved each time someone looks, so nothing new is kept and deleting something takes its badge
along. They count days in all where they can, since a missed day shouldn't cost anyone a badge. Only the person's own pages show them:
never a screen, a shared calendar, an alert or a printed month.

Left out on purpose: period tracking and gift ideas, which nothing else may mention, check-ins and routines, which promise not to keep
score, and savings, whose amounts stay on their own page.
"""
from __future__ import annotations

from typing import NamedTuple

from flask import flash, g, redirect, render_template, request, session, url_for

from . import pages
from .languages import say
from .year import longest_run


class Kind(NamedTuple):
    page: str  # its Page.id in pages.py
    got: str  # under a badge, with {} for how many
    says: str  # how to get there, with {} for how many
    picture: tuple[str, dict]  # the endpoint that draws what's in the middle, and what goes in its address
    steps: tuple[tuple[int, str], ...]  # how many each badge takes, and its name. Four at most, one for each color of medal.


def _sticker(name: str) -> tuple[str, dict]:
    return "decor_file", {"name": name}


KINDS = {
    "journal": Kind("journal_page", "{} journal lines", "Write a line on {} days", ("shower_file", {"picture": "drop-blue"}),
                    ((7, "First drops of ink"), (30, "A month of ink"), (100, "Inkredible"), (365, "Inkdependent author"))),
    "wins": Kind("small_wins_page", "{} small wins", "Write down {} small wins", _sticker("star"),
                 ((10, "Small but mighty"), (50, "Win some, win more"), (100, "Winning streak"), (365, "Winfinity"))),
    "habits": Kind("widgets_page.habits", "{} days in a row", "Keep a habit up for {} days in a row", _sticker("check"),
                   ((7, "Going strong"), (30, "Creature of habit"), (100, "Hard habit to break"), (365, "Force of habit"))),
    "photos": Kind("photos_page", "{} photos", "Add a photo on {} days", _sticker("camera"),
                   ((7, "Picture this"), (30, "Oh, snap"), (100, "Photo finish"), (365, "The big picture"))),
    "moods": Kind("moods_page", "{} days colored in", "Pick a color for {} days", _sticker("rainbow"),
                  ((7, "First splash of color"), (30, "A colorful month"), (100, "Hue did it"), (365, "True colors"))),
    "goals": Kind("goals_page", "{} goals reached", "Reach {} of your goals", _sticker("burst"),
                  ((1, "Goal!"), (3, "Hat trick"), (10, "Goal getter"))),
    "shelf": Kind("shelf_page", "{} things finished", "Put {} things on your shelf", _sticker("book"),
                  ((5, "The plot thickens"), (25, "Shelf-made"), (50, "High shelf esteem"), (100, "Living library"))),
}
# What can earn one. A badge reached some other way, such as on a screen, is on the page the next time someone looks.
EARNING = {"save_line", "add_small_win", "mark_habit", "save_photo", "pick_mood", "reach_goal", "add_to_shelf"}


def counts(store) -> dict[str, int]:
    """How far someone got with each of KINDS."""
    with store.db() as db:
        found = dict(db.execute("""
            SELECT (SELECT COUNT(*) FROM journal) AS journal, (SELECT COUNT(*) FROM small_wins) AS wins, (SELECT COUNT(*) FROM day_photos) AS photos,
                (SELECT COUNT(*) FROM moods) AS moods, (SELECT COUNT(*) FROM goals WHERE done != '') AS goals, (SELECT COUNT(*) FROM shelf) AS shelf""").fetchone())
    return found | {"habits": max((longest_run(days) for _, _, days in store.lists.habit_days()), default=0)}


def earned(count: dict[str, int]) -> list[tuple[str, int]]:
    """Each badge someone has, as its kind and its place in the kind's steps."""
    return [(key, i) for key, kind in KINDS.items() for i, (most, _) in enumerate(kind.steps) if count[key] >= most]


def register(app) -> None:
    def on() -> bool:
        return g.store.settings()["badges"]

    def new_badge() -> str:
        """What was just earned, in words, once."""
        return session.pop("badge", "") if "user" in g else ""

    @app.context_processor
    def for_pages() -> dict:
        return {"badges_on": on, "new_badge": new_badge}

    @app.before_request
    def count_before():
        # Someone who hid the Badges page, or hasn't turned it on yet in simple mode, doesn't hear about them.
        if request.method == "POST" and request.endpoint in EARNING and on() and "badges_page" not in pages.hidden():
            g.badges_before = set(earned(counts(g.store)))

    @app.after_request
    def count_after(response):
        if "badges_before" in g and response.status_code < 400:
            new = [KINDS[key].steps[i][1] for key, i in earned(counts(g.store)) if (key, i) not in g.badges_before]
            if new:
                session["badge"] = say("New badge: {name}" if len(new) == 1 else "New badges: {name}", name=", ".join(map(say, new)))
        return response

    @app.get("/badges")
    def badges_page():
        if not on():
            return render_template("badges.html", page="badges", on=False)
        count, hidden = counts(g.store), pages.hidden()
        have, ahead = [], []
        for key, kind in KINDS.items():
            image, where = url_for(kind.picture[0], **kind.picture[1]), next(p for some in pages.GROUPS.values() for p in some if p.id == kind.page)
            every = [{"name": name, "image": image, "tier": i, "most": most, "says": say(kind.got).format(most) if most > 1 else say("Your first goal reached")}
                     for i, (most, name) in enumerate(kind.steps)]
            have += [b for b in every if count[key] >= b["most"]]
            left = next((b for b in every if count[key] < b["most"]), None)
            if left and (count[key] or kind.page not in hidden):  # a page someone hid doesn't ask for attention here
                ahead.append(left | {"count": count[key], "how": say(kind.says).format(left["most"]) if left["most"] > 1 else say("Reach one of your goals"), "url": where.url})
        return render_template("badges.html", page="badges", on=True, have=have, ahead=ahead)

    @app.post("/badges")
    def switch_badges():
        turned_on = request.form.get("on") == "1"
        g.store.save_settings(badges=turned_on)
        if not turned_on:
            session.pop("badge", None)
        flash("Badges are on." if turned_on else "Badges are off. You can turn them back on here.")
        return redirect(url_for("badges_page"))
