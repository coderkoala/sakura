"""Manuals and programming documentation, kept on this computer and searched without a connection or a model.

Two sources, and whole libraries such as an encyclopedia besides (`books.py`). The manual pages that are installed anyway, and the documentation sets of devdocs.io, which the owner
downloads by name with `sakura reference add`. Both are cut into passages at their headings and indexed with FTS5 in a
file of their own, `reference.db`: it holds nothing of the owner's, so it is no part of a backup and can be thrown away.
Looking something up opens that file read-only and reaches nothing else. Only `add` and `update` use the network, and
no tool of a model does either.
"""

import http.client
import json
import os
import re
import shutil
import sqlite3
import subprocess
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from . import guides
from .books import FIRST, BookProblem, Books, _stem
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .net import open_url
from .verify import VerificationResult
from .zim import ZimError

LIST = "https://devdocs.io/docs.json"
FILES = "https://documents.devdocs.io"
MAX_BYTES = 400_000_000
PASSAGE = 1600  # characters
PAGE = 9000  # characters that `reference.read` gives at once
MAN = "man"
MAN_SECTIONS = ("1", "4", "5", "7", "8")  # 2 and 3 are for C, and there are many of them
USUAL = ("python", "bash", "git", "javascript", "node", "html", "css", "http", "sqlite", "postgresql", "docker", "nginx", "jq")
SCHEMA = """
CREATE TABLE IF NOT EXISTS sets (slug TEXT PRIMARY KEY, name TEXT NOT NULL, release TEXT NOT NULL, mtime INTEGER NOT NULL, added_at TEXT NOT NULL, credit TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS passages (id INTEGER PRIMARY KEY, slug TEXT NOT NULL, page TEXT NOT NULL, part INTEGER NOT NULL, anchors TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS passages_page ON passages (slug, page, part);
CREATE TABLE IF NOT EXISTS names (slug TEXT NOT NULL, name TEXT NOT NULL COLLATE NOCASE, page TEXT NOT NULL, anchor TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS names_name ON names (name);
CREATE INDEX IF NOT EXISTS names_slug ON names (slug);
CREATE VIRTUAL TABLE IF NOT EXISTS texts USING fts5 (title, heading, body, tokenize = 'porter unicode61');
"""
# Words of a question that say nothing about what to look for.
EMPTY = frozenset("a an and are can do does for from get how i in into is it my of on or that the there this to use using what when where which why with you your we me show tell about make someone somebody anyone person happens who whom whose".split())

WHY = re.compile(r"\b(?:why|how come|how (?:do|does|did|can|could|is|are) (?!(?:i|we|you|one|people)\b)|what makes)\b", re.I)
TO_DO = re.compile(r"\bwhat (?:to do|(?:do|should|can|must) (?:I|we|you) do|helps)\b|\bhow (?:do|can|should) (?:I|we|you) (?:do|give|perform|help|treat|stop)\b|\bhow to (?:do|give|perform|help|treat|stop)\b", re.I)


BADGE = re.compile(r"<details class=\"baseline-indicator.*?</details>", re.S)  # since when browsers have it, above every page of MDN


class ReferenceProblem(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# from a page to passages


class _Text(HTMLParser):
    """The text of a page: headings apart, code as it is written, and the names of the places in it."""

    BLOCKS = frozenset("p div section article ul ol table tr dl dt dd blockquote figure header footer br hr".split())

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[tuple[str, list[str], str]] = []  # heading, anchors, text
        self._heading, self._anchors, self._text = "", [], ""
        self._pre = self._in_heading = self._skip = 0
        self._said = ""

    def _close(self) -> None:
        text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", self._text)).strip()
        if text or self._anchors:
            self.parts.append((self._heading, self._anchors, text))
        self._anchors, self._text = [], ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "svg"):
            self._skip += 1
        if re.fullmatch(r"h[1-6]", tag):
            self._close()
            self._in_heading, self._said = 1, ""
        elif tag == "dt" and not self._pre and len(self._text) > PASSAGE // 2:  # one method of a class with many
            self._close()
        for name, value in attrs:
            if name == "id" and value:
                self._anchors.append(value)
        if tag == "pre":
            self._text += "\n```\n"
            self._pre += 1
        elif tag == "li":
            self._text += "\n- "
        elif tag in ("td", "th"):
            self._text += " | "
        elif tag in self.BLOCKS:
            self._text += "\n"

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "svg"):
            self._skip = max(0, self._skip - 1)
        elif re.fullmatch(r"h[1-6]", tag) and self._in_heading:
            self._heading, self._in_heading = " ".join(self._said.split()), 0
        elif tag == "pre" and self._pre:
            self._pre -= 1
            self._text = self._text.rstrip("\n") + "\n```\n"
        elif tag in self.BLOCKS:
            self._text += "\n"

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_heading:
            self._said += data
        elif self._pre:
            self._text += data
        else:
            data = re.sub(r"\s+", " ", data)
            self._text += data.lstrip() if self._text.endswith(("\n", " ")) else data


