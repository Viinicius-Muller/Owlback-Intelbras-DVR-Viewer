"""Owlback - local server (Python standard library only).

Built for Intelbras vehicle DVRs (MVD line). Their .dav files use Dahua's DHAV
container, so other recorders based on it may work too.

Recordings are only ever opened for reading. Times are "naive seconds": the
recorder's wall clock converted as if it were UTC.
"""
import calendar
import json
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, 'web', 'index.html')
CONFIG = os.path.join(ROOT, 'config.json')
NAME = re.compile(r'^Canal(\d+)_(?:([^_]+)_)?(\d{14})_(\d{14})\.dav$', re.I)
PLATE = re.compile(r'(?<![A-Z0-9])[A-Z]{3}-?\d[A-Z0-9]\d{2}(?![A-Z0-9])', re.I)
NOWIN = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
KEY, DELTA = 0xFD, 0xFC
FRAME_TYPES = {0xF0, 0xF1, 0xFB, 0xFC, 0xFD, 0xFE}
SEGMENT = 20.0          # seconds of recording per segment
GAP = 2.0               # clock jump that counts as a hole in the recording
MAX_SEGMENT = 48 << 20


class DavError(Exception):
    pass


# ---------------------------------------------------------------- DHAV

def unpack_date(v):
    y, mo, d = 2000 + (v >> 26), (v >> 22) & 15, (v >> 17) & 31
    h, mi, s = (v >> 12) & 31, (v >> 6) & 63, v & 63
    if not (1 <= mo <= 12 and 1 <= d <= 31 and h < 24 and mi < 60 and s < 60):
        return None
    return calendar.timegm((y, mo, d, h, mi, s))


def parse_stamp(s):
    return calendar.timegm(time.strptime(s, '%Y%m%d%H%M%S'))


def stamp(t, fmt='%Y%m%d_%H%M%S'):
    return time.strftime(fmt, time.gmtime(t))


def frame_header(h):
    """(kind, length, date, ms, ext_length) or None."""
    if len(h) < 24 or h[:4] != b'DHAV' or h[4] not in FRAME_TYPES:
        return None
    length, date, ms, ext = struct.unpack_from('<IIHB', h, 12)
    date = unpack_date(date)
    if length < 32 + ext or length > (32 << 20) or date is None:
        return None
    return h[4], length, date, ms, ext


def find_key(f, off, size, limit=None):
    """First valid key frame at offset >= off: (offset, date) or None."""
    limit = size if limit is None else min(limit, size)
    pos, tail = off, b''
    while pos < limit:
        f.seek(pos)
        chunk = f.read(256 << 10)
        if not chunk:
            return None
        buf, base = tail + chunk, pos - len(tail)
        i = buf.find(b'DHAV\xfd')
        while i >= 0:
            o = base + i
            if o >= limit:
                return None
            f.seek(o)
            h = frame_header(f.read(24))
            if h:
                f.seek(o + h[1] - 8)
                if f.read(8) == b'dhav' + struct.pack('<I', h[1]):
                    return o, h[2]
            i = buf.find(b'DHAV\xfd', i + 1)
        tail = buf[-4:]
        pos += len(chunk)
    return None


def locate(f, size, t):
    """Offset of a key frame dated <= t-1 (or the first one in the file)."""
    first = find_key(f, 0, size)
    if not first:
        raise DavError('Nenhum quadro de vídeo encontrado')
    best, lo, hi, want = first[0], first[0], size, int(t) - 1
    if first[1] >= want:
        return best
    while hi - lo > (256 << 10):
        mid = (lo + hi) // 2
        k = find_key(f, mid, size, hi)
        if k and k[1] <= want:
            best = lo = k[0]
        else:
            hi = mid
    while True:             # fine search inside the last stretch
        k = find_key(f, best + 5, size)
        if not k or k[1] > want:
            return best
        best = k[0]


NAL_SPLIT = re.compile(rb'\x00\x00\x01')


def split_nals(body):
    nals = (n.rstrip(b'\x00') for n in NAL_SPLIT.split(body)[1:])
    return [n for n in nals if n]


def video_info(ext):
    """Read codec and resolution from the key frame's extension fields."""
    codec = w = h = None
    i = 0
    while i + 4 <= len(ext):
        c = ext[i]
        if c == 0x80:
            w, h, i = ext[i + 2] * 8, ext[i + 3] * 8, i + 4
        elif c == 0x81:
            codec, i = ext[i + 2], i + 4
        elif c == 0x82 and i + 8 <= len(ext):
            w, h = struct.unpack_from('<HH', ext, i + 4)
            i += 8
        else:
            break
    return codec, w or 1280, h or 720


