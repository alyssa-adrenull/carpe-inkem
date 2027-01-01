"""Keeps everything the site saves encrypted on disk, with one key for the whole site.

Each database file is encrypted with SQLCipher (AES-256), so a copy of the data folder can't be
read without the key. The key is in a file of its own outside that folder: CARPEINKEM_KEY_FILE, or
`data.key` beside a folder called `data`. Lose the key and nobody can open the calendars again.

The photos from photos.py are files of their own, encrypted with a key made from that one (AES-256-GCM).

The site encrypts older data by itself when it starts. Two commands, with the same settings as the site:

    python -m carpeinkem.vault copy FOLDER    a copy of every database and photo, still encrypted, even while the site runs
    python -m carpeinkem.vault decrypt        back to files anyone can read, with the site stopped
"""
from __future__ import annotations

import os
import re
import secrets
import shutil
import sys
from contextlib import closing, suppress
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlcipher3 import dbapi2 as sqlite3

PLAIN = b"SQLite format 3\0"  # how a database that isn't encrypted starts
PHOTO, LOCKED = ".photo", b"carpeinkem photo 1\0"  # how a photo's file ends, and how an encrypted one starts


def key_file(folder: Path) -> Path:
    folder = folder.resolve()
    return Path(os.environ.get("CARPEINKEM_KEY_FILE") or folder.with_name(folder.name + ".key"))


def is_plain(path: Path) -> bool:
    """Whether a database isn't encrypted."""
    with path.open("rb") as file:
        return file.read(len(PLAIN)) == PLAIN


def databases(folder: Path, encrypted: bool) -> list[Path]:
    """The saved databases that are encrypted, or the ones that aren't."""
    return [p for p in sorted(folder.rglob("*.db")) if p.stat().st_size and is_plain(p) != encrypted]


def load_key(folder: Path) -> str:
    """The site's key. A new one is only ever made when there's nothing yet that needs the old one."""
    path = key_file(folder)
    try:
        if not path.exists():
            if databases(folder, encrypted=True):
                raise ValueError(f"The saved calendars are encrypted, and their key isn't at {path}. Put your copy of it "
                                 "back there, or set CARPEINKEM_KEY_FILE to where it is. Nothing was changed.")
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
                file.write(secrets.token_hex(32) + "\n")
                file.flush()
                os.fsync(file.fileno())
        key = path.read_text().strip().lower()
    except OSError as error:
        raise ValueError(f"Can't use the key file {path}: {error.strerror}.") from None
    if not re.fullmatch("[0-9a-f]{64}", key):
        raise ValueError(f"{path} doesn't hold a key. It should be 64 letters and numbers.")
    for one in databases(folder, encrypted=True)[:1]:
        try:
            with closing(connect(one, key)) as conn:
                conn.execute("SELECT * FROM sqlite_master").fetchall()
        except sqlite3.DatabaseError as error:
            if "not a database" not in str(error):  # such as a full disk
                raise ValueError(f"Can't open {one}: {error}.") from None
            raise ValueError(f"The key in {path} isn't the one the saved calendars were encrypted with. Nothing was changed.") from None
    return key


def connect(path: Path, key: str = ""):
    """Open a database. Without a key, one that isn't encrypted."""
    conn = sqlite3.connect(path, timeout=10)
    if key:
        conn.execute(f"PRAGMA key = \"x'{key}'\"")
    conn.execute("PRAGMA secure_delete = ON")  # wipes what someone deletes, not just its place in the list
    return conn


def _photo_cipher(key: str) -> AESGCM:
    return AESGCM(HKDF(hashes.SHA256(), 32, salt=None, info=b"carpeinkem photos").derive(bytes.fromhex(key)))


def write_photo(path: Path, key: str, data: bytes) -> None:
    """Encrypted, or as it is without a key. The file is only ever there whole."""
    if key:
        nonce = secrets.token_bytes(12)
        data = LOCKED + nonce + _photo_cipher(key).encrypt(nonce, data, path.name.encode())
    part = path.with_name(path.name + ".new")
    part.unlink(missing_ok=True)
    try:
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def read_photo(path: Path, key: str) -> bytes:
    data = path.read_bytes()
    if not data.startswith(LOCKED):
        return data
    start = len(LOCKED) + 12
    try:
        return _photo_cipher(key).decrypt(data[len(LOCKED):start], data[start:], path.name.encode())
    except InvalidTag:
        raise ValueError(f"{path} is damaged, or encrypted with another key.") from None


