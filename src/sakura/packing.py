"""Archives are unpacked and made, and files that are there twice are found.

An archive comes from somebody else. Nothing in it may land outside its own new folder, and one that would fill the disk is refused.
"""

import hashlib
import os
import re
import shutil
import stat
import tarfile
import tempfile
import time
import zipfile
from collections import defaultdict
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, check_sensitive_path, is_sensitive_path
from .doing import _recent
from .opening import _movable
from .proc import run_process
from .instant_caps import SKIP_DIRS
from .undo import UndoError, move_to_trash
from .verify import VerificationResult

ENDINGS = (".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar")
MOST_FILES, MOST_BYTES = 50_000, 20 * 1024**3
COPY = re.compile(r"(?: ?\(\d+\)| ?-? ?copy(?: ?\d+)?|_\d)$", re.I)


def size(count: float) -> str:
    for unit in ("bytes", "kB", "MB", "GB"):
        if count < 1000 or unit == "GB":
            return f"{count:.0f} {unit}" if unit == "bytes" or count >= 10 else f"{count:.1f} {unit}"
        count /= 1000
    return ""


def _path(ctx: CapabilityContext, text: str) -> Path:
    path = Path(text).expanduser()
    cwd = Path(ctx.cwd)
    path = path if path.is_absolute() else cwd / path
    if not path.exists() and path.is_relative_to(cwd):  # "Downloads/code.zip" said in some other folder
        path = Path.home() / path.relative_to(cwd)
    check_sensitive_path(path)
    return path


# unpacking


def _archive(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Path, Path]:
    if args.get("path"):
        path = _path(ctx, args["path"])
    else:
        found = [Path(each["path"]) for ending in ("zip", "gz", "tgz", "xz", "bz2", "tar") for each in _recent(ctx, {"ending": ending})["items"]]
        found = sorted((each for each in found if each.name.lower().endswith(ENDINGS)), key=lambda each: -each.stat().st_mtime)
        if not found:
            raise CapabilityError("there is no zip or tar file from the last 30 days in Downloads. Say which file it is")
        path = found[0]
    if path.is_symlink() or not path.is_file():
        raise CapabilityError(f"there is no such file: {path}")
    ending = next((each for each in ENDINGS if path.name.lower().endswith(each)), "")
    if not ending:
        raise CapabilityError(f"{path.name} is not a zip or tar file")
    target = path.with_name(path.name[: -len(ending)] or "unpacked")
    if target.exists() or target.is_symlink():
        raise CapabilityError(f"{target} is there already")
    return path, target


def _inside(name: str) -> None:
    parts = PurePosixPath(name.replace("\\", "/"))
    if parts.is_absolute() or ".." in parts.parts or re.match(r"[A-Za-z]:", name) or "\0" in name:
        raise CapabilityError(f"the archive wants to write outside its folder ({name[:80]!r}), so it is not unpacked")


def _contents(path: Path) -> list[tuple[str, int]]:
    """Names and sizes, once nothing speaks against unpacking it."""
    try:
        if path.name.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as archive:
                rows = []
                for each in archive.infolist():
                    if each.flag_bits & 1:
                        raise CapabilityError(f"{path.name} has a password, so open it yourself")
                    if stat.S_ISLNK(each.external_attr >> 16):
                        raise CapabilityError(f"{path.name} has links in it, so it is not unpacked")
                    if not each.is_dir():
                        rows.append((each.filename, each.file_size))
        else:
            with tarfile.open(path) as archive:
                rows = []
                for each in archive:
                    if len(rows) > MOST_FILES:
                        break
                    if not (each.isfile() or each.isdir()):
                        raise CapabilityError(f"{path.name} has links or devices in it, so it is not unpacked")
                    if each.isfile():
                        rows.append((each.name, each.size))
                    else:
                        _inside(each.name)
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, OSError, NotImplementedError) as exc:
        raise CapabilityError(f"{path.name} cannot be read: {exc}") from exc
    for name, _size in rows:
        _inside(name)
    whole = sum(each for _name, each in rows)
    if not rows:
        raise CapabilityError(f"{path.name} is empty")
    if len(rows) > MOST_FILES or whole > MOST_BYTES:
        raise CapabilityError(f"{path.name} holds more than {MOST_FILES} files or {size(MOST_BYTES)}")
    if whole > shutil.disk_usage(path.parent).free * 0.9:
        raise CapabilityError(f"{path.name} needs {size(whole)}, and the disk has not enough room")
    return rows


