"""The browser window next to the user, for the local model: `browser.open`, `browser.read`, `browser.click` and `browser.type`.

The rules are in docs/rebuild/SPEC-browser.md. In short: off until the owner turns it on, always a visible window, one
approval in a conversation for looking, and one for every press and every text. The window itself is run by the driver in
`browser/` (Node with Patchright), which checks for itself what it is asked for. This module only asks it.

A request looks at its control once (`control`). So policy, the approval card, the digest and the press are about the same one.
"""

import json
import os
import re
import shutil
import socket
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .browser_page import page_text, without_query
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .config import Config
from .proc import CancelToken
from .verify import VerificationResult
from .webpage import addresses_in, normalize, site_of

OPEN_ID, READ_ID, CLICK_ID, TYPE_ID = "browser.open", "browser.read", "browser.click", "browser.type"
BROWSER_IDS = frozenset({OPEN_ID, READ_ID, CLICK_ID, TYPE_ID})
STEPS = 12  # for one question
WINDOW = "your browser window"
NOT_LOGGED = frozenset({"view", "text", "holds", "next to it"})
AFTER_PATH = re.compile(r"(https?://[^\s?#'\"]+)[?#][^\s'\"]*")
QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"')
NOTHING_CHANGED = ("Nothing on the page changed. The site may have done it without a word, or may still be at it. Do not press it again: "
                   "read the page once more, or tell the user")
START_S = 25.0
LOOK_S, TYPE_S = 50.0, 120.0
# What the window needs from the session it opens in, and nothing else.
SESSION = ("HOME", "PATH", "LANG", "LC_ALL", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "XDG_CURRENT_DESKTOP",
           "XDG_SESSION_TYPE", "DBUS_SESSION_BUS_ADDRESS")
BROWSER_RULE = (
    "cap_browser opens, reads, presses and types in the user's signed-in window. Use it when the user names the browser or wants a page, "
    "link, button or field used; for facts, search. Do not use cap_tools__find. [e12] is a control's number: match the control name the "
    "user gives. Type quoted text exactly. One tool at a time, never in a plan, without announcing it: the user is asked before each "
    "press and text. Passwords, codes and human checks are theirs: say so and stop.\n"
)


class BrowserError(CapabilityError):
    """The window could not do it. `code` is the driver's word for why."""

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


