import os

from owlback.export import Download
from owlback.formats import dhav, dhfs
from owlback.formats.base import RecordingError
from owlback.library import FolderLibrary
from support import FolderTestCase, read_all
from synthetic import FPS, START, Video, write_card


class CardTest(FolderTestCase):
    def card(self, videos, secondary=()):
        path = os.path.join(self.source, 'card.img')
        write_card(path, videos, secondary)
        return dhfs.CardLibrary('X:', path)

    def count_frames(self, recording):
        with recording.open() as source:
            return sum(len(segment.frames) for segment in read_all(source))

    def test_cameras_and_secondary_streams(self):
        library = self.card([Video(seconds=90), Video(seconds=90, channel=2)], [Video(seconds=90)])
        self.assertEqual([r.channel for r in library.recordings], [1, 2, 501])
        for recording in library.recordings:
            self.assertEqual(self.count_frames(recording), 90 * FPS)

    def test_recording_is_split_at_the_hour(self):
        library = self.card([Video(START + 3600 - 60, 120)])
        first, second = library.recordings
        self.assertEqual((first.end, second.start), (START + 3600, START + 3600))
        self.assertEqual(self.count_frames(first) + self.count_frames(second), 120 * FPS)

    def test_consecutive_videos_are_joined(self):
        recording, = self.card([Video(seconds=40), Video(START + 40, 40)]).recordings
        self.assertEqual((recording.start, recording.end), (START, START + 80))
        self.assertEqual(self.count_frames(recording), 80 * FPS)

    def test_overlapping_videos_are_not_repeated(self):
        recording, = self.card([Video(seconds=60), Video(START + 30, 60)]).recordings
        self.assertEqual((recording.start, recording.end), (START, START + 90))
        self.assertAlmostEqual(self.count_frames(recording), 90 * FPS, delta=FPS)

    def test_download_opens_as_a_folder(self):
        library = self.card([Video(seconds=60)])
        job = Download(library, library.recordings, 'original', self.dest)
        job.run()
        self.assertEqual((job.state, job.failures), ('done', []))
        self.assertEqual(os.listdir(self.dest), ['Canal1_20260310080000_20260310080100.dav'])
        self.assertEqual(self.count_frames(FolderLibrary(self.dest).recordings[0]), 60 * FPS)
        self.assertEqual(Download(library, library.recordings, 'original', self.dest).skipped, 1)

    def test_stray_picture_from_an_older_recording_is_left_out(self):
        library = self.card([Video(seconds=60, leftover=3 * 3600), Video(seconds=60, channel=2),
                             Video(seconds=60, channel=3)])
        recording = library.recordings[0]
        self.assertEqual((recording.channel, recording.start, recording.end), (1, START, START + 60))
        self.assertEqual(self.count_frames(recording), 60 * FPS)
        job = Download(library, [recording], 'original', self.dest)
        job.run()
        self.assertEqual(dhav.describe_content(job.items[0].path)[:2], (1, START))

    def test_finds_downloads_of_older_versions(self):
        library = self.card([Video(seconds=60)])
        name = 'Canal1_CARTAO_20260310080000_20260310080100.dav'
        for former in (name, os.path.join('CARTAO', '2026-03-10', name)):
            job = Download(library, library.recordings, 'original', self.dest)
            job.run()
            old = os.path.join(self.dest, former)
            os.makedirs(os.path.dirname(old), exist_ok=True)
            os.rename(job.items[0].path, old)
            again = Download(library, library.recordings, 'original', self.dest)
            self.assertEqual((again.skipped, again.items[0].path), (1, old))
            os.remove(old)

    def test_not_a_card(self):
        path = os.path.join(self.source, 'other.img')
        with open(path, 'wb') as f:
            f.write(bytes(1024))
        with self.assertRaisesRegex(RecordingError, 'not_a_card'):
            dhfs.CardLibrary('X:', path)
        with self.assertRaisesRegex(RecordingError, 'card_unreadable'):
            dhfs.CardLibrary('X:', path + '.missing')
