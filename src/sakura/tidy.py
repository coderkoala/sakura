"""Tidying with a way back: sorting files, cleaning old files to Trash, batch media conversion,
and merging or splitting PDFs.

Every change:
- has a read-only preview that lists what will happen;
- always requires the owner's exact-argument approval (`always_approval=True`);
- binds the approval to the current plan (companion `binding_fn`) so a changed folder invalidates it;
- verifies afterwards by looking at the resulting files;
- returns `_undo` actions that the Executor records only after verification, for `?undo`.
Nothing deletes a user file: cleaning and undo move files to `~/.local/share/Trash`.
"""

import hashlib
import os
import re
import secrets
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .plural import many
from .capabilities import (
    ArgSpec,
    Capability,
    CapabilityContext,
    CapabilityError,
    check_sensitive_path,
    is_sensitive_path,
    missing,
    resolve_path,
)
from .proc import run_process
from .shelving import taken
from .undo import UndoError, move_to_trash, restore_from_trash
from .verify import VerificationResult

MAX_SORT_FILES = 500
MAX_CLEAN_FILES = 200
MAX_CONVERT_FILES = 30
MAX_PDF_FILES = 50
MAX_CLEAN_DEPTH = 4
MAX_SCAN_ENTRIES = 50000
SKIP_SCAN_DIRS = frozenset({".git", ".hg", ".svn", ".ssh", ".gnupg", ".aws", ".kube", "node_modules", "__pycache__", "venv", ".venv"})

SORT_KINDS = {
    "Documents": frozenset({"pdf", "doc", "docx", "odt", "rtf", "txt", "md", "markdown", "rst", "tex", "epub", "csv", "tsv", "xlsx", "xls", "ppt", "pptx"}),
    "Images": frozenset({"jpg", "jpeg", "png", "gif", "webp", "bmp", "tiff", "tif", "svg", "heic", "raw"}),
    "Audio": frozenset({"mp3", "wav", "flac", "ogg", "opus", "aac", "m4a", "wma", "aiff"}),
    "Video": frozenset({"mp4", "mkv", "webm", "mov", "avi", "m4v", "mpg", "mpeg", "wmv"}),
    "Archives": frozenset({"zip", "tar", "gz", "bz2", "xz", "7z", "rar", "tgz", "zst"}),
    "Code": frozenset({"py", "js", "mjs", "cjs", "ts", "tsx", "jsx", "json", "yaml", "yml", "toml", "ini", "cfg", "conf", "sh", "bash", "zsh", "sql", "c", "h", "cc", "cpp", "hpp", "rs", "go", "java", "kt", "swift", "rb", "php", "html", "htm", "css", "scss", "vue", "svelte", "lua"}),
}
MEDIA_SOURCE_EXTS = frozenset({
    "mp3", "wav", "flac", "ogg", "opus", "aac", "m4a", "wma", "aiff",
    "mp4", "mkv", "webm", "mov", "avi", "mpg", "mpeg", "wmv",
    "png", "jpg", "jpeg", "webp", "gif", "bmp", "tiff", "tif",
})
TRASH_DELETION_NOTE = "[Trash Info]"


