"""Small fake recordings, so the tests run on any PC.

A two-second test pattern (tests/data/sample.h264, 128x96, 10 frames per
second) is repeated and wrapped the way Intelbras recorders do.
"""
import os
import re
import struct
import time
import zlib
from dataclasses import dataclass, field

from owlback import audio
from owlback.timestamps import parse_stamp

FPS = 10
WIDTH, HEIGHT = 128, 96
H264, H265 = 2, 12                          # codec codes of the DHAV container
KEY, DELTA, AUDIO = 0xFD, 0xFC, 0xF0
START = parse_stamp('20260310080000')
CLOCK_START = 832 << 30                     # the counter of .264 files is large and unrelated to the date
H265_START = b'\x00\x00\x00\x01\x40\x01\x0c\x01'      # a parameter set that only exists in H.265

# sound: 8 kHz, with a click at the start of every second, to check that it keeps time
RATE = 8000
CLICK_SECONDS, CLICK_LEVEL = 0.05, 8000
DAV_SOUND_STEP, DC_SOUND_STEP = 0.08, 0.04       # seconds in each sound frame
DAV_SOUND_FORMAT = bytes([0x83, 1, 0x0E, 2, 0x96, 0, 0, 0])     # A-law, 8 kHz
DC_SOUND_FORMATS = {'ulaw': b'\x22\x04\xf4\x01', 'adpcm': b'\x20\x04\xf4\x01'}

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


def sound(start, count):
    """Samples from `start` seconds of the recording: a square wave just after each whole second."""
    values = []
    for i in range(count):
        at = start + i / RATE
        is_click = at - int(at) < CLICK_SECONDS
        values.append((CLICK_LEVEL if i % 8 < 4 else -CLICK_LEVEL) if is_click else 0)
    return values


def nearest_code(table, value):
    return min(range(256), key=lambda code: abs(table[code] - value))


G711_CODES = {name: {v: nearest_code(table, v) for v in (0, CLICK_LEVEL, -CLICK_LEVEL)}
              for name, table in (('alaw', audio.ALAW), ('ulaw', audio.ULAW))}


def encode_ima(values):
    """HiSilicon DVI4: the state, then two samples per byte, high half first."""
    sample, index, codes = 0, 0, []
    out = struct.pack('<hBB', sample, index, 0)
    for value in values:
        step, difference, code = audio.STEPS[index], value - sample, 0
        if difference < 0:
            code, difference = 8, -difference
        change = step >> 3
        for bit, part in ((4, step), (2, step >> 1), (1, step >> 2)):
            if difference >= part:
                code, difference, change = code | bit, difference - part, change + part
        sample = max(-32768, min(32767, sample - change if code & 8 else sample + change))
        index = max(0, min(88, index + audio.INDEX_CHANGES[code & 7]))
        codes.append(code)
    return out + bytes(high << 4 | low for high, low in zip(codes[::2], codes[1::2]))


