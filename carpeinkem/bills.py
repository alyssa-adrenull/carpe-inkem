"""Subscriptions, free trials and bills: when each is next, and the heads-up before it.

They show on the calendar by name only. What they cost stays on their own page, and in alerts for those who let those say everything.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for

from . import repeats
from .forms import telling
from .languages import say
from .languages.dates import write
from .model import Event
from .repeats import days_of

TABLES = """
    CREATE TABLE IF NOT EXISTS bills (
        id INTEGER PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL,
        cents INTEGER, money TEXT NOT NULL DEFAULT '#',  -- no cents if they didn't say, and how to write it, such as "$#"
        first_day TEXT NOT NULL, repeat TEXT NOT NULL, step INTEGER NOT NULL, pattern TEXT NOT NULL, until TEXT,  -- see repeats.py
        ahead INTEGER NOT NULL,  -- one of AHEAD
        handled TEXT NOT NULL DEFAULT '',  -- a bill's days up to this one don't need paying anymore
        paid TEXT NOT NULL DEFAULT '');  -- the last day someone marked as paid
"""
KINDS = {"subscription": "Subscription", "trial": "Free trial", "bill": "Bill to pay"}
REPEATS = {"none": "Just once"} | {k: repeats.REPEATS[k] for k in ("weekly", "monthly", "yearly")}
AHEAD = {0: "On the day", 1: "1 day before", 3: "3 days before", 7: "1 week before", 14: "2 weeks before", 30: "30 days before", -1: "No heads-up"}
MOST = 200
GONE = "That one isn't there anymore, so nothing was changed."
SCHEDULE = ("kind", "first_day", "repeat", "step", "pattern")
END = date(2101, 1, 1)  # after the last year a form takes
# The sign for an amount typed without one, by whose holidays someone sees. Elsewhere it's left out until they type one.
SIGNS = dict.fromkeys(("US", "CA", "AU", "NZ"), "$#") | {"GB": "£#"} | dict.fromkeys(
    ("AT", "BE", "CY", "DE", "EE", "ES", "FI", "FR", "GR", "HR", "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PT", "SI", "SK"), "€#")


@dataclass(frozen=True)
class Due:
    """One for the widget."""
    title: str
    when: str


def read_amount(typed: str, usual: str) -> tuple[int | None, str]:
    """The cents, and how to write it: "$#" or "# kr". `usual` is for a number by itself."""
    typed = " ".join(typed.split())
    if not typed:
        return None, "#"
    found = re.fullmatch(r"([^0-9#.,' +-]{0,4}) ?([0-9][0-9.,' ]*?) ?([^0-9#.,' +-]{0,4})", typed)
    number = found and re.fullmatch(r"([0-9]+(?:[.,][0-9]{3})*)(?:[.,]([0-9]{1,2}))?", re.sub("[' ]", "", found[2]))
    whole = number and re.sub("[.,]", "", number[1])
    if not number or len(whole) > 9:
        raise ValueError("Write the amount as a number, such as 15.49.")
    before, after = found[1], found[3]
    look = f"{before}{' ' if before.isalpha() else ''}#" if before else f"# {after}" if after else usual
    return int(whole) * 100 + int((number[2] or "0").ljust(2, "0")), look


def written(cents: int | None, look: str) -> str:
    return "" if cents is None else look.replace("#", f"{cents // 100:,}" + (f".{cents % 100:02}" if cents % 100 else ""))


def ends_trial(b: dict, day: date) -> bool:
    """A trial ends on its first day, and is a subscription from then on."""
    return b["kind"] == "trial" and day.isoformat() == b["first_day"]


def named(b: dict, day: date) -> str:
    """What the calendar says on one of its days."""
    if b["kind"] == "bill":
        if day.isoformat() == b["paid"]:
            return say(f"{b['title']} paid")
        return b["title"] if day.isoformat() <= b["handled"] else say(f"{b['title']} due")
    return say(f"{b['title']} free trial ends" if ends_trial(b, day) else f"{b['title']} renews")


def upcoming(b: dict, today: date) -> date | None:
    """The next day something happens, or for a bill, the first one that isn't paid, which can be in the past."""
    start = today
    if b["kind"] == "bill":
        start = date.fromisoformat(b["handled"]) + timedelta(1) if b["handled"] else date.min
    return next(days_of(b, start, END), None)


def day_words(day: date, today: date) -> str:
    near = {0: "today", 1: "tomorrow", -1: "yesterday"}.get((day - today).days)
    return say(near) if near else write(day, "%a, %b %-d" if abs(day - today) < timedelta(300) else "%a, %b %-d, %Y")


def what_happens(b: dict, day: date, today: date) -> str:
    """Such as "Free trial ends tomorrow"."""
    verb = ("Was due" if day < today else "Due") if b["kind"] == "bill" else "Free trial ends" if ends_trial(b, day) else "Renews"
    return say("{verb} {when}", verb=verb, when=day_words(day, today))


