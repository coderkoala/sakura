"""Looking things up on the web, for a model whose own knowledge is old: `web.search` and `web.read`.

The rules are in docs/rebuild/SPEC-web.md. In short: off until the owner turns it on. Searches go to the owner's own SearXNG
on this computer. A page can tell a model to send something out, and an address or a search can carry anything. So a model
never makes up an address, and a search with words from notes, files or this computer needs the user's approval.

`WebAccess` is the owner's permission and the search service. What one question may read, has read and may still do is in
its `Lookups`, which no other question shares.
"""

import json
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable
from urllib.parse import urlencode, urlsplit

from .capabilities import ArgSpec, Capability, CapabilityContext
from .config import Config
from .context import chars_for_tokens
from .net import open_url
from .privacy import redact_secrets
from .proc import CancelToken
from .verify import VerificationResult
from .words import WEATHER
from .webpage import (
    PAGE_TIMEOUT_S,
    Document,
    Resolve,
    WebError,
    addresses_in,
    names_site,
    normalize,
    passages,
    public_addresses,
    read_page,
    site_of,
    squash,
    terms,
)

SEARCH_ID, READ_ID = "web.search", "web.read"
LOOKUP_IDS = frozenset({SEARCH_ID, READ_ID})
LOOKUPS = 6  # for one question
SEARCH_TIMEOUT_S = 15.0
WAIT_FOR_PAGES_S = 5.0  # a search does not wait longer than this for the pages it found
LISTED = 5  # pages one search shows
ABOUT_PREVIEWS = "what the search service says about a page that was not opened, so not checked"
PER_SITE = 2  # of them from the same site, at most
READ_AT_ONCE = 4  # and how many of them it opens, to use the first READ_ENOUGH that answer
READ_ENOUGH = 3
SEARCH_TOKENS = 1500
READ_TOKENS = 1800
SNIPPET_CHARS = 260
# Nothing to read there without scripts or an account.
NO_TEXT_SITES = (
    ".facebook.com", ".instagram.com", ".tiktok.com", ".youtube.com", ".youtu.be", ".x.com", ".twitter.com", ".pinterest.com",
    ".linkedin.com", ".gettyimages.com", ".shutterstock.com",
)
LITTLE_WORDS = frozenset("a an and at by for from in is of on the to".split())  # the same search with or without them
# Words that say nothing about anybody. Any other word from a note, a file or this computer is somebody's.
COMMON = frozenset(terms("""
a able about above across act add after again against age ago all almost along already also although always am among an and
another answer any anyone anything app are area around as ask at available away back bad be became because become been before
began begin behind being best better between big both bring build but buy by call called came can cannot case cause change
check city clear close come common company compare computer cost could country current currently data date day days december
detail did difference different do does doing done down during each early easy either end english enough even ever every
everything example explain fact far fast february few file find first follow for form found free friday from full general get
give go going good got great group guide had half happen hard has have having he head help her here high him his history home
hour house how however i idea if important in include information inside install instead into is it its january july june just
keep kind know language large last late later latest learn least leave left less let life like limit line linux list little
live local long look lot low made mail main make man many march may me mean meaning method might minute monday money month
more most move much must my name near need never new news next night no not note november now number october of off official
often old on once one online only open option or order other our out over own page part pay people per person phone place plan
play please point possible power present price problem program project public put question quick quickly quite rather read real
really reason recent recently release released report result right run same saturday save saw say search second see seem send
september service set several she should show side simple since site size small so software some something soon sort source
start state step still stop such summer sunday support sure system take talk tell test text than thank that the their them
then there these they thing think this those though thought thursday through time to today together tomorrow too top total
try tuesday turn two type under until up update updated us use used user using usually value version very want was watch way
we web website wednesday week well went were what when where whether which while who whole whose why wifi will window winter
with within without word work world would write year yes yesterday yet you young your
"""))


@dataclass
class Found:
    """A page a search found or somebody named. Its number stays the same for the whole conversation."""

    number: int
    url: str
    title: str = ""
    opened: bool = False  # Sakura has read the page itself, not only what the search service says about it

    def to_dict(self) -> dict[str, Any]:
        return {"n": self.number, "url": self.url, "title": self.title, **({} if self.opened else {"unopened": True})}