class BrowserAccess:
    """The owner's setting, and the way to the driver. One window for each data folder."""

    def __init__(self, config: Config, folder: Path, code: Path):
        self.mode = config.browser_mode
        self.channel = config.browser_channel
        self.folder = folder  # the profile, the socket and the driver's log
        self.code = code
        self._process: subprocess.Popen[bytes] | None = None  # the driver, if this Sakura started it

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    def usable(self) -> bool:
        return self.enabled and (self.running() or not self.missing())

    @property
    def address(self) -> Path:
        return self.folder / "driver.sock"

    def pinned(self) -> str:
        return json.loads((self.code / "package.json").read_text(encoding="utf-8"))["dependencies"]["patchright"]

    def missing(self) -> str:
        """What keeps the window from opening, or nothing."""
        if not shutil.which("node"):
            return "Node is not installed"
        try:
            pinned = self.pinned()
            package = self.code / "node_modules" / "patchright" / "package.json"
            if json.loads(package.read_text(encoding="utf-8"))["version"] != pinned:
                return f"another version of Patchright than {pinned} is installed"
            builds = json.loads((self.code / "node_modules" / "patchright-core" / "browsers.json").read_text(encoding="utf-8"))["browsers"]
        except (OSError, ValueError, KeyError):
            return "Patchright is not installed"
        if self.channel == "chrome":
            if not shutil.which("google-chrome"):
                return "Google Chrome is not installed"
        else:
            build = next(build["revision"] for build in builds if build["name"] == "chromium")
            if not (Path.home() / ".cache" / "ms-playwright" / f"chromium-{build}" / "INSTALLATION_COMPLETE").exists():
                return "Patchright's Chromium is not installed"
        if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
            return "there is no display to open a window on"
        return ""

    def running(self) -> bool:
        if not self.address.exists():
            return False
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(1.0)
            try:
                link.connect(str(self.address))
            except OSError:
                return False
        return True

    def start(self, cancel: CancelToken | None = None) -> None:
        """Open the window. It stays when this Sakura ends, and its driver ends with it."""
        problem = self.missing()
        if problem:
            raise BrowserError(f"{problem}. The user can type: sakura browser setup", "missing")
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder.chmod(0o700)
        log = self.folder / "driver.log"
        with open(log, "wb", opener=lambda path, flags: os.open(path, flags, 0o600)) as out:
            process = self._process = subprocess.Popen(
                [shutil.which("node") or "node", str(self.code / "main.js"), str(self.folder), self.channel],
                stdin=subprocess.DEVNULL, stdout=out, stderr=out, cwd=self.folder, start_new_session=True,
                env={name: os.environ[name] for name in SESSION if name in os.environ},
            )
        deadline = time.monotonic() + START_S
        while not self.running():
            stopped = cancel is not None and cancel.is_cancelled()
            if process.poll() is not None:
                said = log.read_text(encoding="utf-8", errors="replace").strip().splitlines()
                raise BrowserError(f"the browser window did not open: {said[0][:300] if said else 'the driver ended at once'}", "missing")
            if stopped or time.monotonic() > deadline:
                process.terminate()
                raise BrowserError("cancelled" if stopped else f"the browser window did not open within {START_S:g} seconds", "missing")
            time.sleep(0.05)

    def ask(self, op: str, *, timeout_s: float = 15.0, cancel: CancelToken | None = None, **request: Any) -> dict[str, Any]:
        """One request to the driver. When nobody waits for the answer any more, the driver stops at its next key."""
        data, deadline = b"", time.monotonic() + timeout_s
        with socket.socket(socket.AF_UNIX) as link:
            link.settimeout(5.0)
            try:
                link.connect(str(self.address))
                link.sendall(json.dumps({"op": op, **request}).encode() + b"\n")
            except OSError as exc:
                raise BrowserError(f"the browser window is not open. {OPEN_ID} opens it", "closed") from exc
            link.settimeout(0.1)
            while not data.endswith(b"\n"):
                if cancel is not None and cancel.is_cancelled():
                    raise BrowserError("cancelled", "stopped")
                if time.monotonic() > deadline:
                    raise BrowserError(f"the browser window did not answer within {timeout_s:g} seconds", "late")
                try:
                    chunk = link.recv(1 << 20)
                except TimeoutError:
                    continue
                except OSError:
                    chunk = b""
                if not chunk:
                    raise BrowserError("the browser window was closed", "closed")
                data += chunk
        reply = json.loads(data)
        if not reply.pop("ok", False):
            raise BrowserError(reply.get("error") or "the browser window could not do that", reply.get("code") or "")
        return reply

    def wait_closed(self, timeout_s: float = 10.0) -> None:
        deadline = time.monotonic() + timeout_s
        while self.address.exists():
            if time.monotonic() > deadline:
                raise BrowserError("the browser window did not close")
            time.sleep(0.05)

    def open(self, address: str, cancel: CancelToken | None = None) -> dict[str, Any]:
        if not self.running():
            self.start(cancel)
        return self.ask("open", address=address, timeout_s=LOOK_S, cancel=cancel)


def _number(args: dict[str, Any]) -> dict[str, Any]:
    """[e12], e12 and 12 are the same control."""
    if "control" not in args:
        return args
    text = args["control"].strip("[] ")
    return {**args, "control": f"e{text}" if text.isdigit() else text}


def for_the_log(value: Any) -> Any:
    """The log keeps which page it was, the control's name and a hash of the view: not what the page says and not what was typed.
    What the user approved stays with the approval."""
    if isinstance(value, dict):
        return {key: QUOTED.sub('"…"', each) if key == "error" and isinstance(each, str) else for_the_log(each)
                for key, each in value.items() if key not in NOT_LOGGED}
    if isinstance(value, list):
        return [for_the_log(each) for each in value]
    return AFTER_PATH.sub(r"\1", value) if isinstance(value, str) else value


def _clock(at: float) -> str:
    when = datetime.fromtimestamp(at)
    return when.strftime("at %H:%M" if when.date() == date.today() else "on %-d %B at %H:%M")


def _again(wanted: dict[str, Any], did: str, may: str) -> str:
    """For the card of something that Sakura did before. A second one looks just like the first, and is easy to approve by habit."""
    times = wanted["pressed_before"]
    if not times:
        return ""
    often = _clock(wanted["pressed_at"]) if times == 1 else f"{times} times, last {_clock(wanted['pressed_at'])}"
    return f". AGAIN: Sakura already {did} {often}, so this may {may} once more"


def _same_text(one: str, other: str) -> bool:
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()


