"""Tests with real recordings, which are private and not part of the repository.

Set OWLBACK_TEST_FOLDER to the reference folder, and OWLBACK_TEST_OTHERS to folders
with .264 or numbered .dav files, separated by ";". Without them the tests are
skipped. The card tests run when a recorder card is connected. Everything is read-only.
"""
import filecmp
import os
import random
import tempfile
import time
import unittest

from owlback import mp4
from owlback.export import Download, Export
from owlback.formats import dhav, dhfs
from owlback.library import FolderLibrary
from owlback.timestamps import DAY, format_stamp, parse_stamp
from support import files_in, needs_ffmpeg, probe, read_all

FOLDER = os.environ.get('OWLBACK_TEST_FOLDER', '')
LIBRARY = FolderLibrary(FOLDER) if FOLDER else None
OTHERS = [folder for folder in os.environ.get('OWLBACK_TEST_OTHERS', '').split(os.pathsep) if folder]
CARDS = [drive for drive in dhfs.find_cards() if dhfs.is_card(drive)]     # DHFS 4.1 only
needs_recordings = unittest.skipUnless(FOLDER, 'OWLBACK_TEST_FOLDER is not set')
needs_card = unittest.skipUnless(CARDS, 'no DHFS 4.1 card connected')
MEGABYTE = 1 << 20


def find(channel, start):
    return next(r for r in LIBRARY.recordings if r.channel == channel and r.start == parse_stamp(start))


@needs_recordings
class NamesTest(unittest.TestCase):
    def test_library(self):
        self.assertEqual(len(LIBRARY.recordings), 2588)
        self.assertEqual(LIBRARY.unsupported, {})
        for channel in (1, 2, 3, 4):
            self.assertEqual(sum(r.channel == channel for r in LIBRARY.recordings), 647)
        slots = LIBRARY.slots()
        self.assertEqual(sum(len(slot.cameras) for slot in slots), 2588)
        self.assertEqual([slot.start for slot in slots], sorted(slot.start for slot in slots))
        days = {format_stamp(slot.start, DAY) for slot in slots}
        self.assertEqual(len(days), 32)
        self.assertFalse(days & {'2026-03-14', '2026-03-15'})


@needs_recordings
@needs_ffmpeg
class SegmentsTest(unittest.TestCase):
    def check(self, recording, wanted):
        started = time.time()
        with recording.open() as source:
            segment = source.read_at_time(wanted)
        took = time.time() - started
        # the actual video may start later than the time in the file name
        _, first, last = dhav.describe_content(recording.path)
        self.assertLessEqual(segment.start, max(wanted, first + 1))
        self.assertGreater(segment.start, min(wanted, last) - 6)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'a.mp4')
            with open(path, 'wb') as f:
                f.write(mp4.init_segment(segment) + mp4.fragment(segment.frames, segment.end, segment.start))
            video, _, errors = probe(path)
        self.assertEqual(errors, '')
        self.assertEqual((int(video['nb_read_frames']), video['width']), (len(segment.frames), 1280))
        return took

    def test_positions(self):
        slowest = 0
        for recording in LIBRARY.recordings[::260]:
            for part in (0, .5, .97):
                wanted = recording.start + (recording.end - recording.start) * part
                slowest = max(slowest, self.check(recording, wanted))
        print(f'\nslowest seek: {slowest:.2f} s')

    def test_tiny(self):
        recording = find(3, '20260322184304')
        self.check(recording, recording.start + 3)

    def test_chain_is_continuous(self):
        # at 15:37:47 the internal counter jumps ~30 s in this file
        recording = find(2, '20260311150000')
        with recording.open() as source:
            segments = read_all(source)
        for previous, segment in zip(segments, segments[1:]):
            self.assertAlmostEqual(segment.start, previous.end, delta=0.001)
        for segment in segments:
            for a, b in zip(segment.frames, segment.frames[1:]):
                self.assertTrue(0 <= b.time - a.time < 1.2)
        self.assertEqual(sum(len(segment.frames) for segment in segments), 36000)
        self.assertAlmostEqual(segments[-1].end, recording.end, delta=2)

    def test_key_frames_only(self):
        with LIBRARY.recordings[0].open() as source:
            everything, keys = source.read_segment(0), source.read_segment(0, keys_only=True)
        self.assertEqual([f for f in everything.frames if f.is_key], keys.frames)
        self.assertEqual((everything.start, everything.end, everything.next_position),
                         (keys.start, keys.end, keys.next_position))


