"""Google calendars that people can change from here, for whoever connects their Google account.

The site works without it. It needs a "client" that whoever runs the site makes in Google Cloud, and its settings
come from the server: CARPEINKEM_GOOGLE_ID, CARPEINKEM_GOOGLE_SECRET and CARPEINKEM_GOOGLE_SITE.
deploy/google.sh asks for them. To check them: `python -m carpeinkem.google`

What Google gives is kept in the person's own encrypted file, like everything else of theirs.
"""
from __future__ import annotations

import json
import os
import time as clock
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
from urllib.parse import quote, unquote, urlencode, urlsplit
from zoneinfo import ZoneInfo

from . import repeats, trips
from .feed import to_events
from .forms import known_zone
from .model import Event

TABLES = """
    CREATE TABLE IF NOT EXISTS google_accounts (  -- stopped is 1 once Google wants the person to sign in again
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, refresh TEXT NOT NULL,
        access TEXT NOT NULL DEFAULT '', expires REAL NOT NULL DEFAULT 0,
        listed REAL NOT NULL DEFAULT 0, stopped INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS google_calendars (  -- edits goes up with each change made from here
        id INTEGER PRIMARY KEY AUTOINCREMENT, account INTEGER NOT NULL, google_id TEXT NOT NULL, name TEXT NOT NULL,
        writable INTEGER NOT NULL, shown INTEGER NOT NULL, events TEXT, edits INTEGER NOT NULL DEFAULT 0,
        fetched REAL NOT NULL DEFAULT 0, tried REAL NOT NULL DEFAULT 0, error TEXT, UNIQUE (account, google_id));
"""
# The least that lets someone pick calendars and change events, also on ones a partner shared with them.
SCOPES = ("https://www.googleapis.com/auth/calendar.events", "https://www.googleapis.com/auth/calendar.calendarlist.readonly")
SIGN_IN, TOKENS, API = "https://accounts.google.com/o/oauth2/v2/auth", "oauth2.googleapis.com", "www.googleapis.com"
CALENDARS = "/calendar/v3/users/me/calendarList"
MAX_ACCOUNTS, MAX_CALENDARS, MAX_PAGES, MAX_BYTES = 5, 100, 8, 10 * 2**20
LIST_EVERY = 6 * 3600  # seconds between looks for new calendars
FIELDS = ("id,updated,etag,status,visibility,summary,location,start,end,recurringEventId,eventType,locked,guestsCanModify,"
          "organizer/self,attendees(self,responseStatus),attendeesOmitted")
GONE = "That event isn't in Google Calendar anymore, so nothing was changed."
CHANGED = "That event was changed in Google since you opened it, so nothing was saved. Here's how it looks now."
AGAIN = "Google wants you to sign in again. Connect your account again on the Screen page."
NO_ANSWER = "Google didn't answer. Look at your calendar before you try again, in case it went through."
IN_GOOGLE = "To {}, open the event in Google Calendar."


class Refused(ValueError):
    """Google said no. The message is for the person."""

    def __init__(self, message: str, status: int = 0, reason: str = ""):
        super().__init__(message)
        self.status, self.reason = status, reason


def call(method: str, host: str, path: str, body: str = "", headers: dict | None = None) -> tuple[int, dict]:
    """Google's answer: the HTTP status, and what it says."""
    connection = HTTPSConnection(host, timeout=10)
    try:
        connection.request(method, path, body.encode() or None, {"Accept": "application/json"} | (headers or {}))
        answer = connection.getresponse()
        status, data = answer.status, answer.read(MAX_BYTES)
    finally:
        connection.close()
    try:
        data = json.loads(data)
    except ValueError:
        data = {}
    return status, data if isinstance(data, dict) else {}


def ask(*args) -> tuple[int, dict]:
    try:
        return call(*args)
    except (OSError, HTTPException):
        raise Refused(NO_ANSWER, reason="no answer") from None


