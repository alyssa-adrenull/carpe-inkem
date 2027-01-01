"""A photo a day: one picture for any day, with a few words if someone likes, and the year as a grid.

Photos belong to one person. Only the Photos page, their own year in review and book, and, for
today's, their own Calendar page show them, and their own
searches find the captions (search.py), unless they put a copy of one in the photo of the day (lists.py), which goes on screens. The privacy page promises that.

The pictures aren't in the database, because a backup sends that again every night. Each is an encrypted file that
never changes (see vault.py), so a backup sends it once. A new picture for a day gets a new name.
"""
from __future__ import annotations

import io
import os
import secrets
import shutil
import time as clock
from contextlib import suppress
from datetime import date
from pathlib import Path

from flask import Response, abort, flash, g, get_template_attribute, jsonify, redirect, render_template, request, url_for
from PIL import Image, ImageOps
from werkzeug.exceptions import RequestEntityTooLarge

from . import lists, vault
from .languages import say

TABLES = """
    CREATE TABLE IF NOT EXISTS day_photos (  -- name is what its files are called
        day TEXT PRIMARY KEY, name TEXT NOT NULL, caption TEXT NOT NULL DEFAULT '', width INTEGER NOT NULL, height INTEGER NOT NULL);
"""
LONGEST = 140
SMALL = 320  # pixels each way, for the grid
MOST_BYTES = 400_000  # for one picture
ROOM = 3 * 2**30  # bytes to leave free on the server, which backups, updates and other sites need too
ANOTHER = "There's already another photo for this day, maybe from another device. It's shown here. To replace it, pick yours again."
ANOTHER_THERE = "There's already another photo for today, maybe from another device. Save again to replace it with this one."
GONE = "That photo isn't there anymore, so nothing was changed."


class Photos:
    def __init__(self, db, folder: Path, key: str):
        self.db, self.folder, self.key = db, folder, key

    def _file(self, name: str, small: bool = False) -> Path:
        return self.folder / f"{name}{'-small' if small else ''}{vault.PHOTO}"

    def _drop(self, name: str) -> None:
        for small in (False, True):
            self._file(name, small).unlink(missing_ok=True)

    def year(self, year: int) -> list[dict]:
        """A year's photos, oldest first."""
        with self.db() as db:
            rows = db.execute("SELECT * FROM day_photos WHERE day BETWEEN ? AND ? ORDER BY day", (f"{year}-01-01", f"{year}-12-31"))
            return [dict(r) | {"day": date.fromisoformat(r["day"])} for r in rows]

    def years(self) -> list[int]:
        """The ones with something in them, newest first."""
        with self.db() as db:
            return [int(r[0]) for r in db.execute("SELECT DISTINCT substr(day, 1, 4) FROM day_photos ORDER BY 1 DESC")]

    def on(self, day: date) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT * FROM day_photos WHERE day = ?", (str(day),)).fetchone()
        return dict(row) | {"day": day} if row else None

    def picture(self, day: date, small: bool = False) -> bytes | None:
        """The JPEG itself, at most lists.PHOTO_SIDE on its long side, or a small square."""
        found = self.on(day)
        with suppress(FileNotFoundError):  # replaced or removed a moment ago
            return vault.read_photo(self._file(found["name"], small), self.key) if found else None

    def save(self, day: date, data: bytes, caption: str, seen: str) -> bool:
        """Set a day's photo. `seen` is the name of the one that was on the page. If there's another by now, it stays, and this is False."""
        self.folder.mkdir(mode=0o700, exist_ok=True)
        if shutil.disk_usage(self.folder).free < ROOM:
            raise ValueError("This site is running out of room for photos, so it wasn't saved. Tell the person who runs it.")
        jpeg = lists.shrink(data, MOST_BYTES)
        with Image.open(io.BytesIO(jpeg)) as image:
            width, height = image.size
            buffer = io.BytesIO()
            ImageOps.fit(image, (SMALL, SMALL)).save(buffer, "JPEG", quality=76, optimize=True)
        name = secrets.token_hex(16)
        try:
            vault.write_photo(self._file(name), self.key, jpeg)
            vault.write_photo(self._file(name, small=True), self.key, buffer.getvalue())
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("SELECT name FROM day_photos WHERE day = ?", (str(day),)).fetchone()
                before = row["name"] if row else ""
                saved = before in ("", seen)
                if saved:
                    db.execute("INSERT OR REPLACE INTO day_photos (day, name, caption, width, height) VALUES (?, ?, ?, ?, ?)", (str(day), name, caption, width, height))
        except BaseException:
            self._drop(name)
            raise
        self._drop(before if saved else name)
        self._tidy()
        return saved

    def describe(self, day: date, caption: str) -> bool:
        with self.db() as db:
            return bool(db.execute("UPDATE day_photos SET caption = ? WHERE day = ?", (caption, str(day))).rowcount)

    def remove(self, day: date) -> None:
        found = self.on(day)
        if found:
            with self.db() as db:
                db.execute("DELETE FROM day_photos WHERE day = ? AND name = ?", (str(day), found["name"]))
            self._drop(found["name"])

    def _tidy(self) -> None:
        """Delete files no day has, from when the server stopped halfway or a backup was made in between."""
        with self.db() as db:
            names = {r[0] for r in db.execute("SELECT name FROM day_photos")}
        for path in self.folder.iterdir():
            with suppress(FileNotFoundError):
                if path.name.split(".")[0].removesuffix("-small") not in names and path.stat().st_mtime < clock.time() - 3600:
                    path.unlink()


