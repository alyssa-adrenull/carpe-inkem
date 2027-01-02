"""Working out which reminders are due and when it's time to leave, and sending them to the phones that asked."""
from __future__ import annotations

import time as clock
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import backup, focus, gifts, habits, morning, push, trips
from .accounts import Accounts
from .languages.dates import write
from .languages import say, speaking
from .repeats import days_of
from .templates import clock_words

MORNING = time(9)  # when a reminder without a time alerts
LATE = 3600  # seconds an alert can still go out after it was due, such as after a restart


def due(rows: list[tuple[dict, ZoneInfo]], tz: ZoneInfo, after: float, now: float) -> list[tuple[float, list[tuple[dict, datetime]]]]:
    """Reminders whose alert falls in (after, now], as (when, [(reminder, its time for the reader)]), in order.

    Each row comes with the time zone its time is in, and `tz` is the reader's."""
    found = {}
    for r, zone in rows:
        if not r["reminder"] or r["alert"] < 0:
            continue
        zone = zone if r["start_time"] else tz  # a whole day is that day wherever you are
        start, end = (datetime.fromtimestamp(t, zone).date() for t in (after, now))
        # Whole days go by the calendar, so "1 day before" keeps its hour when the clocks change.
        days, minutes = divmod(r["alert"], 1440)
        at = time.fromisoformat(r["start_time"]) if r["start_time"] else MORNING
        for day in days_of(r, start + timedelta(days), end + timedelta(days + 2)):
            when = datetime.combine(day - timedelta(days), at, zone).timestamp() - minutes * 60
            if after < when <= now:
                if "says" in r:  # renewals, bills and pets, as in Bills.alerts
                    if not (words := r["says"](day)):
                        continue
                    r = r | {"title": words}
                found.setdefault(when, []).append((r, datetime.combine(day, at, zone).astimezone(tz)))
    return sorted(found.items())


def message(when: float, reminders: list[tuple[dict, datetime]], settings: dict, tz: ZoneInfo) -> dict:
    """What the phone shows. Unless the person chose otherwise, it doesn't say what the reminder is."""
    alert_day = datetime.fromtimestamp(when, tz).date()

    def at(r, begins):
        words = [] if begins.date() == alert_day else [write(begins, "%a, %b %-d")]
        words += [clock_words(begins, int(settings["clock"]))] if r["start_time"] else [] if words else [say("Today")]
        return ", ".join(words)

    reminders = sorted(reminders, key=lambda x: (x[1], x[0]["title"]))
    title = say("Reminder" if len(reminders) == 1 else f"{len(reminders)} reminders")
    if settings["alert_text"] != "full":
        body = " · ".join(dict.fromkeys(at(*x) for x in reminders))
    elif len(reminders) == 1:
        (r, begins), = reminders
        title, body = r["title"], at(r, begins) + (f" · {r['location']}" if r["location"] else "")
    else:
        body = "\n".join(f"{at(r, begins)}: {r['title'][:60]}" for r, begins in reminders[:5])
        if len(reminders) > 5:
            body += "\n" + say(f"and {len(reminders) - 5} more")
    kinds = {r["reminder"] for r, _ in reminders}
    opens = {"url": "/bills"} if kinds == {"bill"} else {"url": "/pets"} if kinds == {"care"} else {"url": "/schedules"} if kinds == {"schedule"} else {}  # otherwise the reminders
    return {"title": title, "body": body, "tag": f"reminder-{int(when)}"} | opens