class Client:
    """This site, as Google knows it."""

    def __init__(self, client_id: str, secret: str, site: str):
        """`site` is a setting, and never taken from a request, because Google sends people back to it."""
        parts = urlsplit(site)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.path not in ("", "/") or parts.query or parts.fragment:
            raise ValueError("Set CARPEINKEM_GOOGLE_SITE to the site's address, such as https://calendar.example.com")
        if not secret:
            raise ValueError("Set CARPEINKEM_GOOGLE_SECRET to the client secret from Google")
        self.id, self.secret, self.back = client_id, secret, site.rstrip("/") + "/google/back"

    def sign_in(self, state: str) -> str:
        """Where to send someone to connect their account."""
        return SIGN_IN + "?" + urlencode({
            "client_id": self.id, "redirect_uri": self.back, "response_type": "code", "scope": " ".join(SCOPES), "state": state,
            "access_type": "offline", "prompt": "consent select_account"})  # so it can update while they're away

    def tokens(self, **values) -> tuple[int, dict]:
        return ask("POST", TOKENS, "/token", urlencode({"client_id": self.id, "client_secret": self.secret} | values),
                   {"Content-Type": "application/x-www-form-urlencoded"})

    def redeem(self, code: str) -> dict:
        """What Google gives for the code someone comes back with."""
        status, found = self.tokens(grant_type="authorization_code", code=code, redirect_uri=self.back)
        if status != 200 or not found.get("access_token"):
            raise Refused("Google didn't accept that. Try connecting again.", status, str(found.get("error")))
        if not set(SCOPES) <= set(str(found.get("scope")).split()) or not found.get("refresh_token"):
            self.revoke(found["access_token"])
            raise Refused("Google needs both boxes ticked for this to work. Connect again, and leave them on.")
        return found

    def revoke(self, token: str) -> None:
        """Tell Google this site is done with an account. If that fails, the person can still do it at Google."""
        try:
            ask("POST", TOKENS, "/revoke", urlencode({"token": token}), {"Content-Type": "application/x-www-form-urlencoded"})
        except Refused:
            pass

    def check(self) -> str:
        """Empty if Google knows this client, and otherwise what's wrong. A made-up code is enough to find out."""
        _, found = self.tokens(grant_type="authorization_code", code="check", redirect_uri=self.back)
        return {"invalid_grant": "", "invalid_client": "Google doesn't know that client ID and secret.",
                "unauthorized_client": "Google doesn't allow that. The client's type should be Web application.",
                "redirect_uri_mismatch": f"Add this to the client's authorized redirect URIs: {self.back}",
                }.get(str(found.get("error")), f"Google gave an answer I don't know: {found.get('error')}")


def from_env() -> Client | None:
    """None when it isn't set up."""
    client_id = os.environ.get("CARPEINKEM_GOOGLE_ID", "")
    return Client(client_id, os.environ.get("CARPEINKEM_GOOGLE_SECRET", ""), os.environ.get("CARPEINKEM_GOOGLE_SITE", "")) if client_id else None


# Google's events, and the same thing as a form


def can_change(item: dict) -> bool:
    """Whether Google takes changes to it: not a birthday or focus time, and not someone else's invitation."""
    theirs = item.get("attendees") or item.get("attendeesOmitted")
    return (item.get("eventType", "default") == "default" and not item.get("locked")
            and bool(not theirs or item.get("organizer", {}).get("self") or item.get("guestsCanModify")))


def compact(item: dict) -> dict | None:
    """What's kept of one event, or None if it isn't shown."""
    start, end = ((item.get(k) or {}) for k in ("start", "end"))
    start, end = start.get("date") or start.get("dateTime"), end.get("date") or end.get("dateTime")
    turned_down = any(a.get("self") and a.get("responseStatus") == "declined" for a in item.get("attendees", ()))
    if not start or item.get("status") == "cancelled" or item.get("eventType") == "workingLocation" or turned_down:
        return None
    return {
        "row": [str(item.get("summary", "")).strip()[:300] or "(no title)", start, end or start, str(item.get("location", "")).strip()[:300]]
        + [True] * (item.get("visibility") in ("private", "confidential")),
        "id": item["id"], "updated": item.get("updated", ""), "series": bool(item.get("recurringEventId")),
        "guests": bool(item.get("attendees") or item.get("attendeesOmitted")), "change": can_change(item),
    }


def as_form(event: Event) -> dict:
    """An event's fields the way the form has them, on the reader's clock."""
    return {
        "title": event.title, "location": event.location, "first_day": event.first_day.isoformat(),
        "last_day": (event.last_day if event.all_day else event.end.date()).isoformat(),
        "start_time": None if event.all_day else f"{event.start:%H:%M}", "end_time": None if event.all_day else f"{event.end:%H:%M}",
    }


def moment(day: str, at: str, tz: ZoneInfo) -> datetime:
    return datetime.combine(date.fromisoformat(day), time.fromisoformat(at), tz)