def browser_capabilities(browser: BrowserAccess) -> list[Capability]:
    def control(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        """The control that this request is about, as it is now, and how often Sakura pressed it before. For a text that Enter sends: how often that was sent."""
        if args["control"] not in ctx.seen:
            sent = {"text": args["text"]} if args.get("enter") else {}
            ctx.seen[args["control"]] = browser.ask("describe", ref=args["control"], **sent)
        return ctx.seen[args["control"]]

    def looking(ctx: CapabilityContext) -> dict[str, Any]:
        """What else the user agrees to with looking. `scope` is what makes an approval count for the rest of a conversation."""
        if ctx.web is None or not ctx.web.saved:
            return {}
        return {"scope": "conversation", "afterwards": "in this conversation Sakura opens and reads pages there without asking again, "
                                                       "signed in as you where that window is. It still asks before it presses or types anything"}

    def address(ctx: CapabilityContext, args: dict[str, Any]) -> str:
        """Where to go. A model may not make an address up: the rest of one can carry something out."""
        if ctx.web is None:
            return normalize(args["address"])
        url = ctx.web.address(args["address"])
        if not ctx.web.may_open(url):
            raise BrowserError(
                f"{site_of(url)} with that path was not named by the user. Open the site's front page if they named the site, follow a link on the page "
                "that is open, or ask the user for the address"
            )
        return url

    def result(ctx: CapabilityContext, reply: dict[str, Any], did: dict[str, Any] | None = None, **how: Any) -> dict[str, Any]:
        view = reply["view"]
        if ctx.web is not None:
            ctx.web.visited.update(addresses_in(view["url"]))
        return {"_seen": {"page": without_query(view["url"]), "hash": view["hash"]}, **(did or {}), "view": page_text(view, **how)}

    def came_of_it(reply: dict[str, Any]) -> dict[str, Any]:
        return {"after it": NOTHING_CHANGED} if reply.get("changed") is False else {}

    def step(ctx: CapabilityContext) -> None:
        if ctx.web is None:
            return
        ctx.web.browsed += 1
        if ctx.web.browsed > STEPS:
            raise BrowserError(f"{STEPS} steps in the browser are the limit for one question. Say what is done and what is missing", "limit")

    def shows(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        now = browser.ask("status")
        same = output["_seen"] in ({"page": without_query(now["url"]), "hash": seen} for seen in ("", now["hash"]))
        return VerificationResult(same, f"the window shows {site_of(now['url'])}" if same else "the window shows another page by now. Read it again")

    def run_open(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        url = address(ctx, args)
        step(ctx)
        return result(ctx, browser.open(url, ctx.cancel_token))

    def run_read(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        step(ctx)
        return result(ctx, browser.ask("read", timeout_s=LOOK_S, cancel=ctx.cancel_token), find=args.get("find") or "", part=args["part"])

    def run_click(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        wanted = control(ctx, args)
        step(ctx)
        reply = browser.ask("click", ref=args["control"], expect=wanted["print"], timeout_s=LOOK_S, cancel=ctx.cancel_token)
        return result(ctx, reply, {"pressed": reply.get("pressed", wanted["name"]), "_print": reply.get("print", wanted["print"]), **came_of_it(reply)})

    def run_type(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
        wanted = control(ctx, args)
        step(ctx)
        reply = browser.ask("type", ref=args["control"], text=args["text"], enter=args["enter"], expect=wanted["print"], timeout_s=TYPE_S, cancel=ctx.cancel_token)
        if "holds" not in reply:  # the page has put up a question in the middle of it
            raise BrowserError(f"the page asked {json.dumps(reply['view'].get('question', ''), ensure_ascii=False)} before all was typed. Only the user "
                               "answers that, in the window", "question")
        did = {"typed_into": wanted["name"], "holds": reply["holds"], **({"pressed": "Enter"} if args["enter"] else {}), **came_of_it(reply)}
        return result(ctx, reply, {**did, "_print": reply["print"]})

    def did_that(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
        """That the right control was reached. What the site made of it is on the page, for the model and the user to read."""
        wanted = control(ctx, args)
        if output["_print"] != wanted["print"]:
            return VerificationResult(False, "another control was reached than the one that was approved")
        if "holds" in output and not _same_text(output["holds"], args["text"]):
            return VerificationResult(False, "the field holds something else than what was approved")
        did = f"{'typed into' if 'holds' in output else 'pressed'} {wanted['name']!r}"
        return VerificationResult(True, f"{did}, and nothing on the page changed" if "after it" in output else f"{did}. Whether the site did what was wanted is on the page")

    def about(wanted: dict[str, Any]) -> dict[str, Any]:
        return {**({"next to it": wanted["near"]} if wanted["near"] else {}), "page": without_query(wanted["page"]), "on": WINDOW}

    def open_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        effect = f"open {address(ctx, args)}"
        problem = "" if browser.running() else browser.missing()
        if problem:
            raise BrowserError(f"{problem}. The user can type: sakura browser setup", "missing")
        return {"effect": effect, "mutates": False, "on": WINDOW, **looking(ctx)}

    def read_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        page = without_query(browser.ask("status")["url"])
        return {"effect": f"read the page {page}", "mutates": False, "on": WINDOW, **looking(ctx)}

    def click_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        wanted = control(ctx, args)
        if wanted["field"]:
            raise BrowserError(f"{args['control']} is a field or a list: use {TYPE_ID} with the text or the choice")
        if wanted["disabled"]:
            raise BrowserError(f"the page does not let {wanted['name']!r} be pressed now")
        site = site_of(wanted["page"])
        if wanted["plain"]:
            return {"effect": f"follow the link {wanted['name']!r} on {site}", "mutates": False, "leads to": without_query(wanted["leads_to"]), "on": WINDOW, **looking(ctx)}
        return {"effect": f"press {wanted['name']!r} on {site}{_again(wanted, 'pressed it', 'do the same thing')}", "mutates": True, **about(wanted)}

    def type_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
        wanted = control(ctx, args)
        if wanted["secret"]:
            raise BrowserError(f"{wanted['name']!r} is for a password, a code or a card. Only the user fills that in: ask them to do it in the window")
        if not wanted["field"]:
            raise BrowserError(f"{args['control']} is not a field: use {CLICK_ID}")
        if wanted["disabled"]:
            raise BrowserError(f"the page does not let {wanted['name']!r} be filled in now")
        does = "choose this in the list" if wanted["list"] else "type this into"
        then = ", then press Enter" + _again(wanted, "sent this text there", "send it") if args["enter"] else ""
        return {"effect": f"{does} {wanted['name']!r} on {site_of(wanted['page'])}{then}", "text": args["text"], "mutates": True, **about(wanted)}

    numbered = ArgSpec("str", "Its number on the page, such as e12", required=True, pattern=r"\[?(?:(?:f\d+)?e)?\d{1,6}\]?")
    common = {"permission": "browser", "timeout_s": TYPE_S + 10, "alone": True, "log_fn": for_the_log}
    looks = {"idempotency": "changes nothing in Sakura; safe to repeat", "rollback": "none; the site has seen the visit"}
    acts = {"idempotency": "not safe to repeat", "rollback": "none; what the site did stays done"}
    return [
        Capability(
            id=OPEN_ID,
            description="Open a page in the browser window and read it",
            args={"address": ArgSpec("str", "An address the user gave, a site they named, or the number of a found page", required=True, pattern=r"\S{1,2000}")},
            risk=frozenset({"external"}), **common, **looks,
            preview_fn=open_preview,
            run_fn=run_open, verify_fn=shows,
        ),
        Capability(
            id=READ_ID,
            description="Read the page that the window shows now",
            args={
                "find": ArgSpec("str", "Only the parts with these words", pattern=r".{0,200}"),
                "part": ArgSpec("int", "Which part of a long page", default=1, min_value=1, max_value=200),
            },
            risk=frozenset({"external"}), **common, **looks,
            preview_fn=read_preview,
            run_fn=run_read, verify_fn=shows,
        ),
        Capability(
            id=CLICK_ID,
            description="Follow a link or press a button on that page",
            args={"control": numbered},
            risk=frozenset({"external"}), **common, **acts,
            dynamic_risk_fn=lambda args, ctx: frozenset() if control(ctx, args)["plain"] else frozenset({"modify"}),
            normalize_fn=_number,
            binding_fn=lambda args, ctx: control(ctx, args)["print"],
            preview_fn=click_preview, run_fn=run_click, verify_fn=did_that,
        ),
        Capability(
            id=TYPE_ID,
            description="Fill in a field of that page, or choose from a list",
            args={
                "control": numbered,
                "text": ArgSpec("str", "What it should hold then", required=True, pattern=r".{1,400}"),
                "enter": ArgSpec("bool", "Press Enter afterwards", default=False),
            },
            risk=frozenset({"external", "modify"}), **common, **acts,
            normalize_fn=_number,
            binding_fn=lambda args, ctx: control(ctx, args)["print"],
            preview_fn=type_preview, run_fn=run_type, verify_fn=did_that,
        ),
    ]