def _cut(text: str, most: int = PASSAGE) -> Iterator[str]:
    """Pieces at empty lines, or at line ends when a piece has none."""
    piece = ""
    for block in re.split(r"(?<=\n)\n+", text):
        lines = [block] if len(block) <= most else re.findall(rf".{{1,{most - 1}}}(?:\s|$)|.{{1,{most}}}|\n", block)
        for each in lines:
            if piece and len(piece) + len(each) > most:
                yield piece.strip("\n")
                piece = ""
            piece += each if each.endswith("\n") else each + "\n"
    if piece.strip():
        yield piece.strip("\n")


def passages(html: str) -> list[tuple[str, list[str], str]]:
    reader = _Text()
    reader.feed(html)
    reader.close()
    reader._close()
    found: list[tuple[str, list[str], str]] = []
    waiting: list[str] = []  # the names of a heading with nothing below it, which mean what comes next
    for heading, anchors, text in reader.parts:
        waiting += anchors
        for piece in _cut(text) if text else ():
            found.append((heading, waiting, piece))
            waiting = []
    if found:
        found[-1][1].extend(waiting)
    return found


def manual(text: str) -> list[tuple[str, list[str], str]]:
    """The passages of a manual page. Its headings stand at the left edge, in capitals."""
    found, heading, body = [], "", ""
    for line in [*text.splitlines()[1:], "END"]:
        if line == "SYNOPSIS" and heading == "Name":
            body += "\n"
        elif re.fullmatch(r"[A-Z][A-Z0-9 ,/&'()-]{2,60}", line):
            found += [(heading, [], piece) for piece in _cut(re.sub(r"\n{3,}", "\n\n", body)) if piece.strip()]
            heading, body = line.strip().capitalize(), ""
        else:
            body += line.removeprefix("       ") + "\n"
    return found


# ---------------------------------------------------------------------------
# the file


