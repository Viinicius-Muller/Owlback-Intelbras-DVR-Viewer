import os
import tempfile
from unittest import mock

from owlback import index_cache
from owlback.export import Download
from owlback.formats import block_volume
from owlback.formats.base import RecordingError
from owlback.library import UNREADABLE, FolderLibrary
from support import FolderTestCase, read_all, read_file
from synthetic import FPS, START, VOLUME_BLOCK, Video, volume_block, volume_blocks, write_volume

HEAVY = 40000                               # filler: each block holds about 10 seconds
WHOLE = 30 * FPS - 1                        # nothing confirms that the last frame is complete


class BlockVolumeTest(FolderTestCase):
    def setUp(self):
        super().setUp()
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        patch = mock.patch.object(index_cache, 'CACHE_FOLDER', cache.name)
        patch.start()
        self.addCleanup(patch.stop)

    def library(self, blocks, **options):
        write_volume(self.source, blocks)
        return FolderLibrary(self.source, **options)

    def count_frames(self, recording):
        with recording.open() as source:
            return sum(len(segment.frames) for segment in read_all(source))

    def test_shuffled_blocks_are_joined(self):
        one, two = (volume_blocks(Video(channel=c, filler=HEAVY), recording=c) for c in (1, 2))
        self.assertGreater(len(one), 2)
        library = self.library([two[1], one[2], one[0], two[2], two[0], one[1]] + one[3:] + two[3:])
        self.assertEqual([(r.channel, r.start - START, r.end - START) for r in library.recordings],
                         [(1, 0, 30), (2, 0, 30)])
        self.assertEqual(len(library.slots()), 1)
        for recording in library.recordings:
            self.assertEqual(self.count_frames(recording), WHOLE)

    def test_missing_block(self):
        blocks = volume_blocks(Video(filler=HEAVY), 1)
        recording, = self.library([blocks[0], *blocks[2:]]).recordings
        with recording.open() as source:
            segments = read_all(source)
        self.assertEqual(len(segments), 2)
        self.assertTrue(all(8 * FPS < len(s.frames) for s in segments))
        self.assertGreater(segments[1].start, segments[0].end + 5)

    def test_old_data_after_the_end_is_left_out(self):
        old = Video(START - 90000, 4, filler=HEAVY).to_dc()
        for leftover in (old, old[1000:], os.urandom(100000)):
            with self.subTest(len(leftover)), tempfile.TemporaryDirectory() as folder:
                write_volume(folder, volume_blocks(Video(filler=HEAVY), 1, leftover=leftover))
                recording, = FolderLibrary(folder).recordings
                self.assertEqual(recording.end, START + 30)
                self.assertIn(self.count_frames(recording), (WHOLE, WHOLE + 1))

    def test_half_written_last_frame(self):
        blocks = volume_blocks(Video(filler=HEAVY), 1)
        end = len(blocks[-1].rstrip(b'\0')) - 30000
        blocks[-1] = (blocks[-1][:end] + os.urandom(100000)).ljust(VOLUME_BLOCK, b'\0')
        self.assertEqual(self.count_frames(self.library(blocks).recordings[0]), WHOLE)

    def test_reserved_and_foreign_blocks_are_ignored(self):
        video = Video(filler=HEAVY)
        old = Video(START - 90000, 4, channel=4, filler=HEAVY).to_dc()
        blocks = volume_blocks(video, 1)
        blocks += [volume_block(video, old, 0, recording=9, sequence=90), bytes(VOLUME_BLOCK),
                   volume_block(video, b'log', 0, 5, 91, kind=8)]
        recording, = self.library(blocks).recordings
        self.assertEqual((recording.channel, self.count_frames(recording)), (1, WHOLE))

    def test_original_opens_again(self):
        blocks = volume_blocks(Video(channel=3, filler=HEAVY), 1)
        library = self.library(blocks[1:])          # the stream starts in the middle of a frame
        job = Download(library, library.recordings, 'original', self.dest)
        job.run()
        self.assertEqual((job.state, job.failures), ('done', []))
        self.assertEqual(job.items[0].path[-4:], '.264')
        saved, = FolderLibrary(self.dest).recordings
        self.assertEqual((saved.channel, saved.start), (3, library.recordings[0].start))
        self.assertEqual(self.count_frames(saved), self.count_frames(library.recordings[0]))
        self.assertEqual(Download(library, library.recordings, 'original', self.dest).skipped, 1)

    def test_not_a_volume(self):
        with open(os.path.join(self.source, '0001.dav'), 'wb') as f:
            f.write(bytes(VOLUME_BLOCK))
        library = FolderLibrary(self.source)
        self.assertEqual((library.recordings, sum(map(len, library.unsupported.values()))), ([], 1))

    def test_index_is_kept_until_a_file_changes(self):
        before = self.library(volume_blocks(Video(filler=HEAVY), 1)).to_json()['slots']
        with mock.patch.object(block_volume, 'read_videos', side_effect=AssertionError):
            self.assertEqual(FolderLibrary(self.source).to_json()['slots'], before)
        path = os.path.join(self.source, '0001.dav')
        data = read_file(path)
        os.remove(path)
        other = volume_blocks(Video(channel=2, filler=HEAVY), 1)
        with open(path, 'wb') as f:
            f.write((other[0] + other[1])[:len(data)])
        self.assertEqual({r.channel for r in FolderLibrary(self.source).recordings}, {1, 2})

    def test_unreadable_file_is_listed_and_tried_again(self):
        blocks = volume_blocks(Video(filler=HEAVY), 1)
        original = block_volume.read_blocks
        with mock.patch.object(block_volume, 'read_blocks',
                               lambda path: None if path.endswith('0001.dav') else original(path)):
            library = self.library(blocks)
        self.assertEqual(library.unsupported, {(UNREADABLE, ''): ['0001.dav']})
        self.assertEqual(self.count_frames(FolderLibrary(self.source).recordings[0]), WHOLE)

    def test_progress_and_stopping(self):
        blocks, seen = volume_blocks(Video(filler=HEAVY), 1), []
        self.library(blocks, progress=lambda *state: seen.append(state))
        self.assertEqual(seen, [(1, 2), (2, 2)])

        def stop(done, total):
            raise RecordingError('closed')
        os.utime(os.path.join(self.source, '0001.dav'), (0, 0))
        with self.assertRaises(RecordingError):
            FolderLibrary(self.source, stop)
