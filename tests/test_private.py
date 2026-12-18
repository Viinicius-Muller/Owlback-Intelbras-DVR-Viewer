"""Tests: python tests/test_server.py

They read real recordings, which are private and not part of the repository.
Set OWLBACK_TEST_FOLDER to the reference folder; without it they are skipped.
The card tests run when a recorder card is connected. Everything is read-only.
"""
import filecmp
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from owlback import dhfs  # noqa: E402
from owlback import server as S  # noqa: E402

FFPROBE = os.path.join(os.path.dirname(S.find_ffmpeg()), 'ffprobe.exe')
FOLDER = os.environ.get('OWLBACK_TEST_FOLDER', '')
LIB = S.Library(FOLDER) if FOLDER else None
needs_recordings = unittest.skipUnless(FOLDER, 'OWLBACK_TEST_FOLDER is not set')


def get(ch, start):
    return next(x for x in LIB.files if x['ch'] == ch and x['start'] == S.parse_stamp(start))


def probe(path):
    r = subprocess.run([FFPROBE, '-v', 'error', '-count_frames', '-show_entries',
                        'stream=nb_read_frames,width,height:format=duration', '-of', 'json', path],
                       capture_output=True, text=True)
    return json.loads(r.stdout), r.stderr


@needs_recordings
class Names(unittest.TestCase):
    def test_library(self):
        self.assertEqual(len(LIB.files), 2588)
        self.assertEqual(LIB.others, [])
        for c in (1, 2, 3, 4):
            self.assertEqual(sum(x['ch'] == c for x in LIB.files), 647)
        slots = LIB.slots()
        self.assertEqual(sum(len(s['cams']) for s in slots), 2588)
        self.assertEqual([s['start'] for s in slots], sorted(s['start'] for s in slots))
        days = {S.stamp(s['start'], '%Y%m%d') for s in slots}
        self.assertEqual(len(days), 32)
        self.assertFalse(days & {'20260314', '20260315'})
        odd = [S.stamp(s['start']) for s in slots if len(s['cams']) != 4]
        print('\nslots:', len(slots), 'without all 4 cameras:', odd)


@needs_recordings
class Segments(unittest.TestCase):
    def check(self, x, t):
        size = os.path.getsize(x['path'])
        t0 = time.time()
        with open(x['path'], 'rb') as f:
            s = S.read_segment(f, size, S.locate(f, size, t), t)
        took = time.time() - t0
        # the actual video may start later than the time in the file name
        _, first, last = S.inspect(x['path'])
        self.assertLessEqual(s.start, max(t, first + 1))
        self.assertGreater(s.start, min(t, last) - 6)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'a.mp4')
            with open(p, 'wb') as f:
                f.write(S.init_segment(s) + S.fragment(s.frames, s.end, s.start))
            info, err = probe(p)
        self.assertEqual(err, '')
        self.assertEqual(int(info['streams'][0]['nb_read_frames']), len(s.frames))
        self.assertEqual(info['streams'][0]['width'], 1280)
        return took

    def test_positions(self):
        worst = 0
        for x in LIB.files[::260]:
            n = x['end'] - x['start']
            for frac in (0, .5, .97):
                worst = max(worst, self.check(x, x['start'] + n * frac))
        print('\nslowest seek: %.2f s' % worst)

    def test_tiny(self):
        x = get(3, '20260322184304')
        self.check(x, x['start'] + 3)

    def test_chain_is_continuous(self):
        # at 15:37:47 the internal counter jumps ~30 s in this file
        x = get(2, '20260311150000')
        size = os.path.getsize(x['path'])
        with open(x['path'], 'rb') as f:
            off, base, end, n = 0, None, None, 0
            while off >= 0:
                s = S.read_segment(f, size, off, None, base)
                if end is not None:
                    self.assertAlmostEqual(s.start, end, delta=0.001)
                for a, b in zip(s.frames, s.frames[1:]):
                    self.assertGreaterEqual(b[0], a[0])
                    self.assertLess(b[0] - a[0], 1.2)
                n += len(s.frames)
                off, end, base = s.next, s.end, s.end
        self.assertEqual(n, 36000)
        self.assertAlmostEqual(end, x['end'], delta=2)