class Reference:
    def __init__(self, path: Path, fetch: Callable[[str], bytes] | None = None):
        self.path = path
        self.fetch = fetch or _download
        self.books = Books(path.parent / "books")

    def _open(self, write: bool = False) -> sqlite3.Connection:
        if write:
            os.close(os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600))
            db = sqlite3.connect(self.path, timeout=30)
            db.executescript(SCHEMA)
        else:
            db = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def sets(self) -> list[dict[str, Any]]:
        """The documentation, and then the libraries."""
        return self._sets() + self.books.sets()

    def _sets(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        try:
            with closing(self._open()) as db:
                return [dict(row) for row in db.execute("SELECT s.*, (SELECT count(*) FROM passages p WHERE p.slug = s.slug) AS passages FROM sets s ORDER BY slug")]
        except sqlite3.Error as exc:
            raise ReferenceProblem(f"{self.path} cannot be read ({exc}). Delete it and add the sets again") from exc

    # ---- what the owner does, never a model ----------------------------------

    def offered(self) -> list[dict[str, Any]]:
        try:
            found = json.loads(self.fetch(LIST))
            return [each for each in found if isinstance(each.get("slug"), str) and re.fullmatch(r"[\w.~+-]+", each["slug"])]
        except (ValueError, AttributeError, TypeError) as exc:
            raise ReferenceProblem(f"devdocs.io sent no list: {exc}") from exc

    @staticmethod
    def pick(offered: list[dict[str, Any]], wanted: str) -> dict[str, Any]:
        """`python` is the newest one, `python~3.12` exactly that."""
        same = [each for each in offered if each["slug"] == wanted] or [each for each in offered if each["slug"].partition("~")[0] == wanted.lower()]
        if not same:
            near = [each["slug"] for each in offered if wanted.lower() in f"{each['slug']} {each.get('name', '')}".lower()][:8]
            raise ReferenceProblem(f"there is no documentation called {wanted!r}" + (f". There is: {', '.join(near)}" if near else ""))
        return max(same, key=lambda each: [int(part) for part in re.findall(r"\d+", each["slug"].partition("~")[2])])

    def add(self, about: dict[str, Any]) -> int:
        slug = about["slug"]
        try:
            index = json.loads(self.fetch(f"{FILES}/{slug}/index.json"))
            pages = json.loads(self.fetch(f"{FILES}/{slug}/db.json"))
            rows = [(page, _title(page, html), passages(BADGE.sub("", html))) for page, html in pages.items()]
            names = [(entry["name"], *entry["path"].partition("#")[::2]) for entry in index["entries"]] + [(title, page, "") for page, title, _parts in rows]
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ReferenceProblem(f"what came for {slug} is no documentation: {exc}") from exc
        credit = " ".join(re.sub(r"<[^>]*>", " ", str(about.get("attribution") or "")).split())
        return self._keep(slug, str(about.get("name") or slug), str(about.get("release") or ""), int(about.get("mtime") or 0), credit, rows, names)

    def add_manual(self, tell: Callable[[int, int], None] = lambda done, of: None) -> int:
        if not shutil.which("man"):
            raise ReferenceProblem("man is not installed")
        files = manual_files()

        def read(file: Path) -> tuple[Path, str]:
            try:
                done = subprocess.run(["man", "--warnings=", "-P", "cat", "-l", str(file)], capture_output=True, text=True, errors="replace", timeout=60, check=False,
                                      stdin=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "MANWIDTH": "110", "MAN_KEEP_FORMATTING": "", "HOME": "/nonexistent"})
                return file, re.sub(r"\x1b\[[\d;]*m|.\x08", "", done.stdout)
            except (OSError, subprocess.TimeoutExpired):
                return file, ""

        rows, names = [], []
        same: dict[str, str] = {}  # a page may stand there under several names
        with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
            for number, (file, text) in enumerate(pool.map(read, files), 1):
                tell(number, len(files))
                name, section = re.sub(r"\.(gz|xz|zst|bz2)$", "", file.name).rsplit(".", 1)
                if text in same:
                    names.append((name, same[text], ""))
                elif found := manual(text):
                    same[text] = page = f"{name}({section})"
                    rows.append((page, page, found))
                    names.append((name, page, ""))
        if not rows:
            raise ReferenceProblem("no manual page could be read")
        return self._keep(MAN, "Manual pages of this computer", "", int(datetime.now().timestamp()), "", rows, names)

    def _keep(self, slug: str, name: str, release: str, mtime: int, credit: str, rows: Iterable[tuple[str, str, list[tuple[str, list[str], str]]]], names: Iterable[tuple[str, str, str]]) -> int:
        count = 0
        with closing(self._open(write=True)) as db, db:  # all of a set or nothing: the old one stays until the new one is complete
            self._drop(db, slug)
            for page, title, parts in rows:
                for number, (heading, anchors, body) in enumerate(parts):
                    key = db.execute("INSERT INTO passages (slug, page, part, anchors) VALUES (?, ?, ?, ?)", (slug, page, number, f" {' '.join(anchors)} ")).lastrowid
                    db.execute("INSERT INTO texts (rowid, title, heading, body) VALUES (?, ?, ?, ?)", (key, title, heading, body))
                    count += 1
            db.executemany("INSERT INTO names VALUES (?, ?, ?, ?)", ((slug, *each) for each in names))
            db.execute("INSERT INTO sets VALUES (?, ?, ?, ?, ?, ?)", (slug, name, release, mtime, datetime.now(UTC).isoformat(timespec="seconds"), credit))
        return count

    @staticmethod
    def _drop(db: sqlite3.Connection, slug: str) -> bool:
        db.execute("DELETE FROM texts WHERE rowid IN (SELECT id FROM passages WHERE slug = ?)", (slug,))
        db.execute("DELETE FROM passages WHERE slug = ?", (slug,))
        db.execute("DELETE FROM names WHERE slug = ?", (slug,))
        return db.execute("DELETE FROM sets WHERE slug = ?", (slug,)).rowcount > 0

    def remove(self, slug: str) -> bool:
        if self.books.remove(slug):
            return True
        if not self.path.exists():
            return False
        with closing(self._open(write=True)) as db:
            with db:
                gone = self._drop(db, slug)
            db.execute("VACUUM")
        return gone

    # ---- looking up -----------------------------------------------------------

    def which(self, wanted: str) -> list[str]:
        """The sets that a word such as `python` or `man` means."""
        return self._which(self._slugs() + self.books.slugs(), wanted)

    def _slugs(self) -> list[str]:
        if not self.path.exists():
            return []
        with closing(self._open()) as db:
            return [slug for (slug,) in db.execute("SELECT slug FROM sets ORDER BY slug")]

    @staticmethod
    def _which(slugs: list[str], wanted: str) -> list[str]:
        return [slug for slug in slugs if slug == wanted.lower()] or [slug for slug in slugs if slug.partition("~")[0] == wanted.lower()]

    def search(self, query: str, only: str = "", limit: int = 6) -> list[dict[str, Any]]:
        """The best passages of the documentation and of the libraries: first those that speak of most of the words."""
        query = re.sub(r"\bhow old (is|are|was)\b", r"what \1 the age of", query, flags=re.I)
        words = [word for word in re.findall(r"\w+", query.lower().replace("_", " "))[:14]]
        telling = list(dict.fromkeys([word for word in words if word not in EMPTY] or words))
        shelves = self.books.slugs()
        named = [slug for slug in shelves if only and slug == only.lower()]
        if named or only:
            return (self.books.search(telling, named, limit, bool(TO_DO.search(query)), bool(WHY.search(query)), EMPTY.issuperset(telling)) if telling else []) if named else self._passages(query, only, limit)
        shelves = [slug for slug in shelves if slug != "repair"]
        found = self._passages(query, "", limit)
        about_a_set = any(slug != MAN for word in telling for slug in self._which(self._slugs(), word))  # "python read a file"
        guide = [] if about_a_set or not telling else self.books.search(telling, ["repair"], 3) if "repair" in self.books.slugs() else []
        meant = [each for each in guide if each["full"]]
        if WHY.search(query) and not guides.asked(query):  # how a heat pump works, and not how to replace one
            guide = meant = []
        if meant and guides.asked(query):  # the guide itself: nothing that only has the same words
            return meant[:limit]
        if not shelves or not telling or about_a_set:
            return [*found, *guide][:limit]

        def says(each: dict[str, Any]) -> int:
            text = f"{each['set']} {each['title']} {each['heading']} {each['text']}".lower()
            return each.get("covers", sum(1 for word in telling if re.search(rf"\b{_stem(word)}", text))) + bool(each.get("named"))

        # What is called so counts more. Of equal ones the documentation comes first: whoever asks how `tar` extracts wants the manual, and no article on roads.
        # Then the article with that title: the quarter of Paris is also found under "Eiffel Tower", but it is not the one that is meant.
        ordered = sorted([*found, *self.books.search(telling, shelves, 3, bool(TO_DO.search(query)), bool(WHY.search(query)), EMPTY.issuperset(telling))], key=lambda each: (says(each), each.get("explains", 0), each.get("called", True)), reverse=True)
        once: dict[Any, dict[str, Any]] = {}
        for each in ordered:  # two libraries can have the same article
            once.setdefault((each["title"], each["heading"]) if "called" in each else each["id"], each)
        rest = list(once.values())
        return ([*guide, *rest] if guide and guides.asked(query) and len(guides.telling(telling)) > 1 else [*rest[: max(1, limit - len(meant))], *meant])[:limit]

    def sure(self, question: str, limit: int = 2, alone: bool = False) -> list[dict[str, Any]]:
        """Passages that very likely answer this, or none: what the question names has an article or a manual page, and it speaks of most of the words."""
        telling = [word for word in dict.fromkeys(re.findall(r"\w+", question.lower().replace("_", " "))) if word not in EMPTY]
        alone = alone or bool(TO_DO.search(question) or WHY.search(question))
        if not (1 if alone else 2) <= len(telling) <= 10:
            return []

        def speaks(each: dict[str, Any]) -> bool:
            text = f"{each['title']} {each['heading']} {each['text']}".lower()
            covered = each.get("covers", sum(1 for word in telling if re.search(rf"\b{_stem(word)}", text)))
            return bool(each.get("named")) and (bool(each.get("explains")) or covered >= max(1 if alone else 2, 0.6 * len(telling)))

        return [each for each in self.search(question, "", 4) if speaks(each)][:limit]

    def _passages(self, query: str, only: str = "", limit: int = 6) -> list[dict[str, Any]]:
        """The best passages: what is called exactly so first, then what has all the words, then what has some."""
        have = self._slugs()
        within = self._which(have, only) if only else have
        words = re.findall(r"\w+", query.lower().replace("_", " "))[:14]
        telling = list(dict.fromkeys([word for word in words if word not in EMPTY] or words))
        if not within or not telling:
            return []
        if not only:  # "python read a file": python says where to look, and stands on every page there
            alone = set(re.findall(r"(?<![\w./-])[\w+-]+(?![\w/]|\.\w)", query.lower()))  # not the node of node_modules
            named = [slug for word in telling if word in alone for slug in self._which(have, word)]
            if named and (rest := [word for word in telling if not self._which(have, word)]):
                within, telling = list(dict.fromkeys(named)), rest
        marks = ",".join("?" * len(within))
        found: dict[int, dict[str, Any]] = {}
        pages: dict[tuple[str, str], int] = {}
        columns = "p.id, p.slug, p.page, p.part, t.title, t.heading, t.body"
        with closing(self._open()) as db:
            def take(rows: Iterable[sqlite3.Row], most: int = 2, whole: bool = False, named: bool = False) -> None:
                for row in rows:
                    page = (row["slug"], row["page"])
                    if len(found) >= limit or row["id"] in found or pages.get(page, 0) >= most:
                        continue
                    pages[page] = pages.get(page, 0) + 1
                    text = row["body"]
                    if whole and len(text) < 400:  # the place that is called so says little by itself: a signature, a heading
                        text = "\n".join([text, *(more for (more,) in db.execute(
                            "SELECT t.body FROM passages p JOIN texts t ON t.rowid = p.id WHERE p.slug = ? AND p.page = ? AND p.part > ? ORDER BY p.part LIMIT 2", (*page, row["part"])))]).strip()
                    found[row["id"]] = {"id": row["id"], "set": row["slug"], "page": row["page"], "title": row["title"], "heading": row["heading"], "text": text, "named": named}

            def fits(wanted: list[str], joined: str, where: str, values: Iterable[Any], count: int) -> list[sqlite3.Row]:
                match = joined.join(f'"{word}"' for word in wanted)
                return db.execute(f"SELECT {columns} FROM texts t JOIN passages p ON p.id = t.rowid WHERE texts MATCH ? AND {where} ORDER BY bm25(texts, 6.0, 4.0, 1.0) LIMIT ?", (match, *values, count)).fetchall()

            pieces = [query.strip().rstrip("?()"), *re.findall(r"[\w.:-]*[\w-]", query), " ".join(telling)]
            for name in dict.fromkeys(pieces):
                if len(name) < 2 or name.lower() in EMPTY or (not only and self._which(have, name)):
                    continue
                rest = [word for word in telling if word not in re.findall(r"\w+", name.lower().replace("_", " "))]
                for hit in db.execute(f"SELECT DISTINCT slug, page, anchor FROM names WHERE (name = ? OR name = ? || '()') AND slug IN ({marks}) LIMIT 4", (name, name, *within)).fetchall():
                    here = (hit["slug"], hit["page"])
                    if not rest:
                        take(db.execute(f"SELECT {columns} FROM passages p JOIN texts t ON t.rowid = p.id WHERE p.slug = ? AND p.page = ? AND (? = '' OR instr(p.anchors, ' ' || ? || ' ')) ORDER BY p.part LIMIT 1",
                                        (*here, hit["anchor"], hit["anchor"])), whole=True, named=True)
                    elif hit["slug"] == MAN:  # "tar extract to a folder": the place on the page of tar that says so
                        best = fits(rest, " AND ", "p.slug = ? AND p.page = ?", here, 2) if len(rest) > 1 else []
                        take(best or (fits(rest, " OR ", "p.slug = ? AND p.page = ?", here, 1) if name.lower() == words[0] else []), named=True)
            for joined in (" AND ", " OR "):
                if len(found) < limit:
                    take(fits(telling, joined, f"p.slug IN ({marks})", within, limit * 6))
        return list(found.values())

    def page(self, number: int, chars: int = PAGE) -> dict[str, Any]:
        """The passage with this number and what follows it on its page."""
        if number >= FIRST:
            if (found := self.books.page(number, chars)) is None:
                raise ReferenceProblem(f"there is no passage {number}. Search first: each passage found has its number")
            return found
        with closing(self._open()) if self.path.exists() else closing(sqlite3.connect(":memory:")) as db:
            here = db.execute("SELECT slug, page, part FROM passages WHERE id = ?", (number,)).fetchone() if self.path.exists() else None
            if here is None:
                raise ReferenceProblem(f"there is no passage {number}. Search first: each passage found has its number")
            rows = db.execute("SELECT p.id, p.part, t.title, t.heading, t.body FROM passages p JOIN texts t ON t.rowid = p.id WHERE p.slug = ? AND p.page = ? AND p.part >= ? ORDER BY p.part",
                              (here["slug"], here["page"], here["part"])).fetchall()
        text, heading, after = "", None, None
        for row in rows:
            if text and len(text) + len(row["body"]) > chars:
                after = row["id"]
                break
            text += (f"\n## {row['heading']}\n" if row["heading"] and row["heading"] != heading else "\n") + row["body"] + "\n"
            heading = row["heading"]
        return {"set": here["slug"], "page": here["page"], "title": rows[0]["title"], "text": text.strip(), "next": after}


