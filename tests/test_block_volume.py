import os
import tempfile
from unittest import mock

from owlback import index_cache
from owlback.export import Download
from owlback.formats import block_volume, fat32
from owlback.formats.base import RecordingError
from owlback.formats.extents import Extent
from owlback.library import UNREADABLE, FolderLibrary
from support import FolderTestCase, read_all, read_file
from synthetic import (FPS, START, VOLUME_BLOCK, Video, volume_block, volume_blocks, write_card_volume,
                       write_volume)

HEAVY = 40000                               # filler: each block holds about 10 seconds
WHOLE = 30 * FPS - 1                        # nothing confirms that the last frame is complete


class VolumeTestCase(FolderTestCase):
    def setUp(self):
        super().setUp()
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.cache = cache.name
        for patch in (mock.patch.object(index_cache, 'CACHE_FOLDER', cache.name),
                      mock.patch.object(fat32, 'read_card', return_value=None)):     # not the cards of this computer
            patch.start()
            self.addCleanup(patch.stop)

    def count_frames(self, recording):
        with recording.open() as source:
            return sum(len(segment.frames) for segment in read_all(source))


class BlockVolumeTest(VolumeTestCase):
    def library(self, blocks, **options):
        write_volume(self.source, blocks)
        return FolderLibrary(self.source, **options)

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
        original = block_volume.read_headers
        with mock.patch.object(block_volume, 'read_headers', lambda file, locate: [None] * len(file[1])
                               if file[0].endswith('0001.dav') else original(file, locate)):
            library = self.library(blocks)
        self.assertEqual(library.unsupported, {(UNREADABLE, ''): ['0001.dav']})
        self.assertEqual(self.count_frames(FolderLibrary(self.source).recordings[0]), WHOLE)

    def test_progress_and_stopping(self):
        blocks, seen = volume_blocks(Video(filler=HEAVY), 1), []
        self.library(blocks, progress=lambda *state: seen.append(state))
        self.assertEqual(seen, [(1, 4), (2, 4), (2, 2)])        # the files, then the recording, half each

        def stop(done, total):
            raise RecordingError('closed')
        os.utime(os.path.join(self.source, '0001.dav'), (0, 0))
        with self.assertRaises(RecordingError):
            FolderLibrary(self.source, stop)


