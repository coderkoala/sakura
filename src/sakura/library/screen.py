"""Screen brightness through KDE's ScreenBrightness D-Bus service."""

from datetime import datetime
from pathlib import Path

from sakura import kit

SERVICE = "org.kde.ScreenBrightness"
IFACE = "org.kde.ScreenBrightness.Display"
NEEDS = {"qdbus6": "qdbus-qt6"}


def _call(ctx, path: str, member: str, *args) -> str:
    return kit.run(ctx, "qdbus6", SERVICE, path, f"{IFACE}.{member}", *args).strip()


def _displays(ctx) -> list[dict]:
    listing = kit.run(ctx, "qdbus6", SERVICE).splitlines()
    paths = sorted({
        line.strip() for line in listing
        if line.strip().startswith("/org/kde/ScreenBrightness/display")
        and line.strip().rsplit("/", 1)[-1].removeprefix("display").isdigit()
    })
    if not paths:
        raise kit.Fail("KDE does not report any screen brightness controls")
    found = []
    for path in paths:
        name = path.rsplit("/", 1)[-1]
        label = _call(ctx, path, "Label")[:80]
        internal = _call(ctx, path, "IsInternal").lower() == "true"
        try:
            maximum = int(_call(ctx, path, "MaxBrightness"))
            raw = int(_call(ctx, path, "Brightness"))
        except ValueError as exc:
            raise kit.Fail(f"KDE reported an invalid brightness value for {name}") from exc
        if maximum <= 0 or raw < 0:
            raise kit.Fail(f"KDE reported an invalid brightness value for {name}")
        found.append({"name": name, "label": label, "internal": internal, "raw": raw, "max": maximum, "percent": round(raw * 100 / maximum)})
    return found


def _internal(ctx) -> dict:
    internal = [item for item in _displays(ctx) if item["internal"]]
    if not internal:
        raise kit.Fail("KDE reports no built-in screen brightness control")
    return internal[0]


def _sysfs_percents(ctx) -> list[int]:
    percents = []
    for folder in kit.find("/sys/class/backlight/*"):
        try:
            raw = int(kit.read(f"{folder}/brightness"))
            maximum = int(kit.read(f"{folder}/max_brightness"))
        except (kit.Fail, ValueError):
            continue
        if maximum > 0:
            percents.append(round(raw * 100 / maximum))
    return percents


@kit.capability(
    "screen.brightness",
    "Show how bright each screen is",
    says=[
        "how bright is the screen",
        "what is the screen brightness",
        "what is the brightness of the screen",
        "which screen brightness is set",
        "how bright is my display",
        "screen brightness",
        "display brightness",
    ],
    needs=NEEDS,
)
def brightness(ctx):
    return {"displays": _displays(ctx)}


@brightness.check
def _(ctx, output):
    now = _displays(ctx)
    if now != output["displays"]:
        return False, "the screen brightness is " + ", ".join(f"{item['label']} {item['percent']}%" for item in now)
    # For the built-in screen, compare with the kernel backlight when it is readable.
    percents = _sysfs_percents(ctx)
    internal = [item for item in now if item["internal"]]
    if internal and percents and not any(abs(item["percent"] - seen) <= 3 for item in internal for seen in percents):
        return False, f"the kernel backlight reports {', '.join(f'{seen}%' for seen in percents)}, not {internal[0]['percent']}%"
    return True, "screens: " + ", ".join(f"{item['label']} {item['percent']}%" for item in now)


@brightness.answer
def _(ctx, output):
    return [f"Screen {item['label']}: {item['percent']}%." for item in output["displays"]]


@kit.capability(
    "screen.set_brightness",
    "Set the built-in screen brightness",
    says=[
        ("set the screen brightness to 50", {"percent": 50}),
        ("brightness 75%", {"percent": 75}),
        ("set the brightness to 80", {"percent": 80}),
        ("dim the screen to 20", {"percent": 20}),
        ("set the built-in screen brightness to 65", {"percent": 65}),
        ("make the screen brightness 90 percent", {"percent": 90}),
    ],
    args={"percent": kit.number("brightness from 5 to 100", 5, 100)},
    risk="modify",
    undo="Run it again with the brightness that was in use before. The approval card says what it is",
    needs=NEEDS,
)
def set_brightness(ctx, percent):
    screen = _internal(ctx)
    raw = max(1, round(percent * screen["max"] / 100))
    _call(ctx, f"/org/kde/ScreenBrightness/{screen['name']}", "SetBrightness", str(raw), "0")
    return {"label": screen["label"], "percent": _internal(ctx)["percent"]}


@set_brightness.preview
def _(ctx, percent):
    screen = _internal(ctx)
    return f"set the screen brightness to {percent}%. {screen['label']} is at {screen['percent']}% now"