def _unpack_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    path, target = _archive(ctx, args)
    rows = _contents(path)
    return {"mutates": True, "effect": f"unpack {path.name} into the new folder {target.name}: {len(rows)} file{'s' if len(rows) != 1 else ''}, {size(sum(each for _name, each in rows))}", "first": [name[:100] for name, _size in rows[:5]], "folder": str(target)}


def _unpack(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    path, target = _archive(ctx, args)
    rows = _contents(path)
    part, room = target.with_name(f".{target.name}.part"), sum(each for _name, each in rows)
    part.mkdir()
    try:
        opened: Any = zipfile.ZipFile(path) if path.name.lower().endswith(".zip") else tarfile.open(path)
        with opened as archive:
            for name, _size in rows:
                if ctx.cancel_token.is_cancelled():
                    raise CapabilityError("stopped, and nothing of it was kept")
                goal = part.joinpath(*PurePosixPath(name.replace("\\", "/")).parts)
                goal.parent.mkdir(parents=True, exist_ok=True)
                source = archive.open(name) if isinstance(archive, zipfile.ZipFile) else archive.extractfile(name)
                with source, goal.open("xb") as out:  # never over another file of the same archive
                    while piece := source.read(1 << 20):
                        room -= len(piece)
                        if room < 0:
                            raise CapabilityError(f"{path.name} holds more than it says, so it is not unpacked")
                        out.write(piece)
        os.rename(part, target)
    except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError, RuntimeError, ValueError) as exc:
        shutil.rmtree(part, ignore_errors=True)
        raise exc if isinstance(exc, CapabilityError) else CapabilityError(f"{path.name} could not be unpacked: {exc}") from exc
    except BaseException:
        shutil.rmtree(part, ignore_errors=True)
        raise
    return {"folder": str(target), "files": len(rows), "bytes": sum(each for _name, each in rows), "_undo": [{"kind": "trash", "path": str(target)}], "_undo_summary": f"unpack {path.name}"}


