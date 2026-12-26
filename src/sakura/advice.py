"""Known security problems of the packages that a project uses, from the public database osv.dev.

The owner allowed on 27 December 2026 that names and versions of packages go there. Nothing else does: not the project's name, not its
files, and no package that does not come from a public registry, because the name of a private package says something about the owner.
"""

import json
import os
import re
import tomllib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .feeds import _get, _set
from .records import RecordError
from .repos import find_repo
from .terminal import clean
from .webpage import WebError, fetch, post

SITE = "https://api.osv.dev/v1"
SKIP = {"node_modules", ".git", ".venv", "venv", "target", "dist", "build", "vendor", ".tox", "__pycache__"}
MOST_PACKAGES, MOST_BYTES, MOST_LOOKED_UP, AT_ONCE = 5000, 30_000_000, 60, 1000
ON, KEPT = "advice.on", "advice.last."
RANK = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "MEDIUM": 2, "LOW": 3}

Package = tuple[str, str, str]  # ecosystem, name, version


def _npm(text: str) -> tuple[set[Package], int]:
    data, out, left = json.loads(text), set(), 0
    rows = [(where.rpartition("node_modules/")[2], each) for where, each in data.get("packages", {}).items() if "node_modules/" in where]
    todo = list(data.get("dependencies", {}).items()) if not rows else []
    while todo:  # the older form has them one inside the other
        name, each = todo.pop()
        rows.append((name, each))
        todo += list(each.get("dependencies", {}).items())
    for name, each in rows:
        if each.get("link") or not each.get("version"):
            continue
        if re.match(r"https://registry\.(?:npmjs\.org|yarnpkg\.com)/", str(each.get("resolved", ""))):
            out.add(("npm", str(each.get("name") or name), str(each["version"])))
        else:
            left += 1
    return out, left


def _toml(ecosystem: str, text: str) -> tuple[set[Package], int]:
    out, left = set(), 0
    for each in tomllib.loads(text).get("package", []):
        source = each.get("source")
        if ecosystem == "crates.io":
            public = isinstance(source, str) and "github.com/rust-lang/crates.io-index" in source or source == "sparse+https://index.crates.io/"
        else:  # uv names the registry; poetry names only what is not PyPI
            public = source is None if not isinstance(source, dict) else source.get("registry", "").rstrip("/") == "https://pypi.org/simple"
        if public and each.get("version"):
            out.add((ecosystem, str(each["name"]), str(each["version"])))
        else:
            left += 1
    return out, left


def _pinned(text: str) -> tuple[set[Package], int]:
    if re.search(r"(?m)^\s*(?:-i|--index-url|--extra-index-url)\b", text):
        return set(), len(re.findall(r"(?m)^\s*[\w.-]+(?:\[[^\]]*\])?==", text))
    return {("PyPI", name, version) for name, version in re.findall(r"(?m)^\s*([A-Za-z0-9][\w.-]*)(?:\[[^\]]*\])?==([\w.!+-]+)", text)}, 0


def _yarn(text: str) -> tuple[set[Package], int]:
    """The first form says where a package came from. The later one does not: see `_other_registry`."""
    out, left = set(), 0
    for block in re.split(r"\n(?=\S)", text):
        head = re.match(r'"?((?:@[^/@\s"]+/)?[^@\s",]+)@(?:npm:((?:@[^/@\s"]+/)?[^@\s",]+)@)?', block)
        version = re.search(r'(?m)^  version:? "?([^"\s]+)"?$', block)
        if not head or not version or block.startswith(("#", "__metadata")):
            continue
        came = re.search(r'(?m)^  (resolved|resolution):? "([^"]+)"', block)
        if came and came[1] == "resolved" and re.match(r"https://registry\.(?:npmjs\.org|yarnpkg\.com)/", came[2]):
            out.add(("npm", head[2] or head[1], version[1]))
        elif came and came[1] == "resolution" and (own := re.fullmatch(r"((?:@[^/@]+/)?[^@/]+)@npm:([\w.+-]+)", came[2])):
            out.add(("npm", own[1], own[2]))
        elif not (came and "@workspace:" in came[2]):
            left += 1
    return out, left


