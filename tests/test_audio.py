import io
import math
import unittest
from array import array

from owlback import audio
from owlback.audio import AudioChunk
from owlback.formats.base import LATE_SOUND
from owlback.formats.dcframes import DcSource
from owlback.formats.dhav import DhavSource
from synthetic import CLICK_SECONDS, RATE, START, Video

SOURCES = {
    'dav': lambda video: DhavSource(io.BytesIO(data := video.to_dhav()), len(data)),
    '264 µ-law': lambda video: DcSource(io.BytesIO(data := video.to_dc()), len(data)),
    '264 ADPCM': lambda video: DcSource(io.BytesIO(data := video.to_dc()), len(data)),
}
CODECS = {'dav': 'ulaw', '264 µ-law': 'ulaw', '264 ADPCM': 'adpcm'}


def samples_of(pcm):
    return array('h', pcm)


def clicks(start, rate, samples, step=40):
    """Recording times where a loud stretch begins."""
    found, was_loud = [], False
    for i in range(0, len(samples) - step, step):
        is_loud = max(abs(value) for value in samples[i:i + step]) > 2000
        if is_loud and not was_loud:
            found.append(start + i / rate)
        was_loud = is_loud
    return found


class DecodingTest(unittest.TestCase):
    def test_g711(self):
        self.assertEqual([audio.ALAW[code] for code in (0xD5, 0x55, 0xAA, 0x2A)], [8, -8, 32256, -32256])
        self.assertEqual([audio.ULAW[code] for code in (0xFF, 0x7F, 0x80, 0x00)], [0, 0, 32124, -32124])

    def test_ima_adpcm(self):
        self.assertEqual(audio.decode_ima(b'\x70', 0, 0).tolist(), [11, 13])
        self.assertEqual(audio.decode_dvi4(b'\xe8\x03\x10\x00\x08').tolist(), [1004, 1001])
        self.assertEqual(len(audio.decode_dvi4(b'\x00')), 0)

    def test_join_fills_holes_with_silence(self):
        one = array('h', [100] * 80)
        start, rate, pcm = audio.join([AudioChunk(10, 8000, one), AudioChunk(10.01, 8000, one),
                                       AudioChunk(11, 8000, one), AudioChunk(11.5, 16000, one)])
        samples = samples_of(pcm)
        self.assertEqual((start, rate, len(samples)), (10, 8000, 8080))
        self.assertEqual((samples[159], samples[160], samples[7999], samples[8000]), (100, 0, 0, 100))
        self.assertIsNone(audio.join([]))

    def test_cut(self):
        chunks = [AudioChunk(10, 8000, array('h', range(800))), AudioChunk(10.1, 8000, array('h', range(800)))]
        later = audio.cut(chunks, 10.05)
        self.assertEqual([(chunk.time, len(chunk.samples)) for chunk in later], [(10.05, 400), (10.1, 800)])
        self.assertEqual(later[0].samples[0], 400)
        self.assertEqual(audio.cut(chunks, 9), chunks)
        middle = audio.cut(chunks, 10.05, 10.15)
        self.assertEqual([(chunk.time, chunk.samples[0], chunk.samples[-1]) for chunk in middle],
                         [(10.05, 400, 799), (10.1, 0, 399)])

    def test_fill(self):
        chunks = [AudioChunk(10, 8000, array('h', [1] * 80)), AudioChunk(10.02, 8000, array('h', [2] * 80))]
        samples = samples_of(audio.fill(chunks, 10.005, 200, 8000))
        self.assertEqual(len(samples), 200)
        self.assertEqual((samples[0], samples[39], samples[40], samples[119], samples[120], samples[199]),
                         (1, 1, 0, 0, 2, 2))
        self.assertEqual(samples_of(audio.fill(chunks, 9.99, 100, 8000))[:85].tolist(), [0] * 80 + [1] * 5)


class SegmentSoundTest(unittest.TestCase):
    def open(self, kind, **options):
        return SOURCES[kind](Video(audio=True, audio_codec=CODECS[kind], **options))

    def test_sound_keeps_time_with_the_pictures(self):
        for kind in SOURCES:
            with self.subTest(kind):
                segment = self.open(kind, seconds=40).read_at_time(START + 5.5, audio=True)
                start, rate, pcm = audio.join(segment.audio)
                samples = samples_of(pcm)
                self.assertEqual(rate, RATE)
                self.assertTrue(segment.start - LATE_SOUND <= start < segment.start + .1)
                self.assertAlmostEqual(start + len(samples) / rate, segment.end, delta=.15)
                expected = range(math.ceil(segment.start), math.ceil(segment.end))
                found = clicks(start, rate, samples)
                self.assertEqual(len(found), len(expected), found)
                for click, second in zip(found, expected):
                    self.assertAlmostEqual(click, second, delta=CLICK_SECONDS)

    def test_continued_segments_join_without_a_seam(self):
        for kind in SOURCES:
            with self.subTest(kind):
                source = self.open(kind, seconds=60)
                first = source.read_at_time(START, audio=True)
                second = source.read_segment(first.next_position, None, first.end, audio=True)
                end_of_first = first.audio[-1].time + len(first.audio[-1].samples) / RATE
                self.assertAlmostEqual(second.audio[0].time, end_of_first, delta=.002)

    def test_only_read_when_asked(self):
        for kind in SOURCES:
            with self.subTest(kind):
                segment = self.open(kind).read_at_time(START)
                self.assertEqual((segment.audio, segment.has_audio), ([], True))
        silent = Video().to_dhav()
        self.assertFalse(DhavSource(io.BytesIO(silent), len(silent)).read_at_time(START, audio=True).has_audio)

    def test_holes_are_not_filled_across_segments(self):
        segment = self.open('dav', seconds=60, hole=(25, 35)).read_at_time(START + 20, audio=True)
        self.assertTrue(all(chunk.time < START + 25 for chunk in segment.audio))
