"""SD card from an Intelbras vehicle DVR (Dahua's DHFS 4.1 file system), read-only.

Windows does not recognise this format and offers to format the card. Here the
volume is opened with O_RDONLY: nothing is ever written to it.

The card is divided into blocks. An index has one entry per block; the entry of
the main block of a recording points to the next block, and so on.
"""
import ctypes
import os
import struct
from dataclasses import dataclass
from typing import NamedTuple

from owlback.formats import block_volume
from owlback.formats.base import RecordingError
from owlback.formats.dhav import (HEADER_SIZE, TRAILER_SIZE, DhavSource, is_trailer, parse_header, unpack_date)
from owlback.formats.extents import SECTOR, Extent, cut_extents, read_at
from owlback.formats.hourly import HourRecording, Video, join_by_hour
from owlback.library import Library
from owlback.timestamps import DAY, format_stamp

MAGIC = b'DHFS4.1'
PAGE = 4096                     # index page at the start of each block

PARTITION_TABLE, PARTITION_TABLE_SIZE = 0x3C00, 0x140
PARTITION_ENTRY_SIZE, PARTITION_FIELDS = 0x40, 0x24
MAX_PARTITIONS = 4
SUPERBLOCK = 0x4400
SUPERBLOCK_SIZES, SUPERBLOCK_INDEX = 0x2C, 0x44
USUAL_BLOCKS_START = 0x4FF000   # usual position of block 0 in the partition
BLOCKS_START_SEARCH = 32 << 20

INDEX_ENTRY = struct.Struct('<BBHIIIHHIIBBBB')
MAIN_BLOCK, NEXT_BLOCK = 1, 2
SECONDARY_FLAG = 8

SECONDARY = 500                 # secondary stream of camera 1 -> camera 501
DATE_TOLERANCE = 60             # seconds between the index and the video
OLD_DATA_SEARCH = 5 << 19       # only the last block can hold leftovers
STRAY_SEARCH = 64 << 10         # the pictures of an older recording at the start are a few

DRIVE_REMOVABLE, DRIVE_FIXED = 2, 3
SEM_FAILCRITICALERRORS = 1      # an empty card reader fails instead of asking for a disk


def read_failure(error):
    return RecordingError('card_unreadable', detail=error.strerror or str(error))


def find_cards():
    """Drive letters that hold a recorder card: DHFS 4.1, or numbered files (MVD 3204)."""
    kernel32, cards, previous = ctypes.windll.kernel32, [], ctypes.c_uint()
    mask = kernel32.GetLogicalDrives()
    kernel32.SetThreadErrorMode(SEM_FAILCRITICALERRORS, ctypes.byref(previous))
    try:
        for i in range(26):
            drive = chr(ord('A') + i) + ':'
            if mask >> i & 1 and kernel32.GetDriveTypeW(drive + '\\') in (DRIVE_REMOVABLE, DRIVE_FIXED):
                if is_card(drive) or block_volume.has_index(drive + '\\'):
                    cards.append(drive)
    finally:
        kernel32.SetThreadErrorMode(previous.value, None)
    return cards


def is_card(drive):
    """Does the drive hold a DHFS 4.1 card?"""
    try:
        return read_at(device_path(drive), 0, len(MAGIC)) == MAGIC
    except OSError:
        return False            # empty reader or disk without permission


def device_path(drive):
    return '\\\\.\\' + drive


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
class CardVideo(Video):
    """One recording of the index. The secondary stream has its own channel."""
    is_trimmed: bool = False

    def trim(self):
        """Leave out what belongs to older recordings, at the start and at the end."""
        if not self.is_trimmed:
            with self.open() as source:
                self.extents = cut_extents(self.extents, start_of_video(source, self), end_of_video(source, self))
            self.is_trimmed = True


