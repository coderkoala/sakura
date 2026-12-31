"""Whole libraries for the time without internet: an encyclopedia, medicine, repair, travel.

Each is a file of Kiwix (`zim.py`), kept packed as it came, and beside it an index of its words that Sakura makes once. A question
finds the articles in the index, and the passages that fit are read from the packed file. Only `add` and `update` use the network.
"""

import hashlib
import html
import http.client
import os
import re
import sqlite3
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing, suppress
from datetime import UTC, datetime
from functools import lru_cache
from multiprocessing import get_context
from pathlib import Path
from typing import Any, Callable, Iterator

from . import guides
from .net import open_url
from .zim import Zim, ZimError

FROM = "https://download.kiwix.org/zim"
OFFERED = {  # name: folder and file without its date, title, megabytes, about, on 30 December 2026
    "medicine": ("wikipedia/wikipedia_en_medicine_nopic", "Wikipedia, medicine", 1050),
    "wikipedia-simple": ("wikipedia/wikipedia_en-simple_all_nopic", "Wikipedia in simple English", 1100),
    "wikipedia": ("wikipedia/wikipedia_en_top_nopic", "Wikipedia, the articles most read", 3500),
    "travel": ("wikivoyage/wikivoyage_en_all_nopic", "Wikivoyage, a travel guide", 280),
    "repair": ("ifixit/ifixit_en_all", "iFixit, how to repair things", 4300),
    "cooking": ("stack_exchange/cooking.stackexchange.com_en_all", "Questions and answers on cooking", 240),
    "gardening": ("stack_exchange/gardening.stackexchange.com_en_all", "Questions and answers on gardening", 940),
    "house": ("stack_exchange/diy.stackexchange.com_en_all", "Questions and answers on the house and its repair", 2100),
}
FIRST = 1_000_000_000  # the numbers of passages below it belong to the documentation
PARTS = 1000  # passages of one article that have a number
MOST_BYTES = 20_000_000_000
LEFT_OUT = frozenset(("references", "external links", "further reading", "notes", "see also", "sources", "bibliography", "citations"))
NOISE = re.compile(r"<head[\s>].*?</head>|<sup[^>]*class=\"[^\"]*reference.*?</sup>|<(nav|button|figcaption)\b.*?</\1>|<div[^>]*class=\"[^\"]*\bhatnote\b.*?</div>", re.S)
BOX = re.compile(r"<table[^>]*class=\"[^\"]*\binfobox\b")
BESIDE = re.compile(r"<(table|div)\b[^>]*class=\"(?:[^\"]* )?(?:sidebar|navbox|vertical-navbox|ambox|thumb|shortdescription)[ \"][^>]*>")  # links to other articles, and what stands below pictures that are not there
SCHEMA = """
CREATE TABLE about (slug TEXT, number INTEGER, name TEXT, release TEXT, added_at TEXT);
CREATE TABLE docs (id INTEGER PRIMARY KEY, title TEXT NOT NULL, cluster INTEGER NOT NULL, blob INTEGER NOT NULL);
CREATE TABLE names (name TEXT NOT NULL COLLATE NOCASE, doc INTEGER NOT NULL);
CREATE VIRTUAL TABLE texts USING fts5 (title, also, body, content = '', tokenize = 'porter unicode61');
"""
Passages = list[tuple[str, list[str], str]]


class BookProblem(RuntimeError):
    pass


def _end_of(html: str, start: int, tag: str) -> int:
    """Where the element ends that begins here, or -1."""
    depth = 0
    for each in re.compile(rf"<(/?){tag}\b[^>]*>").finditer(html, start):
        depth += -1 if each[1] else 1
        if not depth:
            return each.end()
    return -1


def _without_beside(html: str) -> str:
    """Many an article has a list of fifty others before its first sentence."""
    kept, at = [], 0
    while box := BESIDE.search(html, at):
        end = _end_of(html, box.start(), box[1])
        kept.append(html[at : box.start() if end > 0 else box.end()])
        at = end if end > 0 else box.end()
    return "".join([*kept, html[at:]])