class Segment:
    """Frames of a continuous stretch, each with its precise time."""
    __slots__ = ('frames', 'start', 'end', 'next', 'sps', 'pps', 'width', 'height', 'gap')


def read_segment(f, size, off, want=None, base=None, seconds=SEGMENT, keys=False):
    """Read from the key frame at `off` until ~`seconds` past the useful start.

    want: drop the GOPs that end before this time.
    base: exact time of the first frame (continuing the previous segment).
    keys: key frames only, for high speeds.
    """
    frames, sps, pps, info = [], None, None, None
    t = 0.0
    prev_ms = prev_date = first_date = None
    anchor = None           # largest (date - t): the moment the second ticked over
    total, nxt, gap = 0, -1, False
    target = None
    pos = off
    while pos + 24 <= size:
        f.seek(pos)
        head = frame_header(f.read(24))
        if not head:        # damaged stretch: resume at the next key frame
            k = find_key(f, pos + 1, size)
            if not k:
                break
            if frames:
                nxt, gap = k[0], True
                break
            pos = k[0]
            continue
        kind, length, date, ms, ext = head
        if pos + length > size:
            break           # truncated last frame
        if kind not in (KEY, DELTA) or (prev_ms is None and kind != KEY):
            pos += length
            continue
        if prev_ms is None:
            dt, first_date = 0.0, date
        else:
            dt = ((ms - prev_ms) & 0xFFFF) / 1000
            dd = date - prev_date
            if abs(dt - dd) > 1.2:          # the counter restarted: trust the date
                dt = float(dd) if dd > GAP or dd < 0 else 0.1
        if dt > GAP or dt < 0:
            k = (pos, date) if kind == KEY else find_key(f, pos, size)
            nxt, gap = (k[0] if k else -1), True
            break
        if kind == KEY and frames:
            if target is None:
                est = base if base is not None else first_date
                target = seconds if want is None else max(want - est, 0) + seconds
            f.seek(pos + 24)
            new = [n for n in split_nals(f.read(min(length - 32, ext + 512))[ext:]) if n[0] & 31 == 7]
            if t + dt >= target or total > MAX_SEGMENT or (new and sps and new[0] != sps):
                nxt = pos
                t += dt
                break
        t += dt
        anchor = date - t if anchor is None else max(anchor, date - t)
        prev_ms, prev_date = ms, date
        if keys and kind == DELTA:
            pos += length
            continue
        f.seek(pos + 24)
        body = f.read(length - 32)
        if kind == KEY and info is None:
            info = video_info(body[:ext])
            if info[0] not in (None, 2, 4, 8):
                raise DavError('Codec de vídeo não suportado (o arquivo não é H.264)')
        out = bytearray()
        for n in split_nals(body[ext:]):
            nt = n[0] & 31
            if nt == 7:
                sps = sps or n
            elif nt == 8:
                pps = pps or n
            elif nt != 9:
                out += struct.pack('>I', len(n)) + n
        if out:
            frames.append((t, bytes(out), kind == KEY))
            total += len(out)
        pos += length
    if not frames or not sps or not pps:
        raise DavError('Trecho sem vídeo legível')
    if nxt < 0 or gap:
        t += 0.1            # t: time of the last frame read
    origin = base if base is not None and abs(base - anchor) < 1.5 else anchor
    frames = [(origin + x, d, k) for x, d, k in frames]
    if want is not None:
        cut = 0
        for i, fr in enumerate(frames):
            if fr[2] and fr[0] <= want:
                cut = i
        frames = frames[cut:]
    s = Segment()
    s.frames, s.start, s.end = frames, frames[0][0], origin + t
    s.next, s.gap, s.sps, s.pps = nxt, gap, sps, pps
    _, s.width, s.height = info
    return s


# ---------------------------------------------------------------- Fragmented MP4

def box(name, *parts):
    p = b''.join(parts)
    return struct.pack('>I', len(p) + 8) + name + p


def full(name, ver, flags, *parts):
    return box(name, struct.pack('>I', ver << 24 | flags), *parts)


MATRIX = struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)


