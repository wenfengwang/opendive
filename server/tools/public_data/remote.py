"""Reads pinned Hugging Face files by byte range, so an archive never has to be downloaded in full."""

import http.client
import io
import struct
import tarfile
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from itertools import accumulate
from pathlib import Path
from urllib.parse import quote

TRIES = 8
HEADER = 1024
GAP, STRETCH = 1 << 23, 1 << 26


def hub_url(repo: str, revision: str, path: str) -> str:
    return f"https://huggingface.co/datasets/{repo}/resolve/{revision}/{quote(path)}"


def open_range(url: str, start: int, end: int | None = None):
    header = {"Range": f"bytes={start}-{'' if end is None else end - 1}"}
    response = urllib.request.urlopen(urllib.request.Request(url, headers=header), timeout=60)
    if response.status != 206:
        raise OSError(f"no partial content from {url}")
    return response, int(response.headers["Content-Range"].rpartition("/")[2])


def retry(action):
    for attempt in range(TRIES):
        wait = min(30, 2**attempt)
        try:
            return action()
        except urllib.error.HTTPError as error:
            if error.code in (401, 403, 404, 416) or attempt == TRIES - 1:
                raise
            if error.code == 429:
                wait = 60
        except (OSError, http.client.HTTPException):
            if attempt == TRIES - 1:
                raise
        time.sleep(wait)


class RemoteStream(io.RawIOBase):
    """Reads one file front to back and continues from the same byte after a dropped connection."""

    def __init__(self, url: str):
        self.url, self.offset, self.size, self.response = url, 0, None, None

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        count = retry(lambda: self.step(buffer))
        self.offset += count
        return count

    def step(self, buffer) -> int:
        if self.offset == self.size:
            return 0
        try:
            if self.response is None:
                self.response, self.size = open_range(self.url, self.offset)
            count = self.response.readinto(buffer)
            if not count:
                raise OSError("connection closed early")
            return count
        except (OSError, http.client.HTTPException):
            self.response = None
            raise


class RemoteFile:
    """One or more remote parts addressed as a single file."""

    def __init__(self, urls: list[str]):
        self.urls = urls
        self.sizes = [retry(lambda url=url: open_range(url, 0, 1)[1]) for url in urls]
        self.starts = [0, *accumulate(self.sizes)][:-1]
        self.size = sum(self.sizes)

    def read(self, start: int, end: int) -> bytes:
        parts = []
        for url, first, size in zip(self.urls, self.starts, self.sizes):
            low, high = max(start - first, 0), min(end - first, size)
            if low < high:
                parts.append(retry(lambda: fetch(url, low, high)))
        return b"".join(parts)


def fetch(url: str, low: int, high: int) -> bytes:
    data = open_range(url, low, high)[0].read()
    if len(data) != high - low:
        raise OSError("connection closed early")
    return data


def save(root: Path, name: str, data: bytes) -> Path:
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError(f"{name!r} leaves the output directory")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def zip_index(file) -> dict[str, tuple[int, int, int, int]]:
    """Maps each name to its local header offset, packed size, method and CRC.

    Entries of a split archive are placed relative to a numbered part, which `zipfile` refuses to read.
    """
    low = max(0, file.size - 70_000)
    tail = file.read(low, file.size)
    end = tail.rindex(b"PK\x05\x06")
    disk, length, offset = struct.unpack_from("<6xH4xLL", tail, end)
    if tail[end - 20 : end - 16] == b"PK\x06\x07":
        disk, offset = struct.unpack_from("<4xLQ", tail, end - 20)
        record = file.starts[disk] + offset
        disk, length, offset = struct.unpack_from("<20xL16xQQ", file.read(record, record + 56))
    start = file.starts[disk] + offset
    directory = file.read(start, start + length)
    index, at = {}, 0
    while at < len(directory):
        method, crc, packed, size, name, extra, comment, disk, offset = struct.unpack_from("<10xH4xLLLHHHH6xL", directory, at)
        at += 46 + name
        fields = directory[at : at + extra]
        while len(fields) >= 4:
            kind, width = struct.unpack_from("<HH", fields)
            if kind == 1:
                wide = io.BytesIO(fields[4 : 4 + width])
                if size == 0xFFFFFFFF:
                    wide.read(8)
                if packed == 0xFFFFFFFF:
                    packed = int.from_bytes(wide.read(8), "little")
                if offset == 0xFFFFFFFF:
                    offset = int.from_bytes(wide.read(8), "little")
                if disk == 0xFFFF:
                    disk = int.from_bytes(wide.read(4), "little")
            fields = fields[4 + width :]
        index[directory[at - name : at].decode("utf-8", "replace")] = (file.starts[disk] + offset, packed, method, crc)
        at += extra + comment
    return index


def zip_read(file, entry: tuple[int, int, int, int]) -> bytes:
    offset, packed, method, crc = entry
    span = file.read(offset, min(file.size, offset + packed + HEADER))
    start = 30 + sum(struct.unpack_from("<HH", span, 26))
    data = span[start : start + packed]
    if method == 8:
        data = zlib.decompress(data, -15)
    if zlib.crc32(data) != crc:
        raise ValueError("damaged zip entry")
    return data


class Window:
    """A stretch of a remote file that is already here. Places count from the start of the file."""

    def __init__(self, file: RemoteFile, start: int, end: int):
        self.start, self.size = start, min(end, file.size)
        self.data = file.read(start, self.size)

    def read(self, start: int, end: int) -> bytes:
        return self.data[start - self.start : end - self.start]


def stretches(entries: dict[str, tuple[int, int, int, int]]) -> list[tuple[int, int, list[str]]]:
    """Groups zip entries that lie close together, so that one request reads them all. Gives the start, the end and the names."""
    found = []
    for name, (offset, packed, *_) in sorted(entries.items(), key=lambda entry: entry[1]):
        end = offset + packed + HEADER
        if found and offset - found[-1][1] <= GAP and end - found[-1][0] <= STRETCH:
            found[-1] = found[-1][0], end, [*found[-1][2], name]
        else:
            found.append((offset, end, [name]))
    return found


def pull(archives: list[list[str]], names: set[str], keep: Callable[[dict[str, bytes]], object], jobs: int = 16):
    """Reads the named images from remote zips and hands them to `keep`, a few at a time, as {bare file name: bytes}.

    Each archive is the list of its parts.
    """
    left = set(names)
    for urls in archives:
        if not left:
            return
        file = RemoteFile(urls)
        here = {bare: entry for name, entry in zip_index(file).items() if (bare := name.rpartition("/")[2]) in left}

        def read(start: int, end: int, group: list[str]):
            window = Window(file, start, end)
            keep({name: zip_read(window, here[name]) for name in group})

        with ThreadPoolExecutor(jobs) as pool:
            for done in [pool.submit(read, *stretch) for stretch in stretches(here)]:
                done.result()
        left -= here.keys()
    if left:
        raise ValueError(f"not in the archives: {sorted(left)}")


def tar_folders(stream):
    """Yields each directory of a tar stream with the bytes of its files, which are stored next to each other."""
    folder, files = None, {}
    archive = tarfile.open(fileobj=stream, mode="r|", bufsize=1 << 20)
    for member in archive:
        archive.members.clear()
        if not member.isfile():
            continue
        parent, _, name = member.name.rpartition("/")
        if parent != folder:
            if files:
                yield folder, files
            folder, files = parent, {}
        files[name] = archive.extractfile(member).read()
    if files:
        yield folder, files
