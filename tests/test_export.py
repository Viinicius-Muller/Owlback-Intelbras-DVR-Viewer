import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

from owlback import ffmpeg
from owlback.export import Download, Export
from owlback.formats.base import RecordingError, message
from owlback.library import FolderLibrary
from support import FolderTestCase, files_in, needs_ffmpeg, probe, read_file, sound_of
from synthetic import CLICK_SECONDS, FPS, START, Video
from test_audio import clicks


class ExportTestCase(FolderTestCase):
    def library(self, *videos):
        for video in videos:
            video.save(os.path.join(self.source, video.vehicle))
        return FolderLibrary(self.source)

    def download(self, library, file_format='original', date_folders=False):
        job = Download(library, library.recordings, file_format, self.dest, date_folders)
        job.check()
        job.run()
        return job


class FindFfmpegTest(unittest.TestCase):
    def test_installed_with_winget_while_owlback_is_open(self):
        with tempfile.TemporaryDirectory() as folder:
            nowhere = {'PATH': folder, 'LOCALAPPDATA': folder, 'ProgramFiles': folder}
            with mock.patch.dict(os.environ, nowhere), \
                    mock.patch.object(ffmpeg, 'BUNDLED_PATH', os.path.join(folder, 'ffmpeg', 'ffmpeg.exe')), \
                    mock.patch.object(ffmpeg, 'USUAL_PATH', os.path.join(folder, 'ffmpeg.exe')):
                self.assertIsNone(ffmpeg.find_ffmpeg())
                path = os.path.join(folder, ffmpeg.WINGET_LINKS, 'ffmpeg.exe')
                os.makedirs(os.path.dirname(path))
                open(path, 'wb').close()
                self.assertEqual(ffmpeg.find_ffmpeg(), path)


@needs_ffmpeg
class ExportTest(ExportTestCase):
    def export(self, library, start, end, channels=(1,)):
        cameras = {c: [r for r in library.recordings if r.channel == c] for c in channels}
        job = Export(cameras, START + start, START + end, self.dest)
        job.run()
        return job

    def test_across_recordings(self):
        library = self.library(Video(), Video(START + 30), Video(channel=2), Video(START + 30, channel=2))
        job = self.export(library, 20, 40, (1, 2))
        self.assertEqual((job.state, job.error, job.warnings, len(job.outputs)), ('done', None, [], 2))
        for path in job.outputs:
            video, duration, errors = probe(path)
            self.assertEqual(errors, '')
            self.assertAlmostEqual(duration, 21, delta=1.2)
            self.assertAlmostEqual(int(video['nb_read_frames']), duration * FPS, delta=2)

    def assert_clicks_on_the_seconds(self, path, count):
        codec, samples = sound_of(path)
        self.assertEqual(codec, 'aac')
        found = clicks(0, 8000, samples, step=8)
        self.assertEqual(len(found), count, found)
        for time in found:
            self.assertAlmostEqual(time, round(time), delta=CLICK_SECONDS / 2)
        _, duration, _ = probe(path)
        self.assertAlmostEqual(len(samples) / 8000, duration, delta=.15)

    def test_sound(self):
        job = self.export(self.library(Video(seconds=60, audio=True)), 10, 40)
        self.assert_clicks_on_the_seconds(job.outputs[0], 30)

    def test_sound_of_264_files(self):
        Video(seconds=60, audio=True, audio_codec='adpcm').save_dc(self.source)
        job = self.export(FolderLibrary(self.source), 10, 40)
        self.assert_clicks_on_the_seconds(job.outputs[0], 30)

    def test_sound_across_a_hole_stays_in_time(self):
        job = self.export(self.library(Video(seconds=60, audio=True, hole=(20, 30))), 10, 50)
        self.assert_clicks_on_the_seconds(job.outputs[0], 30)

    def test_silent_recordings_have_no_sound_track(self):
        self.assertEqual(sound_of(self.export(self.library(Video()), 0, 10).outputs[0]), (None, None))

    def test_never_overwrites(self):
        library = self.library(Video())
        first = self.export(library, 0, 10).outputs[0]
        before = read_file(first)
        self.assertIn('(2)', self.export(library, 0, 10).outputs[0])
        self.assertEqual(read_file(first), before)
        self.assertEqual(len(files_in(self.dest)), 2)

    def test_missing_time_is_reported(self):
        job = self.export(self.library(Video(hole=(10, 18))), 0, 30)
        self.assertEqual(job.warnings, [message('camera_time_missing', camera=1, seconds=8)])

    def test_no_recording(self):
        job = self.export(self.library(Video()), 100, 200)
        self.assertEqual((job.state, files_in(self.dest)), ('error', []))

    def test_unreadable_recording_does_not_stop_the_others(self):
        library = self.library(Video(without_headers=(0, 30)), Video(START + 30))
        job = self.export(library, 0, 60)
        self.assertEqual((job.state, len(job.outputs), len(job.warnings)), ('done', 1, 2))