def init_segment(s):
    w, h = s.width, s.height
    avcc = box(b'avcC', b'\x01' + s.sps[1:4] + b'\xff\xe1' + struct.pack('>H', len(s.sps)) + s.sps
               + b'\x01' + struct.pack('>H', len(s.pps)) + s.pps)
    avc1 = box(b'avc1', bytes(6), struct.pack('>H', 1), bytes(16), struct.pack('>HH', w, h),
               struct.pack('>III', 0x480000, 0x480000, 0), struct.pack('>H', 1), bytes(32),
               struct.pack('>Hh', 24, -1), avcc)
    stbl = box(b'stbl', full(b'stsd', 0, 0, struct.pack('>I', 1), avc1),
               full(b'stts', 0, 0, bytes(4)), full(b'stsc', 0, 0, bytes(4)),
               full(b'stsz', 0, 0, bytes(8)), full(b'stco', 0, 0, bytes(4)))
    dinf = box(b'dinf', full(b'dref', 0, 0, struct.pack('>I', 1), full(b'url ', 0, 1)))
    minf = box(b'minf', full(b'vmhd', 0, 1, bytes(8)), dinf, stbl)
    mdia = box(b'mdia', full(b'mdhd', 0, 0, struct.pack('>IIIIHH', 0, 0, 1000, 0, 0x55C4, 0)),
               full(b'hdlr', 0, 0, bytes(4), b'vide', bytes(12), b'Video\0'), minf)
    tkhd = full(b'tkhd', 0, 3, struct.pack('>IIIII', 0, 0, 1, 0, 0), bytes(16), MATRIX,
                struct.pack('>II', w << 16, h << 16))
    mvhd = full(b'mvhd', 0, 0, struct.pack('>IIII', 0, 0, 1000, 0), struct.pack('>IH', 0x10000, 0x100),
                bytes(10), MATRIX, bytes(24), struct.pack('>I', 2))
    mvex = box(b'mvex', full(b'trex', 0, 0, struct.pack('>IIIII', 1, 1, 0, 0, 0)))
    return (box(b'ftyp', b'isom', struct.pack('>I', 512), b'isomiso6avc1mp41')
            + box(b'moov', mvhd, box(b'trak', tkhd, mdia), mvex))


def fragment(frames, end, epoch, seq=1, scale=1):
    """scale: how many seconds of recording fit in 1 s of video."""
    times = [max(0, round((t - epoch) * 1000 / scale)) for t, _, _ in frames]
    times.append(max(times[-1] + 1, round((end - epoch) * 1000 / scale)))
    rows = b''.join(struct.pack('>III', max(0, times[i + 1] - times[i]), len(d),
                                0x02000000 if k else 0x01010000)
                    for i, (_, d, k) in enumerate(frames))

    def moof(offset):
        trun = full(b'trun', 0, 0x000701, struct.pack('>Ii', len(frames), offset), rows)
        return box(b'moof', full(b'mfhd', 0, 0, struct.pack('>I', seq)),
                   box(b'traf', full(b'tfhd', 0, 0x020000, struct.pack('>I', 1)),
                       full(b'tfdt', 1, 0, struct.pack('>Q', times[0])), trun))
    return moof(len(moof(0)) + 8) + box(b'mdat', *[d for _, d, _ in frames])


# ---------------------------------------------------------------- Library

def inspect(path):
    """(channel, start, end) read from inside a .dav with a non-standard name."""
    size = os.path.getsize(path)
    with open(path, 'rb') as f:
        raw = f.read(24)
        h = frame_header(raw)
        if not h:
            return None
        end = h[2] + 1
        f.seek(max(0, size - 8))
        t = f.read(8)
        if t[:4] == b'dhav':
            f.seek(max(0, size - struct.unpack('<I', t[4:])[0]))
            last = frame_header(f.read(24))
            if last:
                end = max(end, last[2])
        return raw[6] + 1, h[2], end