@needs_recordings
class ExportTest(unittest.TestCase):
    def run_export(self, d, a, b, chans):
        e = S.Export({c: [x for x in LIB.files if x['ch'] == c] for c in chans}, a, b, d)
        e.run()
        return e

    def test_across_hour(self):
        b = S.parse_stamp('20260310090000')
        with tempfile.TemporaryDirectory() as d:
            e = self.run_export(d, b - 30, b + 30, [1, 2])
            self.assertEqual((e.state, e.error, len(e.outputs)), ('done', '', 2))
            for p in e.outputs:
                info, err = probe(p)
                self.assertEqual(err, '')
                self.assertAlmostEqual(float(info['format']['duration']), 61, delta=3)
            again = self.run_export(d, b - 30, b + 30, [1])
            self.assertIn('(2)', again.outputs[0])
            self.assertEqual(len(os.listdir(d)), 3)

    def test_no_recording(self):
        a = S.parse_stamp('20260314120000')
        with tempfile.TemporaryDirectory() as d:
            e = self.run_export(d, a, a + 60, [1])
            self.assertEqual(e.state, 'error')
            self.assertEqual(os.listdir(d), [])


@needs_recordings
class Http(unittest.TestCase):
    def test_token_and_segment(self):
        app = S.App(FOLDER, config=os.devnull)
        srv = S.make_server(app)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        root = f'http://127.0.0.1:{srv.server_port}/api'

        def code(url):
            with self.assertRaises(urllib.error.HTTPError) as c:
                urllib.request.urlopen(url)
            c.exception.close()
            return c.exception.code
        self.assertEqual(code(root + '/library'), 403)
        with urllib.request.urlopen(f'{root}/library?k={app.token}') as r:
            d = json.load(r)
        self.assertEqual(d['total'], 2588)
        cam = d['slots'][0]['cams']['1']
        url = f"{root}/segment?k={app.token}&id={cam['id']}&t={cam['start'] + 60}&epoch={cam['start']}"
        with urllib.request.urlopen(url) as r:
            self.assertEqual(r.headers['X-Codec'], 'avc1.4D0029')
        self.assertEqual(code(f'{root}/segment?k={app.token}&id=999999&t=0&epoch=0'), 400)
        srv.shutdown()
        srv.server_close()


