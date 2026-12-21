"""Numbered files (0001.dav, 0002.dav...): the disk of the recorder, copied as it is.

Older recorders, such as the MVD 3204, write the same files to their SD card,
hidden and without extension (0001, 0002...).

Every file holds 32 blocks of 4 MB, in no particular order. The header of a block
says which camera and recording it belongs to and its place in that recording.
Without the headers, the blocks of a recording form one stream of frames.

The first block of 0001 is the index of the volume (file system "rmfs4.0"): a
copy of the header of every block, in order. Reading it takes one read instead
of one for each block, which on a card is two minutes. The index leaves out some
recordings, hours long, that are still on the disk, so the blocks it does not
list as video are read one by one.
"""
import hashlib
import os
import re
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import groupby
from typing import NamedTuple

from owlback.formats.dcframes import DcSource, pack_seconds
from owlback.formats.extents import Extent, open_source
from owlback.formats.hourly import Video

FILE_NAME = re.compile(r'^(\d+)(?:\.dav)?$', re.I)
BLOCK_SIZE = 4 << 20
DATA_OFFSET = 4096
# sequence, kind, date, camera, recording, event, index, CRC-32 of everything before it
HEADER = struct.Struct('<IH6BB5xH2xIHI')
CRC_SIZE = 4
VIDEO = 7
DATE_TOLERANCE = 60             # seconds between the header and the frames
PARALLEL_READS = 32             # the disk reorders them and wastes less time moving
SIGNATURE, SIGNATURE_AT = b'rmfs4.0', 0xA0      # in the index
INDEX_AT = 0x1820               # entry of block 0 in the index
INDEX_CHECKS = 8                # entries compared with their blocks before the index is trusted


class Block(NamedTuple):
    sequence: int               # grows with each block written by the recorder
    date: int
    channel: int
    recording: int
    event: int
    index: int                  # place in the recording
    path: str
    offset: int

    def data(self):
        return Extent(self.path, self.offset + DATA_OFFSET, BLOCK_SIZE - DATA_OFFSET)


@dataclass(eq=False)
class BlockVideo(Video):
    extension = '.264'          # the joined frames are the content of a .264 file


def is_numbered(name, size):
    return bool(FILE_NAME.match(name)) and size > 0 and size % BLOCK_SIZE == 0


def file_number(path):
    return int(FILE_NAME.match(os.path.basename(path))[1])


def parse_block(header, path='', offset=0):
    """The Block, or None if it does not hold video."""
    if len(header) < HEADER.size:
        return None
    sequence, kind, *date, camera, recording, event, index, crc = HEADER.unpack(header)
    date = pack_seconds(*date)
    if kind != VIDEO or date is None or crc != zlib.crc32(header[:-CRC_SIZE]):
        return None
    return Block(sequence, date, camera + 1, recording, event, index, path, offset)


def read_blocks(path):
    """The video blocks of one file, or None if it cannot be read."""
    blocks = []
    try:
        with open(path, 'rb', buffering=0) as f:
            for offset in range(0, os.path.getsize(path) - BLOCK_SIZE + 1, BLOCK_SIZE):
                f.seek(offset)
                blocks.append(parse_block(f.read(HEADER.size), path, offset))
    except OSError:
        return None
    return [block for block in blocks if block]


def read_videos(paths, progress=lambda done, total: None, index=None):
    """(every video held by the files of one folder, files that could not be read)

    index: the VolumeIndex of the files, if they have one.
    """
    pool = ThreadPoolExecutor(PARALLEL_READS)
    try:
        found = read_index(index, pool) if index else None
        blocks, unreadable = found or scan_blocks(paths, pool, progress)
        if not found:
            progress = lambda done, total: None     # the files were the progress
        runs, videos = find_runs(blocks), []
        for done, (video, failed) in enumerate(pool.map(try_join, runs), 1):
            videos += [video] if video else []
            if failed and failed not in unreadable:
                unreadable.append(failed)
            progress(done, len(runs))
        return videos, unreadable
    finally:
        pool.shutdown(cancel_futures=True)


def scan_blocks(paths, pool, progress):
    """(video blocks, files that could not be read), from the header of every block."""
    blocks, unreadable = [], []
    for done, (path, found) in enumerate(zip(paths, pool.map(read_blocks, paths)), 1):
        if found is None:
            unreadable.append(path)
        blocks += found or []
        progress(done, len(paths))
    return blocks, unreadable


class VolumeIndex(NamedTuple):
    """The index of a volume, and its files in order."""
    data: bytes
    paths: list

    def digest(self):
        """Changes whenever the recorder writes, which the dates of its files do not."""
        return hashlib.sha256(self.data).hexdigest()


def has_signature(data):
    return data[SIGNATURE_AT:SIGNATURE_AT + len(SIGNATURE)] == SIGNATURE


def find_index(paths):
    """The VolumeIndex of these files, or None if they have none.

    The files have to be 0001, 0002... without a gap: the index counts the
    blocks from the start of 0001.
    """
    paths = sorted(paths, key=file_number)
    if not paths or [file_number(path) for path in paths] != list(range(1, len(paths) + 1)):
        return None
    try:
        with open(paths[0], 'rb', buffering=0) as f:
            data = f.read(BLOCK_SIZE)
    except OSError:
        return None
    return VolumeIndex(data, paths) if has_signature(data) else None


