"""Shows a Carpe Inkem calendar on a monitor plugged into a Raspberry Pi, without a web browser.

Every minute it asks the site whether the picture changed, and puts it straight on the screen
through /dev/fb0, the part of Linux that text screens are drawn with. Needs Python and Pillow.
"""
import fcntl
import io
import os
import re
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from PIL import Image, ImageChops, ImageDraw, ImageFont

EVERY = 60  # seconds between checks
STALE = 10 * 60  # seconds without an answer before the screen says so
LONGEST = 3840  # pixels, the most the site draws each way
BIGGEST = 40 * 1024 * 1024  # bytes in a picture
FONT = Path(__file__).with_name("Inter-SemiBold.otf")
GET_SCREEN_INFO = 0x4600  # FBIOGET_VSCREENINFO in linux/fb.h
SET_MODE, GRAPHICS = 0x4B3A, 1  # KDSETMODE and KD_GRAPHICS in linux/kd.h

INCOMPLETE = "This address is incomplete. Copy all of it from the Screen page."
REFUSED = "This address no longer works. Get the new one from the Screen page, then run the install command again."
UNREACHABLE = "Can't reach the calendar yet. Check the Wi-Fi and internet. Trying again every minute."


class Refused(Exception):
    """The site doesn't know this key."""


class Screen(NamedTuple):
    width: int
    height: int
    bits: int  # per pixel
    stride: int  # bytes per row