def _box_last(html: str) -> str:
    """The box of facts beside an article stands before its first words. Here it comes after the introduction."""
    if not (box := BOX.search(html)):
        return html
    if (end := _end_of(html, box.start(), "table")) < 0:
        return html
    rest = html[: box.start()] + html[end:]
    after = next((each.start() for each in re.finditer(r"<h2\b", rest) if each.start() >= box.start()), len(rest))
    return f"{rest[:after]}<h2>At a glance</h2>{html[box.start() : end]}{rest[after:]}"


@lru_cache(64)  # one question looks at the same articles several times
def _article(html: bytes) -> Passages:
    from .reference import passages

    return [each for each in passages(_box_last(_without_beside(NOISE.sub("", html.decode("utf-8", "replace"))))) if each[0].lower() not in LEFT_OUT]


def _read(path: str, clusters: list[tuple[int, list[tuple[int, int]]]]) -> list[tuple[int, str]]:
    """The words of some articles, in a process of its own: (article, text)."""
    found = []
    with Zim(Path(path)) as book:
        for cluster, wanted in clusters:
            blobs = book.cluster(cluster)
            for doc, blob in wanted:
                if 0 <= blob < len(blobs):
                    found.append((doc, "\n".join(f"{heading}\n{text}" for heading, _anchors, text in _article(blobs[blob]))))
    return found


