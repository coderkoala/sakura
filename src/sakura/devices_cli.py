"""`sakura phone`, `sakura send`, `sakura backups` and `sakura up`."""

import sys
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .devices import DeviceError, backup_lines, backups, choose, chosen, phones, prove, send, started, tell_phone
from .jobs import JobError
from .phonebox import arrivals, board, buttons, folder, open_folder, order, share, tell_next
from .records import RecordError


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("phone", help="alerts on your phone through KDE Connect, without a service in between")
    sp.add_argument("what", nargs="?", choices=("show", "use", "off", "say", "inbox", "take", "order", "tell", "buttons"), default="show")
    sp.add_argument("text", nargs="*", help="the name of the phone, what to say, or the folder for `inbox`, else off")
    _add_json(sp)
    sp.set_defaults(func=_cmd_phone)
    sp = sub.add_parser("board", help="a list to share as a plain file: sakura board Shopping --add milk --add rice --send")
    sp.add_argument("name", nargs="?")
    sp.add_argument("--add", action="append", metavar="WHAT")
    sp.add_argument("--done", metavar="WHAT")
    sp.add_argument("--clear", action="store_true", help="take out what is ticked")
    sp.add_argument("--send", action="store_true", help="to the phone; share it back and what is new there comes in")
    _add_json(sp)
    sp.set_defaults(func=_cmd_board)
    sp = sub.add_parser("say", help="read a text aloud, also in Nepali")
    sp.add_argument("text", nargs="+")
    sp.set_defaults(func=_cmd_say)
    sp = sub.add_parser("send", help="a file to your phone or to a computer of remote.toml: sakura send FILE phone")
    sp.add_argument("what", help="a file, or an address for the phone")
    sp.add_argument("to")
    sp.add_argument("--yes", action="store_true", help="also to a production computer")
    _add_json(sp)
    sp.set_defaults(func=_cmd_send)
    sp = sub.add_parser("backups", help="how old your backups are; `prove NAME` reads the newest one back")
    sp.add_argument("what", nargs="?", choices=("list", "prove"), default="list")
    sp.add_argument("name", nargs="?")
    _add_json(sp)
    sp.set_defaults(func=_cmd_backups)
    sp = sub.add_parser("up", help="whether everything is up after a start, in one line")
    _add_json(sp)
    sp.set_defaults(func=_cmd_up)


def _done(args: Any, output: Any, said: str) -> int:
    _emit_json(output) if args.json else print(said)
    return 0


def _cmd_phone(app: SakuraApp, args: Any) -> int:
    text = " ".join(args.text)
    try:
        if args.what == "use":
            if not text:
                raise DeviceError("say which: sakura phone use NAME")
            phone = choose(app.db, text)
            return _done(args, phone, f"Alerts go to {phone['name']} when a rule says phone = true, a reminder has --phone, or you did not answer twice.")
        if args.what == "off":
            choose(app.db, None)
            return _done(args, None, "Nothing goes to a phone.")
        if args.what == "say":
            if problem := tell_phone(app.db, text or "Hello from Sakura"):
                raise DeviceError(problem)
            return _done(args, {"sent": True}, "Sent.")
        if args.what == "inbox":
            if not text and (place := folder(app.db)):
                return _done(args, {"folder": str(place)}, f"What the phone shares is taken from {place}")
            place = open_folder(app.db, None if text == "off" else text or "~/Phone")
            return _done(args, {"folder": str(place) if place else None}, f"Now let KDE Connect put it there: its settings on this computer, your phone, Share and receive, {place}" if place else "Nothing is taken from the phone. The folder stays as it is.")
        if args.what == "take":
            rows = arrivals(app)
            return _done(args, rows, "\n".join(f"- {each['file']}: {each['said']}" for each in rows) or "Nothing new came.")
        if args.what == "order":
            if (said := order(app, text)) is None:
                raise DeviceError("say done, done 12, snooze 1h or snooze 12 1h")
            if chosen(app.db):
                tell_phone(app.db, said)
            return _done(args, {"said": said}, said)
        if args.what == "tell":
            said = tell_next(app)
            return _done(args, {"said": said}, said)
        if args.what == "buttons":
            rows = buttons()
            return _done(args, rows, "\n".join(["In the settings of KDE Connect on this computer: your phone, Run commands. Enter:", *(f"- {each['name']}: {each['command']}" for each in rows)]))
        rows, now = phones(), chosen(app.db)
    except (DeviceError, RecordError, JobError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    said = [f"- {each['name']}: {'in reach' if each['here'] else 'not in reach'}{'' if each['paired'] else ', not paired yet: kdeconnect-cli --pair -d ' + each['id']}" + (", gets the alerts" if now and now["id"] == each["id"] else "") for each in rows]
    return _done(args, {"devices": rows, "chosen": now}, "\n".join(said) or "No device is paired. Install KDE Connect on the phone, open it in the same network and pair it with this computer. Then: sakura phone use NAME")


def _cmd_board(app: SakuraApp, args: Any) -> int:
    try:
        if not args.name:
            place = folder(app.db)
            names = [each.stem for each in sorted((place / "Lists").glob("*.txt"))] if place else []
            return _done(args, names, "\n".join(f"- {each}" for each in names) or "There is no list yet. To begin one: sakura board Shopping --add milk")
        shown = board(app, args.name, add=args.add, done=args.done, clear=args.clear)
        said = [f"{shown['name']}:", *(f"[ ] {each}" for each in shown["open"]), *(f"[x] {each}" for each in shown["done"])]
        if args.send:
            share(app, args.name)
            said.append("It went to the phone. KDE Connect does not say whether it arrived.")
    except (DeviceError, OSError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return _done(args, shown, "\n".join(said))


def _cmd_say(app: SakuraApp, args: Any) -> int:
    from .ears import read_out

    try:
        read_out(app.config, " ".join(args.text))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def _cmd_send(app: SakuraApp, args: Any) -> int:
    try:
        done = send(app, args.what, args.to, yes=args.yes)
    except DeviceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return _done(args, done, f"{done['what']} is in the home folder of {done['to']}, and the same as here." if done["checked"] else f"{done['what']} went to {done['to']}. KDE Connect does not say whether it arrived.")


def _cmd_backups(app: SakuraApp, args: Any) -> int:
    if args.what == "list":
        rows = backups(app)
        _done(args, rows, "\n".join(backup_lines(rows)))
        return int(any(each["old"] for each in rows))
    try:
        if not args.name:
            raise DeviceError("say which: sakura backups prove NAME")
        done = prove(app, args.name)
    except (DeviceError, RecordError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    _done(args, done, f"{done['file']} can be read." if done["readable"] else f"{done['file']} can NOT be read: {done['why']}")
    return int(not done["readable"])


def _cmd_up(app: SakuraApp, args: Any) -> int:
    now = started(app)
    _done(args, now, f"All up, for {now['up']}." if now["fine"] else f"Not all is up: {'; '.join(now['wrong'])}.")
    return int(not now["fine"])