class WebAccess:
    """The owner's permission to look things up, and the search service on this computer."""

    def __init__(self, config: Config, *, resolve: Resolve = public_addresses):
        self.mode = config.web_mode
        self.search_url = config.web_search_url
        self.resolve = resolve

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def ask_service(self, params: dict[str, str]) -> dict[str, Any]:
        request = urllib.request.Request(f"{self.search_url}/search?{urlencode(params)}", headers={"Accept": "application/json"})
        try:
            with open_url(request, timeout=SEARCH_TIMEOUT_S) as response:
                data = json.loads(response.read(8_000_000))
        except urllib.error.HTTPError as exc:
            hint = " (it must allow format=json)" if exc.code == 403 else ""
            raise WebError(f"the search service at {self.search_url} answered with error {exc.code}{hint}") from exc
        except (OSError, ValueError) as exc:
            raise WebError(f"the search service at {self.search_url} does not answer, so nothing on the web can be looked up") from exc
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise WebError(f"the search service at {self.search_url} sent something that is not a list of results")
        return data

    def problem(self) -> str:
        """Why a search would fail right now, or nothing. Asks only the service on this computer."""
        try:
            request = urllib.request.Request(f"{self.search_url}/config", headers={"Accept": "application/json"})
            with open_url(request, timeout=3.0) as response:
                json.loads(response.read(8_000_000))
        except (OSError, ValueError):
            return f"no search service answers at {self.search_url}"
        return ""


def _values(data: Any) -> Iterable[str]:
    """The text in a result, without the names of its fields."""
    if isinstance(data, dict):
        for value in data.values():
            yield from _values(value)
    elif isinstance(data, (list, tuple)):
        for value in data:
            yield from _values(value)
    elif data is not None and not isinstance(data, bool):
        yield str(data)


