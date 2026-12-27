"""Open a program with a window, and give a file another name. Both used to need a free-form shell command, which stops a program after two
minutes and cannot be undone."""

import configparser
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, check_sensitive_path, is_sensitive_path
from .verify import VerificationResult


def _places(env: dict[str, str]) -> list[Path]:
    home = env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME", "~"), ".local/share")
    dirs = [home, *(env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"), "/var/lib/snapd/desktop", "/var/lib/flatpak/exports/share"]
    return [Path(each).expanduser() / "applications" for each in dict.fromkeys(dirs) if each]


def programs(env: dict[str, str]) -> dict[str, str]:
    """The entry (a file) of each program in the menu, with its name. The first folder that has an id wins, as on the desktop."""
    found: dict[str, tuple[str, str]] = {}
    for place in _places(env):
        for path in sorted(place.glob("*.desktop")) if place.is_dir() else []:
            if path.stem in found:
                continue
            entry = configparser.ConfigParser(interpolation=None, strict=False, delimiters=("=",))
            try:
                entry.read_string(path.read_text(encoding="utf-8", errors="replace"))
                main = entry["Desktop Entry"]
            except (OSError, KeyError, configparser.Error):
                continue
            hidden = "true" in (main.get("NoDisplay", "").lower(), main.get("Hidden", "").lower())
            found[path.stem] = (str(path), "" if hidden or main.get("Type", "Application") != "Application" else main.get("Name", path.stem))
    return {path: name for path, name in found.values() if name}


def _program(ctx: CapabilityContext, said: str) -> tuple[str, str]:
    known, want = programs(ctx.env), said.casefold().strip()
    for fits in (lambda key, name: want in (Path(key).stem.casefold(), name.casefold()), lambda key, name: want in name.casefold().split() or want in Path(key).stem.casefold().replace("_", " ").replace(".", " ").split(),
                 lambda key, name: want in name.casefold()):
        found = [(key, name) for key, name in known.items() if fits(key, name)]
        if len({name for _, name in found}) == 1:
            return found[0]
        if found:
            raise CapabilityError(f"several programs fit {said!r}: {', '.join(sorted({name for _, name in found})[:8])}")
    raise CapabilityError(f"no program in the menu is called {said!r}")


def _open(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    key, name = _program(ctx, args["program"])
    _start(ctx, ["launch", key], name)
    return {"entry": key, "name": name, "returncode": 0}


def _start(ctx: CapabilityContext, words: list[str], name: str) -> None:
    launch = shutil.which("gio", path=ctx.env.get("PATH"))
    if not launch:
        raise CapabilityError("this needs gio: sudo apt install libglib2.0-bin")
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        raise CapabilityError("there is no screen here to open it on")
    try:  # in a session of its own, so that it stays open when Sakura ends
        done = subprocess.run([launch, *words], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, start_new_session=True, check=False, cwd=str(Path.home()))
    except subprocess.TimeoutExpired as exc:
        raise CapabilityError(f"{name} did not start within 15 seconds") from exc
    if done.returncode:
        raise CapabilityError(f"{name} could not be opened")


RUNS = frozenset({".desktop", ".sh", ".bash", ".py", ".pl", ".rb", ".js", ".jar", ".exe", ".msi", ".bat", ".run", ".bin", ".appimage", ".deb", ".rpm", ".html", ".htm", ".svg", ".url"})


def _document(args: dict[str, Any]) -> Path:
    path = Path(args["path"])
    check_sensitive_path(path)
    if path.is_dir() and not path.is_symlink():
        return path  # the file manager shows it
    if path.is_symlink() or not path.is_file():
        raise CapabilityError(f"there is no such file: {path}")
    if path.suffix.lower() in RUNS or os.access(path, os.X_OK):
        raise CapabilityError(f"{path.name} may run something when it is opened, so open it yourself")
    return path


def _open_file(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path = _document(args)
    _start(ctx, ["open", str(path)], path.name)
    return {"path": str(path), "returncode": 0}


def _rename(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Path, Path]:
    source = Path(args["path"])
    name = args["name"].strip()
    if not name or name in (".", "..") or "/" in name or "\x00" in name or len(name.encode()) > 255:
        raise CapabilityError("the new name is a name, without a folder")
    target = source.with_name(name)
    if source.is_symlink() or not source.exists():
        raise CapabilityError(f"there is no such file: {source}")
    for each in (source, target):
        check_sensitive_path(each)
    if target.exists() or target.is_symlink():
        raise CapabilityError(f"{target.name} is there already")
    return source, target


def _rename_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    source, target = _rename(ctx, args)
    folder = source.is_dir()
    try:
        if folder:
            source.rename(target)
        else:  # a link fails when the name was taken meanwhile; a rename would replace that file
            os.link(source, target, follow_symlinks=False)
            source.unlink()
    except OSError as exc:
        raise CapabilityError(f"it could not be renamed: {exc.strerror}") from exc
    return {"from": str(source), "to": str(target), "_undo": [{"kind": "move", "from": str(target), "to": str(source)}], "_undo_summary": f"rename {source.name} to {target.name}"}


def _renamed(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    source, target = Path(output["from"]), Path(output["to"])
    good = target.exists() and not source.exists() and not is_sensitive_path(target)
    return VerificationResult(good, "it has the new name" if good else "the names are not as they should be")


def opening_capabilities() -> list[Capability]:
    shared = {"risk": frozenset({"modify"}), "timeout_s": 20.0, "on_shelf": True}
    return [
        Capability(
            id="programs.open", description="Open a program with a window, such as Firefox or the calculator.",
            args={"program": ArgSpec("str", "its name in the menu", required=True, max_length=80)}, permission="start a program from the menu", idempotency="may open a second window", rollback="close its window",
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"open {_program(ctx, args['program'])[1]}"}, run_fn=_open,
            verify_fn=lambda ctx, args, output: VerificationResult(output["returncode"] == 0 and output["entry"] in programs(ctx.env), "the desktop started it"),
            answer_fn=lambda ctx, args, output: f"{output['name']} is open.", phrases=("open", "start", "launch", "run the program"), **shared),
        Capability(
            id="files.open", description="Open a document, picture, film or folder of the owner in the program that is meant for it. To answer a question about it, read it in place of opening it.",
            args={"path": ArgSpec("str", "the file or folder", required=True)}, permission="open a file on the screen", idempotency="may open a second window", rollback="close its window",
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"open {_document(args)} in its program"}, run_fn=_open_file,
            verify_fn=lambda ctx, args, output: VerificationResult(output["returncode"] == 0 and Path(output["path"]).exists(), "the desktop opened it"),
            answer_fn=lambda ctx, args, output: f"{Path(output['path']).name} is open.", phrases=("open", "open the file", "open the folder", "show me the picture", "play"), **shared),
        Capability(
            id="files.rename", description="Give a file or folder another name in the same folder. Nothing is overwritten.",
            args={"path": ArgSpec("str", "the file", required=True), "name": ArgSpec("str", "the new name, with its ending", required=True, max_length=255)},
            permission="rename a file", idempotency="not safe to repeat", rollback="?undo", preview_fn=lambda args, ctx: (lambda pair: {"mutates": True, "effect": f"rename {pair[0]} to {pair[1].name}"})(_rename(ctx, args)),
            run_fn=_rename_run, verify_fn=_renamed, answer_fn=lambda ctx, args, output: f"{Path(output['from']).name} is now {Path(output['to']).name}. ?undo takes it back.", phrases=("rename", "change the name"), **shared),
    ]