@needs_recordings
class DownloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        small = sorted(LIB.files, key=LIB.size)
        cls.items = [x for x in small if LIB.size(x) > 2 << 20][:4]

    def run_it(self, d, fmt, items=None):
        e = S.Download(LIB, items or self.items, fmt, d)
        e.check()
        e.run()
        return e

    def files(self, d):
        return sorted(os.path.join(r, n) for r, _, names in os.walk(d) for n in names)

    def test_dav_is_identical_and_resumes(self):
        with tempfile.TemporaryDirectory() as d:
            e = self.run_it(d, 'dav')
            self.assertEqual((e.state, e.saved, e.failed), ('done', 4, []))
            for x, path, _ in e.jobs:
                self.assertEqual(path, os.path.join(d, os.path.basename(x['path'])))
                self.assertTrue(filecmp.cmp(x['path'], path, shallow=False))
            self.assertEqual(len(self.files(d)), 4)
            os.remove(e.jobs[0][1])
            stamps = {p: os.stat(p).st_mtime_ns for p in self.files(d)}
            e = self.run_it(d, 'dav')
            self.assertEqual((e.skipped, e.saved), (3, 1))
            self.assertEqual(stamps, {p: os.stat(p).st_mtime_ns for p in stamps})

    def test_dav_never_overwrites(self):
        with tempfile.TemporaryDirectory() as d:
            x = self.items[0]
            path = S.Download(LIB, [x], 'dav', d).jobs[0][1]
            with open(path, 'wb') as f:
                f.write(b'other')
            e = self.run_it(d, 'dav', [x])
            self.assertEqual(e.saved, 1)
            self.assertTrue(e.jobs[0][1].endswith(' (2).dav'))
            with open(path, 'rb') as f:
                self.assertEqual(f.read(), b'other')

    def test_finds_downloads_in_the_old_layout(self):
        with tempfile.TemporaryDirectory() as d:
            x = self.items[0]
            for fmt in ('dav', 'mp4'):
                new = self.run_it(d, fmt, [x]).jobs[0][1]
                old = os.path.join(d, LIB.label(x)[0], S.stamp(x['start'], '%Y-%m-%d'), os.path.basename(new))
                os.makedirs(os.path.dirname(old), exist_ok=True)
                os.rename(new, old)
                e = self.run_it(d, fmt, [x])
                self.assertEqual((e.skipped, e.saved, e.jobs[0][1]), (1, 0, old))

    def test_same_name_from_another_vehicle_is_not_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            x, y = self.items[:2]
            for fmt in ('dav', 'mp4'):
                path = self.run_it(d, fmt, [x]).jobs[0][1]
                os.remove(path)
                other = self.run_it(d, fmt, [y]).jobs[0][1]
                os.rename(other, path)      # another video under the name of x
                e = self.run_it(d, fmt, [x])
                self.assertEqual((e.skipped, e.saved, e.jobs[0][1]), (0, 1, path[:-4] + ' (2).' + fmt))
                self.assertEqual(self.run_it(d, fmt, [x]).skipped, 1)

    def test_mp4_has_every_frame(self):
        with tempfile.TemporaryDirectory() as d:
            e = self.run_it(d, 'mp4')
            self.assertEqual((e.state, e.saved, e.failed), ('done', 4, []))
            for x, path, _ in e.jobs:
                n = 0
                with open(x['path'], 'rb') as f:
                    size, pos = LIB.size(x), 0
                    while pos >= 0:
                        s = S.read_segment(f, size, pos)
                        n, pos = n + len(s.frames), s.next
                info, err = probe(path)
                self.assertEqual(err, '')
                self.assertEqual(int(info['streams'][0]['nb_read_frames']), n)
            self.assertEqual(self.run_it(d, 'mp4').skipped, 4)

    def test_cancel_leaves_nothing_partial(self):
        big = max(LIB.files, key=LIB.size)
        for fmt in ('dav', 'mp4'):
            with tempfile.TemporaryDirectory() as d:
                e = S.Download(LIB, [big], fmt, d)
                e.thread.start()
                while not e.bytes:
                    time.sleep(.005)
                e.cancel = True
                e.thread.join()
                self.assertEqual((e.state, self.files(d)), ('cancelled', []))

    def test_refusals(self):
        with self.assertRaisesRegex(S.DavError, 'dentro da pasta aberta'):
            S.Download(LIB, self.items, 'dav', LIB.folder).check()
        with tempfile.TemporaryDirectory() as d:
            e = S.Download(LIB, self.items, 'dav', d)
            e.total = 1 << 60
            with self.assertRaisesRegex(S.DavError, 'Não cabe'):
                e.check()

    def test_failures(self):
        with tempfile.TemporaryDirectory() as d:
            e = S.Download(LIB, self.items, 'dav', d)
            bad = e.todo[1][0]['id']

            def opener(x):
                if x['id'] == bad:
                    raise OSError('test')
                return LIB.open(x)
            e.opener = opener
            e.run()
            self.assertEqual((e.state, e.saved, len(e.failed)), ('done', 3, 1))
        with tempfile.TemporaryDirectory() as d:
            e = S.Download(LIB, self.items, 'dav', d)
            e.opener = lambda x: open(os.path.join(d, 'missing'))
            e.run()
            self.assertEqual((e.state, len(e.failed), self.files(d)), ('error', 3, []))


CARDS = dhfs.find_cards()