@needs_recordings
@needs_ffmpeg
class ExportTest(unittest.TestCase):
    def export(self, folder, start, end, channels):
        job = Export({c: [r for r in LIBRARY.recordings if r.channel == c] for c in channels}, start, end, folder)
        job.run()
        return job

    def test_across_hour(self):
        hour = parse_stamp('20260310090000')
        with tempfile.TemporaryDirectory() as folder:
            job = self.export(folder, hour - 30, hour + 30, [1, 2])
            self.assertEqual((job.state, job.error, len(job.outputs)), ('done', None, 2))
            for path in job.outputs:
                _, duration, errors = probe(path)
                self.assertEqual(errors, '')
                self.assertAlmostEqual(duration, 61, delta=3)
            again = self.export(folder, hour - 30, hour + 30, [1])
            self.assertIn('(2)', again.outputs[0])
            self.assertEqual(len(os.listdir(folder)), 3)

    def test_no_recording(self):
        start = parse_stamp('20260314120000')
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.export(folder, start, start + 60, [1]).state, 'error')
            self.assertEqual(os.listdir(folder), [])


@needs_recordings
@needs_ffmpeg
class DownloadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        by_size = sorted(LIBRARY.recordings, key=lambda r: r.size)
        cls.recordings = [r for r in by_size if r.size > 2 * MEGABYTE][:4]

    def download(self, folder, file_format, recordings=None):
        job = Download(LIBRARY, recordings or self.recordings, file_format, folder)
        job.check()
        job.run()
        return job

    def test_dav_is_identical(self):
        with tempfile.TemporaryDirectory() as folder:
            job = self.download(folder, 'original')
            self.assertEqual((job.state, job.saved, job.failures), ('done', 4, []))
            for item in job.items:
                self.assertTrue(filecmp.cmp(item.recording.path, item.path, shallow=False))
            self.assertEqual(self.download(folder, 'original').skipped, 4)

    def test_mp4_has_every_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            job = self.download(folder, 'mp4')
            self.assertEqual((job.state, job.saved, job.failures), ('done', 4, []))
            for item in job.items:
                with item.recording.open() as source:
                    frames = sum(len(segment.frames) for segment in read_all(source))
                video, _, errors = probe(item.path)
                self.assertEqual((errors, int(video['nb_read_frames'])), ('', frames))
            self.assertEqual(self.download(folder, 'mp4').skipped, 4)

    def test_same_name_from_another_vehicle_is_not_skipped(self):
        first, second = self.recordings[:2]
        for file_format in ('original', 'mp4'):
            with tempfile.TemporaryDirectory() as folder:
                path = self.download(folder, file_format, [first]).items[0].path
                os.remove(path)
                os.rename(self.download(folder, file_format, [second]).items[0].path, path)
                job = self.download(folder, file_format, [first])
                self.assertEqual((job.saved, job.items[0].path), (1, f'{path[:-4]} (2){path[-4:]}'))
                self.assertEqual(self.download(folder, file_format, [first]).skipped, 1)

    def test_cancel_leaves_nothing_partial(self):
        biggest = max(LIBRARY.recordings, key=lambda r: r.size)
        for file_format in ('original', 'mp4'):
            with tempfile.TemporaryDirectory() as folder:
                job = Download(LIBRARY, [biggest], file_format, folder)
                job.start()
                while not job.bytes:
                    time.sleep(.005)
                job.cancel()
                job.thread.join()
                self.assertEqual((job.state, files_in(folder)), ('cancelled', []))