class Library:
    sizes = None
    exact = True            # each recording is a file with its own name and size

    def __init__(self, folder):
        self.folder, self.files, self.others = folder, [], []
        odd = []
        for root, _, names in os.walk(folder):
            for n in names:
                if not n.lower().endswith('.dav'):
                    continue
                p, m, a, b = os.path.join(root, n), NAME.match(n), 0, 0
                if m:
                    try:
                        a, b = parse_stamp(m[3]), parse_stamp(m[4])
                    except ValueError:
                        pass
                if b > a:
                    self._add(p, int(m[1]), a, b)
                else:
                    odd.append(p)

        def look(p):
            try:
                return p, inspect(p)
            except OSError:
                return p, None
        with ThreadPoolExecutor(8) as ex:
            for p, r in ex.map(look, odd):
                if r:
                    self._add(p, *r)
                else:
                    self.others.append(os.path.relpath(p, folder))
        self.others.sort()
        self.files.sort(key=lambda x: (x['start'], x['ch'], x['path']))
        for i, x in enumerate(self.files):
            x['id'] = i

    def _add(self, path, ch, a, b):
        self.files.append({'path': path, 'ch': ch, 'start': a, 'end': b})

    @staticmethod
    def open(x):
        return open(x['path'], 'rb'), os.path.getsize(x['path'])

    def size(self, x):
        if 'size' not in x:
            if self.sizes is None:      # on Windows the folder listing already has the sizes
                self.sizes = {}
                for d in {os.path.dirname(y['path']) for y in self.files}:
                    with os.scandir(d) as it:
                        self.sizes.update((e.path, e.stat().st_size) for e in it if e.is_file())
            x['size'] = self.sizes.get(x['path']) or os.path.getsize(x['path'])
        return x['size']

    def label(self, x):
        """(plate, name without extension) for downloads. The plate comes from the folder names."""
        m, found = NAME.match(os.path.basename(x['path'])), PLATE.findall(os.path.dirname(x['path']))
        plate = found[-1].upper() if found else os.path.basename(self.folder.rstrip('\\/')) or 'Gravações'
        kind = m[2] if m else plate.replace('_', '-')
        times = [stamp(x[k], '%Y%m%d%H%M%S') for k in ('start', 'end')]
        return plate, '_'.join([f"Canal{x['ch']}", *([kind] if kind else []), *times])

    def former_paths(self, x, name):
        """Where older versions saved x, relative to the destination."""
        return [os.path.join(self.label(x)[0], stamp(x['start'], '%Y-%m-%d'), name)]

    def slots(self):
        """Group the cameras that recorded at the same time."""
        out = []
        for x in self.files:
            for s in reversed(out[-12:]):
                over = min(s['end'], x['end']) - max(s['start'], x['start'])
                longest = max(s['end'] - s['start'], x['end'] - x['start'])
                if x['ch'] not in s['cams'] and over > 0.5 * longest:
                    s['cams'][x['ch']] = x
                    s['start'], s['end'] = min(s['start'], x['start']), max(s['end'], x['end'])
                    break
            else:
                out.append({'start': x['start'], 'end': x['end'], 'cams': {x['ch']: x}})
        out.sort(key=lambda s: s['start'])
        return out

    def to_json(self):
        return {'folder': self.folder, 'total': len(self.files), 'others': self.others,
                'channels': sorted({x['ch'] for x in self.files}),
                'slots': [{'start': s['start'], 'end': s['end'],
                           'cams': {c: {'id': x['id'], 'start': x['start'], 'end': x['end']}
                                    for c, x in sorted(s['cams'].items())}} for s in self.slots()]}


# ---------------------------------------------------------------- Export

def find_ffmpeg():
    p = shutil.which('ffmpeg') or r'C:\ffmpeg\bin\ffmpeg.exe'
    return p if os.path.isfile(p) else None


def export_segments(files, a, b, opener):
    """(frames, end, segment) for the range [a, b], across files."""
    done = a
    for x in sorted(files, key=lambda x: x['start']):
        if x['end'] <= done or x['start'] >= b:
            continue
        f, size = opener(x)
        with f:
            want = done if done > x['start'] + 1 else None
            off = locate(f, size, want) if want is not None else 0
            base = None
            while off >= 0:
                s = read_segment(f, size, off, want, base)
                off, base, want = s.next, (None if s.gap else s.end), None
                frames = [fr for fr in s.frames if fr[0] < b]
                if not frames:
                    break
                end = max(min(s.end, b), frames[-1][0] + 0.001)
                yield frames, end, s
                done = max(done, end)
                if s.end >= b:
                    break
        if done >= b:
            return