def _pnpm(text: str) -> tuple[set[Package], int]:
    out, left = set(), 0
    if not re.search(r"(?m)^lockfileVersion:", text):
        raise ValueError("another form")
    part = re.search(r"(?ms)^packages:\n(.*?)(?=^\S|\Z)", text)
    for block in re.split(r"\n(?=  \S)", "\n" + part[1] if part else "")[1:]:
        key = re.match(r"  '?/?((?:@[^/@\s']+/)?[^/@\s'():]+)[@/](\d[\w.+-]*?)(?:[_(][^']*)?'?:(?:\s|$)", block)
        if key and "tarball:" not in block and re.search(r"resolution: \{integrity:", block):
            out.add(("npm", key[1], key[2].partition("_")[0]))
        else:
            left += 1
    return out, left


def _composer(text: str) -> tuple[set[Package], int]:
    data, out, left = json.loads(text), set(), 0
    for each in [*data["packages"], *(data.get("packages-dev") or [])]:
        if str(each.get("notification-url", "")).startswith("https://packagist.org/") and re.match(r"v?\d", str(each["version"])):
            out.add(("Packagist", str(each["name"]), str(each["version"]).removeprefix("v")))
        else:
            left += 1
    return out, left


def _gems(text: str) -> tuple[set[Package], int]:
    out, left = set(), 0
    for block in re.split(r"\n(?=\S)", text):
        rows = re.findall(r"(?m)^    ([\w.-]+) \(([^)\s]+)\)$", block)
        if not re.match(r"(?:GEM|GIT|PATH|PLUGIN SOURCE)\b", block):
            continue
        if block.startswith("GEM") and re.findall(r"(?m)^  remote: (\S+)", block) == ["https://rubygems.org/"]:
            out |= {("RubyGems", name, re.sub(r"-(?=[a-z]).*", "", version)) for name, version in rows}
        else:
            left += len(rows)
    return out, left


def _other_registry(root: Path, folder: Path) -> bool:
    """pnpm and the later yarn do not write down from which registry a package came. Where another one is set up, none of their names may go out."""
    if any(re.fullmatch(r"(?i)(?:npm_config|yarn_npm|yarn).*registry.*", name) for name in os.environ):
        return True
    places = [Path.home(), *(each for each in (folder, *folder.parents) if each == root or root in each.parents)]
    for each in (place / name for place in places for name in (".npmrc", ".yarnrc", ".yarnrc.yml", "pnpm-workspace.yaml")):
        try:
            text = each.read_text(encoding="utf-8") if each.exists() else ""
        except (OSError, ValueError):
            return True
        for line in text.splitlines():
            if re.search(r"(?i)registr", line) and not re.search(r"https://registry\.(?:npmjs\.org|yarnpkg\.com)/?[\"']?\s*$", line):
                return True
    return False


READERS: dict[str, Callable[[str], tuple[set[Package], int]]] = {
    "package-lock.json": _npm, "npm-shrinkwrap.json": _npm, "uv.lock": lambda text: _toml("PyPI", text), "poetry.lock": lambda text: _toml("PyPI", text),
    "Cargo.lock": lambda text: _toml("crates.io", text), "requirements.txt": _pinned,
    "yarn.lock": _yarn, "pnpm-lock.yaml": _pnpm, "composer.lock": _composer, "Gemfile.lock": _gems,
}
UNREAD = {"go.sum"}  # it does not tell a private module from a public one


