"""Encrypted daily backups to Backblaze B2, and getting them back. They're off until someone sets them up.

`sudo carpeinkem-backup` runs this on the server. A timer runs `backup` once a day, as root in a
locked-down service. The site itself never sees the backup settings. It only reads STATUS, to tell
the owner when backups stop working.

restic does the encrypting, before anything leaves the server. Each backup holds the data folder and
the site's settings, so a new server needs only the Backblaze key and the recovery key.
"""
from __future__ import annotations

import base64
import getpass
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time as clock
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

SETTINGS = Path("/etc/carpeinkem-backup.env")  # the Backblaze key and the recovery key, for root only
SITE_ENV = Path("/etc/carpeinkem.env")  # the site's own settings
SITE_KEY = Path("/etc/carpeinkem.key")  # what the saved data is encrypted with, unless SITE_ENV names another file
HOME = Path("/var/lib/carpeinkem-backup")
STATUS = Path(os.environ.get("CARPEINKEM_BACKUP_STATUS", HOME / "status.json"))
SITE_USER = "carpeinkem"
KEEP_DAYS = 30
TEST_EVERY = 6.5 * 86400
LATE = 2 * 86400  # one missed night can be a hiccup, two is a problem
KEY_FILE = "CARPEINKEM_KEY_FILE"
OF_THIS_SERVER = ("CARPEINKEM_DATA", "CARPEINKEM_HOST", "CARPEINKEM_PORT", "CARPEINKEM_HTTPS")  # not changed by a restore
AUTHORIZE = "https://api.backblazeb2.com/b2api/v4/b2_authorize_account"
NEEDS = {"listFiles", "readFiles", "writeFiles", "deleteFiles"}


class Stop(Exception):
    """Something the person has to know, in words they can act on."""


# What the site shows

def status() -> dict | None:
    """When backups last ran, or None if they aren't turned on."""
    try:
        found = json.loads(STATUS.read_text())
        return {"on": float(found["on"]), "tried": float(found["tried"]), "worked": float(found["worked"]),
                "tested": float(found["tested"]), "error": str(found["error"])}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError):
        return {"on": 0, "tried": 0, "worked": 0, "tested": 0, "error": "reading the backup status"}


def stopped(now: float | None = None) -> bool:
    """Whether backups are turned on but haven't worked for two days."""
    found = status()
    return bool(found) and (clock.time() if now is None else now) - max(found["worked"], found["on"]) > LATE


def save_status(**values) -> None:
    before = status() or {"on": clock.time(), "tried": 0, "worked": 0, "tested": 0, "error": ""}
    part = STATUS.with_suffix(".new")
    part.write_text(json.dumps(before | values))
    part.chmod(0o644)
    os.replace(part, STATUS)


# Copying the data. This part runs as the site's own user.

def connect(path: Path):
    """The one place here that opens a database."""
    from .store import Connection

    try:
        from . import vault
    except ImportError:  # a version of the site that doesn't encrypt what it saves
        return Connection(path)
    with path.open("rb") as file:
        plain = file.read(len(vault.PLAIN)) == vault.PLAIN
    return Connection(path, "" if plain else Path(os.environ[KEY_FILE]).read_text().strip().lower())


def copy_data(source: Path, target: Path) -> None:
    """Copy the data folder while the site keeps running."""
    def ours(path):
        return not path.is_symlink() and path.is_file() and not path.name.endswith(("-journal", "-wal", "-shm"))

    # Accounts go first, so the copy never has an account's folder without knowing whose it is.
    accounts = source / "accounts.db"
    for path in [accounts, *(p for p in sorted(source.rglob("*")) if p != accounts and ours(p))]:
        to = target / path.relative_to(source)
        to.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            copy_file(path, to)
        except Exception:
            if path.exists() or path == accounts:
                raise
            to.unlink(missing_ok=True)  # an account deleted a moment ago
    match_folders(target)


def copy_file(path: Path, to: Path) -> None:
    if path.suffix != ".db":
        shutil.copyfile(path, to)
        return
    with connect(path) as db:
        if db.execute("PRAGMA journal_mode").fetchone()[0] != "delete":
            raise ValueError(f"{path.name} keeps its changes in a second file, which this doesn't copy")
        db.execute("BEGIN IMMEDIATE")  # nobody can write to it until the copy is done
        shutil.copyfile(path, to)
    with connect(to) as db:
        db.execute("VACUUM")  # deleted things can linger in a database's empty space, and shouldn't be kept in backups


