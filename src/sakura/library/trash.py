"""The trash, from which a file can be taken back."""

from pathlib import Path
from urllib.parse import unquote

from sakura import kit


def in_words(target: Path) -> str:
    if target.is_dir():
        return f"the folder {target} with {sum(1 for _ in target.rglob('*'))} things in it"
    return f"the file {target} ({target.stat().st_size:,} bytes)"


def records(target: Path) -> list[Path]:
    """The notes that a trash keeps about where things were. A disk of its own has a trash of its own."""
    home = Path.home()
    trashes = [home / ".local/share/Trash", *(folder / f".Trash-{home.stat().st_uid}" for folder in target.parents)]
    return [note for trash in trashes for note in trash.glob("info/*.trashinfo")]


def recorded(target: Path) -> bool:
    for note in records(target):
        for row in note.read_text(encoding="utf-8", errors="replace").splitlines():
            where = unquote(row.removeprefix("Path="))
            if row.startswith("Path=") and target in (Path(where), note.parents[2] / where):
                return True
    return False


@kit.capability(
    "trash.put",
    "Move a file or folder to the trash",
    says=[
        ("put notes.txt in the trash", {"path": "notes.txt"}),
        ("delete the file report.pdf", {"path": "report.pdf"}),
        ("remove the folder old-build", {"path": "old-build"}),
    ],
    args={"path": kit.path("the file or folder")},
    risk="modify",
    undo="Take it back with ?undo, or restore it from the trash",
    needs={"gio": "libglib2.0-bin"},
)
def put(ctx, path):
    kit.run(ctx, "gio", "trash", path)
    output = {"moved": path}
    actions = undo_for(Path(path))
    if actions:
        output["_undo"] = actions
        output["_undo_summary"] = f"move {Path(path)} to the trash"
    return output


def undo_for(target: Path) -> list[dict]:
    """Where the trash keeps this file, so Sakura can restore it with ?undo."""
    for note in records(target):
        for row in note.read_text(encoding="utf-8", errors="replace").splitlines():
            where = unquote(row.removeprefix("Path="))
            if row.startswith("Path=") and target in (Path(where), note.parents[2] / where):
                stored = note.parents[1] / "files" / note.name.removesuffix(".trashinfo")
                return [{"kind": "restore_trash", "path": str(target), "trash_file": str(stored), "trash_info": str(note)}]
    return []


@put.preview
def _(ctx, path):
    if not Path(path).exists():
        raise kit.Fail(kit.missing(Path(path)))
    return f"move {in_words(Path(path))} to the trash"


@put.check
def _(ctx, output, path):
    if Path(path).exists():
        return False, f"{path} is still there"
    return recorded(Path(path)), f"{path} is {'in' if recorded(Path(path)) else 'gone, but not in'} the trash"