def read_index(device):
    if read_at(device, 0, SECTOR)[:len(MAGIC)] != MAGIC:
        raise RecordingError('not_a_card')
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
        raise RecordingError('unknown_card_layout')
    raw = read_at(device, partition + index_sector * SECTOR, block_count * INDEX_ENTRY.size)
    entries = [IndexEntry(*fields) for fields in INDEX_ENTRY.iter_unpack(raw)]
    videos = []
    for i, entry in enumerate(entries):
        start, end = unpack_date(entry.start), unpack_date(entry.end)
        if entry.kind != MAIN_BLOCK or entry.not_video or start is None or end is None or end <= start:
            continue            # free, continuation, photo or recorder data
        channel = (entry.channel & 15) + 1 + (SECONDARY if entry.flags & SECONDARY_FLAG else 0)
        extents = [Extent(device, partition + offset, length)
                   for offset, length in chain_extents(entries, i, block_sectors * SECTOR)]
        videos.append(CardVideo(channel, start, end, extents, DhavSource))
    base = find_blocks_start(videos)
    for video in videos:
        video.extents = [e._replace(offset=base + e.offset) for e in video.extents]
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


def find_blocks_start(videos):
    """Position of block 0 in the partition, checked against the times of the recordings themselves."""
    sample = videos[::max(1, len(videos) // 24)]

    def is_right(base):
        hits = 0
        for video in sample:
            start = video.extents[0]
            first = parse_header(read_at(start.path, base + start.offset, HEADER_SIZE))
            hits += bool(first and abs(first.date - video.start) < DATE_TOLERANCE)
        return hits * 2 > len(sample)
    if not sample or is_right(USUAL_BLOCKS_START):
        return USUAL_BLOCKS_START
    for video in sample[:3]:
        data = read_at(video.extents[0].path, video.extents[0].offset, BLOCKS_START_SEARCH)
        for offset in range(0, len(data), SECTOR):
            first = parse_header(data[offset:offset + HEADER_SIZE])
            if first and abs(first.date - video.start) < 3 and is_right(offset):
                return offset
    raise RecordingError('card_videos_not_found')


def start_of_video(source, video):
    """Where the video starts. Some recorders first write the last pictures from when they were turned off."""
    head = source.read_at(0, min(source.size, STRAY_SEARCH))
    position = 0
    while frame := parse_header(head[position:position + HEADER_SIZE], position):
        if frame.date >= video.start - DATE_TOLERANCE:
            return position
        position = frame.end
    return 0


def end_of_video(source, video):
    """Where leftovers of old recordings start."""
    base = max(0, source.size - OLD_DATA_SEARCH)
    tail = source.read_at(base, source.size - base)
    i = tail.find(source.KEY_SIGNATURE)
    while i >= 0:
        frame = parse_header(tail[i:i + HEADER_SIZE], i)
        if (frame and not video.start - DATE_TOLERANCE <= frame.date <= video.end + DATE_TOLERANCE
                and is_trailer(tail[frame.end - TRAILER_SIZE:frame.end], frame)):
            return base + i
        i = tail.find(source.KEY_SIGNATURE, i + 1)
    return source.size


# ---------------------------------------------------------------- library

class CardRecording(HourRecording):
    def open(self):
        try:
            return super().open()
        except OSError as e:
            raise read_failure(e)


class CardLibrary(Library):
    """One recording per camera and clock hour.

    The secondary (low resolution) stream of each camera shows up as another
    camera: 501 belongs to camera 1.
    """

    def __init__(self, drive, device=None):
        super().__init__(f'card {drive}')      # not a folder; the page shows the drive
        self.drive = drive
        device = device or device_path(drive)
        try:
            videos = read_index(device)
        except OSError as e:
            raise read_failure(e)
        self.recordings = join_by_hour(videos, recording_class=CardRecording)
        self.number(lambda r: (r.group, r.channel))

    def to_json(self):
        return {**super().to_json(), 'card': self.drive}

    def base_name(self, recording):
        return f'Canal{recording.channel}_{format_stamp(recording.start)}_{format_stamp(recording.end)}'

    def former_paths(self, recording, name):
        old = name.replace('_', '_CARTAO_', 1)
        return [old, os.path.join('CARTAO', format_stamp(recording.start, DAY), old)]
