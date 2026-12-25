"""CLI entry for `sakura hotkey`."""

import argparse
import sys

from . import hotkey


def _hotkey(app, args: argparse.Namespace) -> int:
    capture = bool(getattr(args, "capture", False))
    if getattr(args, "instructions", False):
        print("\n".join(hotkey.capture_instructions() if capture else hotkey.instructions()))
        return 0
    if not (hotkey.os.environ.get("DISPLAY") or hotkey.os.environ.get("WAYLAND_DISPLAY")):
        print("error: the hotkey window needs a display", file=sys.stderr)
        return 1
    toolkit = getattr(args, "toolkit", "auto")
    if capture:
        return hotkey.run_capture(app, toolkit)
    chosen = hotkey.choose_toolkit(toolkit)
    if chosen == "qt":
        return hotkey.run_qt()
    if chosen == "kdialog":
        return hotkey.run_kdialog(app)
    print("error: sakura hotkey needs PyQt6 or kdialog, and a display", file=sys.stderr)
    return 1


def add_parser(sub):
    parser = sub.add_parser("hotkey", help="small quick-question and approval window for a desktop shortcut")
    parser.add_argument("--toolkit", choices=("auto", "qt", "kdialog"), default="auto")
    parser.add_argument("--capture", action="store_true", help="quick-capture text into the capture inbox instead of asking")
    parser.add_argument("--instructions", action="store_true", help="print the KDE shortcut setup instructions and exit")
    parser.set_defaults(func=_hotkey)
