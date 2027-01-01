"""What's behind the calendar: a pattern, or one of someone's own photos, on the Calendar page and on their screens.

Words stay readable whatever it is. On screens everything that's drawn keeps a bit of plain paper around it, so this
works for any template (see `lay`). On the site, a pattern is only as strong as the theme allows, and words on a photo
get some of the paper's color behind them (see `for_page`). The tests check both for every theme.

A pick is saved as one word: a pattern's name, "photo:" and the photo's name, or nothing. Someone can keep a few
photos, so a pick still means the same one after they add another. The photos are encrypted files, for the same
reason as in photos.py.
"""
from __future__ import annotations

import base64
import io
import random
import secrets
import shutil
import time as clock
from contextlib import suppress
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Callable

from flask import Response, abort, flash, g, redirect, request, url_for
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
from werkzeug.exceptions import RequestEntityTooLarge

from . import decor, lists, looks, photos, vault
from .palettes import PALETTES, RGB, Theme, contrast, text_on, to_hex

TABLES = """
    CREATE TABLE IF NOT EXISTS backdrops (  -- photos to put behind the calendar. name is what its files are called
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
"""
PATTERNS = {
    "dots": "Dot grid", "squares": "Graph paper", "lines": "Ruled lines", "paper": "Paper texture", "gingham": "Gingham",
    "stars": "Stars", "hearts": "Hearts", "flowers": "Flowers", "leaves": "Leaves", "paws": "Paw prints",
}
MOTIFS = {"stars": "star", "hearts": "heart", "flowers": "flower", "leaves": "leaf", "paws": "paw"}
SPOTS = ((.25, .25, -14), (.75, .75, 12))  # where those are on their tile, and how they're turned
COLOR_ONLY = ("paper",)  # too faint for the grays of e-ink
STRENGTHS = {"soft": "Soft", "clear": "Clear"}
MARKS = {"soft": .09, "clear": .18}  # how much of the text's color is in a pattern, at most
FINE = {"soft": .17, "clear": .32}  # the same for the ones made of specks and thin lines, which look paler
THIN = ("dots", "squares", "lines", "paper")
FADES = {"soft": .35, "clear": .6}  # how much of a photo shows through
SETTINGS = {"theme": "backdrop", "live_theme": "live_backdrop", "site_theme": "site_backdrop"}  # by the kinds in server.COLORS_FOR
MOST = 6  # photos someone can keep
MOST_BYTES = 400_000
SMALL = 320
READABLE = 4.5  # the contrast that words need (WCAG AA)


# The patterns. Each is one tile that repeats, as a mask: white where there's a mark. Sizes are in units, like a canvas's.

@lru_cache(maxsize=64)
def tile(name: str, unit: float) -> Image.Image:
    size = {"dots": 20, "squares": 20, "lines": 26, "paper": 200, "gingham": 36}.get(name, 104)
    px, fine = max(4, round(size * unit)), 4
    if name == "paper":
        return _grain(px, unit)
    big = Image.new("L", (px * fine, px * fine))
    d, n = ImageDraw.Draw(big), px * fine / size
    middle = px * fine / 2
    if name == "dots":
        r = max(fine * .8, 1.15 * n)
        d.ellipse((middle - r, middle - r, middle + r, middle + r), fill=255)
    elif name in ("squares", "lines"):
        wide = max(fine, round(.8 * n / fine) * fine)  # whole pixels, so every line is as sharp as the next
        d.rectangle((0, 0, px * fine, wide - 1), fill=190)
        if name == "squares":
            d.rectangle((0, 0, wide - 1, px * fine), fill=190)
    elif name == "gingham":
        d.rectangle((0, 0, px * fine, middle - 1), fill=75)
        d.rectangle((0, 0, middle - 1, px * fine), fill=75)
        d.rectangle((0, 0, middle - 1, middle - 1), fill=150)
    else:
        side = round(26 * n / fine) * fine
        one = _shape(MOTIFS[name], side)
        for x, y, turn in SPOTS:
            big.paste(255, (round(px * fine * x - side / 2), round(px * fine * y - side / 2)), one.rotate(turn, Image.Resampling.BICUBIC))
    return big.resize((px, px), Image.Resampling.BOX)


def _shape(kind: str, px: int) -> Image.Image:
    pen = looks.Pen(px, looks.COLORS)
    decor.DRAW[kind](pen)
    return pen.image.resize((px, px), Image.Resampling.BOX).getchannel("A")