def register(app, today, written_day, first_year: int):
    def back(day: date):
        return redirect(url_for("photos_page", day=day if day != today() else None))

    @app.get("/photos")
    def photos_page():
        now, mine = today(), g.store.photos
        day = written_day(request.args["day"]) if "day" in request.args else now
        return render_template(
            "photos.html", page="photos", today=now, day=day, first=date(first_year, 1, 1), photo=mine.on(day),
            photos=mine.year(day.year), years=mine.years(), longest=LONGEST,
        )

    @app.get("/photos/<day>.jpg")
    def day_photo(day):
        found = g.store.photos.picture(written_day(day), request.args.get("size") == "small") or abort(404)
        # Pages add the photo's name to the address, so a new one shows right away.
        return Response(found, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    # Messages are kept in a cookie for a moment, so they never repeat a caption.

    @app.post("/photos/<day>")
    def save_photo(day):
        day, mine = written_day(day), g.store.photos
        request.max_content_length = lists.PHOTO_BYTES
        saved, says = False, "Saved."
        try:
            caption = " ".join(request.form.get("caption", "").split())[:LONGEST]
            file = request.files.get("photo")
            if file and file.filename:
                with lists.SHRINKING:
                    saved = mine.save(day, file.read(), caption, request.form.get("seen", ""))
                if not saved:
                    says = ANOTHER
            elif request.form.get("seen"):
                saved = mine.describe(day, caption)
                says = says if saved else GONE
            else:
                says = say("Pick a photo first.")
        except RequestEntityTooLarge:
            flash("That photo is too big. Try a smaller copy.")
            return back(day)  # the form can't be read, so neither can where it came from
        except ValueError as error:
            says = say(str(error))
        if request.form.get("back") == "calendar":  # its script shows this, with the button as it is now
            button = get_template_attribute("_camera.html", "button")
            return jsonify(saved=saved, says=say(ANOTHER_THERE) if says == ANOTHER else says, button=button(mine.on(day), day))
        flash(says)
        return back(day)

    @app.post("/photos/<day>/remove")
    def remove_photo(day):
        day = written_day(day)
        g.store.photos.remove(day)
        flash("Removed.")
        return back(day)

    @app.post("/photos/<day>/screen")
    def photo_to_screen(day):
        """Put a copy with the ones for the photo of the day."""
        day = written_day(day)
        found = g.store.photos.picture(day)
        try:
            if not found:
                raise ValueError(GONE)
            with lists.SHRINKING:
                g.store.lists.add_photo(found)
            flash("A copy is in your Photo of the day now. You can take it out on the Widgets page.")
        except ValueError as error:
            flash(str(error))
        return back(day)
