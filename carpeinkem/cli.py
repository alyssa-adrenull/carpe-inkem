from __future__ import annotations

import argparse
import io
import os
import sys
import tomllib
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import backdrops, lettering, looks, naming, puns, sources, templates, widgets
from .canvas import Canvas
from .languages import USUAL, speaking
from .palettes import PALETTES, SHADES, for_calendars, pick_theme
from .style import Style

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def make_image(config: dict, base: Path, today: date | None = None, events=None):
    return draw(config, base, today, events)[0]


def draw(config: dict, base: Path, today: date | None = None, events=None):
    """The picture, and the layout of its widgets."""
    with speaking(config.get("language", USUAL)):
        return _draw(config, base, today, events)


def _draw(config: dict, base: Path, today: date | None, events):
    screen, cal = config.get("screen", {}), config.get("calendar", {})
    tz = ZoneInfo(cal.get("timezone", "UTC"))
    today = today or datetime.now(tz).date()
    # Enough for a month grid that starts in the previous month, or a two-week list.
    start, end = today - timedelta(days=45), today + timedelta(days=60)
    if events is None:
        events = sources.load_events(
            config.get("source") or [{"type": "sample"}], today, start, end, tz, base
        )
    view = templates.View(
        today, events,
        WEEKDAYS.index(str(cal.get("week_starts", "sunday")).lower()),
        int(cal.get("clock", 12)), config.get("options", {}),
        **(config.get("extras") or {}),
    )
    palette = screen.get("palette", "gray16")
    theme = pick_theme(palette, screen.get("theme", "classic"), screen.get("own_colors"), screen.get("shade", ""))
    if screen.get("calendars"):
        theme = replace(theme, calendars=for_calendars(palette, theme, screen["calendars"]))
    canvas = Canvas(
        int(screen.get("width", 1872)), int(screen.get("height", 1404)),
        palette, screen.get("scale"), theme, screen.get("font", lettering.USUAL), Style(**screen.get("style", {})),
    )
    extra = base / config["template_dir"] if config.get("template_dir") else None
    template = templates.load(config.get("template", "desk"), extra)
    dress, titled = config.get("dress"), config.get("titled")
    if dress or titled:  # a garland along the top, then the calendar's name, and everything else a bit lower
        whole, hung = canvas, canvas.u(looks.HIGH) if dress else 0
        top = hung + (canvas.u(naming.HIGH) if titled else 0)
        canvas = whole.part(whole.w, whole.h - top)
    layout = widgets.arrange(canvas, view, config.get("widgets"))
    x, y, w, h = layout.calendar
    # The template gets a smaller screen when there are widgets beside or below it.
    inner = canvas if (w, h) == (canvas.w, canvas.h) else canvas.part(w, h)
    template.render(inner, view)
    if inner is not canvas:
        canvas.place(inner, x, y)
        layout.draw(canvas)
    if dress or titled:
        if dress:
            looks.draw(whole, dress)
        if titled:
            naming.draw(whole, titled, hung)
        whole.place(canvas, 0, top)
        layout.taps = [(kind, row, x, y + top, *rest) for kind, row, x, y, *rest in layout.taps]
        canvas = whole
    if config.get("backdrop"):
        backdrops.lay(canvas, config["backdrop"])
    return canvas.finish(), layout


def save_if_changed(image, path: Path) -> bool:
    """Only touch the file when the picture differs, so the screen can stay asleep."""
    buffer = io.BytesIO()
    image.save(buffer, "PNG", optimize=True)
    if path.exists() and path.read_bytes() == buffer.getvalue():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_bytes(buffer.getvalue())
    os.replace(temp, path)
    return True


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="carpeinkem", description="Turn calendar events into an e-ink picture.")
    p.add_argument("-c", "--config", type=Path, default=Path("config.toml"))
    p.add_argument("-o", "--output", type=Path, help="where to write the picture")
    p.add_argument("-t", "--template")
    p.add_argument("--size", help="for example 800x480")
    p.add_argument("--palette", choices=PALETTES)
    p.add_argument("--theme", help="a color theme, such as ocean")
    p.add_argument("--shade", choices=SHADES, help="the light or dark version of the theme")
    p.add_argument("--font", choices=lettering.FONTS)
    p.add_argument("--date", type=date.fromisoformat, help="pretend today is this date (YYYY-MM-DD)")
    p.add_argument("--sample", action="store_true", help="use made-up events")
    p.add_argument("--list", action="store_true", help="list the templates and stop")
    a = p.parse_args(argv)
    try:
        config = tomllib.loads(a.config.read_text()) if a.config.exists() else {}
        base = a.config.resolve().parent
        if a.list:
            extra = base / config["template_dir"] if config.get("template_dir") else None
            for name in templates.available(extra):
                doc = (templates.load(name, extra).__doc__ or "").strip()
                print(f"{name:10} {doc.splitlines()[0] if doc else ''}")
            return 0
        screen = config.setdefault("screen", {})
        if a.template:
            config["template"] = a.template
        if a.size:
            screen["width"], screen["height"] = map(int, a.size.lower().split("x"))
        if a.palette:
            screen["palette"] = a.palette
        if a.theme:
            screen["theme"] = a.theme
        if a.shade:
            screen["shade"] = a.shade
        if a.font:
            screen["font"] = a.font
        if a.sample:
            config["source"] = [{"type": "sample"}]
            day = a.date or date.today()
            config["extras"] = sources.sample_extras(day) | {"pun": puns.for_day(day)}
            config["dress"] = looks.for_day(day, "US", [])
        output = a.output or base / config.get("output", "calendar.png")
        changed = save_if_changed(make_image(config, base, a.date), output)
    except Exception as error:
        # The last good picture stays in place.
        print(f"carpeinkem: {error}", file=sys.stderr)
        return 1
    print(f"{'Updated' if changed else 'No change'}: {output}")
    return 0
