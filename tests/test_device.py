"""The e-ink screen's program, run on this computer with a pretend panel."""
import ctypes as c
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from carpeinkem.server import create_app

ROOT = Path(__file__).parents[1]
MAIN = ROOT / "device" / "main"
W, H = 1872, 1404
OK, BROKEN, WRONG_SIZE = range(3)
NOTHING, CALENDAR, SETUP, NO_WIFI, NO_SITE, KEY_REFUSED, BAD_SIZE, LOW_BATTERY = range(8)
GOT, SAME, FAILED_WIFI, FAILED_SITE, FAILED_KEY, FAILED_SIZE = range(6)


class Settings(c.Structure):
    _fields_ = [("ssid", c.c_char * 33), ("password", c.c_char * 65), ("url", c.c_char * 200),
                ("key", c.c_char * 100), ("minutes", c.c_uint16), ("flip", c.c_bool)]


class Memory(c.Structure):
    _fields_ = [("etag", c.c_char * 80), ("shown", c.c_uint8), ("failures", c.c_uint8),
                ("stale_minutes", c.c_uint32), ("wifi_channel", c.c_uint8)]


class Plan(c.Structure):
    _fields_ = [("message", c.c_int), ("sleep_minutes", c.c_uint32)]


@pytest.fixture(scope="module")
def device(tmp_path_factory):
    if not shutil.which("cc"):
        pytest.skip("needs a C compiler")
    library = tmp_path_factory.mktemp("device") / "device.so"
    subprocess.run(["cc", "-std=gnu17", "-Wall", "-Wextra", "-Werror", "-O1", "-g", "-fsanitize=undefined",
                    "-fno-sanitize-recover", "-shared", "-fPIC", "-o", library, *(MAIN / n for n in ("logic.c", "picture.c", "panel.c")),
                    ROOT / "tests" / "fake_panel.c", "-lz"], check=True)
    lib = c.CDLL(str(library))
    lib.plan_next.restype = Plan
    lib.plan_next.argtypes = [c.POINTER(Memory), c.c_int, c.c_uint16]
    lib.battery_low.restype = lib.parse_address.restype = lib.form_field.restype = lib.json_string.restype = c.c_bool
    lib.battery_low.argtypes = [c.c_int, c.c_bool]
    lib.form_field.argtypes = lib.json_string.argtypes = None
    lib.panel_show.restype = c.c_bool
    lib.panel_show.argtypes = [c.c_char_p, c.c_bool]
    return lib


def png(image, **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "PNG", **options)
    return buffer.getvalue()


