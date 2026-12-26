"""One page of the web: a safe address, one honest GET, and the text a visitor would see.

Sakura fetches pages itself, without cookies or an account and under its own name. What a site refuses stays refused.
Every address on the way has to be public, and the connection goes to the very address that was checked.

The page's letters and digits are kept as they arrived. `Document.has` compares with those, so a mistake of the parser
below, or a line that a model was shown but that never stood on the page, does not pass unnoticed.
"""

import hashlib
import html
import http.client
import ipaddress
import math
import re
import socket
import ssl
import threading
import time
import zlib
from bisect import bisect_right
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from html.parser import HTMLParser
from itertools import accumulate
from typing import Any, Callable, Iterable
from urllib.parse import quote, urljoin, urlsplit

from . import __version__
from .capabilities import CapabilityError
from .context import chars_for_tokens, estimate_tokens
from .db import utc_now

USER_AGENT = f"Sakura/{__version__} (personal assistant, reading a page for its user)"
PAGE_TIMEOUT_S = 8.0
MAX_BYTES = 2_500_000
MAX_REDIRECTS = 5
MAX_GAP = 300  # letters of an element that a line may lack, such as a footnote
TAG = "\x00"
REFUSALS = {401, 402, 403, 407, 429, 451}
CHALLENGE = re.compile(
    r"just a moment|attention required|access denied|are you a (?:robot|human)|verify(?:ing)? (?:that )?you are (?:a )?human|"
    r"request blocked|security check|enable javascript and cookies", re.I
)
ADDRESS = re.compile(r"(?i)\bhttps?://[^\s<>\"'`]+|(?<![@\w.-])(?:[a-z0-9-]+\.)+[a-z]{2,24}\b(?:/[^\s<>\"'`]*)?")
# Second-level names that belong to a country's registry, not to a site: gov.np, co.uk.
REGISTRY_LABELS = frozenset("ac co com edu go gob gouv gov govt ltd mil ne net nic or org plc sch".split())

Resolve = Callable[[str, int], list[tuple[str, int]]]


class WebError(CapabilityError):
    """Why something could not be searched or read, in words for the user."""


class SiteRefused(WebError):
    pass


# ---------------------------------------------------------------------------
# addresses


def normalize(address: str) -> str:
    """One form for each address: https unless http was asked for, plain ASCII, no fragment."""
    text = address.strip()
    if not re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", text) or re.match(r"[^/:]+:\d+(/|$)", text):
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError) as exc:
        raise WebError(f"{address!r} is not a web address") from exc
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise WebError(f"{address!r} is not a web address: only http and https pages can be read")
    if parts.username is not None or parts.password is not None:
        raise WebError("an address with a user name or password in it is not read")
    if port not in (None, 80, 443):
        raise WebError(f"port {port} is not a normal web port: only public pages can be read")
    if ":" in host or re.fullmatch(r"0x[0-9a-f]*|\d+", host.rsplit(".", 1)[-1]):  # 127.1 and 0x7f000001 are addresses too
        raise WebError(f"{address!r} is a number: only sites with a name can be read")
    path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=~")
    query = "?" + quote(parts.query, safe="/%:@!$&'()*+,;=~?") if parts.query else ""
    return f"{parts.scheme.lower()}://{host}{path}{query}"