def has_index(folder):
    """Does the folder hold the first file of a volume, as the card of an MVD 3204 does?"""
    for name in ('0001', '0001.dav'):
        try:
            with open(os.path.join(folder, name), 'rb', buffering=0) as f:
                if has_signature(f.read(SIGNATURE_AT + len(SIGNATURE))):
                    return True
        except OSError:
            continue
    return False


def read_index(index, pool):
    """(video blocks, files that could not be read), or None if the index cannot be trusted.

    The blocks the index lists as video, and those found in the blocks it does not.
    """
    try:
        places = [(path, offset) for path in index.paths
                  for offset in range(0, os.path.getsize(path), BLOCK_SIZE)]
    except OSError:
        return None
    if INDEX_AT + len(places) * HEADER.size > len(index.data):
        return None             # a disk larger than any seen so far
    listed = [parse_block(index.data[at:at + HEADER.size], path, offset)
              for at, (path, offset) in zip(range(INDEX_AT, len(index.data), HEADER.size), places)]
    blocks = [block for block in listed if block]
    # none at all: the entries are elsewhere, in a layout not seen so far
    if not blocks or not agrees(blocks):
        return None
    unlisted, unreadable = read_places([place for place, block in zip(places, listed) if not block], pool)
    return blocks + unlisted, unreadable


def read_places(places, pool):
    """(video blocks at these (path, offset), files that could not be read)"""
    blocks, unreadable = [], []
    for (path, offset), header in zip(places, pool.map(read_header, places)):
        if header is None:
            unreadable += [] if path in unreadable else [path]
        elif block := parse_block(header, path, offset):
            blocks.append(block)
    return blocks, unreadable


def read_header(place):
    """The header of the block at this (path, offset), or None if it cannot be read."""
    path, offset = place
    try:
        with open(path, 'rb', buffering=0) as f:
            f.seek(offset)
            return f.read(HEADER.size)
    except OSError:
        return None


def agrees(blocks):
    """Do the headers of a few blocks, spread over the disk, say the same as the index?"""
    step = max(1, len(blocks) // INDEX_CHECKS)
    return all(parse_block(read_header((b.path, b.offset)) or b'', b.path, b.offset) == b
               for b in blocks[step // 2::step])


def to_rows(videos, paths):
    """The videos as plain lists, to be saved. Paths become positions in the list."""
    places = {path: i for i, path in enumerate(paths)}
    return [[v.channel, v.start, v.end, [[places[e.path], e.offset, e.length] for e in v.extents]] for v in videos]


def from_rows(rows, paths):
    return [BlockVideo(channel, start, end, [Extent(paths[i], offset, length) for i, offset, length in extents],
                       DcSource) for channel, start, end, extents in rows]


def find_runs(blocks):
    """Lists of blocks that follow each other without anything missing.

    The event changes in the middle of a recording, so it does not separate them.
    """
    runs = []
    blocks = sorted(blocks, key=lambda b: (b.channel, b.recording, b.sequence))
    for _, own in groupby(blocks, key=lambda b: (b.channel, b.recording)):
        previous = None
        for block in own:
            if previous and block.index == previous.index + 1:
                runs[-1].append(block)
            else:
                runs.append([block])
            previous = block
    return runs


def try_join(run):
    """(the BlockVideo of the run or None, the file that could not be read or None)"""
    try:
        return join_blocks(run), None
    except OSError as error:
        return None, error.filename


def join_blocks(run):
    """The BlockVideo of these blocks, from the first key frame to the last whole frame.

    A block can be reserved and never written, and the last one ends with whatever
    was there before. Both hold frames of old recordings.
    """
    run, first, last = list(run), None, None
    while run and not (first := find_first_frame(run[0])):
        del run[0]
    while run and not (last := find_last_frame(run[-1])):
        del run[-1]
    if not run:
        return None
    extents = [block.data() for block in run]
    extents[-1] = extents[-1]._replace(length=last.end)
    path, offset, length = extents[0]
    extents[0] = Extent(path, offset + first.position, length - first.position)
    return BlockVideo(run[0].channel, first.date, max(last.date, first.date) + 1, extents, DcSource)


def first_frame_of(source, block):
    frame = source.find_key(0)
    return frame if frame and belongs_to(frame, block, block.date) else None


def belongs_to(frame, block, date):
    return frame.channel == block.channel and abs(frame.date - date) <= DATE_TOLERANCE


@contextmanager
def open_block(block):
    """The frames of one block. A failure to read names its file."""
    try:
        with open_source(DcSource, [block.data()]) as source:
            yield source
    except OSError as error:
        raise OSError(error.errno, error.strerror, block.path) from error


def find_first_frame(block):
    with open_block(block) as source:
        return first_frame_of(source, block)


def find_last_frame(block):
    """The last one followed by another. The one after it may be half written, with old data in the rest."""
    last = None
    with open_block(block) as source:
        frame = first_frame_of(source, block)
        while frame and belongs_to(frame, block, (last or frame).date) and source.is_intact(frame):
            last, frame = frame, source.frame_at(frame.end)
    return last