def _human_bytes(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "unknown"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(number) < 1024 or unit == "TiB":
            return f"{number:.0f} {unit}" if unit == "B" else f"{number:.1f} {unit}"
        number /= 1024
    return f"{number:.1f} TiB"


def _root_dir(raw: str, ctx: CapabilityContext) -> Path:
    root = resolve_path(raw, ctx.cwd)
    check_sensitive_path(root)
    if root == Path("/"):
        raise CapabilityError("refusing to tidy the filesystem root; choose a folder")
    if not root.is_dir():
        raise CapabilityError(missing(root) if not root.exists() else f"not a folder: {root}")
    return root


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve(strict=False).relative_to(root.resolve(strict=False))
        return True
    except (OSError, ValueError):
        return False


def _file_fingerprint(path: Path) -> str:
    info = path.stat()
    return f"{path}:{info.st_size}:{info.st_mtime_ns}"


def _digest_parts(parts: list[str]) -> str:
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def _trash_info_matches(info_path: Path, original: Path) -> bool:
    try:
        text = info_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if TRASH_DELETION_NOTE not in text:
        return False
    for line in text.splitlines():
        if line.startswith("Path="):
            return unquote(line[5:].strip()) == str(original)
    return False


# ---------------------------------------------------------------------------
# tidy.sort


def _sort_folder(path: Path, by: str) -> str:
    suffix = path.suffix.lower().lstrip(".")
    if by == "extension":
        return suffix.upper() if suffix else "No extension"
    if by == "date":
        return taken(path).strftime("%Y-%m")  # of a photo the day it was taken: a copy has a new date
    for folder, extensions in SORT_KINDS.items():
        if suffix in extensions:
            return folder
    return "Other"


def _sort_plan(root: Path, by: str) -> list[dict[str, Any]]:
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError as exc:
        raise CapabilityError(f"could not read {root}: {exc}") from exc
    candidates: list[Path] = []
    for entry in entries:
        path = Path(entry.path)
        if entry.name.startswith(".") or entry.name in SKIP_SCAN_DIRS:
            continue
        try:
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                continue
        except OSError:
            continue
        if is_sensitive_path(path):
            continue
        candidates.append(path)
    if len(candidates) > MAX_SORT_FILES:
        raise CapabilityError(f"{len(candidates)} files in {root}; at most {MAX_SORT_FILES} are sorted at once")
    used = {entry.name for entry in entries}
    moves: list[dict[str, Any]] = []
    for source in candidates:
        folder = _sort_folder(source, by)
        folder_path = root / folder
        if folder_path.exists() and (folder_path.is_symlink() or not folder_path.is_dir()):
            raise CapabilityError(f"cannot sort into {folder_path}: a file with that name is there")
        target_folder = folder
        target = root / target_folder / source.name
        counter = 2
        while target.exists() or str(target) in used:
            target = root / target_folder / f"{source.stem} ({counter}){source.suffix}"
            counter += 1
        used.add(str(target))
        moves.append({"from": source, "to": target, "folder": target_folder})
    return moves


def _sort_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root = _root_dir(args["path"], ctx)
    by = args["by"]
    moves = _sort_plan(root, by)
    folders = sorted({move["folder"] for move in moves})
    if not moves:
        effect = f"no files to sort in {root}"
    else:
        effect = (
            f"sort {many(len(moves), 'file')} in {root} into {many(len(folders), 'folder')} by {by}; "
            "nothing is overwritten and every move can be undone with ?undo"
        )
    return {
        "mutates": True,
        "path": str(root),
        "by": by,
        "effect": effect,
        "count": len(moves),
        "folders": folders,
        "moves": [f"{move['from'].name} -> {move['folder']}/{move['to'].name}" for move in moves[:30]],
        **({"more": len(moves) - 30} if len(moves) > 30 else {}),
    }


def _sort_binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    root = _root_dir(args["path"], ctx)
    moves = _sort_plan(root, args["by"])
    return _digest_parts([str(root), args["by"], *(f"{m['from'].name}->{m['to']}" for m in moves)])


def _sort_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root = _root_dir(args["path"], ctx)
    moves = _sort_plan(root, args["by"])
    created: list[Path] = []
    done: list[dict[str, Any]] = []
    try:
        for move in moves:
            source, target = move["from"], move["to"]
            if is_sensitive_path(source) or is_sensitive_path(target):
                raise CapabilityError("refusing a sensitive path")
            if not _inside(root, source) or not _inside(root, target):
                raise CapabilityError("sort target escaped the chosen folder")
            if not source.is_file() or source.is_symlink():
                raise CapabilityError(f"changed while sorting: {source}")
            folder = target.parent
            if not folder.exists():
                folder.mkdir()
                created.append(folder)
            elif folder.is_symlink() or not folder.is_dir():
                raise CapabilityError(f"not a folder: {folder}")
            if target.exists() or target.is_symlink():
                raise CapabilityError(f"already there: {target}")
            os.rename(source, target)
            done.append(move)
    except Exception as exc:
        for move in reversed(done):
            try:
                os.rename(move["to"], move["from"])
            except OSError:
                pass
        for folder in reversed(created):
            try:
                folder.rmdir()
            except OSError:
                pass
        if isinstance(exc, CapabilityError):
            raise
        raise CapabilityError(f"could not sort files: {exc}") from exc
    output: dict[str, Any] = {
        "root": str(root),
        "by": args["by"],
        "count": len(done),
        "folders": sorted({move["folder"] for move in done}),
        "moved": [{"from": str(move["from"]), "to": str(move["to"])} for move in done],
    }
    if done:
        output["_undo"] = [
            {"kind": "move", "from": str(move["to"]), "to": str(move["from"])}
            for move in done
        ]
        output["_undo_summary"] = f"sort {many(len(done), 'file')} in {root} by {args['by']}"
    return output


def _sort_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    root = Path(str(output.get("root") or ""))
    if not root.is_dir() or is_sensitive_path(root):
        return VerificationResult(False, f"sort root missing or sensitive: {root}")
    moved = output.get("moved")
    if not isinstance(moved, list) or output.get("count") != len(moved):
        return VerificationResult(False, "sort moved list inconsistent")
    for item in moved:
        try:
            source, target = Path(item["from"]), Path(item["to"])
        except (KeyError, TypeError) as exc:
            return VerificationResult(False, f"sort result incomplete: {exc}")
        if is_sensitive_path(source) or is_sensitive_path(target):
            return VerificationResult(False, "sort result names a sensitive path")
        if not _inside(root, source) or not _inside(root, target):
            return VerificationResult(False, "sort result escaped the chosen folder")
        if source.exists() or not target.is_file() or target.is_symlink():
            return VerificationResult(False, f"file did not move as expected: {source} -> {target}")
    return VerificationResult(True, f"verified {many(len(moved), 'sorted file')} in {root}")


def sort_capability() -> Capability:
    return Capability(
        id="tidy.sort",
        description="Sort files in a folder into subfolders by kind, extension or month; preview, approval, verification and undo",
        args={
            "path": ArgSpec("str", "folder whose files should be sorted (not recursive)", required=True),
            "by": ArgSpec("str", "how to group files", default="kind", choices=("kind", "extension", "date")),
        },
        risk=frozenset({"modify"}),
        permission="move files into subfolders inside the chosen folder (exact approval)",
        idempotency="refuses overwrites; rerun plans only still-unsorted files",
        rollback="move each file back with ?undo",
        always_approval=True,
        preview_fn=_sort_preview,
        run_fn=_sort_run,
        verify_fn=_sort_verify,
        binding_fn=_sort_binding,
        timeout_s=30.0,
        on_shelf=True,
        phrases=("sort files", "organize folder", "tidy folder"),
    )


# ---------------------------------------------------------------------------
# tidy.clean


def _clean_extensions(raw: list[str]) -> set[str]:
    result = set()
    for item in raw:
        ext = str(item).lower().lstrip(".")
        if not re.fullmatch(r"[a-z0-9]{1,12}", ext):
            raise CapabilityError(f"invalid extension: {item!r}")
        result.add(ext)
    return result


def _clean_plan(
    root: Path,
    older_than_days: int,
    extensions: list[str],
    max_files: int,
) -> tuple[list[dict[str, Any]], int]:
    wanted = _clean_extensions(extensions)
    cutoff = time.time() - int(older_than_days) * 86400
    found: list[dict[str, Any]] = []
    stack: list[tuple[Path, int]] = [(root, 0)]
    scanned = 0
    while stack:
        current, depth = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in sorted(entries, key=lambda item: item.name):
            scanned += 1
            if scanned > MAX_SCAN_ENTRIES:
                break
            path = Path(entry.path)
            if entry.name.startswith(".") or entry.name in SKIP_SCAN_DIRS or is_sensitive_path(path):
                continue
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if depth < MAX_CLEAN_DEPTH:
                        stack.append((path, depth + 1))
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if wanted and path.suffix.lower().lstrip(".") not in wanted:
                continue
            if info.st_mtime > cutoff:
                continue
            found.append(
                {
                    "path": str(path),
                    "size_bytes": info.st_size,
                    "mtime_ns": info.st_mtime_ns,
                    "mtime": datetime.fromtimestamp(info.st_mtime).isoformat(timespec="seconds"),
                }
            )
        if scanned > MAX_SCAN_ENTRIES:
            break
    found.sort(key=lambda item: (item["mtime_ns"], item["path"]))
    total = len(found)
    return found[:max_files], total


def _clean_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root = _root_dir(args["path"], ctx)
    items, total = _clean_plan(root, args["older_than_days"], args["extensions"], args["max_files"])
    total_bytes = sum(item["size_bytes"] for item in items)
    if not items:
        condition = f"older than {args['older_than_days']} days" + (f" with extensions {', '.join(args['extensions'])}" if args["extensions"] else "")
        effect = f"no files under {root} match ({condition}); nothing to do"
    else:
        condition = f"older than {args['older_than_days']} days" + (f" with extensions {', '.join(args['extensions'])}" if args["extensions"] else "")
        effect = (
            f"move {many(len(items), 'file')} ({_human_bytes(total_bytes)}) under {root} to the trash "
            f"({condition}); files are kept in the trash and ?undo restores them"
        )
        if total > len(items):
            effect += f"; showing the oldest {len(items)} of {total}"
    return {
        "mutates": True,
        "path": str(root),
        "effect": effect,
        "older_than_days": args["older_than_days"],
        "extensions": args["extensions"],
        "count": len(items),
        "total_matching": total,
        "total_bytes": total_bytes,
        "files": [
            f"{Path(item['path']).relative_to(root)} ({_human_bytes(item['size_bytes'])}, {item['mtime'][:10]})"
            for item in items[:15]
        ],
        **({"more": len(items) - 15} if len(items) > 15 else {}),
    }


def _clean_binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    root = _root_dir(args["path"], ctx)
    items, _total = _clean_plan(root, args["older_than_days"], args["extensions"], args["max_files"])
    return _digest_parts(
        [
            str(root),
            str(args["older_than_days"]),
            ",".join(sorted(args["extensions"])),
            *(f"{item['path']}:{item['size_bytes']}:{item['mtime_ns']}" for item in items),
        ]
    )


def _clean_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    root = _root_dir(args["path"], ctx)
    items, total = _clean_plan(root, args["older_than_days"], args["extensions"], args["max_files"])
    moved: list[dict[str, Any]] = []
    undo: list[dict[str, Any]] = []
    try:
        for item in items:
            path = Path(item["path"])
            if is_sensitive_path(path) or not _inside(root, path):
                raise CapabilityError(f"refusing to trash {path}")
            if not path.is_file() or path.is_symlink():
                raise CapabilityError(f"changed while cleaning: {path}")
            trashed = move_to_trash(path, ctx.env)
            moved.append(
                {
                    "path": str(path),
                    "size_bytes": item["size_bytes"],
                    "trash_file": trashed["trash_file"],
                    "trash_info": trashed["trash_info"],
                }
            )
            undo.append(
                {
                    "kind": "restore_trash",
                    "path": str(path),
                    "trash_file": trashed["trash_file"],
                    "trash_info": trashed["trash_info"],
                }
            )
    except Exception as exc:
        for item in reversed(moved):
            try:
                restore_from_trash(item["path"], item["trash_file"], item["trash_info"])
            except Exception:
                pass
        if isinstance(exc, CapabilityError):
            raise
        if isinstance(exc, UndoError):
            raise CapabilityError(str(exc)) from exc
        raise CapabilityError(f"could not clean {root}: {exc}") from exc
    output: dict[str, Any] = {
        "root": str(root),
        "count": len(moved),
        "total_matching": total,
        "total_bytes": sum(item["size_bytes"] for item in moved),
        "moved": moved,
    }
    if moved:
        output["_undo"] = undo
        output["_undo_summary"] = f"move {many(len(moved), 'old file')} in {root} to the trash"
    return output


def _clean_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    root = Path(str(output.get("root") or ""))
    if not root.is_dir() or is_sensitive_path(root):
        return VerificationResult(False, f"clean root missing or sensitive: {root}")
    moved = output.get("moved")
    if not isinstance(moved, list) or output.get("count") != len(moved):
        return VerificationResult(False, "clean result inconsistent")
    for item in moved:
        try:
            path = Path(item["path"])
            trash_file = Path(item["trash_file"])
            trash_info = Path(item["trash_info"])
        except (KeyError, TypeError) as exc:
            return VerificationResult(False, f"clean result incomplete: {exc}")
        if is_sensitive_path(path) or not _inside(root, path):
            return VerificationResult(False, f"clean result path invalid: {path}")
        if path.exists() or path.is_symlink():
            return VerificationResult(False, f"{path} is still there")
        if not trash_file.exists() or not trash_info.is_file() or not _trash_info_matches(trash_info, path):
            return VerificationResult(False, f"{path} was not found in the trash")
    return VerificationResult(True, f"verified {many(len(moved), 'file')} in the trash")


def clean_capability() -> Capability:
    return Capability(
        id="tidy.clean",
        description="Clean old or matching files from a folder by moving them to the trash; preview, approval, verification and undo",
        args={
            "path": ArgSpec("str", "folder to clean (searches up to four levels)", required=True),
            "older_than_days": ArgSpec(
                "int", "only files last modified at least this many days ago (0 = any age)", default=30, min_value=0, max_value=3650
            ),
            "extensions": ArgSpec(
                "list[str]", "optional file extensions to include (for example ['tmp', 'log'])",
                default=[], max_items=16, pattern=r"\.?[A-Za-z0-9]{1,12}",
            ),
            "max_files": ArgSpec("int", "at most this many files in one clean", default=50, min_value=1, max_value=MAX_CLEAN_FILES),
        },
        risk=frozenset({"modify"}),
        permission="move matching files under the chosen folder to the trash (exact approval)",
        idempotency="moves matching files once; trashed files stay restoreable with ?undo",
        rollback="restore the moved files from the trash with ?undo",
        always_approval=True,
        preview_fn=_clean_preview,
        run_fn=_clean_run,
        verify_fn=_clean_verify,
        binding_fn=_clean_binding,
        timeout_s=60.0,
        on_shelf=True,
        phrases=("clean disk", "clean folder", "remove old files", "move old files to trash"),
    )


# ---------------------------------------------------------------------------
# tidy.convert


def _convert_specs() -> tuple[dict[str, dict[str, Any]], set[str]]:
    from .builtins import MEDIA_FORMATS

    source_exts = set(MEDIA_SOURCE_EXTS)
    for spec in MEDIA_FORMATS.values():
        source_exts.add(str(spec["ext"]).lower())
    return MEDIA_FORMATS, source_exts


def _convert_plan(root: Path, fmt: str) -> dict[str, Any]:
    specs, source_exts = _convert_specs()
    spec = specs[fmt]
    target_ext = str(spec["ext"]).lower()
    try:
        entries = sorted(os.scandir(root), key=lambda entry: entry.name)
    except OSError as exc:
        raise CapabilityError(f"could not read {root}: {exc}") from exc
    items: list[dict[str, Any]] = []
    skipped_existing: list[str] = []
    outputs: set[str] = set()
    for entry in entries:
        path = Path(entry.path)
        if entry.name.startswith(".") or entry.name in SKIP_SCAN_DIRS:
            continue
        try:
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                continue
        except OSError:
            continue
        if is_sensitive_path(path):
            continue
        ext = path.suffix.lower().lstrip(".")
        if ext not in source_exts or ext == target_ext:
            continue
        output = path.with_suffix("." + target_ext)
        if output.exists():
            skipped_existing.append(str(path))
            continue
        if str(output) in outputs:
            raise CapabilityError(f"two files would write the same output {output}; rename one first")
        outputs.add(str(output))
        items.append(
            {
                "input": str(path),
                "output": str(output),
                "size_bytes": path.stat().st_size,
                "mtime_ns": path.stat().st_mtime_ns,
            }
        )
        if len(items) > MAX_CONVERT_FILES:
            raise CapabilityError(f"more than {MAX_CONVERT_FILES} files to convert in {root}; choose a smaller folder")
    return {"items": items, "skipped_existing": skipped_existing}


def _convert_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    root = _root_dir(args["root"], ctx)
    plan = _convert_plan(root, args["format"])
    items = plan["items"]
    specs, _exts = _convert_specs()
    effect = (
        f"convert {many(len(items), 'file')} in {root} to {args['format']} with ffmpeg; existing files are skipped"
        if items
        else f"no files in {root} need converting to {args['format']}"
    )
    return {
        "mutates": True,
        "root": str(root),
        "format": args["format"],
        "effect": effect,
        "count": len(items),
        "conversions": [f"{Path(item['input']).name} -> {Path(item['output']).name}" for item in items[:30]],
        "skipped_existing": len(plan["skipped_existing"]),
        "output_extension": specs[args["format"]]["ext"],
    }


def _convert_binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    root = _root_dir(args["root"], ctx)
    plan = _convert_plan(root, args["format"])
    return _digest_parts(
        [
            str(root),
            args["format"],
            *(f"{item['input']}:{item['size_bytes']}:{item['mtime_ns']}->{item['output']}" for item in plan["items"]),
        ]
    )


def _convert_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    from .builtins import MEDIA_FORMATS, _verify_media_output
    from .capabilities import VerificationError

    root = _root_dir(args["root"], ctx)
    fmt = args["format"]
    spec = MEDIA_FORMATS[fmt]
    if shutil.which("ffmpeg", path=ctx.env.get("PATH")) is None:
        raise CapabilityError("ffmpeg is not installed. To add it: sudo apt install ffmpeg")
    plan = _convert_plan(root, fmt)
    items = plan["items"]
    temps: list[tuple[Path, dict[str, Any]]] = []
    finished: list[dict[str, Any]] = []
    try:
        for item in items:
            source = Path(item["input"])
            output = Path(item["output"])
            if not _inside(root, source) or not _inside(root, output):
                raise CapabilityError("conversion path escaped the chosen folder")
            if is_sensitive_path(source) or is_sensitive_path(output):
                raise CapabilityError("refusing a sensitive path")
            if not source.is_file() or source.is_symlink():
                raise CapabilityError(f"changed while converting: {source}")
            temp = output.parent / f".sakura-{secrets.token_hex(8)}.{spec['ext']}"
            temps.append((temp, item))
            argv = [
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(source),
                *spec["codec"], str(temp),
            ]
            res = run_process(argv, timeout_s=min(ctx.default_timeout_s, 300.0), env=ctx.env, cancel_token=ctx.cancel_token)
            if res.cancelled:
                raise CapabilityError("batch conversion cancelled")
            if res.timed_out:
                raise CapabilityError(f"ffmpeg timed out on {source}")
            if res.error or res.returncode != 0:
                detail = (res.error or res.stderr or "ffmpeg failed").strip()[:300]
                raise CapabilityError(f"ffmpeg failed on {source}: {detail}")
            verified = _verify_media_output(temp, fmt, ctx.env, ctx.cancel_token)
            if not verified.passed:
                raise VerificationError(f"converted {source} failed verification: {verified.message}", verified)
        for temp, item in temps:
            output = Path(item["output"])
            if output.exists() or output.is_symlink():
                raise CapabilityError(f"output appeared while converting: {output}")
            os.rename(temp, output)
            finished.append(
                {
                    "input": item["input"],
                    "output": str(output),
                    "size_bytes": output.stat().st_size,
                }
            )
    except Exception:
        for temp, _item in temps:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
        for done in finished:
            try:
                move_to_trash(done["output"], ctx.env)
            except Exception:
                pass
        raise
    output: dict[str, Any] = {
        "root": str(root),
        "format": fmt,
        "count": len(finished),
        "converted": finished,
        "skipped_existing": plan["skipped_existing"],
    }
    if finished:
        output["_undo"] = [{"kind": "trash", "path": item["output"]} for item in finished]
        output["_undo_summary"] = f"convert {many(len(finished), 'file')} in {root} to {fmt}"
    return output


def _convert_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    from .builtins import _verify_media_output

    root = Path(str(output.get("root") or ""))
    if not root.is_dir() or is_sensitive_path(root):
        return VerificationResult(False, f"convert root missing or sensitive: {root}")
    fmt = args["format"]
    converted = output.get("converted")
    if not isinstance(converted, list) or output.get("count") != len(converted):
        return VerificationResult(False, "convert result inconsistent")
    for item in converted:
        try:
            source, target = Path(item["input"]), Path(item["output"])
        except (KeyError, TypeError) as exc:
            return VerificationResult(False, f"convert result incomplete: {exc}")
        if is_sensitive_path(target) or not _inside(root, target):
            return VerificationResult(False, f"convert output invalid: {target}")
        if not source.is_file() or source.is_symlink():
            return VerificationResult(False, f"source disappeared: {source}")
        if not target.is_file() or target.is_symlink() or target.stat().st_size <= 0:
            return VerificationResult(False, f"converted output missing or empty: {target}")
        checked = _verify_media_output(target, fmt, ctx.env, ctx.cancel_token)
        if not checked.passed:
            return VerificationResult(False, f"converted output failed verification: {checked.message}", checked.details)
    return VerificationResult(True, f"verified {many(len(converted), 'converted file')} in {root}")


def convert_capability() -> Capability:
    specs, _exts = _convert_specs()
    return Capability(
        id="tidy.convert",
        description="Convert many media files in one folder to a format with ffmpeg; preview, approval, verification and undo",
        args={
            "root": ArgSpec("str", "folder with media files (top level only)", default="."),
            "format": ArgSpec("str", "target media format", required=True, choices=tuple(sorted(specs))),
        },
        risk=frozenset({"modify"}),
        permission="run ffmpeg to create converted files next to the originals (exact approval)",
        idempotency="skips files whose target already exists; never overwrites",
        rollback="move the created files to the trash with ?undo",
        always_approval=True,
        preview_fn=_convert_preview,
        run_fn=_convert_run,
        verify_fn=_convert_verify,
        binding_fn=_convert_binding,
        timeout_s=900.0,
        on_shelf=True,
        phrases=("convert many files", "batch convert", "convert folder"),
    )


# ---------------------------------------------------------------------------
# PDF merge and split


def _pdf_header_ok(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 8:
            return False
        with path.open("rb") as handle:
            return handle.read(5) == b"%PDF-"
    except OSError:
        return False


def _run_tool(argv: list[str], ctx: CapabilityContext, timeout_s: float = 120.0):
    res = run_process(argv, timeout_s=timeout_s, env=ctx.env, cancel_token=ctx.cancel_token)
    if res.cancelled:
        raise CapabilityError("PDF operation cancelled")
    if res.timed_out:
        raise CapabilityError(f"{argv[0]} timed out")
    if res.error or res.returncode != 0:
        detail = (res.error or res.stderr or res.stdout or f"{argv[0]} failed").strip()[:300]
        raise CapabilityError(f"{argv[0]} failed: {detail}")
    return res


def _pdf_probe(path: Path, ctx: CapabilityContext) -> dict[str, Any]:
    """Check a PDF read-only: header, optional pdfinfo page count, optional qpdf structural check."""
    if not _pdf_header_ok(path):
        return {"valid": False, "reason": "missing PDF header or empty file", "pages": None, "tools": []}
    tools: list[str] = []
    pages: int | None = None
    pdfinfo = shutil.which("pdfinfo", path=ctx.env.get("PATH"))
    if pdfinfo:
        tools.append("pdfinfo")
        result = run_process([pdfinfo, str(path)], timeout_s=20.0, env=ctx.env, cancel_token=ctx.cancel_token)
        if result.cancelled:
            raise CapabilityError("PDF check cancelled")
        if result.error or result.timed_out or result.returncode != 0:
            detail = (result.error or result.stderr or "pdfinfo failed").strip()[:200]
            return {"valid": False, "reason": detail, "pages": None, "tools": tools}
        match = re.search(r"^Pages:\s+(\d+)", result.stdout, re.MULTILINE)
        if match:
            pages = int(match.group(1))
    qpdf = shutil.which("qpdf", path=ctx.env.get("PATH"))
    if qpdf:
        tools.append("qpdf")
        result = run_process([qpdf, "--check", str(path)], timeout_s=30.0, env=ctx.env, cancel_token=ctx.cancel_token)
        if result.cancelled:
            raise CapabilityError("PDF check cancelled")
        # 3 is "succeeded with warnings". pdfunite's own files get one, about how objects are counted, and every reader opens them.
        if result.timed_out or result.returncode not in (0, 3) or result.error and result.returncode != 3:
            detail = (result.stderr or result.stdout or result.error or "qpdf --check failed").strip()[:200]
            return {"valid": False, "reason": detail, "pages": pages, "tools": tools}
    return {"valid": True, "reason": "", "pages": pages, "tools": tools}


def _pdf_tool(ctx: CapabilityContext, name: str) -> str:
    binary = shutil.which(name, path=ctx.env.get("PATH"))
    if binary is None:
        package = "poppler-utils"
        raise CapabilityError(f"{name} is not installed. To add it: sudo apt install {package}")
    return binary


def _merge_inputs(args: dict[str, Any], ctx: CapabilityContext) -> tuple[list[Path], Path]:
    raw_inputs = args["inputs"]
    if len(raw_inputs) < 2:
        raise CapabilityError("give at least two PDF files to merge")
    if len(raw_inputs) > MAX_PDF_FILES:
        raise CapabilityError(f"at most {MAX_PDF_FILES} PDFs can be merged at once")
    inputs: list[Path] = []
    for raw in raw_inputs:
        path = resolve_path(raw, ctx.cwd)
        check_sensitive_path(path)
        if not path.is_file() or path.is_symlink():
            raise CapabilityError(missing(path) if not path.exists() else f"not a regular file: {path}")
        if path.suffix.lower() != ".pdf":
            raise CapabilityError(f"not a .pdf file: {path}")
        if not _pdf_header_ok(path):
            raise CapabilityError(f"not a readable PDF: {path}")
        if path in inputs:
            raise CapabilityError(f"the same PDF is listed twice: {path}")
        inputs.append(path)
    output = resolve_path(args["output"], ctx.cwd)
    check_sensitive_path(output)
    if output.suffix.lower() != ".pdf":
        raise CapabilityError(f"output must end with .pdf: {output}")
    if output in inputs:
        raise CapabilityError("output cannot be one of the input PDFs")
    if output.exists() or output.is_symlink():
        raise CapabilityError(f"{output} is there already; choose another output name")
    if not output.parent.is_dir():
        raise CapabilityError(f"output folder does not exist: {output.parent}")
    return inputs, output


def _merge_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    inputs, output = _merge_inputs(args, ctx)
    pdfunite = _pdf_tool(ctx, "pdfunite")
    return {
        "mutates": True,
        "inputs": [str(path) for path in inputs],
        "output": str(output),
        "effect": f"merge {len(inputs)} PDFs into {output} using pdfunite; nothing is overwritten and ?undo trashes the result",
        "argv": [pdfunite, *(str(path) for path in inputs), str(output)],
    }


def _merge_binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    inputs, output = _merge_inputs(args, ctx)
    return _digest_parts([str(output), *(_file_fingerprint(path) for path in inputs)])


def _merge_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    from .capabilities import VerificationError

    inputs, output = _merge_inputs(args, ctx)
    pdfunite = _pdf_tool(ctx, "pdfunite")
    temp = output.parent / f".sakura-{secrets.token_hex(8)}.pdf"
    try:
        _run_tool([pdfunite, *(str(path) for path in inputs), str(temp)], ctx)
        probe = _pdf_probe(temp, ctx)
        if not probe["valid"]:
            raise VerificationError(f"merged file failed PDF verification: {probe['reason']}", VerificationResult(False, probe["reason"], probe))
        if output.exists() or output.is_symlink():
            raise CapabilityError(f"output appeared while merging: {output}")
        os.rename(temp, output)
    except Exception:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return {
        "inputs": [str(path) for path in inputs],
        "output": str(output),
        "pages": probe.get("pages"),
        "size_bytes": output.stat().st_size,
        "verification_tools": probe.get("tools", []),
        "_undo": [{"kind": "trash", "path": str(output)}],
        "_undo_summary": f"merge {len(inputs)} PDFs into {output}",
    }


def _merge_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    output_path = Path(str(output.get("output") or ""))
    if is_sensitive_path(output_path) or not output_path.is_file():
        return VerificationResult(False, f"merged PDF missing or sensitive: {output_path}")
    probe = _pdf_probe(output_path, ctx)
    if not probe["valid"]:
        return VerificationResult(False, f"merged PDF failed verification: {probe['reason']}", VerificationResult(False, probe["reason"], probe))
    recorded = output.get("pages")
    if recorded is not None and probe.get("pages") is not None and recorded != probe["pages"]:
        return VerificationResult(False, f"merged PDF reports {probe['pages']} pages, expected {recorded}")
    for raw in output.get("inputs") or []:
        path = Path(str(raw))
        if is_sensitive_path(path) or not path.is_file() or path == output_path:
            return VerificationResult(False, f"input PDF is no longer intact: {path}")
    return VerificationResult(
        True,
        f"merged PDF verified with {', '.join(probe.get('tools') or ['header check'])}"
        + (f" ({probe['pages']} pages)" if probe.get("pages") is not None else ""),
        probe,
    )


def merge_capability() -> Capability:
    return Capability(
        id="pdf.merge",
        description="Merge two or more PDF files into a new PDF with pdfunite; preview, approval, verification and undo",
        args={
            "inputs": ArgSpec("list[str]", "PDF files to merge, in order", required=True, max_items=MAX_PDF_FILES, pattern=r".{1,1024}"),
            "output": ArgSpec("str", "new output PDF path (must not exist)", required=True),
        },
        risk=frozenset({"modify"}),
        permission="run pdfunite to create a new merged PDF (exact approval)",
        idempotency="refuses an existing output; rerun only after choosing a new name",
        rollback="move the merged PDF to the trash with ?undo",
        always_approval=True,
        preview_fn=_merge_preview,
        run_fn=_merge_run,
        verify_fn=_merge_verify,
        binding_fn=_merge_binding,
        timeout_s=180.0,
        on_shelf=True,
        phrases=("merge PDFs", "combine PDFs", "join PDF files"),
    )


def _split_paths(args: dict[str, Any], ctx: CapabilityContext) -> tuple[Path, Path]:
    source = resolve_path(args["input"], ctx.cwd)
    check_sensitive_path(source)
    if not source.is_file() or source.is_symlink():
        raise CapabilityError(missing(source) if not source.exists() else f"not a regular file: {source}")
    if source.suffix.lower() != ".pdf":
        raise CapabilityError(f"not a .pdf file: {source}")
    if not _pdf_header_ok(source):
        raise CapabilityError(f"not a readable PDF: {source}")
    output = resolve_path(args["output"], ctx.cwd) if args.get("output") else source.parent
    check_sensitive_path(output)
    if not output.is_dir() or output.is_symlink():
        raise CapabilityError(missing(output) if not output.exists() else f"not a folder: {output}")
    return source, output


def _split_target(source: Path, output: Path, index: int) -> Path:
    return output / f"{source.stem}-page-{index}.pdf"


def _split_preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    source, output = _split_paths(args, ctx)
    _pdf_tool(ctx, "pdfseparate")
    probe = _pdf_probe(source, ctx)
    if not probe["valid"]:
        raise CapabilityError(f"not a readable PDF: {source}: {probe['reason']}")
    pages = probe.get("pages")
    existing: list[str] = []
    if pages is not None:
        for index in range(1, pages + 1):
            target = _split_target(source, output, index)
            if target.exists():
                existing.append(str(target))
    if existing:
        raise CapabilityError("some page files already exist: " + ", ".join(existing[:5]))
    count_text = f"{pages} pages" if pages is not None else "one file per page"
    return {
        "mutates": True,
        "input": str(source),
        "output": str(output),
        "pages": pages,
        "effect": f"split {source} into {count_text} in {output} as {source.stem}-page-N.pdf; nothing is overwritten and ?undo trashes the new files",
    }


def _split_binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    source, output = _split_paths(args, ctx)
    return _digest_parts([_file_fingerprint(source), str(output)])


def _split_run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    from .capabilities import VerificationError

    source, output = _split_paths(args, ctx)
    pdfseparate = _pdf_tool(ctx, "pdfseparate")
    source_probe = _pdf_probe(source, ctx)
    if not source_probe["valid"]:
        raise CapabilityError(f"not a readable PDF: {source}: {source_probe['reason']}")
    temp_dir = Path(tempfile.mkdtemp(prefix=f".sakura-split-{secrets.token_hex(4)}-", dir=str(output)))
    created: list[Path] = []
    try:
        pattern = str(temp_dir / "page-%d.pdf")
        _run_tool([pdfseparate, str(source), pattern], ctx)
        parts = sorted(
            (path for path in temp_dir.glob("page-*.pdf") if path.is_file()),
            key=lambda path: int(re.search(r"page-(\d+)\.pdf$", path.name).group(1)),
        )
        if not parts:
            raise CapabilityError("pdfseparate produced no pages")
        expected = source_probe.get("pages")
        if expected is not None and len(parts) != expected:
            raise VerificationError(f"split produced {len(parts)} pages, expected {expected}")
        for index, part in enumerate(parts, 1):
            probe = _pdf_probe(part, ctx)
            if not probe["valid"]:
                raise VerificationError(f"split page {index} failed PDF verification: {probe['reason']}", VerificationResult(False, probe["reason"], probe))
            if probe.get("pages") not in (None, 1):
                raise VerificationError(f"split page {index} has {probe['pages']} pages, expected 1", VerificationResult(False, "more than one page", probe))
            target = _split_target(source, output, index)
            if target.exists() or target.is_symlink():
                raise CapabilityError(f"page file already exists: {target}")
            os.rename(part, target)
            created.append(target)
    except Exception:
        for path in created:
            try:
                move_to_trash(path, ctx.env)
            except Exception:
                pass
        raise
    finally:
        try:
            temp_dir.rmdir()
        except OSError:
            shutil.rmtree(temp_dir, ignore_errors=True)
    return {
        "input": str(source),
        "output": str(output),
        "pages": len(created),
        "files": [str(path) for path in created],
        "_undo": [{"kind": "trash", "path": str(path)} for path in created],
        "_undo_summary": f"split {source.name} into {many(len(created), 'PDF page')} in {output}",
    }


def _split_verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    source = Path(str(output.get("input") or ""))
    if is_sensitive_path(source) or not source.is_file() or not _pdf_header_ok(source):
        return VerificationResult(False, f"source PDF missing or unreadable: {source}")
    files = output.get("files")
    if not isinstance(files, list) or output.get("pages") != len(files):
        return VerificationResult(False, "split result inconsistent")
    for raw in files:
        path = Path(str(raw))
        if is_sensitive_path(path) or not path.is_file():
            return VerificationResult(False, f"split page missing or sensitive: {path}")
        probe = _pdf_probe(path, ctx)
        if not probe["valid"]:
            return VerificationResult(False, f"split page failed verification: {path}: {probe['reason']}", VerificationResult(False, probe["reason"], probe))
        if probe.get("pages") not in (None, 1):
            return VerificationResult(False, f"split page has {probe['pages']} pages: {path}", probe)
    return VerificationResult(True, f"verified {many(len(files), 'split PDF page')}")


def split_capability() -> Capability:
    return Capability(
        id="pdf.split",
        description="Split a PDF into one PDF per page with pdfseparate; preview, approval, verification and undo",
        args={
            "input": ArgSpec("str", "PDF file to split", required=True),
            "output": ArgSpec("str", "existing output folder (default: same folder as input)"),
        },
        risk=frozenset({"modify"}),
        permission="run pdfseparate to create page PDF files (exact approval)",
        idempotency="refuses to overwrite existing page files",
        rollback="move the new page PDFs to the trash with ?undo",
        always_approval=True,
        preview_fn=_split_preview,
        run_fn=_split_run,
        verify_fn=_split_verify,
        binding_fn=_split_binding,
        timeout_s=180.0,
        on_shelf=True,
        phrases=("split PDF", "split PDF pages", "separate PDF pages"),
    )


def tidy_capabilities() -> list[Capability]:
    return [sort_capability(), clean_capability(), convert_capability()]


def pdf_capabilities() -> list[Capability]:
    return [merge_capability(), split_capability()]
