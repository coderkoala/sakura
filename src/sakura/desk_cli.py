"""`sakura clip` and `sakura tray`."""

import os
import sys
from typing import Any

from .app import SakuraApp
from .cli_common import _add_json, _emit_json
from .desk import glance, offers, on_copy, read_clipboard, switch


def add_parser(sub: Any) -> None:
    sp = sub.add_parser("clip", help="what the copied text is good for; `on` offers it by itself after each copy, `off` ends that")
    sp.add_argument("what", nargs="?", choices=("now", "on", "off", "seen"), default="now", help="now is the default; seen is for the watcher")
    _add_json(sp)
    sp.set_defaults(func=_cmd_clip)
    sp = sub.add_parser("tray", help="an icon with what is next, a note and quiet: on, off")
    sp.add_argument("what", nargs="?", choices=("show", "on", "off", "run"), default="show", help="show prints what the icon would say; run is for its service")
    _add_json(sp)
    sp.set_defaults(func=_cmd_tray)


def _switch(app: SakuraApp, name: str, on: bool, said: str) -> int:
    if problem := switch(app, name, on):
        print(f"error: {problem}", file=sys.stderr)
        return 1
    print(said)
    return 0


def _cmd_clip(app: SakuraApp, args: Any) -> int:
    if args.what == "seen":
        sys.stdin.close()  # the watcher hands over the text; it is read only after it is known not to be a secret
        if os.environ.get("CLIPBOARD_STATE", "data") == "data":  # else it is empty or marked as secret
            on_copy(app)
        return 0
    if args.what in ("on", "off"):
        return _switch(app, "clip", args.what == "on", "After you copy a mail address, a phone, parcel or flight number or an amount, a pop-up offers what to do with it. To end it: sakura clip off"
                       if args.what == "on" else "The clipboard is not watched.")
    text = read_clipboard()
    made = offers(text or "")
    if args.json:
        _emit_json([{"what": what, "button": button, "command": ["sakura", *command]} for what, button, command in made])
    elif not made:
        print("Nothing to offer: what is copied is a secret, a picture or plain text." if text is None else "Nothing to offer for the copied text.")
    else:
        import shlex

        print("\n".join([f"You copied {made[0][0]}.", *(f"- {button}: {shlex.join(['sakura', *command])}" for _what, button, command in made)]))
    return 0


def _cmd_tray(app: SakuraApp, args: Any) -> int:
    if args.what == "run":
        from .tray import run

        return run(app)
    if args.what in ("on", "off"):
        return _switch(app, "tray", args.what == "on", "The icon is in the tray, also after the next login. To end it: sakura tray off" if args.what == "on" else "The icon is gone.")
    now = glance(app)
    _emit_json(now) if args.json else print("\n".join([*now["needs"], *now["lines"], *(["It is quiet now."] if now["quiet_until"] else [])]))
    return 0