def match_folders(folder: Path) -> None:
    """Drop folders of people who joined after the accounts were copied. Their number would go to someone else."""
    with connect(folder / "accounts.db") as db:
        for name, table in (("users", "accounts"), ("shared", "shared")):
            ids = {str(r[0]) for r in db.execute(f"SELECT id FROM {table}")}
            for there in (folder / name).glob("*"):
                if there.name not in ids:
                    shutil.rmtree(there)
            for one in ids:
                (folder / name / one).mkdir(parents=True, exist_ok=True, mode=0o700)


def check_data(folder: Path) -> str:
    """Open every database in a copy. Says what's in it, or raises if something's wrong."""
    if not (folder / "accounts.db").is_file():
        raise ValueError("there are no accounts in it")
    events = 0
    for path in sorted(folder.rglob("*.db")):
        with connect(path) as db:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ValueError(f"{path.relative_to(folder)} is damaged")
            if path.name == "carpeinkem.db":
                has_events = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'events'").fetchone()
                events += db.execute("SELECT COUNT(*) FROM events").fetchone()[0] if has_events else 0
    with connect(folder / "accounts.db") as db:
        accounts = db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    if not accounts:
        raise ValueError("there are no accounts in it")
    return f"{accounts} account{'s' * (accounts != 1)} and {events} event{'s' * (events != 1)}"


# Settings files, as systemd reads them

def read_env(path: Path) -> dict[str, str]:
    lines = (line.strip() for line in path.read_text().splitlines())
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))
    return {k.strip(): v.strip().strip("\"'") for k, v in pairs}


def write_private(path: Path, text: str) -> None:
    part = path.with_name(path.name + ".new")
    part.unlink(missing_ok=True)
    with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        file.write(text)
    os.replace(part, path)


# Doing the work, as root

def restic(*args: str, env: dict | None = None, quiet: bool = False) -> str:
    """Run restic with the saved settings. What it says about a problem goes to the terminal or the service's log."""
    env = env or (read_env(SETTINGS) if SETTINGS.exists() else dict(os.environ))
    done = subprocess.run(["restic", "--no-cache", *args], text=True, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL if quiet else None,
                          env={"PATH": os.environ.get("PATH", ""), "HOME": str(HOME)} | env)
    if done.returncode:
        raise Stop(f"restic {args[0]} didn't work.")
    return done.stdout


def site_settings() -> tuple[dict[str, str], Path]:
    """The site's settings, and where its key is if it has one."""
    env = read_env(SITE_ENV)
    return env, Path(env.get(KEY_FILE) or SITE_KEY)


def write_key(path: Path, text: str) -> None:
    write_private(path, text)
    shutil.chown(path, "root", SITE_USER)
    path.chmod(0o640)


def as_site(what: str, *paths: Path, env: dict[str, str]) -> str:
    """Run a part of this file as the site's own user, with the site's settings.

    The site's user can write in the data folder, so root doesn't open what's there itself."""
    done = subprocess.run([sys.executable, "-m", "carpeinkem.backup", what, *map(str, paths)],
                          text=True, stdout=subprocess.PIPE, user=SITE_USER, group=SITE_USER, extra_groups=[],
                          cwd=Path(__file__).parents[1], env={"PATH": os.environ.get("PATH", "")} | env)
    if done.returncode:
        raise Stop(f"The {what} step didn't work.")
    return done.stdout.strip()


def for_site(folder: Path) -> None:
    shutil.chown(folder, SITE_USER, SITE_USER)


def send_copy() -> None:
    copy = HOME / "copy"
    shutil.rmtree(copy, ignore_errors=True)
    try:
        (copy / "data").mkdir(parents=True, mode=0o700)
        (copy / "settings").mkdir(mode=0o700)
        copy.chmod(0o711)
        for_site(copy / "data")
        env, key = site_settings()
        as_site("copy", copy / "data", env=env)
        write_private(copy / "settings" / SITE_ENV.name, SITE_ENV.read_text())
        if key.exists():
            write_private(copy / "settings" / SITE_KEY.name, key.read_text())
        restic("backup", "--quiet", "--host", "carpeinkem", str(copy))
    finally:
        shutil.rmtree(copy, ignore_errors=True)


