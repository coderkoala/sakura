"""Open a program with a window, and give a file another name. Both used to need a free-form shell command, which stops a program after two
minutes and cannot be undone."""

import hashlib
import configparser
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from . import kit, sites
from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, check_sensitive_path, is_sensitive_path, missing, resolve_path
from .undo import UndoError, _move_path
from .verify import VerificationResult


def _places(env: dict[str, str]) -> list[Path]:
    home = env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME", "~"), ".local/share")
    dirs = [home, *(env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":"), "/var/lib/snapd/desktop", "/var/lib/flatpak/exports/share"]
    return [Path(each).expanduser() / "applications" for each in dict.fromkeys(dirs) if each]


def programs(env: dict[str, str]) -> dict[str, str]:
    """The entry (a file) of each program in the menu, with its name."""
    return {path: name for path, name, _kind in _entries(env)}


def _entries(env: dict[str, str]) -> list[tuple[str, str, str]]:
    """File, name and kind ("Scientific Calculator") of each program. The first folder that has an id wins, as on the desktop."""
    found: dict[str, tuple[str, str, str]] = {}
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
            found[path.stem] = (str(path), "" if hidden or main.get("Type", "Application") != "Application" else main.get("Name", path.stem), main.get("GenericName", ""))
    return [each for each in found.values() if each[1]]


# What people call a program by what it is for: then it is the one that the desktop opens such things with.
STANDARD = {"browser": "x-scheme-handler/https", "web browser": "x-scheme-handler/https", "internet": "x-scheme-handler/https", "mail program": "x-scheme-handler/mailto", "email": "x-scheme-handler/mailto", "mail": "x-scheme-handler/mailto",
            "file manager": "inode/directory", "files": "inode/directory", "text editor": "text/plain", "editor": "text/plain", "music player": "audio/mpeg", "video player": "video/mp4", "image viewer": "image/png", "photo viewer": "image/jpeg"}


def _by_kind(ctx: CapabilityContext, want: str) -> list[tuple[str, str]]:
    entries = _entries(ctx.env)
    if want in STANDARD and (ask := shutil.which("xdg-mime", path=ctx.env.get("PATH"))):
        try:
            entry = subprocess.run([ask, "query", "default", STANDARD[want]], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5, check=False, env=ctx.env).stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            entry = ""
        if entry and (found := [(key, name) for key, name, _kind in entries if Path(key).name == entry]):
            return found
    for fits in (lambda kind: kind == want, lambda kind: set(want.split()) <= set(kind.split())):
        if found := [(key, name) for key, name, kind in entries if fits(kind.casefold())]:
            return found
    return []


def _program(ctx: CapabilityContext, said: str) -> tuple[str, str]:
    known, want = programs(ctx.env), said.casefold().strip()
    for fits in (lambda key, name: want in (Path(key).stem.casefold(), name.casefold()), lambda key, name: want in name.casefold().split() or want in Path(key).stem.casefold().replace("_", " ").replace(".", " ").split(),
                 lambda key, name: want in name.casefold()):
        found = [(key, name) for key, name in known.items() if fits(key, name)]
        if len({name for _, name in found}) == 1:
            return found[0]
        if found:
            raise CapabilityError(f"several programs fit {said!r}: {', '.join(sorted({name for _, name in found})[:8])}")
    found = _by_kind(ctx, want)
    if len({name for _, name in found}) == 1:
        return found[0]
    if found:
        raise CapabilityError(f"several programs fit {said!r}: {', '.join(sorted({name for _, name in found})[:8])}")
    raise CapabilityError(f"no program in the menu is called {said!r}")


