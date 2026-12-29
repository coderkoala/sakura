"""Reads the library files of Kiwix (ZIM): Wikipedia and others, packed for use without internet.

The format: https://wiki.openzim.org/wiki/ZIM_file_format. Only what a text search needs. A file comes from somewhere else, so
every place that it names is checked before it is read, and unpacking stops at a limit.
"""

import ctypes
import ctypes.util
import lzma
import mmap
import struct
from pathlib import Path
from typing import Iterator, NamedTuple

MAGIC = 72173914
MOST = 256 * 1024 * 1024  # bytes of one cluster, unpacked. They are made with about two
REDIRECT, GONE = 0xFFFF, (0xFFFE, 0xFFFD)


class ZimError(ValueError):
    pass


class Entry(NamedTuple):
    number: int
    kind: str  # its media type; "redirect" when it only points to `to`
    space: str
    title: str
    cluster: int
    blob: int
    to: int


class _Buffer(ctypes.Structure):
    _fields_ = [("at", ctypes.c_void_p), ("size", ctypes.c_size_t), ("pos", ctypes.c_size_t)]


def _library() -> ctypes.CDLL | None:
    for name in ("libzstd.so.1", ctypes.util.find_library("zstd")):
        try:
            found = ctypes.CDLL(name) if name else None
        except OSError:
            continue
        if found:
            found.ZSTD_createDStream.restype = ctypes.c_void_p
            found.ZSTD_freeDStream.argtypes = [ctypes.c_void_p]
            found.ZSTD_decompressStream.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Buffer), ctypes.POINTER(_Buffer)]
            found.ZSTD_decompressStream.restype = ctypes.c_size_t
            found.ZSTD_isError.argtypes = [ctypes.c_size_t]
            return found
    return None


_ZSTD: ctypes.CDLL | None = None


def unpack_zstd(data: bytes, most: int = MOST) -> bytes:
    """One zstd frame. Python can do this itself only since 3.14; the library is on nearly every Linux."""
    global _ZSTD
    _ZSTD = _ZSTD or _library()
    if _ZSTD is None:
        raise ZimError("this needs libzstd, which is not installed (package libzstd1)")
    source, room = ctypes.create_string_buffer(data, len(data)), ctypes.create_string_buffer(1 << 20)
    stream, made = _ZSTD.ZSTD_createDStream(), bytearray()
    into = _Buffer(ctypes.cast(source, ctypes.c_void_p), len(data), 0)
    try:
        while True:
            out = _Buffer(ctypes.cast(room, ctypes.c_void_p), len(room), 0)
            left = _ZSTD.ZSTD_decompressStream(stream, ctypes.byref(out), ctypes.byref(into))
            if _ZSTD.ZSTD_isError(left):
                raise ZimError("a part of the file is damaged")
            made += ctypes.string_at(room, out.pos)
            if len(made) > most:
                raise ZimError("a part of the file is far too large")
            if left == 0:
                return bytes(made)
            if into.pos == into.size and out.pos < out.size:
                raise ZimError("a part of the file ends too early")
    finally:
        _ZSTD.ZSTD_freeDStream(stream)


class Zim:
    def __init__(self, path: Path):
        self._file = path.open("rb")
        try:
            self._data = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
            magic, _major, self.minor, _id, self.entries, self.clusters, self._urls, _titles, self._places, self._kinds, _main, _layout, self.sum_at = struct.unpack("<IHH16sIIQQQQIIQ", self._part(0, 80))
        except (ValueError, struct.error) as exc:
            self._file.close()
            raise ZimError(f"{path.name} is no library file") from exc
        if magic != MAGIC:
            self.close()
            raise ZimError(f"{path.name} is no library file")
        self.kinds = self._read_kinds()

    def close(self) -> None:
        self._data.close()
        self._file.close()

    def __enter__(self) -> "Zim":
        return self

    def __exit__(self, *_more: object) -> None:
        self.close()

    def _part(self, at: int, size: int) -> bytes:
        if at < 0 or size < 0 or at + size > len(self._data):
            raise ZimError("the file names a place outside itself")
        return self._data[at : at + size]

    def _string(self, at: int) -> tuple[str, int]:
        end = self._data.find(b"\0", at, at + 70_000)
        if end < 0:
            raise ZimError("a name in the file has no end")
        return self._data[at:end].decode("utf-8", "replace"), end + 1

    def _read_kinds(self) -> list[str]:
        found, at = [], self._kinds
        while len(found) < 1000:
            kind, at = self._string(at)
            if not kind:
                break
            found.append(kind)
        return found

    def entry(self, number: int) -> Entry:
        if not 0 <= number < self.entries:
            raise ZimError("the file names an entry that it does not have")
        at = struct.unpack("<Q", self._part(self._urls + 8 * number, 8))[0]
        kind, _extra, space = struct.unpack("<HBc", self._part(at, 4))
        if kind == REDIRECT:
            to, cluster, blob, text = struct.unpack("<I", self._part(at + 8, 4))[0], -1, -1, at + 12
        else:
            to, text = -1, at + 16
            cluster, blob = struct.unpack("<II", self._part(at + 8, 8)) if kind not in GONE else (-1, -1)
        url, after = self._string(text)
        title, _after = self._string(after)
        named = "redirect" if kind == REDIRECT else self.kinds[kind] if kind < len(self.kinds) else ""
        return Entry(number, named, space.decode("latin-1"), title or url.replace("_", " "), cluster, blob, to)

    def pages(self) -> Iterator[Entry]:
        """The articles, and the other names that lead to them."""
        space = "C" if self.minor >= 1 else "A"
        for number in range(self.entries):
            each = self.entry(number)
            if each.space == space and (each.kind == "redirect" or each.kind.startswith("text/html")):
                yield each

    def cluster(self, number: int) -> list[bytes]:
        if not 0 <= number < self.clusters:
            raise ZimError("the file names a part that it does not have")
        at = struct.unpack("<Q", self._part(self._places + 8 * number, 8))[0]
        end = struct.unpack("<Q", self._part(self._places + 8 * (number + 1), 8))[0] if number + 1 < self.clusters else self.sum_at
        if end <= at:  # they need not stand in order
            end = min(len(self._data), at + MOST)
        how, data = self._part(at, 1)[0], self._part(at + 1, end - at - 1)
        try:
            if how & 15 == 5:
                data = unpack_zstd(data)
            elif how & 15 == 4:
                data = lzma.LZMADecompressor(memlimit=MOST).decompress(data, MOST)
            elif how & 15 > 1:
                raise ZimError("a part of the file is packed in a way that is not known here")
        except lzma.LZMAError as exc:
            raise ZimError("a part of the file is damaged") from exc
        wide, form = (8, "Q") if how & 16 else (4, "I")
        if len(data) < wide:
            raise ZimError("a part of the file is empty")
        count = struct.unpack_from(f"<{form}", data)[0] // wide
        if not 1 <= count <= len(data) // wide:
            raise ZimError("a part of the file is damaged")
        places = struct.unpack_from(f"<{count}{form}", data)
        if any(a > b for a, b in zip(places, places[1:])) or places[-1] > len(data):
            raise ZimError("a part of the file is damaged")
        return [data[a:b] for a, b in zip(places, places[1:])]

    def blob(self, cluster: int, number: int) -> bytes:
        blobs = self.cluster(cluster)
        if not 0 <= number < len(blobs):
            raise ZimError("the file names an entry that it does not have")
        return blobs[number]
