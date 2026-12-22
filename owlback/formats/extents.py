"""Pieces of files, or of a whole disk, read as one continuous stream. Always read-only."""
import io
import os
from bisect import bisect_right
from typing import NamedTuple

SECTOR = 512
MAX_READ = 1 << 20
BUFFER = 1 << 16


class Extent(NamedTuple):
    path: str                   # a file, or the device of a disk
    offset: int
    length: int


class Extents(io.RawIOBase):
    def __init__(self, extents):
        self.fd, self.path = -1, None
        self.extents, self.starts = [e for e in extents if e.length], []
        self.position = self.size = 0
        for extent in self.extents:
            self.starts.append(self.size)
            self.size += extent.length
        if self.extents:
            self.switch_to(self.extents[0].path)    # a missing file is noticed right away

    def switch_to(self, path):
        if path != self.path:
            self.release()
            self.fd, self.path = os.open(path, os.O_RDONLY | os.O_BINARY), path

    def release(self):
        if self.fd >= 0:
            os.close(self.fd)
        self.fd, self.path = -1, None

    def close(self):
        self.release()
        super().close()

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, offset, whence=os.SEEK_SET):
        self.position = max(0, offset + (0, self.position, self.size)[whence])
        return self.position

    def tell(self):
        return self.position

    def readinto(self, buffer):
        if self.position >= self.size:
            return 0
        i = bisect_right(self.starts, self.position) - 1
        path, offset, length = self.extents[i]
        skipped = self.position - self.starts[i]
        wanted = min(len(buffer), length - skipped, MAX_READ)
        data = self.read_sectors(path, offset + skipped, wanted)
        buffer[:len(data)] = data
        self.position += len(data)
        return len(data)

    def read_sectors(self, path, position, size):
        """Windows only reads whole sectors from a disk."""
        self.switch_to(path)
        skip = position % SECTOR
        os.lseek(self.fd, position - skip, os.SEEK_SET)
        return os.read(self.fd, round_up(skip + size, SECTOR))[skip:skip + size]


def round_up(n, multiple):
    return -(-n // multiple) * multiple


def device_path(drive):
    """The device of a drive such as 'E:', to read the disk itself."""
    return '\\\\.\\' + drive


def open_source(source_class, extents):
    """The FrameSource of a video spread over these pieces."""
    raw = Extents(extents)
    return source_class(io.BufferedReader(raw, BUFFER), raw.size)


def read_at(path, offset, size):
    return read_extents([Extent(path, offset, size)])


def read_extents(extents):
    """The bytes of these pieces, one after the other. Each file is opened once."""
    with io.BufferedReader(Extents(extents)) as f:
        return f.read()


def total_length(extents):
    return sum(extent.length for extent in extents)


def cut_extents(extents, low, high):
    """The part between two positions of the stream."""
    parts, position = [], 0
    for path, offset, length in extents:
        start, end = max(low, position), min(high, position + length)
        if start < end:
            parts.append(Extent(path, offset + start - position, end - start))
        position += length
    return parts
