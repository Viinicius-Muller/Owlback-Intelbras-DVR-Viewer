"""SD card from an Intelbras vehicle DVR (Dahua's DHFS 4.1 file system), read-only.

Windows does not recognise this format and offers to format the card. Here the
volume is opened with O_RDONLY: nothing is ever written to it.

The card is divided into blocks. An index has one entry per block; the entry of
the main block of a recording points to the next block, and so on.
"""
import ctypes
import io
import os
import struct
from dataclasses import dataclass, field
from typing import NamedTuple

from owlback.formats.base import Recording, RecordingError
from owlback.formats.dhav import (HEADER_SIZE, TRAILER_SIZE, DhavSource, is_trailer, parse_header, unpack_date)
from owlback.library import Library, Slot
from owlback.timestamps import DAY, format_stamp

SECTOR = 512
MAGIC = b'DHFS4.1'
PAGE = 4096                     # index page at the start of each block
MAX_READ = 1 << 20

PARTITION_TABLE, PARTITION_TABLE_SIZE = 0x3C00, 0x140
PARTITION_ENTRY_SIZE, PARTITION_FIELDS = 0x40, 0x24
MAX_PARTITIONS = 4
SUPERBLOCK = 0x4400
SUPERBLOCK_SIZES, SUPERBLOCK_INDEX = 0x2C, 0x44
USUAL_BLOCKS_START = 0x4FF000   # usual position of block 0 in the partition

INDEX_ENTRY = struct.Struct('<BBHIIIHHIIBBBB')
MAIN_BLOCK, NEXT_BLOCK = 1, 2
SECONDARY_FLAG = 8

SECONDARY = 500                 # secondary stream of camera 1 -> camera 501
JOIN_TOLERANCE = 5              # seconds between pieces that count as continuous
DATE_TOLERANCE = 60             # seconds between the index and the video
OLD_DATA_SEARCH = 5 << 19       # only the last block can hold leftovers
HOUR = 3600

DRIVE_REMOVABLE, DRIVE_FIXED = 2, 3


def read_failure(error):
    return RecordingError('Não foi possível ler o cartão. Verifique se ele continua conectado. '
                          f'({error.strerror or error})')


def find_cards():
    """Drive letters that hold a recorder card."""
    kernel32, cards = ctypes.windll.kernel32, []
    mask = kernel32.GetLogicalDrives()
    for i in range(26):
        drive = chr(ord('A') + i) + ':'
        if mask >> i & 1 and kernel32.GetDriveTypeW(drive + '\\') in (DRIVE_REMOVABLE, DRIVE_FIXED):
            try:
                if read_at(device_path(drive), 0, len(MAGIC)) == MAGIC:
                    cards.append(drive)
            except OSError:
                pass            # empty reader or disk without permission
    return cards


def device_path(drive):
    return '\\\\.\\' + drive


class Extents(io.RawIOBase):
    """Pieces (position, length) of the card seen as one continuous file."""

    def __init__(self, device, extents):
        self.fd = -1
        self.pieces, self.position, self.size = [], 0, 0
        for offset, length in extents:
            self.pieces.append((self.size, offset, length))
            self.size += length
        self.current = 0
        self.fd = os.open(device, os.O_RDONLY | os.O_BINARY)

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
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
        if self.position < self.pieces[self.current][0]:
            self.current = 0
        while self.position >= self.pieces[self.current][0] + self.pieces[self.current][2]:
            self.current += 1
        start, offset, length = self.pieces[self.current]
        at = offset + self.position - start
        wanted = min(len(buffer), start + length - self.position, MAX_READ)
        skip = at % SECTOR          # Windows only reads whole sectors
        os.lseek(self.fd, at - skip, os.SEEK_SET)
        data = os.read(self.fd, round_up(skip + wanted, SECTOR))[skip:skip + wanted]
        buffer[:len(data)] = data
        self.position += len(data)
        return len(data)