def packages(root: Path) -> dict[str, Any]:
    """What the lock files say. `left` counts packages that are not from a public registry; they are never sent."""
    found: dict[Package, set[str]] = {}
    left, unread, files, folders = 0, [], [], [(root, 0)]
    while folders:
        folder, depth = folders.pop()
        try:
            inside = sorted(folder.iterdir())
        except OSError:
            continue
        for each in inside:
            if each.is_symlink():
                continue
            if each.is_dir():
                if depth < 3 and each.name not in SKIP and not each.name.startswith("."):
                    folders.append((each, depth + 1))
            elif each.name in UNREAD:
                unread.append(str(each.relative_to(root)))
            elif each.name in READERS and each.stat().st_size <= MOST_BYTES:
                name = str(each.relative_to(root))
                try:
                    text = each.read_text(encoding="utf-8")
                    rows, private = READERS[each.name](text)
                    silent = each.name == "pnpm-lock.yaml" or (each.name == "yarn.lock" and "__metadata:" in text)
                    if silent and rows and _other_registry(root, folder):
                        rows, private = set(), private + len(rows)
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    unread.append(name)
                    continue
                files.append(name)
                left += private
                for package in rows:
                    found.setdefault(package, set()).add(name)
    return {"packages": found, "left": left, "unread": unread, "files": files}


def _ask(rows: list[Package], send: Callable[..., tuple[int, bytes]]) -> dict[str, list[Package]]:
    """Which problem concerns which packages."""
    out: dict[str, list[Package]] = {}
    todo = [(row, None) for row in rows]
    for _ in range(40):
        if not todo:
            break
        now, todo = todo[:AT_ONCE], todo[AT_ONCE:]
        body = {"queries": [{"package": {"ecosystem": row[0], "name": row[1]}, "version": row[2], **({"page_token": page} if page else {})} for row, page in now]}
        status, raw = send(f"{SITE}/querybatch", json.dumps(body).encode(), "application/json", timeout_s=40.0)
        if status != 200:
            raise WebError(f"osv.dev answered with error {status}")
        results = json.loads(raw)["results"]
        if len(results) != len(now):
            raise WebError("osv.dev sent something in another form")
        for (row, _page), result in zip(now, results):
            for each in result.get("vulns") or []:
                out.setdefault(str(each["id"]), []).append(row)
            if result.get("next_page_token"):
                todo.append((row, result["next_page_token"]))
    if todo:
        raise WebError("osv.dev did not come to an end")
    return out


def _order(version: str) -> list[int]:
    return [int(each) for each in re.findall(r"\d+", version.split("+")[0].split("-")[0])]


def _detail(problem: dict[str, Any], package: Package) -> dict[str, Any]:
    fixed = []
    for each in problem.get("affected", []):
        if (each.get("package") or {}).get("name", "").lower() == package[1].lower():
            fixed += [event["fixed"] for one in each.get("ranges", []) if one.get("type") in ("SEMVER", "ECOSYSTEM") for event in one.get("events", []) if "fixed" in event]
    later = sorted((each for each in fixed if _order(each) > _order(package[2])), key=_order)
    return {"severity": str((problem.get("database_specific") or {}).get("severity") or "").upper(), "what": clean(str(problem.get("summary") or problem.get("details") or ""))[:160], "fixed": later[0] if later else None}


def _about(number: str, get: Callable[[str], Any]) -> dict[str, Any]:
    """What is known of one problem. Without an answer its number still stands in the list."""
    for _ in range(2):
        try:
            found = json.loads(get(f"{SITE}/vulns/{number}").text)
            return found if isinstance(found, dict) else {}
        except (WebError, ValueError):
            continue
    return {}


