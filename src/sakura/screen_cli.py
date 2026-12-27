"""`sakura screen`: the owner's switch and status for reading the screen with OCR."""

import argparse
import json
import sys
from typing import Any

from .config import write_setting

SPOKEN = {"on": "ask"}
MEANING = {
    "off": "Sakura does not read the screen",
    "ask": "Sakura reads the active window or whole screen only with exact approval every capture; OCR text only, no image kept",
}
COMMANDS = ("status", "on", "off", "ask")


def status(app: Any) -> dict[str, Any]:
    screen = app.screen
    return {"mode": screen.mode, "missing": screen.missing(), "usable": screen.usable(), "scope": "active or full, chosen per request"}


def status_lines(facts: dict[str, Any]) -> list[str]:
    lines = [f"screen: {facts['mode']}. {MEANING[facts['mode']]}."]
    if facts["mode"] != "off" and facts["missing"]:
        lines.append(f"  not usable yet: {facts['missing']}.")
    if facts["mode"] != "off" and not facts["missing"]:
        lines.append("  capture: KDE Spectacle (active window or full screen) + tesseract OCR, local models only.")
    lines.append("  change: sakura screen off | ask")
    return lines


def switch(app: Any, mode: str) -> list[str]:
    write_setting(app.config_file, "screen", "mode", mode)
    app.set_screen(mode)
    lines = [f"screen: {mode}. {MEANING[mode]}.", f"  written to {app.config_file}"]
    if app.screen.enabled and app.screen.missing():
        lines.append(f"  not usable yet: {app.screen.missing()}.")
    return lines


def in_gateway(app: Any, words: list[str]) -> list[str]:
    if not words or words == ["status"]:
        return status_lines(status(app))
    mode = SPOKEN.get(words[0], words[0])
    if len(words) == 1 and mode in MEANING:
        return switch(app, mode)
    return ["usage: screen [status|on|ask|off]"]


def _screen(app: Any, args: argparse.Namespace) -> int:
    action = getattr(args, "action", None)
    if action in (None, "status"):
        facts = status(app)
        if args.json:
            print(json.dumps(facts, indent=2, ensure_ascii=False))
        else:
            print("\n".join(status_lines(facts)))
        return 0
    mode = SPOKEN.get(action, action)
    if mode not in MEANING:
        print("usage: screen [status|on|ask|off]", file=sys.stderr)
        return 2
    lines = switch(app, mode)
    if args.json:
        print(json.dumps(status(app), indent=2, ensure_ascii=False))
    else:
        print("\n".join(lines))
    return 0


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("screen", help="reading the screen with OCR: switch and status")
    parser.add_argument("action", nargs="?", choices=COMMANDS, default="status")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--details", action="store_true", default=argparse.SUPPRESS)
    parser.set_defaults(func=_screen)
