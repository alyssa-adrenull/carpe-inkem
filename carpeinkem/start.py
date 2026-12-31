"""The setup list: what a new person can do first, and what's done already.

Steps tick themselves off by looking at what's there, so nothing has to be kept in step. Only skipped ones are saved, and
"dates", which can't be told from its settings since they start out filled in.
"""
from __future__ import annotations

from typing import NamedTuple

from flask import abort, g, redirect, render_template, request, url_for

from . import backup, holidays
from .forms import ZONES

GUIDE = "https://github.com/alyssa-adrenull/carpeinkem/blob/main/docs/server.md"


class Step(NamedTuple):
    key: str
    name: str
    about: str
    done: bool
    links: list[tuple[str, str, str]]  # a name and an address, or a type of display to switch to first
    skipped: bool = False


def register(app, accounts, client, weekdays):
    def for_everyone() -> list[Step]:
        settings = url_for("settings_page", _anchor="google" if client else "linked")
        return [
            Step("dates", "Check your dates and times", "So today is really today, and the right holidays show.",
                 "dates" in g.store.settings()["steps"], []),
            Step("link", "Bring in the calendar you already use", "Link Google, Apple or Outlook, and its events show up here too.",
                 bool(g.store.links() or client and g.store.google.accounts()), [("Link a calendar", settings, "")]),
            Step("phone", "Put it on your phone", "Open this site on your phone to add its icon there and get alerts for reminders.",
                 bool(accounts.phones(g.user["id"])), [("Get the app", url_for("app_page"), ""), ("Turn on alerts", url_for("alerts_page"), "")]),
            Step("screen", "Put it on a screen", "Which kind do you have? You can use both, and it's fine to have none.",
                 bool(accounts.screens.of(g.user["id"])), [("Tablet, monitor or TV", "", "live"), ("E-ink screen", "", "eink")]),
            Step("share", "Share with the people you live with", "One calendar that everyone in it can change, with to-dos and groceries. Your own stays private.",
                 bool(g.shared), [("Make a shared calendar", url_for("shared_page"), "")]),
        ]

    def for_owner() -> list[Step]:
        about = accounts.about()
        return [
            Step("about", "Say who runs this site", "Your name and an email address, for the terms, privacy and welcome pages.",
                 bool(about["name"] and about["contact"]), [("Add them", url_for("people_page", _anchor="about"), "")]),
            Step("backups", "Turn on backups", "If the server breaks, everyone's calendars go with it. The server guide has the steps.",
                 bool(backup.status()), [("Open the guide", f"{GUIDE}#backups", "")]),
            Step("invite", "Invite people", "Send someone a link, and they get a private calendar of their own.",
                 len(accounts.all()) > 1, [("Make an invite", url_for("people_page"), "")]),
        ]

    def steps() -> list[tuple[str, list[Step]]]:
        saved = g.store.settings()["steps"]
        found = [("", for_everyone())] + ([("For running this site", for_owner())] if g.user["owner"] else [])
        return [(title, [s._replace(skipped=s.key in saved and not s.done) for s in some]) for title, some in found]

    def left() -> tuple[int, int] | None:
        """How many steps are finished and how many there are, for the Calendar page. None once it shouldn't say anything."""
        if not g.store.settings()["setup"]:
            return None
        every = [s for _, some in steps() for s in some]
        finished = sum(s.done or s.skipped for s in every)
        return (finished, len(every)) if finished < len(every) else None

    @app.get("/start")
    def start_page():
        return render_template("start.html", page="start", steps=steps(), settings=g.store.settings(), countries=holidays.COUNTRIES,
                               weekdays=weekdays, zones=ZONES)

    @app.post("/start/skip")
    def skip_step():
        key = request.form.get("step")
        if key not in {s.key for _, some in steps() for s in some}:
            abort(400)
        finish(key)
        return redirect(url_for("start_page", _anchor=key))

    @app.post("/start/hide")
    def hide_setup():
        g.store.save_settings(setup=False)
        return redirect(url_for("index"))

    def finish(key: str) -> None:
        g.store.save_settings(steps=sorted({*g.store.settings()["steps"], key}))

    return left, finish
