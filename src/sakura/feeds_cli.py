"""`sakura feeds` and `sakura pages`."""

import sys
from datetime import datetime
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .contacts import city_today
from .feeds import FEED_OF, FEEDS, FeedError, is_on, kept, switch
from .focus_cli import _run
from .pages import find, save, text_of
from .records import RecordError
from .webpage import WebError


def add_parser(sub: Any) -> None:
    feeds = sub.add_parser("feeds", help="weather, air, exchange rates, Ubuntu support: each off until you switch it on")
    commands = feeds.add_subparsers(dest="feeds_command")
    for name, about in (("on", "switch a feed on"), ("off", "switch it off and forget what came"), ("show", "what a feed says now")):
        sp = commands.add_parser(name, help=about)
        sp.add_argument("feed", choices=tuple(FEEDS))
        _add_json(sp)
    _add_json(feeds)
    feeds.set_defaults(func=_cmd_feeds)

    pages = sub.add_parser("pages", help="keep the text of a web page, to read it later without a connection")
    commands = pages.add_subparsers(dest="pages_command", required=True)
    for name, argument, about in (("save", "address", "fetch a page and keep its text"), ("show", "page", "the kept text, by number or title"), ("find", "words", "search the kept pages")):
        sp = commands.add_parser(name, help=about)
        sp.add_argument(argument)
        _add_json(sp)
    sp = commands.add_parser("short", help="what a kept page says, in short, by the model on this computer")
    sp.add_argument("page")
    _add_json(sp)
    sp = commands.add_parser("clip", help="keep only the passages with some words, as highlights: sakura pages clip ADDRESS WORDS")
    sp.add_argument("address")
    sp.add_argument("words", nargs="+")
    _add_json(sp)
    pages.set_defaults(func=_cmd_pages)


def _cmd_feeds(app: SakuraApp, args: Any) -> int:
    try:
        if args.feeds_command == "show":
            return _run(app, args, next(name for name, feed in FEED_OF.items() if feed == args.feed), {})
        if args.feeds_command:
            switch(app.db, args.feed, args.feeds_command == "on")
    except FeedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    rows = [{"feed": name, "about": feed.about, "on": is_on(app.db, name), "address": feed.address(city_today()), "last": (kept(app.db, name) or {}).get("at")} for name, feed in FEEDS.items()]
    if args.json:
        _emit_json(rows)
        return 0
    for each in rows:
        last = f", last {datetime.fromisoformat(each['last']).astimezone():%-d %B %H:%M}" if each["last"] else ""
        print(f"{'on ' if each['on'] else 'off'}  {each['feed']}: {each['about']}{last}\n     {each['address']}")
    return 0


def _cmd_pages(app: SakuraApp, args: Any) -> int:
    try:
        if args.pages_command == "save":
            done = save(app.records, args.address)
            _emit_json(done) if args.json else print(f"#{done['id']} {done['title']}: {done['words']} words kept" + (", the end is cut off" if done["cut"] else "") + f". To read: sakura pages show {done['id']}")
        elif args.pages_command == "show":
            text = text_of(app.records, args.page)
            _emit_json({"text": text}) if args.json else print(text)
        elif args.pages_command == "short":
            from .reading import sum_up
            from .reading_cli import quote_lines

            text = text_of(app.records, args.page)
            item = app.records.get(int(args.page)) if args.page.isdigit() else app.records.find(args.page)
            found = sum_up(app, item["title"], text)
            if not found["silent"]:
                app.records.edit(item["id"], fields={"summary": found["answer"][:3500]})
            _emit_json(found) if args.json else print("\n".join([found["answer"], *quote_lines(found), *([f"Only the first {found['read']}% was read."] if found["read"] < 99 else [])]))
        elif args.pages_command == "clip":
            from .reading import clip

            made = clip(app, args.address, " ".join(args.words))
            _emit_json(made) if args.json else print("\n".join(f"#{each['id']} {each['title']}" for each in made) or "Those passages are kept already.")
        else:
            rows = find(app.records, args.words)
            _emit_json(rows) if args.json else print("\n".join(f"#{each['id']} {each['title']}: {each['text']}" for each in rows) or "No kept page has these words.")
    except (RecordError, WebError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0