def times_a_year(b: dict) -> float:
    if b["repeat"] == "weekly":
        return 365.25 / 7 / b["step"] * len(repeats.weekdays(b["pattern"]) or [0])
    return {"none": 0, "monthly": 12, "yearly": 1}[b["repeat"]] / b["step"]


def total(bills: list[dict], today: date) -> dict[str, dict[str, str]]:
    """What everything that repeats comes to, for each currency, and what trials would add once they end."""
    sums = {"now": Counter(), "trials": Counter()}
    for b in bills:
        if b["cents"] and b["repeat"] != "none" and next(days_of(b, today, END), None):
            sums["trials" if b["kind"] == "trial" and b["first_day"] >= today.isoformat() else "now"][b["money"]] += b["cents"] * times_a_year(b)

    def listed(some: Counter, months: int) -> str:
        return repeats.listed([written(round(cents / months), look) for look, cents in some.items()]) if some else ""

    return {k: {"month": listed(s, 12), "year": listed(s, 1)} for k, s in sums.items()}


class Bills:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM bills ORDER BY id")]

    def one(self, bill_id: int) -> dict:
        found = next((b for b in self.all() if b["id"] == bill_id), None)
        if not found:
            raise ValueError(GONE)
        return found

    def save(self, values: dict, today: date, before: dict | None = None, here: bool = True) -> None:
        """Add one, or change `before`. When that's on another calendar it isn't `here`, and this adds it with what's paid."""
        row = {"handled": "", "paid": ""} | {k: before[k] for k in ("handled", "paid") if before} | values
        # With a new schedule, days that already went by don't turn up as unpaid. A bill that's due once can be late from the start.
        if row["repeat"] != "none" and not (before and all(before[k] == row[k] for k in SCHEDULE)):
            row["handled"] = max(row["handled"], (today - timedelta(1)).isoformat())
        with self.db() as db:
            if before and here:
                if not db.execute(f"UPDATE bills SET {', '.join(f'{k} = :{k}' for k in row)} WHERE id = :id", row | {"id": before["id"]}).rowcount:
                    raise ValueError(GONE)
                return
            if db.execute("SELECT COUNT(*) FROM bills").fetchone()[0] >= MOST:
                raise ValueError(f"That's the most one calendar can hold ({MOST}).")
            db.execute(f"INSERT INTO bills ({', '.join(row)}) VALUES ({', '.join(f':{k}' for k in row)})", row)

    def delete(self, bill_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM bills WHERE id = ?", (bill_id,))

    def pay(self, bill_id: int, day: date, done: bool) -> None:
        """Mark one of a bill's days as paid, or not after all. It says which day, so two people doing it at once pay it once."""
        b = self.one(bill_id)
        if b["kind"] != "bill" or not any(days_of(b, day, day + timedelta(1))):
            raise ValueError(GONE)
        with self.db() as db:
            if done:
                db.execute("UPDATE bills SET handled = :day, paid = :day WHERE id = :id AND handled < :day", {"day": day.isoformat(), "id": bill_id})
            else:
                db.execute("UPDATE bills SET handled = ?, paid = '' WHERE id = ? AND handled = ?",
                           ((day - timedelta(1)).isoformat(), bill_id, day.isoformat()))

    # What other pages use

    def events(self, start: date, end: date, color: int = 0, cal: int | None = None) -> list[tuple[Event, dict]]:
        found = []
        for b in self.all():
            for day in days_of(b, start, end):
                midnight = datetime.combine(day, time())
                row = {"bill": b["id"], "cal": cal, "done": b["kind"] == "bill" and day.isoformat() <= b["handled"]}
                found.append((Event(named(b, day), midnight, midnight + timedelta(1), True, calendar=color), row))
        return found

    def alerts(self) -> list[dict]:
        """As rows for alerts.due. `says` gives the words for one of the days, or nothing if it's paid."""
        def says(b):
            return lambda day: "" if b["kind"] == "bill" and day.isoformat() <= b["handled"] else named(b, day)

        rows = []
        for b in self.all():
            # A bill that still isn't paid gets a second one on the day.
            for days in {b["ahead"], 0} if b["kind"] == "bill" and b["ahead"] > 0 else {b["ahead"]}:
                rows.append(b | {"reminder": "bill", "alert": days * 1440 if days >= 0 else -1, "start_time": None,
                                 "location": written(b["cents"], b["money"]), "says": says(b)})
        return rows

    def close(self, today: date) -> list[tuple[date, Due]]:
        """What's late, or near enough for its heads-up."""
        found = []
        for b in self.all():
            day = upcoming(b, today)
            if day and day <= today + timedelta(max(b["ahead"], 0)):
                found.append((day, Due(b["title"], what_happens(b, day, today))))
        return found


def register(app, accounts, store_for, today, zone, week_start, read_event_form):
    def everywhere() -> list[tuple[dict | None, Bills]]:
        return [(None, g.store.bills)] + [(c, accounts.shared.store(c).bills) for c in g.shared]

    def usual_money() -> str:
        """The way they wrote the last one, or what's usual where they are."""
        last = next((b["money"] for b in reversed(g.store.bills.all()) if b["cents"] is not None), None)
        return last or SIGNS.get(g.store.settings()["holidays"], "#")

    def read(f) -> dict:
        if f.get("kind") not in KINDS:
            raise ValueError("Pick what kind it is.")
        title = " ".join(f.get("title", "").split())[:100]
        if not title:
            raise ValueError("Give it a name, such as Netflix or Rent.")
        if f.get("repeat") not in REPEATS:
            raise ValueError("Pick how often it comes back.")
        if f.get("ahead") not in map(str, AHEAD):
            raise ValueError("Pick when to get a heads-up.")
        cents, money = read_amount(f.get("amount", "")[:40], usual_money())
        dates = read_event_form(f.to_dict() | {"title": title, "all_day": "1", "last_day": ""})
        return {k: dates[k] for k in ("first_day", "repeat", "step", "pattern", "until")} | {
            "kind": f["kind"], "title": title, "ahead": int(f["ahead"]), "cents": cents, "money": money}

    def tell_if_late(values: dict) -> None:
        """A heads-up that would have come before now never will, so say so while it can still be changed."""
        now, ahead = datetime.now(zone()), values["ahead"]
        day = next(days_of(values, now.date(), END), None)
        if ahead > 0 and day and datetime.combine(day - timedelta(ahead), time(9)) <= now.replace(tzinfo=None):
            flash(f"{values['title']} is saved. {what_happens(values, day, now.date())}, which is too soon for the heads-up you picked, "
                  "so it starts with the time after that." if values["repeat"] != "none" else
                  f"{values['title']} is saved. {what_happens(values, day, now.date())}, which is too soon for the heads-up you picked.")

    @app.route("/bills", methods=["GET", "POST"])
    @app.route("/bills/<int:bill_id>", methods=["GET", "POST"])
    def bills_page(bill_id=None):
        now, source, before = today(), store_for(request.args.get("cal")), None
        if bill_id is not None:
            before = next((b for b in source.bills.all() if b["id"] == bill_id), None)
            if not before:
                return redirect(url_for("bills_page"))
        form = before and before | {"amount": written(before["cents"], before["money"]), "calendar": request.args.get("cal", "")}
        form = form or {"kind": "subscription", "repeat": "monthly", "ahead": 7}
        if request.method == "POST":
            form = request.form.to_dict()
            with telling():  # everything typed stays on the page
                values = read(request.form)
                target = store_for(request.form.get("calendar", request.args.get("cal")))
                here = target.path == source.path
                target.bills.save(values, now, before, here)
                if before and not here:
                    source.bills.delete(bill_id)
                tell_if_late(values)
                return redirect(url_for("bills_page"))
        saved = []
        for c, bills in everywhere():
            for b in bills.all():
                day = upcoming(b, now)
                paid = b["paid"] and b["paid"] == b["handled"] and date.fromisoformat(b["paid"])
                saved.append(b | {
                    "on": c, "cal": c and c["id"], "next": day, "late": bool(day and day < now), "says": day and what_happens(b, day, now),
                    "amount": written(b["cents"], b["money"]), "how": repeats.words(b), "trial": bool(day and ends_trial(b, day)),
                    "paid_on": paid and day_words(paid, now), "can_pay": b["kind"] == "bill" and day and day <= now + timedelta(max(b["ahead"], 14))})
        saved.sort(key=lambda b: (b["next"] is None, b["next"] or now, b["title"].casefold()))
        return render_template(
            "bills.html", page="calendar", form=form, editing=bill_id, saved=saved, kinds=KINDS, repeats=REPEATS, aheads=AHEAD, today=now,
            week_start=week_start(), zone=zone().key, total=total(saved, now), phones=len(accounts.phones(g.user["id"])))

    @app.post("/bills/<int:bill_id>/paid")
    def pay_bill(bill_id):
        try:
            day = date.fromisoformat(request.form.get("day", ""))
        except ValueError:
            abort(400)
        with telling():
            store_for(request.args.get("cal")).bills.pay(bill_id, day, request.form.get("done") == "1")
        return redirect(url_for("bills_page"))

    @app.post("/bills/<int:bill_id>/delete")
    def delete_bill(bill_id):
        store_for(request.args.get("cal")).bills.delete(bill_id)
        return redirect(url_for("bills_page"))
