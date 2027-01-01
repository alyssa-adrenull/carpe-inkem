"""Where events come from. A source returns events between two dates."""
from __future__ import annotations

import http.client
import ipaddress
import os
import socket
import ssl
import time as clock
import urllib.request
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .feed import expand, to_events
from .languages import say
from .model import Event


def sample(today: date, index: int = 0) -> list[Event]:
    """Made-up events around today, for trying out templates."""

    def at(offset, h, mi, minutes, title, location="", cal=0):
        s = datetime.combine(today + timedelta(offset), time(h, mi))
        return Event(say(title), s, s + timedelta(minutes=minutes), False, say(location), cal)

    def all_day(offset, days, title, cal=0):
        s = datetime.combine(today + timedelta(offset), time())
        return Event(say(title), s, s + timedelta(days=days), True, "", cal)

    events = [
        at(0, 9, 30, 30, "Team check-in", "Video call"),
        at(0, 12, 0, 60, "Lunch with Sam", "Corner Café", 1),
        at(0, 14, 0, 90, "Project review", "Room 4"),
        at(0, 18, 30, 60, "Yoga", "", 2),
        at(1, 10, 0, 45, "Dentist", "Main Street", 1),
        at(1, 19, 0, 180, "Dinner at Jo's", "", 1),
        all_day(2, 3, "Cabin weekend", 1),
        at(2, 9, 0, 60, "Pack the car", "", 1),
        at(5, 11, 0, 60, "Planning"),
        at(5, 11, 30, 60, "Call the bank", "", 1),
        all_day(6, 1, "Rent due", 2),
        at(7, 9, 30, 30, "Team check-in", "Video call"),
        at(8, 16, 0, 60, "Haircut", "", 1),
        all_day(10, 1, "Mum's birthday", 1),
        at(-1, 13, 0, 60, "One-to-one"),
        at(-2, 8, 0, 60, "Morning run", "", 2),
        at(-2, 15, 0, 120, "Workshop"),
        at(-5, 10, 0, 60, "Brunch", "", 1),
        all_day(-9, 2, "Conference"),
        at(-12, 17, 0, 60, "Library books", "", 1),
        at(-16, 9, 30, 30, "Team check-in"),
        at(-20, 19, 30, 120, "Film night", "", 1),
    ]
    return events


def sample_extras(today: date) -> dict:
    """Made-up weather and countdowns to go with them."""
    from .weather import read

    days = ((61, 9, 4, 70), (2, 11, 3, 10), (0, 12, 2, 0), (3, 8, 1, 20), (73, 1, -4, 80), (45, 5, 0, 10), (95, 10, 5, 60))
    forecast = {(today + timedelta(i)).isoformat(): [*day] for i, day in enumerate(days)}
    return {"weather": read(forecast, "f"), "countdowns": [(say("Mum's birthday"), 10), (say("Robin & Kai's wedding"), 45)]}


def read_ics(data: bytes, start: date, end: date, tz: ZoneInfo, index: int = 0) -> list[Event]:
    # A day of slack each side, because the feed's time zone may differ from ours.
    return to_events(expand(data, start - timedelta(1), end + timedelta(1)), start, end, tz, index)


MAX_BYTES, MAX_SECONDS = 5 * 2**20, 25


class _PublicHTTPS(http.client.HTTPSConnection):
    """Connects only to public internet addresses, so a calendar link can't be
    used to reach the server itself or anything else on its private network."""

    def connect(self):
        found = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        for *_, address in found:
            ip = ipaddress.ip_address(address[0].split("%")[0])
            ip = getattr(ip, "ipv4_mapped", None) or ip
            if not ip.is_global or ip.is_multicast:
                raise ValueError("that link points to a private address")
        # Connects to the address that was just checked, not a fresh lookup.
        for family, kind, proto, _, address in found:
            self.sock = socket.socket(family, kind, proto)
            self.sock.settimeout(self.timeout)
            try:
                self.sock.connect(address)
                break
            except OSError:
                self.sock.close()
        else:
            raise OSError("could not connect")
        self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)


class _Handler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PublicHTTPS, req)


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.lower().startswith("https://"):
            raise ValueError("that link leads to an address without https")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def download(url: str) -> bytes:
    if url.lower().startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if not url.lower().startswith("https://"):
        raise ValueError("A calendar link must start with https:// or webcal://")
    opener = urllib.request.OpenerDirector()
    for handler in (_Handler(), _Redirects(), urllib.request.HTTPErrorProcessor(), urllib.request.HTTPDefaultErrorHandler()):
        opener.add_handler(handler)
    deadline, data = clock.monotonic() + MAX_SECONDS, b""
    with opener.open(urllib.request.Request(url, headers={"User-Agent": "carpeinkem"}), timeout=10) as response:
        while chunk := response.read1(65536):
            data += chunk
            if len(data) > MAX_BYTES:
                raise ValueError("that calendar is too large")
            if clock.monotonic() > deadline:
                raise TimeoutError("that calendar took too long")
    return data


def fetch(source: dict, base: Path) -> bytes:
    """Read a calendar file, or a calendar's subscription link."""
    if "path" in source:
        return (base / source["path"]).read_bytes()
    # `url_env` keeps a private link out of the config file.
    return download(os.environ.get(source["url_env"], "") if "url_env" in source else source["url"])


def load_events(sources: list[dict], today: date, start: date, end: date, tz: ZoneInfo, base: Path) -> list[Event]:
    events = []
    for i, source in enumerate(sources):
        kind = source.get("type", "ics")
        if kind == "sample":
            events += sample(today, i)
        elif kind == "ics":
            events += read_ics(fetch(source, base), start, end, tz, i)
        else:
            raise ValueError(f"Unknown source type {kind!r}: use 'ics' or 'sample'")
    return events