def send_due(accounts: Accounts, now: float | None = None) -> None:
    """Send everything that came due since each phone's last alert."""
    now = clock.time() if now is None else now
    key, phones = accounts.push_key(), {}
    for phone in accounts.phones():
        phones.setdefault(phone["account"], []).append(phone)

    def since(phone):
        return max(phone["checked"], now - LATE)

    def summary(account_id, settings, tz, after):
        when = morning.due(settings, tz, after, now)
        return [(when, morning.message(accounts, account_id, datetime.fromtimestamp(when + 1, tz), settings["morning"]))] if when else []

    def leaving(account_id, store, shared, settings, tz, after):
        return [(when, trips.message(when, some, settings, tz)) for when, some in trips.due(accounts, account_id, store, shared, tz, after, now)]

    def big_days(account_id, store, settings, tz, after):
        return [(when, gifts.message(days, settings["alert_text"])) for when, days in gifts.due(store, tz, after, now)]

    def nudges(account_id, store, settings, tz, after):
        return [(when, habits.message(when, waiting, settings["alert_text"])) for when, waiting in habits.due(store, tz, after, now)]

    def timers(account_id, store, settings, after):
        return [(when, focus.message(timer, settings["alert_text"])) for when, timer in store.focus.due(after, now)]

    def extra(what, make, language, account_id, *args):
        """[(when, message)] for what is due on any of someone's phones. Trouble with it never holds up reminders."""
        try:
            with speaking(language):
                return make(account_id, *args)
        except Exception as error:
            print(f"carpeinkem: couldn't make {what} for account {account_id}: {type(error).__name__}")
            return []

    def one(phone, rows, settings, tz, extras):
        with speaking(settings["language"]):
            ready = [(when, message(when, reminders, settings, tz)) for when, reminders in due(rows, tz, since(phone), now)]
        ready += [x for x in extras if x[0] > since(phone)]
        for when, words in sorted(ready, key=lambda x: x[0]):
            result = push.send(key, phone, words)
            if result == "gone":
                return accounts.remove_phone(phone["account"], phone["id"])
            if result == "later":
                return None  # the next round starts again from this one
            accounts.checked(phone["id"], when)
        return accounts.checked(phone["id"], now)

    with ThreadPoolExecutor(4) as pool:
        jobs = []
        for account_id, theirs in phones.items():
            try:
                store = accounts.store({"id": account_id})
                settings = store.settings()
                tz = ZoneInfo(settings["timezone"] or "UTC")
                near = datetime.fromtimestamp(now, tz).date()
                rows = [(r, tz) for r in store.own_rows() + store.bills.alerts() + store.care.alerts() + store.schedules.alerts(near)]
                shared, after = accounts.shared.of(account_id), min(map(since, theirs))
                for c in shared:
                    theirs_too = accounts.shared.store(c)
                    rows += [(r, ZoneInfo(c["timezone"])) for r in theirs_too.own_rows() + theirs_too.bills.alerts() + theirs_too.care.alerts() + theirs_too.schedules.alerts(near)]
                extras = extra("a morning summary", summary, settings["language"], account_id, settings, tz, after)
                extras += extra("a time to leave", leaving, settings["language"], account_id, store, shared, settings, tz, after)
                extras += extra("a big day alert", big_days, settings["language"], account_id, store, settings, tz, after)
                extras += extra("a habit nudge", nudges, settings["language"], account_id, store, settings, tz, after)
                extras += extra("a timer alert", timers, settings["language"], account_id, store, settings, after)
                jobs += [pool.submit(one, phone, rows, settings, tz, extras) for phone in theirs]
            except Exception as error:  # such as an account deleted a moment ago
                print(f"carpeinkem: couldn't check account {account_id} for alerts: {type(error).__name__}")
        for job in jobs:
            if error := job.exception():
                print(f"carpeinkem: {type(error).__name__} while sending an alert")


def warn_about_backups(accounts: Accounts) -> None:
    """Tell the owner's phones that backups have stopped."""
    owner = next(a for a in accounts.all() if a["owner"])
    with speaking(accounts.store(owner).settings()["language"]):
        words = {"title": say("Backups have stopped"), "body": say("The People page says when the last one worked."), "tag": "backups"}
    for phone in accounts.phones(owner["id"]):
        push.send(accounts.push_key(), phone, words)


def keep_sending(accounts: Accounts) -> None:
    warned = 0.0
    while True:
        clock.sleep(60 - clock.time() % 60 + .5)  # reminders are set to the minute
        try:
            send_due(accounts)
        except Exception as error:
            print(f"carpeinkem: {type(error).__name__} while sending alerts")
        try:
            if backup.stopped() and clock.time() - warned > 86400:  # once a day until it's fixed
                warned = clock.time()
                warn_about_backups(accounts)
        except Exception as error:
            print(f"carpeinkem: {type(error).__name__} while warning about backups")