def times(values: dict, tz: ZoneInfo) -> dict:
    """The form's days and times as Google wants them. The empty ones clear what was there."""
    if not values["start_time"]:
        last = date.fromisoformat(values["last_day"]) + timedelta(1)  # Google counts up to the day after
        return {k: {"date": d, "dateTime": None, "timeZone": None} for k, d in (("start", values["first_day"]), ("end", last.isoformat()))}
    return {k: {"date": None, "dateTime": moment(values[d], values[t], tz).isoformat(), "timeZone": tz.key}
            for k, d, t in (("start", "first_day", "start_time"), ("end", "last_day", "end_time"))}


def rule(values: dict, tz: ZoneInfo) -> list[str]:
    """How it repeats, the way the site's own events do."""
    if values["repeat"] == "none":
        return []
    words = "RRULE:" + repeats.rule(values)
    if values["until"]:
        last = moment(values["until"], "23:59", tz).astimezone(timezone.utc)
        words += f";UNTIL={last:%Y%m%dT%H%M%SZ}" if values["start_time"] else f";UNTIL={values['until'].replace('-', '')}"
    return [words]


def shifted(series: dict, before: dict, values: dict, tz: ZoneInfo) -> dict:
    """The first event of a series, moved the way someone moved one of its repeats.

    Only the time and length can change. Another day would mean rewriting the rule it repeats by."""
    if bool(before["start_time"]) != bool(values["start_time"]):
        raise ValueError(IN_GOOGLE.format("switch every repeat between all day and a time"))
    another_day = ValueError(IN_GOOGLE.format("move every repeat to another day"))
    if before["first_day"] != values["first_day"]:
        raise another_day
    if not values["start_time"]:
        first = date.fromisoformat(series["start"]["date"])
        length = date.fromisoformat(values["last_day"]) - date.fromisoformat(values["first_day"])
        return times({"start_time": None, "first_day": first.isoformat(), "last_day": (first + length).isoformat()}, tz)
    name = series["start"].get("timeZone") or tz.key
    home = ZoneInfo(name) if known_zone(name) else tz  # it repeats by the clock there
    old, new = (moment(v["first_day"], v["start_time"], tz).astimezone(home) for v in (before, values))
    if old.date() != new.date():
        raise another_day
    length = moment(values["last_day"], values["end_time"], tz).timestamp() - new.timestamp()
    first = datetime.fromisoformat(series["start"]["dateTime"]).astimezone(home)
    start = datetime.combine(first.date(), new.time(), home)
    end = datetime.fromtimestamp(start.timestamp() + length, home)
    return {k: {"dateTime": t.isoformat(), "timeZone": home.key} for k, t in (("start", start), ("end", end))}


