"""`sakura phone`, `sakura send`, `sakura backups` and `sakura up`."""

import sys
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .devices import DeviceError, backup_lines, backups, choose, chosen, phones, prove, send, started, tell_phone
from .records import RecordError


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("phone", help="alerts on your phone through KDE Connect, without a service in between")
    sp.add_argument("what", nargs="?", choices=("show", "use", "off", "say"), default="show")
    sp.add_argument("text", nargs="*", help="the name of the phone, or what to say")
    _add_json(sp)
    sp.set_defaults(func=_cmd_phone)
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
        rows, now = phones(), chosen(app.db)
    except DeviceError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    said = [f"- {each['name']}: {'in reach' if each['here'] else 'not in reach'}" + (", gets the alerts" if now and now["id"] == each["id"] else "") for each in rows]
    return _done(args, {"devices": rows, "chosen": now}, "\n".join(said) or "No device is paired. Install KDE Connect on the phone, open it in the same network and pair it with this computer. Then: sakura phone use NAME")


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