class CardVolumeTest(VolumeTestCase):
    """The card of an MVD 3204: hidden files without extension, and an index in the first."""

    def card(self, blocks, **options):
        write_card_volume(self.source, blocks, **options)
        return FolderLibrary(self.source)

    def test_read_through_the_index(self):
        one, two = (volume_blocks(Video(channel=c, filler=HEAVY), recording=c) for c in (1, 2))
        blocks = [two[1], one[2], one[0], two[2], two[0], one[1]] + one[3:] + two[3:]
        with mock.patch.object(block_volume, 'scan_blocks', side_effect=AssertionError):
            library = self.card(blocks)
        self.assertTrue(block_volume.has_index(self.source))
        self.assertEqual([(r.channel, r.start - START, r.end - START) for r in library.recordings],
                         [(1, 0, 30), (2, 0, 30)])
        for recording in library.recordings:
            self.assertEqual(self.count_frames(recording), WHOLE)

    def test_recording_left_out_of_the_index(self):
        """Recorders drop some recordings from the index, but leave them on the disk."""
        one, two = (volume_blocks(Video(channel=c, filler=HEAVY), recording=c) for c in (1, 2))
        library = self.card(one + two, listed=one + [bytes(VOLUME_BLOCK)] * len(two))
        self.assertEqual([r.channel for r in library.recordings], [1, 2])
        for recording in library.recordings:
            self.assertEqual(self.count_frames(recording), WHOLE)

    def test_without_extension_and_without_index(self):
        write_volume(self.source, volume_blocks(Video(filler=HEAVY), 1), extension='')
        self.assertFalse(block_volume.has_index(self.source))
        recording, = FolderLibrary(self.source).recordings
        self.assertEqual(self.count_frames(recording), WHOLE)

    def test_index_that_disagrees_is_not_used(self):
        blocks = volume_blocks(Video(channel=1, filler=HEAVY), 1)
        other = volume_blocks(Video(channel=2, filler=HEAVY), 2)
        recording, = self.card(blocks, listed=other[:len(blocks)]).recordings
        self.assertEqual((recording.channel, self.count_frames(recording)), (1, WHOLE))

    def test_index_without_entries_is_not_used(self):
        blocks = volume_blocks(Video(filler=HEAVY), 1)
        write_card_volume(self.source, blocks, listed=[bytes(VOLUME_BLOCK)])
        recording, = FolderLibrary(self.source).recordings
        self.assertEqual(self.count_frames(recording), WHOLE)

    def test_unreadable_file_is_listed_and_tried_again(self):
        blocks = volume_blocks(Video(filler=HEAVY), 1)
        original = block_volume.open_source

        def failing(source_class, extents):
            if extents[0].path.endswith('0002'):
                raise OSError(5, 'Input/output error')
            return original(source_class, extents)
        with mock.patch.object(block_volume, 'open_source', failing):
            library = self.card(blocks)
        self.assertEqual(library.unsupported[UNREADABLE, ''], ['0002'])
        self.assertEqual(self.count_frames(FolderLibrary(self.source).recordings[0]), WHOLE)

    def test_unreadable_file_gives_no_block(self):
        """Not even the blocks the index lists, as when every header is read."""
        blocks = volume_blocks(Video(filler=HEAVY), 1)
        original = block_volume.read_headers
        damaged = lambda file: file[0].endswith('0002') and VOLUME_BLOCK in file[1]     # its free block
        with mock.patch.object(block_volume, 'read_headers', lambda file, locate: [None] * len(file[1])
                               if damaged(file) else original(file, locate)):
            write_card_volume(self.source, blocks + [bytes(VOLUME_BLOCK)], per_file=3)
            library = FolderLibrary(self.source)
        self.assertEqual(library.unsupported[UNREADABLE, ''], ['0002'])
        recording, = library.recordings
        self.assertEqual({os.path.basename(e.path) for piece in recording.pieces for e in piece.video.extents},
                         {'0001'})

    def test_progress_and_stopping(self):
        one, two = (volume_blocks(Video(channel=c, filler=HEAVY), recording=c) for c in (1, 2))
        write_card_volume(self.source, one + two, listed=one + [bytes(VOLUME_BLOCK)] * len(two))

        def stop(done, total):
            raise RecordingError('closed')
        with self.assertRaises(RecordingError):
            FolderLibrary(self.source, stop)
        seen = []
        FolderLibrary(self.source, lambda *state: seen.append(state))
        files = len(seen) - 2                       # with blocks left out of the index, then the recordings
        self.assertGreater(files, 1)
        self.assertEqual(seen, [(n, 2 * files) for n in range(1, files + 1)] + [(3, 4), (4, 4)])

    def test_new_event_starts_again_in_a_new_block(self):
        """The block before it ends early, with old frames in the rest: they are left out."""
        old = Video(START - 90000, 4, filler=HEAVY).to_dc()
        first = volume_blocks(Video(START, 5, filler=HEAVY), 1, leftover=old)
        then = volume_blocks(Video(START + 20, 10, filler=HEAVY), 1, len(first), index=len(first), event=12)
        recording, = self.card(first + then).recordings
        self.assertEqual([(p.video.start - START, p.video.end - START) for p in recording.pieces], [(0, 5), (20, 30)])
        self.assertIn(self.count_frames(recording), range(15 * FPS - 2, 15 * FPS + 1))

    def test_written_again_after_a_new_event(self):
        """The recorder may write again, in the blocks of the new event, what it had just written."""
        first = volume_blocks(Video(START, 8, filler=HEAVY), 1, leftover=os.urandom(100000))
        again = volume_blocks(Video(START, 14, filler=HEAVY), 1, len(first), index=len(first), event=12)
        recording, = self.card(first + again).recordings
        self.assertEqual([(p.video.start - START, p.video.end - START) for p in recording.pieces], [(0, 14)])
        self.assertEqual(self.count_frames(recording), 14 * FPS - 1)

    def test_new_recordings_with_the_same_dates(self):
        """The recorder writes inside files made when the card was formatted, without changing their dates."""
        self.card(volume_blocks(Video(channel=1, filler=HEAVY), 1))
        dates = {name: os.stat(os.path.join(self.source, name)).st_mtime_ns for name in os.listdir(self.source)}
        for name in dates:
            os.remove(os.path.join(self.source, name))
        write_card_volume(self.source, volume_blocks(Video(channel=2, filler=HEAVY), 1))
        for name, date in dates.items():
            os.utime(os.path.join(self.source, name), ns=(date, date))
        self.assertEqual([r.channel for r in FolderLibrary(self.source).recordings], [2])

    def test_new_recording_left_out_of_the_index(self):
        """Written where the index says the blocks are free: the index stays the same."""
        for how, card, drive in (('with the card button', None, 'E:'), ('as a folder', 'E:', None)):
            with self.subTest(how), tempfile.TemporaryDirectory() as folder, \
                    mock.patch('owlback.library.card_drive', return_value=card):
                self.check_new_recording(folder, drive)

    def check_new_recording(self, folder, drive):
        one, two = (volume_blocks(Video(channel=c, filler=HEAVY), recording=c) for c in (1, 2))
        listed, free = one + [bytes(VOLUME_BLOCK)] * len(two), [bytes(VOLUME_BLOCK)] * len(two)
        write_card_volume(folder, one + free, listed=listed)
        self.assertEqual([r.channel for r in FolderLibrary(folder, drive=drive).recordings], [1])
        with mock.patch.object(block_volume, 'read_videos', side_effect=AssertionError):
            self.assertEqual([r.channel for r in FolderLibrary(folder, drive=drive).recordings], [1])
        dates = {name: os.stat(os.path.join(folder, name)).st_mtime_ns for name in os.listdir(folder)}
        for name in dates:
            os.remove(os.path.join(folder, name))
        write_card_volume(folder, one + two, listed=listed)
        for name, date in dates.items():
            os.utime(os.path.join(folder, name), ns=(date, date))
        self.assertEqual([r.channel for r in FolderLibrary(folder, drive=drive).recordings], [1, 2])

    def test_card_without_a_trusted_index_is_not_saved(self):
        """Nothing would show that the saved index is out of date."""
        blocks = volume_blocks(Video(channel=1, filler=HEAVY), 1)
        other = volume_blocks(Video(channel=2, filler=HEAVY), 2)
        write_card_volume(self.source, blocks, listed=other[:len(blocks)])
        recording, = FolderLibrary(self.source, drive='E:').recordings
        self.assertEqual((recording.channel, os.listdir(self.cache)), (1, []))

    def test_copy_opens_again_without_reading_the_blocks(self):
        """Out of a card, its files change dates when they change: the saved index is enough."""
        one, two = (volume_blocks(Video(channel=c, filler=HEAVY), recording=c) for c in (1, 2))
        before = [r.channel for r in self.card(one + two, listed=one + [bytes(VOLUME_BLOCK)] * len(two)).recordings]
        with mock.patch.object(block_volume, 'read_headers', side_effect=AssertionError):
            self.assertEqual([r.channel for r in FolderLibrary(self.source).recordings], before)

    def test_card_read_from_its_device(self):
        """Windows takes long to open each file of a card: its device is read instead."""
        one, two = (volume_blocks(Video(channel=c, filler=HEAVY), recording=c) for c in (1, 2))
        write_card_volume(self.source, one + two, listed=one + [bytes(VOLUME_BLOCK)] * len(two))
        expected = [(r.channel, r.start, r.end) for r in FolderLibrary(self.source).recordings]
        card = device_copy(self.source, os.path.join(self.dest, 'device'))
        spy = mock.patch.object(fat32.CardFiles, 'locate', autospec=True, side_effect=fat32.CardFiles.locate)
        with mock.patch.object(fat32, 'read_card', return_value=card), spy as locate:
            library = FolderLibrary(self.source, drive='E:')
        self.assertEqual([(r.channel, r.start, r.end) for r in library.recordings], expected)
        self.assertTrue(any(extent.path.endswith('device') for call in locate.call_args_list
                            for extent in fat32.CardFiles.locate(*call.args)))
        for recording in library.recordings:
            self.assertEqual(self.count_frames(recording), WHOLE)

    def test_device_that_fails_gives_way_to_the_file(self):
        """A part of the card that its device cannot read, but Windows can, is read from the file."""
        write_card_volume(self.source, volume_blocks(Video(filler=HEAVY), 1))
        paths = sorted(os.path.join(self.source, name) for name in os.listdir(self.source))
        missing = os.path.join(self.dest, 'missing')
        broken = lambda extent: [Extent(missing, extent.offset, extent.length)]
        found = block_volume.survey(block_volume.find_index(paths), locate=broken)
        (video,), unreadable = block_volume.read_videos(paths, survey=found, locate=broken)
        self.assertEqual(unreadable, [])
        self.assertTrue(all(extent.path in paths for extent in video.extents))

    def test_device_that_disagrees_is_not_used(self):
        write_card_volume(self.source, volume_blocks(Video(filler=HEAVY), 1))
        card = device_copy(self.source, os.path.join(self.dest, 'device'), shift=512)
        with mock.patch.object(fat32, 'read_card', return_value=card):
            recording, = FolderLibrary(self.source, drive='E:').recordings     # none, if read from there
        self.assertEqual(self.count_frames(recording), WHOLE)

    def test_card_name(self):
        write_card_volume(self.source, volume_blocks(Video(filler=HEAVY), 1))
        self.assertEqual(FolderLibrary(self.source, drive='E:').to_json()['card'], 'E:')
        self.assertNotIn('card', FolderLibrary(self.source).to_json())


def device_copy(folder, device, shift=0):
    """CardFiles that read the files of a folder from one file that holds them all, as a card's device does.

    shift: how far from the right place they read.
    """
    files, offset = {}, 0
    with open(device, 'wb') as f:
        for name in sorted(os.listdir(folder)):
            data = read_file(os.path.join(folder, name))
            f.write(data)
            files[os.path.normcase(os.path.join(folder, name))] = [Extent(device, offset + shift, len(data))]
            offset += len(data)
        f.write(bytes(shift))
    return fat32.CardFiles(files)