def _open(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    key, name = _program(ctx, args["program"])
    _start(ctx, ["launch", key], name)
    return {"entry": key, "name": name, "returncode": 0}


def _open_site(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    _name, url = sites.address(args)
    name = sites.said(args)
    try:
        _start(ctx, ["open", url], "the site")
    except CapabilityError as exc:
        if "could not be opened" in str(exc) and not _by_kind(ctx, "browser"):
            raise CapabilityError("no browser is set as the standard one. Choose it in the system settings, under default applications") from exc
        raise
    return {"name": name, "address": url, "returncode": 0}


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


def _movable(path: Path) -> None:
    """Papers, pictures and folders of the owner. Programs start by themselves from some hidden folders, so none is a source or a target."""
    check_sensitive_path(path)
    home = Path.home().resolve()
    where = path.parent.resolve() / path.name
    drives = [Path(each) for each in ("/media", "/run/media", "/mnt")]
    base = next((each for each in (home, *drives) if where.is_relative_to(each) and where != each), None)
    if base is None:
        raise CapabilityError(f"{path} is outside your home folder and your drives")
    if any(part.startswith(".") for part in where.relative_to(base).parts):
        raise CapabilityError(f"{path} is in a hidden folder, which belongs to a program")


def _new_folder(args: dict[str, Any]) -> Path:
    folder = Path(args["path"])
    _movable(folder)
    if folder.exists() or folder.is_symlink():
        raise CapabilityError(f"{folder.name} is there already")
    if not folder.parent.is_dir():
        raise CapabilityError(f"there is no folder {folder.parent}")
    return folder


def _new_folder_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    folder = _new_folder(args)
    try:
        folder.mkdir()
    except OSError as exc:
        raise CapabilityError(f"it could not be made: {exc.strerror}") from exc
    return {"path": str(folder), "_undo": [{"kind": "trash", "path": str(folder)}], "_undo_summary": f"make the folder {folder.name}"}


WRITES = (".txt", ".md", ".csv")


WRITTEN, MOST_WRITTEN = "files.written", 50


def _own_files(ctx: CapabilityContext) -> dict[str, str]:
    """The files that were written here, with the fingerprint of what they held then."""
    row = ctx.app.db.conn.execute("SELECT value FROM session_state WHERE key = ?", (WRITTEN,)).fetchone() if ctx.app else None
    return json.loads(row[0]) if row else {}


def _keep_as_own(ctx: CapabilityContext, path: Path) -> None:
    if not ctx.app:
        return
    kept = _own_files(ctx)
    kept.pop(str(path), None)
    kept[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    ctx.app.db.conn.execute("INSERT OR REPLACE INTO session_state(key, value) VALUES(?, ?)", (WRITTEN, json.dumps(dict(list(kept.items())[-MOST_WRITTEN:]))))
    ctx.app.db.conn.commit()


def _is_own(ctx: CapabilityContext, path: Path) -> bool:
    """Written here, and by nobody else since. Only such a file may be written anew."""
    return path.is_file() and not path.is_symlink() and _own_files(ctx).get(str(path)) == hashlib.sha256(path.read_bytes()).hexdigest()


def _new_text(args: dict[str, Any], ctx: CapabilityContext) -> Path:
    path = Path(args["path"])
    _movable(path)
    if path.suffix.lower() not in WRITES:
        raise CapabilityError(f"the name has to end in {', '.join(WRITES)}")
    if path.exists() or path.is_symlink():
        own = _is_own(ctx, path)
        if not own or not args.get("again"):
            raise CapabilityError(f"{path.name} is there already, and nothing is overwritten" + (". You wrote it, and nobody changed it since: with again=true it gets the new text" if own else ""))
    if not path.parent.is_dir():
        raise CapabilityError(f"there is no folder {path.parent}")
    return path


def _new_text_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path = _new_text(args, ctx)
    before = path.read_bytes().decode("utf-8") if path.exists() else None
    try:
        with path.open("x" if before is None else "w", encoding="utf-8") as file:  # "x" fails when the name was taken meanwhile
            file.write(args["text"].rstrip("\n") + "\n")
    except OSError as exc:
        raise CapabilityError(f"it could not be written: {exc.strerror}") from exc
    _keep_as_own(ctx, path)
    if before is not None:
        return {"path": str(path), "_undo": [{"kind": "file_restore", "path": str(path), "content": before}], "_undo_summary": f"write {path.name} anew"}
    return {"path": str(path), "_undo": [{"kind": "trash", "path": str(path)}], "_undo_summary": f"write {path.name}"}


def _written(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = Path(output["path"]).read_text(encoding="utf-8") == args["text"].rstrip("\n") + "\n"
    return VerificationResult(good, "the file holds this text" if good else "the file holds something else")


def _move(args: dict[str, Any]) -> tuple[Path, Path]:
    source, folder = Path(args["path"]), Path(args["folder"])
    if source.is_symlink() or not source.exists():
        raise CapabilityError(missing(source))
    target = folder / source.name
    for each in (source, target):
        _movable(each)
    if folder.exists() and not folder.is_dir():
        raise CapabilityError(f"{folder.name} is a file and no folder")
    if not folder.exists() and not folder.parent.is_dir():
        raise CapabilityError(f"there is no folder {folder.parent}")
    if source.resolve() in (Path.home().resolve(), *folder.resolve().parents, folder.resolve()):
        raise CapabilityError("a folder cannot be moved into itself")
    if source.parent.resolve() == folder.resolve():
        raise CapabilityError(f"{source.name} is in {folder.name} already")
    if target.exists() or target.is_symlink():
        raise CapabilityError(f"there is a {target.name} in {folder.name} already")
    return source, target


def _spot(folder: Path) -> str:
    """A folder as it is said: "roof in Downloads". Outside the home folder its whole path."""
    try:
        parts = folder.relative_to(Path.home()).parts
    except ValueError:
        return f"the folder {folder}"
    if not parts:
        return "your home folder"
    return " in ".join(reversed(parts)) + (" in your home folder" if len(parts) == 1 and parts[0] not in ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Public", "Templates", "Videos") else "")


def _move_said(args: dict[str, Any]) -> str:
    source, target = _move(args)
    return f"move {source} to {'the' if target.parent.is_dir() else 'the new'} folder {target.parent}"


def _move_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    source, target = _move(args)
    made = not target.parent.is_dir()
    try:
        target.parent.mkdir(exist_ok=True)
        _move_path(source, target)
    except (OSError, UndoError) as exc:
        if made and target.parent.is_dir() and not any(target.parent.iterdir()):
            target.parent.rmdir()
        raise CapabilityError(f"it could not be moved: {exc}") from exc
    return {"from": str(source), "to": str(target), "_undo": [{"kind": "move", "from": str(target), "to": str(source)}], "_undo_summary": f"move {source.name} to {target.parent.name}"}


def _only_looks(command: str, cwd: str) -> str:
    """`cat FILE`, `git diff` and `grep -rn TODO .`: a tool reads that without asking."""
    try:
        words = shlex.split(command)
    except ValueError:
        return ""
    if re.search(r"[;&<>`$\n]", command) or not words:
        return ""
    if words[0] == "cat" and len(words) == 2 and (path := resolve_path(words[1], cwd)).is_file() and not is_sensitive_path(path):
        return f"files.read {json.dumps({'path': str(path)}, ensure_ascii=False)}"
    folder = cwd
    if words[0] == "git" and words[1:2] == ["-C"] and len(words) > 3:
        folder, words = str(resolve_path(words[2], cwd)), ["git", *words[3:]]
    if words in (["git", "diff"], ["git", "diff", "HEAD"], ["git", "--no-pager", "diff"]):
        return f"repos.look {json.dumps({'repo': folder}, ensure_ascii=False)}"
    if words[0] == "grep" and "|" not in re.sub(r"'[^']*'|\"[^\"]*\"", "", command):
        flags, rest = [each for each in words[1:] if each.startswith("-")], [each for each in words[1:] if not each.startswith("-")]
        plain = [each for each in re.split(r"\\?\|", rest[0]) if each] if rest else []
        if any("r" in each.lower() for each in flags if not each.startswith("--")) and len(rest) in (1, 2) and plain and all(re.fullmatch(r"[\w .-]+", each) for each in plain):
            where = resolve_path(rest[1] if len(rest) == 2 else ".", cwd)
            if any((each / ".git").exists() for each in (where, *where.parents)):
                return f"repos.look {json.dumps({'repo': str(where), 'words': ', '.join(plain)}, ensure_ascii=False)}"
    return ""


def _commits(command: str, cwd: str) -> str:
    """`git add FILES && git commit -m "..."`: a tool does that, shows the changes first and can take it back."""
    if re.search(r"[$`]", command):
        return ""
    words = shlex.shlex(command, posix=True, punctuation_chars=True)
    words.whitespace_split, words.commenters = True, ""
    try:
        parts: list[list[str]] = [[]]
        for word in words:
            if word in ("&&", ";"):
                parts.append([])
            else:
                parts[-1].append(word)
    except ValueError:
        return ""
    folder, files, said = Path(cwd), [], []
    for part in parts:
        if part[:1] == ["cd"] and len(part) == 2:
            folder = resolve_path(part[1], str(folder))
            continue
        if part[:2] == ["git", "-C"] and len(part) > 3:
            folder, part = resolve_path(part[2], str(folder)), ["git", *part[3:]]
        if part[:2] == ["git", "add"] and not said and len(part) > 2:
            files += [] if set(part[2:]) & {".", "-A", "--all", "-u"} else [each for each in part[2:] if each != "--"]
        elif part[:2] == ["git", "commit"] and not said and len(part) > 3 and len(part) % 2 == 0 and all(each in ("-m", "-am", "--message") for each in part[2::2]):
            said = part[3::2]
        elif part[:2] not in (["git", "log"], ["git", "status"]) or not said:
            return ""
    if not said:
        return ""
    args = {"repo": str(folder), "message": "\n\n".join(said).replace("\\n", "\n"), **({"files": files} if files else {})}
    return f"repos.commit {json.dumps(args, ensure_ascii=False)}"


def has_a_tool(command: str, cwd: str) -> str:
    """The calls that do what a shell command would, when it only makes folders, moves and renames files, or prints. "" for everything else.

    A shell command cannot be undone and needs the screen. Models write one all the same, now and then."""
    if found := _only_looks(command, cwd) or _commits(command, cwd):
        return found
    if re.search(r"[$`*?<>|{}\[\]~#\\\n]|(?<!&)&(?!&)", command.replace("~/", "")) or any((each / ".git").exists() for each in (Path(cwd), *Path(cwd).parents)):
        return ""  # a project is moved about with its own tools
    made: set[Path] = set()
    calls: list[str] = []
    try:
        for part in re.split(r"&&|;", command):
            words = shlex.split(part)
            names = [resolve_path(each, cwd) for each in words[1:] if not each.startswith("-")]
            flags = {each for each in words[1:] if each.startswith("-")}
            if not words or words[0] in ("ls", "echo", "cd") and calls:  # to look at the result, which each tool does by itself
                continue
            if words[0] == "mkdir" and flags <= {"-p", "-v", "-pv"} and names:
                made |= {each for each in names if not each.is_dir()}
            elif words[0] == "mv" and flags <= {"-n", "-v", "-i", "-nv"} and len(names) >= 2:
                *sources, target = names
                for source in sources:
                    if target in made or target.is_dir():
                        args = {"path": str(source), "folder": str(target)}
                        if target.parent.is_dir():  # else its parent is made in the same command, too
                            _move(args)
                        calls.append(f"files.move {json.dumps(args, ensure_ascii=False)}")
                    elif len(sources) == 1 and target.parent == source.parent:
                        calls.append(f"files.rename {json.dumps({'path': str(source), 'name': target.name}, ensure_ascii=False)}")
                    else:
                        return ""
            elif words[0] == "cp" and flags <= {"-n", "-v", "-i", "-r", "-R", "-a", "-p", "-nv"} and len(names) == 2 and names[0].exists() and (names[1].is_dir() or names[1].parent.is_dir() and not names[1].exists()):
                args = {"path": str(names[0]), "folder": str(names[1] if names[1].is_dir() else names[1].parent), **({} if names[1].is_dir() or names[1].name == names[0].name else {"name": names[1].name})}
                calls.append(f"files.copy {json.dumps(args, ensure_ascii=False)}")
            elif words[0] == "du" and flags <= {"-h", "-s", "-sh", "-b", "-sb"} and len(names) == 1 or words[0] == "stat" and not flags and len(names) == 1:
                calls.append(f"files.size {json.dumps({'path': str(names[0])}, ensure_ascii=False)}")
            elif words[0] in ("lp", "lpr") and not flags and len(names) == 1:
                calls.append(f"files.print {json.dumps({'path': str(_printable({'path': str(names[0])}))}, ensure_ascii=False)}")
            else:
                return ""
    except (ValueError, CapabilityError):
        return ""
    used = {Path(json.loads(each.partition(" ")[2]).get("folder", "/")) for each in calls}
    if any(not each.parent.is_dir() for each in made | used):
        return ""
    for each in sorted(made - used):
        calls.insert(0, f"files.folder {json.dumps({'path': str(each)}, ensure_ascii=False)}")
    return "; ".join(calls)


PRINTS = (".pdf", ".txt", ".md", ".png", ".jpg", ".jpeg")


def _printer(ctx: CapabilityContext) -> str:
    """The owner's usual printer, or the only one."""
    said = kit.run(ctx, "lpstat", "-d", ok=(0, 1))
    if match := re.search(r"default destination: (\S+)", said):
        return match[1]
    names = kit.run(ctx, "lpstat", "-e", ok=(0, 1)).split()
    if len(names) == 1:
        return names[0]
    raise CapabilityError(f"several printers are there and none is the usual one: {', '.join(names[:6])}" if names else "no printer is set up on this computer. The system settings have a page for printers")


def _printable(args: dict[str, Any]) -> Path:
    path = Path(args["path"])
    check_sensitive_path(path)
    if path.is_symlink() or not path.is_file():
        raise CapabilityError(missing(path))
    if path.suffix.lower() not in PRINTS:
        raise CapabilityError(f"only {', '.join(PRINTS)} can be printed from here. Open {path.name} and print it there")
    return path


def _print_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path, printer = _printable(args), _printer(ctx)
    said = kit.run(ctx, "lp", "-d", printer, "-n", str(args.get("copies") or 1), "--", str(path), timeout_s=20.0)
    match = re.search(r"request id is (\S+)", said)
    if match is None:
        raise CapabilityError("the printer did not take it")
    waits, until = "", time.monotonic() + 4.0
    while not waits and time.monotonic() < until and match[1] in _waiting(ctx):  # a printer that is off takes a moment to be missed
        time.sleep(0.5)
        waits = _why_it_waits(ctx, printer)
    return {"path": str(path), "printer": printer, "job": match[1], **({"waits": waits} if waits else {})}


def _waiting(ctx: CapabilityContext) -> dict[str, str]:
    """What is not on paper yet, by its job, with whose it is."""
    rows = [each.split() for each in kit.run(ctx, "lpstat", "-W", "not-completed", "-o", ok=(0, 1)).splitlines()]
    return {each[0]: each[1] for each in rows if len(each) > 2}


def _why_it_waits(ctx: CapabilityContext, printer: str) -> str:
    said = kit.run(ctx, "lpstat", "-l", "-p", printer, ok=(0, 1))
    if re.search(r"^printer \S+ disabled", said, re.M):
        reason = next((each.strip() for each in said.splitlines()[1:] if each.startswith("\t") and ":" not in each and each.strip() and each.strip().lower() not in ("paused", "reason unknown")), "")
        return "the printer is paused" + (f": {reason}" if reason else "")
    if re.search(r"may not exist|unavailable|not responding|unable to (?:connect|locate|find)|not connected|waiting for (?:the )?printer to|offline|no route", said, re.I):
        return "the printer does not answer. Is it switched on?"
    return ""


def _to_stop(ctx: CapabilityContext) -> list[str]:
    mine = [job for job, whose in _waiting(ctx).items() if whose in (getpass.getuser(), "unknown")]
    if not mine:
        raise CapabilityError("nothing of yours waits for the printer. What it has already taken comes out")
    return mine


def _stop_printing(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    jobs = _to_stop(ctx)
    kit.run(ctx, "cancel", *jobs)
    return {"stopped": jobs}


def _print_said(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> str:
    name = Path(output["path"]).name
    return f"{name} waits: {output['waits']}{'' if output['waits'].endswith('?') else '.'} It is printed as soon as that is solved." if output.get("waits") else f"The printer {output['printer']} has {name}."


def _print_kept(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    jobs = kit.run(ctx, "lpstat", "-W", "all", "-o", output["printer"], ok=(0, 1))
    good = any(row.split()[:1] == [output["job"]] for row in jobs.splitlines())
    return VerificationResult(good, "it is in the printer's list" if good else "the printer's list does not have it")


def opening_capabilities() -> list[Capability]:
    shared = {"risk": frozenset({"modify"}), "timeout_s": 20.0, "on_shelf": True}
    return [
        Capability(
            id="programs.open", description="Open a program with a window, such as Firefox or the calculator.",
            args={"program": ArgSpec("str", "its name in the menu", required=True, max_length=80)}, permission="start a program from the menu", idempotency="may open a second window", rollback="close its window",
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"open {_program(ctx, args['program'])[1]}"}, run_fn=_open,
            verify_fn=lambda ctx, args, output: VerificationResult(output["returncode"] == 0 and output["entry"] in programs(ctx.env), "the desktop started it"),
            answer_fn=lambda ctx, args, output: f"{output['name']} is starting.", phrases=("open", "start", "launch", "run the program"), **shared),
        Capability(
            id="programs.site", description="Open a well-known website in the owner's browser, such as YouTube, or a search on it. What the page says does not come back. Only on the owner's own words, never for a model.",
            args={"site": ArgSpec("str", "its name, such as YouTube", required=True, max_length=100), "search": ArgSpec("str", "what to search for there", max_length=150)},
            permission="open a website in the browser", idempotency="may open a second tab", rollback="close its tab", preview_fn=lambda args, ctx: {"mutates": True, "effect": f"open {sites.address(args)[0]}"}, run_fn=_open_site,
            verify_fn=lambda ctx, args, output: VerificationResult(output["returncode"] == 0 and output["address"] == sites.address(args)[1], "the browser got the address"),
            answer_fn=lambda ctx, args, output: f"{output['name']} is opening in the browser.", phrases=("open youtube", "search youtube for", "search google for", "show on the map"), owner_only=True, **{**shared, "on_shelf": False}),
        Capability(
            id="files.open", description="Open a document, picture, film or folder of the owner in the program that is meant for it. To answer a question about it, read it in place of opening it.",
            args={"path": ArgSpec("str", "the file or folder", required=True)}, permission="open a file on the screen", idempotency="may open a second window", rollback="close its window",
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"open {_document(args)} in its program"}, run_fn=_open_file,
            verify_fn=lambda ctx, args, output: VerificationResult(output["returncode"] == 0 and Path(output["path"]).exists(), "the desktop opened it"),
            answer_fn=lambda ctx, args, output: f"I have opened {Path(output['path']).name}.", phrases=("open", "open the file", "open the folder", "show me the picture", "play"), **shared),
        Capability(
            id="files.rename", description="Give a file or folder another name in the same folder. Nothing is overwritten.",
            args={"path": ArgSpec("str", "the file", required=True), "name": ArgSpec("str", "the new name, with its ending", required=True, max_length=255)},
            permission="rename a file", idempotency="not safe to repeat", rollback="?undo", preview_fn=lambda args, ctx: (lambda pair: {"mutates": True, "effect": f"rename {pair[0]} to {pair[1].name}"})(_rename(ctx, args)),
            run_fn=_rename_run, verify_fn=_renamed, answer_fn=lambda ctx, args, output: f"{Path(output['from']).name} is now {Path(output['to']).name}. ?undo takes it back.", phrases=("rename", "change the name"), **shared),
        Capability(
            id="files.move", description="Move a file or folder of the owner into another folder. The folder is made when it is not there. Nothing is overwritten.",
            args={"path": ArgSpec("str", "the file or folder", required=True), "folder": ArgSpec("str", "the folder that it goes into, such as ~/Documents/trips. A new one stands beside the file, in the same folder as it, unless the user says where", required=True)}, path_args=("path", "folder"),
            permission="move a file", idempotency="not safe to repeat", rollback="?undo", preview_fn=lambda args, ctx: {"mutates": True, "effect": _move_said(args)},
            run_fn=_move_run, verify_fn=_renamed, answer_fn=lambda ctx, args, output: f"{Path(output['to']).name} is in {_spot(Path(output['to']).parent)} now. ?undo takes it back.",
            phrases=("move the file", "move it to", "put it in the folder", "move to my documents"), **shared),
        Capability(
            id="files.print", description="Print a PDF, a text or a picture of the owner on the usual printer.",
            args={"path": ArgSpec("str", "the file", required=True), "copies": ArgSpec("int", "how many", min_value=1, max_value=20)}, permission="print a file", idempotency="prints it once more", rollback="stop it before it is on paper: cancel JOB",
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"print {_printable(args)} on {_printer(ctx)}, {args.get('copies') or 1} time{'s' if (args.get('copies') or 1) > 1 else ''}"},
            run_fn=_print_run, verify_fn=_print_kept, answer_fn=_print_said, phrases=("print", "print it", "on paper"), **shared),
        Capability(
            id="files.stop_printing", description="Take back what waits for the printer and is not on paper yet.", args={}, permission="cancel the owner's own print jobs", idempotency="safe to repeat", rollback="print it again",
            preview_fn=lambda args, ctx: (lambda jobs: {"mutates": True, "effect": f"stop {len(jobs)} print{'s' if len(jobs) > 1 else ''}: {', '.join(jobs)}"})(_to_stop(ctx)), run_fn=_stop_printing,
            verify_fn=lambda ctx, args, output: VerificationResult(not set(output["stopped"]) & set(_waiting(ctx)), "looked at the printer's list"),
            answer_fn=lambda ctx, args, output: f"Stopped. {'It is' if len(output['stopped']) == 1 else 'They are'} not printed any further.", phrases=("stop printing", "cancel the print", "cancel printing", "print job"), **shared),
        Capability(
            id="files.write", description="Write a new text file for the owner: a list, a letter or notes that they want as a file. An existing file is never changed, except one that you wrote (again).",
            args={"path": ArgSpec("str", "the new file, such as ~/Documents/shopping list.txt", required=True), "text": ArgSpec("text", "all that is in it, a list with one thing on each line", required=True, max_length=20_000),
                  "again": ArgSpec("bool", "true to replace your own file")},
            permission="write a new file", idempotency="not safe to repeat", rollback="?undo", preview_fn=lambda args, ctx: {"mutates": True, "effect": (lambda path: f"{'write anew' if path.exists() else 'write the new file'} {path}")(_new_text(args, ctx))},
            run_fn=_new_text_run, verify_fn=_written, answer_fn=lambda ctx, args, output: f"{Path(output['path']).name} is written. ?undo takes it back.",
            phrases=("write to a file", "text file", "save as a file", "write a file"), **shared),
        Capability(
            id="files.folder", description="Make a new, empty folder. To put a file into a new folder, files.move alone does both.",
            args={"path": ArgSpec("str", "the new folder, such as ~/Documents/trips", required=True)}, path_args=("path",), permission="make a folder", idempotency="not safe to repeat", rollback="?undo",
            preview_fn=lambda args, ctx: {"mutates": True, "effect": f"make the folder {_new_folder(args)}"}, run_fn=_new_folder_run,
            verify_fn=lambda ctx, args, output: VerificationResult(Path(output["path"]).is_dir(), "the folder is there"),
            answer_fn=lambda ctx, args, output: f"The folder {Path(output['path']).name} is there. ?undo takes it back.", phrases=("make a folder", "create a folder", "new folder"), **shared),
    ]
