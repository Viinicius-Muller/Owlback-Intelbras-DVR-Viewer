"""Numbered .dav files (0001.dav, 0002.dav...): the disk of the recorder, copied as it is.

Every file holds 32 blocks of 4 MB, in no particular order. The header of a block
says which camera and recording it belongs to and its place in that recording.
Without the headers, the blocks of a recording form one stream of frames.
"""
import os
import re
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import groupby
from typing import NamedTuple

from owlback.formats.dcframes import DcSource, pack_seconds
from owlback.formats.extents import Extent, open_source
from owlback.formats.hourly import Video

FILE_NAME = re.compile(r'^\d+\.dav$', re.I)
BLOCK_SIZE = 4 << 20
DATA_OFFSET = 4096
# sequence, kind, date, camera, recording, event, index, CRC-32 of everything before it
HEADER = struct.Struct('<IH6BB5xH2xIHI')
CRC_SIZE = 4
VIDEO = 7
DATE_TOLERANCE = 60             # seconds between the header and the frames
PARALLEL_READS = 32             # the disk reorders them and wastes less time moving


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
    return bool(FILE_NAME.match(name)) and size % BLOCK_SIZE == 0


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


def read_videos(paths, progress=lambda done, total: None):
    """(every video held by the files of one folder, files that could not be read)"""
    blocks, unreadable = [], []
    pool = ThreadPoolExecutor(PARALLEL_READS)
    try:
        for done, (path, found) in enumerate(zip(paths, pool.map(read_blocks, paths)), 1):
            if found is None:
                unreadable.append(path)
            blocks += found or []
            progress(done, len(paths))
        return [video for video in pool.map(join_blocks, find_runs(blocks)) if video], unreadable
    finally:
        pool.shutdown(cancel_futures=True)


def to_rows(videos, paths):
    """The videos as plain lists, to be saved. Paths become positions in the list."""
    places = {path: i for i, path in enumerate(paths)}
    return [[v.channel, v.start, v.end, [[places[e.path], e.offset, e.length] for e in v.extents]] for v in videos]


def from_rows(rows, paths):
    return [BlockVideo(channel, start, end, [Extent(paths[i], offset, length) for i, offset, length in extents],
                       DcSource) for channel, start, end, extents in rows]


def find_runs(blocks):
    """Lists of blocks that follow each other without anything missing."""
    runs = []
    blocks = sorted(blocks, key=lambda b: (b.channel, b.recording, b.event, b.sequence))
    for _, own in groupby(blocks, key=lambda b: (b.channel, b.recording, b.event)):
        previous = None
        for block in own:
            if previous and block.index == previous.index + 1:
                runs[-1].append(block)
            else:
                runs.append([block])
            previous = block
    return runs


def join_blocks(run):
    """The BlockVideo of these blocks, from the first key frame to the last whole frame.

    A block can be reserved and never written, and the last one ends with whatever
    was there before. Both hold frames of old recordings.
    """
    run, first, last = list(run), None, None
    try:
        while run and not (first := find_first_frame(run[0])):
            del run[0]
        while run and not (last := find_last_frame(run[-1])):
            del run[-1]
    except OSError:
        return None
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


def find_first_frame(block):
    with open_source(DcSource, [block.data()]) as source:
        return first_frame_of(source, block)


def find_last_frame(block):
    """The last one followed by another. The one after it may be half written, with old data in the rest."""
    last = None
    with open_source(DcSource, [block.data()]) as source:
        frame = first_frame_of(source, block)
        while frame and belongs_to(frame, block, (last or frame).date) and source.is_intact(frame):
            last, frame = frame, source.frame_at(frame.end)
    return last