def site_of(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def addresses_in(text: str) -> list[str]:
    """The web addresses in something the user typed."""
    found = []
    for match in ADDRESS.findall(text):
        try:
            found.append(normalize(match.rstrip(".,;:!?)]}*_")))
        except WebError:
            continue
    return found


def site_label(host: str) -> str:
    """The part of a host that names the site: `python` in docs.python.org, `nrb` in www.nrb.org.np."""
    labels = host.lower().split(".")[:-1] or [host.lower()]
    while len(labels) > 1 and labels[-1] in REGISTRY_LABELS:
        labels.pop()
    return labels[-1]


def names_site(text: str, host: str) -> bool:
    """Whether the user's words name this site: "the kathmandu post" names kathmandupost.com."""
    label = site_label(host).replace("-", "")
    words = re.findall(r"[a-z0-9]+", text.lower())
    if len(label) < 4:
        return label in words
    return any(
        "".join(words[start:end]) == label
        for start in range(len(words)) for end in range(start + 1, min(start + 5, len(words) + 1))
    )


def is_public(address: str) -> bool:
    """Whether an IP address is out on the internet, not on this computer or its networks."""
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        inner = ip.ipv4_mapped or ip.sixtofour
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if ip.teredo:
            return False
        if inner is not None:
            ip = inner
    return ip.is_global and not ip.is_multicast


def public_addresses(host: str, port: int) -> list[tuple[str, int]]:
    """Where to connect for `host`. One private address among them is enough to refuse: a name can be made to point here."""
    try:
        found = [info[4][0] for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError) as exc:
        raise WebError(f"{host} was not found") from exc
    if not found or not all(is_public(address) for address in found):
        raise WebError(f"{host} is on this computer or its own network: only public pages can be read")
    return [(address, port) for address in dict.fromkeys(found)]


# ---------------------------------------------------------------------------
# fetching


@dataclass
class Document:
    """A page's text, and what is needed to prove later where it came from."""

    url: str  # where it came from in the end, after redirects
    title: str
    blocks: list[str]
    updated: str = ""  # YYYY-MM-DD, when the page says so
    published: str = ""
    asked: str = ""  # the address that was asked for
    size: int = 0
    sha256: str = ""
    at: str = ""
    original: "Original | None" = None

    def has(self, line: str) -> bool:
        """Whether this stands on the page as it arrived."""
        return self.original is not None and self.original.has(line)

    def confirmed(self, text: str) -> str:
        """The lines of `text` that stand on the page as it arrived. A page where many do not was not understood."""
        lines = text.split("\n")
        kept = [line for line in lines if self.has(line)]
        if len(kept) < len(lines) * 0.7:
            raise WebError(f"the text of {site_of(self.url)} could not be made out")
        return "\n".join(kept)

    @property
    def record(self) -> dict[str, Any]:
        """For the log."""
        return {"asked": self.asked, "url": self.url, "at": self.at, "bytes": self.size, "sha256": self.sha256}

    @property
    def dates(self) -> dict[str, str]:
        """What the page says about its age, unless its text is about this year: a table of today's rates may have been
        "updated" years ago."""
        year = str(datetime.now().year)
        for name, day in (("updated", self.updated), ("published", self.published)):
            if day:
                old = int(day[:4]) < int(year) - 1 and any(year in block for block in self.blocks)
                return {} if old else {name: day}
        return {}


def squash(text: str) -> str:
    """Only letters and digits, so that markup, spaces and punctuation make no difference."""
    return re.sub(r"[\W_]+", "", text).casefold()


class Original:
    """A page as it arrived, as letters and digits, made without the parser that it is there to check.

    What a reader is shown may lack whole elements of a page, such as a footnote. So a line stands on the page when its
    letters follow each other there, except for short gaps that begin and end at a tag. A sentence put together from two
    others does not pass.
    """

    def __init__(self, kind: str, text: str):
        if "ml" in kind:
            text = re.sub(r"<(?:style|script)\b[^<>]*>[^<]*", "", text, flags=re.I)
            text = html.unescape(re.sub(r"<[^<>]*>", TAG, text))
        parts = re.sub(rf"[^\w{TAG}]+|_", "", text).casefold().split(TAG)
        self.letters = "".join(parts)
        self.tags = sorted(set(accumulate(map(len, parts))))  # where there is a tag between two letters

    def has(self, line: str) -> bool:
        wanted = squash(line)
        if wanted in self.letters:
            return True
        start = -1
        while (start := self.letters.find(wanted[:4], start + 1)) >= 0:
            if self._goes_on(wanted, start):
                return True
        return any(  # fewer than four letters before the first gap
            self.letters[tag - size : tag] == wanted[:size] and self._goes_on(wanted, tag - size)
            for size in (1, 2, 3) for tag in self.tags if tag >= size
        )

    def _goes_on(self, wanted: str, start: int) -> bool:
        todo, seen = [(0, start)], set()  # how much of the line was found, and where on the page the rest should be
        while todo:
            done, at = place = todo.pop()
            if place in seen:
                continue
            seen.add(place)
            same = 0
            while done + same < len(wanted) and self.letters[at + same : at + same + 1] == wanted[done + same]:
                same += 1
            if done + same == len(wanted):
                return True
            last = bisect_right(self.tags, at + same)
            for left in self.tags[max(0, last - 3) : last]:
                found = done + left - at
                if left < at or not found:
                    continue
                for right in self.tags[bisect_right(self.tags, left) : bisect_right(self.tags, left + MAX_GAP)]:
                    if self.letters.startswith(wanted[found : found + 2], right):
                        todo.append((found, right))
        return False


@dataclass(frozen=True)
class Arrived:
    """What a site sent."""

    url: str
    kind: str
    text: str
    size: int
    sha256: str


def _decompress(raw: bytes, encoding: str) -> bytes:
    if encoding not in ("gzip", "x-gzip", "deflate"):
        return raw
    for bits in (16 + zlib.MAX_WBITS, zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            return zlib.decompressobj(bits).decompress(raw, MAX_BYTES)
        except zlib.error:
            continue
    raise WebError("the page could not be decompressed")


def _hang_up(wire: list[socket.socket]) -> None:
    with suppress(OSError, ValueError):
        wire[0].shutdown(socket.SHUT_RDWR)


def fetch(url: str, resolve: Resolve = public_addresses, timeout_s: float = PAGE_TIMEOUT_S) -> Arrived:
    """GET one page.

    Every address on the way is checked, and the connection goes to the very address that was checked. A site that sends
    a byte now and then is hung up on when the time is over.
    """
    deadline = time.monotonic() + timeout_s

    def left() -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WebError(f"{site_of(url)} did not answer in time")
        return remaining

    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(url)
        secure = parts.scheme == "https"
        host = parts.hostname or ""
        connection: http.client.HTTPConnection | None = None
        alarm: threading.Timer | None = None
        try:
            for address, port in resolve(host, 443 if secure else 80)[:3]:
                try:
                    sock = socket.create_connection((address, port), timeout=min(4.0, left()))
                    break
                except OSError as exc:
                    problem = exc
            else:
                raise WebError(f"{site_of(url)} could not be reached: {problem}")
            wire = [sock]
            alarm = threading.Timer(left(), _hang_up, (wire,))
            alarm.daemon = True
            alarm.start()
            if secure:
                wire[0] = sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
                sock.do_handshake()
            connection = http.client.HTTPConnection(host)
            connection.sock = sock
            sock.settimeout(min(4.0, left()))  # for each read; the deadline is checked in between
            connection.request("GET", parts.path + (f"?{parts.query}" if parts.query else ""), headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,application/json;q=0.8,*/*;q=0.1",
                "Accept-Encoding": "gzip",
                "Accept-Language": "en;q=0.9,*;q=0.5",
                "Connection": "close",
            })
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                target = normalize(urljoin(url, response.getheader("Location")))
                if secure and not target.startswith("https:"):
                    raise WebError(f"{site_of(url)} leads to a page without encryption")
                url = target
                continue
            chunks, size = [], 0
            while size < MAX_BYTES and (chunk := response.read1(65536)):
                left()
                chunks.append(chunk)
                size += len(chunk)
            left()  # hung up on: what came is not the whole page
            raw = _decompress(b"".join(chunks), (response.getheader("Content-Encoding") or "").lower())
            kind = response.headers.get_content_type()
            charset = response.headers.get_content_charset()
            if not charset:
                declared = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4096], re.I)
                charset = declared.group(1).decode("ascii") if declared else "utf-8"
            try:
                text = raw.decode(charset, "replace")
            except LookupError:
                text = raw.decode("utf-8", "replace")
            title = re.search(r"<title[^>]*>(.*?)</title>", text[:20000], re.I | re.S)
            challenged = bool(title and CHALLENGE.search(title.group(1)))
            if response.status in REFUSALS or challenged:
                raise SiteRefused(f"{site_of(url)} does not let Sakura read this page")
            if response.status >= 400:
                raise WebError(f"{site_of(url)} answered with error {response.status}")
            return Arrived(url, kind, text, len(raw), hashlib.sha256(raw).hexdigest())
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as exc:
            if isinstance(exc, TimeoutError) or time.monotonic() >= deadline:
                raise WebError(f"{site_of(url)} did not answer in time") from exc
            raise WebError(f"{site_of(url)} could not be read: {exc}") from exc
        finally:
            if alarm is not None:
                alarm.cancel()
            if connection is not None:
                connection.close()
    raise WebError(f"{site_of(url)} keeps sending Sakura to another address")


def post(url: str, body: bytes, kind: str, resolve: Resolve = public_addresses, timeout_s: float = PAGE_TIMEOUT_S) -> tuple[int, bytes]:
    """Send something the owner agreed to. Only encrypted, only to a public address, and never on to another one."""
    parts = urlsplit(normalize(url))
    host = parts.hostname or ""
    if parts.scheme != "https":
        raise WebError(f"{site_of(url)} wants it without encryption, and I do not send that")
    wire: list[socket.socket] = []
    alarm = threading.Timer(timeout_s, _hang_up, (wire,))
    alarm.daemon = True
    connection = http.client.HTTPConnection(host)
    try:
        address, port = resolve(host, 443)[0]
        wire.append(socket.create_connection((address, port), timeout=min(8.0, timeout_s)))
        alarm.start()
        wire[0] = ssl.create_default_context().wrap_socket(wire[0], server_hostname=host)
        connection.sock = wire[0]
        connection.request("POST", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""), body=body,
                           headers={"User-Agent": USER_AGENT, "Content-Type": kind, "Accept": "application/json, */*;q=0.1", "Connection": "close"})
        response = connection.getresponse()
        answer = response.read(MAX_BYTES + 1)
        if len(answer) > MAX_BYTES:
            raise WebError(f"{site_of(url)} answered with too much")
        return response.status, answer
    except (OSError, http.client.HTTPException, ValueError, IndexError) as exc:
        raise WebError(f"{site_of(url)} could not be reached: {type(exc).__name__}") from exc
    finally:
        alarm.cancel()
        connection.close()
        for each in wire:
            each.close()


# ---------------------------------------------------------------------------
# a page's text


SKIPPED_TAGS = frozenset("aside audio button canvas dialog footer iframe menu nav noscript object select style svg template textarea video".split())
SKIPPED_CLASSES = frozenset(
    "ad ads advertisement breadcrumb breadcrumbs cookie-banner footer hatnote hidden infobox-below menu mw-editsection mw-jump-link nav navbar "
    "navbox navigation newsletter noprint references reflist related share sidebar social sr-only toc visually-hidden".split()
)
SKIPPED_ROLES = frozenset("banner complementary contentinfo dialog menu menubar navigation search".split())
VOID_TAGS = frozenset("area base br col embed hr img input link meta param source track wbr".split())
WRAPPERS = frozenset("html body main article".split())
BLOCK_TAGS = frozenset(
    "address article blockquote caption dd details div dl dt fieldset figcaption figure form h1 h2 h3 h4 h5 h6 header hr li "
    "main ol p pre section summary table tr ul".split()
)
CLOSED_BY_NEXT = {"p": ("p",), "li": ("li",), "dt": ("dt", "dd"), "dd": ("dt", "dd"), "tr": ("tr", "td", "th"), "td": ("td", "th"), "th": ("td", "th")}
UNSEEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d])|opacity\s*:\s*0(?![.\d])", re.I)


class _PageText(HTMLParser):
    """The text a visitor would see, in blocks: paragraphs, list items, table rows."""

    def __init__(self, asides: bool = False) -> None:
        super().__init__(convert_charrefs=True)
        self.skipped_tags = SKIPPED_TAGS - {"aside"} if asides else SKIPPED_TAGS
        self.title = self.updated = self.published = ""
        self.blocks: list[tuple[str, float, bool]] = []  # text, share of it that is links, inside the main part
        self._open: list[tuple[str, bool, bool]] = []  # tag, whether its content is skipped, whether it is the main part
        self._skipping = self._links = self._main = self._rows = 0
        self._text: list[str] = []
        self._link_chars = 0
        self._in_title = False

    def _flush(self) -> None:
        text = " ".join("".join(self._text).split()).strip(" |")
        if len(text) > 1:
            self.blocks.append((text, self._link_chars / len(text), self._main > 0))
        self._text, self._link_chars = [], 0

    def _close(self, tag: str, skipped: bool, main: bool) -> None:
        if tag == "tr":
            self._rows -= 1
        if tag in BLOCK_TAGS:
            if self._rows > 0:
                self._text.append(" ")
            else:
                self._flush()
        self._skipping -= skipped
        self._links -= tag == "a"
        self._main -= main

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        if tag == "meta":
            name = (values.get("property") or values.get("name") or values.get("itemprop") or "").lower()
            if name == "og:title" and not self.title:
                self.title = values.get("content", "")
            elif name in ("article:modified_time", "og:updated_time", "datemodified"):
                self.updated = max(self.updated, _day(values.get("content", "")))
            elif name in ("article:published_time", "datepublished", "date"):
                self.published = self.published or _day(values.get("content", ""))
        if tag in ("br", "hr"):
            self._text.append(" ")
        if tag in VOID_TAGS:
            return
        for before in CLOSED_BY_NEXT.get(tag, ()):
            if self._open and self._open[-1][0] == before:
                self._close(*self._open.pop())
        if tag == "title":
            self._in_title = not any(name == "svg" for name, _, _ in self._open)
        skipped = tag not in WRAPPERS and (
            tag in self.skipped_tags
            or "hidden" in values
            or values.get("aria-hidden") == "true"
            or values.get("role", "").lower() in SKIPPED_ROLES
            or not SKIPPED_CLASSES.isdisjoint(values.get("class", "").lower().split())
            or (tag == "sup" and "reference" in values.get("class", ""))  # a footnote. Elsewhere it is the name of a link
            or bool(UNSEEN.search(values.get("style", "")))
        )
        if tag in BLOCK_TAGS:
            if self._rows > 0 and tag != "tr":
                self._text.append(" ")
            else:
                self._flush()
        elif tag in ("td", "th"):
            row = "".join(self._text).strip()
            self._text.append("" if not row else ": " if self._heading_cell else " | ")
        if tag in ("td", "th"):
            self._heading_cell = tag == "th"
        main = tag in ("main", "article") or values.get("role") == "main"
        self._skipping += skipped
        self._links += tag == "a"
        self._main += main
        self._rows += tag == "tr"
        self._open.append((tag, skipped, main))

    _heading_cell = False

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if not any(name == tag for name, _, _ in self._open):
            return
        while self._open:
            last = self._open.pop()
            self._close(*last)
            if last[0] == tag:
                return

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title = " ".join((self.title + data).split()) if not self.title else self.title
        elif not self._skipping and not (self._open and self._open[-1][0] in ("script", "title")):
            self._text.append(data)
            self._link_chars += len(data.strip()) if self._links else 0

    def close(self) -> None:
        super().close()
        self._flush()


def _day(text: str) -> str:
    match = re.match(r"\s*(\d{4}-\d{2}-\d{2})", text or "")
    return match.group(1) if match else ""


def read_page(address: str, resolve: Resolve = public_addresses, timeout_s: float = PAGE_TIMEOUT_S) -> Document:
    """Fetch a page and read it."""
    address = normalize(address)
    page = fetch(address, resolve, timeout_s)
    document = page_text(page.url, page.kind, page.text)
    document.asked, document.size, document.sha256, document.at = address, page.size, page.sha256, utc_now()
    document.original = Original(page.kind, page.text)
    return document


def page_text(url: str, kind: str, text: str) -> Document:
    """A page as readable blocks, without menus, adverts and hidden text."""
    if kind in ("text/plain", "application/json", "text/markdown", "text/csv", "application/yaml"):
        name = urlsplit(url).path.rsplit("/", 1)[-1] or site_of(url)
        return Document(url, name, [line.strip() for line in text.splitlines() if line.strip()])
    if kind not in ("text/html", "application/xhtml+xml", "application/xml", "text/xml", "application/rss+xml", "application/atom+xml"):
        raise WebError(f"{site_of(url)} sent {kind}, which is not a page of text")
    for asides in (False, True):  # a few sites keep what matters in one
        reader = _PageText(asides)
        try:
            reader.feed(text)
            reader.close()
        except (AssertionError, ValueError, IndexError) as exc:  # HTMLParser gives up on some broken markup
            if not reader.blocks:
                raise WebError(f"{site_of(url)} sent a page that could not be read") from exc
        if sum(len(block) for block, links, _ in reader.blocks if links < 0.6) >= 300:
            break
    # Menus are made of links. So are front pages and lists of releases, where the links are what one came for.
    kept = [
        (block, main) for block, links, main in reader.blocks
        if links < 0.6 or len(block) > 160 or (main and (len(block.split()) > 3 or re.search(r"\d", block)))
    ]
    main = [block for block, inside in kept if inside]
    blocks = main if sum(map(len, main)) > 400 else [block for block, _ in kept]
    if sum(map(len, blocks)) < 1000:
        blocks = [block for block, links, _ in reader.blocks if links < 0.6 or len(block.split()) > 3]
    stated = {
        name: max(re.findall(rf'"date{name}"\s*:\s*"(\d{{4}}-\d{{2}}-\d{{2}})', text), default="") for name in ("Modified", "Published")
    }
    return Document(
        url, reader.title.strip(), list(dict.fromkeys(blocks)),
        updated=max(reader.updated, stated["Modified"]), published=reader.published or stated["Published"],
    )


STOP_WORDS = frozenset(
    "a an and are as at be been by can current currently did do does for from had has have how i in is it its latest me my new newest now of on or "
    "please since tell that the their there these they this to today was were what when where which who whom whose why will with would you your".split()
)
ABOUT_NOW = frozenset("current currently incumbent latest now since today updated".split())
NOW = "<now>"  # stands for any of them, and for this year


def terms(text: str) -> list[str]:
    """The words of a text, small and without a plural s."""
    words = re.split(r"[\s.,;:!?()\[\]{}\"'“”‘’|/\\<>=+*&^%$#@~`।॥–—-]+", text.lower())
    return [word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word for word in words if word]


def _pieces(blocks: Iterable[str], size: int = 260) -> list[str]:
    """Blocks joined or cut into pieces of a few lines."""
    pieces: list[str] = []
    current = ""
    for block in blocks:
        for part in re.split(r"(?<=[.!?।])\s+(?=\S)", block) if len(block) > size * 2 else [block]:
            if current and len(current) + len(part) > size:
                pieces.append(current)
                current = ""
            current = f"{current}\n{part}" if current else part
    return pieces + ([current] if current else [])


def passages(document: Document, question: str, tokens: int) -> str:
    """The start of a page and the parts that fit the question best, in the order they stand there."""
    blocks = document.blocks
    if question.isascii():  # a line in another script costs many tokens and answers little
        plain = [block for block in blocks if sum(char > "\x7f" for char in block) < len(block) * 0.3]
        blocks = plain if sum(map(len, plain)) * 2 > sum(map(len, blocks)) else blocks
    pieces = _pieces(blocks)
    counts = [Counter(terms(piece)) for piece in pieces]
    year = str(datetime.now().year)
    for count in counts:
        count[NOW] = int(count[year] > 0 or not ABOUT_NOW.isdisjoint(count))
    wanted = set(terms(question)) - STOP_WORDS
    if wanted:
        wanted.add(NOW)
    weight = {term: math.log(1 + len(pieces) / max(1, sum(count[term] > 0 for count in counts))) ** 2 for term in wanted}
    score = [sum(weight[term] * count[term] / (count[term] + 1) for term in wanted if count[term]) for count in counts]
    order = list(range(len(pieces)))
    if wanted:
        order = order[:1] + sorted((i for i in order[1:] if score[i] > 0), key=lambda i: (-score[i], i))
    chosen: dict[int, str] = {}
    room = tokens
    for index in order:
        if room < 25:
            break
        piece, limit = pieces[index], min(room, tokens // 3) if index == 0 and len(order) > 1 else room
        cost = estimate_tokens(piece)
        chosen[index] = piece if cost <= limit else piece[:chars_for_tokens(piece, limit)].rstrip() + "…"
        room -= min(cost, limit)
    lines, previous = [], -1
    for index in sorted(chosen):
        lines += ["…"] if index > previous + 1 else []
        lines.append(chosen[index])
        previous = index
    return "\n".join(lines)
