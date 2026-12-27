"""`sakura browser`: the owner's side of the window next to them. No model gets here."""

import argparse
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .browser import BrowserError
from .config import write_setting
from .firefox import FirefoxError, profile_folder, read_cookies
from .privacy import atomic_write_text
from .webpage import normalize, site_of

SPOKEN = {"on": "ask"}  # there is no mode without asking
MEANING = {
    "off": "Sakura has no window of its own and no tools for one",
    "ask": "Sakura asks once in each conversation before it looks at pages there, and before every single press and text",
}
IN_GATEWAY = ("open", "pause", "resume", "close", "ask", "off")  # the others ask something of their own
COMMANDS = ("setup", "sync", "clear", *IN_GATEWAY)
NODE = 22  # the oldest version the driver runs on


def _note(app: Any) -> Path:
    return app.browser.folder / "sync.json"


def status(app: Any) -> dict[str, Any]:
    browser = app.browser
    facts: dict[str, Any] = {"mode": browser.mode, "problem": browser.missing(), "window": None, "sign_ins": None}
    if browser.running():
        try:
            facts["window"] = {name: value for name, value in browser.ask("status", timeout_s=5).items() if name in ("url", "title", "tabs", "paused")}
        except BrowserError as exc:
            facts["window"] = {"problem": str(exc)}
    try:
        facts["sign_ins"] = json.loads(_note(app).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return facts


def status_lines(facts: dict[str, Any]) -> list[str]:
    window, signed = facts["window"], facts["sign_ins"]
    lines = [f"browser: {facts['mode']}. {MEANING[facts['mode']]}."]
    if facts["problem"]:
        lines.append(f"  {facts['problem']}. To set it up: sakura browser setup")
    if window is None:
        lines.append("  window: closed")
    elif "problem" in window:
        lines.append(f"  window: {window['problem']}")
    else:
        lines.append(f"  window: {'paused, Sakura touches nothing' if window['paused'] else 'open'}, on {site_of(window['url']) or 'an empty page'}"
                     + (f", {window['tabs']} tabs" if window["tabs"] > 1 else ""))
    if signed:
        when = datetime.fromisoformat(signed["at"]).astimezone().strftime("%Y-%m-%d %H:%M")
        lines.append(f"  sign-ins: copied from Firefox on {when}, {signed['sites']} sites")
    else:
        lines.append("  sign-ins: none copied. To copy them from Firefox: sakura browser sync")
    lines.append("  yours: sakura browser open [ADDRESS], pause, resume, close, clear, ask, off")
    return lines


def switch(app: Any, mode: str) -> list[str]:
    write_setting(app.config_file, "browser", "mode", mode)
    app.set_browser(mode)
    lines = [f"browser: {mode}. {MEANING[mode]}.", f"  written to {app.config_file}"]
    if app.browser.enabled and not app.browser.usable():
        lines.append(f"  not usable yet: {app.browser.missing()}. To set it up: sakura browser setup")
    if not app.browser.enabled and app.browser.running():
        lines.append("  the window is still open. To close it: sakura browser close")
    return lines


def show(app: Any, address: str = "") -> list[str]:
    """The user's own hand: no approval is needed to open a window for oneself."""
    url = normalize(address) if address else ""
    if not app.browser.running():
        app.browser.start()
    window = app.browser.ask("open", address=url, timeout_s=50)["view"] if url else app.browser.ask("show")
    return [f"the window shows {window['title'] or site_of(window['url']) or 'an empty page'}"]


def turn(app: Any, op: str) -> list[str]:
    app.browser.ask(op)
    return [{"pause": "paused: Sakura touches nothing in the window until you type: sakura browser resume",
             "resume": "resumed: Sakura may use the window again, with your approval as before", "close": "the window is closing"}[op]]


def in_gateway(app: Any, words: list[str]) -> list[str]:
    """The same commands inside an open Sakura. What asks a question of its own is for the shell."""
    if not words:
        return status_lines(status(app))
    if SPOKEN.get(words[0], words[0]) in MEANING and len(words) == 1:
        return switch(app, SPOKEN.get(words[0], words[0]))
    if words[0] == "open" and len(words) <= 2:
        return show(app, *words[1:])
    if words[0] in ("pause", "resume", "close") and len(words) == 1:
        return turn(app, words[0])
    return ["In a shell: sakura browser setup, sync or clear. Here: browser open [ADDRESS], pause, resume, close, ask, off"]


def _asked(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _run(command: list[str], folder: Path) -> bool:
    return subprocess.run(command, cwd=folder, check=False).returncode == 0


def setup(app: Any, say: Callable[[str], None] = print, asked: Callable[[str], bool] = _asked, run: Callable[[list[str], Path], bool] = _run) -> int:
    """Install what is missing, each after a yes, and switch the window on."""
    browser = app.browser
    node = shutil.which("node")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, check=False).stdout.strip().lstrip("v") if node else ""
    if not version or int(version.split(".")[0]) < NODE:
        say(f"The window needs Node {NODE} or newer, and {'found ' + version if version else 'there is none'}. Install it, and run this again.")
        return 1
    if "Patchright" in browser.missing() and "Chromium" not in browser.missing():
        if not asked(f"Download Patchright {browser.pinned()} from registry.npmjs.org (19 MB, into {browser.code}/node_modules)?"):
            say("Nothing was installed.")
            return 1
        if not run(["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], browser.code):
            say("npm could not install it, see above.")
            return 1
    if "Chromium" in browser.missing():
        if not asked("Download Patchright's Chromium from its maker's server (about 170 MB, into ~/.cache/ms-playwright)?"):
            say("Nothing more was installed.")
            return 1
        if not run([node or "node", "node_modules/patchright/cli.js", "install", "chromium"], browser.code):
            say("Chromium could not be installed, see above.")
            return 1
    if browser.missing():
        say(f"{browser.missing()}. The window cannot be used yet.")
        return 1
    say("Everything it needs is there.")
    if browser.mode == "off":
        for line in switch(app, "ask"):
            say(line)
    say("Next: sakura browser sync (your sign-ins from Firefox), or sakura browser open")
    return 0


def _site_names(values: list[str]) -> list[str]:
    """`reddit.com`, `www.reddit.com` and `https://reddit.com/r/nepal` all mean the same site for a cookie copy."""
    named: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text:
            continue
        host = (urlsplit(text if "://" in text else f"//{text}").hostname or text.split("/", 1)[0]).strip(".").lower()
        if host.startswith("www."):
            host = host[4:]
        if host and host not in named:
            named.append(host)
    return named


def sync(app: Any, only: list[str], but_not: list[str], say: Callable[[str], None] = print, asked: Callable[[str], bool] = _asked) -> int:
    """Copy sign-ins from Firefox. Says how many, never which."""
    only, but_not = _site_names(only), _site_names(but_not)
    jar = read_cookies(profile_folder(Path.home()), only=only, but_not=but_not)
    if not jar.cookies:
        say("Firefox has no cookies that fit.")
        return 1
    say(f"This copies {len(jar.cookies)} cookies of {jar.sites} sites from Firefox, so that Sakura's own window is signed in where you are.")
    say("The model on this computer can then read those pages there, after your OK in each conversation. It asks before every press and text.")
    say("Not copied: saved passwords, container tabs, and sign-ins that end when Firefox closes. Some sites may sign one of the two out.")
    if not only and not but_not:
        say("To choose: sakura browser sync SITE... (for example reddit.com), or --only SITE... / --except SITE... (for example your bank).")
    if not asked("Copy them?"):
        say("Nothing was copied.")
        return 1
    if not app.browser.running():
        app.browser.start()
    reply = app.browser.ask("cookies", cookies=jar.cookies, timeout_s=60)
    atomic_write_text(_note(app), json.dumps({"at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "sites": jar.sites, "cookies": reply["kept"]}) + "\n")
    say(f"{reply['kept']} cookies copied" + (f", {reply['left_out']} not taken by Chromium" if reply["left_out"] else "") + ". Firefox was not changed.")
    return 0


def clear(app: Any, say: Callable[[str], None] = print, asked: Callable[[str], bool] = _asked) -> int:
    profile = app.browser.folder / "profile"
    if not profile.exists():
        say("There is no browser profile.")
        return 0
    if not asked(f"Delete the window's profile with its sign-ins and history ({profile})? Firefox is not touched."):
        say("Nothing was deleted.")
        return 1
    if app.browser.running():
        app.browser.ask("close")
        app.browser.wait_closed()
    shutil.rmtree(profile)
    _note(app).unlink(missing_ok=True)
    say("Deleted.")
    return 0


def _browser(app: Any, args: argparse.Namespace) -> int:
    try:
        if args.do == "setup":
            return setup(app)
        if args.do == "sync":
            sites = ([args.address] if args.address else []) + list(getattr(args, "sites", []))
            return sync(app, [*args.only, *sites], args.but_not)
        if args.do == "clear":
            return clear(app)
        if args.do is None and args.json:
            print(json.dumps(status(app), indent=2, ensure_ascii=False))
        else:
            print("\n".join(in_gateway(app, [word for word in (args.do, args.address) if word])))
        return 0
    except (BrowserError, FirefoxError) as exc:
        print(f"error: {exc}")
        return 1


def add_parser(sub: Any) -> None:
    parser = sub.add_parser("browser", help="the browser window that you share with Sakura: set it up, open, pause, close")
    parser.add_argument("do", nargs="?", choices=(*COMMANDS, *SPOKEN), metavar="|".join(COMMANDS))
    parser.add_argument("address", nargs="?", help="for open: where to go; for sync: a site to copy, such as reddit.com")
    parser.add_argument("sites", nargs="*", help="for sync: more sites to copy")
    parser.add_argument("--only", nargs="+", default=[], metavar="SITE", help="for sync: only these sites")
    parser.add_argument("--except", nargs="+", default=[], metavar="SITE", dest="but_not", help="for sync: all but these sites")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--details", action="store_true", default=argparse.SUPPRESS)
    parser.set_defaults(func=_browser)
