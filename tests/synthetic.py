"""Small fake recordings, so the tests run on any PC.

A two-second test pattern (tests/data/sample.h264, 128x96, 10 frames per
second) is repeated and wrapped the way an Intelbras recorder does.
"""
import os
import re
import struct
import time
from dataclasses import dataclass, field

from owlback.timestamps import parse_stamp

FPS = 10
WIDTH, HEIGHT = 128, 96
H264, H265 = 2, 12                          # codec codes of the DHAV container
KEY, DELTA, AUDIO = 0xFD, 0xFC, 0xF0
START = parse_stamp('20260310080000')

SAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'sample.h264')


def load_pictures():
    """The sample split into pictures: [(is_key, bytes)]."""
    with open(SAMPLE, 'rb') as f:
        nals = [n for n in re.split(rb'\x00\x00\x00?\x01', f.read()) if n]
    pictures, headers = [], b''
    for nal in nals:
        kind, nal = nal[0] & 31, b'\x00\x00\x00\x01' + nal
        if kind in (7, 8):
            headers += nal
        else:
            pictures.append((kind == 5, headers + nal))
            headers = b''
    return pictures


PICTURES = load_pictures()


def pack_date(t):
    y, mo, d, h, mi, s = time.gmtime(t)[:6]
    return (y - 2000) << 26 | mo << 22 | d << 17 | h << 12 | mi << 6 | s


def dhav_frame(kind, t, body, channel=1, counter=None, codec=H264):
    extension = b''
    if kind == KEY:
        extension = bytes([0x80, 0, WIDTH // 8, HEIGHT // 8, 0x81, 0, codec, 0])
    counter = round(t * 1000) if counter is None else counter
    length = 24 + len(extension) + len(body) + 8
    header = struct.pack('<4sBBBBIIIHBB', b'DHAV', kind, 0, channel - 1, 0, 0, length,
                         pack_date(t), counter & 0xFFFF, len(extension), 0)
    return header + extension + body + b'dhav' + struct.pack('<I', length)


@dataclass
class Video:
    """What to put in a fake recording. Times are seconds from its start."""
    start: int = START
    seconds: int = 30
    channel: int = 1
    vehicle: str = ''                       # makes the pictures of each vehicle different
    audio: bool = False
    codec: int = H264
    hole: tuple = ()                        # (from, to): nothing was recorded
    counter_restart: float = None           # the millisecond counter jumps here
    without_headers: tuple = ()             # (from, to): key frames without SPS and PPS
    frames: int = field(default=0, init=False)

    def to_dhav(self):
        out = []
        self.frames = 0
        for i in range(self.seconds * FPS):
            at = i / FPS
            if self.hole and self.hole[0] <= at < self.hole[1]:
                continue
            is_key, body = PICTURES[i % len(PICTURES)]
            if is_key:
                if self.without_headers and self.without_headers[0] <= at < self.without_headers[1]:
                    body = body[body.index(b'\x00\x00\x01\x65') - 1:]
                body = self.marker() + body
            counter = round(at * 1000)
            if self.counter_restart is not None and at >= self.counter_restart:
                counter += 30000
            out.append(dhav_frame(KEY if is_key else DELTA, self.start + at, body, self.channel, counter, self.codec))
            self.frames += 1
            if self.audio:
                out.append(dhav_frame(AUDIO, self.start + at, b'\xd5' * 800, self.channel, counter))
        return b''.join(out)

    def marker(self):
        """An SEI message, ignored by decoders."""
        text = (self.vehicle or 'owlback').encode()
        return b'\x00\x00\x00\x01\x06\x05' + bytes([16 + len(text)]) + b'owlback-test-sei' + text + b'\x80'

    def file_name(self):
        a, b = (time.strftime('%Y%m%d%H%M%S', time.gmtime(t)) for t in (self.start, self.start + self.seconds))
        return f'Canal{self.channel}_Regular_{a}_{b}.dav'

    def save(self, folder, name=None):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name or self.file_name())
        with open(path, 'xb') as f:
            f.write(self.to_dhav())
        return path


# ---------------------------------------------------------------- SD card

SECTOR = 512
CARD_PAGE = 4096
BLOCK = 128 * SECTOR
PARTITION = 64 * SECTOR
ENTRIES = 0x8000                            # position of the index in the partition
BLOCKS_START = 0x4FF000                     # position of block 0 in the partition
ENTRY = struct.Struct('<BBHIIIHHIIBBBB')


def write_card(path, videos, secondary=()):
    """Image of a DHFS 4.1 card holding the videos. `secondary`: low-resolution streams."""
    rows, blocks = [bytes(ENTRY.size)], {}
    for video, is_main in [(v, True) for v in videos] + [(v, False) for v in secondary]:
        add_card_video(rows, blocks, video, is_main)
    with open(path, 'xb') as f:
        f.write(b'DHFS4.1')
        f.seek(0x3C00 + 0x40 + 0x24)
        f.write(struct.pack('<I4xI', PARTITION // SECTOR, 1 << 16))
        f.seek(PARTITION + 0x4400 + 0x2C)
        f.write(struct.pack('<II', SECTOR, BLOCK // SECTOR))
        f.seek(PARTITION + 0x4400 + 0x44)
        f.write(struct.pack('<I4xI', ENTRIES // SECTOR, len(rows)))
        f.seek(PARTITION + ENTRIES)
        f.write(b''.join(rows))
        for i, (offset, data) in blocks.items():
            f.seek(PARTITION + BLOCKS_START + i * BLOCK + offset)
            f.write(data)
        f.truncate(PARTITION + BLOCKS_START + len(rows) * BLOCK)


def add_card_video(rows, blocks, video, is_main):
    """The main block holds the first page of the video; the others follow in a chain."""
    data, first = video.to_dhav(), len(rows)
    blocks[first] = (BLOCK - CARD_PAGE, data[:CARD_PAGE])
    rest = range(CARD_PAGE, len(data), BLOCK - CARD_PAGE)
    dates = pack_date(video.start), pack_date(video.start + video.seconds)
    stream = 0 if is_main else 8
    for n, at in enumerate([None, *rest]):
        piece = data[at:at + BLOCK - CARD_PAGE] if at is not None else b''
        following = first + n + 1 if n < len(rest) else 0
        used = -(-(CARD_PAGE + len(piece)) // SECTOR)
        rows.append(ENTRY.pack(1 if n == 0 else 2, video.channel - 1, 0, *dates, following, used, 0, 0,
                               first, 0, 0, 0, stream))
        if at is not None:
            blocks[first + n] = (CARD_PAGE, piece)
