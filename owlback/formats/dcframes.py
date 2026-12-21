"""Frames of the Intelbras recorders that save .264 files and numbered .dav files.

Each frame is a 12-byte header, a list of fields (counter, picture size, date...)
and the data, padded to a multiple of 32 bytes. The header starts with the camera
and a tag such as "2dc", which says what the frame holds.
"""
import calendar
import struct
from dataclasses import dataclass

from owlback import audio, h264
from owlback.formats.base import SPS_SEARCH_BYTES, Frame, FrameSource, H265Error, RecordingError
from owlback.formats.extents import round_up

TAG_SIZE, TAG_OFFSET = 3, 1
KEY, DELTA, AUDIO = b'2dc', b'3dc', b'4dc'
TAGS = {KEY, DELTA, AUDIO}

HEADER = struct.Struct('<B3sHBBHBB')    # camera, tag, size (16 + 8 bits), checksum, size of the fields, ?, count
FIELD = struct.Struct('<BB2x')          # kind, size including these 4 bytes
PICTURE, DATE, COUNTER, AUDIO_FORMAT = 1, 2, 3, 5
KNOWN_FIELDS_SIZE = 64                  # the fields used here come first
MAX_FIELDS_SIZE = 4096
ALIGNMENT = 32

COUNTER_TOLERANCE = 1.2                 # seconds between the counter and the date

# sound: the first byte of the format field says the codec; the data comes in a HiSilicon
# frame: 00 01, its size in 16-bit words, 00
AUDIO_DECODERS = {0x20: audio.decode_dvi4, 0x22: audio.decode_ulaw}
AUDIO_RATE = 8000
HISILICON_MARK, HISILICON_HEADER = b'\x00\x01', 4
DEFAULT_PICTURE_SIZE = (1280, 720)
H265_PARAMETER_SETS = range(32, 35)     # NAL units only found in H.265


@dataclass(slots=True)
class DcFrame(Frame):
    channel: int
    picture_size: tuple
    key: Frame = None           # the key frame before this one
    audio_format: bytes = b''


def pack_seconds(year, month, day, hour, minute, second):
    """Seconds, or None if it is not a valid date."""
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour < 24 and minute < 60 and second < 60):
        return None
    return calendar.timegm((2000 + year, month, day, hour, minute, second))


def parse_fields(data):
    """{kind: content}"""
    fields, i = {}, 0
    while i + FIELD.size <= len(data):
        kind, size = FIELD.unpack_from(data, i)
        if size < FIELD.size:
            break
        fields[kind] = data[i + FIELD.size:i + size]
        i += size
    return fields


def parse_frame(data, position=0):
    """The DcFrame that starts these bytes, or None. Only key frames have a date."""
    if len(data) < HEADER.size:
        return None
    camera, tag, size_low, size_high, _, fields_size, _, _ = HEADER.unpack_from(data)
    if tag not in TAGS or fields_size > MAX_FIELDS_SIZE:
        return None
    fields = parse_fields(data[HEADER.size:HEADER.size + min(fields_size, KNOWN_FIELDS_SIZE)])
    if len(fields.get(COUNTER, b'')) < 8:
        return None
    date = pack_seconds(*fields[DATE][:6]) if tag == KEY and len(fields.get(DATE, b'')) >= 6 else None
    if tag == KEY and date is None:
        return None
    size = size_high << 16 | size_low
    payload = HEADER.size + fields_size
    return DcFrame(position, position + round_up(payload + size, ALIGNMENT), position + payload, size,
                   tag in (KEY, DELTA), tag == KEY, date, int.from_bytes(fields[COUNTER][:8], 'little'),
                   tag == AUDIO, camera + 1, parse_picture_size(fields.get(PICTURE, b'')),
                   audio_format=fields.get(AUDIO_FORMAT, b''))


def parse_picture_size(field):
    if len(field) < 3:
        return DEFAULT_PICTURE_SIZE
    width, height = struct.unpack_from('<HB', field)
    return width or DEFAULT_PICTURE_SIZE[0], height * 16 or DEFAULT_PICTURE_SIZE[1]


class DcSource(FrameSource):
    KEY_SIGNATURE, KEY_OFFSET = KEY, TAG_OFFSET

    def __init__(self, stream, size):
        super().__init__(stream, size)
        self.last_key = None

    def frame_at(self, position):
        frame = parse_frame(self.read_at(position, HEADER.size + KNOWN_FIELDS_SIZE), position)
        if not frame:
            return None
        if self.size - ALIGNMENT < frame.payload_position + frame.payload_size <= self.size:
            frame.end = min(frame.end, self.size)   # the last frame may have no padding
        if not self.fits(frame):
            return None
        if frame.is_key:
            self.last_key = frame
        elif self.last_key:
            key = frame.key = self.last_key
            frame.date = key.date + (frame.counter - key.counter) // 1000
        else:
            frame.date = 0                          # not read before the first key frame
        return frame

    def is_intact(self, frame):
        return frame.end == self.size or self.read_at(frame.end + TAG_OFFSET, TAG_SIZE) in TAGS

    def elapsed(self, previous, frame):
        """By the counter, corrected when the recorder's clock was adjusted or the counter restarted."""
        by_counter = (frame.counter - previous.counter) / 1000
        if not frame.is_key:
            return by_counter
        key = previous if previous.is_key else previous.key
        adjustment = frame.date - key.date - (frame.counter - key.counter) / 1000
        return by_counter if abs(adjustment) <= COUNTER_TOLERANCE else by_counter + adjustment

    def decode_audio(self, frame):
        decoder = AUDIO_DECODERS.get(frame.audio_format[0]) if frame.audio_format else None
        data = self.payload(frame) if decoder else b''
        if data[:2] != HISILICON_MARK:
            return None
        size = 2 * int.from_bytes(data[2:4], 'little')
        return AUDIO_RATE, decoder(data[HISILICON_HEADER:HISILICON_HEADER + size])

    def picture_size(self, key_frame):
        nals = h264.split_nals(self.payload(key_frame, SPS_SEARCH_BYTES))
        if any(h264.nal_type(nal) == h264.SPS for nal in nals):
            return key_frame.picture_size
        if nals and nals[0][0] >> 1 & 63 in H265_PARAMETER_SETS:
            raise H265Error()
        raise RecordingError('unsupported_codec')
