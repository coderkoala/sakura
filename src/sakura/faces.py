"""Who is in which photo, on this computer only.

The owner starts it: nothing is looked at until `sakura faces look`, and nobody has a name until the owner gives one. A face is kept as 128 numbers in a
database of its own, `faces.db`, which only the owner can read. It is in no export and no backup, and `sakura faces forget --all` deletes the file.
The program that looks at the photos runs in a sandbox without a network and can read only the photos and its models (`faces_worker.py`).
"""

import json
import math
import os
import shutil
import sqlite3
from array import array
from contextlib import suppress
from datetime import datetime
from operator import mul
from pathlib import Path
from typing import Any, Callable, Iterable

from .capabilities import ArgSpec, Capability, CapabilityContext, CapabilityError, is_sensitive_path
from .filing import FilingError
from .nepali import data_dir
from .pictures import PHOTOS, _walk
from .proc import run_process
from .verify import VerificationResult

ALIKE = 0.363  # the value that the makers of the model give for "the same person"
GROUP = 0.45  # stricter, for grouping faces that nobody has named
AT_ONCE = 40
READABLE = PHOTOS & {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
MODELS = ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx")
TABLES = """
CREATE TABLE IF NOT EXISTS photos (path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, faces INTEGER);
CREATE TABLE IF NOT EXISTS faces (id INTEGER PRIMARY KEY, path TEXT NOT NULL REFERENCES photos(path) ON DELETE CASCADE, place INTEGER NOT NULL, numbers BLOB NOT NULL);
CREATE INDEX IF NOT EXISTS idx_faces_path ON faces(path);
CREATE TABLE IF NOT EXISTS known (id INTEGER PRIMARY KEY, name TEXT NOT NULL COLLATE NOCASE, numbers BLOB NOT NULL, path TEXT NOT NULL);
"""


class FacesError(ValueError):
    """Something that the owner can put right."""


def _home() -> Path:
    return data_dir() / "faces"


def ready() -> bool:
    return all((_home() / name).is_file() for name in MODELS) and (_home() / "env/bin/python").exists() and shutil.which("bwrap") is not None


def _need() -> None:
    if not ready():
        raise FacesError("the program that finds faces is not installed. Once, 270 MB: bash scripts/install-faces.sh in Sakura's folder")


# ---------------------------------------------------------------------------
# what is kept


class Faces:
    def __init__(self, path: Path, create: bool = False):
        if not create and not path.exists():
            raise FacesError("no photos have been looked at yet. To start: sakura faces look")
        if not path.exists():
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        self.conn = sqlite3.connect(path, timeout=10)
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA secure_delete = ON")
        self.conn.executescript(TABLES)

    def __enter__(self) -> "Faces":
        return self

    def __exit__(self, *_: Any) -> None:
        self.conn.close()

    def people(self) -> dict[str, list[array]]:
        out: dict[str, list[array]] = {}
        for name, numbers in self.conn.execute("SELECT name, numbers FROM known ORDER BY id"):
            out.setdefault(next((each for each in out if each.casefold() == name.casefold()), name), []).append(_numbers(numbers))
        return out

    def all(self) -> list[tuple[str, int, array]]:
        return [(path, place, _numbers(numbers)) for path, place, numbers in self.conn.execute("SELECT path, place, numbers FROM faces ORDER BY path, place")]


def _numbers(blob: bytes) -> array:
    out = array("f")
    out.frombytes(blob)
    return out


def _unit(numbers: Iterable[float]) -> array:
    values = [float(each) for each in numbers]
    size = math.sqrt(sum(each * each for each in values)) or 1.0
    return array("f", (each / size for each in values))


_product: Callable[[Any, Any], float] = getattr(math, "sumprod", None) or (lambda one, other: sum(map(mul, one, other)))


def database(app_or_ctx: Any) -> Path:
    db = getattr(app_or_ctx, "db", None) or app_or_ctx.records.db
    return Path(db.path).with_name("faces.db")


# ---------------------------------------------------------------------------
# looking


def _worker(folder: Path, photos: list[str]) -> dict[str, Any]:
    env, script = _home() / "env", Path(__file__).with_name("faces_worker.py")
    python = (env / "bin/python").resolve()
    argv = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr"]
    for name in ("/lib", "/lib64", "/bin"):
        argv += ["--symlink", os.readlink(name), name] if Path(name).is_symlink() else ["--ro-bind-try", name, name]
    if not python.is_relative_to("/usr"):
        argv += ["--ro-bind", str(python.parent.parent), str(python.parent.parent)]
    for path in (env, *(_home() / name for name in MODELS), script, folder):
        argv += ["--ro-bind", str(path), str(path)]
    argv += ["--setenv", "OPENCV_LOG_LEVEL", "ERROR", "--setenv", "LC_ALL", "C.UTF-8", str(env / "bin/python"), "-I", str(script)]
    done = run_process(argv, timeout_s=30 + 10 * len(photos), max_output_chars=64 << 20, input_text=json.dumps({"models": str(_home()), "photos": photos}))
    out = {}
    for line in done.stdout.splitlines():
        with suppress(ValueError, KeyError, TypeError):
            said = json.loads(line)
            out[said["path"]] = said["faces"]
    if not out:
        raise FacesError("the program that finds faces failed: " + ((done.stderr or "").strip().splitlines() or ["it said nothing"])[-1][:200])
    return out


def look(database_path: Path, folder: Path, tell: Callable[[int, int], None] = lambda done, total: None, worker: Callable[[Path, list[str]], dict[str, Any]] | None = None) -> dict[str, int]:
    """Look at the photos of a folder that are new or changed, and forget those that are gone."""
    if worker is None:
        _need()
        worker = _worker
    folder = folder.expanduser().resolve()
    if not folder.is_dir() or is_sensitive_path(folder) or folder == Path("/"):
        raise FacesError(f"there is no folder of photos {folder}")
    try:
        files = {str(path): info for path, info in _walk(folder) if path.suffix.lower() in PHOTOS and "Screenshots" not in path.parts and not is_sensitive_path(path)}
    except FilingError as exc:
        raise FacesError(str(exc)) from exc
    with Faces(database_path, create=True) as kept:
        before = {path: (size, mtime) for path, size, mtime in kept.conn.execute("SELECT path, size, mtime_ns FROM photos")}
        gone = [path for path in before if path not in files and Path(path).is_relative_to(folder)]
        kept.conn.executemany("DELETE FROM photos WHERE path = ?", [(path,) for path in gone])
        kept.conn.commit()
        new = [path for path, info in sorted(files.items()) if Path(path).suffix.lower() in READABLE and before.get(path) != (info.st_size, info.st_mtime_ns)]
        unread = 0
        for start in range(0, len(new), AT_ONCE):
            part = new[start: start + AT_ONCE]
            tell(start, len(new))
            found = worker(folder, part)
            for path in part:
                if path not in found:  # it stopped before this one; the next look tries again
                    continue
                faces = found[path]
                unread += faces is None
                kept.conn.execute("DELETE FROM photos WHERE path = ?", (path,))
                kept.conn.execute("INSERT INTO photos VALUES(?, ?, ?, ?)", (path, files[path].st_size, files[path].st_mtime_ns, None if faces is None else len(faces)))
                kept.conn.executemany("INSERT INTO faces(path, place, numbers) VALUES(?, ?, ?)", [(path, place, _unit(face["numbers"]).tobytes()) for place, face in enumerate(faces or [], start=1)])
            kept.conn.commit()
        photos, faces = kept.conn.execute("SELECT COUNT(*) FROM photos").fetchone()[0], kept.conn.execute("SELECT COUNT(*) FROM faces").fetchone()[0]
    return {"looked_at": len(new), "photos": photos, "faces": faces, "gone": len(gone), "not_readable": unread + sum(Path(path).suffix.lower() not in READABLE for path in files)}


# ---------------------------------------------------------------------------
# people


def _best(numbers: array, people: dict[str, list[array]]) -> tuple[str, float]:
    return max(((name, max(_product(numbers, each) for each in known)) for name, known in people.items()), key=lambda each: each[1], default=("", 0.0))


def name(database_path: Path, who: str, photo: Path, place: int | None = None) -> dict[str, Any]:
    """The owner says who a face is. More photos of somebody make finding better."""
    who, path = " ".join(who.split()), str(photo.expanduser().resolve())
    if not who or len(who) > 80:
        raise FacesError("a name has 1 to 80 characters")
    with Faces(database_path) as kept:
        rows = kept.conn.execute("SELECT place, numbers FROM faces WHERE path = ? ORDER BY place", (path,)).fetchall()
        if not rows:
            raise FacesError(f"no face is known in {photo}. Look at its folder first: sakura faces look FOLDER")
        if place is None and len(rows) > 1:
            raise FacesError(f"there are {len(rows)} faces in it. Say which one, counted from the left: --face 1 to {len(rows)}")
        found = next((numbers for number, numbers in rows if number == (place or 1)), None)
        if found is None:
            raise FacesError(f"there are only {len(rows)} faces in it")
        kept.conn.execute("DELETE FROM known WHERE path = ? AND numbers = ?", (path, found))
        people = kept.people()
        other, score = _best(_numbers(found), {each: known for each, known in people.items() if each.casefold() != who.casefold()})
        who = next((each for each in people if each.casefold() == who.casefold()), who)
        kept.conn.execute("INSERT INTO known(name, numbers, path) VALUES(?, ?, ?)", (who, found, path))
        kept.conn.commit()
        return {"name": who, "examples": len(kept.people()[who]), "looks_like": other if score >= ALIKE else ""}


def photos_of(database_path: Path, who: str) -> dict[str, Any]:
    with Faces(database_path) as kept:
        people = kept.people()
        full = next((each for each in people if each.casefold() == who.strip().casefold()), None) or next((each for each in people if who.strip() and who.strip().casefold() in each.casefold().split()), None)
        if full is None:
            raise FacesError(f"nobody is called {who} here. " + (f"Known: {', '.join(people)}" if people else "To give a face a name: sakura faces name NAME PHOTO"))
        found: dict[str, float] = {}
        for path, _place, numbers in kept.all():
            best, score = _best(numbers, people)
            if best == full and score >= ALIKE and os.path.exists(path):
                found[path] = max(score, found.get(path, 0))
        photos = sorted(found, key=lambda path: (-os.stat(path).st_mtime, path))
        return {"name": full, "count": len(photos), "photos": photos, "examples": len(people[full])}


def groups(database_path: Path, most: int = 10) -> list[dict[str, Any]]:
    """Faces without a name that look alike, the most frequent first."""
    with Faces(database_path) as kept:
        people, found = kept.people(), []
        for path, place, numbers in kept.all():
            if people and _best(numbers, people)[1] >= ALIKE:
                continue
            group = max(found, key=lambda each: _product(numbers, each["first"]), default=None)
            if group is None or _product(numbers, group["first"]) < GROUP:
                group = {"first": numbers, "faces": []}
                found.append(group)
            group["faces"].append((path, place))
    found.sort(key=lambda each: -len(each["faces"]))
    return [{"photos": len({path for path, _ in each["faces"]}), "examples": [{"photo": path, "face": place} for path, place in each["faces"][:3]]} for each in found[:most] if len(each["faces"]) > 1]


def forget(database_path: Path, who: str | None) -> dict[str, Any]:
    """One name, or with None everything: the file itself is deleted."""
    if who is None:
        there = database_path.exists()
        if there:
            size = database_path.stat().st_size
            with database_path.open("r+b") as handle:
                handle.write(b"\0" * size)
                os.fsync(handle.fileno())
        for ending in ("", "-journal", "-wal", "-shm"):
            Path(f"{database_path}{ending}").unlink(missing_ok=True)
        return {"forgotten": "everything" if there else "nothing"}
    with Faces(database_path) as kept:
        if not kept.conn.execute("DELETE FROM known WHERE name = ?", (who.strip(),)).rowcount:
            raise FacesError(f"nobody is called {who} here")
        kept.conn.commit()
        kept.conn.execute("VACUUM")
    return {"forgotten": who.strip()}


# ---------------------------------------------------------------------------
# for the model on this computer


def _run(ctx: CapabilityContext, args: dict[str, Any]) -> dict[str, Any]:
    if ctx.records is None:
        raise CapabilityError("photos are not available here")
    try:
        found = photos_of(database(ctx), args["person"])
    except FacesError as exc:
        raise CapabilityError(str(exc)) from exc
    return {**found, "photos": [{"photo": path, "from": f"{datetime.fromtimestamp(os.stat(path).st_mtime):%Y-%m-%d}"} for path in found["photos"][:30]]}


def answer(output: dict[str, Any]) -> list[str]:
    if not output["count"]:
        return [f"I found no photo of {output['name']}."]
    more = output["count"] - len(output["photos"])
    return [f"{output['count']} photos that seem to show {output['name']}, the newest first. A likeness can be wrong.", *(f"{each['from']}  {each['photo']}" for each in output["photos"]), *([f"and {more} more"] if more > 0 else [])]


def faces_capabilities() -> list[Capability]:
    return [Capability(
        id="media.person", description="The photos in which a person is seen, by a name that the owner gave to a face. It knows faces only, not what else is in a photo.",
        args={"person": ArgSpec("str", "the name of the person", required=True, max_length=80)}, risk=frozenset({"read"}), permission="read the local list of faces", idempotency="safe to retry", rollback="none needed",
        preview_fn=lambda args, ctx: {"mutates": False, "effect": f"list the photos of {args['person']}"}, run_fn=_run, verify_fn=lambda ctx, args, output: VerificationResult(all(os.path.exists(each["photo"]) for each in output["photos"]), "each of these photos is there"),
        answer_fn=lambda ctx, args, output: answer(output), on_shelf=True, phrases=("photos of my sister", "pictures of a person", "show me photos with"),
    )]