@contextmanager
def fetched(snapshot: str):
    """A backup, downloaded and opened up for a while. Yields its folder."""
    folder = Path(tempfile.mkdtemp(prefix="fetched-", dir=HOME))
    try:
        folder.chmod(0o711)
        restic("restore", snapshot, "--target", str(folder), "--quiet")
        found = next((p.parent for p in folder.rglob("settings") if (p.parent / "data").is_dir()), None)
        if not found:
            raise Stop("That backup doesn't hold a calendar site.")
        for part in found.relative_to(folder).parents:
            (folder / part).chmod(0o711)
        yield found
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def check_fetched(found: Path) -> str:
    """Open everything in a downloaded backup with the key that came with it, not the one on this server."""
    (found / "settings").chmod(0o711)
    env, key = read_env(found / "settings" / SITE_ENV.name), found / "settings" / SITE_KEY.name
    env.pop(KEY_FILE, None)
    if key.exists():
        write_key(key, key.read_text())
        env[KEY_FILE] = str(key)
    return as_site("check", found / "data", env=env)


def test_restore() -> str:
    """Download the newest backup and see that it's all there."""
    with fetched("latest") as found:
        return check_fetched(found)


def run() -> None:
    """What the timer does each day."""
    save_status(tried=clock.time())
    doing = "starting"
    try:
        doing = "reaching Backblaze"
        restic("unlock", "--quiet")  # only clears locks left behind by a run that was cut off
        doing = "making and sending the copy"
        send_copy()
        doing = "removing old backups"
        # Everything a removed backup held goes too, or deleted events would linger.
        restic("forget", "--group-by", "", "--keep-within", f"{KEEP_DAYS}d", "--prune", "--max-unused", "0", "--quiet")
        doing = "checking the backups"
        restic("check", "--quiet")
        if clock.time() - status()["tested"] > TEST_EVERY:
            doing = "testing a restore"
            print("Test restore worked:", test_restore())
            save_status(tested=clock.time())
    except Exception as error:
        save_status(error=doing)
        raise Stop(f"Backup failed while {doing}: {error}") from None
    save_status(worked=clock.time(), error="")
    print("Backup worked.")


# Commands for a person

def ask(question: str, hidden: bool = False) -> str:
    return (getpass.getpass if hidden else input)(question + " ").strip()


def yes(question: str) -> bool:
    return ask(f"{question} (y/n)").lower() in ("y", "yes")


def system(*args: str, must: bool = True) -> bool:
    worked = subprocess.run(["systemctl", *args]).returncode == 0
    if must and not worked:
        raise Stop(f"systemctl {' '.join(args)} didn't work.")
    return worked


def b2(url: str, headers: dict, body: dict | None = None) -> dict:
    request = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, headers)
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


def look_up_bucket(key_id: str, key: str) -> dict:
    """What a Backblaze key can reach: where the bucket is, whether it has backups, and what to fix first."""
    basic = base64.b64encode(f"{key_id}:{key}".encode()).decode()
    try:
        account = b2(AUTHORIZE, {"Authorization": f"Basic {basic}"})
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise Stop("Backblaze didn't accept that key. Check that you copied the keyID and the applicationKey whole.") from None
        raise Stop(f"Backblaze answered with error {error.code}. Try again in a while.") from None
    except OSError:
        raise Stop("Couldn't reach Backblaze from this server.") from None
    storage = account["apiInfo"]["storageApi"]
    allowed = storage["allowed"]
    buckets = allowed.get("buckets") or []
    if len(buckets) != 1 or not buckets[0].get("name"):
        raise Stop("That key isn't limited to one bucket. Make an application key that only allows the backup bucket.")
    if allowed.get("namePrefix"):
        raise Stop("That key has a file name prefix. Make one without it.")
    if not NEEDS <= set(allowed["capabilities"]):
        raise Stop("That key can't both read and write. Make one with the type of access set to Read and Write.")
    bucket = buckets[0]
    calls, token = storage["apiUrl"] + "/b2api/v4/", {"Authorization": account["authorizationToken"]}
    files = b2(calls + "b2_list_file_names", token,
               {"bucketId": bucket["id"], "prefix": "carpeinkem/config", "maxFileCount": 1})["files"]
    advice = []
    try:
        details, = b2(calls + "b2_list_buckets", token, {"accountId": account["accountId"], "bucketId": bucket["id"]})["buckets"]
    except (OSError, ValueError, KeyError):
        advice.append("Couldn't check the bucket's settings. Make sure it's private and its lifecycle setting is "
                      "“Keep only the last version of the file”.")
    else:
        if details["bucketType"] != "allPrivate":
            raise Stop("That bucket is public. Change it to private in Backblaze, then run this again.")
        days = [r.get("daysFromHidingToDeleting") for r in details.get("lifecycleRules") or [] if not r.get("fileNamePrefix")]
        if not any(d and d <= 5 for d in days):
            advice.append("In Backblaze, set this bucket's lifecycle to “Keep only the last version of the file”. "
                          "Until then, it keeps hidden copies of backups that were removed.")
    return {"name": bucket["name"], "repository": f"s3:{storage['s3ApiUrl']}/{bucket['name']}/carpeinkem",
            "used": bool(files) and files[0]["fileName"] == "carpeinkem/config", "advice": advice}


