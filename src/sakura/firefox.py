"""Sign-ins from the owner's Firefox, for `sakura browser sync`: its cookies, read from a copy of its store.

Chromium cannot open a Firefox profile, so the cookies are what "a copy of my profile" can mean. Firefox may be running: nothing in its
folder is opened or changed, its files are copied first, to a folder in memory that only the owner can read. Nothing here is ever shown,
logged or given to a model.
"""

import configparser
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .webpage import site_label

HOMES = ("snap/firefox/common/.mozilla/firefox", ".mozilla/firefox", ".config/mozilla/firefox", ".var/app/org.mozilla.firefox/.mozilla/firefox")
STORE = "cookies.sqlite"
SAME_SITE = {0: "None", 1: "Lax", 2: "Strict"}  # anything else: the site did not say


class FirefoxError(RuntimeError):
    pass


@dataclass
class Jar:
    cookies: list[dict[str, Any]] = field(repr=False)
    set_aside: int  # of container tabs and of sites inside other sites

    @property
    def sites(self) -> int:
        return len({site_label(cookie["domain"].lstrip(".")) for cookie in self.cookies})


def profile_folder(home: Path) -> Path:
    """The default profile that was used last."""
    found = []
    for base in (home / each for each in HOMES):
        listed = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            listed.read(base / "profiles.ini", encoding="utf-8")
        except (configparser.Error, UnicodeError):
            continue
        installed = [listed[name]["Default"] for name in listed.sections() if name.startswith("Install") and "Default" in listed[name]]
        marked = [listed[name]["Path"] for name in listed.sections() if name.startswith("Profile") and listed[name].get("Default") == "1" and "Path" in listed[name]]
        found += [base / path for path in installed or marked if (base / path / STORE).is_file()]
    if not found:
        raise FirefoxError("no Firefox profile with cookies was found")
    return max(found, key=lambda folder: max((folder / name).stat().st_mtime for name in (STORE, f"{STORE}-wal") if (folder / name).exists()))


def _belongs(host: str, sites: Iterable[str]) -> bool:
    bare = host.lstrip(".").lower()
    return any(bare == site or bare.endswith(f".{site}") for site in sites)


def read_cookies(profile: Path, *, only: Iterable[str] = (), but_not: Iterable[str] = ()) -> Jar:
    """The cookies that still hold, in the form that Chromium's driver takes."""
    only, but_not = ({site.lower().removeprefix("www.").strip(".") for site in sites} for sites in (only, but_not))
    memory = "/dev/shm" if Path("/dev/shm").is_dir() else None
    with tempfile.TemporaryDirectory(prefix="sakura-", dir=memory) as folder:  # 0700, and gone with this block
        for name in (STORE, f"{STORE}-wal"):
            if (profile / name).exists():
                shutil.copyfile(profile / name, Path(folder) / name)
        store = sqlite3.connect(Path(folder) / STORE)
        try:
            rows = store.execute("SELECT name, value, host, path, expiry, isSecure, isHttpOnly, sameSite, originAttributes FROM moz_cookies").fetchall()
        except sqlite3.DatabaseError as exc:
            raise FirefoxError(f"Firefox's cookies could not be read: {exc}") from exc
        finally:
            store.close()
    cookies, set_aside, now = [], 0, time.time()
    for name, value, host, path, expiry, secure, http_only, same_site, origin in rows:
        expires = expiry / 1000 if expiry > 10**11 else expiry  # newer Firefox counts milliseconds
        if expires <= now or (only and not _belongs(host, only)) or _belongs(host, but_not):
            continue
        if origin:
            set_aside += 1
            continue
        said = SAME_SITE.get(same_site)
        if said == "None" and not secure:  # Chromium drops such a cookie without a word
            said = None
        cookies.append({
            "name": name, "value": value, "domain": host, "path": path, "expires": expires,
            "secure": bool(secure), "httpOnly": bool(http_only), **({"sameSite": said} if said else {}),
        })
    return Jar(cookies, set_aside)
