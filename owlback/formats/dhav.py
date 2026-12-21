"""Intelbras .dav files, which use Dahua's DHAV container.

Each frame is a 24-byte header, optional extension fields, the data and an
8-byte trailer that repeats the length.
"""
import calendar
import os
import re
import struct
from dataclasses import dataclass

from owlback import audio
from owlback.formats.base import GAP_SECONDS, Frame, FrameSource, H265Error, Recording, RecordingError
from owlback.timestamps import parse_stamp

EXTENSION = '.dav'
STANDARD_NAME = re.compile(r'^Canal(\d+)_(?:([^_]+)_)?(\d{14})_(\d{14})\.dav$', re.I)

MAGIC, TRAILER_MAGIC = b'DHAV', b'dhav'
HEADER_SIZE, TRAILER_SIZE = 24, 8
TYPE_OFFSET, CHANNEL_OFFSET, LENGTH_OFFSET = 4, 6, 12
DELTA_FRAME, KEY_FRAME, AUDIO_FRAME = 0xFC, 0xFD, 0xF0
FRAME_TYPES = {AUDIO_FRAME, 0xF1, 0xFB, DELTA_FRAME, KEY_FRAME, 0xFE}
MAX_FRAME_SIZE = 32 << 20
COUNTER_TOLERANCE = 1.2         # seconds between the counter and the date

# extension fields of a key frame
SMALL_SIZE, CODEC, LARGE_SIZE = 0x80, 0x81, 0x82
# and of an audio frame: channels, codec, rate
AUDIO_FORMAT = 0x83
AUDIO_DECODERS = {0x0E: audio.decode_alaw, 0x0A: audio.decode_ulaw, 0x16: audio.decode_ulaw,
                  0x0C: audio.decode_pcm16, 0x10: audio.decode_pcm16}
AUDIO_RATES = (8000, 4000, 8000, 11025, 16000, 20000, 22050, 32000, 44100, 48000, 96000, 192000, 64000)
H264_CODECS, H265_CODEC = {2, 4, 8}, 12
DEFAULT_PICTURE_SIZE = (1280, 720)


def unpack_date(value):
    """Seconds, or None if the 32 bits are not a valid date."""
    year, month, day = 2000 + (value >> 26), (value >> 22) & 15, (value >> 17) & 31
    hour, minute, second = (value >> 12) & 31, (value >> 6) & 63, value & 63
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60 and second < 60):
        return None
    return calendar.timegm((year, month, day, hour, minute, second))


def parse_header(header, position=0):
    """The Frame described by these 24 bytes, or None."""
    if len(header) < HEADER_SIZE or header[:4] != MAGIC or header[TYPE_OFFSET] not in FRAME_TYPES:
        return None
    length, date, counter, extension = struct.unpack_from('<IIHB', header, LENGTH_OFFSET)
    date = unpack_date(date)
    overhead = HEADER_SIZE + extension + TRAILER_SIZE
    if date is None or not overhead <= length <= MAX_FRAME_SIZE:
        return None
    kind = header[TYPE_OFFSET]
    return Frame(position, position + length, position + HEADER_SIZE + extension, length - overhead,
                 kind in (KEY_FRAME, DELTA_FRAME), kind == KEY_FRAME, date, counter, kind == AUDIO_FRAME)


def is_trailer(data, frame):
    return data == TRAILER_MAGIC + struct.pack('<I', frame.end - frame.position)


def parse_extension(fields):
    """(codec, picture size) from the extension fields of a key frame."""
    codec, size, i = None, None, 0
    while i + 4 <= len(fields):
        kind = fields[i]
        if kind == SMALL_SIZE:
            size, i = (fields[i + 2] * 8, fields[i + 3] * 8), i + 4
        elif kind == CODEC:
            codec, i = fields[i + 2], i + 4
        elif kind == LARGE_SIZE and i + 8 <= len(fields):
            size, i = struct.unpack_from('<HH', fields, i + 4), i + 8
        else:
            break
    width, height = size or DEFAULT_PICTURE_SIZE
    return codec, (width or DEFAULT_PICTURE_SIZE[0], height or DEFAULT_PICTURE_SIZE[1])


class DhavSource(FrameSource):
    KEY_SIGNATURE = MAGIC + bytes([KEY_FRAME])

    def frame_at(self, position):
        frame = parse_header(self.read_at(position, HEADER_SIZE), position)
        return frame if frame and self.fits(frame) else None

    def is_intact(self, frame):
        return is_trailer(self.read_at(frame.end - TRAILER_SIZE, TRAILER_SIZE), frame)

    def elapsed(self, previous, frame):
        by_counter = ((frame.counter - previous.counter) & 0xFFFF) / 1000
        by_date = frame.date - previous.date
        if abs(by_counter - by_date) <= COUNTER_TOLERANCE:
            return by_counter
        # the counter restarted: trust the date
        return float(by_date) if by_date > GAP_SECONDS or by_date < 0 else 0.1

    def audio_offset(self, picture, frame):
        """The counter has 16 bits: the difference is taken as the shortest one."""
        difference = (frame.counter - picture.counter + 0x8000) & 0xFFFF
        return (difference - 0x8000) / 1000

    def decode_audio(self, frame):
        start = frame.position + HEADER_SIZE
        fields = self.read_at(start, frame.payload_position - start)
        for i in range(0, len(fields) - 3, 4):
            if fields[i] == AUDIO_FORMAT:
                codec, rate = fields[i + 2], fields[i + 3]
                decoder = AUDIO_DECODERS.get(codec)
                if not decoder or rate >= len(AUDIO_RATES):
                    return None
                return AUDIO_RATES[rate], decoder(self.payload(frame))
        return None

    def picture_size(self, key_frame):
        start = key_frame.position + HEADER_SIZE
        codec, size = parse_extension(self.read_at(start, key_frame.payload_position - start))
        if codec == H265_CODEC:
            raise H265Error()
        if codec is not None and codec not in H264_CODECS:
            raise RecordingError('unsupported_codec')
        return size


@dataclass(eq=False)
class DavFile(Recording):
    path: str
    size: int = 0

    @property
    def location(self):
        return self.path

    @property
    def file_name(self):
        return os.path.basename(self.path)

    def open(self):
        return DhavSource(open(self.path, 'rb'), os.path.getsize(self.path))


def describe_name(name):
    """(channel, start, end) from a standard file name, or None."""
    match = STANDARD_NAME.match(name)
    if not match:
        return None
    try:
        start, end = parse_stamp(match[3]), parse_stamp(match[4])
    except ValueError:
        return None
    return (int(match[1]), start, end) if end > start else None


def describe_content(path):
    """(channel, start, end) read from inside the file, or None if it is not DHAV."""
    size = os.path.getsize(path)
    with open(path, 'rb') as f:
        header = f.read(HEADER_SIZE)
        first = parse_header(header)
        if not first:
            return None
        end = first.date + 1
        f.seek(max(0, size - TRAILER_SIZE))
        trailer = f.read(TRAILER_SIZE)
        if trailer[:4] == TRAILER_MAGIC:
            f.seek(max(0, size - struct.unpack('<I', trailer[4:])[0]))
            last = parse_header(f.read(HEADER_SIZE))
            if last:
                end = max(end, last.date)
    return header[CHANNEL_OFFSET] + 1, first.date, end