@unittest.skipUnless(OTHERS, 'OWLBACK_TEST_OTHERS is not set')
@needs_ffmpeg
class OtherFormatsTest(unittest.TestCase):
    SECONDS = 10
    MAX_COPY = 600 * MEGABYTE

    def test_folders(self):
        for folder in OTHERS:
            with self.subTest(folder):
                library = FolderLibrary(folder)
                groups = {}
                for recording in library.recordings:
                    kind = recording.channel, bool(recording.originals()[0].file_name)
                    if recording.end - recording.start > 3 * self.SECONDS:
                        groups.setdefault(kind, []).append(recording)
                self.assertTrue(groups)
                for own in groups.values():
                    self.check_export(library, random.choice(own))
                self.check_copy(library)

    def check_export(self, library, recording):
        with recording.open() as source:            # in the middle, where there is video
            start = source.read_at_time((recording.start + recording.end) / 2, seconds=self.SECONDS).start
        with tempfile.TemporaryDirectory() as folder:
            job = Export({recording.channel: [recording]}, start, start + self.SECONDS, folder)
            job.run()
            self.assertEqual((job.state, job.error, len(job.outputs)), ('done', None, 1), recording.location)
            video, duration, errors = probe(job.outputs[0])
            self.assertEqual(errors, '', recording.location)
            self.assertGreater(int(video['nb_read_frames']), 0)     # an event may end right there
            self.assertLess(duration, self.SECONDS + 3)

    def check_copy(self, library):
        recording = min(library.recordings, key=lambda r: abs(r.originals()[0].size - 50 * MEGABYTE))
        original = recording.originals()[0]
        if original.size > self.MAX_COPY:
            return
        with tempfile.TemporaryDirectory() as folder:
            job = Download(library, [recording], 'original', folder)
            job.run()
            self.assertEqual((job.state, job.failures), ('done', []))
            if original.file_name:
                self.assertTrue(filecmp.cmp(original.location, job.items[0].path, shallow=False))
            saved = FolderLibrary(folder).recordings
            self.assertEqual({r.channel for r in saved}, {recording.channel})
            self.assertLess(abs(min(r.start for r in saved) - original.start), 60)


@needs_card
class CardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = dhfs.CardLibrary(CARDS[0])

    def smallest(self, is_secondary=False):
        return min((r for r in self.library.recordings
                    if (r.channel > dhfs.SECONDARY) == is_secondary and r.size > 5 * MEGABYTE), key=lambda r: r.size)

    def test_every_40th_recording(self):
        for recording in self.library.recordings[::40]:
            with recording.open() as source:
                for piece in recording.pieces[:2]:
                    wanted = (piece.start + piece.end) / 2
                    segment = source.read_at_time(wanted)
                    self.assertLessEqual(segment.start, wanted + 2)
                    self.assertGreater(segment.end, wanted - 3)

    def test_download(self):
        for is_secondary in (False, True):
            recording = self.smallest(is_secondary)
            with tempfile.TemporaryDirectory() as folder:
                job = Download(self.library, [recording], 'original', folder)
                job.run()
                self.assertEqual((job.state, job.failures), ('done', []))
                saved, = FolderLibrary(folder).recordings
                self.assertEqual((saved.channel, saved.start, saved.end),
                                 (recording.channel, recording.start, recording.end))
                self.assertLess(abs(dhav.describe_content(saved.path)[1] - recording.start), 60)

    @needs_ffmpeg
    def test_same_name_from_another_card_is_not_skipped(self):
        recording = self.smallest()
        for file_format in ('original', 'mp4'):
            with tempfile.TemporaryDirectory() as folder:
                Download(self.library, [recording], file_format, folder).run()
                again = Download(self.library, [recording], file_format, folder)
                path = again.items[0].path
                self.assertEqual(again.skipped, 1)
                with open(path, 'wb') as f:
                    f.write(bytes(MEGABYTE))
                other = Download(self.library, [recording], file_format, folder)
                self.assertEqual((other.skipped, other.items[0].path), (0, f'{path[:-4]} (2){path[-4:]}'))

    def test_secondary_streams(self):
        for recording in self.library.recordings:
            self.assertIn(recording.channel % dhfs.SECONDARY, range(1, 17))
            self.assertEqual({piece.video.channel for piece in recording.pieces},
                             {recording.channel})