class DavDownloadTest(ExportTestCase):
    def test_identical_and_resumes(self):
        library = self.library(Video(), Video(channel=2), Video(START + 30))
        job = self.download(library)
        self.assertEqual((job.state, job.saved, job.failures, job.progress), ('done', 3, [], 1))
        for item in job.items:
            self.assertEqual(os.path.basename(item.path), os.path.basename(item.recording.path))
            self.assertEqual(read_file(item.path), read_file(item.recording.path))
        os.remove(job.items[0].path)
        kept = {path: os.stat(path).st_mtime_ns for path in files_in(self.dest)}
        again = self.download(library)
        self.assertEqual((again.skipped, again.saved), (2, 1))
        self.assertEqual(kept, {path: os.stat(path).st_mtime_ns for path in kept})

    def test_never_overwrites(self):
        library = self.library(Video())
        path = os.path.join(self.dest, Video().file_name())
        with open(path, 'wb') as f:
            f.write(b'other')
        job = self.download(library)
        self.assertEqual(job.items[0].path, path[:-4] + ' (2).dav')
        self.assertEqual(read_file(path), b'other')

    def test_date_folders(self):
        library = self.library(Video(), Video(START + 86400))
        job = self.download(library, date_folders=True)
        self.assertEqual(sorted(os.path.relpath(path, self.dest) for path in files_in(self.dest)),
                         [os.path.join(day, os.path.basename(item.recording.path))
                          for day, item in zip(('2026-03-10', '2026-03-11'), job.items)])

    def test_changing_the_folder_choice_does_not_download_again(self):
        library = self.library(Video(), Video(channel=2))
        self.download(library, date_folders=True)
        os.remove(files_in(self.dest)[0])
        again = self.download(library)
        self.assertEqual((again.skipped, again.saved), (1, 1))
        self.assertEqual(self.download(library, date_folders=True).skipped, 2)

    def test_vehicles_with_the_same_names(self):
        library = self.library(Video(vehicle='one'), Video(vehicle='two'))
        self.assertEqual(self.download(library).saved, 2)
        self.assertEqual(self.download(library).skipped, 2)
        self.assertEqual(len(files_in(self.dest)), 2)

    def test_refuses_the_open_folder(self):
        library = self.library(Video())
        with self.assertRaisesRegex(RecordingError, 'destination_inside_folder'):
            Download(library, library.recordings, 'original', self.source).check()

    def test_refuses_when_it_does_not_fit(self):
        library = self.library(Video())
        job = Download(library, library.recordings, 'original', self.dest)
        job.total_bytes = 1 << 60
        with self.assertRaisesRegex(RecordingError, 'does_not_fit'):
            job.check()

    def test_one_failure_does_not_stop_the_others(self):
        library = self.library(Video(), Video(channel=2))
        os.remove(library.recordings[0].path)
        job = self.download(library)
        self.assertEqual((job.state, job.saved, len(job.failures)), ('done', 1, 1))

    def test_stops_after_three_failures(self):
        library = self.library(*[Video(channel=c) for c in range(1, 6)])
        shutil.rmtree(self.source)
        job = self.download(library)
        self.assertEqual((job.state, len(job.failures), files_in(self.dest)), ('error', 3, []))

    def test_cancel_leaves_nothing_partial(self):
        library = self.library(Video())
        job = Download(library, library.recordings, 'original', self.dest)
        with mock.patch.object(job, 'advance', side_effect=lambda _: job.cancel()):
            job.run()
        self.assertEqual((job.state, files_in(self.dest)), ('cancelled', []))


@needs_ffmpeg
class Mp4DownloadTest(ExportTestCase):
    def frames(self, path):
        video, _, errors = probe(path)
        self.assertEqual(errors, '')
        return int(video['nb_read_frames'])

    def test_has_every_frame(self):
        library = self.library(Video(seconds=50), Video(channel=2))
        job = self.download(library, 'mp4')
        self.assertEqual((job.state, job.failures, job.with_gaps), ('done', [], 0))
        self.assertEqual([self.frames(item.path) for item in job.items], [500, 300])
        self.assertEqual(self.download(library, 'mp4').skipped, 2)

    def test_sound(self):
        job = self.download(self.library(Video(audio=True)), 'mp4')
        codec, samples = sound_of(job.items[0].path)
        self.assertEqual((codec, len(clicks(0, 8000, samples))), ('aac', 30))

    def test_vehicles_with_the_same_names(self):
        library = self.library(Video(vehicle='one'), Video(vehicle='two'))
        self.assertEqual(self.download(library, 'mp4').saved, 2)
        self.assertEqual(self.download(library, 'mp4').skipped, 2)

    def test_unreadable_end_keeps_what_was_read(self):
        library = self.library(Video(seconds=40, without_headers=(20, 40)))
        job = self.download(library, 'mp4')
        self.assertEqual((job.state, job.failures, job.with_gaps), ('done', [], 1))
        self.assertEqual(self.frames(job.items[0].path), 20 * FPS)

    def test_nothing_readable(self):
        job = self.download(self.library(Video(without_headers=(0, 30))), 'mp4')
        self.assertEqual((job.saved, len(job.failures), files_in(self.dest)), (0, 1, []))

    def test_finds_downloads_of_older_versions(self):
        library = self.library(Video(vehicle='ABC-1D23'))
        new = self.download(library, 'mp4').items[0].path
        old = os.path.join(self.dest, 'ABC-1D23', '2026-03-10', os.path.basename(new))
        os.makedirs(os.path.dirname(old))
        os.rename(new, old)
        again = self.download(library, 'mp4')
        self.assertEqual((again.skipped, again.items[0].path), (1, old))

    def test_cancel_leaves_nothing_partial(self):
        library = self.library(Video(seconds=300))
        job = Download(library, library.recordings, 'mp4', self.dest)
        job.start()
        while not job.bytes and job.is_running():
            time.sleep(.001)
        job.cancel()
        job.thread.join()
        self.assertIn(job.state, ('cancelled', 'done'))
        self.assertEqual([path for path in files_in(self.dest) if path.endswith('.partial')], [])