@unittest.skipUnless(CARDS, 'no recorder card connected')
class Card(unittest.TestCase):
    def test_every_40th_item(self):
        lib = dhfs.CardLibrary(CARDS[0])
        self.assertTrue(lib.files)
        for x in lib.files[::40]:
            f, size = lib.open(x)
            with f:
                for a, b, _ in x['parts'][:2]:
                    t = (a + b) / 2
                    s = S.read_segment(f, size, S.locate(f, size, t), t)
                    self.assertLessEqual(s.start, t + 2)
                    self.assertGreater(s.end, t - 3)

    def test_download(self):
        lib = dhfs.CardLibrary(CARDS[0])
        for sec in (False, True):
            x = min((x for x in lib.files if (x['ch'] > 500) == sec and lib.size(x) > 5 << 20), key=lib.size)
            with tempfile.TemporaryDirectory() as d:
                e = S.Download(lib, [x], 'dav', d)
                e.run()
                self.assertEqual((e.state, e.failed), ('done', []))
                back = S.Library(d).files
                self.assertEqual([(b['ch'], b['start'], b['end']) for b in back], [(x['ch'], x['start'], x['end'])])
                for fmt in ('dav', 'mp4'):      # the same card is skipped; another card with the same name is not
                    S.Download(lib, [x], fmt, d).run()
                    again = S.Download(lib, [x], fmt, d)
                    self.assertEqual(again.skipped, 1)
                    path = again.jobs[0][1]
                    with open(path, 'r+b') as f:
                        data = f.read()
                        f.seek(0)
                        f.write(bytes(len(data)))
                    other = S.Download(lib, [x], fmt, d)
                    self.assertEqual((other.skipped, other.jobs[0][1]), (0, path[:-4] + ' (2).' + fmt))
                    with open(path, 'r+b') as f:
                        f.write(data)
                self.assertLess(abs(S.inspect(e.jobs[0][1])[1] - x['start']), 60)

    def test_names_and_older_downloads(self):
        lib = dhfs.CardLibrary(CARDS[0])
        x = min((x for x in lib.files if lib.size(x) > 5 << 20), key=lib.size)
        times = [S.stamp(x[k], '%Y%m%d%H%M%S') for k in ('start', 'end')]
        new, old = (f"Canal{x['ch']}_{m}{times[0]}_{times[1]}" for m in ('', 'CARTAO_'))
        for fmt in ('dav', 'mp4'):
            for former in (f'{old}.{fmt}', os.path.join('CARTAO', S.stamp(x['start'], '%Y-%m-%d'), f'{old}.{fmt}')):
                with tempfile.TemporaryDirectory() as d:
                    e = S.Download(lib, [x], fmt, d)
                    e.run()
                    self.assertEqual(os.listdir(d), [f'{new}.{fmt}'])
                    path = os.path.join(d, former)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    os.rename(e.jobs[0][1], path)
                    again = S.Download(lib, [x], fmt, d)
                    self.assertEqual((again.skipped, again.jobs[0][1]), (1, path))

    def test_secondary_cameras(self):
        lib = dhfs.CardLibrary(CARDS[0])
        ch = {x['ch'] for x in lib.files}
        self.assertTrue({c for c in ch if c > dhfs.SECONDARY} <= {c + dhfs.SECONDARY for c in range(1, 17)})
        for x in lib.files:
            self.assertEqual({p[2].main for p in x['parts']}, {x['ch'] < dhfs.SECONDARY})


@needs_recordings
class Fast(unittest.TestCase):
    def test_key_frames_only(self):
        x = LIB.files[0]
        f, size = S.Library.open(x)
        with f:
            s = S.read_segment(f, size, 0)
            k = S.read_segment(f, size, 0, keys=True)
        self.assertEqual([fr[:2] for fr in s.frames if fr[2]], [fr[:2] for fr in k.frames])
        self.assertEqual((s.start, s.end, s.next), (k.start, k.end, k.next))


if __name__ == '__main__':
    unittest.main()