class Google:
    """One person's Google accounts, and the calendars in them."""

    def __init__(self, db):
        self.db = db

    def _rows(self, sql: str, *values) -> list[dict]:
        with self.db() as db:
            return [dict(r) for r in db.execute(sql, values)]

    def _run(self, sql: str, *values) -> int:
        with self.db() as db:
            return db.execute(sql, values).rowcount

    def accounts(self) -> list[dict]:
        """For the page. What opens the account stays out of it."""
        found = self._rows("SELECT id, name, stopped FROM google_accounts ORDER BY id")
        calendars = self._rows("""SELECT id, account, google_id, name, writable, shown, fetched, error FROM google_calendars
            ORDER BY writable DESC, name COLLATE NOCASE""")
        return [a | {"calendars": [c for c in calendars if c["account"] == a["id"]]} for a in found]

    def shown(self) -> list[dict]:
        return self._rows("SELECT id, name, writable FROM google_calendars WHERE shown ORDER BY id")

    def stopped(self) -> bool:
        return bool(self._rows("SELECT 1 FROM google_accounts WHERE stopped"))

    def doubles(self, links: list[dict]) -> list[str]:
        """Names of linked calendars that show here too, so their events would be there twice."""
        ids = [r["google_id"] for r in self._rows("SELECT google_id FROM google_calendars WHERE shown")]
        return [link["name"] for link in links if any(f"/ical/{i}/" in unquote(link["url"]) for i in ids)]

    # Talking to Google

    def _token(self, client: Client, account: dict, new: bool = False) -> str:
        if account["stopped"]:
            raise Refused(AGAIN, reason="sign in again")
        if account["access"] and account["expires"] > clock.time() + 60 and not new:
            return account["access"]
        status, found = client.tokens(grant_type="refresh_token", refresh_token=account["refresh"])
        if found.get("error") == "invalid_grant":  # taken back at Google, or too old
            # Unless they connected again a moment ago.
            self._run("UPDATE google_accounts SET stopped = 1, access = '' WHERE id = ? AND refresh = ?", account["id"], account["refresh"])
            raise Refused(AGAIN, status, "sign in again")
        if status != 200 or not found.get("access_token"):
            raise Refused("Google isn't letting this site in right now. Try again later.", status, str(found.get("error")))
        account |= {"access": found["access_token"], "expires": clock.time() + float(found.get("expires_in", 0))}
        self._run("UPDATE google_accounts SET access = ?, expires = ? WHERE id = ? AND refresh = ?",
                  account["access"], account["expires"], account["id"], account["refresh"])
        return account["access"]

    def _ask(self, client: Client, account: dict, method: str, path: str, query: dict | None = None,
             body: dict | None = None, etag: str = "") -> dict:
        path += "?" + urlencode(query) if query else ""
        for new in (False, True):  # a token can stop working early, so a second try gets a new one
            headers = {"Authorization": f"Bearer {self._token(client, account, new)}"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            if etag:
                headers["If-Match"] = etag
            status, found = ask(method, API, path, "" if body is None else json.dumps(body), headers)
            if status != 401:
                break
        if 200 <= status < 300:
            return found
        errors = (found.get("error") or {}) if isinstance(found.get("error"), dict) else {}
        reason = str(((errors.get("errors") or [{}])[0] or {}).get("reason", ""))
        if status in (404, 410):
            message = GONE
        elif status == 412:
            message = CHANGED
        elif status == 429 or "ateLimit" in reason:
            message = "Google is getting too many requests right now. Try again in a minute."
        elif status == 403:
            message = "Google doesn't allow that change."
        else:
            message = "Google didn't take that. Try again in a minute."
        raise Refused(message, status, reason)

    def _calendar(self, calendar_id: int) -> tuple[dict, dict]:
        """A calendar that's shown and can be changed, and its account."""
        found = self._rows("SELECT * FROM google_calendars WHERE id = ? AND shown AND writable", calendar_id)
        if not found:
            raise ValueError("That Google calendar isn't connected anymore, so nothing was changed.")
        return found[0], self._rows("SELECT * FROM google_accounts WHERE id = ?", found[0]["account"])[0]

    # Connecting

    def connect(self, client: Client, code: str) -> str:
        """Add an account, or let one back in. Returns its name."""
        try:
            found = client.redeem(code)
        except Refused as error:
            raise Refused("Google didn't answer. Try connecting again in a minute.") if error.reason == "no answer" else error from None
        account = {"id": 0, "refresh": found["refresh_token"], "access": found["access_token"], "stopped": 0,
                   "expires": clock.time() + float(found.get("expires_in", 0))}
        try:
            calendars = self._list(client, account)
        except Refused as error:
            raise Refused("Google wouldn't show your calendars. Whoever runs this site should check that the Google Calendar API is on."
                          if error.status == 403 else "Google didn't show your calendars. Try connecting again in a minute.") from None
        name = next((c["id"] for c in calendars if c.get("primary")), "Google")  # its address
        if len({a["name"] for a in self.accounts()} | {name}) > MAX_ACCOUNTS:
            client.revoke(account["refresh"])
            raise ValueError(f"You can connect up to {MAX_ACCOUNTS} Google accounts.")
        with self.db() as db:
            db.execute("""INSERT INTO google_accounts (name, refresh, access, expires) VALUES (?, ?, ?, ?) ON CONFLICT (name) DO UPDATE SET
                refresh = excluded.refresh, access = excluded.access, expires = excluded.expires, stopped = 0""",
                       (name, account["refresh"], account["access"], account["expires"]))
            account_id = db.execute("SELECT id FROM google_accounts WHERE name = ?", (name,)).fetchone()[0]
            db.execute("UPDATE google_calendars SET tried = 0 WHERE account = ?", (account_id,))
        self._save_list(account_id, calendars)
        return name

    def _list(self, client: Client, account: dict) -> list[dict]:
        return self._ask(client, account, "GET", CALENDARS, {
            "minAccessRole": "reader", "maxResults": MAX_CALENDARS,
            "fields": "items(id,summary,summaryOverride,primary,selected,accessRole)"}).get("items", [])

    def _save_list(self, account_id: int, calendars: list[dict]) -> None:
        """Keep up with calendars that were added, renamed or removed at Google. What someone picked here stays."""
        if not calendars:  # everyone has one, so this isn't an answer to act on
            return
        with self.db() as db:
            for c in calendars:
                writable = c.get("accessRole") in ("owner", "writer")
                db.execute("""INSERT INTO google_calendars (account, google_id, name, writable, shown) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (account, google_id) DO UPDATE SET name = excluded.name, writable = excluded.writable""",
                           (account_id, c["id"], str(c.get("summaryOverride") or c.get("summary") or "Calendar")[:60], writable,
                            bool(c.get("primary"))))
            marks = ", ".join("?" * len(calendars))
            db.execute(f"DELETE FROM google_calendars WHERE account = ? AND google_id NOT IN ({marks})", (account_id, *(c["id"] for c in calendars)))
            db.execute(trips.TIDY_GOOGLE)
            db.execute("UPDATE google_accounts SET listed = ? WHERE id = ?", (clock.time(), account_id))

    def show(self, account_id: int, calendar_ids: set[int]) -> None:
        """Pick which of an account's calendars show. The events of the others aren't kept."""
        with self.db() as db:
            for row in db.execute("SELECT id, shown FROM google_calendars WHERE account = ?", (account_id,)).fetchall():
                if row["id"] in calendar_ids and not row["shown"]:
                    db.execute("UPDATE google_calendars SET shown = 1, tried = 0 WHERE id = ?", (row["id"],))
                elif row["id"] not in calendar_ids:
                    db.execute("UPDATE google_calendars SET shown = 0, events = NULL, fetched = 0, error = NULL WHERE id = ?", (row["id"],))

    def disconnect(self, client: Client | None, account_id: int | None = None) -> None:
        """Forget an account, or all of them, and tell Google."""
        with self.db() as db:
            which = (account_id, account_id)
            tokens = [r["refresh"] for r in db.execute("SELECT refresh FROM google_accounts WHERE ? IS NULL OR id = ?", which)]
            db.execute("DELETE FROM google_calendars WHERE ? IS NULL OR account = ?", which)
            db.execute(trips.TIDY_GOOGLE)
            db.execute("DELETE FROM google_accounts WHERE ? IS NULL OR id = ?", which)
        for token in tokens if client else ():
            client.revoke(token)

    # Keeping a copy

    def refresh(self, client: Client, start: date, end: date, max_age: float = 0) -> None:
        """Get events again. A failed try keeps the last good copy."""
        for account in self._rows("SELECT * FROM google_accounts WHERE NOT stopped"):
            try:
                if clock.time() - account["listed"] > LIST_EVERY:
                    self._save_list(account["id"], self._list(client, account))
            except Refused:
                pass  # the calendars themselves say what's wrong
            for c in self._rows("SELECT * FROM google_calendars WHERE account = ? AND shown", account["id"]):
                if clock.time() - c["tried"] < max_age:
                    continue
                try:
                    events, fetched, error = json.dumps(self._events(client, account, c, start, end)), clock.time(), None
                except Exception as problem:
                    events, fetched = c["events"], c["fetched"]
                    error = getattr(problem, "reason", "") or (f"error {problem.status}" if getattr(problem, "status", 0) else type(problem).__name__)
                # If it was changed from here during the download, this copy is already too old, and the next round gets it.
                self._run("UPDATE google_calendars SET events = ?, fetched = ?, tried = ?, error = ? WHERE id = ? AND edits = ? AND shown",
                          events, fetched, clock.time(), error, c["id"], c["edits"])

    def _events(self, client: Client, account: dict, c: dict, start: date, end: date) -> list[dict]:
        query = {"singleEvents": "true", "maxResults": 2500, "maxAttendees": 1, "timeMin": f"{start}T00:00:00Z", "timeMax": f"{end}T00:00:00Z",
                 "fields": f"nextPageToken,items({FIELDS})"}
        kept = []
        for _ in range(MAX_PAGES):
            page = self._ask(client, account, "GET", self._path(c), query)
            kept += [e for e in map(compact, page.get("items", [])) if e]
            if not page.get("nextPageToken"):
                break
            query["pageToken"] = page["nextPageToken"]
        return kept

    @staticmethod
    def _path(c: dict, event_id: str = "") -> str:
        return f"/calendar/v3/calendars/{quote(c['google_id'], safe='')}/events" + (f"/{quote(event_id, safe='')}" if event_id else "")

    def events(self, start: date, end: date, tz: ZoneInfo, index: int) -> list[tuple[Event, dict | None]]:
        """Events in [start, end) with what the form needs, or None for ones that can't be changed. `index` is the first calendar's color."""
        found = []
        for i, c in enumerate(self._rows("SELECT id, events, writable FROM google_calendars WHERE shown ORDER BY id"), index):
            for e in json.loads(c["events"] or "[]"):
                for event in to_events([e["row"]], start, end, tz, i):
                    row = as_form(event) | {"google": c["id"], "id": e["id"], "updated": e["updated"], "series": e["series"],
                                            "guests": e["guests"], "repeat": "none"}
                    event = replace(event, trip=trips.in_google(c["id"], e["id"], e["series"]))
                    found.append((event, row if c["writable"] and e["change"] else None))
        return found

    # Changes. Each one goes to Google first, and the copy here follows with the next refresh.

    def _touched(self, c: dict) -> None:
        self._run("UPDATE google_calendars SET edits = edits + 1, tried = 0 WHERE id = ?", c["id"])

    def add(self, client: Client, calendar_id: int, values: dict, tz: ZoneInfo) -> str:
        """Returns the id Google gives it."""
        c, account = self._calendar(calendar_id)
        when = {k: {n: v for n, v in t.items() if v} for k, t in times(values, tz).items()}
        recurrence = rule(values, tz)
        made = self._ask(client, account, "POST", self._path(c), body={
            "summary": values["title"], "location": values["location"]} | when | ({"recurrence": recurrence} if recurrence else {}))
        self._touched(c)
        return str(made.get("id", ""))

    def _event(self, client: Client, account: dict, c: dict, event_id: str) -> dict:
        item = self._ask(client, account, "GET", self._path(c, event_id), {"maxAttendees": 1, "fields": FIELDS + ",recurrence"})
        if item.get("status") == "cancelled":  # deleted ones can still be looked up
            raise Refused(GONE)
        if not can_change(item):
            raise Refused("Google doesn't allow that change.")
        return item

    def change(self, client: Client, calendar_id: int, event_id: str, values: dict, tz: ZoneInfo,
               updated: str = "", every: bool = False, tell: bool = False) -> None:
        """Save only what's different, so nothing else about the event is lost. `updated` is from when the form was opened,
        `every` is for all repeats, and `tell` has Google email the guests."""
        c, account = self._calendar(calendar_id)
        try:
            item = self._event(client, account, c, event_id)
            if updated and item.get("updated") != updated:
                raise Refused(CHANGED)
            start = compact(item | {"attendees": []})
            day = date.fromisoformat(start["row"][1][:10])
            before = as_form(to_events([start["row"]], day - timedelta(2), day + timedelta(3), tz, 0)[0])
            body = {name: values[k] for k, name in (("title", "summary"), ("location", "location")) if values[k] != before[k].strip()[:200].strip()}
            moved = any(values[k] != before[k] for k in ("first_day", "last_day", "start_time", "end_time"))
            if every and item.get("recurringEventId"):
                item = self._event(client, account, c, item["recurringEventId"])
                if moved:
                    body |= shifted(item, before, values, tz)
            elif moved:
                body |= times(values, tz)
            if body:
                self._ask(client, account, "PATCH", self._path(c, item["id"]), {"sendUpdates": "all" if tell else "none"}, body, item.get("etag", ""))
        finally:
            self._touched(c)  # also when it was changed or deleted at Google, to show that

    def delete(self, client: Client, calendar_id: int, event_id: str, every: bool = False, tell: bool = False) -> None:
        c, account = self._calendar(calendar_id)
        try:
            item = self._event(client, account, c, event_id)
            which = item.get("recurringEventId") if every else None
            self._ask(client, account, "DELETE", self._path(c, which or item["id"]), {"sendUpdates": "all" if tell else "none"})
            if which or not item.get("recurringEventId"):  # otherwise the other repeats still need it
                self._run("DELETE FROM trips WHERE event = ?", trips.in_google(c["id"], which or item["id"]))
        finally:
            self._touched(c)


def main() -> int:
    try:
        client = from_env()
        problem = client.check() if client else "It isn't set up: CARPEINKEM_GOOGLE_ID is empty."
    except ValueError as error:
        problem = str(error)
    print(problem or "Google knows this site.")
    return 1 if problem else 0


if __name__ == "__main__":
    raise SystemExit(main())