def parse_address(text: str) -> tuple[str, str]:
    """The site and the key, from the address on the Screen page."""
    parts = urlsplit(text.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or not parts.path.endswith("/display") \
            or not re.fullmatch(r"[\x21-\x7e]+", parts.fragment):
        raise ValueError(INCOMPLETE)
    return f"{parts.scheme}://{parts.netloc}{parts.path}.png", parts.fragment


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Following one could hand the key to another site."""

    def redirect_request(self, *_):
        return None


class Calendar:
    """The picture on the site, and what is known about it."""

    def __init__(self, address: str):
        self.url, self.key = parse_address(address)
        self.opener = urllib.request.build_opener(NoRedirect)
        self.picture, self.good = None, 0.0
        self.brightness, self.night_ends = 100, 0.0
        self.tag = self.size = None

    def update(self, width: int, height: int) -> None:
        ratio = min(1, LONGEST / max(width, height))
        request = urllib.request.Request(f"{self.url}?w={width}&h={height}&ratio={ratio:.4f}", headers={
            "X-Screen-Key": self.key, "User-Agent": "carpeinkem-monitor"})
        if self.tag and self.size == (width, height):
            request.add_header("If-None-Match", self.tag)
        try:
            with self.opener.open(request, timeout=50) as answer:
                data = answer.read(BIGGEST + 1)
                if len(data) > BIGGEST:
                    raise OSError("The picture is too big.")
                self.picture = Image.open(io.BytesIO(data), formats=["PNG"]).convert("RGB")
                self.tag, self.size = answer.headers.get("ETag"), (width, height)
                headers = answer.headers
        except urllib.error.HTTPError as e:
            headers = e.headers
            e.close()
            if e.code == 403:
                self.night_ends = 0.0  # a message has to be seen
                self.picture = self.tag = None  # the owner made a new address, so stop showing the calendar
                raise Refused from None
            if e.code != 304:
                raise
        self.good = time.monotonic()
        # An older site only says whether to dim.
        self.brightness = int(headers.get("X-Brightness", 25 if headers.get("X-Dim") == "1" else 100))
        self.night_ends = self.good + float(headers.get("X-Night-Left", "inf"))  # morning comes even without the site


def message(text: str, width: int, height: int, over: Image.Image | None = None) -> Image.Image:
    """Words in the middle of an empty screen, or along the bottom of the calendar."""
    size = max(14, min(width, height) // (45 if over else 27))
    font = ImageFont.truetype(str(FONT), size)
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if font.getlength(longer) <= width * .8:
            lines[-1] = longer
        else:
            lines.append(word)
    image = over.copy() if over else Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    text, middle = "\n".join(lines), (width / 2, height - size * 2 if over else height / 2)
    anchor = "md" if over else "mm"
    if over:
        x0, y0, x1, y1 = draw.multiline_textbbox(middle, text, font, anchor, align="center")
        draw.rounded_rectangle((x0 - size, y0 - size * .6, x1 + size, y1 + size * .6), size * .4, fill="#111")
    draw.multiline_text(middle, text, "white" if over else "#111", font, anchor, spacing=size * .5, align="center")
    return image


def screen_info() -> Screen:
    with open("/dev/fb0", "rb") as f:
        info = struct.unpack("40I", fcntl.ioctl(f, GET_SCREEN_INFO, bytes(160)))
    stride = int(Path("/sys/class/graphics/fb0/stride").read_text())
    return Screen(info[0], info[1], info[6], stride)


def five(v: int) -> int:
    """A color's 0 to 255 as five bits."""
    return round(v * 31 / 255)


def six(v: int) -> int:
    """The same in six bits, but only as fine as the others, so that light grays don't turn pink."""
    return five(v) << 1 | five(v) >> 4


def to_pixels(image: Image.Image, screen: Screen) -> bytes:
    """The picture as the bytes the screen wants."""
    row = screen.width * screen.bits // 8
    if screen.bits not in (16, 32) or not 0 < row <= screen.stride:  # can also be a monitor that's still starting
        raise OSError(f"can't use {screen}")
    if image.size != (screen.width, screen.height):
        image = image.resize((screen.width, screen.height), Image.Resampling.LANCZOS)
    if screen.bits == 32:
        data = image.tobytes("raw", "BGRX")
    else:  # five bits of red, six of green, five of blue, the low byte first
        red, green, blue = image.split()
        high = ImageChops.add(red.point(lambda v: five(v) << 3), green.point(lambda v: six(v) >> 3))
        low = ImageChops.add(green.point(lambda v: (six(v) & 7) << 5), blue.point(five))
        data = Image.merge("LA", (low, high)).tobytes()
    if row == screen.stride:
        return data
    gap = bytes(screen.stride - row)
    return b"".join(data[i:i + row] + gap for i in range(0, len(data), row))


def show(image: Image.Image, screen: Screen) -> None:
    data = to_pixels(image, screen)
    with open("/dev/fb0", "r+b", buffering=0) as f:
        view = memoryview(data)
        while view:
            view = view[f.write(view):]


said = None


def log(text: str) -> None:
    """To the system's log, once for each change, to go easy on the memory card."""
    global said
    if text != said:
        print(text, flush=True)
        said = text


def turn(calendar: Calendar, screen: Screen) -> tuple[Image.Image, bool]:
    """Ask the site once. Gives what to show, and whether the site answered."""
    size = screen.width, screen.height
    worked, problem = True, ""
    try:
        calendar.update(*size)
        log("Showing the calendar.")
    except Refused:
        log(REFUSED)
        problem = REFUSED
    except Exception as e:  # whatever went wrong, the screen stays up and tries again
        log(f"Couldn't update: {e}")
        worked = False
        waited = time.monotonic() - calendar.good
        if not calendar.picture:
            problem = UNREACHABLE
        elif waited > STALE:
            then = time.localtime(time.time() - waited)
            problem = f"Can't update. Showing the calendar from {time.strftime('%A %H:%M', then)}."
    image = calendar.picture
    if problem:
        image = message(problem, *(image.size if image else size), over=image)
    if calendar.brightness < 100 and time.monotonic() < calendar.night_ends:
        image = image.point(lambda v: v * calendar.brightness // 100)
    return image, worked


def wait(failures: int) -> int:
    """Tries again sooner at first, because the Wi-Fi and clock need a moment after the power comes on."""
    return min(EVERY, 5 * failures) if failures else EVERY


def run(address: str) -> None:
    if os.isatty(0):
        fcntl.ioctl(0, SET_MODE, GRAPHICS)  # keeps the text screen and its cursor off the picture
    calendar, failures, started = None, 0, False
    while True:
        try:
            screen = screen_info()
            if not started:
                show(message("Getting your calendar…", screen.width, screen.height), screen)
                started = True
            try:
                calendar = calendar or Calendar(address)
                image, worked = turn(calendar, screen)
            except ValueError as e:
                log(str(e))
                image, worked = message(str(e), screen.width, screen.height), True
            show(image, screen)
            failures = 0 if worked else failures + 1
        except OSError as e:
            log(f"No screen to draw on. Is the monitor plugged in and on? ({e})")
            failures = 1
        time.sleep(wait(failures))


def check(address: str) -> str:
    """What's wrong with an address, or nothing."""
    try:
        Calendar(address).update(1920, 1080)
    except ValueError as e:
        return str(e)
    except Refused:
        return "The site doesn't know this address. Copy it again from the Screen page."
    except Exception as e:
        return f"Couldn't get the calendar from that address ({e})."
    return ""


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:  # the installer does this, with the address as input
        sys.exit(check(sys.stdin.read()) or 0)
    saved = Path(os.environ["CREDENTIALS_DIRECTORY"], "address")  # systemd puts it there
    run(saved.read_text())