def look(ctx: Any, what: str | None = None, *, send: Callable[..., Any] = post, get: Callable[[str], Any] = fetch) -> dict[str, Any]:
    root, known = find_repo(ctx, what)
    has = packages(root)
    rows = sorted(has["packages"])
    if len(rows) > MOST_PACKAGES:
        raise RecordError(f"{root.name} has {len(rows)} packages, more than I ask about at once")
    out = {"repo": known["title"] if known else root.name, "path": str(root), "asked": len(rows), "not_sent": has["left"], "files": has["files"], "unread": has["unread"], "problems": [], "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if not rows:
        return out
    try:
        hits = _ask(rows, send)
        numbers = [each for each in sorted(hits) if re.fullmatch(r"[\w.:-]{3,80}", each)][:MOST_LOOKED_UP]
        with ThreadPoolExecutor(max_workers=6) as pool:
            details = dict(zip(numbers, pool.map(lambda number: _about(number, get), numbers)))
        problems = []
        for number, concerned in sorted(hits.items()):
            problem = details.get(number, {})
            if problem.get("withdrawn"):
                continue
            problems += [{"id": number, "package": row[1], "version": row[2], "where": sorted(has["packages"][row]), **_detail(problem, row)} for row in concerned]
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        if isinstance(exc, WebError):
            raise
        raise WebError("osv.dev sent something in another form") from exc
    out["problems"] = sorted(problems, key=lambda each: (RANK.get(each["severity"], 2), each["package"], each["id"]))
    return out


def by_package(found: dict[str, Any]) -> list[dict[str, Any]]:
    """One row for each package: that is what is upgraded."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for each in found["problems"]:
        row = rows.setdefault((each["package"], each["version"]), {"package": each["package"], "version": each["version"], "severity": each["severity"], "what": each["what"], "ids": [], "to": None, "open": 0, "where": each["where"]})
        row["ids"].append(each["id"])
        if each["fixed"] is None:
            row["open"] += 1
        elif row["to"] is None or _order(each["fixed"]) > _order(row["to"]):
            row["to"] = each["fixed"]
    return list(rows.values())


def lines(found: dict[str, Any], most: int = 25) -> list[str]:
    rows = by_package(found)
    head = f"{found['repo']}: {found['asked']} packages asked about, {len(rows)} with known problems" if found["asked"] else f"{found['repo']}: no lock file that I can read"
    out = [head]
    out += [f"- {each['package']} {each['version']}: " + (f"{each['severity'].lower()}, " if each["severity"] else "") + f"{each['what'] or each['ids'][0]}" + (f" and {len(each['ids']) - 1} more" if len(each["ids"]) > 1 else "")
            + (f". Fixed in {each['to']}" if each["to"] else "") + (f". {each['open']} without a known fix" if each["open"] else "") for each in rows[:most]]
    out += [f"  and {len(rows) - most} more packages: --json"] if len(rows) > most else []
    out += [f"Not sent, because they are not from a public registry: {found['not_sent']}"] if found["not_sent"] else []
    out += [f"I cannot read these: {', '.join(found['unread'][:5])}"] if found["unread"] else []
    return out


def queue(app: Any, found: dict[str, Any]) -> list[dict[str, Any]]:
    """A task for each package that has a fix. One that is there already is brought up to date."""
    out, there = [], {each["title"]: each for each in app.records.list("task")}
    for each in by_package(found):
        start = f"Upgrade {each['package']} in {found['repo']}"
        if each["to"] and not (old := next((title for title in there if title.startswith(start + " to ")), None)):
            out.append(app.records.add("task", f"{start} to {each['to']}", fields={"context": "computer"}))
        elif each["to"] and old != f"{start} to {each['to']}":
            out.append(app.records.edit(there[old]["id"], title=f"{start} to {each['to']}"))
    return out


def look_when_due(app: Any, now: datetime | None = None, look_at: Callable[..., Any] = look) -> int:
    """Once a week for each repository on record, when the owner switched it on. One in a minute; only what is new is told."""
    now = now or datetime.now(timezone.utc)
    if not _get(app.db, ON, None):
        return 0
    for item in app.records.list("repo"):
        key = f"{KEPT}{item['id']}"
        last = _get(app.db, key, {})
        if last and now - datetime.fromisoformat(last["at"]) < timedelta(days=7 if last.get("ok") else 1):
            continue
        try:
            found = look_at(app.executor.context(), item["title"])
            new = [each for each in found["problems"] if each["id"] not in last.get("ids", [])]
            _set(app.db, key, {"at": now.isoformat(), "ok": True, "ids": sorted({each["id"] for each in found["problems"]})})
            if new:
                worst = new[0]
                app.jobs.announce("Security", f"{item['title']}: {len(new)} new known {'problem' if len(new) == 1 else 'problems'}, first {worst['package']} {worst['version']}. sakura advisories {item['title']}")
        except (WebError, RecordError):
            _set(app.db, key, {"at": now.isoformat(), "ok": False, "ids": last.get("ids", [])})
        return 1
    return 0


def switch(db: Any, on: bool) -> None:
    _set(db, ON, {"on": True} if on else None)