class Lookups:
    """The web for one question: which pages may be read, under which numbers, what was read, and what the limits leave.

    Made anew for every question from the saved conversation, so two questions never share anything. Its own pages are
    fetched by several threads at once, which is what the lock is for.
    """

    def __init__(self, web: WebAccess, *, saved: bool = False, allowed: bool = False):
        self.web = web
        self.saved = saved  # part of a conversation that goes on, so an approval can hold for the rest of it
        self.allowed = allowed  # the user approved looking things up in this conversation
        # For the browser window (browser.py), where the same rule says which addresses a model may open.
        self.window_allowed = False  # the user approved looking at pages there in this conversation
        self.visited: set[str] = set()  # pages the window has shown for this question
        self.browsed = 0  # steps taken there
        self.pages: list[Found] = []
        self.shown: list[int] = []  # the numbers of the pages that text was taken from
        self._heard = ""  # what the user typed in this conversation
        self._typed: set[str] = set()  # the addresses in it
        self._private: dict[str, set[str]] = {}  # words from notes, files and this computer, and where each was seen
        self._exchanged: dict[str, set[str]] = {}  # words that an MCP server said or was sent
        self._documents: dict[str, Document] = {}
        self._snippets: dict[str, str] = {}  # what the search service said about a page, squashed
        self.came_from: set[str] = set()  # what else than the web was used to answer: the name of an MCP server, or "" for this computer
        self._saved: dict[int, dict[str, Any]] = {}  # the pages of earlier questions, as they are in the conversation
        self._done: set[Any] = set()
        self._lock = threading.Lock()

    # ---- what the user said, and what is theirs ----------------------------

    def hear(self, text: str) -> None:
        """The user typed this."""
        self._heard += " \n" + text
        self._typed.update(addresses_in(text))

    def hide(self, data: Any, origin: str = "", known: Iterable[str] = ()) -> None:
        """This came from a note, a file or this computer. Its words do not leave without the user's approval, except to where they came from."""
        for text in _values(data):
            for term in set(terms(text)).difference(known):
                self._private.setdefault(term, set()).add(origin)

    def took(self, data: Any, origin: str, args: dict[str, Any]) -> None:
        """A result that the answer is made from, and that is not from the web. Many repeat what they were asked, and those words tell nothing about here.
        If the model had them from here, they were hidden when it read them."""
        sent = {term for text in _values(args) for term in terms(text)}
        self.hide(data, origin, sent)
        self.came_from.add(origin)
        if origin:
            for word in sent.union(*(terms(text) for text in _values(data))):
                self._exchanged.setdefault(word, set()).add(origin)

    def known_to(self, answer: str) -> dict[str, list[str]]:
        """The words of an answer that are known from one server and from nowhere else, by server. An answer may come from several places, and what is in it
        is not to leave later in the conversation. But these are no secret to that server."""
        found: dict[str, list[str]] = {}
        for word in dict.fromkeys(terms(answer)):
            servers = self._exchanged.get(word, set())
            if len(servers) == 1 and self._private.get(word, servers) <= servers:
                found.setdefault(min(servers), []).append(word)
        return found

    def private_words(self, query: str, to: str = "") -> list[str]:
        """The words of a request that are from here and that the user did not type."""
        years = {str(datetime.now().year + offset) for offset in (-1, 0, 1)}
        free, known_there = COMMON | years | set(terms(self._heard)), {to} if to else set()
        return [
            word for word in dict.fromkeys(terms(query))
            if self._private.get(word, set()) - known_there and word not in free and not (word.isdigit() and len(word) < 3)
        ]

    # ---- pages and their numbers --------------------------------------------

    def restore(self, pages: Iterable[dict[str, Any]]) -> None:
        """Pages that got their numbers earlier in this conversation."""
        for page in pages:
            while len(self.pages) < page["n"]:
                self.pages.append(Found(len(self.pages) + 1, ""))
            self.pages[page["n"] - 1] = Found(page["n"], page["url"], page.get("title") or "", not page.get("unopened"))
        self._saved = {page.number: page.to_dict() for page in self.pages}

    @property
    def new_pages(self) -> list[dict[str, Any]]:
        """The pages that got their number now, or were opened now, to be saved with the answer."""
        return [page.to_dict() for page in self.pages if page.to_dict() != self._saved.get(page.number)]

    def number(self, url: str, title: str = "") -> Found:
        page = next((page for page in self.pages if page.url == url), None)
        if page is None:
            page = Found(len(self.pages) + 1, url, title)
            self.pages.append(page)
        page.title = page.title or title
        return page

    def may_open(self, url: str) -> bool:
        """Whether a model may go to this address: it was found or shown, the user typed it, or it is the front page of a site they named.

        Nothing more of a named site, since the rest of an address can carry something out.
        """
        if url in self._typed or url in self.visited or any(page.url == url for page in self.pages):
            return True
        parts = urlsplit(url)
        return parts.path in ("", "/") and not parts.query and names_site(self._heard, parts.hostname or "")

    def address(self, page: str) -> str:
        """What a number or an address stands for. Says nothing about whether it may be read."""
        text = page.strip().strip("[]")
        if not text.isdigit():
            return normalize(text)
        if 1 <= int(text) <= len(self.pages) and self.pages[int(text) - 1].url:
            return self.pages[int(text) - 1].url
        raise WebError(f"there is no page number {text}: search first")

    def find(self, page: str, *, by_model: bool) -> Found:
        """The page to read. From here on it has a number, which is why only a page that may be read gets here."""
        url = self.address(page)
        if by_model and not self.may_open(url):
            raise WebError(
                f"{site_of(url)} did not come from a search and the user did not name it. Search with {SEARCH_ID}, "
                "or ask the user for the address"
            )
        return self.number(url)

    # ---- looking up -----------------------------------------------------------

    def _spend(self, what: Any) -> None:
        if what in self._done:
            raise WebError("this was already looked up for this question. Use the result above, or look for something else")
        if len(self._done) >= LOOKUPS:
            raise WebError(f"{LOOKUPS} lookups are the limit for one question. Answer with what is there, and say what is missing")
        self._done.add(what)

    def _open(self, urls: list[str], enough: int, wait_s: float, cancel: CancelToken) -> dict[str, Document | WebError]:
        """Open several pages at once and take those that answer first."""
        done = {url: self._documents[url] for url in urls if url in self._documents}
        came = threading.Semaphore(0)

        def read(url: str) -> None:
            try:
                result: Document | WebError = read_page(url, self.web.resolve)
                if sum(map(len, result.blocks)) < 80:
                    result = WebError(f"{site_of(url)} shows no text without running its scripts")
            except WebError as exc:
                result = exc
            except Exception as exc:  # a page must not be able to stop Sakura
                result = WebError(f"{site_of(url)} sent something that could not be read: {type(exc).__name__}")
            with self._lock:
                done[url] = result
            came.release()

        wanted = [url for url in urls if url not in done]
        for url in wanted:
            threading.Thread(target=read, args=(url,), daemon=True).start()
        deadline, waiting = time.monotonic() + wait_s, len(wanted)
        while waiting and time.monotonic() < deadline and not cancel.is_cancelled():
            with self._lock:
                if sum(isinstance(result, Document) for result in done.values()) >= enough:
                    break
            waiting -= came.acquire(timeout=0.05)
        with self._lock:
            results = dict(done)
        self._documents.update({url: result for url, result in results.items() if isinstance(result, Document)})
        return results

    def search(self, query: str, recent: str, cancel: CancelToken) -> dict[str, Any]:
        if redact_secrets(query)[1]:
            raise WebError("this search holds something that looks like a password or a key, so it was not sent")
        self._spend((SEARCH_ID, frozenset(terms(query)) - LITTLE_WORDS, recent))
        data = self.web.ask_service({"q": query, "format": "json", **({"time_range": recent} if recent else {})})
        items: dict[str, dict[str, Any]] = {}
        sites: Counter[str] = Counter()
        for item in data["results"]:
            try:
                url = normalize(str(item.get("url") or ""))
            except (WebError, AttributeError):
                continue
            site = site_of(url)
            if url in items or sites[site] == PER_SITE or f".{site}".endswith(NO_TEXT_SITES):
                continue
            items[url] = item
            sites[site] += 1
            if len(items) == LISTED:
                break
        if not items:
            raise WebError(f"nothing was found for {query!r}")
        opened = self._open(list(items)[:READ_AT_ONCE], READ_ENOUGH, WAIT_FOR_PAGES_S, cancel)
        documents = {url: result for url, result in opened.items() if isinstance(result, Document)}
        room = SEARCH_TOKENS - 70 * len(items)
        share = room * 3 // 4 // max(1, min(READ_ENOUGH, len(documents)))
        results = []
        for url, item in items.items():
            document, text = documents.get(url), ""
            said = " ".join(re.sub(r"\s?\[(?:\d+|[a-z])\]", "", str(item.get("content") or "")).split())
            self._snippets[url] = squash(said)
            said = said[: chars_for_tokens(said, room // 4 // len(items) + 20)][:SNIPPET_CHARS]
            if document is not None:
                try:
                    text = document.confirmed(passages(document, query, share))
                    # What the service quotes is close to the question. It is only used where the page says it too.
                    text = "\n".join([part for part in re.split(r"\s*(?:\.\.\.|…)\s*", said) if squash(part) and document.has(part)] + [text])
                except WebError:
                    document = None
                    documents.pop(url)
            page = self.number(url, " ".join(str(item.get("title") or "").split())[:140])
            if document is not None:
                page.title, page.opened = document.title or page.title, True
            day = re.match(r"\d{4}-\d{2}-\d{2}", str(item.get("publishedDate") or ""))
            guess = {"published, says the search" if document else "published": day.group() if day else ""}
            results.append({
                "n": page.number,
                "title": page.title,
                "url": url,
                **((document.dates if document else {}) or guess),
                **({"text": text} if document else {"preview": said}),
            })
        # Pages that were opened first: they say most.
        results.sort(key=lambda result: result["url"] not in documents)
        self.shown += [result["n"] for result in results][: len(documents) or None]
        return {
            "_fetched": [document.record for document in documents.values()],
            "query": query,
            "pages": [{key: value for key, value in result.items() if value} for result in results],
            "pages_read": len(documents),
            **({"about previews": ABOUT_PREVIEWS} if any(result.get("preview") for result in results) else {}),
        }

    def read(self, page: str, looking_for: str, part: int, cancel: CancelToken, *, by_model: bool) -> dict[str, Any]:
        found = self.find(page, by_model=by_model)
        self._spend((READ_ID, found.url, frozenset(terms(looking_for)) - LITTLE_WORDS, part))
        document = self._open([found.url], 1, PAGE_TIMEOUT_S, cancel).get(found.url)
        if not isinstance(document, Document):
            raise document or WebError(f"{site_of(found.url)} did not answer in time")
        found.title, found.opened = document.title or found.title, True
        output: dict[str, Any] = {
            "_fetched": [document.record],
            "n": found.number, "title": document.title or found.title, "url": document.url, **document.dates,
        }
        self.shown.append(found.number)
        if looking_for:
            return {**output, "text": document.confirmed(passages(document, looking_for, READ_TOKENS))}
        whole = "\n".join(document.blocks)
        parts = []
        while whole:
            size = chars_for_tokens(whole[: READ_TOKENS * 3 + 1], READ_TOKENS)  # a token is at most three characters
            cut = size if size == len(whole) else max(whole.rfind("\n", 0, size), size // 2)
            parts.append(whole[:cut].strip())
            whole = whole[cut:].strip()
        if part > len(parts):
            raise WebError(f"this page has only {len(parts)} part{'s' if len(parts) > 1 else ''}")
        return {**output, **({"part": part, "parts": len(parts)} if len(parts) > 1 else {}), "text": document.confirmed(parts[part - 1])}

    def check(self, output: dict[str, Any]) -> VerificationResult:
        """Whether every line of a result stands on the page it is said to be from, as that page arrived."""
        results = output["pages"] if "pages" in output else [output]
        for result in results:
            if not 1 <= result["n"] <= len(self.pages):
                return VerificationResult(False, f"there is no page number {result['n']}")
            url = self.pages[result["n"] - 1].url
            document, snippet = self._documents.get(url), self._snippets.get(url, "")
            if result["url"] not in (url, document.url if document else url):
                return VerificationResult(False, f"page {result['n']} is another page than the one that was read")
            for line in result.get("text", "").split("\n") if "text" in result else ():
                if not (document and document.has(line)):
                    return VerificationResult(False, f"{site_of(url)}: a line does not stand on the page as it arrived: {line[:80]!r}")
            if squash(result.get("preview", "")) not in snippet:
                return VerificationResult(False, f"{site_of(url)}: that is not what the search service says about it")
        if "pages" in output:
            unread = len(results) - output["pages_read"]
            return VerificationResult(bool(results), f"{len(results)} pages found, {output['pages_read']} opened"
                                      + (f". Of the other {unread} only the search service's words are shown, which nobody has checked" if unread else ""))
        return VerificationResult(bool(output["text"]), f"read {site_of(output['url'])}")

    def not_on_page(self, answer: str) -> list[str]:
        """The numbers in an answer that do not stand on the page which their sentence names. The model converted, worked out or remembered them.

        Left out are small ones, which a page may write as words, those of the user, of this computer and of today, and sentences that name a page which
        was not opened: that is said next to its address.
        """
        today, plain, found = datetime.now(), {}, []
        known = {in_digits(number) for number in NUMBER.findall(self._heard)} | {str(today.year), str(today.day)}
        for sentence in re.split(r"(?<=[.!?।])\s+|\n", re.sub(r"https?://\S+", " ", _prose(answer))):
            pages = [int(number) for group in REFERENCE.findall(sentence) for number in group.split(",")]
            texts = [self.text_of(number) if 0 < number <= len(self.pages) else "" for number in pages]
            if not texts or not all(texts):
                continue
            for number in NUMBER.findall(REFERENCE.sub(" ", sentence)):
                digits = in_digits(number)
                if len(digits) < 2 or int(digits) <= 12 or digits in known or all(part in self._private for part in terms(number)):
                    continue
                for page, text in zip(pages, texts):
                    if page not in plain:
                        plain[page] = text.translate(DIGITS)
                    if digits in plain[page]:
                        break
                else:
                    found.append(number)
        return list(dict.fromkeys(found))

    def text_of(self, number: int) -> str:
        """The letters and digits of a page as it arrived, for measuring whether an answer can be found there."""
        url = self.pages[number - 1].url
        original = self._documents[url].original if url in self._documents else None
        return original.letters if original else ""


class _Digits(dict):
    """The digits of every script as 0 to 9, for `str.translate`: a Nepali page may write २०० for 200."""

    def __missing__(self, code: int) -> int | str:
        value = unicodedata.decimal(chr(code), None)
        self[code] = code if value is None else str(value)
        return self[code]


DIGITS = _Digits()
NUMBER = re.compile(r"\d[\d.,]*\d|\d")
REFERENCE = re.compile(r"(?<!\w)\[(\d+(?:\s*,\s*\d+)*)\]")


def in_digits(number: str) -> str:
    """1,899.50 and १८९९.५० as 189950, which is how a page is compared."""
    return re.sub(r"[.,]", "", number).translate(DIGITS).lstrip("0")


def _prose(answer: str) -> str:
    return re.sub(r"```.*?(?:```|$)|`[^`\n]*`", "", answer, flags=re.S)  # a[1] in code is not a reference


def doubts(numbers: list[str]) -> str:
    """What the user is told about the numbers that `not_on_page` found."""
    if not numbers:
        return ""
    more = f" and {len(numbers) - 12} more" if len(numbers) > 12 else ""
    return f"Not on the page that is named next to it: {', '.join(numbers[:12])}{more}. The model converted, worked out or remembered this."


def cited(answer: str, pages: Iterable[Found], shown: Iterable[int]) -> list[dict[str, Any]]:
    """The pages an answer refers to, as [1]. When it names none, those it was given."""
    known = {page.number: page for page in pages if page.url}
    numbers = [int(number) for group in REFERENCE.findall(_prose(answer)) for number in group.split(",")]
    wanted = [number for number in numbers if number in known] or list(shown)
    return [known[number].to_dict() for number in dict.fromkeys(wanted) if number in known]


# What the world changes: who holds an office, what something costs, what is new.
CHANGES = re.compile(
    r"\b(?:who(?:'s| is|se| are)\b.{0,60}\b(?:president|minister|pm|chancellor|ceo|cto|chief executive|chair\w*|head|mayor|governor|king|queen|pope|"
    r"champions?|leader|owner|coach|captain|speaker)|"
    r"(?:the )?(?:current|present|new|latest|newest|incumbent) (?:prime minister|president|pm|ceo|king|queen|pope|government|version|release|model|price)|"
    r"(?:pm|president|prime minister|chancellor|ceo|mayor|governor|population) of|"
    r"who (?:won|runs|leads|owns)|(?:latest|newest) (?:stable )?\w+ (?:version|release|model|phone|news)|latest news|headlines|"
    r"(?:price|cost|value) of|how much (?:is|are|does|do)\b.{0,60}\b(?:cost|worth|now|today)|exchange rate|stock price|share price|"
    + WEATHER + r"|forecast|(?:just|yet|been|already) released|release date|out yet|still (?:alive|open|supported|maintained|available|the))\b", re.I
)
UNSURE = re.compile(
    r"\b((?:my|training|own) (?:knowledge|training|data)|knowledge cut-?off|as of my|(?:can't|cannot|can not|couldn't|could not) (?:verify|check|confirm)|"
    r"may (?:have changed|be out ?dated|be out of date)|real-?time|up-to-date information)\b", re.I
)


# Something to be made, not something to be known: "draw the president of China as a bear".
MAKES = re.compile(
    r"\s*(?:(?:hey |ok )?sakura,? )?(?:please |(?:can|could|would) you (?:please )?|i (?:want|need|would like|'d like) (?:you to )?)?(?:"
    r"(?:draw|paint|sketch|illustrate)\b|"
    r"(?:(?:make|create|generate|design|do) (?:me |us )?)?(?:an?|another|some|the|one) (?:[\w-]+ ){0,4}?(?:pictures?|images?|photos?|drawings?|paintings?|posters?|cartoons?|caricatures?|comics?|illustrations?|logos?|wallpapers?|memes?) (?:of|with|where|showing|for|about|in|that)\b|"
    r"(?:write|make up|invent|compose|tell) (?:me |us )?(?:an?|another|some) (?:[\w-]+ ){0,3}?(?:poems?|stor(?:y|ies)|songs?|jokes?|limericks?|satires?|sketch|parod(?:y|ies)|haikus?)\b)", re.I)


# Somebody tells what they did, and asks nothing: "I bought the latest model for 900".
TELLS = re.compile(r"\s*(?:(?:i|we)(?:'ve| have)? (?:just )?(?:bought|started|paid|spent|finished|made|built|sold|got|used|fixed)\b|(?:note|remember|write down|log)\b)(?!.*\?)", re.I)


def may_be_outdated(question: str, answer: str = "") -> bool:
    """Whether an answer given from memory needs a warning. The user is told so by Sakura, whatever the model says."""
    if MAKES.match(question) or not answer and TELLS.match(question):
        return False
    if (years := re.findall(r"\b(?:19|20)\d\d\b", question)) and max(map(int, years)) <= date.today().year - 3 and re.search(r"\bwho won\b", question, re.I):
        return bool(UNSURE.search(answer))  # who won in a year long gone does not change any more
    return bool(CHANGES.search(question) or UNSURE.search(answer))


def search_words(question: str) -> str:
    """The words to search for when the web is off: the question without politeness or punctuation."""
    text = " ".join(str(question).strip().strip("\"'").split())
    polite = re.match(
        r"(?:please|can you|could you|would you|tell me|i want to know|do you know|i wonder)[,:]?\s+",
        text,
        flags=re.I,
    )
    if polite:
        text = text[polite.end():].lstrip()
    text = re.sub(r"[?!.]+\s*$", "", text).strip().strip("\"'")
    return text[:300].rstrip()


def month_name(month: str) -> str:
    """October 2025, for 2025-10."""
    return datetime.strptime(month, "%Y-%m").strftime("%B %Y")


# ---------------------------------------------------------------------------
# capabilities


def web_capabilities(web: WebAccess) -> list[Capability]:
    def lookups(ctx: CapabilityContext) -> Lookups:
        """Those of the question that is being answered. The user's own command gets new ones."""
        if ctx.web is None:
            ctx.web = Lookups(web)
        return ctx.web

    def terms_of_approval(ctx: CapabilityContext, private: list[str]) -> dict[str, Any]:
        """What else the user agrees to. `scope` is what makes an approval count for the rest of a conversation."""
        if private:
            return {"not typed by you": ", ".join(private)}
        if web.mode == "ask" and ctx.web is not None and ctx.web.saved:
            return {"scope": "conversation", "afterwards": "Sakura looks things up in this conversation without asking again"}
        return {}

    def search_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        return {
            "effect": f"search the web for {args['query']!r} and open the best pages",
            "mutates": False, "on": "the web",
            "leaves this computer": f"these words, through {web.search_url} to search engines",
            **terms_of_approval(ctx, ctx.web.private_words(args["query"]) if ctx.web is not None else []),
        }

    def read_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        address = (ctx.web or Lookups(web)).address(args["page"])
        return {"effect": f"fetch {address}", "mutates": False, "on": "the web", **terms_of_approval(ctx, [])}

    return [
        Capability(
            id=SEARCH_ID,
            description="Search the web and read the best pages",
            args={
                "query": ArgSpec("str", "What to search for, as few words as needed. Never private details", required=True, pattern=r".{2,300}"),
                "recent": ArgSpec("str", "Only pages from this last period, for news", choices=("day", "week", "month", "year")),
            },
            risk=frozenset({"external"}),
            permission="web.read",
            idempotency="changes nothing; safe to retry",
            rollback="none; what was searched for cannot be taken back",
            preview_fn=search_preview,
            run_fn=lambda ctx, args: lookups(ctx).search(args["query"], args.get("recent") or "", ctx.cancel_token),
            verify_fn=lambda ctx, args, output: lookups(ctx).check(output),
            timeout_s=30.0,
        ),
        Capability(
            id=READ_ID,
            description="Read one web page",
            args={
                "page": ArgSpec("str", "The number of a page from a search, or an address the user gave", required=True, pattern=r"\S{1,2000}"),
                "looking_for": ArgSpec("str", "Show only the parts about this", pattern=r".{0,200}"),
                "part": ArgSpec("int", "Which part of a long page", default=1, min_value=1, max_value=200),
            },
            risk=frozenset({"external"}),
            permission="web.read",
            idempotency="changes nothing; safe to retry",
            rollback="none; the site has seen the visit",
            preview_fn=read_preview,
            run_fn=lambda ctx, args: lookups(ctx).read(
                args["page"], args.get("looking_for") or "", args["part"], ctx.cancel_token, by_model=ctx.actor == "model"
            ),
            verify_fn=lambda ctx, args, output: lookups(ctx).check(output),
            timeout_s=20.0,
        ),
    ]
