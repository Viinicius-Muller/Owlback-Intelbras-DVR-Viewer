"""Numbered files (0001.dav, 0002.dav...): the disk of the recorder, copied as it is.

Older recorders, such as the MVD 3204, write the same files to their SD card,
hidden and without extension (0001, 0002...).

Every file holds 32 blocks of 4 MB, in no particular order. The header of a block
says which camera and recording it belongs to and its place in that recording.
Without the headers, the blocks of a recording form one stream of frames, which
starts again from a new block when the event changes: the block before it ends
early, with old frames in the rest.

The first block of 0001 is the index of the volume (file system "rmfs4.0"): a
copy of the header of every block, in order. Reading it takes one read instead
of one for each block, which on a card is two minutes. The index leaves out some
recordings, hours long, that are still on the disk, so the blocks it does not
list as video are read one by one. On a card, where the recorder may write there
without changing its index or the dates of its files, those headers also tell
whether the saved index of the folder is still valid.

Every read goes through `locate`, which says where the bytes of a piece of a
file are: in the file itself, or, on a card, straight on its device.
"""
import hashlib
import os
import re
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from itertools import groupby
from operator import itemgetter
from typing import NamedTuple

from owlback.formats.dcframes import DcSource, pack_seconds
from owlback.formats.extents import Extent, open_source, read_extents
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
CARD_CHECKS = 4                 # files whose blocks are compared before a card's device is read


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


def same_place(extent):
    """Where to read a piece of a file: in the file itself."""
    return [extent]


def places_to_try(locate):
    """Where to read, in order: the card's device, then the file itself if the device fails there."""
    return [locate] if locate is same_place else [locate, same_place]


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


def read_videos(paths, progress=lambda done, total: None, survey=None, locate=same_place):
    """(every video held by the files of one folder, files that could not be read)

    survey: the Survey of the files, if their index can be used.
    progress: called as headers are read, unless there is a survey, then again as blocks are joined.
    """
    with reading_pool() as pool:
        if survey:
            blocks, unreadable = survey.blocks, list(survey.unreadable)
        else:
            blocks, unreadable = scan_blocks(paths, pool, progress, locate)
        runs, joined = find_runs(blocks), []
        for done, (run, (video, failed)) in enumerate(zip(runs, pool.map(partial(try_join, locate=locate), runs)), 1):
            if video:
                joined.append(((run[0].channel, run[0].recording), video))
            if failed and failed not in unreadable:
                unreadable.append(failed)
            progress(done, len(runs))
        return without_repeats(joined), unreadable


@contextmanager
def reading_pool(threads=PARALLEL_READS):
    """Threads for many reads at once. When the reading stops halfway, the pending ones are dropped."""
    pool = ThreadPoolExecutor(threads)
    try:
        yield pool
    finally:
        pool.shutdown(cancel_futures=True)


def scan_blocks(paths, pool, progress, locate):
    """(video blocks, files that could not be read), from the header of every block."""
    places = [(path, offset) for path in paths for offset in block_offsets(path)]
    return video_blocks(places, read_places(places, pool, progress, locate))