def _grain(px: int, unit: float) -> Image.Image:
    """Paper's specks and fibers. They're the same each time, so a screen doesn't redraw for them."""
    luck = random.Random(7)
    specks = Image.frombytes("L", (px, px), luck.randbytes(px * px)).point(lambda v: v // 4)
    d = ImageDraw.Draw(specks)
    for _ in range(90):
        x, y, across, down = luck.uniform(0, px), luck.uniform(0, px), luck.uniform(-9, 9) * unit, luck.uniform(-5, 5) * unit
        for ox in (-px, 0, px):  # one that goes over an edge comes back in on the other side
            for oy in (-px, 0, px):
                d.line((x + ox, y + oy, x + ox + across, y + oy + down), fill=150, width=max(1, round(unit * .7)))
    return specks


def _tiled(one: Image.Image, size: tuple[int, int]) -> Image.Image:
    whole = Image.new("L", size)
    for x in range(0, size[0], one.width):
        for y in range(0, size[1], one.height):
            whole.paste(one, (x, y))
    return whole


def offered(palette: str) -> dict[str, str]:
    """The patterns this kind of screen can show."""
    return {k: v for k, v in PATTERNS.items() if k not in COLOR_ONLY or not PALETTES[palette].exact}


# On screens

@dataclass(frozen=True)
class Backdrop:
    """What `lay` needs. It's compared and written out without the picture, whose name says which it is."""
    pick: str
    strength: str
    load: Callable[[], bytes | None] = field(default=lambda: None, repr=False, compare=False)


def lay(c, back: Backdrop) -> None:
    """Put it behind everything that's on this canvas. Only bare paper changes, and not right beside something."""
    image, theme, exact = c.image, c.theme, c.palette.exact
    bare = _same(image, c.paper)
    if theme.light and not exact:
        bare = ImageChops.lighter(bare, _same(image, theme.light))
    for box in c.solid:  # a photo's own white isn't paper
        bare.paste(0, box)
    clear = bare.copy()  # a grid's own lines don't need room, and would glow with it
    for box in c.lines:
        clear.paste(255, box)
    room = _room(clear, c.u(5 if exact else 3))
    bare = ImageChops.darker(bare, room.point(lambda v: 255 if v > 250 else 0) if exact else room)
    if back.pick.startswith("photo:"):
        data = None if exact else back.load()
        if data:
            with Image.open(io.BytesIO(data)) as photo:
                layer = ImageOps.fit(photo.convert("RGB"), image.size, Image.Resampling.BICUBIC)
            fade = FADES[back.strength]
            image.paste(layer, mask=bare.point(lambda v: round(v * fade)))
        return
    if back.pick not in offered(c.palette_name):
        return
    one = tile(back.pick, c.scale)
    if back.pick in MOTIFS:
        bare = ImageChops.darker(bare, _whole(room, one.width))
    marks = ImageChops.multiply(_tiled(one, image.size), bare)
    if not exact:
        part = amount(back.pick, back.strength)
        image.paste(c.ink, mask=marks.point(lambda v: round(v * part)))
        return
    grays = [p for p in c.palette.colors if len(set(p)) == 1 and p not in (c.paper, c.ink)]
    if grays:  # the one or two nearest the paper, which are still easy to see on e-ink
        near = sorted(grays, key=lambda p: abs(p[0] - c.paper[0]))
        few = len(grays) < 4
        image.paste(near[0 if few or back.strength == "soft" else 2], mask=marks.point(lambda v: 255 if v >= 64 else 0))
    else:  # fine dots, which look like a gray in between
        every = 3 if back.strength == "soft" else 2
        spots = Image.new("L", (every, every))
        spots.putpixel((0, 0), 255)
        dotted = marks.point(lambda v: 255 if v >= 64 else 0)
        image.paste(c.ink, mask=dotted if back.pick == "dots" else ImageChops.darker(dotted, _tiled(spots, image.size)))


def _same(image: Image.Image, color: RGB) -> Image.Image:
    """White where the image is exactly this color."""
    off = ImageChops.difference(image, Image.new("RGB", image.size, color)).split()
    return ImageChops.lighter(ImageChops.lighter(off[0], off[1]), off[2]).point(lambda v: 0 if v else 255)


def _whole(room: Image.Image, px: int) -> Image.Image:
    """White where there's space for a whole drawing, so none is left with only an ear or a stem. `px` is how wide a tile is."""
    found, half = Image.new("L", room.size), round(px * .13)
    for left in range(0, room.width, px):
        for top in range(0, room.height, px):
            for x, y, _ in SPOTS:
                box = (round(left + px * x) - half, round(top + px * y) - half, round(left + px * x) + half, round(top + px * y) + half)
                inside = (max(0, box[0]), max(0, box[1]), min(room.width, box[2]), min(room.height, box[3]))
                if inside[0] < inside[2] and inside[1] < inside[3] and room.crop(inside).getextrema()[0] > 200:
                    found.paste(255, box)
    return found


def _room(bare: Image.Image, px: int) -> Image.Image:
    """Fades out within `px` of anything that isn't bare. Worked out at a smaller size, which is much quicker."""
    k = max(1, px // 3)
    small = bare.resize((-(-bare.width // k), -(-bare.height // k)), Image.Resampling.BOX).point(lambda v: 255 if v == 255 else 0)
    reach = max(1, round(px / k))
    small = small.filter(ImageFilter.MinFilter(2 * reach + 3)).filter(ImageFilter.GaussianBlur(reach / 2))
    return small.resize(bare.size, Image.Resampling.BILINEAR)


# On the Calendar page

def _blend(under: RGB, over: RGB, amount: float) -> RGB:
    return tuple(round(u + (o - u) * amount) for u, o in zip(under, over))


def words(theme: Theme) -> RGB:
    """The palest text on a page with something behind it, a bit darker than elsewhere. It's css_colors' "pressed"."""
    return theme.mix(.85)


def _most(theme: Theme, color: RGB, limit: float) -> float:
    """How much of a color can be in the paper, up to `limit`, before words on it get hard to read."""
    amount = limit
    while amount > 0 and contrast(words(theme), _blend(theme.paper, color, amount)) < READABLE:
        amount -= .005
    return max(0, amount)


def amount(name: str, strength: str) -> float:
    return (FINE if name in THIN else MARKS)[strength]


def mark(theme: Theme, name: str, strength: str) -> RGB:
    """The color of a pattern on the site."""
    return theme.mix(_most(theme, theme.ink, amount(name, strength)))


def veil(theme: Theme, strength: str) -> float:
    """How much paper goes over a photo behind words, so they can be read even on its darkest or brightest spot."""
    fade = FADES[strength]
    worst = text_on(theme.paper)  # black behind dark words, white behind light ones
    return max(.8, 1 - _most(theme, worst, fade) / fade)


def css(theme: Theme, name: str, strength: str) -> dict[str, str]:
    return {"mark": to_hex(mark(theme, name, strength)), "veil": f"{-(-veil(theme, strength) * 1000 // 1) / 10}%", "quiet": to_hex(words(theme))}


@lru_cache(maxsize=32)
def address(name: str) -> str:
    """A tile as an address for an image, at twice its size."""
    one, buffer = tile(name, 2), io.BytesIO()
    image = Image.new("LA", one.size)
    image.putalpha(one)
    image.save(buffer, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def across(name: str) -> float:
    """How wide a tile is on a page."""
    return tile(name, 2).width / 2


# Someone's own photos

class Backdrops:
    def __init__(self, db, folder: Path, key: str):
        self.db, self.folder, self.key = db, folder, key

    def _file(self, name: str, small: bool = False) -> Path:
        return self.folder / f"{name}{'-small' if small else ''}{vault.PHOTO}"

    def names(self) -> list[str]:
        with self.db() as db:
            return [r[0] for r in db.execute("SELECT name FROM backdrops ORDER BY id")]

    def picture(self, name: str, small: bool = False) -> bytes | None:
        """The JPEG itself."""
        with suppress(FileNotFoundError):  # removed a moment ago
            return vault.read_photo(self._file(name, small), self.key) if name in self.names() else None

    def add(self, data: bytes) -> str:
        """Save one, and give back its name."""
        self.folder.mkdir(mode=0o700, exist_ok=True)
        if shutil.disk_usage(self.folder).free < photos.ROOM:
            raise ValueError("This site is running out of room for photos, so it wasn't saved. Tell the person who runs it.")
        jpeg, buffer = lists.shrink(data, MOST_BYTES), io.BytesIO()
        with Image.open(io.BytesIO(jpeg)) as image:
            image.thumbnail((SMALL, SMALL))
            image.save(buffer, "JPEG", quality=76, optimize=True)
        name = secrets.token_hex(16)
        try:
            vault.write_photo(self._file(name), self.key, jpeg)
            vault.write_photo(self._file(name, small=True), self.key, buffer.getvalue())
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT count(*) FROM backdrops").fetchone()[0] >= MOST:
                    raise ValueError(f"You can keep {MOST} background photos. Remove one first.")
                db.execute("INSERT INTO backdrops (name) VALUES (?)", (name,))
        except BaseException:
            self._drop(name)
            raise
        self._tidy()
        return name

    def remove(self, name: str) -> None:
        with self.db() as db:
            gone = db.execute("DELETE FROM backdrops WHERE name = ?", (name,)).rowcount
        if gone:
            self._drop(name)

    def _drop(self, name: str) -> None:
        for small in (False, True):
            self._file(name, small).unlink(missing_ok=True)

    def _tidy(self) -> None:
        """Delete files nothing points to, from when the server stopped halfway."""
        names = set(self.names())
        for path in self.folder.iterdir():
            with suppress(FileNotFoundError):
                if path.name.split(".")[0].removesuffix("-small") not in names and path.stat().st_mtime < clock.time() - 3600:
                    path.unlink()


def settle(pick: str, palette: str, names: list[str]) -> str:
    """What a saved pick comes down to here. Empty if its photo is gone, or this screen can't show it."""
    if pick.startswith("photo:"):
        return pick if pick[6:] in names and not PALETTES[palette].exact else ""
    return pick if pick in offered(palette) else ""


def for_screen(store, s: dict, kind: str, palette: str) -> Backdrop | None:
    key = SETTINGS[kind]
    pick = settle(s[key], palette, store.backdrops.names())
    return Backdrop(pick, s[key + "_strength"], lambda: store.backdrops.picture(pick[6:])) if pick else None


def for_page(store, s: dict, theme: Theme, dark: Theme | None) -> dict | None:
    """What the Calendar page needs to put it behind itself."""
    pick, strength = settle(s["site_backdrop"], "full", store.backdrops.names()), s["site_backdrop_strength"]
    if not pick:
        return None
    photo = pick.removeprefix("photo:") if pick.startswith("photo:") else ""
    return {"photo": photo, "tile": "" if photo else address(pick), "across": 0 if photo else across(pick), "fade": FADES[strength],
            "css": css(theme, pick, strength), "css_dark": dark and css(dark, pick, strength)}


def choices(store, s: dict, kind: str, palette: str, theme: Theme, dark: Theme | None) -> dict:
    """What the picker in web/_backdrops.html needs."""
    names, key = store.backdrops.names(), SETTINGS[kind]
    shade = lambda t, k: to_hex(mark(t, k, s[key + "_strength"]))
    return {
        "key": key, "chosen": settle(s[key], palette, names), "strength": s[key + "_strength"], "strengths": STRENGTHS, "fade": FADES[s[key + "_strength"]],
        "patterns": {k: (label, address(k), across(k) * (.6 if k in MOTIFS else 1), shade(theme, k), dark and shade(dark, k)) for k, label in offered(palette).items()}, "photos": None if PALETTES[palette].exact else names,
        "most": MOST, "paper": to_hex(theme.paper), "paper_dark": to_hex((dark or theme).paper), "wall": kind != "site_theme",
    }


def read(form, store) -> dict[str, str]:
    """The settings in a form that's about these."""
    values, names = {}, None
    for key in SETTINGS.values():
        pick = form.get(key)
        if pick is not None:
            names = store.backdrops.names() if names is None else names
            if pick == "" or pick in PATTERNS or pick.startswith("photo:") and pick[6:] in names:
                values[key] = pick
        if form.get(key + "_strength") in STRENGTHS:
            values[key + "_strength"] = form[key + "_strength"]
    return values


def register(app) -> None:
    def back():
        page = "screen_page" if request.form.get("for") == "live_backdrop" else "look_page"
        return redirect(url_for(page, _anchor="background"))

    @app.get("/backgrounds/<name>.jpg")
    def backdrop_photo(name):
        found = g.store.backdrops.picture(name, request.args.get("size") == "small") or abort(404)
        return Response(found, mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/backgrounds")
    def add_backdrop():
        """Save a photo and use it, on the site or on displays, wherever it was added."""
        request.max_content_length = lists.PHOTO_BYTES
        try:
            file = request.files.get("photo")
            if not file or not file.filename:
                raise ValueError("Pick a photo first.")
            with lists.SHRINKING:
                name = g.store.backdrops.add(file.read())
            key = request.form.get("for")
            g.store.save_settings(**{key if key == "live_backdrop" else "site_backdrop": f"photo:{name}"})
        except RequestEntityTooLarge:
            flash("That photo is too big. Try a smaller copy.")
            return redirect(url_for("look_page", _anchor="background"))  # the form can't be read, so neither can where it came from
        except ValueError as error:
            flash(str(error))
        return back()

    @app.post("/backgrounds/<name>/remove")
    def remove_backdrop(name):
        g.store.backdrops.remove(name)
        s = g.store.settings()
        g.store.save_settings(**{key: "" for key in SETTINGS.values() if s[key] == f"photo:{name}"})
        flash("Removed.")
        return back()
