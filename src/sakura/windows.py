"""The windows on the desktop, by the name of their program, through a small script in KDE's window manager.

The script reports through the log of the user's session. So it reports programs and states, and never the titles of windows, which can be private.
"""

import json
import re
import secrets
import tempfile

from . import kit
from .capabilities import Capability

NEEDS = {"qdbus6": "qdbus-qt6", "journalctl": "systemd"}
SCRIPTING = ("org.kde.KWin", "/Scripting")
HEAD = """const list = workspace.windowList().filter(w => w.normalWindow);
const name = w => String(w.desktopFileName || w.resourceClass).toLowerCase();
const area = w => workspace.clientArea(KWin.MaximizeArea, w);
const full = w => Math.abs(w.frameGeometry.width - area(w).width) < 3 && Math.abs(w.frameGeometry.height - area(w).height) < 3;
"""
REPORT = """console.info(MARK + JSON.stringify(list.filter(w => !w.deleted).map(w => ({program: name(w), id: String(w.internalId), front: w === workspace.activeWindow, minimized: w.minimized, maximized: full(w)}))));
"""
ACTIONS = {
    "show": "w.minimized = false; workspace.activeWindow = w;",
    "minimize": "w.minimized = true;",
    "maximize": "w.minimized = false; w.setMaximize(true, true);",
    "restore": "w.minimized = false; w.setMaximize(false, false);",
    "close": "w.closeWindow();",
}


_TERMINALS, _BROWSERS, _FILES = ("konsole", "yakuake", "kitty", "alacritty", "gnometerminal", "xterm", "wezterm", "foot", "ghostty"), ("firefox", "googlechrome", "chromium", "chromiumbrowser", "bravebrowser", "vivaldi", "librewolf", "microsoftedge"), ("dolphin", "nautilus", "thunar", "nemo")
KNOWN_AS = {  # how people call a program, when no window has that name
    "terminal": _TERMINALS, "console": _TERMINALS, "commandline": _TERMINALS, "browser": _BROWSERS, "webbrowser": _BROWSERS, "internet": _BROWSERS, "chrome": ("googlechrome", "chromium"), "filemanager": _FILES, "files": _FILES, "explorer": _FILES,
    "vscode": ("code", "codeoss", "vscodium"), "visualstudiocode": ("code", "codeoss", "vscodium"), "editor": ("kate", "code", "kwrite", "gedit", "sublimetext"), "mail": ("thunderbird", "kmail"), "email": ("thunderbird", "kmail"), "calculator": ("kcalc", "gnomecalculator"), "settings": ("systemsettings",),
    "word": ("libreofficewriter",), "excel": ("libreofficecalc",), "spreadsheet": ("libreofficecalc",),
}


def plain(name: str) -> str:
    """org.kde.konsole is konsole, and firefox_firefox (from a snap) is firefox."""
    name = name.rpartition(".")[2]
    first, _, second = name.partition("_")
    return first if first == second else name


def script(ctx, body: str) -> list[dict]:
    """Run a script and read the one line that it reports."""
    mark = f"SAKURA-{secrets.token_hex(8)} "
    with tempfile.NamedTemporaryFile("w", suffix=".js", prefix="sakura-window-") as file:
        file.write(f"const MARK = {json.dumps(mark)};\n{HEAD}{body}{REPORT}")
        file.flush()
        number = kit.run(ctx, "qdbus6", *SCRIPTING, "org.kde.kwin.Scripting.loadScript", file.name, mark.strip()).strip()
        if not number.isdigit():
            raise kit.Fail("KDE's window manager did not take the script")
        try:
            kit.run(ctx, "qdbus6", SCRIPTING[0], f"/Scripting/Script{number}", "org.kde.kwin.Script.run")
            said: list[str] = []

            def reported() -> bool:
                said[:] = [row.partition(mark)[2] for row in kit.run(ctx, "journalctl", "--user", "--since", "-20s", "--no-pager", "-o", "cat").splitlines() if mark in row]
                return bool(said)

            if kit.wait(ctx, reported, 3.0):
                return [{**each, "program": plain(each["program"])} for each in json.loads(said[0])]
        finally:
            kit.run(ctx, "qdbus6", *SCRIPTING, "org.kde.kwin.Scripting.unloadScript", mark.strip())
    raise kit.Fail("KDE's window manager did not report its windows")


def look(ctx) -> list[dict]:
    return script(ctx, "")