def _title(page: str, html: str) -> str:
    found = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
    said = " ".join(re.sub(r"<[^>]*>", "", found[1]).split()) if found else ""
    return said or page


def manual_files() -> list[Path]:
    said = subprocess.run(["manpath", "-q"], capture_output=True, text=True, timeout=20, check=False, stdin=subprocess.DEVNULL).stdout.strip() if shutil.which("manpath") else ""
    found: dict[str, Path] = {}
    for folder in (said or "/usr/share/man").split(":"):
        for section in MAN_SECTIONS:
            for file in sorted(Path(folder, f"man{section}").glob("*.*")):
                if file.is_file():
                    found.setdefault(file.name, file)
    return list(found.values())


def _download(address: str) -> bytes:
    request = urllib.request.Request(address, headers={"User-Agent": "sakura-reference"})
    for left in (2, 1, 0):  # the server is slow with a file that nobody asked for lately, and has it at the second try
        try:
            with open_url(request, timeout=150) as answer:
                data = answer.read(MAX_BYTES + 1)
            break
        except urllib.error.HTTPError as exc:
            if exc.code < 500 or not left:
                raise ReferenceProblem(f"{address} did not come: {exc}") from exc
        except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
            if not left:
                raise ReferenceProblem(f"{address} did not come: {getattr(exc, 'reason', exc)}") from exc
    if len(data) > MAX_BYTES:
        raise ReferenceProblem(f"{address} is larger than {MAX_BYTES // 1_000_000} MB")
    return data


