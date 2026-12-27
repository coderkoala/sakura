"""Clears what `tidy.leftovers` finds, after the owner said yes to it: the trash, or a cache that its program builds again.

A folder in ~/.cache may also hold somebody's work, so only the caches named here are ever touched. What needs more rights
(downloaded packages, system logs) stays a command that the owner runs.
"""

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError
from .machine import _human_bytes, _size
from .verify import VerificationResult

# Name for the owner: its folder in ~/.cache, and what brings it back.
CACHES = {
    "pip": ("pip", "pip downloads again"), "uv": ("uv", "uv downloads again"), "pnpm": ("pnpm", "pnpm asks the registry again"), "yarn": ("yarn", "yarn downloads again"),
    "go": ("go-build", "Go compiles again"), "node-gyp": ("node-gyp", "headers are downloaded again"), "thumbnails": ("thumbnails", "previews are made again"),
    "ruff": ("ruff", "ruff checks all files again"), "mypy": ("mypy", "mypy checks all files again"), "pre-commit": ("pre-commit", "hooks are installed again"),
    "playwright": ("ms-playwright", "browsers for tests have to be installed again: npx playwright install"),
}
TRASH = "trash"


def _cache(what: str) -> Path:
    folder = Path.home() / ".cache" / CACHES[what][0]
    if folder.is_symlink() or not folder.is_dir() or folder.resolve() != (Path.home() / ".cache").resolve() / CACHES[what][0]:
        raise CapabilityError(f"there is no {what} cache here")
    return folder


def _bin() -> Path:
    """The trash of this home. `gio trash --empty` asks the desktop, which empties that of the session, on every disk and whatever HOME says."""
    folder = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "Trash"
    if folder.is_symlink() or any((folder / part).is_symlink() for part in ("files", "info")):
        raise CapabilityError("the trash is a link to another place, so it is left alone")
    return folder


def _trash() -> list[str]:
    folder = _bin() / "files"
    return sorted(each.name for each in folder.iterdir()) if folder.is_dir() else []


def _empty(folder: Path, only: set[str] | None = None) -> None:
    for each in folder.iterdir() if folder.is_dir() else ():
        if only is not None and each.name not in only:
            continue
        if each.is_dir() and not each.is_symlink():
            if not os.path.ismount(each):
                shutil.rmtree(each, ignore_errors=True)  # what a running program still holds stays
        else:
            try:
                each.unlink(missing_ok=True)
            except OSError:
                continue


def _look(ctx: CapabilityContext, what: str) -> dict[str, Any]:
    if what == TRASH:
        inside = _trash()
        size = _size(ctx, _bin())
    else:
        folder = _cache(what)
        inside = sorted(each.name for each in folder.iterdir())
        size = _size(ctx, folder)
    if not inside:
        raise CapabilityError(f"the {what} {'is' if what == TRASH else 'cache is'} empty")
    return {"inside": inside, "bytes": sum(size.values())}


def _preview(args: dict[str, Any], ctx: CapabilityContext) -> dict[str, Any]:
    what, found = args["what"], _look(ctx, args["what"])
    if what == TRASH:
        names = ", ".join(Path(each).name for each in found["inside"][:8])
        return {"mutates": True, "effect": f"empty the trash for good: {len(found['inside'])} things, {_human_bytes(found['bytes'])}, among them {names}. Trash on other disks stays", "comes back": "no"}
    return {"mutates": True, "effect": f"delete the {what} cache, {_human_bytes(found['bytes'])}", "folder": str(_cache(what)), "comes back": CACHES[what][1]}


def _binding(args: dict[str, Any], ctx: CapabilityContext) -> str:
    """A yes to this trash is no yes to what is put there later."""
    return hashlib.sha256(json.dumps(_trash()).encode()).hexdigest() if args["what"] == TRASH else str(_cache(args["what"]))


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    what, before = args["what"], _look(ctx, args["what"])
    if what == TRASH:
        _empty(_bin() / "files", set(before["inside"]))
        stayed = set(_trash())
        _empty(_bin() / "info", {f"{name}.trashinfo" for name in before["inside"] if name not in stayed})
        left = len(stayed & set(before["inside"]))
    else:
        folder = _cache(what)
        _empty(folder)
        left = sum(1 for each in folder.iterdir() if each.name in before["inside"])
    return {"what": what, "bytes": before["bytes"], "things": len(before["inside"]), "left": left}


def _verify(ctx: CapabilityContext, args: dict[str, Any], output: dict[str, Any]) -> VerificationResult:
    if output["left"] >= output["things"]:
        return VerificationResult(False, "nothing went away")
    return VerificationResult(True, "it is empty" if not output["left"] else f"{output['left']} of {output['things']} are still in use and stayed")


def clearing_capabilities() -> list[Capability]:
    return [Capability(
        id="tidy.clear", description="Free disk space: empty the trash, or delete one cache that its program builds again. What there is to clear says tidy.leftovers.",
        args={"what": ArgSpec("str", "the trash or which cache", required=True, choices=(TRASH, *CACHES))}, risk=frozenset({"modify", "destructive", "irreversible"}), always_approval=True,
        permission="delete the trash or a named cache of the owner's own account", idempotency="when it is empty, nothing is left to do", rollback="none: it is deleted for good",
        preview_fn=_preview, binding_fn=_binding, run_fn=_run, verify_fn=_verify, timeout_s=400.0, on_shelf=True, phrases=("empty the trash", "clear the cache", "free space", "clean up"),
        answer_fn=lambda ctx, args, output: f"Cleared: {output['what']}, {_human_bytes(output['bytes'])}" + (f". {output['left']} things are in use and stayed" if output["left"] else ""),
    )]
