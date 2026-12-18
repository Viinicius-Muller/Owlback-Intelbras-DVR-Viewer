"""SD card from an Intelbras vehicle DVR (Dahua's DHFS 4.1 file system), read-only.

Windows does not recognise this format and offers to format the card. Here the
volume is opened with O_RDONLY: nothing is ever written to it.
"""
import ctypes
import io
import os
import struct

from owlback import server as S

SECTOR = 512
MAGIC = b'DHFS4.1'
ENTRY = struct.Struct('<BBHIIIHHIIBBBB')   # 32 bytes per block
BASE = 0x4FF000                            # usual start of block 0 in the partition
PAGE = 4096                                # index page at the start of each block
SECONDARY = 500                            # camera 1 -> secondary stream 501
EDGE = 5                                   # seconds of tolerance at the joins


def error(e):
    return S.DavError(f'Não foi possível ler o cartão. Verifique se ele continua conectado. ({e.strerror or e})')


def find_cards():
    """Drive letters that hold a recorder card."""
    k, out = ctypes.windll.kernel32, []
    mask = k.GetLogicalDrives()
    for i in range(26):
        d = chr(65 + i) + ':'
        if mask >> i & 1 and k.GetDriveTypeW(d + '\\') in (2, 3):
            try:
                with Extents('\\\\.\\' + d, [(0, SECTOR)]) as f:
                    if f.read(len(MAGIC)) == MAGIC:
                        out.append(d)
            except OSError:
                pass            # empty reader or disk without permission
    return out