# ---------------------------------------------------------------------------
# the tools


def around(text: str, question: str, chars: int) -> str:
    """As much of a long passage as fits, with the sentence that was asked for. Cut from its beginning, the one on trees ended right before the oldest of them."""
    asked = {word for word in re.findall(r"\w+", question.lower()) if word not in EMPTY}
    if len(text) <= chars or not asked:
        return text
    pieces = [found for found in re.finditer(r"\S.*?(?:[.!?](?=\s)|\n|$)", text)]
    has = [asked & set(re.findall(r"\w+", piece[0].lower())) for piece in pieces]
    rare = {word: 1 / count for word in asked if (count := sum(word in each for each in has))}
    worth = [sum(rare[word] for word in each) for each in has]
    if not rare or not max(worth):
        return text
    best = worth.index(max(worth))
    if pieces[best].end() <= chars:
        return text
    return "… " + text[pieces[best].start():]


def _shown(each: dict[str, Any], chars: int, question: str = "") -> dict[str, Any]:
    title = each["title"] + (f", {each['heading']}" if each["heading"] and each["heading"] != each["title"] else "")
    return {"id": each["id"], "from": f"{each['set']}: {title}", "text": (text := around(each["text"], question, chars))[:chars] + (" …" if len(text) > chars else "")}


