"""Websites in the owner's own browser.

An address can carry words to somebody else's computer. So this runs only on the owner's own words, never for a model, and only for the sites below:
the front page, or a search with the words that were said. Nothing of the page comes back to Sakura.
"""

import re
from typing import Any
from urllib.parse import quote, urlsplit

from .capabilities import CapabilityError

# The name that people say, the address, and where a search goes.
SITES = {
    "youtube": ("YouTube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query="),
    "google": ("Google", "https://www.google.com/", "https://www.google.com/search?q="),
    "google maps": ("Google Maps", "https://www.google.com/maps", "https://www.google.com/maps/search/"),
    "wikipedia": ("Wikipedia", "https://en.wikipedia.org/", "https://en.wikipedia.org/w/index.php?search="),
    "github": ("GitHub", "https://github.com/", "https://github.com/search?q="),
    "reddit": ("Reddit", "https://www.reddit.com/", "https://www.reddit.com/search/?q="),
    "duckduckgo": ("DuckDuckGo", "https://duckduckgo.com/", "https://duckduckgo.com/?q="),
    "amazon": ("Amazon", "https://www.amazon.com/", "https://www.amazon.com/s?k="),
    "daraz": ("Daraz", "https://www.daraz.com.np/", "https://www.daraz.com.np/catalog/?q="),
    "gmail": ("Gmail", "https://mail.google.com/", ""),
    "google drive": ("Google Drive", "https://drive.google.com/", ""),
    "google calendar": ("Google Calendar", "https://calendar.google.com/", ""),
    "facebook": ("Facebook", "https://www.facebook.com/", ""),
    "messenger": ("Messenger", "https://www.messenger.com/", ""),
    "instagram": ("Instagram", "https://www.instagram.com/", ""),
    "whatsapp": ("WhatsApp", "https://web.whatsapp.com/", ""),
    "linkedin": ("LinkedIn", "https://www.linkedin.com/", ""),
    "netflix": ("Netflix", "https://www.netflix.com/", ""),
    "bbc": ("BBC", "https://www.bbc.com/", ""),
    "kantipur": ("Kantipur", "https://ekantipur.com/", ""),
    "onlinekhabar": ("Onlinekhabar", "https://www.onlinekhabar.com/", ""),
    "setopati": ("Setopati", "https://www.setopati.com/", ""),
    "twitter": ("X", "https://x.com/", ""),
}
ALSO = {"x": "twitter", "ekantipur": "kantipur", "online khabar": "onlinekhabar", "seto pati": "setopati", "maps": "google maps", "you tube": "youtube", "git hub": "github", "whats app": "whatsapp", "whatsapp web": "whatsapp", "linked in": "linkedin", "duck duck go": "duckduckgo", "x.com": "twitter", "maps.google.com": "google maps", "mail.google.com": "gmail"}


def known(said: str) -> str | None:
    """The key of a site that is known by its name: "YouTube", "the YouTube website", "www.youtube.com"."""
    name = re.sub(r"^(?:https?://)?(?:www\.)?|/$", "", " ".join(said.casefold().split()))
    name = re.sub(r"^the | (?:web ?site|web ?page|site|page)$", "", name)
    name = ALSO.get(name, name)
    if name in SITES:
        return name
    return next((key for key, (_name, address, _search) in SITES.items() if name == (urlsplit(address).hostname or "").removeprefix("www.") and urlsplit(address).path == "/"), None)


def address(args: dict[str, Any]) -> tuple[str, str]:
    """What will be done, and what the browser gets."""
    search = " ".join((args.get("search") or "").split())
    if (key := known(args["site"])) is None:
        raise CapabilityError(f"no site is known as {args['site']!r}")
    name, front, find = SITES[key]
    if not search:
        return name, front
    if not find:
        raise CapabilityError(f"{name} can be opened, but not searched from here")
    return f"{name} and search there for “{search}”", find + quote(search, safe="")


def said(args: dict[str, Any]) -> str:
    """The answer: "YouTube", or "YouTube, with a search for cats,"."""
    name = SITES[known(args["site"]) or ""][0]
    return f"{name}, with a search for {' '.join(args['search'].split())}," if args.get("search") else name


_POLITE = re.compile(r"^(?:(?:please|and|so|ok|okay|(?:can|could|would) you(?: please)?) )+|(?:,? please)?[ .!?]*$", re.I)
_OPEN = re.compile(r"(?:open(?: up)?|go to|launch|pull up|bring up) (?P<site>[\w .:/-]+)", re.I)
_SEARCH = (
    re.compile(r"(?:search|look|look it up) (?:on |in )?(?P<site>[\w .]+?) for (?P<search>.+)", re.I),
    re.compile(r"(?:search for|search|look for|look up|find|find me|show me) (?P<search>.+) (?:on|in) (?P<site>[\w .]+)", re.I),
)
_PLAY = re.compile(r"(?:play|watch|put on|find|show me) (?P<search>.+) on (?P<site>you ?tube)", re.I)
_MAP = re.compile(r"(?:(?:show|find)(?: me)?|where is|look up|search for|open) (?P<search>.+) on (?:the |a )?map", re.I)
_GOOGLE = re.compile(r"google (?:for )?(?P<search>.+)", re.I)
# A second request in the same breath is not part of the search, and "it" is something from before. Both are for the model.
_MORE = re.compile(r"\b(?:and|then) (?:then |also |please )*(?:add|call|close|lock|make|mute|note|open|pause|play|put|remind|search|send|set|show|stop|tell|turn|write)\b|^(?:it|that|this|them|those|these|him|her|there|one)$", re.I)


def asked(text: str) -> dict[str, Any] | None:
    """ "Open YouTube", "search YouTube for lo-fi", "show me Thamel on the map", "google the bus to Pokhara". None for anything else."""
    plain = _POLITE.sub("", " ".join(text.replace("’", "'").split()))
    if match := _OPEN.fullmatch(plain):
        if (key := known(match["site"])) is not None:
            return {"site": SITES[key][0]}
    for shape in (_PLAY, _MAP, *_SEARCH, _GOOGLE):
        if (match := shape.fullmatch(plain)) is None:
            continue
        key = {_MAP: "google maps", _GOOGLE: "google"}.get(shape) or known(match["site"])
        search = match["search"].strip(" ,\"“”")
        if key is None or not SITES[key][2] or not search or len(search) > 150 or _MORE.search(search) or known(f"google {search}"):
            continue
        return {"site": SITES[key][0], "search": search}
    return None


_WEB = re.compile(r"(?:(?:do a |make a )?(?:web|internet|online) search for|(?:search|look|browse)(?: on)? (?:the (?:web|internet|net)|online) for|(?:search for|search|look for|look up|find|find me) (?P<first>.+) (?:on the (?:web|internet|net)|online)) ?(?P<search>.*)", re.I)


def on_the_web(text: str) -> dict[str, Any] | None:
    """ "Search the web for cheap flights to Delhi", when Sakura may not search herself: the results open in the browser."""
    match = _WEB.fullmatch(_POLITE.sub("", " ".join(text.replace("’", "'").split())))
    if match is None or bool(match["first"]) == bool(match["search"]):
        return None
    search = (match["first"] or match["search"]).strip(" ,\"“”")
    return None if not search or len(search) > 150 or _MORE.search(search) else {"site": "DuckDuckGo", "search": search}