def _stem(word: str) -> str:
    """The beginning that the forms of a word share: tipping, tips; treat, treatment."""
    for ending in ("ings", "ing", "ies", "ed", "es", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word[: -len(ending)]
            if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "aeiouls":
                word = word[:-1]
            break
    if len(word) < 5:  # Ram is not Ramaswamy
        return rf"{re.escape(word)}{word[-1:]}?(?:s|es|ed|ing)?\b"
    return re.escape(word[: max(5, len(word) - 2)] if len(word) > 5 else word)


# What people ask, and what the heading above the answer is called.
HEADINGS = (
    (re.compile(r"treat\w*|cure\w*|heal\w*|help|helps|remed\w+|stop|remove|aid"), re.compile(r"\b(?:treatments?|management|first aid|therapy|care|removal|general strategy|compressions?|rescue)\b")),
    (re.compile(r"symptoms?|signs?|recogni[sz]e"), re.compile(r"\b(?:symptoms?|signs|presentation)\b")),
    (re.compile(r"side|effects?"), re.compile(r"\b(?:adverse|side) effects\b")),
    (DOSE := re.compile(r"dos(?:e|es|age)|much|maximum"), re.compile(r"\b(?:dos(?:e|es|age|ing)|overdose)\b")),
    (re.compile(r"causes?|caused"), re.compile(r"\bcauses?\b")),
    (re.compile(r"prevent\w*|avoid\w*"), re.compile(r"\bprevention\b")),
)
# What people say, and what the article is called. Only beside a word of care: "how do I cut a film" is no wound.
CARE = re.compile(r"treat\w*|heal\w*|clean|bandage|bleed\w*|infected|deep|aid|hurts?")
SAID = {**dict.fromkeys(("cut", "cuts", "gash", "scrape", "scrapes"), "wound"), "unconscious": "unconsciousness"}
AT_ONCE = re.compile(r"\b(?:first aid|general strategy|compressions?|removal|bleeding control|emergency care)\b")
ASIDE = re.compile(r"\b(?:law|legal|epidemiology|history|etymology|culture|research|society|other animals|terminology)\b")


CAUSE = re.compile(r"\b(?:because|due to|caus(?:e|es|ed|ing)|results? (?:of|from|in)|therefore|since|so that|in order to|by means of|(?:occurs?|happens?) (?:when|as)|works? by|produced? by|made (?:by|from)|reasons?|responsible for|leads? to|thus|hence|stimulat\w+|provides?|trains?)\b", re.I)
# What people wonder about, and the article that explains it under another name.
EXPLAINED = ((("sky", "blue"), "Rayleigh scattering"), (("sunset", "red"), "Rayleigh scattering"), (("sea", "salt"), "Seawater"), (("ocean", "salt"), "Seawater"), (("volcano", "erupt"), "Stratovolcano#The processes that trigger the final eruption"), (("magnet",), "Magnetism"),
             (("moon", "shape"), "Lunar phase"), (("vaccine",), "Vaccine"), (("continent", "move"), "Plate tectonics"), (("hair", "grey"), "Greying of hair"), (("hair", "gray"), "Greying of hair"),
             (("chil", "hot"), "Capsaicin"), (("chil", "burn"), "Capsaicin"))


VERBS = frozenset("make makes made making work works working happen happens cause causes caused come comes".split())  # they stand in the question, and the answer uses others
TEARS = {"cry": r"(?:cry|cries|tears)\b", "crying": r"(?:cry|cries|tears)\b"}


def explains(text: str, looks: list[re.Pattern[str]]) -> bool:
    """Whether two sentences that follow each other speak of all this and say what it comes from."""
    said = re.split(r"(?<=[.!?])\s+|\n", text.lower())
    return any(CAUSE.search(two) and all(look.search(two) for look in looks) for two in (" ".join(said[at : at + 2]) for at in range(len(said))))


def _telling(words: list[str]) -> list[re.Pattern[str]]:
    return [re.compile(rf"\b{TEARS.get(word) or _stem(word)}") for word in words if word not in VERBS] or [re.compile(rf"\b{_stem(word)}") for word in words]


def _best(parts: Passages, terms: list[str], intro: bool, why: bool = False) -> list[tuple[int, set[str]]]:
    """The passages that say most about these words, the best first and one below each heading, and which of the words they speak of. An article that is called so begins with what it is."""
    if intro or not terms:
        return [(0, set())]
    looks = [(term, re.compile(rf"\b{_stem(term)}"), re.compile(rf"\b{re.escape(term)}\b"), [title for asked, title in HEADINGS if asked.fullmatch(term)]) for term in terms]
    care = any(HEADINGS[0][0].fullmatch(term) for term in terms)
    best: dict[str, tuple[float, int, set[str]]] = {}
    begins = None if any(DOSE.fullmatch(term) for term in terms) else parts[0][0]  # how much is safe is not a matter for an introduction
    spoken = [sum(min(len(like.findall(text.lower())), 8) for _term, like, _same, _titles in looks) for _heading, _anchors, text in parts]
    most = max(spoken)
    for number, (heading, _anchors, text) in enumerate(parts):
        inside, above, total, about = text.lower(), heading.lower(), 0.0, set()
        for term, like, same, titles in looks:
            count, over = len(like.findall(inside)), bool(like.search(above) or any(title.search(above) for title in titles))
            if count or over:
                about.add(term)
            total += 10 * bool(count or over) + 8 * over + 3 * bool(same.search(inside) or same.search(above)) + min(count, 8) * 0.5
        if about and heading == begins and number < 6:  # the beginning of an article says it in plain words, and what follows is for those who know more
            total += 0 if why and spoken[number] < 2 and most >= 4 else 10  # but one that only touches on it leaves it to the section that is about it: the purring of the cat
        total -= number * 0.02 + 14 * bool(ASIDE.search(above) and not any(term in above for term in terms))
        total += 6 * bool(care and AT_ONCE.search(above))
        total += 9 * bool(why and explains(text, _telling(terms)))
        if heading not in best or total > best[heading][0]:
            best[heading] = total, number, about
    return [(number, about) for _total, number, about in sorted(best.values(), key=lambda each: -each[0])[:2]]


class Books:
    def __init__(self, folder: Path):
        self.folder = folder

    def _index(self, slug: str) -> sqlite3.Connection:
        db = sqlite3.connect(f"{(self.folder / f'{slug}.db').as_uri()}?mode=ro", uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def slugs(self) -> list[str]:
        return sorted(each.stem for each in self.folder.glob("*.db") if each.with_suffix(".zim").is_file()) if self.folder.is_dir() else []

    def sets(self) -> list[dict[str, Any]]:
        found = []
        for slug in self.slugs():
            try:
                with closing(self._index(slug)) as db:
                    about = dict(db.execute("SELECT * FROM about").fetchone())
                    found.append({**about, "passages": db.execute("SELECT count(*) FROM docs").fetchone()[0], "mtime": 0, "credit": f"from kiwix.org, {about['release']}. The texts are under the licence of their authors, for Wikipedia and Wikivoyage CC BY-SA 4.0",
                                  "bytes": sum((self.folder / f"{slug}{ending}").stat().st_size for ending in (".db", ".zim"))})
            except (sqlite3.Error, TypeError) as exc:
                raise BookProblem(f"the library {slug} cannot be read ({exc}). Remove it and add it again: sakura reference remove {slug}") from exc
        return found

    # ---- what the owner does, never a model ----------------------------------

    def newest(self, slug: str) -> str:
        """The name of the newest file, by the list of the folder it is in."""
        folder, _, stem = OFFERED[slug][0].partition("/")
        with _get(f"{FROM}/{folder}/") as answer:
            there = re.findall(rf"\b{re.escape(stem)}_(\d{{4}}-\d{{2}}[a-z]?)\.zim\b", answer.read(20_000_000).decode("utf-8", "replace"))
        if not there:
            raise BookProblem(f"kiwix.org no longer offers {stem}")
        return f"{stem}_{max(there)}.zim"

    def add(self, slug: str, tell: Callable[[str], None] = lambda said: None) -> int:
        """Downloads the newest file, or goes on where it broke off, and makes the index. Nothing when the newest is here."""
        name = self.newest(slug)
        release = name.rpartition("_")[2].removesuffix(".zim")
        if any(each["slug"] == slug and each["release"] == release for each in self.sets()):
            return 0
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        address = f"{FROM}/{OFFERED[slug][0].partition('/')[0]}/{name}"
        with _get(f"{address}.sha256") as answer:
            wanted = answer.read(200).decode("ascii", "replace").split()[:1]
        if not wanted or not re.fullmatch(r"[0-9a-f]{64}", wanted[0]):
            raise BookProblem("kiwix.org sent no checksum")
        part = self.folder / f"{name}.part"
        for old in self.folder.glob(f"{OFFERED[slug][0].partition('/')[2]}_*.part"):
            if old != part:
                old.unlink()
        _fetch(_quickest(address), part, tell)
        with part.open("rb") as whole:
            if hashlib.file_digest(whole, "sha256").hexdigest() != wanted[0]:
                part.unlink()
                raise BookProblem(f"{name} did not come as it was published. Try again")
        return self.keep(slug, part, release, tell)

    def keep(self, slug: str, file: Path, release: str, tell: Callable[[str], None] = lambda said: None) -> int:
        """Makes the index of a file and moves both to their place. The old ones stay until then."""
        taken = {each["slug"]: each["number"] for each in self.sets()}
        number = taken.get(slug) or next(each for each in range(1, 1000) if each not in taken.values())
        new = self.folder / f"{slug}.db.new"
        new.unlink(missing_ok=True)
        try:
            with Zim(file) as book:
                count = self._write(new, book, file, (slug, number, OFFERED[slug][1] if slug in OFFERED else slug, release, datetime.now(UTC).isoformat(timespec="seconds")), tell)
        except (ZimError, sqlite3.Error) as exc:
            raise BookProblem(f"{file.name}: {exc}") from exc
        finally:
            if new.exists() and not new.stat().st_size:
                new.unlink()
        (self.folder / f"{slug}.db").unlink(missing_ok=True)
        os.replace(file, self.folder / f"{slug}.zim")
        os.replace(new, self.folder / f"{slug}.db")
        return count

    @staticmethod
    def _write(path: Path, book: Zim, file: Path, about: tuple[Any, ...], tell: Callable[[str], None]) -> int:
        docs: dict[int, int] = {}  # entry: article
        titles: list[tuple[int, str, int, int]] = []
        leads: list[tuple[str, int]] = []
        wanted: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for each in book.pages():
            if each.kind == "redirect":
                leads.append((each.title, each.to))
            else:
                docs[each.number] = doc = len(docs) + 1
                titles.append((doc, each.title, each.cluster, each.blob))
                wanted[each.cluster].append((doc, each.blob))
        if not docs:
            raise ZimError("there are no articles in it")
        if len(docs) * PARTS >= FIRST:
            raise ZimError("it has more articles than fit here")
        also: dict[int, list[str]] = defaultdict(list)
        for title, to in leads:
            if to in docs and title:
                also[docs[to]].append(title)
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        groups = sorted(wanted.items())
        work = [groups[at : at + 8] for at in range(0, len(groups), 8)]
        with closing(sqlite3.connect(path)) as db, ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 2), mp_context=get_context("spawn")) as pool:
            db.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;" + SCHEMA)
            db.executemany("INSERT INTO docs VALUES (?, ?, ?, ?)", titles)
            db.executemany("INSERT INTO names VALUES (?, ?)", ((title, doc) for doc, title, _cluster, _blob in titles))
            db.executemany("INSERT INTO names VALUES (?, ?)", ((title, doc) for doc, others in also.items() for title in others))
            for done, found in enumerate(pool.map(_read, [str(file)] * len(work), work), 1):
                db.executemany("INSERT INTO texts (rowid, title, also, body) VALUES (?, ?, ?, ?)", ((doc, titles[doc - 1][1], "\n".join(also[doc]), text) for doc, text in found))
                tell(f"{100 * done // len(work)} % of the articles read")
            db.executescript("CREATE INDEX names_name ON names (name); INSERT INTO texts (texts) VALUES ('optimize');")
            db.execute("INSERT INTO about VALUES (?, ?, ?, ?, ?)", about)
            db.commit()
            db.execute("PRAGMA synchronous = FULL")
        return len(docs)

    def remove(self, slug: str) -> bool:
        there = slug in self.slugs()
        if there:
            for ending in (".db", ".zim"):
                (self.folder / f"{slug}{ending}").unlink(missing_ok=True)
        return there

    # ---- looking up -----------------------------------------------------------

    def search(self, words: list[str], within: list[str], limit: int = 3, to_do: bool = False, why: bool = False, titles: bool = False) -> list[dict[str, Any]]:
        """The best passage of each of the best articles. `words` are those that say what is looked for. `to_do`: somebody asks what to do about it. `why`: they ask for an explanation and not for a fact."""
        found, asked = [], words
        for slug in within:
            with closing(self._index(slug)) as db, Zim(self.folder / f"{slug}.zim") as book:
                number = db.execute("SELECT number FROM about").fetchone()[0]
                if slug == "repair":
                    for each in guides.find(db, book, asked, limit):
                        found.append({"id": number * FIRST + each["doc"] * PARTS, "set": slug, "page": each["title"], "title": each["title"], "heading": "", "text": guides.pieces(each["text"])[0], "covers": each["has"], "named": True,
                                      "called": True, "whole": True, "full": each["has"] == each["of"] > 1 or each["has"] > 2})
                    continue
                words = [SAID.get(each, each) for each in asked] if slug == "medicine" and any(CARE.fullmatch(each) for each in asked) else asked
                if to_do and slug == "medicine" and not any(CARE.fullmatch(each) for each in asked):
                    words = [*words, "treat"]
                named = self._named(db, words)
                title = next((title for asked_for, title in EXPLAINED if len(asked_for) >= min(2, len(words)) and all(any(word.startswith(each) for word in words) for each in asked_for)), "") if why else ""
                title, _, words_there = title.partition("#")
                known = db.execute("SELECT doc FROM names WHERE name = ? ORDER BY doc LIMIT 1", (title,)).fetchone() if title else None
                docs = dict.fromkeys([known[0], *named] if known else named)
                for joined in () if titles else (" AND ", " OR "):  # `titles`: only small words, as in "who are they". They stand in every article, so only a title can be meant
                    if len(docs) < limit:
                        match = joined.join(f'"{word}"' for word in words)
                        rows = db.execute("SELECT rowid FROM texts WHERE texts MATCH ? ORDER BY bm25(texts, 8.0, 4.0, 1.0) LIMIT ?", (match, limit * 6)).fetchall()
                        docs.update(dict.fromkeys([row[0] for row in rows if row[0] not in docs and not self._a_list(db, row[0])][:limit]))
                for doc in list(docs)[:limit]:
                    about = db.execute("SELECT * FROM docs WHERE id = ?", (doc,)).fetchone()
                    parts = _article(book.blob(about["cluster"], about["blob"]))
                    if not parts:
                        continue
                    name = named.get(doc, ())
                    rest = [word for word in words if word not in name]
                    by_name = known is not None and doc == known[0]
                    if by_name and words_there and (at := next((at for at, each in enumerate(parts[:PARTS]) if words_there in each[2]), None)) is not None:
                        # The first words of the article do not say it, these do.
                        told = "\n".join([parts[at][2][parts[at][2].index(words_there):], *(each[2] for each in parts[at + 1 : at + 3] if each[0] == parts[at][0])])
                        found.append({"id": number * FIRST + doc * PARTS + at, "set": slug, "page": about["title"], "title": about["title"], "heading": parts[at][0], "text": told, "covers": len(words), "explains": 2, "named": True, "called": False})
                        continue
                    several = 2 if name and any(HEADINGS[0][0].fullmatch(word) for word in rest) else 1  # what to do at once stands in the introduction of one article and below a heading of another
                    for part, covered in _best(parts[:PARTS], (rest or words) if why else rest, by_name or bool(name) and not rest and not why, why)[:several]:
                        heading, _anchors, text = parts[part]
                        found.append({"id": number * FIRST + doc * PARTS + part, "set": slug, "page": about["title"], "title": about["title"], "heading": heading, "text": text, "covers": len(words) if by_name else len({*covered, *name}), "explains": 2 * by_name or int(why and explains(text, _telling(words))), "named": by_name or bool(name),
                                      "called": bool(name) and set(name) <= set(re.findall(r"\w+", about["title"].lower()))})
        return found

    @staticmethod
    def _a_list(db: sqlite3.Connection, doc: int) -> bool:
        """Pages that only list the names of other pages."""
        return db.execute("SELECT title FROM docs WHERE id = ?", (doc,)).fetchone()[0].startswith(("Category:", "Portal:", "Template:"))

    @staticmethod
    def _named(db: sqlite3.Connection, words: list[str]) -> dict[int, tuple[str, ...]]:
        """The two articles at most that the question names, and the words that do so. The rarer name first: of "side effects of ibuprofen", ibuprofen."""
        found, left = [], list(range(len(words)))
        for size in range(min(len(words), 6), 0, -1):
            for at in range(len(words) - size + 1):
                here = list(range(at, at + size))
                if not set(here) <= set(left):
                    continue
                name = words[at : at + size]
                for between in (" ", "-"):
                    if len(between.join(name)) > 2 and (row := db.execute("SELECT doc FROM names WHERE name = ? ORDER BY doc LIMIT 1", (between.join(name),)).fetchone()):
                        left = [each for each in left if each not in here]
                        often = db.execute("SELECT count(*) FROM texts WHERE texts MATCH ?", (" AND ".join(f'"{word}"' for word in name),)).fetchone()[0]
                        found.append((often, row[0], tuple(name)))
                        break
        named: dict[int, tuple[str, ...]] = {}
        for _often, doc, name in sorted(found)[:2]:
            named.setdefault(doc, name)
        return named

    def page(self, number: int, chars: int) -> dict[str, Any] | None:
        """The passage with this number and what follows it in its article."""
        for slug in self.slugs():
            with closing(self._index(slug)) as db:
                if db.execute("SELECT number FROM about").fetchone()[0] != number // FIRST:
                    continue
                about = db.execute("SELECT * FROM docs WHERE id = ?", (number % FIRST // PARTS,)).fetchone()
            if about is None:
                return None
            if slug == "repair":
                with Zim(self.folder / f"{slug}.zim") as book:
                    pieces = guides.pieces(guides.in_order(_article(book.blob(about["cluster"], about["blob"])), about["title"]))
                here = number % PARTS
                return {"set": slug, "page": about["title"], "title": about["title"], "text": pieces[here], "next": number + 1 if here + 1 < len(pieces) else None} if here < len(pieces) and pieces[here] else None
            with Zim(self.folder / f"{slug}.zim") as book:
                parts = _article(book.blob(about["cluster"], about["blob"]))
            text, last, after = "", None, None
            for part, (heading, _anchors, body) in enumerate(parts):
                if part < number % PARTS:
                    continue
                if text and len(text) + len(body) > chars and part < PARTS:
                    after = number - number % PARTS + part
                    break
                text += (f"\n## {heading}\n" if heading and heading != last else "\n") + body + "\n"
                last = heading
            return {"set": slug, "page": about["title"], "title": about["title"], "text": text.strip(), "next": after} if text else None
        return None


# ---------------------------------------------------------------------------
# the network


def _get(address: str, start: int = 0) -> Any:
    request = urllib.request.Request(address, headers={"User-Agent": "sakura-reference", **({"Range": f"bytes={start}-"} if start else {})})
    try:
        answer = open_url(request, timeout=60)
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise BookProblem(f"{address} did not come: {getattr(exc, 'reason', exc)}") from exc
    if not answer.geturl().startswith("https://"):
        answer.close()
        raise BookProblem(f"{address} led to a place without encryption")
    return answer


def _pieces(answer: Any) -> Iterator[bytes]:
    while piece := answer.read(1 << 20):
        yield piece


def _quickest(address: str, most: int = 5, seconds: float = 6.0) -> str:
    """The mirror that sends fastest just now, of those kiwix.org names itself. One of them may send thirty times as fast as the next. The checksum is still from kiwix.org."""
    try:
        with _get(f"{address}.meta4") as answer:
            named = [html.unescape(each) for each in re.findall(r"<url[^>]*>\s*(https://[^<\s]+)\s*</url>", answer.read(1_000_000).decode("utf-8", "replace"))]
    except (BookProblem, http.client.HTTPException, OSError):
        return address
    speeds = {}
    for each in [one for one in dict.fromkeys(named) if one.endswith(address.rpartition("/")[2])][:most]:
        begun, got = time.monotonic(), 0
        with suppress(BookProblem, http.client.HTTPException, OSError):
            with _get(each) as answer:
                while got < 8_000_000 and time.monotonic() - begun < seconds and (piece := answer.read(1 << 16)):
                    got += len(piece)
        if got:
            speeds[each] = got / max(time.monotonic() - begun, 0.001)
    return max(speeds, key=speeds.__getitem__) if speeds else address


def _fetch(address: str, part: Path, tell: Callable[[str], None], tries: int = 8, wait: float = 5.0) -> None:
    """The whole file. A connection that breaks off costs only a new try from there; it is given up when nothing more comes several times in a row."""
    failed = 0
    while True:
        have = before = part.stat().st_size if part.exists() else 0
        why: Exception | None = None
        try:
            with _get(address, have) as answer:
                if have and answer.status != 206:
                    have = 0
                whole = have + int(answer.headers.get("Content-Length") or 0)
                if whole > MOST_BYTES:
                    raise BookProblem(f"{address} is larger than {MOST_BYTES // 10**9} GB")
                with part.open("ab" if have else "wb") as out:
                    for piece in _pieces(answer):
                        out.write(piece)
                        have += len(piece)
                        tell(f"{have / 1e6:.0f} of {whole / 1e6:.0f} MB")
            if have >= whole:
                return
        except (BookProblem, http.client.HTTPException, OSError) as exc:
            if isinstance(exc.__cause__, urllib.error.HTTPError) and exc.__cause__.code == 416:  # all of it is there
                return
            why = exc
        failed = 0 if have > before else failed + 1
        if failed >= tries:
            raise BookProblem(f"the connection broke off at {have / 1e6:.0f} MB. The same command goes on from there") from why
        time.sleep(wait * failed)