def pick(found: list[dict], program: str) -> dict:
    """The window in front, or the one of a program: the one in front first, then one that is open."""
    if not program:
        front = [each for each in found if each["front"]]
        if not front:
            raise kit.Fail("no window is in front")
        return front[0]
    def bare(name: str) -> str:
        return re.sub(r"[\s_-]", "", name.casefold())  # "Google Chrome" is google-chrome

    fits = [each for each in found if bare(program) and bare(program) in bare(each["program"])] or [each for each in found if bare(each["program"]) in KNOWN_AS.get(bare(program), ())]
    if not fits:
        raise kit.Fail(f"no window of {program} is open. Open: {', '.join(sorted({each['program'] for each in found})) or 'none'}")
    return sorted(fits, key=lambda each: (not each["front"], each["minimized"]))[0]


def so(found: list[dict], id: str, action: str) -> bool:
    window = next((each for each in found if each["id"] == id), None)
    if action == "close" or window is None:
        return action == "close" and window is None
    return {"show": window["front"] and not window["minimized"], "minimize": window["minimized"], "maximize": window["maximized"], "restore": not window["maximized"] and not window["minimized"]}[action]


def act(ctx, action: str, program: str) -> dict:
    window = pick(look(ctx), program)
    script(ctx, f"for (const w of list) if (String(w.internalId) === {json.dumps(window['id'])}) {{ {ACTIONS[action]} }}\n")
    kit.wait(ctx, lambda: so(look(ctx), window["id"], action), 3.0)
    return {"program": window["program"], "id": window["id"]}


PROGRAM = {"program": kit.text("the name of its program, or nothing for the window in front", 60, optional=True)}


@kit.capability(
    "windows.list",
    "Show which windows are open",
    says=["which windows are open", "what windows are open", "show my open windows", "list the open windows"],
    needs=NEEDS,
)
def opened(ctx):
    return {"windows": look(ctx)}


@opened.check
def _(ctx, output):
    now = look(ctx)
    return sorted(each["id"] for each in now) == sorted(each["id"] for each in output["windows"]) and {each["program"] for each in now} == {each["program"] for each in output["windows"]}, f"{len(now)} windows are open"


@opened.answer
def _(ctx, output):
    count: dict[str, int] = {}
    for each in output["windows"]:
        count[each["program"]] = count.get(each["program"], 0) + 1
    return "Open: " + ", ".join(f"{name}{f' ({many} windows)' if many > 1 else ''}" for name, many in count.items()) + "." if count else "No window is open."


@kit.capability(
    "windows.arrange",
    "Show, minimize, maximize or restore a window",
    says=[
        ("switch to the firefox window", {"action": "show", "program": "firefox"}), ("bring the firefox window to the front", {"action": "show", "program": "firefox"}),
        ("minimize this window", {"action": "minimize"}), ("maximize this window", {"action": "maximize"}), ("minimize the konsole window", {"action": "minimize", "program": "konsole"}),
        ("make this window smaller again", {"action": "restore"}),
    ],
    args={"action": kit.choice("what to do", "show", "minimize", "maximize", "restore"), **PROGRAM},
    risk="modify",
    undo="Restore or minimize it again",
    needs=NEEDS,
)
def arrange(ctx, action, program):
    return act(ctx, action, program or "")


@arrange.preview
def _(ctx, action, program):
    return f"{action} the window of {pick(look(ctx), program or '')['program']}"


@arrange.check
def _(ctx, output, action, program):
    done = so(look(ctx), output["id"], action)
    return done, f"{action}: {'done' if done else 'the window did not follow'}"


@kit.capability(
    "windows.close",
    "Close a window. Its program asks first when something is not saved, as far as it does so",
    says=[("close this window", {}), ("close the firefox window", {"program": "firefox"}), ("close the discord window", {"program": "discord"})],
    args=PROGRAM,
    risk="modify",
    undo="none; open the program again",
    needs=NEEDS,
)
def close(ctx, program):
    return act(ctx, "close", program or "")


@close.preview
def _(ctx, program):
    return f"close the window of {pick(look(ctx), program or '')['program']}"


@close.check
def _(ctx, output, program):
    gone = so(look(ctx), output["id"], "close")
    return gone, f"the window of {output['program']} is {'closed' if gone else 'still open; it may ask whether to save'}"


@close.answer
def _(ctx, output, program):
    return f"{output['program'].capitalize()} is closed."


def window_capabilities() -> list[Capability]:
    return [each.build() for each in (opened, arrange, close)]
