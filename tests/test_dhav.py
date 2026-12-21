import io
import os
import unittest

from owlback import mp4
from owlback.formats import dhav
from owlback.formats.base import H265Error, NoVideoError, RecordingError
from support import FolderTestCase, needs_ffmpeg, probe, read_all
from synthetic import FPS, H265, HEIGHT, START, WIDTH, Video


def open_bytes(data):
    return dhav.DhavSource(io.BytesIO(data), len(data))


def open_video(**options):
    return open_bytes(Video(**options).to_dhav())


def all_frames(segments):
    return [frame for segment in segments for frame in segment.frames]


class ReadingTest(unittest.TestCase):
    def test_every_frame_is_read_once_at_its_time(self):
        segments = read_all(open_video(seconds=50))
        times = [frame.time - START for frame in all_frames(segments)]
        self.assertEqual((len(segments), len(times)), (3, 50 * FPS))
        for i, time in enumerate(times):
            self.assertAlmostEqual(time, i / FPS, delta=.001)
        self.assertAlmostEqual(segments[-1].end, START + 50, delta=.001)
        self.assertEqual((segments[0].width, segments[0].height), (WIDTH, HEIGHT))

    def test_seek_starts_at_the_previous_key_frame(self):
        source = open_video(seconds=600)
        for wanted in (0, 3.5, 299.9, 590, 599.9):
            segment = source.read_at_time(START + wanted)
            self.assertTrue(segment.frames[0].is_key)
            self.assertLessEqual(segment.start, START + wanted)
            self.assertGreater(segment.start, START + wanted - 1.01)

    def test_hole_splits_the_segment(self):
        first, second = read_all(open_video(hole=(10, 18)))
        self.assertTrue(first.has_gap)
        self.assertAlmostEqual(first.end, START + 10, delta=.001)
        self.assertAlmostEqual(second.start, START + 18, delta=.001)

    def test_counter_restart_is_not_a_hole(self):
        segments = read_all(open_video(counter_restart=7.5))
        self.assertFalse(any(segment.has_gap for segment in segments))
        times = [frame.time for frame in all_frames(segments)]
        self.assertEqual(len(times), 30 * FPS)
        self.assertLess(max(b - a for a, b in zip(times, times[1:])), .2)

    def test_damaged_stretch_is_skipped(self):
        data = bytearray(Video().to_dhav())
        middle = len(data) // 2
        data[middle:middle + 3000] = bytes(3000)
        segments = read_all(open_bytes(bytes(data)))
        self.assertTrue(segments[0].has_gap)
        self.assertGreater(len(all_frames(segments)), 25 * FPS)
        self.assertAlmostEqual(segments[-1].end, START + 30, delta=.01)

    def test_wrong_length_near_the_end_does_not_lose_the_rest(self):
        data = bytearray(Video(seconds=10).to_dhav())
        frame = data.index(b'DHAV\xfc', len(data) // 2)
        data[frame + 12:frame + 16] = (1 << 20).to_bytes(4, 'little')
        self.assertAlmostEqual(read_all(open_bytes(bytes(data)))[-1].end, START + 10, delta=.01)

    def test_truncated_last_frame_is_ignored(self):
        data = Video().to_dhav()
        self.assertEqual(len(all_frames(read_all(open_bytes(data[:-10])))), 30 * FPS - 1)

    def test_audio_frames_do_not_disturb_the_video(self):
        silent, with_audio = (all_frames(read_all(open_video(audio=audio))) for audio in (False, True))
        self.assertEqual(silent, with_audio)

    def test_key_frames_only(self):
        source = open_video()
        everything, keys = source.read_segment(0), source.read_segment(0, keys_only=True)
        self.assertEqual([f for f in everything.frames if f.is_key], keys.frames)
        self.assertEqual((everything.start, everything.end, everything.next_position),
                         (keys.start, keys.end, keys.next_position))

    def test_unreadable_stretch_in_the_middle_is_skipped(self):
        segments = read_all(open_video(seconds=80, without_headers=(20, 40)))
        self.assertEqual([round(segment.start - START) for segment in segments], [0, 40, 60])

    def test_unreadable_end_is_reported_as_the_end(self):
        source = open_video(seconds=40, without_headers=(20, 40))
        first = source.read_segment(0)
        with self.assertRaises(NoVideoError):
            source.read_segment(first.next_position)

    def test_not_h264(self):
        with self.assertRaisesRegex(H265Error, 'h265'):
            open_video(codec=H265).read_segment(0)
        with self.assertRaisesRegex(RecordingError, 'unsupported_codec'):
            open_video(codec=5).read_segment(0)

    def test_nothing_readable(self):
        with self.assertRaises(NoVideoError):
            open_bytes(bytes(5000)).read_at_time(START)


class DescribeTest(FolderTestCase):
    def test_name(self):
        self.assertEqual(dhav.describe_name(Video(channel=3).file_name()), (3, START, START + 30))
        for name in ('video.dav', 'Canal1_20261399000000_20261399000001.dav',
                     'Canal1_20260310090000_20260310080000.dav'):
            self.assertIsNone(dhav.describe_name(name))

    def test_content(self):
        path = Video(channel=3).save(self.source, 'anything.dav')
        self.assertEqual(dhav.describe_content(path), (3, START, START + 29))
        other = os.path.join(self.source, 'other.dav')
        with open(other, 'wb') as f:
            f.write(b'something else' * 10)
        self.assertIsNone(dhav.describe_content(other))


@needs_ffmpeg
class Mp4Test(FolderTestCase):
    def test_segment_plays(self):
        segment = open_video().read_at_time(START + 12)
        path = os.path.join(self.dest, 'a.mp4')
        with open(path, 'wb') as f:
            f.write(mp4.init_segment(segment) + mp4.fragment(segment.frames, segment.end, segment.start))
        video, duration, errors = probe(path)
        self.assertEqual(errors, '')
        self.assertEqual((int(video['nb_read_frames']), video['width']), (len(segment.frames), WIDTH))
        self.assertAlmostEqual(duration, segment.end - segment.start, delta=.2)