class Export:
    def __init__(self, files, a, b, dest, opener=None):
        self.opener = opener or Library.open
        self.files, self.a, self.b, self.dest = files, a, b, dest
        self.state, self.progress, self.error, self.cancel = 'running', 0.0, '', False
        self.outputs, self.warnings = [], []
        self.thread = threading.Thread(target=self.run, daemon=True)

    def run(self):
        try:
            for i, ch in enumerate(sorted(self.files)):
                if not self.cancel:
                    self.one(ch, self.files[ch], i, len(self.files))
            if self.cancel:
                self.state = 'cancelled'
                return
            if not self.outputs:
                raise DavError('Não há gravação neste intervalo')
            self.progress, self.state = 1.0, 'done'
        except Exception as e:
            self.error, self.state = str(e) or type(e).__name__, 'error'

    def target(self, ch):
        name, n = f'Canal{ch}_{stamp(self.a)}_a_{stamp(self.b)}', 1
        while True:
            p = os.path.join(self.dest, name + (f' ({n})' if n > 1 else '') + '.mp4')
            if not os.path.exists(p):
                return p
            n += 1

    def status(self):
        return {'state': self.state, 'progress': self.progress, 'error': self.error,
                'outputs': self.outputs, 'warnings': self.warnings}

    def mp4(self, segments, target, done, tick):
        """Write the segments as MP4. done(partial) receives each finished file."""
        proc = part = params = None
        seq, clock = 0, 0.0

        def finish():
            proc.stdin.close()
            if proc.wait() != 0:
                raise DavError('O ffmpeg não conseguiu gravar o arquivo')
            done(part)
        try:
            for frames, end, s in segments:
                if self.cancel:
                    return
                if proc and params != (s.sps, s.pps):   # the resolution changed: go on in another file
                    finish()
                    proc = None
                if proc is None:
                    ff = find_ffmpeg()
                    if not ff:
                        raise DavError('ffmpeg não encontrado')
                    part = target() + f'.{secrets.token_hex(4)}.partial'
                    proc = subprocess.Popen(
                        [ff, '-v', 'error', '-n', '-f', 'mp4', '-i', 'pipe:0', '-c', 'copy',
                         '-movflags', '+faststart', '-f', 'mp4', part],
                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, creationflags=NOWIN)
                    proc.stdin.write(init_segment(s))
                    params, seq, clock = (s.sps, s.pps), 0, 0.0
                seq += 1
                start = frames[0][0]
                proc.stdin.write(fragment(frames, end, start - clock, seq))
                clock += end - start        # holes in the recording are left out
                tick(start, end)
            if proc:
                finish()
                part = None
        finally:
            if proc and proc.poll() is None:
                proc.kill()
                proc.wait()
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if part and os.path.exists(part):
                os.remove(part)

    def one(self, ch, files, i, total):
        count, written = 0, 0.0

        def done(part):
            nonlocal count
            final = self.target(ch)
            os.rename(part, final)          # on Windows this fails if the target exists
            self.outputs.append(final)
            count += 1

        def tick(start, end):
            nonlocal written
            written += end - max(start, self.a)
            self.progress = (i + min(1, max(0, (end - self.a) / (self.b - self.a)))) / total
        try:
            self.mp4(export_segments(files, self.a, self.b, self.opener), lambda: self.target(ch)[:-4], done, tick)
        except OSError as e:
            raise DavError(f'Falha ao exportar para {self.dest}: {e}')
        if self.cancel:
            return
        if not count:
            self.warnings.append(f'Câmera {ch}: sem gravação no intervalo')
            return
        if count > 1:
            self.warnings.append(f'Câmera {ch}: a resolução muda no intervalo, por isso foram salvos {count} arquivos em sequência')
        missing = self.b - self.a - written
        if missing > 2:
            self.warnings.append(f'Câmera {ch}: {round(missing)} s sem gravação foram omitidos')


def free_text(n):
    return (f'{n / (1 << 30):.1f} GB' if n >= 1 << 30 else f'{n / (1 << 20):.0f} MB').replace('.', ',')


def starts_with(f, frame, limit=8 << 20):
    """Is this frame near the beginning of the file? Reads 1 MB at a time."""
    data = b''
    while len(data) < limit:
        chunk = f.read(1 << 20)
        if not chunk:
            return False
        at = max(0, len(data) - len(frame))
        data += chunk
        if data.find(frame, at) >= 0:
            return True
    return False


