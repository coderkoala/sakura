"""Small JPEG files with the time and place that a camera would write into them. All of it is made up."""

import struct
from pathlib import Path


def exif(when: str, spot: tuple[float, float] | None = None) -> bytes:
    def ifd(*entries: tuple[int, int, int, bytes]) -> bytes:
        return struct.pack("<H", len(entries)) + b"".join(struct.pack("<HHI", tag, kind, count) + value.ljust(4, b"\0") for tag, kind, count, value in entries) + bytes(4)

    def at(place: int) -> bytes:
        return struct.pack("<I", place)

    def angle(value: float) -> bytes:
        minutes = abs(value) % 1 * 60
        return struct.pack("<6I", int(abs(value)), 1, int(minutes), 1, round(minutes % 1 * 6000), 100)

    count = 2 if spot else 1
    camera = 8 + 6 + 12 * count
    text = camera + 18
    gps = text + 20
    body = ifd((0x8769, 4, 1, at(camera)), *([(0x8825, 4, 1, at(gps))] if spot else [])) + ifd((0x9003, 2, 20, at(text))) + when.encode() + b"\0"
    if spot:
        numbers = gps + 6 + 12 * 4
        body += ifd((1, 2, 2, b"N" if spot[0] >= 0 else b"S"), (2, 5, 3, at(numbers)), (3, 2, 2, b"E" if spot[1] >= 0 else b"W"), (4, 5, 3, at(numbers + 24))) + angle(spot[0]) + angle(spot[1])
    whole = b"Exif\0\0II*\0" + at(8) + body
    return b"\xff\xe1" + struct.pack(">H", len(whole) + 2) + whole


def photo(path: Path, when: str, spot: tuple[float, float] | None = None, picture: bytes = b"\xff\xd8\xff\xd9") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(picture[:2] + exif(when, spot) + picture[2:])
    return path