def _unpacked(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    there = [each for each in Path(output["folder"]).rglob("*") if each.is_file()]
    good = len(there) == output["files"] and sum(each.stat().st_size for each in there) == output["bytes"]
    return VerificationResult(good, f"{len(there)} files are in the folder" if good else "the folder does not hold what the archive has")


# packing


def _to_pack(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[list[Path], Path, list[tuple[Path, Path]]]:
    """What was named, the archive, and each file with its name in there."""
    sources = list(dict.fromkeys(_path(ctx, each) for each in (args["path"], *(args.get("more") or []))))
    files = [pair for source in sources for pair in _files_of(source)]
    first = sources[0]
    name = first.name if first.is_dir() else first.stem
    if len(sources) > 1:
        name += f" and {(sources[1].name if sources[1].is_dir() else sources[1].stem) if len(sources) == 2 else f'{len(sources) - 1} more'}"
    target = first.with_name(name + ".zip")
    if target.exists() or target.is_symlink():
        raise CapabilityError(f"{target} is there already")
    if len({inside for _file, inside in files}) != len(files):
        raise CapabilityError("two of them have the same name, so one would hide the other in the archive")
    if len(files) > MOST_FILES or sum(each.stat().st_size for each, _inside in files) > MOST_BYTES:
        raise CapabilityError(f"that is more than {MOST_FILES} files or {size(MOST_BYTES)}")
    return sources, target, files


def _files_of(source: Path) -> list[tuple[Path, Path]]:
    if source.is_symlink() or not source.exists():
        raise CapabilityError(f"there is no such file or folder: {source}")
    if source.resolve() in (Path.home(), Path("/")):
        raise CapabilityError("say one folder, not the whole home folder")
    files = [source] if source.is_file() else sorted(each for each in source.rglob("*") if each.is_file() and not each.is_symlink() and not is_sensitive_path(each))
    if not files:
        raise CapabilityError(f"{source} has no files in it")
    return [(each, each.relative_to(source.parent)) for each in files]


def _folder(path: Path) -> str:
    home = Path.home()
    return "the home folder" if path.parent == home else str(path.parent.relative_to(home)) if path.is_relative_to(home) else str(path.parent)


def _pack_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    sources, target, files = _to_pack(ctx, args)
    return {"mutates": True, "effect": f"make {target.name} in {_folder(target)} from {', '.join(each.name + (f' in {_folder(each)}' if each.parent != target.parent else '') for each in sources)}: {len(files)} file{'s' if len(files) != 1 else ''}, {size(sum(each.stat().st_size for each, _inside in files))}", "file": str(target)}


def _pack(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    _sources, target, files = _to_pack(ctx, args)
    part = target.with_name(f".{target.name}.part")
    try:
        with zipfile.ZipFile(part, "x", zipfile.ZIP_DEFLATED, strict_timestamps=False) as archive:
            for each, inside in files:
                archive.write(each, inside)
        os.link(part, target)  # fails when the name was taken meanwhile
    except OSError as exc:
        raise CapabilityError(f"{target.name} could not be made: {exc}") from exc
    finally:
        part.unlink(missing_ok=True)
    return {"file": str(target), "files": len(files), "bytes": target.stat().st_size, "_undo": [{"kind": "trash", "path": str(target)}], "_undo_summary": f"make {target.name}"}


def _packed(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    try:
        with zipfile.ZipFile(output["file"]) as archive:
            good = archive.testzip() is None and len(archive.namelist()) == output["files"]
    except (OSError, zipfile.BadZipFile):
        good = False
    return VerificationResult(good, "the archive is whole" if good else "the archive is not as it should be")


# the same file twice


def _digest(path: Path) -> str:
    whole = hashlib.sha256()
    with path.open("rb") as handle:
        while piece := handle.read(1 << 20):
            whole.update(piece)
    return whole.hexdigest()


def _keep_first(path: Path) -> tuple[Any, ...]:
    """The one that stays: without `(1)` or `copy` in its name, then the oldest."""
    return bool(COPY.search(path.stem)), path.stat().st_mtime, len(str(path)), str(path)


def same_files(root: Path, *, within: float = 90.0) -> tuple[list[list[Path]], bool]:
    """Groups of files with the same content, the ones that take the most room first, and whether all were looked at."""
    began, by_size, seen, whole = time.monotonic(), defaultdict(list), 0, True
    for current, folders, names in os.walk(root, followlinks=False):
        folders[:] = [each for each in folders if not each.startswith(".") and each not in SKIP_DIRS and not is_sensitive_path(Path(current) / each)]
        for name in names:
            path = Path(current) / name
            if name.startswith(".") or path.is_symlink() or is_sensitive_path(path):
                continue
            seen += 1
            try:
                facts = path.stat()
            except OSError:
                continue
            if stat.S_ISREG(facts.st_mode) and facts.st_size:
                by_size[facts.st_size].append((path, (facts.st_dev, facts.st_ino)))
        if seen > MOST_FILES:
            whole = False
            break
    groups = []
    for _size, rows in sorted(by_size.items(), reverse=True):
        rows = list({inode: (path, inode) for path, inode in rows}.values())  # two names of one file take no more room
        if len(rows) < 2:
            continue
        if time.monotonic() - began > within:
            whole = False
            break
        by_content = defaultdict(list)
        for path, _inode in rows:
            try:
                by_content[_digest(path)].append(path)
            except OSError:
                continue
        groups += [sorted(each, key=_keep_first) for each in by_content.values() if len(each) > 1]
    groups.sort(key=lambda each: -each[0].stat().st_size * (len(each) - 1))
    return groups, whole


def _root(ctx: CapabilityContext, args: dict[str, Any]) -> Path:
    root = _path(ctx, args.get("path") or str(Path.home() / "Downloads"))
    if not root.is_dir():
        raise CapabilityError(f"there is no such folder: {root}")
    return root


def _twice(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root = _root(ctx, args)
    groups, whole = same_files(root)
    return {"folder": str(root), "count": sum(len(each) - 1 for each in groups), "bytes": sum(each[0].stat().st_size * (len(each) - 1) for each in groups), "all": whole,
            "groups": [{"keep": str(each[0]), "extra": [str(one) for one in each[1:21]], "bytes": each[0].stat().st_size} for each in groups[:50]]}


def _twice_checked(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(len({_digest(Path(one)) for one in (each["keep"], *each["extra"])}) == 1 for each in output["groups"][:5])
    return VerificationResult(good, "the largest ones were compared again" if good else "a file changed meanwhile")


def _twice_said(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> list[str]:
    name = Path(output["folder"]).name
    rest = [] if output["all"] else ["Not everything was looked at: there is too much."]
    if not output["count"]:
        return [f"No file is in {name} twice.", *rest]
    return [f"{output['count']} file{'s are' if output['count'] != 1 else ' is'} in {name} more than once and take{'s' if output['count'] == 1 else ''} {size(output['bytes'])}.",
            *(f"- {Path(each['keep']).name}, {len(each['extra']) + 1} times" for each in output["groups"][:8]), *rest]


def _extras(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Path, list[list[Path]]]:
    root = _root(ctx, args)
    groups, _whole = same_files(root)
    groups = groups[:200]
    if not groups:
        raise CapabilityError(f"no file is in {root} twice")
    return root, groups


def _clear_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root, groups = _extras(ctx, args)
    count = sum(len(each) - 1 for each in groups)
    return {"mutates": True, "effect": f"move {count} file{'s' if count != 1 else ''} that {'are' if count != 1 else 'is'} in {root.name} more than once to the trash, {size(sum(each[0].stat().st_size * (len(each) - 1) for each in groups))}. One of each stays",
            "first": [f"{', '.join(one.name for one in each[1:4])} (stays: {each[0].name})" for each in groups[:5]]}


def _clear(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root, groups = _extras(ctx, args)
    moved, undo = [], []
    for stays, *extra in groups:
        for path in extra:
            try:
                there = move_to_trash(path, ctx.env)
            except (UndoError, OSError, CapabilityError):
                continue
            moved.append({"path": str(path), "stays": str(stays)})
            undo.append({"kind": "restore_trash", "path": str(path), "trash_file": there["trash_file"], "trash_info": there["trash_info"]})
    if not moved:
        raise CapabilityError("none of them could be moved")
    return {"folder": str(root), "moved": moved, "_undo": undo, "_undo_summary": f"move {len(moved)} extra file{'s' if len(moved) != 1 else ''} in {root.name} to the trash"}


def _cleared(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    good = all(not Path(each["path"]).exists() and Path(each["stays"]).is_file() for each in output["moved"])
    return VerificationResult(good, "one of each is there, the others are in the trash" if good else "the files are not as they should be")


# a copy, a PDF, and how big something is


def _to_copy(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Path, Path, list[tuple[Path, Path]]]:
    source = _path(ctx, args["path"])
    files = _files_of(source)
    folder = _path(ctx, args["folder"]) if args.get("folder") else source.parent
    name = " ".join(str(args.get("name") or "").split()) or (source.name if folder != source.parent else f"{source.stem if source.is_file() else source.name} copy{source.suffix if source.is_file() else ''}")
    if "/" in name or name.startswith("."):
        raise CapabilityError("the name of the copy is a plain name, and the folder goes into folder")
    if source.is_file() and not Path(name).suffix:
        name += source.suffix
    target = folder / name
    for each in (source, target):
        _movable(each)
    if folder.exists() and not folder.is_dir():
        raise CapabilityError(f"{folder.name} is a file and no folder")
    if not folder.exists() and not folder.parent.is_dir():
        raise CapabilityError(f"there is no folder {folder.parent}")
    if source.is_dir() and folder.resolve().is_relative_to(source.resolve()):
        raise CapabilityError("a folder cannot be copied into itself")
    if target.exists() or target.is_symlink():
        raise CapabilityError(f"there is a {name} in {folder.name} already, and nothing is overwritten")
    whole = sum(each.stat().st_size for each, _inside in files)
    if len(files) > MOST_FILES or whole > MOST_BYTES:
        raise CapabilityError(f"that is more than {MOST_FILES} files or {size(MOST_BYTES)}")
    if whole > shutil.disk_usage(folder if folder.is_dir() else folder.parent).free * 0.9:
        raise CapabilityError(f"there is no room for {size(whole)} more")
    return source, target, files


def _copy_effect(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    source, target, files = _to_copy(ctx, args)
    named = "" if target.name == source.name else f" as {target.name}"
    return {"mutates": True, "effect": f"copy {source.name} in {_folder(source)}{f', {len(files)} files,' if source.is_dir() else ''} to {'' if target.parent.is_dir() else 'the new folder '}{_folder(target)}{named}"}


def _copy(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    source, target, files = _to_copy(ctx, args)
    made = not target.parent.is_dir()
    part = target.with_name(f".{target.name}.part")
    try:
        target.parent.mkdir(exist_ok=True)
        if source.is_file():
            with part.open("xb") as out, source.open("rb") as inside:
                shutil.copyfileobj(inside, out)
            shutil.copystat(source, part)
            os.link(part, target)  # fails when the name was taken meanwhile
        else:
            part.mkdir()
            for each, inside in files:
                to = part / inside.relative_to(source.name)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(each, to, follow_symlinks=False)
            part.rename(target)
    except OSError as exc:
        if made and target.parent.is_dir() and not any(each != part for each in target.parent.iterdir()):
            shutil.rmtree(part, ignore_errors=True) if part.is_dir() else part.unlink(missing_ok=True)
            target.parent.rmdir()
        raise CapabilityError(f"it could not be copied: {exc.strerror or exc}") from exc
    finally:
        shutil.rmtree(part, ignore_errors=True) if part.is_dir() else part.unlink(missing_ok=True)
    return {"from": str(source), "to": str(target), "files": len(files), "bytes": sum(each.stat().st_size for each, _inside in files), "_undo": [{"kind": "trash", "path": str(target)}], "_undo_summary": f"copy {source.name} to {target.parent.name}"}


def _copied(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    target = Path(output["to"])
    there = [target] if target.is_file() else [each for each in target.rglob("*") if each.is_file()]
    good = len(there) == output["files"] and sum(each.stat().st_size for each in there) == output["bytes"] and Path(output["from"]).exists()
    return VerificationResult(good, "the copy is as big as what was copied" if good else "the copy is not whole")


PAPERS = (".docx", ".doc", ".odt", ".rtf", ".txt", ".xlsx", ".xls", ".ods", ".csv", ".pptx", ".ppt", ".odp", ".png", ".jpg", ".jpeg")


def _to_print(ctx: CapabilityContext, args: dict[str, Any]) -> tuple[Path, Path]:
    source = _path(ctx, args["path"])
    target = source.with_suffix(".pdf")
    for each in (source, target):
        _movable(each)
    if source.is_symlink() or not source.is_file():
        raise CapabilityError(f"there is no such file: {source}")
    if source.suffix.lower() == ".pdf":
        raise CapabilityError(f"{source.name} is a PDF already")
    if source.suffix.lower() not in PAPERS:
        raise CapabilityError(f"only these become a PDF: {', '.join(PAPERS)}")
    if target.exists() or target.is_symlink():
        raise CapabilityError(f"{target.name} is there already, and nothing is overwritten")
    for program, package in (("soffice", "libreoffice"), ("bwrap", "bubblewrap")):
        if not shutil.which(program, path=ctx.env.get("PATH")):
            raise CapabilityError(f"this needs {program}, which is not installed (package {package})")
    return source, target


def _pdf(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    """LibreOffice, sealed: it sees this one file and no network, because a document may name pictures from anywhere."""
    source, target = _to_print(ctx, args)
    with tempfile.TemporaryDirectory(prefix="sakura-pdf-") as made:
        argv = ["bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr"]
        for name in ("/lib", "/lib64", "/bin"):
            argv += ["--symlink", os.readlink(name), name] if Path(name).is_symlink() else ["--ro-bind-try", name, name]
        for name in ("/etc/libreoffice", "/etc/fonts", "/opt/libreoffice"):
            argv += ["--ro-bind-try", name, name]
        argv += ["--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "LANG", "C.UTF-8", "--ro-bind", str(source), f"/in/paper{source.suffix.lower()}", "--bind", made, "/out",
                 "soffice", "--headless", "--norestore", "-env:UserInstallation=file:///tmp/profile", "--convert-to", "pdf", "--outdir", "/out", f"/in/paper{source.suffix.lower()}"]
        done = run_process(argv, timeout_s=180.0, env=ctx.env, cancel_token=ctx.cancel_token)
        paper = Path(made) / "paper.pdf"
        if done.cancelled or done.timed_out or not paper.is_file() or not paper.read_bytes().startswith(b"%PDF"):
            raise CapabilityError("it was stopped" if done.cancelled else "it took too long" if done.timed_out else f"LibreOffice made no PDF of it: {(done.stderr or done.stdout or 'it said nothing').strip().splitlines()[-1][:200]}")
        try:
            with target.open("xb") as out:
                out.write(paper.read_bytes())
        except OSError as exc:
            raise CapabilityError(f"{target.name} could not be written: {exc.strerror}") from exc
    return {"file": str(target), "bytes": target.stat().st_size, "_undo": [{"kind": "trash", "path": str(target)}], "_undo_summary": f"make {target.name}"}


def _named(ctx: CapabilityContext, text: str) -> Path:
    """ "My documents folder" is ~/Documents."""
    path = _path(ctx, text)
    plain = re.sub(r"^(?:the|my) | (?:folder|directory)$", "", " ".join(Path(text).name.lower().split()))
    return path if path.exists() else next((each for each in sorted(Path.home().iterdir()) if each.name.lower() == plain and each.is_dir()), path)


def _how_big(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    source = _named(ctx, args["path"])
    if not source.exists():
        raise CapabilityError(f"there is no such file or folder: {source}. Look for it with files.search")
    check_sensitive_path(source)
    files = [source] if source.is_file() else [each for each in source.rglob("*") if each.is_file() and not each.is_symlink()]
    return {"path": str(source), "files": len(files), "folder": source.is_dir(), "bytes": sum(each.stat().st_size for each in files)}


def packing_capabilities() -> list[Capability]:
    def make(name: str, says: str, args: dict[str, ArgSpec], effect: Callable[..., dict[str, Any]], run: Any, verify: Any, answer: Any, undo: str, phrases: tuple[str, ...], examples: Any = (), looks: bool = False) -> Capability:
        def binding(given: dict[str, Any], ctx: CapabilityContext) -> str:
            try:
                return hashlib.sha256(repr(sorted(effect(given, ctx).items())).encode()).hexdigest()
            except (CapabilityError, OSError):
                return "none"

        return Capability(id=name, description=says, args=args, risk=frozenset({"read" if looks else "modify"}), path_args=("more",) if "more" in args else ("path", "folder") if "folder" in args else (), permission="read files" if looks else "write files in one folder", idempotency="read-only; safe to retry" if looks else "look first whether it is still needed",
                          rollback=undo, preview_fn=effect, run_fn=run, verify_fn=verify, answer_fn=answer, timeout_s=300.0, on_shelf=True, phrases=phrases, examples=examples, **({} if looks else {"binding_fn": binding}))

    return [
        make("files.unpack", "Unpack a zip or tar file into a new folder beside it.", {"path": ArgSpec("str", "the archive; without it the newest one in Downloads", max_length=4096)}, _unpack_effect, _unpack, _unpacked,
             lambda ctx, args, output: f"Unpacked: {output['files']} file{'s' if output['files'] != 1 else ''} in the folder {Path(output['folder']).name}.", "sakura undo", ("unzip", "extract", "unpack", "zip file", "archive")),
        make("files.pack", "Make a zip file from files or folders.", {"path": ArgSpec("str", "the file or folder", required=True, max_length=4096), "more": ArgSpec("list[str]", "other files or folders that go into the same zip", max_items=50)}, _pack_effect, _pack, _packed,
             lambda ctx, args, output: f"{Path(output['file']).name} is there, {size(output['bytes'])}.", "sakura undo", ("zip the folder", "compress", "make a zip", "archive")),
        make("files.copy", "Copy a file or folder of the owner into another folder, or beside itself under another name. Nothing is overwritten.",
             {"path": ArgSpec("str", "the file or folder", required=True, max_length=4096), "folder": ArgSpec("str", "the folder that the copy goes into, such as ~/Downloads; left out, it stays beside the first", max_length=4096), "name": ArgSpec("str", "another name for the copy", max_length=255)},
             _copy_effect, _copy, _copied, lambda ctx, args, output: f"{Path(output['to']).name} is in {Path(output['to']).parent.name} now, and the first one stays.", "sakura undo", ("copy the file", "copy it to", "make a copy", "a copy of", "duplicate the file")),
        make("files.to_pdf", "Make a PDF from a Word document, a spreadsheet, slides, a text or a picture. It lands beside the file.", {"path": ArgSpec("str", "the file", required=True, max_length=4096)},
             lambda args, ctx: (lambda pair: {"mutates": True, "effect": f"make {pair[1].name} in {_folder(pair[1])} from {pair[0].name}"})(_to_print(ctx, args)), _pdf,
             lambda ctx, args, output: VerificationResult(Path(output["file"]).read_bytes()[:4] == b"%PDF", "looked into the file"),
             lambda ctx, args, output: f"{Path(output['file']).name} is there, {size(output['bytes'])}.", "sakura undo", ("to pdf", "as a pdf", "into a pdf", "convert to pdf", "make a pdf", "save as pdf")),
        make("files.size", "How big a file or a folder is.", {"path": ArgSpec("str", "the file or folder", required=True, max_length=4096)}, lambda args, ctx: {"mutates": False, "effect": "look how big it is"}, _how_big,
             lambda ctx, args, output: VerificationResult(_how_big(ctx, args)["bytes"] == output["bytes"], "looked again"),
             lambda ctx, args, output: f"{Path(output['path']).name}: {size(output['bytes'])}{' in ' + str(output['files']) + ' files' if output['folder'] else ''}.", "none needed (read-only)", ("how big is", "how large is", "size of the file", "size of the folder"), looks=True),
        make("files.duplicates", "Files that are there more than once, by their content, and the room that they take.", {"path": ArgSpec("str", "the folder, else Downloads", max_length=4096)},
             lambda args, ctx: {"mutates": False, "effect": "compare the files in a folder"}, _twice, _twice_checked, _twice_said, "none needed (read-only)", ("duplicate files", "duplicates", "the same file twice"),
             (("do I have duplicate files", {}), ("find duplicate files", {}), ("show duplicate files", {}), ("do I have duplicate files in downloads", {})), looks=True),
        make("tidy.duplicates", "Move the extra copies of files that are there more than once to the trash. One of each stays.", {"path": ArgSpec("str", "the folder, else Downloads", max_length=4096)}, _clear_effect, _clear, _cleared,
             lambda ctx, args, output: f"{len(output['moved'])} extra file{'s are' if len(output['moved']) != 1 else ' is'} in the trash. One of each stays.", "sakura undo", ("remove duplicates", "delete duplicate files", "clean up duplicates")),
    ]