class Download(Export):
    """Copy whole recordings straight into dest, as .dav (identical copy) or .mp4."""
    RESERVE = 256 << 20     # space always left free on the disk
    CHUNK = 4 << 20

    def __init__(self, lib, items, fmt, dest):
        super().__init__({}, 0, 0, dest, lib.open)
        self.lib, self.fmt, used = lib, fmt, set()
        self.jobs = []      # (recording, final path, size)
        for x in sorted(items, key=lambda x: (x['start'], x['ch'])):
            name = lib.label(x)[1]
            if fmt == 'dav' and lib.exact:
                name = os.path.basename(x['path'])[:-4]
            path = self.place(x, os.path.join(dest, name), used)
            if not os.path.exists(path):
                old = (self.place(x, os.path.join(dest, p), used) for p in lib.former_paths(x, name))
                path = next((p for p in old if os.path.exists(p)), path)
            used.add(path.lower())
            self.jobs.append((x, path, lib.size(x)))
        self.todo = [j for j in self.jobs if not os.path.exists(j[1])]
        self.skipped = len(self.jobs) - len(self.todo)
        self.total = sum(j[2] for j in self.todo)
        self.count, self.bytes, self.saved, self.failed, self.now, self.folders, self.holes = 0, 0, 0, [], '', [], 0

    def place(self, x, base, used):
        """First path that is free or already holds x: base, base (2), base (3)..."""
        n = 1
        while True:
            path = base + (f' ({n})' if n > 1 else '') + '.' + self.fmt
            if path.lower() not in used and not self.differs(x, path):
                return path
            n += 1

    def differs(self, x, path):
        """Is there already another recording with this name?"""
        if not os.path.exists(path):
            return False
        if self.lib.exact and self.fmt == 'dav' and os.path.getsize(path) != self.lib.size(x):
            return True
        # different vehicles produce the same names: compare the beginning of the video
        key, seen = (path, os.stat(path).st_mtime_ns), x.setdefault('seen', {})
        if key not in seen:
            f, size = self.opener(x)
            with f, open(path, 'rb') as old:
                if self.fmt == 'dav':
                    seen[key] = f.read(1 << 16) != old.read(1 << 16)
                else:
                    seen[key] = not starts_with(old, read_segment(f, size, 0, seconds=1).frames[0][1])
        return seen[key]

    def estimate(self):
        return {'count': len(self.jobs), 'have': self.skipped, 'bytes': self.total,
                'free': max(0, shutil.disk_usage(self.dest).free - self.RESERVE)}

    def check(self):
        if self.fmt == 'dav' and os.path.isdir(self.lib.folder):
            inside = os.path.join(os.path.realpath(self.lib.folder), '').lower()
            if any(os.path.realpath(p).lower().startswith(inside) for _, p, _ in self.jobs):
                raise DavError('O destino fica dentro da pasta aberta no leitor, e as cópias apareceriam repetidas na lista. Escolha outra pasta em “Alterar”.')
        free = self.estimate()['free']
        if self.total > free:
            raise DavError(f'Não cabe no disco: são {free_text(self.total)} e há {free_text(free)} livres. Escolha menos dias ou outra pasta.')
        if self.fmt == 'mp4' and not find_ffmpeg():
            raise DavError('ffmpeg não encontrado')

    def status(self):
        return {**super().status(), 'count': self.count, 'todo': len(self.todo), 'skipped': self.skipped,
                'saved': self.saved, 'bytes': min(self.bytes, self.total), 'total': self.total, 'now': self.now,
                'failed': self.failed, 'folders': self.folders, 'holes': self.holes}

    def run(self):
        try:
            lost = 0        # read or write failures in a row
            for x, path, size in self.todo:
                if self.cancel:
                    break
                self.now, before = os.path.basename(path), self.bytes
                try:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    (self.copy if self.fmt == 'dav' else self.convert)(x, path, size)
                    if self.cancel:
                        break
                    self.saved, lost = self.saved + 1, 0
                    top = os.path.dirname(path)
                    if top not in self.folders:
                        self.folders.append(top)
                except (DavError, OSError) as e:
                    self.failed.append(f'{self.now}: {e}')
                    if self.full():
                        raise DavError('O disco de destino ficou cheio. O que já foi baixado está salvo.')
                    lost = lost + 1 if isinstance(e, OSError) or isinstance(e.__context__, OSError) else 0
                    if lost == 3:
                        raise DavError('Três gravações seguidas falharam, por isso o download parou. Verifique se o cartão e o disco de destino continuam conectados.')
                self.count, self.bytes = self.count + 1, before + size
                self.progress = self.bytes / (self.total or 1)
            self.state = 'cancelled' if self.cancel else 'done'
        except Exception as e:
            self.error, self.state = str(e) or type(e).__name__, 'error'

    def full(self):
        try:
            return shutil.disk_usage(self.dest).free < 64 << 20
        except OSError:
            return False

    def advance(self, n):
        self.bytes = n
        self.progress = min(1, n / (self.total or 1))

    def copy(self, x, path, _):
        part, before, n = f'{path}.{secrets.token_hex(4)}.partial', self.bytes, 0
        f, size = self.opener(x)
        try:
            with f, open(part, 'xb') as out:
                while not self.cancel:
                    data = f.read(min(self.CHUNK, size - n))
                    if not data:
                        break
                    out.write(data)
                    n += len(data)
                    self.advance(before + n)
            if self.cancel:
                return
            if n != size:
                raise OSError('a leitura terminou antes do fim do arquivo')
            os.rename(part, path)
        finally:
            if os.path.exists(part):
                os.remove(part)

    def convert(self, x, path, size):
        before, parts, first, last, written = self.bytes, [], None, None, 0.0

        def tick(start, end):
            nonlocal first, last, written
            first, last, written = start if first is None else first, end, written + end - start
            self.advance(before + size * min(1, max(0, (end - x['start']) / (x['end'] - x['start']))))
        try:
            self.mp4(export_segments([x], float('-inf'), float('inf'), self.opener), lambda: path[:-4], parts.append, tick)
            if self.cancel:
                return
            if not parts:
                raise DavError('sem vídeo legível')
            for i in range(len(parts) - 1, -1, -1):     # main name last: it only exists if everything finished
                name = path if not i else f'{path[:-4]}_parte{i + 1}.mp4'
                if i and os.path.exists(name):
                    name = f'{path[:-4]}_parte{i + 1}_{secrets.token_hex(2)}.mp4'
                os.rename(parts[i], name)
            self.holes += last - first - written > 2
        finally:
            for p in parts:
                if os.path.exists(p):
                    os.remove(p)