def photos(folder: Path, encrypted: bool) -> list[Path]:
    """The saved photos that are encrypted, or the ones that aren't."""
    def locked(path):
        with path.open("rb") as file:
            return file.read(len(LOCKED)) == LOCKED

    return [p for p in sorted(folder.rglob("*" + PHOTO)) if locked(p) == encrypted]


def _contents(conn) -> dict:
    conn.text_factory = bytes
    tables = conn.execute("SELECT name, sql FROM sqlite_master ORDER BY type, name").fetchall()
    names = [r[0].decode() for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
    return {"": tables} | {n: conn.execute(f'SELECT rowid, * FROM "{n}" ORDER BY rowid').fetchall() for n in names}


def _rewrite(paths: list[Path], old: str, new: str) -> None:
    """Change the key of databases. Copies are made and compared first, so if anything fails the files are as they were."""
    copies = []
    try:
        for path in paths:
            copy = path.with_name(path.name + ".new")
            copy.unlink(missing_ok=True)
            copies.append(copy)
            os.close(os.open(copy, os.O_CREAT | os.O_EXCL, 0o600))
            with closing(connect(path, old)) as conn:
                conn.execute("ATTACH ? AS made KEY ?", (str(copy), new and f"x'{new}'"))
                conn.execute("SELECT sqlcipher_export('made')").fetchall()
                conn.commit()
                conn.execute("DETACH made")
            with closing(connect(path, old)) as before, closing(connect(copy, new)) as after:
                if after.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or _contents(before) != _contents(after):
                    raise ValueError(f"The new copy of {path} didn't match, so nothing was changed.")
        for path, copy in zip(paths, copies):
            os.replace(copy, path)
    finally:
        for copy in copies:
            copy.unlink(missing_ok=True)


def encrypt(folder: Path, key: str) -> int:
    """Encrypt whatever isn't yet, and say how many databases that was."""
    for photo in photos(folder, encrypted=False):
        write_photo(photo, key, photo.read_bytes())
    paths = databases(folder, encrypted=False)
    _rewrite(paths, "", key)
    return len(paths)


def decrypt(folder: Path, key: str) -> int:
    for photo in photos(folder, encrypted=True):  # before the databases, so that if this is cut off, running it again goes on
        write_photo(photo, "", read_photo(photo, key))
    paths = databases(folder, encrypted=True)
    _rewrite(paths, key, "")
    return len(paths)


def copy(folder: Path, key: str, to: Path) -> int:
    """Put a copy of every database and photo in another folder, each as it was at one moment. They open with the same key."""
    paths = databases(folder, encrypted=True)
    for path in paths:
        target = to / path.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.close(os.open(target, os.O_CREAT | os.O_EXCL, 0o600))  # never over something that's there
        with closing(connect(path, key)) as source, closing(connect(target, key)) as made:
            source.backup(made)
    for path in photos(folder, encrypted=True):
        target = to / path.relative_to(folder)
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with suppress(FileNotFoundError), path.open("rb") as source:  # one removed a moment ago
            with open(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as made:
                shutil.copyfileobj(source, made)
    return len(paths)


def main() -> int:
    match sys.argv[1:]:
        case ["decrypt"]:
            to = None
        case ["copy", name]:
            to = Path(name)
        case _:
            print("Usage: CARPEINKEM_DATA=folder CARPEINKEM_KEY_FILE=file python -m carpeinkem.vault decrypt, or copy FOLDER")
            return 1
    folder = Path(os.environ.get("CARPEINKEM_DATA", "data"))
    if not databases(folder, encrypted=True):
        print(f"carpeinkem: there's nothing encrypted in {folder}")
        return 1
    try:
        count = copy(folder, load_key(folder), to) if to else decrypt(folder, load_key(folder))
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"carpeinkem: {error}")
        return 1
    if to:
        print(f"Copied {count} databases to {to}. They need the same key.")
        return 0
    print(f"{count} databases in {folder} can be read without the key now. Starting the site encrypts them again.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