def new_recovery_key() -> str:
    letters = "abcdefghjkmnpqrstuvwxyz23456789"  # none that look alike
    return "-".join("".join(secrets.choice(letters) for _ in range(5)) for _ in range(8))


def show_key(key: str) -> None:
    print(f"\nYour recovery key:\n\n    {key}\n\n"
          "Save it in your password manager, or on paper, away from this server. Without it, nobody can open\n"
          "the backups if this server is lost, not even Backblaze. Don't keep it in Backblaze.\n")


def setup() -> None:
    before = read_env(SETTINGS) if SETTINGS.exists() else {}
    if before and not yes("Backups are already set up. Change the Backblaze key?"):
        if not status():  # they were turned off
            turn_on()
        return
    print("You need a Backblaze application key for one private bucket. Nothing you paste for the key shows on screen.")
    key_id, key = ask("keyID:"), ask("applicationKey:", hidden=True)
    bucket = look_up_bucket(key_id, key)
    print(f"Found the bucket {bucket['name']}.")
    for line in bucket["advice"]:
        print("Note:", line)
    if not shutil.which("restic"):
        print("Installing restic, the program that encrypts and sends the backups.")
        subprocess.run(["apt-get", "install", "-y", "-q", "restic"], check=True, stdout=subprocess.DEVNULL)
    env = {"RESTIC_REPOSITORY": bucket["repository"], "AWS_ACCESS_KEY_ID": key_id, "AWS_SECRET_ACCESS_KEY": key}
    recovery = before.get("RESTIC_PASSWORD")
    found_old = bucket["used"] and not recovery
    if found_old:
        print("\nThis bucket already has Carpe Inkem backups.")
        recovery = re.sub(r"\s", "", ask("Recovery key for them:")).lower()
    elif not recovery:
        recovery = new_recovery_key()
        show_key(recovery)
        while ask("Type “saved” once you've saved it:").lower().strip("“”\"'") != "saved":
            pass
    env["RESTIC_PASSWORD"] = recovery
    if bucket["used"]:
        try:
            restic("cat", "config", env=env)
        except Stop:
            raise Stop("Couldn't open the backups in that bucket. Nothing was changed. Check the recovery key.") from None
    else:
        restic("init", "--quiet", env=env)
    write_private(SETTINGS, "".join(f"{k}={v}\n" for k, v in env.items()))
    if found_old:
        try:
            if yes("Bring back the newest backup now? Say yes if this is a new server."):
                restore()
            elif not yes("Then this server's calendar will be backed up to the same place, beside the old ones. Go on?"):
                raise Stop("Backups are off. Run setup again when you're ready.")
        except BaseException:
            SETTINGS.unlink()  # so the next setup asks again, rather than backing up an empty site
            raise
    turn_on()


def turn_on() -> None:
    save_status(on=clock.time(), tested=0, error="")
    system("enable", "--now", "carpeinkem-backup.timer")
    print("Making the first backup and testing that it can be restored.")
    backup_now()
    print("Backups are on. They run every night, and the People page shows when the last one worked.")


def needs_setup() -> None:
    if not SETTINGS.exists():
        raise Stop("Backups aren't set up. Run: sudo carpeinkem-backup setup")


def backup_now() -> None:
    needs_setup()
    if not system("start", "carpeinkem-backup.service", must=False):
        raise Stop("The backup didn't work. To see why: sudo journalctl -u carpeinkem-backup -n 30")
    show_status()


def show_status() -> None:
    found = status()
    if not found:
        print("Backups are off.")
        return

    def when(t):
        return f"{datetime.fromtimestamp(t):%B %d, %Y at %H:%M}" if t else "never"

    print(f"Last backup that worked: {when(found['worked'])}\nLast test restore: {when(found['tested'])}")
    if found["error"]:
        print(f"The last try, on {when(found['tried'])}, failed while {found['error']}.")