def reference_capabilities(reference: Reference) -> list[Capability]:
    def search(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        have = reference.sets()
        if not have:
            raise CapabilityError("no documentation is kept on this computer yet. The user can type: sakura reference add man python")
        only = args.get("set") or ""
        if only and not reference.which(only):
            raise CapabilityError(f"{only!r} is not kept here. There are: {', '.join(each['slug'] for each in have)}. The user can type: sakura reference add {only}")
        found = reference.search(args["query"], only, args["limit"])
        return {"found": [_shown(each, guides.PIECE + 400 if number == 0 and each.get("whole") else 700 if number < 3 and not each.get("whole") else 240, "" if each.get("whole") else args["query"]) for number, each in enumerate(found)], "looked_in": reference.which(only) if only else [each["slug"] for each in have]}

    def read(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        return reference.page(args["id"])

    def wrapped(run: Callable[[CapabilityContext, dict[str, Any]], dict[str, Any]]) -> Callable[[CapabilityContext, dict[str, Any]], dict[str, Any]]:
        def safely(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
            try:
                return run(ctx, args)
            except (ReferenceProblem, BookProblem, ZimError, sqlite3.Error, OSError) as exc:
                raise CapabilityError(str(exc)) from exc
        return safely

    def there(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        try:
            missing = [each["id"] for each in output["found"] if not reference.page(each["id"], 1)["text"]]
        except ReferenceProblem as exc:
            return VerificationResult(False, str(exc))
        return VerificationResult(not missing, f"{len(output['found'])} passages found, each is there to read")

    common = {"risk": frozenset({"read"}), "idempotency": "read-only; safe to retry", "rollback": "none needed (read-only)", "timeout_s": 15.0, "on_shelf": True}
    return [
        Capability(
            id="reference.search",
            description="Look in what is kept on this computer to look things up: manuals of commands, programming documentation, and the encyclopedia, medicine, travel or repair guides if the user has them. Works without internet.",
            args={
                "query": ArgSpec("str", "a name such as str.removeprefix, or a few words", required=True, max_length=300),
                "set": ArgSpec("str", "only in one, such as python, git or man", max_length=60),
                "limit": ArgSpec("int", "passages", default=5, min_value=1, max_value=12),
            },
            permission="read the documentation that the owner downloaded, and the manual pages",
            preview_fn=lambda args, ctx: {"mutates": False, "effect": f"look up {args['query']} in the documentation on this computer"},
            run_fn=wrapped(search),
            verify_fn=there,
            phrases=("look it up in the documentation", "what does the manual say", "which option does the command have", "how does this function work in python", "man page", "docs offline", "what does the encyclopedia say", "symptoms of", "first aid for", "how do I repair", "look it up offline"),
            **common,
        ),
        Capability(
            id="reference.read",
            description="Read on in the documentation, from a passage that reference.search found.",
            args={"id": ArgSpec("int", "the number of the passage", required=True, min_value=1, max_value=2**53)},
            permission="read the documentation that the owner downloaded, and the manual pages",
            preview_fn=lambda args, ctx: {"mutates": False, "effect": f"read the documentation from passage {args['id']}"},
            run_fn=wrapped(read),
            verify_fn=lambda ctx, args, output: VerificationResult(reference.page(args["id"]) == output, "read again, and it is the same"),
            phrases=("read the whole page of the manual", "show more of the documentation", "continue reading the docs"),
            **common,
        ),
    ]