def check_places(paths):
    """(path, offset) of the first and the last block of a few files spread over the volume."""
    step = max(1, len(paths) // CARD_CHECKS)
    return [(path, offset) for path in paths[step // 2::step] for offset in (0, block_offsets(path)[-1])]


def block_offsets(path):
    """Where the blocks of a file start. A file whose size cannot be read is tried once, to be reported."""
    try:
        return range(0, os.path.getsize(path) - BLOCK_SIZE + 1, BLOCK_SIZE)
    except OSError:
        return [0]


def video_blocks(places, headers):
    """(video blocks among the headers of these places, files whose headers could not be read)

    Nothing comes from a file that cannot be read: the rest of it may be gone too.
    """
    unreadable = list(dict.fromkeys(path for (path, _), header in zip(places, headers) if header is None))
    lost = set(unreadable)
    blocks = [block for (path, offset), header in zip(places, headers)
              if header and path not in lost and (block := parse_block(header, path, offset))]
    return blocks, unreadable


class VolumeIndex(NamedTuple):
    """The index of a volume, and its files in order."""
    data: bytes
    paths: list

    def digest(self):
        """Changes whenever the recorder updates its index, which the dates of its files do not."""
        return hashlib.sha256(self.data).hexdigest()


class Survey(NamedTuple):
    """The video blocks of a volume, found through its index, before they are joined."""
    blocks: list
    unreadable: list            # files that could not be read
    digest: str                 # changes whenever the recorder writes, even outside the index


def survey(index, progress=lambda done, total: None, locate=same_place):
    """The Survey of a volume, or None if its index cannot be trusted.

    progress: called as the headers of the blocks the index does not list are read.
    """
    if not (found := read_index(index, locate)):
        return None
    listed, unlisted = found
    with reading_pool() as pool:
        headers = read_places(unlisted, pool, progress, locate)
    more, unreadable = video_blocks(unlisted, headers)
    lost = set(unreadable)
    blocks = [block for block in listed if block.path not in lost] + more
    seen = hashlib.sha256(index.data)
    for header in headers:
        seen.update((header or b'').ljust(HEADER.size, b'\0'))
    return Survey(blocks, unreadable, seen.hexdigest())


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


def read_index(index, locate=same_place):
    """(blocks it lists as video, (path, offset) of the others), or None if it cannot be trusted.

    The others are read too: they can hold recordings left out of the index.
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
    if not blocks or not agrees(blocks, locate):
        return None
    return blocks, [place for place, block in zip(places, listed) if not block]


def read_places(places, pool, progress, locate):
    """The header of the block at each (path, offset), or None where it cannot be read.

    progress: called as each file is read.
    """
    files = [(path, [offset for _, offset in own]) for path, own in groupby(places, key=itemgetter(0))]
    headers = []
    for done, found in enumerate(pool.map(partial(read_headers, locate=locate), files), 1):
        headers += found
        progress(done, len(files))
    return headers


def read_headers(file, locate=same_place):
    """The headers of the blocks at these offsets of one (path, [offset]); all None if it cannot be read.

    They are read together, so that the file is opened once: over a network,
    opening it costs more than reading a header.
    """
    path, offsets = file
    for where in places_to_try(locate):
        try:
            data = read_extents([piece for offset in offsets for piece in where(Extent(path, offset, HEADER.size))])
        except OSError:
            continue
        return [data[at:at + HEADER.size] for at in range(0, len(offsets) * HEADER.size, HEADER.size)]
    return [None] * len(offsets)


def read_header(place, locate=same_place):
    """The header of the block at this (path, offset), or None if it cannot be read."""
    path, offset = place
    return read_headers((path, [offset]), locate)[0]


def agrees(blocks, locate=same_place):
    """Do the headers of a few blocks, spread over the disk, say the same as the index?"""
    step = max(1, len(blocks) // INDEX_CHECKS)
    return all(parse_block(read_header((b.path, b.offset), locate) or b'', b.path, b.offset) == b
               for b in blocks[step // 2::step])


def to_rows(videos, paths):
    """The videos as plain lists, to be saved. Paths become positions in the list."""
    places = {path: i for i, path in enumerate(paths)}
    return [[v.channel, v.start, v.end, [[places[e.path], e.offset, e.length] for e in v.extents]] for v in videos]


def from_rows(rows, paths):
    return [BlockVideo(channel, start, end, [Extent(paths[i], offset, length) for i, offset, length in extents],
                       DcSource) for channel, start, end, extents in rows]


def find_runs(blocks):
    """Lists of blocks whose frames form one stream: one after the other, with the same event."""
    runs = []
    blocks = sorted(blocks, key=lambda b: (b.channel, b.recording, b.sequence))
    for _, own in groupby(blocks, key=lambda b: (b.channel, b.recording)):
        previous = None
        for block in own:
            if previous and block.index == previous.index + 1 and block.event == previous.event:
                runs[-1].append(block)
            else:
                runs.append([block])
            previous = block
    return runs


def without_repeats(joined):
    """The videos of these ((channel, recording), video), in order of writing, without those written again.

    When an event starts, the recorder may write again, in new blocks, what it had
    just written: the earlier video is then all inside a later one.
    """
    videos = []
    for _, own in groupby(sorted(joined, key=itemgetter(0)), key=itemgetter(0)):
        own = [video for _, video in own]
        videos += [video for i, video in enumerate(own) if not any(
            other.start <= video.start and video.end <= other.end
            and (other.end - other.start, j) > (video.end - video.start, i) for j, other in enumerate(own) if j != i)]
    return videos


def try_join(run, locate=same_place):
    """(the BlockVideo of the run or None, the file that could not be read or None)"""
    for where in places_to_try(locate):
        try:
            return join_blocks(run, where), None
        except OSError as error:
            failed = error.filename
    return None, failed


def join_blocks(run, locate=same_place):
    """The BlockVideo of these blocks, from the first key frame to the last whole frame.

    A block can be reserved and never written, and the last one ends with whatever
    was there before. Both hold frames of old recordings. The video points to the
    files, wherever its frames were read from.
    """
    run, first, last = list(run), None, None
    while run and not (first := find_first_frame(run[0], locate)):
        del run[0]
    while run and not (last := find_last_frame(run[-1], locate)):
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
def open_block(block, locate):
    """The frames of one block. A failure to read names its file."""
    try:
        with open_source(DcSource, locate(block.data())) as source:
            yield source
    except OSError as error:
        raise OSError(error.errno, error.strerror, block.path) from error


def find_first_frame(block, locate=same_place):
    with open_block(block, locate) as source:
        return first_frame_of(source, block)


def find_last_frame(block, locate=same_place):
    """The last one followed by another. The one after it may be half written, with old data in the rest."""
    last = None
    with open_block(block, locate) as source:
        frame = first_frame_of(source, block)
        while frame and belongs_to(frame, block, (last or frame).date) and source.is_intact(frame):
            last, frame = frame, source.frame_at(frame.end)
    return last