@set_brightness.check
def _(ctx, output, percent):
    kit.wait(ctx, lambda: _internal(ctx)["percent"] == percent, seconds=2.0)
    screen = _internal(ctx)
    if screen["percent"] != percent:
        return False, f"the screen brightness is {screen['percent']}%"
    percents = _sysfs_percents(ctx)
    if percents and not any(abs(screen["percent"] - seen) <= 3 for seen in percents):
        return False, f"the kernel backlight reports {', '.join(f'{seen}%' for seen in percents)}"
    return True, f"the screen brightness is {screen['percent']}%"


def _scheme(ctx) -> str:
    """The colours in use now."""
    lines = kit.run(ctx, "plasma-apply-colorscheme", "--list-schemes").splitlines()
    return next((line.partition("(")[0].strip(" *") for line in lines if "(current" in line), "")


def _is_dark(scheme: str) -> bool:
    return "dark" in scheme.lower()


@kit.capability(
    "screen.set_theme",
    "Switch the desktop to dark or light colours: dark mode, night mode",
    says=[(text, {"look": look}) for look, other in (("dark", "light"), ("light", "dark"))
          for text in (f"turn on {look} mode", f"switch to {look} mode", f"{look} mode", f"turn off {other} mode", f"use the {look} theme", f"make the desktop {look}")],
    args={"look": kit.choice("which colours", "dark", "light")},
    risk="modify",
    undo="Run it again with the other look",
    needs={"plasma-apply-colorscheme": "plasma-workspace"},
)
def set_theme(ctx, look):
    before = _scheme(ctx)
    if _is_dark(before) != (look == "dark"):
        kit.run(ctx, "plasma-apply-colorscheme", "BreezeDark" if look == "dark" else "BreezeLight")
    return {"look": look, "before": before}


@set_theme.preview
def _(ctx, look):
    return f"switch the desktop to {look} colours. It uses {_scheme(ctx) or 'its own'} now"


@set_theme.check
def _(ctx, output, look):
    good = kit.wait(ctx, lambda: _is_dark(_scheme(ctx)) == (look == "dark"), seconds=3.0)
    return good, f"the colours are {_scheme(ctx)}"


@set_theme.answer
def _(ctx, output, look):
    return [f"The desktop is {look} now. Some programs follow after they are opened again."]


SAVER = ("org.freedesktop.ScreenSaver", "/ScreenSaver", "org.freedesktop.ScreenSaver")


def is_locked(ctx) -> bool:
    return kit.run(ctx, "busctl", "--user", "call", *SAVER, "GetActive").strip() == "b true"


@kit.capability(
    "screen.lock",
    "Lock the screen",
    says=["lock the screen", "lock the computer", "lock my computer", "lock this computer", "lock it"],
    risk="modify",
    undo="Unlock it with your password",
    needs={"busctl": "systemd"},
)
def lock(ctx):
    kit.run(ctx, "busctl", "--user", "call", *SAVER, "Lock")
    return {"locked": kit.wait(ctx, lambda: is_locked(ctx))}


@lock.preview
def _(ctx):
    return "lock the screen. Programs go on running"


@lock.check
def _(ctx, output):
    locked = is_locked(ctx)
    return locked, "the screen is locked" if locked else "the screen is not locked"


@kit.capability(
    "screen.shot",
    "Take a screenshot and keep it as a picture on this computer",
    says=[("take a screenshot", {}), ("take a screenshot of this window", {"what": "window"}), ("make a picture of the screen", {}), ("screenshot the whole screen", {"what": "everything"})],
    args={"what": kit.choice("the window in front, or everything", "everything", "window", default="everything")},
    risk="modify",
    undo="Delete the picture; the answer says where it is",
    needs={"spectacle": "kde-spectacle", "mkdir": "coreutils"},
)
def shot(ctx, what):
    folder = Path.home() / "Pictures" / "Screenshots"
    kit.run(ctx, "mkdir", "-p", folder)
    name = f"Sakura {datetime.now():%Y-%m-%d %H-%M-%S}"
    file = next(each for number in range(1, 100) if not (each := folder / f"{name}{f' {number}' if number > 1 else ''}.png").exists())  # two in one second are two pictures
    kit.run(ctx, "spectacle", "--background", "--nonotify", "--activewindow" if what == "window" else "--fullscreen", "--output", file, timeout_s=20)
    kit.wait(ctx, lambda: file.is_file() and file.stat().st_size > 0)
    return {"file": str(file)}


@shot.preview
def _(ctx, what):
    return f"take a picture of {'the window in front' if what == 'window' else 'the whole screen'} and keep it in Pictures/Screenshots"


@shot.check
def _(ctx, output, what):
    file = Path(output["file"])
    whole = file.is_file() and file.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    return whole, f"{file} is {'there' if whole else 'missing'}"