# ---------------------------------------------------------------- HTTP

PICKER = '''
import json,sys,tkinter as tk
from tkinter import filedialog
r=tk.Tk();r.withdraw();r.attributes("-topmost",True)
p=filedialog.askdirectory(parent=r,title=sys.argv[1],initialdir=sys.argv[2],mustexist=True)
sys.stdout.write(json.dumps(p or ""))
'''


def pick_folder(title, start):
    r = subprocess.run([sys.executable, '-I', '-c', PICKER, title, start], stdout=subprocess.PIPE,
                       stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
    p = json.loads(r.stdout or b'""')
    return os.path.normpath(p) if p else ''


class App:
    def __init__(self, folder=None, config=CONFIG):
        self.token = secrets.token_urlsafe(24)
        self.config_path, cfg = config, {}
        try:
            with open(config, encoding='utf-8') as f:
                cfg = json.load(f)
        except (OSError, ValueError):
            pass
        self.folder = folder or cfg.get('folder') or ''
        self.dest = cfg.get('dest') or os.path.join(os.path.expanduser('~'), 'Videos')
        self.lib, self.lock, self.pick_lock = None, threading.Lock(), threading.Lock()
        self.exports, self.alive, self.last_alive = {}, 0, time.time() + 50

    def library(self, reload=False):
        with self.lock:
            if reload or self.lib is None:
                self.lib = Library(self.folder)
            return self.lib

    def save(self):
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump({'folder': self.folder, 'dest': self.dest}, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def busy(self):
        return any(e.thread.is_alive() for e in list(self.exports.values()))


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    app = None

    def log_message(self, *a):
        pass

    def reply(self, code, data, ctype='application/json; charset=utf-8', headers=()):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def route(self, method):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        n = int(self.headers.get('Content-Length') or 0)
        raw = self.rfile.read(n) if 0 < n < 1 << 20 else b''
        if not secrets.compare_digest(q.get('k', '').encode(), self.app.token.encode()):
            return self.reply(403, {'error': 'Acesso negado'})
        fn = getattr(self, method + u.path.replace('/api', '').replace('/', '_'), None)
        if not fn:
            return self.reply(404, {'error': 'Não encontrado'})
        try:
            fn(q, json.loads(raw) if raw else {})
        except ConnectionError:
            self.close_connection = True
        except (DavError, OSError) as e:
            self.reply(422, {'error': str(e)})
        except (KeyError, ValueError, IndexError, TypeError) as e:
            self.reply(400, {'error': f'Pedido inválido: {e}'})

    def do_GET(self):
        self.route('get')

    def do_POST(self):
        self.route('post')

    def get_(self, q, _):
        with open(PAGE, 'rb') as f:
            self.reply(200, f.read(), 'text/html; charset=utf-8')

    def get_alive(self, q, _):
        """Connection that stays open for as long as the window exists."""
        app = self.app
        self.close_connection = True
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Connection', 'close')
        self.end_headers()
        with app.lock:
            app.alive += 1
        try:
            while True:
                self.wfile.write(b': ok\n\n')
                self.wfile.flush()
                time.sleep(2)
        finally:
            with app.lock:
                app.alive -= 1
                app.last_alive = time.time()

    def get_library(self, q, _):
        d = self.app.library(reload='reload' in q).to_json()
        d['dest'] = self.app.dest
        self.reply(200, d)

    def get_segment(self, q, _):
        i = int(q['id'])
        if i < 0:
            raise ValueError('id')
        x = self.app.library().files[i]
        epoch, scale = float(q['epoch']), int(q.get('scale', 1))
        if not 1 <= scale <= 16:
            raise ValueError('scale')
        fast = {'seconds': 6 * SEGMENT, 'keys': True} if scale > 1 else {}
        f, size = self.app.library().open(x)
        with f:
            if 'off' in q:
                s = read_segment(f, size, int(q['off']), None, float(q['base']) if 'base' in q else None, **fast)
            else:
                t = float(q['t'])
                s = read_segment(f, size, locate(f, size, t), t, **fast)
        self.reply(200, init_segment(s) + fragment(s.frames, s.end, epoch, scale=scale), 'video/mp4', [
            ('X-Start', f'{s.start:.3f}'), ('X-End', f'{s.end:.3f}'), ('X-Next', str(s.next)),
            ('X-Gap', '1' if s.gap else '0'), ('X-Codec', 'avc1.' + s.sps[1:4].hex().upper())])

    def post_folder(self, q, d):
        app, kind, p = self.app, d.get('kind'), ''
        if kind not in ('folder', 'dest'):
            raise ValueError('kind')
        if not app.pick_lock.acquire(blocking=False):
            return self.reply(200, {'path': ''})
        try:
            if kind == 'dest':
                p = pick_folder('Onde salvar os vídeos', app.dest)
                app.dest = p or app.dest
            else:
                p = pick_folder('Pasta com as gravações .dav', os.path.dirname(app.folder))
                if p:
                    lib = Library(p)
                    with app.lock:
                        app.folder, app.lib = p, lib
        finally:
            app.pick_lock.release()
        if p:
            app.save()
        self.reply(200, {'path': p})

    def post_card(self, q, d):
        from owlback import dhfs    # dhfs imports this module
        app, cards = self.app, dhfs.find_cards()
        if not cards:
            raise DavError('Nenhum cartão do gravador encontrado. Conecte o cartão e, se o Windows pedir para formatar, clique em Cancelar.')
        now = getattr(app.lib, 'drive', None)   # with more than one card, switch between them
        lib = dhfs.CardLibrary(cards[(cards.index(now) + 1) % len(cards) if now in cards else 0])
        with app.lock:
            app.lib = lib
        self.reply(200, {'path': lib.folder})

    def post_export(self, q, d):
        app, a, b = self.app, float(d['start']), float(d['end'])
        if not 0 < b - a <= 24 * 3600:
            raise DavError('O fim precisa ser depois do início, com no máximo 24 horas')
        if app.busy():
            raise DavError('Já existe uma exportação ou um download em andamento')
        if not os.path.isdir(app.dest):
            raise DavError('A pasta de destino não existe')
        lib = app.library()
        files = {int(c): [x for x in lib.files if x['ch'] == int(c)] for c in d['cams']}
        if not files:
            raise DavError('Escolha pelo menos uma câmera')
        e, key = Export(files, a, b, app.dest, lib.open), secrets.token_hex(6)
        app.exports[key] = e
        e.thread.start()
        self.reply(200, {'key': key})

    def get_export(self, q, _):
        e = self.app.exports[q['key']]
        self.reply(200, e.status())

    def download(self, d):
        app, fmt = self.app, d['format']
        if fmt not in ('dav', 'mp4'):
            raise ValueError('format')
        if not os.path.isdir(app.dest):
            raise DavError('A pasta de destino não existe')
        lib, ids = app.library(), {int(i) for i in d['ids']}
        if ids and min(ids) < 0:
            raise ValueError('ids')
        return Download(lib, [lib.files[i] for i in ids], fmt, app.dest)

    def post_estimate(self, q, d):
        self.reply(200, self.download(d).estimate())

    def post_download(self, q, d):
        app = self.app
        if app.busy():
            raise DavError('Já existe uma exportação ou um download em andamento')
        e, key = self.download(d), secrets.token_hex(6)
        if not e.jobs:
            raise DavError('Escolha pelo menos um dia e uma câmera com gravação')
        e.check()
        app.exports[key] = e
        e.thread.start()
        self.reply(200, {'key': key})

    def post_cancel(self, q, d):
        self.app.exports[d['key']].cancel = True
        self.reply(200, {})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass                # window closed in the middle of a download


def make_server(app):
    return Server(('127.0.0.1', 0), type('BoundHandler', (Handler,), {'app': app}))


def watch(app, srv):
    """Stop once the window is closed and no export is running."""
    while app.alive or time.time() - app.last_alive < 10 or app.busy():
        time.sleep(2)
    srv.shutdown()


def serve(folder=None, on_ready=print):
    app = App(folder)
    srv = make_server(app)
    threading.Thread(target=watch, args=(app, srv), daemon=True).start()
    on_ready(f'http://127.0.0.1:{srv.server_port}/?k={app.token}' + ('&load=1' if folder else ''))
    srv.serve_forever()