def show_list() -> None:
    needs_setup()
    for s in json.loads(restic("snapshots", "--json")) or []:
        print(s["short_id"], s["time"][:16].replace("T", " "))


def site_answers(port: str) -> bool:
    for _ in range(30):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/login", timeout=5):
                return True
        except OSError:
            clock.sleep(1)
    return False


def restore(snapshot: str = "latest") -> None:
    """Put a backup in place of the site's data. What was there is moved aside, and comes back if the site won't start."""
    needs_setup()
    if not re.fullmatch(r"latest|[0-9a-f]{8,64}", snapshot):
        raise Stop("Give the backup's code as “carpeinkem-backup list” shows it.")
    here, key = site_settings()
    data = Path(here["CARPEINKEM_DATA"])
    with fetched(snapshot) as found:
        holds = check_fetched(found)
        print(f"The backup is fine. It has {holds}.")
        if ask("This replaces everything on the site now. Type “restore” to go on:").lower().strip("“”\"'") != "restore":
            raise Stop("Nothing was changed.")
        aside = HOME / f"before-restore-{datetime.now():%Y-%m-%d-%H%M%S}"
        aside.mkdir(mode=0o700)
        old_env, old_key = SITE_ENV.read_text(), key.read_text() if key.exists() else ""
        write_private(aside / SITE_ENV.name, old_env)
        if old_key:
            write_private(aside / SITE_KEY.name, old_key)
        system("stop", "carpeinkem")
        try:
            # The data folder itself stays, and only what's in it moves.
            swap(data, aside / "data", found / "data")
            new_key = found / "settings" / SITE_KEY.name
            stay = {k: v for k, v in here.items() if k in (*OF_THIS_SERVER, KEY_FILE)}
            env = read_env(found / "settings" / SITE_ENV.name) | stay
            write_private(SITE_ENV, "".join(f"{k}={v}\n" for k, v in env.items()))
            if new_key.exists():
                write_key(key, new_key.read_text())
            system("start", "carpeinkem")
            if not site_answers(here["CARPEINKEM_PORT"]):
                raise Stop("The site didn't start with the backup.")
        except BaseException:
            print("Putting everything back the way it was.")
            system("stop", "carpeinkem", must=False)
            if (aside / "data").exists():
                swap(data, aside / "failed", aside / "data")
            write_private(SITE_ENV, old_env)
            if old_key:
                write_key(key, old_key)
            system("start", "carpeinkem", must=False)
            raise
    print(f"The backup is in place. What was there before is in {aside}. Delete that folder once you're happy.")


def swap(folder: Path, aside: Path, new: Path) -> None:
    aside.mkdir(mode=0o700)
    for one in list(folder.iterdir()):
        shutil.move(one, aside / one.name)
    for one in list(new.iterdir()):
        shutil.move(one, folder / one.name)


def test() -> None:
    needs_setup()
    print("The newest backup can be restored. It has", test_restore() + ".")


def off() -> None:
    system("disable", "--now", "carpeinkem-backup.timer")
    STATUS.unlink(missing_ok=True)
    print("Backups are off. The ones already in Backblaze stay until you delete them there.")


def key() -> None:
    needs_setup()
    show_key(read_env(SETTINGS)["RESTIC_PASSWORD"])


COMMANDS = {
    "setup": (setup, "turn on backups, or change the Backblaze key"),
    "status": (show_status, "when the last backup worked"),
    "now": (backup_now, "make a backup right away"),
    "list": (show_list, "every backup there is"),
    "test": (test, "check that the newest backup can be restored"),
    "restore": (restore, "bring back the newest backup, or the one with the code you add"),
    "key": (key, "show the recovery key again"),
    "off": (off, "stop making backups"),
}


def main() -> int:
    what, rest = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    try:
        if what == "copy" and len(rest) == 1:
            copy_data(Path(os.environ["CARPEINKEM_DATA"]), Path(rest[0]))
        elif what == "check" and len(rest) == 1:
            print(check_data(Path(rest[0])))
        elif what == "backup" and not rest:
            run()
        elif what in COMMANDS and len(rest) <= (what == "restore"):
            if os.geteuid():
                raise Stop("Run this with sudo.")
            COMMANDS[what][0](*rest)
        else:
            print("Usage: sudo carpeinkem-backup COMMAND\n")
            for name, (_, about) in COMMANDS.items():
                print(f"  {name:8} {about}")
            return 2
    except Stop as problem:
        print(problem, file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
