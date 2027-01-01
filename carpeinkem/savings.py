"""Savings goals: a jar for each thing someone saves for, which fills up as they write down what they put aside.

They belong to one person, and nothing here connects to a bank. Amounts are private, so only their own page and the paper
they print for themselves (paper.py) show them: no screen, shared calendar, alert, printed month or year in review does.
"""
from __future__ import annotations

import re
from datetime import date
from math import ceil, sqrt

from flask import flash, g, redirect, render_template, request, session, url_for

from .bills import SIGNS, read_amount, written
from .forms import telling
from .languages import say
from .languages.dates import write
from .palettes import HUES

TABLES = """
    CREATE TABLE IF NOT EXISTS savings (
        id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
        cents INTEGER NOT NULL, money TEXT NOT NULL,  -- the goal, and how to write amounts, such as "$#"
        until TEXT NOT NULL DEFAULT '',  -- the day they'd like to have it by, or empty
        color TEXT NOT NULL DEFAULT '',  -- one of palettes.HUES, "#rrggbb", or empty for the theme's own
        fill TEXT NOT NULL DEFAULT 'liquid', ball INTEGER NOT NULL DEFAULT 0);  -- one of FILLS, and the cents each ball is worth, or 0 to work it out
    CREATE TABLE IF NOT EXISTS savings_moves (
        id INTEGER PRIMARY KEY AUTOINCREMENT, jar INTEGER NOT NULL, day TEXT NOT NULL, cents INTEGER NOT NULL);  -- less than 0 for what was taken out
    CREATE INDEX IF NOT EXISTS savings_moves_jar ON savings_moves (jar);
"""
LONGEST, MOST_JARS, MOST_MOVES = 60, 100, 20_000
LAST = date(2100, 12, 31)
FILLS = {"liquid": "Liquid", "balls": "Balls"}
MOST_BALLS = 200
GONE = "That jar isn't there anymore, so nothing was changed."


