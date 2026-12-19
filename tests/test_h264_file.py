import io
import os
import unittest

from owlback.export import Download, Export
from owlback.formats import h264_file
from owlback.formats.base import H265Error
from owlback.formats.dcframes import DcSource
from owlback.library import EMPTY, FolderLibrary
from support import FolderTestCase, needs_ffmpeg, probe, read_all, read_file
from synthetic import FPS, H265, HEIGHT, START, WIDTH, Video, dc_frame

HOUR = 3600
TRUSTED = 2000                              # filler that makes the size match the duration in the name


def open_bytes(data):
    return DcSource(io.BytesIO(data), len(data))


def frames_of(source):
    return [frame for segment in read_all(source) for frame in segment.frames]


class FramesTest(unittest.TestCase):
    def test_every_frame_at_its_time(self):
        for audio in (False, True):
            frames = frames_of(open_bytes(Video(audio=audio).to_dc()))
            self.assertEqual(len(frames), 30 * FPS)
            for i, frame in enumerate(frames):
                self.assertAlmostEqual(frame.time, START + i / FPS, delta=.01)

    def test_seeking(self):
        source = open_bytes(Video(seconds=300, filler=TRUSTED).to_dc())
        for wanted in (0, 10.5, 151, 299):
            segment = source.read_at_time(START + wanted)
            self.assertEqual((segment.width, segment.height), (WIDTH, HEIGHT))
            self.assertLessEqual(segment.start, START + wanted)
            self.assertGreater(segment.start, START + wanted - 3)

    def test_hole_and_counter_restart(self):
        segments = read_all(open_bytes(Video(hole=(10, 18)).to_dc()))
        self.assertTrue(segments[0].has_gap)
        self.assertAlmostEqual(segments[1].start, START + 18, delta=.01)
        frames = frames_of(open_bytes(Video(counter_restart=10).to_dc()))
        self.assertEqual(len(frames), 30 * FPS)
        self.assertAlmostEqual(frames[-1].time, START + 30 - 1 / FPS, delta=1.1)

    def test_clock_adjusted_during_the_recording(self):
        data = b''.join(dc_frame(b'2dc', START + i + (9 if i >= 10 else 0), body, counter=i * 1000)
                        for i, body in enumerate([next(Video().pictures())[2]] * 20))
        segments = read_all(open_bytes(data))
        self.assertEqual([(round(s.start - START), len(s.frames)) for s in segments], [(0, 10), (19, 10)])

    def test_damage_is_skipped(self):
        data = bytearray(Video().to_dc())
        data[20000:24000] = os.urandom(4000)
        self.assertGreater(len(frames_of(open_bytes(bytes(data)))), 20 * FPS)

    def test_cut_in_the_middle_of_a_frame(self):
        data = Video().to_dc()
        self.assertGreater(len(frames_of(open_bytes(data[:len(data) // 2 + 13]))), 10 * FPS)

    def test_h265_is_explained(self):
        with self.assertRaisesRegex(H265Error, 'formato original'):
            open_bytes(Video(codec=H265).to_dc()).read_segment(0)


class DescribeTest(FolderTestCase):
    def test_name(self):
        self.assertEqual(h264_file.describe_name(Video(channel=6).dc_name()), (6, START, START + 29))
        self.assertEqual(h264_file.describe_name(Video(seconds=1).dc_name('.264.dav')), (1, START, START + 1))
        self.assertIsNone(h264_file.describe_name('a.264'))

    def test_content(self):
        path = Video(channel=3, filler=TRUSTED).save_dc(self.source, 'a.264')
        self.assertEqual(h264_file.describe_content(path), (3, START, START + 30))
        self.assertIsNone(h264_file.describe_content(Video().save(self.source)))

    def test_recorder_folder(self):
        for folder in ('', r'\2026-03-10', r'\2026-03-10\record', r'\record'):
            self.assertEqual(h264_file.recorder_folder(rf'C:\x\007C{folder}\a.264'), r'C:\x\007C')


class LibraryTest(FolderTestCase):
    def library(self, *videos):
        for video in videos:
            video.save_dc(self.source)
        return FolderLibrary(self.source)

    def periods(self, library):
        return [(slot.start - START, sorted(slot.cameras)) for slot in library.slots()]

    def test_cameras_line_up_by_hour(self):
        library = self.library(Video(START - 60, 120, 2, filler=TRUSTED), Video(START - 50, 20), Video(START - 10, 30),
                               Video(START + 40, 3))
        self.assertEqual(self.periods(library), [(-60, [1, 2]), (0, [1, 2])])
        with library.slots()[1].cameras[1].open() as source:
            segments = read_all(source)
        self.assertEqual([round(s.start - START) for s in segments], [0, 40])

    def test_half_written_frame_at_a_join(self):
        data = Video(seconds=20, filler=TRUSTED).to_dc()
        with open(os.path.join(self.source, Video(seconds=20).dc_name()), 'wb') as f:
            f.write(data[:-1000])
        Video(START + 20, 20, filler=TRUSTED).save_dc(self.source)
        recording, = FolderLibrary(self.source).recordings
        with recording.open() as source:
            frames = frames_of(source)
        self.assertEqual(len(frames), 40 * FPS - 1)
        self.assertEqual(max(len(f.data) for f in frames), max(len(f.data) for f in frames_of(open_bytes(data))))

    def test_short_videos_are_not_lost(self):
        self.assertEqual(len(self.library(Video(seconds=1)).recordings), 1)

    def test_recognised_by_content(self):
        for name in ('copy.dav', Video(START + HOUR).dc_name('.264.dav'), 'other.264'):
            Video(START + (HOUR if '-' in name else 0)).save_dc(os.path.join(self.source, name[:2]), name)
        library = FolderLibrary(self.source)
        self.assertEqual((len(library.recordings), library.unsupported), (3, {}))

    def test_name_of_a_shorter_copy_is_not_trusted(self):
        Video(seconds=30).save_dc(self.source, Video(seconds=3000).dc_name())
        recording, = FolderLibrary(self.source).recordings
        self.assertAlmostEqual(recording.end, START + 30, delta=1)

    def test_interrupted_copy(self):
        data = Video(seconds=60, filler=20000).to_dc()[:5_000_000]
        for name in (Video(seconds=60).dc_name(), 'a.264'):
            with open(os.path.join(self.source, name), 'wb') as f:
                f.write(data)
            recording = FolderLibrary(self.source).recordings[0]
            self.assertLess(recording.end, START + 30)
            os.remove(os.path.join(self.source, name))

    def test_same_camera_from_two_recorders_is_not_hidden(self):
        Video(seconds=120, filler=TRUSTED).save_dc(self.source)
        Video(START + 1, 119, filler=TRUSTED).save_dc(self.source)
        self.assertEqual(self.periods(FolderLibrary(self.source)), [(0, [1]), (1, [1])])

    def test_empty_files(self):
        open(os.path.join(self.source, Video().dc_name()), 'wb').close()
        self.assertEqual(FolderLibrary(self.source).unsupported, {EMPTY: [Video().dc_name()]})


class SavingTest(FolderTestCase):
    def download(self, library, file_format, recordings=None):
        job = Download(library, recordings or library.recordings, file_format, self.dest)
        job.check()
        job.run()
        self.assertEqual((job.state, job.failures), ('done', []))
        return job

    def test_original_is_the_whole_file(self):
        path = Video(START - 60, 120, filler=TRUSTED).save_dc(self.source)
        library = FolderLibrary(self.source)
        self.assertEqual(len(library.recordings), 2)
        job = self.download(library, 'original')
        self.assertEqual(os.listdir(self.dest), [os.path.basename(path)])
        self.assertEqual(read_file(job.items[0].path), read_file(path))
        self.assertEqual(self.download(library, 'original', library.recordings[:1]).skipped, 1)

    def test_renamed_file_keeps_its_name(self):
        Video().save_dc(self.source, 'copy.dav')
        Video(START + HOUR).save_dc(self.source, 'other.264')
        self.download(FolderLibrary(self.source), 'original')
        self.assertEqual(sorted(os.listdir(self.dest)), ['copy.dav', 'other.264'])

    @needs_ffmpeg
    def test_mp4(self):
        folder = os.path.join(self.source, 'ABC-1D23', '2026-03-10', 'record')
        Video(START - 60, 120, filler=TRUSTED).save_dc(folder)
        job = self.download(FolderLibrary(self.source), 'mp4')
        self.assertEqual(sorted(os.listdir(self.dest)), ['Canal1_ABC-1D23_20260310075900_20260310080000.mp4',
                                                         'Canal1_ABC-1D23_20260310080000_20260310080059.mp4'])
        videos = [probe(item.path) for item in job.items]
        self.assertEqual(sum(int(video['nb_read_frames']) for video, _, _ in videos), 120 * FPS)
        self.assertEqual([errors for _, _, errors in videos], ['', ''])

    @needs_ffmpeg
    def test_export_across_the_hour(self):
        Video(START - 60, 120, filler=TRUSTED).save_dc(self.source)
        job = Export({1: FolderLibrary(self.source).recordings}, START - 10, START + 10, self.dest)
        job.run()
        self.assertEqual((job.state, job.warnings, len(job.outputs)), ('done', [], 1))
        _, duration, errors = probe(job.outputs[0])
        self.assertEqual(errors, '')
        self.assertAlmostEqual(duration, 21, delta=2)
