"""The Raspberry Pi monitor's program, against a real copy of the site and a pretend screen."""
import importlib.util
import struct
import threading
import time
from pathlib import Path

import pytest
from PIL import Image
from werkzeug.serving import make_server

from carpeinkem.server import create_app

ROOT = Path(__file__).parents[1] / "monitor"
spec = importlib.util.spec_from_file_location("monitor_display", ROOT / "display.py")
display = importlib.util.module_from_spec(spec)
spec.loader.exec_module(display)
SMALL = display.Screen(640, 360, 16, 1280)


@pytest.fixture(autouse=True)
def font(monkeypatch):
    """The installer puts it beside the program."""
    monkeypatch.setattr(display, "FONT", ROOT.parent / "carpeinkem" / "fonts" / "Inter-SemiBold.otf")


@pytest.fixture
def site(tmp_path):
    app = create_app(tmp_path, "a long password")
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    app.address = f"http://127.0.0.1:{server.port}/display#{app.accounts.all()[0]['screen_key']}"
    yield app
    server.shutdown()
    server.server_close()


def test_address():
    assert display.parse_address(" https://example.com/display#abc\n") == ("https://example.com/display.png", "abc")
    for bad in ("", "example.com/display#abc", "https://example.com/display", "https://example.com/screen.png?key=abc",
                "https://example.com/display#", "file:///display#abc", "https://[/display#abc"):
        with pytest.raises(ValueError):
            display.parse_address(bad)
        assert display.check(bad)


@pytest.mark.parametrize("bits", (16, 32))
def test_pixels(bits):
    image = Image.new("RGB", (5, 2), (255, 0, 0))
    image.putpixel((1, 0), (0, 255, 0))
    image.putpixel((2, 0), (0, 0, 255))
    image.putpixel((3, 1), (200, 100, 50))
    stride = 5 * bits // 8 + 6  # some screens pad each row
    data = display.to_pixels(image, display.Screen(5, 2, bits, stride))
    assert len(data) == stride * 2
    row = struct.unpack_from("<5H" if bits == 16 else "<5I", data)
    assert row[:3] == ((0xF800, 0x07E0, 0x001F) if bits == 16 else (0xFF0000, 0x00FF00, 0x0000FF))
    last = struct.unpack_from("<5H" if bits == 16 else "<5I", data, stride)[3]
    assert last == ((24 << 11 | 24 << 5 | 6) if bits == 16 else 0xC86432)


def test_grays_stay_gray_in_16_bits():
    for v in range(256):
        low, high = display.to_pixels(Image.new("RGB", (1, 1), (v, v, v)), display.Screen(1, 1, 16, 2))
        pixel = high << 8 | low
        red, green, blue = pixel >> 11, pixel >> 5 & 63, pixel & 31
        assert red == blue and abs(red / 31 - green / 63) < .01 and abs(red / 31 - v / 255) < .02


def test_a_monitor_that_is_still_starting_is_tried_again():
    for screen in (display.Screen(1024, 768, 16, 80), display.Screen(0, 0, 16, 0), display.Screen(80, 25, 4, 40)):
        with pytest.raises(OSError):
            display.to_pixels(Image.new("RGB", (4, 4)), screen)


def test_shows_the_calendar_and_fetches_it_only_when_it_changes(site):
    assert display.check(site.address) == ""
    calendar = display.Calendar(site.address)
    first, worked = display.turn(calendar, SMALL)
    assert worked and first.size == (640, 360) and calendar.brightness == 100
    tag, picture = calendar.tag, calendar.picture
    display.turn(calendar, SMALL)
    assert calendar.picture is picture and calendar.tag == tag  # a 304, so nothing was downloaded
    display.turn(calendar, SMALL._replace(width=800, height=480))
    assert calendar.picture.size == (800, 480)


def test_a_new_key_takes_the_calendar_down(site):
    calendar = display.Calendar(site.address)
    display.turn(calendar, SMALL)
    site.accounts.shared_key_off(site.accounts.all()[0]["id"])
    image, _ = display.turn(calendar, SMALL)
    assert calendar.picture is None and image.getpixel((0, 0)) == (255, 255, 255)
    assert "doesn't know" in display.check(site.address)


def test_keeps_the_calendar_up_when_the_site_is_away(site, monkeypatch):
    calendar = display.Calendar(site.address)
    before, _ = display.turn(calendar, SMALL)
    calendar.url = "http://127.0.0.1:9/display.png"
    same, worked = display.turn(calendar, SMALL)
    assert not worked and same.tobytes() == before.tobytes()
    calendar.good -= display.STALE + 1
    note, _ = display.turn(calendar, SMALL)
    assert note.crop((0, 0, 640, 180)).tobytes() == before.crop((0, 0, 640, 180)).tobytes()
    assert note.tobytes() != before.tobytes()


def test_says_when_it_never_got_a_calendar():
    calendar = display.Calendar("http://127.0.0.1:9/display#abc")
    image, worked = display.turn(calendar, SMALL)
    assert not worked and image.size == (640, 360)
    assert [display.wait(n) for n in (1, 2, 50, 0)] == [5, 10, 60, 60]


def test_night_mode(site, monkeypatch):
    calendar = display.Calendar(site.address)
    bright, _ = display.turn(calendar, SMALL)
    real, extra = calendar.opener.open, {}

    def answer(*args, **kwargs):
        a = real(*args, **kwargs)
        for name in ("X-Brightness", "X-Night-Left", "X-Dim"):
            del a.headers[name]
        for name, value in extra.items():
            a.headers[name] = value
        return a

    monkeypatch.setattr(calendar.opener, "open", answer)
    for headers, percent in (({"X-Brightness": "10", "X-Night-Left": "60"}, 10), ({"X-Brightness": "0", "X-Night-Left": "60"}, 0),
                             ({"X-Dim": "1"}, 25), ({"X-Dim": "0"}, 100)):  # an older site
        calendar.tag, extra = None, headers
        dark, _ = display.turn(calendar, SMALL)
        assert dark.getpixel((0, 0))[0] == bright.getpixel((0, 0))[0] * percent // 100
    # The site goes away during the night, and the morning still comes.
    calendar.url = "http://127.0.0.1:9/display.png"
    calendar.brightness, calendar.night_ends = 0, time.monotonic() + 60
    assert display.turn(calendar, SMALL)[0].getextrema() == ((0, 0),) * 3
    calendar.night_ends = time.monotonic() - 1
    assert display.turn(calendar, SMALL)[0].tobytes() == bright.tobytes()


def test_a_refused_address_shows_at_night(site):
    calendar = display.Calendar(site.address + "x")
    calendar.brightness, calendar.night_ends = 0, time.monotonic() + 60
    assert display.turn(calendar, SMALL)[0].getpixel((0, 0)) == (255, 255, 255)


def test_never_follows_a_redirect_with_the_key():
    from flask import Flask, redirect, request
    app, seen = Flask("other"), []

    @app.get("/display.png")
    def moved():
        return redirect("/elsewhere")

    @app.get("/elsewhere")
    def elsewhere():
        seen.append(request.headers.get("X-Screen-Key"))
        return ""

    server = make_server("127.0.0.1", 0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert "302" in display.check(f"http://127.0.0.1:{server.port}/display#abc")
    server.shutdown()
    server.server_close()
    assert not seen
