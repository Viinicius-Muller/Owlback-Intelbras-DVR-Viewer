"""The .264 files of some Intelbras recorders, found also with the extension changed to .dav.

A file holds the frames of one camera, from a few seconds to a whole day.
"""
import os
import re
from dataclasses import dataclass

from owlback.formats.dcframes import DcSource
from owlback.formats.extents import Extent, open_source
from owlback.formats.hourly import Video
from owlback.timestamps import parse_stamp

EXTENSION = '.264'
# kind-date-start-end-type, camera, number: 0000000000000000-260715-052608-235959-000004000070.264
STANDARD_NAME = re.compile(r'^\d{16}-(\d{6})-(\d{6})-(\d{6})-\d{4}(\d{2})\d{6}(?=\.)')
DAY_FOLDER = re.compile(r'^\d{4}-\d{2}-\d{2}$')
RECORD_FOLDER = 'record'
# signs that the name may not match what is inside
MIN_RATE = 10_000               # bytes per second; with less, the copy was cut short
COPY_STEP = 1_000_000           # a size that is a multiple of this comes from an interrupted copy
MIN_DURATION = 2                # seconds; shorter files may have no complete picture
START_SEARCH = 8 << 20          # without a frame in here, the file is something else
END_SEARCH = 4 << 20            # enough to hold a few key frames


@dataclass(eq=False)
class H264File(Video):
    @property
    def file_name(self):
        return os.path.basename(self.location)

    @property
    def extension(self):
        return os.path.splitext(self.location)[1]


def describe_name(name):
    """(channel, start, end) from a standard file name, or None."""
    match = STANDARD_NAME.match(name)
    if not match:
        return None
    day, first, last, channel = match.groups()
    try:
        start, end = parse_stamp(f'20{day}{first}'), parse_stamp(f'20{day}{last}')
    except ValueError:
        return None
    return int(channel), start, max(end, start + 1)


def describe_content(path):
    """(channel, start, end) read from inside the file, or None if it has no frames of this kind."""
    with open_video(path) as source:
        first = source.find_key(0, START_SEARCH)
        if not first:
            return None
        last, key = first, source.find_key(source.size - END_SEARCH) if source.size > END_SEARCH else first
        while key:
            last, key = key, source.find_key(key.position + 1)
    return first.channel, first.date, max(last.date, first.date) + 1


def open_video(path):
    return open_source(DcSource, [Extent(path, 0, os.path.getsize(path))])


def find_by_name(path, size):
    """The H264File, without reading it, or None if the name is not enough."""
    description = describe_name(os.path.basename(path))
    if not description:
        return None
    _, start, end = description
    if end - start < MIN_DURATION or size < (end - start) * MIN_RATE or size % COPY_STEP == 0:
        return None
    return H264File(*description, [Extent(path, 0, size)], DcSource)


def find_by_content(path, size):
    """The H264File, or None if the file is something else."""
    description = describe_content(path)
    return description and H264File(*description, [Extent(path, 0, size)], DcSource)


def recorder_folder(path):
    """The folder of the recorder that made the file: <recorder>/<day>/record/<file>."""
    folder = os.path.dirname(path)
    if os.path.basename(folder).lower() == RECORD_FOLDER:
        folder = os.path.dirname(folder)
    return os.path.dirname(folder) if DAY_FOLDER.match(os.path.basename(folder)) else folder
