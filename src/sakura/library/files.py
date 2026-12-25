"""Checksums and kinds of local files."""

import hashlib
from pathlib import Path

from sakura import kit


def _file(path: str) -> Path:
    target = Path(path)
    if not target.exists():
        raise kit.Fail(kit.missing(target))
    if not target.is_file():
        raise kit.Fail(f"{target} is not a file")
    return target


@kit.capability(
    "files.checksum",
    "Show the SHA-256 checksum and size of a file",
    says=[
        ("what is the sha256 of report.pdf", {"path": "report.pdf"}),
        ("checksum of archive.zip", {"path": "archive.zip"}),
        ("sha256 of download.bin", {"path": "download.bin"}),
        ("verify checksum of photo.jpg", {"path": "photo.jpg"}),
        ("checksum report.pdf", {"path": "report.pdf"}),
    ],
    args={"path": kit.path("the file")},
    needs={"sha256sum": "coreutils"},
)
def checksum(ctx, path):
    target = _file(path)
    said = kit.run(ctx, "sha256sum", "--", path).split()
    if not said or len(said[0]) != 64:
        raise kit.Fail("sha256sum did not print a SHA-256 checksum")
    return {"path": path, "sha256": said[0].lower(), "bytes": target.stat().st_size}


@checksum.check
def _(ctx, output, path):
    target = Path(path)
    if not target.is_file():
        return False, f"{path} is not there any more"
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    if digest != output["sha256"]:
        return False, f"the SHA-256 is {digest}"
    if target.stat().st_size != output["bytes"]:
        return False, f"the file is {target.stat().st_size} bytes"
    return True, f"SHA-256 {digest}"


@checksum.answer
def _(ctx, output, path):
    return f"SHA-256 {output['sha256']} ({output['bytes']} bytes)."


@kit.capability(
    "files.kind",
    "Show what kind of file this is (its MIME type and size)",
    says=[
        ("what kind of file is report.pdf", {"path": "report.pdf"}),
        ("what is the file type of photo.jpg", {"path": "photo.jpg"}),
        ("what is the mime type of archive.zip", {"path": "archive.zip"}),
        ("file type of report.pdf", {"path": "report.pdf"}),
        ("what type of file is download.bin", {"path": "download.bin"}),
    ],
    args={"path": kit.path("the file")},
    needs={"file": "file"},
)
def kind(ctx, path):
    target = _file(path)
    mime = kit.run(ctx, "file", "--brief", "--mime-type", "--", path).strip()
    if not mime or " " in mime:
        raise kit.Fail(f"file did not name the type of {path}")
    return {"path": path, "mime": mime, "bytes": target.stat().st_size}


@kind.check
def _(ctx, output, path):
    target = Path(path)
    if not target.is_file():
        return False, f"{path} is not there any more"
    mime = kit.run(ctx, "file", "--brief", "--mime-type", "--", path).strip()
    if mime != output["mime"]:
        return False, f"the file type is {mime}"
    if target.stat().st_size != output["bytes"]:
        return False, f"the file is {target.stat().st_size} bytes"
    return True, f"the file type is {mime}"


@kind.answer
def _(ctx, output, path):
    return f"{Path(path).name}: {output['mime']} ({output['bytes']} bytes)."