def round_up(n, multiple):
    return -(-n // multiple) * multiple


def read_at(device, offset, size):
    with io.BufferedReader(Extents(device, [(offset, size)])) as f:
        return f.read()


# ---------------------------------------------------------------- index

class IndexEntry(NamedTuple):
    """One block of the card."""
    kind: int
    channel: int
    unknown_1: int
    start: int
    end: int
    next_block: int
    used_sectors: int
    unknown_2: int
    unknown_3: int
    main_block: int
    unknown_4: int
    not_video: int
    unknown_5: int
    flags: int


@dataclass(eq=False)
class CardVideo:
    """One recording of the index, with the pieces of the card that hold it."""
    channel: int
    start: int
    end: int
    is_main: bool
    extents: list
    size: int = 0


def read_index(device):
    if read_at(device, 0, SECTOR)[:len(MAGIC)] != MAGIC:
        raise RecordingError('Este cartão não é do formato do gravador (DHFS 4.1)')
    table, videos = read_at(device, PARTITION_TABLE, PARTITION_TABLE_SIZE), []
    for i in range(1, MAX_PARTITIONS + 1):
        start, size = struct.unpack_from('<I4xI', table, PARTITION_ENTRY_SIZE * i + PARTITION_FIELDS)
        if size:
            videos += read_partition(device, start * SECTOR)
    return videos


def read_partition(device, partition):
    superblock = read_at(device, partition + SUPERBLOCK, SECTOR)
    sector_size, block_sectors = struct.unpack_from('<II', superblock, SUPERBLOCK_SIZES)
    index_sector, block_count = struct.unpack_from('<I4xI', superblock, SUPERBLOCK_INDEX)
    if sector_size != SECTOR or not 0 < block_sectors <= 0x10000 or not 0 < block_count <= 1 << 22:
        raise RecordingError('A organização deste cartão não é conhecida')
    raw = read_at(device, partition + index_sector * SECTOR, block_count * INDEX_ENTRY.size)
    entries = [IndexEntry(*fields) for fields in INDEX_ENTRY.iter_unpack(raw)]
    videos = []
    for i, entry in enumerate(entries):
        start, end = unpack_date(entry.start), unpack_date(entry.end)
        if entry.kind != MAIN_BLOCK or entry.not_video or start is None or end is None or end <= start:
            continue            # free, continuation, photo or recorder data
        extents = chain_extents(entries, i, block_sectors * SECTOR)
        videos.append(CardVideo((entry.channel & 15) + 1, start, end, not entry.flags & SECONDARY_FLAG, extents))
    base = partition + find_blocks_start(device, partition, videos)
    for video in videos:
        video.extents = [(base + offset, length) for offset, length in video.extents]
        video.size = sum(length for _, length in video.extents)
    return videos


def chain_extents(entries, main, block_size):
    """Pieces of the recording that starts in block `main`, counted from block 0."""
    chain, seen = [main], {main}
    while True:
        following = entries[chain[-1]].next_block
        if (not following or following in seen or following >= len(entries)
                or entries[following].kind != NEXT_BLOCK or entries[following].main_block != main):
            break
        chain.append(following)
        seen.add(following)
    # the main block only holds the start of the video, in its last page
    extents = [(main * block_size + block_size - PAGE, PAGE)]
    extents += [(block * block_size + PAGE, block_size - PAGE) for block in chain[1:]]
    used = entries[chain[-1]].used_sectors * SECTOR
    if len(chain) > 1 and PAGE < used < block_size:     # the rest of the last block is old data
        extents[-1] = (chain[-1] * block_size + PAGE, used - PAGE)
    return extents


def find_blocks_start(device, partition, videos):
    """Position of block 0, checked against the times of the recordings themselves."""
    sample = videos[::max(1, len(videos) // 24)]

    def is_right(base):
        hits = 0
        for video in sample:
            first = parse_header(read_at(device, partition + base + video.extents[0][0], HEADER_SIZE))
            hits += bool(first and abs(first.date - video.start) < DATE_TOLERANCE)
        return hits * 2 > len(sample)
    if not sample or is_right(USUAL_BLOCKS_START):
        return USUAL_BLOCKS_START
    for video in sample[:3]:
        data = read_at(device, partition + video.extents[0][0], 32 << 20)
        for offset in range(0, len(data), SECTOR):
            first = parse_header(data[offset:offset + HEADER_SIZE])
            if first and abs(first.date - video.start) < 3 and is_right(offset):
                return offset
    raise RecordingError('Não foi possível localizar os vídeos neste cartão')


# ---------------------------------------------------------------- library

class Piece(NamedTuple):
    """Part of a video used in a recording."""
    start: int
    end: int
    video: CardVideo


def uncovered(pieces, start, end):
    """Parts (start, end) of a period that no piece covers."""
    parts = []
    for piece in sorted(pieces, key=lambda p: p.start):
        if piece.end <= start or piece.start >= end:
            continue
        if piece.start - start > JOIN_TOLERANCE:
            parts.append((start, piece.start))
        start = max(start, piece.end)
    if end - start > JOIN_TOLERANCE:
        parts.append((start, end))
    return parts


def without_overlaps(videos):
    """Pieces that cover the whole time of one camera only once."""
    pieces = []
    for video in sorted(videos, key=lambda v: v.start):
        for start, end in uncovered(pieces, video.start, video.end):
            # small leftovers at the joins go to the whole recording
            start = video.start if start - video.start <= JOIN_TOLERANCE else start
            end = video.end if video.end - end <= JOIN_TOLERANCE else end
            pieces.append(Piece(start, end, video))
    return sorted(pieces, key=lambda p: p.start)


def split_by_hour(pieces):
    """{clock hour: pieces}"""
    hours = {}
    for start, end, video in pieces:
        while start < end:
            hour = start // HOUR
            limit = (hour + 1) * HOUR
            limit = end if end - limit <= JOIN_TOLERANCE else limit
            hours.setdefault(hour, []).append(Piece(start, limit, video))
            start = limit
    return hours


@dataclass(eq=False)
class CardRecording(Recording):
    """One camera over one clock hour, which may join several videos."""
    device: str
    hour: int
    pieces: list
    extents: list = field(default=None, init=False)

    @property
    def size(self):
        """Estimate from the duration, without reading the videos."""
        return round(sum(p.video.size * min(1, (p.end - p.start) / (p.video.end - p.video.start))
                         for p in self.pieces))

    def open(self):
        try:
            if self.extents is None:
                self.extents = [extent for piece in self.pieces for extent in piece_extents(self.device, piece)]
            return open_extents(self.device, self.extents)
        except OSError as e:
            raise read_failure(e)


def open_extents(device, extents):
    raw = Extents(device, extents)
    return DhavSource(io.BufferedReader(raw, 1 << 16), raw.size)


def piece_extents(device, piece):
    """Where the piece is on the card, cut at key frames."""
    video = piece.video
    with open_extents(device, video.extents) as source:
        video.size = source.size = end_of_video(source, video)
        low = first_key_from(source, piece.start) if piece.start > video.start else 0
        high = first_key_from(source, piece.end) if piece.end < video.end else source.size
    return cut_extents(video.extents, low, high)


def end_of_video(source, video):
    """Cuts leftovers of old recordings in the last block."""
    base = max(0, video.size - OLD_DATA_SEARCH)
    tail = source.read_at(base, video.size - base)
    i = tail.find(source.KEY_SIGNATURE)
    while i >= 0:
        frame = parse_header(tail[i:i + HEADER_SIZE], i)
        if (frame and not video.start - DATE_TOLERANCE <= frame.date <= video.end + DATE_TOLERANCE
                and is_trailer(tail[frame.end - TRAILER_SIZE:frame.end], frame)):
            return base + i
        i = tail.find(source.KEY_SIGNATURE, i + 1)
    return video.size


def first_key_from(source, time):
    """Position of the first key frame at or after this time."""
    key = source.find_key(source.locate(time))
    while key and key.date < time:
        key = source.find_key(key.position + 1)
    return key.position if key else source.size


def cut_extents(extents, low, high):
    parts, position = [], 0
    for offset, length in extents:
        start, end = max(low, position), min(high, position + length)
        if start < end:
            parts.append((offset + start - position, end - start))
        position += length
    return parts


class CardLibrary(Library):
    """One recording per camera and clock hour.

    The secondary (low resolution) stream of each camera shows up as another
    camera: 501 belongs to camera 1.
    """

    copies_are_files = False

    def __init__(self, drive, device=None):
        super().__init__(f'Cartão SD ({drive})')
        self.drive = drive
        device = device or device_path(drive)
        try:
            videos = read_index(device)
        except OSError as e:
            raise read_failure(e)
        cameras = {}
        for video in videos:
            cameras.setdefault(video.channel + (0 if video.is_main else SECONDARY), []).append(video)
        for channel, own in cameras.items():
            for hour, pieces in split_by_hour(without_overlaps(own)).items():
                self.recordings.append(CardRecording(channel, pieces[0].start, max(p.end for p in pieces),
                                                     device, hour, pieces))
        self.number(lambda r: (r.hour, r.channel))

    def slots(self):
        hours = {}
        for recording in self.recordings:
            hours.setdefault(recording.hour, Slot(recording.start, recording.end, {})).add(recording)
        return [hours[hour] for hour in sorted(hours)]

    def base_name(self, recording):
        return f'Canal{recording.channel}_{format_stamp(recording.start)}_{format_stamp(recording.end)}'

    def former_paths(self, recording, name):
        old = name.replace('_', '_CARTAO_', 1)
        return [old, os.path.join('CARTAO', format_stamp(recording.start, DAY), old)]