class Extents(io.RawIOBase):
    """Pieces (position, length) of the card seen as one continuous file."""

    def __init__(self, dev, parts):
        self.fd = -1
        self.parts, self.pos, self.size = [], 0, 0
        for off, n in parts:
            self.parts.append((self.size, off, n))
            self.size += n
        self.hint = 0
        self.fd = os.open(dev, os.O_RDONLY | os.O_BINARY)

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
        super().close()

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, n, whence=0):
        self.pos = max(0, n + (0, self.pos, self.size)[whence])
        return self.pos

    def tell(self):
        return self.pos

    def readinto(self, buf):
        if self.pos >= self.size:
            return 0
        if self.pos < self.parts[self.hint][0]:
            self.hint = 0
        while self.pos >= self.parts[self.hint][0] + self.parts[self.hint][2]:
            self.hint += 1
        start, off, n = self.parts[self.hint]
        at = off + self.pos - start
        want = min(len(buf), start + n - self.pos, 1 << 20)
        skip = at % SECTOR          # Windows only reads whole sectors
        os.lseek(self.fd, at - skip, os.SEEK_SET)
        data = os.read(self.fd, -(-(skip + want) // SECTOR) * SECTOR)[skip:skip + want]
        buf[:len(data)] = data
        self.pos += len(data)
        return len(data)


def read_at(dev, off, n):
    with io.BufferedReader(Extents(dev, [(off, n)])) as f:
        return f.read()


class Rec:
    """One recording from the index: channel, start, end and blocks."""
    __slots__ = ('ch', 'a', 'b', 'main', 'extents', 'size')


def read_index(dev):
    if read_at(dev, 0, SECTOR)[:len(MAGIC)] != MAGIC:
        raise S.DavError('Este cartão não é do formato do gravador (DHFS 4.1)')
    table, recs = read_at(dev, 0x3C00, 0x140), []
    for p in range(4):
        start, size = struct.unpack_from('<I4xI', table, 0x40 * (p + 1) + 0x24)
        if size:
            recs += read_partition(dev, start * SECTOR)
    return recs


def read_partition(dev, part):
    sb = read_at(dev, part + 0x4400, SECTOR)
    sector, per_block = struct.unpack_from('<II', sb, 0x2C)
    first, total = struct.unpack_from('<I4xI', sb, 0x44)
    if sector != SECTOR or not 0 < per_block <= 0x10000 or not 0 < total <= 1 << 22:
        raise S.DavError('A organização deste cartão não é conhecida')
    block = per_block * SECTOR
    raw = read_at(dev, part + first * SECTOR, total * ENTRY.size)
    rows = list(ENTRY.iter_unpack(raw))
    recs = []
    for i, r in enumerate(rows):
        a, b = S.unpack_date(r[3]), S.unpack_date(r[4])
        if r[0] != 1 or r[11] or a is None or b is None or b <= a:
            continue            # free, continuation, photo or recorder data
        chain, seen = [i], {i}
        while True:
            n = rows[chain[-1]][5]
            if not n or n in seen or n >= total or rows[n][0] != 2 or rows[n][9] != i:
                break
            chain.append(n)
            seen.add(n)
        x = Rec()
        x.ch, x.a, x.b, x.main = (r[1] & 15) + 1, a, b, not r[13] & 8
        # the main block only holds the start of the video, in its last page
        x.extents = [(i * block + block - PAGE, PAGE)] + [(n * block + PAGE, block - PAGE) for n in chain[1:]]
        used = rows[chain[-1]][6] * SECTOR
        if len(chain) > 1 and PAGE < used < block:      # the rest of the last block is old data
            x.extents[-1] = (chain[-1] * block + PAGE, used - PAGE)
        recs.append(x)
    base = part + data_base(dev, part, recs)
    for x in recs:
        x.extents = [(base + o, n) for o, n in x.extents]
        x.size = sum(n for _, n in x.extents)
    return recs


def data_base(dev, part, recs):
    """Position of block 0, checked against the times of the recordings themselves."""
    sample = recs[::max(1, len(recs) // 24)]

    def hits(base):
        n = 0
        for x in sample:
            h = S.frame_header(read_at(dev, part + base + x.extents[0][0], 24))
            n += bool(h and abs(h[2] - x.a) < 60)
        return n
    if not sample or hits(BASE) * 2 > len(sample):
        return BASE
    for x in sample[:3]:
        at = x.extents[0][0]
        buf = read_at(dev, part + at, 32 << 20)
        for o in range(0, len(buf), SECTOR):
            h = S.frame_header(buf[o:o + 24])
            if h and abs(h[2] - x.a) < 3 and hits(o) * 2 > len(sample):
                return o
    raise S.DavError('Não foi possível localizar os vídeos neste cartão')


# ---------------------------------------------------------------- library

def free(pieces, a, b):
    """Parts of [a, b] not covered by any piece (start, end, recording)."""
    out = []
    for p in sorted(pieces, key=lambda p: p[0]):
        if p[1] <= a or p[0] >= b:
            continue
        if p[0] - a > EDGE:
            out.append((a, p[0]))
        a = max(a, p[1])
    if b - a > EDGE:
        out.append((a, b))
    return out


def cut(f, size, t):
    """First key frame with time >= t."""
    k = S.find_key(f, S.locate(f, size, t), size)
    while k and k[1] < t:
        k = S.find_key(f, k[0] + 5, size)
    return k[0] if k else size


def clean_end(f, x):
    """End of the video of x: cuts leftovers of old recordings in the last block."""
    base = max(0, x.size - (5 << 19))
    f.seek(base)
    tail = f.read(x.size - base)
    i = tail.find(b'DHAV\xfd')
    while i >= 0:
        h = S.frame_header(tail[i:i + 24])
        if h and not x.a - 60 <= h[2] <= x.b + 60 and tail[i + h[1] - 8:i + h[1] - 4] == b'dhav':
            return base + i
        i = tail.find(b'DHAV\xfd', i + 5)
    return x.size


def sub_extents(extents, lo, hi):
    out, pos = [], 0
    for off, n in extents:
        a, b = max(lo, pos), min(hi, pos + n)
        if a < b:
            out.append((off + a - pos, b - a))
        pos += n
    return out


class CardLibrary(S.Library):
    """Same interface as Library: one item per camera and clock hour.

    Each item joins the recordings of that hour. The secondary (low resolution)
    stream of each camera shows up as another camera: 501 belongs to camera 1.
    """

    exact = False

    def __init__(self, drive):
        self.folder, self.others, self.files = f'Cartão SD ({drive})', [], []
        self.drive = drive
        self.dev = '\\\\.\\' + drive
        try:
            recs = read_index(self.dev)
        except OSError as e:
            raise error(e)
        for x in recs:
            x.ch += 0 if x.main else SECONDARY
        for ch in sorted({x.ch for x in recs}):
            pieces, hours = [], {}
            for x in sorted((x for x in recs if x.ch == ch), key=lambda x: x.a):
                # joins of up to EDGE seconds go to the whole recording
                gaps = free(pieces, x.a, x.b)
                pieces += [(x.a if a - x.a <= EDGE else a, x.b if x.b - b <= EDGE else b, x) for a, b in gaps]
            for a, b, x in sorted(pieces, key=lambda p: p[0]):
                while a < b:
                    end = (a // 3600 + 1) * 3600
                    end = b if b - end <= EDGE else end
                    hours.setdefault(a // 3600, []).append((a, end, x))
                    a = end
            for h, parts in hours.items():
                self.files.append({'path': f'{self.dev}/{ch}/{h}', 'ch': ch, 'start': parts[0][0],
                                   'end': max(p[1] for p in parts), 'hour': h, 'parts': parts})
        self.files.sort(key=lambda x: (x['hour'], x['ch']))
        for i, x in enumerate(self.files):
            x['id'] = i

    def slots(self):
        hours = {}
        for x in self.files:
            s = hours.setdefault(x['hour'], {'start': x['start'], 'end': x['end'], 'cams': {}})
            s['start'], s['end'] = min(s['start'], x['start']), max(s['end'], x['end'])
            s['cams'][x['ch']] = x
        return [hours[h] for h in sorted(hours)]

    def size(self, x):
        """Estimate from the duration, without reading the videos."""
        return round(sum(r.size * min(1, (b - a) / (r.b - r.a)) for a, b, r in x['parts']))

    def label(self, x):
        times = [S.stamp(x[k], '%Y%m%d%H%M%S') for k in ('start', 'end')]
        return '', '_'.join([f"Canal{x['ch']}", *times])

    def former_paths(self, x, name):
        old = name.replace('_', '_CARTAO_', 1)
        return [old, os.path.join('CARTAO', S.stamp(x['start'], '%Y-%m-%d'), old)]

    def open(self, x):
        try:
            if 'extents' not in x:
                out = []
                for a, b, r in x['parts']:
                    with io.BufferedReader(Extents(self.dev, r.extents), 1 << 16) as f:
                        r.size = clean_end(f, r)
                        lo = cut(f, r.size, a) if a > r.a else 0
                        hi = cut(f, r.size, b) if b < r.b else r.size
                    out += sub_extents(r.extents, lo, hi)
                x['extents'] = out
            f = Extents(self.dev, x['extents'])
            return io.BufferedReader(f, 1 << 16), f.size
        except OSError as e:
            raise error(e)
