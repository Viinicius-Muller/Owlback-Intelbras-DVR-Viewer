"""Helpers shared by the tests."""
import json
import os
import subprocess
import tempfile
import unittest

from owlback.ffmpeg import find_ffmpeg

FFMPEG = find_ffmpeg()
FFPROBE = os.path.join(os.path.dirname(FFMPEG), 'ffprobe.exe') if FFMPEG else ''
needs_ffmpeg = unittest.skipUnless(os.path.isfile(FFPROBE), 'ffmpeg and ffprobe are needed')


class FolderTestCase(unittest.TestCase):
    """Each test gets an empty source folder and an empty destination."""

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.source, self.dest = os.path.join(root.name, 'source'), os.path.join(root.name, 'dest')
        os.mkdir(self.source)
        os.mkdir(self.dest)


def files_in(folder):
    return sorted(os.path.join(root, name) for root, _, names in os.walk(folder) for name in names)


def read_file(path):
    with open(path, 'rb') as f:
        return f.read()


def read_all(source):
    """Every segment of an open recording."""
    segments, position, continues_at = [], 0, None
    while position >= 0:
        segment = source.read_segment(position, None, continues_at)
        segments.append(segment)
        position, continues_at = segment.next_position, None if segment.has_gap else segment.end
    return segments


def probe(path):
    """(video stream, duration, errors) according to ffprobe."""
    result = subprocess.run([FFPROBE, '-v', 'error', '-count_frames', '-show_entries',
                             'stream=codec_type,nb_read_frames,width:format=duration', '-of', 'json', path],
                            capture_output=True, text=True)
    info = json.loads(result.stdout)
    video = next(s for s in info['streams'] if s['codec_type'] == 'video')
    return video, float(info['format']['duration']), result.stderr