class Savings:
    def __init__(self, db):
        self.db = db

    def all(self) -> list[dict]:
        """Each jar with what's `saved` in it and its `moves`, the latest first."""
        with self.db() as db:
            jars = {r["id"]: dict(r) | {"moves": []} for r in db.execute("SELECT * FROM savings ORDER BY id")}
            for m in db.execute("SELECT * FROM savings_moves ORDER BY id DESC"):
                if m["jar"] in jars:
                    jars[m["jar"]]["moves"].append(dict(m) | {"day": date.fromisoformat(m["day"])})
        return [j | {"saved": sum(m["cents"] for m in j["moves"]), "until": date.fromisoformat(j["until"]) if j["until"] else None} for j in jars.values()]

    def one(self, jar_id: int) -> dict:
        found = next((j for j in self.all() if j["id"] == jar_id), None)
        if not found:
            raise ValueError(GONE)
        return found

    def add(self, title: str, cents: int, money: str, until: date | None, start: int, today: date, color: str = "", fill: str = "liquid", ball: int = 0) -> int:
        with self.db() as db:
            if db.execute("SELECT COUNT(*) FROM savings").fetchone()[0] >= MOST_JARS:
                raise ValueError(f"The shelf is full: there's room for {MOST_JARS} jars.")
            jar_id = db.execute("INSERT INTO savings (title, cents, money, until, color, fill, ball) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (title, cents, money, str(until or ""), color, fill, ball)).lastrowid
            if start:
                db.execute("INSERT INTO savings_moves (jar, day, cents) VALUES (?, ?, ?)", (jar_id, str(today), start))
        return jar_id

    def change(self, jar_id: int, title: str, cents: int, money: str, until: date | None, color: str = "", fill: str = "liquid", ball: int = 0) -> None:
        with self.db() as db:
            if not db.execute("UPDATE savings SET title = ?, cents = ?, money = ?, until = ?, color = ?, fill = ?, ball = ? WHERE id = ?",
                              (title, cents, money, str(until or ""), color, fill, ball, jar_id)).rowcount:
                raise ValueError(GONE)

    def move(self, jar_id: int, day: date, cents: int) -> bool:
        """Put money in, or take it out with less than 0. Returns whether that filled the jar."""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            jar = db.execute("SELECT cents FROM savings WHERE id = ?", (jar_id,)).fetchone()
            if not jar:
                raise ValueError(GONE)
            if db.execute("SELECT COUNT(*) FROM savings_moves").fetchone()[0] >= MOST_MOVES:
                raise ValueError(f"There's room for {MOST_MOVES:,} amounts, and you've filled it.")
            before = self._saved(db, jar_id)
            if before + cents < 0:
                raise ValueError("There isn't that much in the jar.")
            db.execute("INSERT INTO savings_moves (jar, day, cents) VALUES (?, ?, ?)", (jar_id, str(day), cents))
            return before < jar["cents"] <= before + cents

    def undo(self, jar_id: int, move_id: int) -> None:
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM savings_moves WHERE id = ? AND jar = ?", (move_id, jar_id))
            if self._saved(db, jar_id) < 0:
                raise ValueError("More was taken out since then, so removing this would leave less than nothing in the jar.")

    def remove(self, jar_id: int) -> None:
        with self.db() as db:
            db.execute("DELETE FROM savings_moves WHERE jar = ?", (jar_id,))
            db.execute("DELETE FROM savings WHERE id = ?", (jar_id,))

    @staticmethod
    def _saved(db, jar_id: int) -> int:
        return db.execute("SELECT COALESCE(SUM(cents), 0) FROM savings_moves WHERE jar = ?", (jar_id,)).fetchone()[0]


def full(jar: dict) -> bool:
    return jar["saved"] >= jar["cents"]


def share(jar: dict) -> float:
    """How full it is, from 0 to 1."""
    return min(1, jar["saved"] / jar["cents"])


def ball_worth(jar: dict) -> int:
    """The cents each ball stands for: what they picked, or the smallest round amount that takes 50 balls at most."""
    if jar["ball"]:
        return jar["ball"]
    size = 1
    while True:
        for n in (1, 2, 5):
            if jar["cents"] <= n * size * 50:
                return n * size
        size *= 10


def pile(jar: dict) -> dict:
    """The balls: how many it takes to fill the jar, how many are in it, and how much of the next one, from 0 to 1."""
    each = ball_worth(jar)
    count = ceil(jar["cents"] / each)
    inside = count if full(jar) else jar["saved"] // each
    # The last one is worth what's left, when the goal isn't a round number of them.
    part = 0 if full(jar) else (jar["saved"] - inside * each) / min(each, jar["cents"] - inside * each)
    return {"count": count, "in": inside, "part": part, "each": each}


def stacked(count: int, wide: float, tall: float) -> tuple[float, list[tuple[float, float]]]:
    """The size of that many balls and where each goes, from the bottom up, to fill a space that's so wide and tall.
    Gives the radius, and the middle of each from the left and the bottom."""
    best = None
    for across in range(1, count + 1):
        r = wide / across / 2
        for snug in (True, False):  # every other row in the gaps of the one below, or straight up
            rows, left = [], count
            while left > 0:
                room = across - (snug and len(rows) % 2 and across > 1)
                rows.append((min(left, room), room))
                left -= room
            rise = r * (sqrt(3) if snug and across > 1 else 2)
            high = 2 * r + rise * (len(rows) - 1)
            if high <= tall and (not best or high > best[0] * 1.02):
                best = high, r, rise, rows
        if best and best[1] > r * 1.5:
            break  # smaller ones would only leave more room
    if not best:  # too flat a space for even one row, which no jar is
        return 0, []
    _, r, rise, rows = best
    places = []
    for i, (some, room) in enumerate(rows):
        first = (wide - 2 * r * room) / 2 + r + 2 * r * ((room - some) // 2)  # the top row is in the middle
        places += [(first + 2 * r * n, r + rise * i) for n in range(some)]
    return r, places


def long_day(day: date) -> str:
    return write(day, "%B %-d, %Y")


def pace(jar: dict, today: date) -> str:
    """What it takes to get there by the day they picked."""
    left, until = jar["cents"] - jar["saved"], jar["until"]
    if left <= 0 or not until:
        return ""
    days = (until - today).days
    if days < 0:
        return say(f"The day you picked was {long_day(until)}. You can pick a later one, or none at all.")
    if days < 14:
        return say(f"You wanted to have it by {long_day(until)}.")
    count, each = (days // 7, "week") if days < 70 else (round(days / 30.44), "month")
    return say(f"About {written(ceil(left / count / 100) * 100, jar['money'])} a {each} gets you there by {long_day(until)}.")


def register(app, today, shown_colors):
    """`shown_colors` turns colors from HUES or like "#rrggbb" into how the site shows them, in light and in dark."""
    def usual_money() -> str:
        """The way they wrote the last goal, or what's usual where they are."""
        jars = g.store.savings.all()
        return jars[-1]["money"] if jars else SIGNS.get(g.store.settings()["holidays"], "#")

    def read(typed: str, money: str) -> int:
        """An amount for a jar that's counted in `money`."""
        cents, look = read_amount(typed[:40], money)
        if not cents:
            raise ValueError("Write an amount, such as 20.")
        if look.strip("# ") != money.strip("# "):
            raise ValueError(f"This jar is counted like {written(2000, money)}, so write the amount that way.")
        return cents

    def read_look(f, cents: int, money: str) -> tuple[str, str, int]:
        color = f.get("color", "")
        if color == "own":
            color = f.get("own", "").lower()
        if color and color not in HUES and not re.fullmatch("#[0-9a-f]{6}", color):
            raise ValueError("Pick a color.")
        fill, ball = f.get("fill", "liquid"), 0
        if fill not in FILLS:
            raise ValueError("Pick what fills the jar.")
        if fill == "balls" and f.get("ball", "").strip():
            ball = read(f["ball"], money)
            if ball > cents:
                raise ValueError("One ball can't be worth more than the whole goal.")
            if ceil(cents / ball) > MOST_BALLS:
                raise ValueError(f"That takes {ceil(cents / ball):,} balls, and the jar holds {MOST_BALLS}. Make each one worth at least {written(ceil(cents / MOST_BALLS), money)}.")
        return color, fill, ball

    def read_jar(f, usual: str, before: date | None = None) -> tuple:
        """What Savings.change takes."""
        title = " ".join(f.get("title", "").split())[:LONGEST]
        if not title:
            raise ValueError("Write what you're saving for.")
        cents, money = read_amount(f.get("goal", "")[:40], usual)
        if not cents:
            raise ValueError("Write how much you need, such as 500.")
        try:
            until = date.fromisoformat(f["until"]) if f.get("until") else None
        except ValueError:
            raise ValueError("Pick a day, or leave it empty.") from None
        if until and until != before and not today() < until <= LAST:
            raise ValueError("Pick a day after today, or leave it empty.")
        return title, cents, money, until, *read_look(f, cents, money)

    def back(jar_id: int | None = None):
        return redirect(url_for("savings_page", _anchor=jar_id and f"jar{jar_id}"))

    @app.route("/savings", methods=["GET", "POST"])
    def savings_page():
        now, form = today(), {}
        if request.method == "POST":
            form = request.form.to_dict()
            with telling():  # everything typed stays on the page
                title, cents, money, until, *look = read_jar(form, usual_money())
                start = read(form["start"], money) if form.get("start", "").strip() else 0
                return back(g.store.savings.add(title, cents, money, until, start, now, *look))
        burst = session.pop("burst", "")
        jars = []
        for j in g.store.savings.all():
            poured = j["moves"][0]["cents"] if burst == f"jar/{j['id']}" and j["moves"] else 0
            money = j["money"]
            jars.append(j | {
                "full": full(j), "share": share(j), "before": max(0, min(1, (j["saved"] - poured) / j["cents"])), "percent": int(share(j) * 100),
                "pile": pile(j), "ball_worth": written(ball_worth(j), money), "ball": written(j["ball"] or None, money),
                "in_it": written(j["saved"], money), "goal": written(j["cents"], money), "left": written(max(0, j["cents"] - j["saved"]), money), "pace": pace(j, now),
                "listed": [m | {"amount": ("−" if m["cents"] < 0 else "+") + written(abs(m["cents"]), money), "on": long_day(m["day"])} for m in j["moves"]]})
        jars.sort(key=lambda j: j["full"])  # full ones go to the end of the shelf
        light, dark = shown_colors([*HUES, *(j["color"] for j in jars if j["color"].startswith("#"))])
        return render_template("savings.html", page="savings", light=light, dark=dark, hues=HUES, fills=FILLS, stacked=stacked, jars=jars, form=form, today=now, longest=LONGEST, last=LAST, won=session.pop("won", ""), burst=burst)

    @app.post("/savings/<int:jar_id>")
    def change_jar(jar_id):
        with telling():
            before = g.store.savings.one(jar_id)
            g.store.savings.change(jar_id, *read_jar(request.form, before["money"], before["until"]))
            flash("Saved.")
        return back(jar_id)

    @app.post("/savings/<int:jar_id>/move")
    def move_savings(jar_id):
        with telling():
            jar, out = g.store.savings.one(jar_id), request.form.get("way") == "out"
            cents = read(request.form.get("amount", ""), jar["money"])
            filled = g.store.savings.move(jar_id, today(), -cents if out else cents)
            if g.store.settings()["confetti"] and not out:
                session["burst"] = f"jar/{jar_id}"
                if filled:
                    session["won"] = say(f"Your jar is full: {jar['title']}!")
        return back(jar_id)

    @app.post("/savings/<int:jar_id>/moves/<int:move_id>/delete")
    def undo_savings(jar_id, move_id):
        with telling():
            g.store.savings.undo(jar_id, move_id)
        return back(jar_id)

    @app.post("/savings/<int:jar_id>/delete")
    def delete_jar(jar_id):
        g.store.savings.remove(jar_id)
        return back()
