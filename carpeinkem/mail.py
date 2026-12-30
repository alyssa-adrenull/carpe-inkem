"""Sending email through Postmark, for password resets. The site works without it.

The settings come from the server: CARPEINKEM_POSTMARK_TOKEN, CARPEINKEM_MAIL_FROM and
CARPEINKEM_URL. deploy/email.sh asks for them. To send a test message with them:
`python -m carpeinkem.mail you@example.com`
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPSConnection
from urllib.parse import urlsplit

HOST = "api.postmarkapp.com"
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
MAX_WAITING = 50  # messages waiting to go out. More than that are dropped.


def clean(address: str) -> str:
    address = address.strip()
    if not (len(address) <= 200 and EMAIL.fullmatch(address)):
        raise ValueError("That doesn't look like an email address.")
    return address


def post(token: str, message: dict) -> tuple[int, dict]:
    """Postmark's answer: the HTTP status, and what it says."""
    connection = HTTPSConnection(HOST, timeout=10)
    try:
        connection.request("POST", "/email", json.dumps(message), {
            "Accept": "application/json", "Content-Type": "application/json", "X-Postmark-Server-Token": token})
        answer = connection.getresponse()
        status, body = answer.status, answer.read(100_000)
    finally:
        connection.close()
    try:
        body = json.loads(body)
    except ValueError:
        body = {}
    return status, body if isinstance(body, dict) else {}


class Mailer:
    def __init__(self, token: str, sender: str, site: str):
        """`site` is the address that links start with. It's a setting, and never taken from
        a request, so nobody can have a link sent that leads to a site of their own."""
        parts = urlsplit(site)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.fragment:
            raise ValueError("Set CARPEINKEM_URL to the site's address, such as https://calendar.example.com")
        try:
            self.sender = clean(sender)
        except ValueError:
            raise ValueError("Set CARPEINKEM_MAIL_FROM to the email address that mail comes from") from None
        self.token, self.site, self.host = token, site.rstrip("/"), parts.netloc
        self._worker = ThreadPoolExecutor(1)
        self._room = threading.BoundedSemaphore(MAX_WAITING)

    def deliver(self, to: str, subject: str, text: str) -> str:
        """Empty if Postmark took it, and otherwise what went wrong. That can name the address, so it isn't logged."""
        try:
            status, answer = post(self.token, {
                "From": f"Carpe Inkem <{self.sender}>", "To": to, "Subject": subject, "TextBody": text,
                # Tracking would send people through Postmark's own links, and record who opened what.
                "TrackOpens": False, "TrackLinks": "None", "MessageStream": "outbound",
            })
        except Exception as error:
            print(f"carpeinkem: couldn't reach Postmark: {type(error).__name__}")
            return "Couldn't reach Postmark."
        if status == 200 and answer.get("ErrorCode") == 0:
            return ""
        print(f"carpeinkem: Postmark answered {status}, error {answer.get('ErrorCode')}, to an email")
        return str(answer.get("Message") or f"Postmark answered {status}.")

    def later(self, job, *args) -> None:
        """Run `job` after the page has been sent, so how long it takes tells a visitor nothing."""
        def run():
            try:
                job(*args)
            except Exception as error:
                print(f"carpeinkem: {type(error).__name__} while sending an email")
            finally:
                self._room.release()

        if self._room.acquire(blocking=False):
            self._worker.submit(run)
        else:
            print("carpeinkem: too many emails waiting, so one was dropped")

    def finish(self) -> None:
        """Wait for what's queued so far. For tests."""
        self._worker.submit(lambda: None).result()


def from_env() -> Mailer | None:
    """None when email isn't set up."""
    token = os.environ.get("CARPEINKEM_POSTMARK_TOKEN", "")
    return Mailer(token, os.environ.get("CARPEINKEM_MAIL_FROM", ""), os.environ.get("CARPEINKEM_URL", "")) if token else None


def main() -> int:
    if len(sys.argv) != 2:
        print("Usage: python -m carpeinkem.mail ADDRESS")
        return 1
    try:
        mailer, to = from_env(), clean(sys.argv[1])
    except ValueError as error:
        print(error)
        return 1
    if not mailer:
        print("Email isn't set up: CARPEINKEM_POSTMARK_TOKEN is empty.")
        return 1
    problem = mailer.deliver(to, "Carpe Inkem can send email", f"It works! People on {mailer.host} can now reset their password by email.\n")
    print(problem or f"Sent to {to}.")
    return 1 if problem else 0


if __name__ == "__main__":
    raise SystemExit(main())