def dc_sound(at, codec):
    values = sound(at, round(DC_SOUND_STEP * RATE))
    data = encode_ima(values) if codec == 'adpcm' else bytes(G711_CODES['ulaw'][v] for v in values)
    return b'\x00\x01' + struct.pack('<H', len(data) // 2) + data


def pack_date(t):
    y, mo, d, h, mi, s = time.gmtime(t)[:6]
    return (y - 2000) << 26 | mo << 22 | d << 17 | h << 12 | mi << 6 | s


def dhav_frame(kind, t, body, channel=1, counter=None, codec=H264):
    extension = b''
    if kind == KEY:
        extension = bytes([0x80, 0, WIDTH // 8, HEIGHT // 8, 0x81, 0, codec, 0])
    elif kind == AUDIO:
        extension = DAV_SOUND_FORMAT
    counter = round(t * 1000) if counter is None else counter
    length = 24 + len(extension) + len(body) + 8
    header = struct.pack('<4sBBBBIIIHBB', b'DHAV', kind, 0, channel - 1, 0, 0, length,
                         pack_date(t), counter & 0xFFFF, len(extension), 0)
    return header + extension + body + b'dhav' + struct.pack('<I', length)


def pack_bytes(t):
    y, *rest = time.gmtime(t)[:6]
    return bytes([y - 2000, *rest])


def dc_frame(tag, t, body, channel=1, counter=None, sound_format=b''):
    def field(kind, data):
        return bytes([kind, len(data) + 4, 0, 0]) + data
    counter = CLOCK_START + (round(t * 1000) if counter is None else counter)
    fields = [field(3, struct.pack('<Q', counter)), field(1, struct.pack('<HBB', WIDTH, HEIGHT // 16, FPS))]
    if sound_format:
        fields.append(field(5, sound_format))
    if tag == b'2dc':
        fields.append(field(2, pack_bytes(t) + bytes(2)))
    extra = b''.join(fields)
    size = struct.pack('<I', len(body))[:3]
    frame = bytes([channel - 1]) + tag + size + b'\0' + struct.pack('<HBB', len(extra), 0, len(fields)) + extra + body
    return frame + bytes(-len(frame) % 32)


@dataclass
class Video:
    """What to put in a fake recording. Times are seconds from its start."""
    start: int = START
    seconds: int = 30
    channel: int = 1
    vehicle: str = ''                       # makes the pictures of each vehicle different
    audio: bool = False                     # with sound: A-law in .dav, and in .264...
    audio_codec: str = 'ulaw'               # ...'ulaw' or 'adpcm'
    codec: int = H264
    hole: tuple = ()                        # (from, to): nothing was recorded
    counter_restart: float = None           # the millisecond counter jumps here
    without_headers: tuple = ()             # (from, to): key frames without SPS and PPS
    filler: int = 0                         # bytes added to each picture, ignored by decoders
    leftover: int = 0                       # seconds before the start of a stray picture written first
    frames: int = field(default=0, init=False)

    def pictures(self):
        """(seconds from the start, is it a key frame, data, counter) of each picture."""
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
            if self.filler:
                body += b'\x00\x00\x00\x01\x0c' + b'\xff' * self.filler + b'\x80'
            counter = round(at * 1000)
            if self.counter_restart is not None and at >= self.counter_restart:
                counter += 30000
            self.frames += 1
            yield at, is_key, body, counter

    def sound_frames(self, step):
        """(seconds from the start, counter) of each sound frame, as long as the pictures."""
        if not self.audio:
            return
        for i in range(round(self.seconds / step)):
            at = i * step
            if not (self.hole and self.hole[0] <= at < self.hole[1]):
                yield at, round(at * 1000)

    def to_dhav(self):
        """Each sound frame is saved after the next picture, as the recorders do."""
        out, sounds = [], list(self.sound_frames(DAV_SOUND_STEP))
        if self.leftover:
            out.append(dhav_frame(DELTA, self.start - self.leftover, PICTURES[1][1], self.channel, 0, self.codec))
        for at, is_key, body, counter in self.pictures():
            out.append(dhav_frame(KEY if is_key else DELTA, self.start + at, body, self.channel, counter, self.codec))
            while sounds and sounds[0][0] < at:
                when, sound_counter = sounds.pop(0)
                data = bytes(G711_CODES['alaw'][v] for v in sound(when, round(DAV_SOUND_STEP * RATE)))
                out.append(dhav_frame(AUDIO, self.start + when, data, self.channel, sound_counter))
        return b''.join(out)

    def to_dc(self):
        """The same video as the content of a .264 file."""
        out, sounds = [], list(self.sound_frames(DC_SOUND_STEP))
        for at, is_key, body, counter in self.pictures():
            if self.codec == H265:
                body = H265_START + bytes(100)
            out.append(dc_frame(b'2dc' if is_key else b'3dc', self.start + at, body, self.channel, counter))
            while sounds and sounds[0][0] < at + 1 / FPS:
                when, sound_counter = sounds.pop(0)
                out.append(dc_frame(b'4dc', self.start + when, dc_sound(when, self.audio_codec), self.channel,
                                    sound_counter, DC_SOUND_FORMATS[self.audio_codec]))
        return b''.join(out)

    def marker(self):
        """An SEI message, ignored by decoders."""
        text = (self.vehicle or 'owlback').encode()
        return b'\x00\x00\x00\x01\x06\x05' + bytes([16 + len(text)]) + b'owlback-test-sei' + text + b'\x80'

    def file_name(self):
        a, b = (time.strftime('%Y%m%d%H%M%S', time.gmtime(t)) for t in (self.start, self.start + self.seconds))
        return f'Canal{self.channel}_Regular_{a}_{b}.dav'

    def dc_name(self, extension='.264'):
        day, a, b = (time.strftime(pattern, time.gmtime(t)) for pattern, t in (
            ('%y%m%d', self.start), ('%H%M%S', self.start), ('%H%M%S', self.start + self.seconds - 1)))
        return f'{0:016}-{day}-{a}-{b}-{0:04}{self.channel:02}000070{extension}'

    def save(self, folder, name=None):
        return write_file(folder, name or self.file_name(), self.to_dhav())

    def save_dc(self, folder, name=None):
        return write_file(folder, name or self.dc_name(), self.to_dc())


def write_file(folder, name, data):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, 'xb') as f:
        f.write(data)
    return path


# ---------------------------------------------------------------- numbered files

VOLUME_BLOCK, VOLUME_DATA = 4 << 20, 4096
VOLUME_HEADER = 32
VOLUME_INDEX_AT = 0x1820                    # entry of block 0 in the index


def volume_block(video, data, index, recording, sequence, date=None, kind=7, event=1):
    """One block: a header with its CRC-32, then the frames."""
    header = struct.pack('<IH6sB5xH2xIH', sequence, kind, pack_bytes(date or video.start), video.channel - 1,
                         recording, event, index)
    header += struct.pack('<I', zlib.crc32(header))
    return (header.ljust(VOLUME_DATA, b'\0') + data).ljust(VOLUME_BLOCK, b'\0')


def volume_blocks(video, recording, sequence=0, leftover=b'', index=0, event=1):
    """The blocks of one video. `leftover`: old data after its end; index: the place of its first block."""
    data, size = video.to_dc(), VOLUME_BLOCK - VOLUME_DATA
    parts = [data[i:i + size] for i in range(0, len(data), size)]
    parts[-1] = (parts[-1] + leftover)[:size]
    step = video.seconds / (len(data) / size)
    return [volume_block(video, part, index + i, recording, sequence + i, video.start + int(i * step), event=event)
            for i, part in enumerate(parts)]


def write_volume(folder, blocks, per_file=2, extension='.dav'):
    """0001.dav, 0002.dav... with the blocks in this order."""
    for n, i in enumerate(range(0, len(blocks), per_file), 1):
        write_file(folder, f'{n:04}{extension}', b''.join(blocks[i:i + per_file]))


def write_card_volume(folder, blocks, listed=None, per_file=2):
    """0001, 0002... as on the card of an MVD 3204: block 0 is the index of the others.

    listed: the blocks the index describes, if not the ones written.
    """
    index = bytearray(VOLUME_BLOCK)
    index[4:6] = struct.pack('<H', 3)
    index[0xA0:0xA7] = b'rmfs4.0'
    for n, block in enumerate(listed or blocks, 1):
        at = VOLUME_INDEX_AT + n * VOLUME_HEADER
        index[at:at + VOLUME_HEADER] = block[:VOLUME_HEADER]
    write_volume(folder, [bytes(index), *blocks], per_file, extension='')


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