def decode(device, data: bytes, size=None):
    w, h = size or (W, H)
    work, out = c.create_string_buffer((W + 1) * (H + 1) + H), c.create_string_buffer(w * h // 2)
    file = c.create_string_buffer(data, len(data))
    if size:
        return device.picture_decode(file, c.c_size_t(len(data)), work, c.c_size_t(len(work)), out, w, h), out.raw
    return device.picture_for_panel(file, c.c_size_t(len(data)), work, c.c_size_t(len(work)), out), out.raw


def glass(device) -> Image.Image:
    shades = (c.c_uint8 * (W * H)).in_dll(device, "glass")
    return Image.frombytes("L", (W, H), bytes(shades)).point(lambda v: v * 17)


def draw(device, data, flip=False, vcom_way=1):
    result, picture = decode(device, data)
    assert result == OK
    device.fake_start(vcom_way, 0)
    assert device.panel_show(picture, flip)
    assert (c.c_char * 200).in_dll(device, "trouble").value == b""
    assert [c.c_int.in_dll(device, n).value for n in ("clears", "draws", "asleep")] == [1, 1, 1]
    return glass(device)


def same(a, b) -> bool:
    return a.convert("L").tobytes() == b.convert("L").tobytes()


def test_the_sites_picture_reaches_the_glass(device, tmp_path):
    app = create_app(tmp_path, "correct horse")
    site = app.test_client()
    site.post("/login", data={"name": "owner", "password": "correct horse"})
    page = site.post("/screens/add", data={"kind": "eink"}).get_data(as_text=True)
    address = page.split('id="address" readonly value="')[1].split('"')[0]
    settings = Settings()
    assert device.parse_address(address.encode(), c.byref(settings))
    assert "?" not in settings.url.decode()

    # Ask the way net.c does, with the key in a header, from something that isn't signed in.
    ask = {"X-Screen-Key": settings.key.decode()}
    first = app.test_client().get(settings.url.decode(), headers=ask)
    assert first.status_code == 200
    expected = Image.open(io.BytesIO(first.data))
    assert expected.size == (W, H)
    assert same(draw(device, first.data), expected)
    assert same(draw(device, first.data, flip=True, vcom_way=2), expected.rotate(180))

    assert len(first.headers["ETag"]) < 80
    again = app.test_client().get(settings.url.decode(), headers=ask | {"If-None-Match": first.headers["ETag"]})
    assert again.status_code == 304
    assert app.test_client().get(settings.url.decode(), headers={"X-Screen-Key": "wrong"}).status_code == 403


def test_a_tall_picture_is_turned(device):
    tall = Image.effect_noise((H, W), 90).point(lambda v: v // 17 * 17)
    assert same(draw(device, png(tall)), tall.rotate(90, expand=True))


@pytest.mark.parametrize("mode, options", [("1", {}), ("L", {}), ("P", {"bits": 4}), ("P", {"bits": 2}), ("P", {})])
def test_kinds_of_png(device, mode, options):
    shades = 4 if options.get("bits") == 2 else 16
    gray = Image.effect_noise((96, 40), 90).point(lambda v: v * shades // 256 * (255 // (shades - 1)))
    image = gray.quantize(shades) if mode == "P" else gray.convert(mode)
    result, out = decode(device, png(image, **options), (96, 40))
    expected = image.convert("L").tobytes()
    assert result == OK
    assert [v for b in out for v in (b >> 4, b & 15)] == [(v + 8) // 17 for v in expected]


def test_bad_files_are_refused(device):
    good = png(Image.new("L", (W, H), 255))
    assert decode(device, png(Image.new("L", (800, 480))))[0] == WRONG_SIZE
    assert decode(device, png(Image.new("L", (1600, 1200))))[0] == WRONG_SIZE
    assert decode(device, png(Image.new("RGB", (64, 64))))[0] != OK
    assert decode(device, b"<html>Sign in to the hotel Wi-Fi</html>" * 9)[0] == BROKEN
    for cut in (0, 5, 40, len(good) // 2, len(good) - 5):
        assert decode(device, good[:cut])[0] == BROKEN
    for at in range(33, len(good), 97):  # must not crash or hang, whatever comes out
        decode(device, good[:at] + bytes([good[at] ^ 0xFF]) + good[at + 1:])


def test_a_panel_that_doesnt_answer(device):
    device.fake_start(1, 1)
    assert not device.panel_show(bytes(W * H // 2), False)


def test_nothing_changed_means_nothing_drawn(device):
    m = Memory(shown=CALENDAR, failures=3, stale_minutes=500)
    plan = device.plan_next(m, SAME, 30)
    assert (plan.message, plan.sleep_minutes, m.failures, m.stale_minutes) == (NOTHING, 30, 0, 0)


def test_an_outage_leaves_the_calendar_up_for_a_day(device):
    m, slept, waits = Memory(shown=CALENDAR), 0, []
    while (plan := device.plan_next(m, FAILED_WIFI, 30)).message == NOTHING:
        waits.append(plan.sleep_minutes)
        slept += plan.sleep_minutes
    assert plan.message == NO_WIFI and 24 * 60 <= slept <= 26 * 60
    assert waits[:4] == [30, 60, 120, 120]
    m.shown = NO_WIFI
    assert device.plan_next(m, FAILED_WIFI, 30).message == NOTHING  # already says so
    assert device.plan_next(m, FAILED_WIFI, 180).sleep_minutes == 180


def test_messages_that_dont_wait(device):
    assert device.plan_next(Memory(shown=NOTHING), FAILED_WIFI, 30).message == NO_WIFI  # just set up
    assert device.plan_next(Memory(shown=NOTHING), FAILED_SITE, 30).message == NO_SITE
    assert device.plan_next(Memory(shown=CALENDAR), FAILED_KEY, 30).message == KEY_REFUSED
    assert device.plan_next(Memory(shown=CALENDAR), FAILED_SIZE, 30).message == BAD_SIZE


def test_battery(device):
    assert not device.battery_low(0, False)  # none in there
    assert device.battery_low(3400, False)
    assert not device.battery_low(3500, False)
    assert device.battery_low(3500, True)  # charge it a bit first
    assert not device.battery_low(3700, True)


@pytest.mark.parametrize("address, url, key", [
    ("https://calendar.example.com/screen.png?key=Ab-_9", "https://calendar.example.com/screen.png", "Ab-_9"),
    ("  http://192.168.1.5:8080/screen.png?key=abc \r\n", "http://192.168.1.5:8080/screen.png", "abc"),
    ("https://example.com/cal/screen.png?key=abc", "https://example.com/cal/screen.png", "abc"),
])
def test_addresses(device, address, url, key):
    s = Settings()
    assert device.parse_address(address.encode(), c.byref(s))
    assert (s.url.decode(), s.key.decode()) == (url, key)


@pytest.mark.parametrize("address", [
    "", "https://", "calendar.example.com/screen.png?key=abc", "https:///screen.png?key=abc", "https://example.com/display#abc",
    "https://example.com/screen.png?key=", "https://example.com/screen.png?key=a b", "https://exa mple.com/screen.png?key=abc",
    "https://example.com/screen.png?key=a\r\nX: y", "https://example.com/screen.png?key=" + "a" * 100,
    "https://" + "a" * 200 + "/screen.png?key=abc",
])
def test_addresses_it_wont_take(device, address):
    assert not device.parse_address(address.encode(), c.byref(Settings()))


def test_form(device):
    body = b"xssid=no&ssid=Caf%C3%A9+%26+Co&password=&bad=%zz&nul=a%00b&long=" + b"a" * 32
    out = c.create_string_buffer(32)

    def field(name):
        return out.value.decode() if device.form_field(body, name, out, c.c_size_t(32)) else None
    assert field(b"ssid") == "Café & Co" and field(b"password") == ""
    assert [field(n) for n in (b"missing", b"bad", b"nul", b"long")] == [None] * 4


def test_json(device):
    out = c.create_string_buffer(200)
    name = 'a"b\\c</script>\n é'
    assert device.json_string(name.encode(), out, c.c_size_t(200))
    assert json.loads(out.value) == name and b"<" not in out.value
    assert not device.json_string(name.encode(), out, c.c_size_t(20))


def test_messages_fit_the_panel(device):
    for path in (MAIN / "img").glob("*.png"):
        size = (960, 140) if path.stem == "digits" else (W, H)
        assert decode(device, path.read_bytes(), size)[0] == OK, path.name
