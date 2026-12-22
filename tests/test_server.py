import http.client
import json
import os
import threading
import time
import urllib.error
import urllib.request
from unittest import mock

from owlback import keep_awake, server
from owlback.config import Settings
from owlback.formats.base import RecordingError
from owlback.library import FolderLibrary
from support import FolderTestCase, read_file
from synthetic import START, Video


class SlowJob(server.Export):
    """Takes a moment to prepare, and runs until it is released."""

    def __init__(self, release):
        super().__init__({}, 0, 0, '')
        self.release = release
        time.sleep(.05)

    def check(self):
        pass

    def work(self):
        self.release.wait(10)


class ServerTestCase(FolderTestCase):
    def setUp(self):
        super().setUp()
        for channel in (1, 2):
            Video(channel=channel).save(self.source)
        self.config = os.path.join(self.dest, 'config.json')
        self.app = server.App(self.source, self.config)
        self.app.settings.dest = self.dest
        self.server = server.make_server(self.app)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def address(self, path, **query):
        values = '&'.join(f'{name}={value}' for name, value in {'k': self.app.token, **query}.items())
        return f'http://127.0.0.1:{self.server.server_port}{path}?{values}'

    def get(self, path, **query):
        return urllib.request.urlopen(self.address(path, **query))

    def get_json(self, path, **query):
        with self.get(path, **query) as reply:
            return json.load(reply)

    def post(self, path, data):
        with urllib.request.urlopen(self.address(path), json.dumps(data).encode()) as reply:
            return json.load(reply)

    def assert_refused(self, code, request, *args, **options):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            request(*args, **options)
        with caught.exception as error:
            self.assertEqual(error.code, code)


class ServerTest(ServerTestCase):
    def test_only_the_page_files_are_served_without_the_key(self):
        for path in ('/', '/api/library', '/config.json', '/../config.json', '/index.html'):
            self.assert_refused(403, self.get, path, k='wrong')
        self.assert_refused(404, self.get, '/api/nothing')
        for path in server.STATIC_FILES:
            with self.get(path, k='wrong') as reply:
                self.assertEqual(reply.status, 200)

    def test_segment(self):
        library = self.get_json('/api/library')
        camera = library['slots'][0]['cams']['1']
        query = {'lib': library['key'], 'id': camera['id'], 'epoch': START}
        with self.get('/api/segment', t=START + 5, **query) as reply:
            self.assertEqual(reply.headers['X-Codec'][:5], 'avc1.')
            following, end = reply.headers['X-Next'], reply.headers['X-End']
            self.assertEqual(reply.read(8)[4:], b'ftyp')
        with self.get('/api/segment', off=following, base=end, **query) as reply:
            self.assertEqual((reply.headers['X-Start'], reply.headers['X-Next']), (end, '-1'))
        for wrong in ({'id': 99}, {'id': -1}, {'scale': 99}):
            self.assert_refused(400, self.get, '/api/segment', t=0, **{**query, **wrong})

    def test_sound(self):
        Video(channel=3, audio=True).save(self.source)
        library = self.get_json('/api/library')
        query = {'lib': library['key'], 'id': library['slots'][0]['cams']['3']['id']}
        with self.get('/api/segment', t=START, epoch=START, **query) as reply:
            self.assertEqual(reply.headers['X-Audio'], '1')
        with self.get('/api/audio', t=START + 5, **query) as reply:
            self.assertEqual((float(reply.headers['X-Start']), reply.headers['X-Rate']), (START + 5, '8000'))
            self.assertAlmostEqual(len(reply.read()) / 2 / 8000, 20, delta=.1)
            following, end = reply.headers['X-Next'], float(reply.headers['X-End'])
        with self.get('/api/audio', off=following, base=end, **query) as reply:
            self.assertAlmostEqual(float(reply.headers['X-Start']), end, delta=.1)
            self.assertEqual(reply.headers['X-Next'], '-1')
        query['id'] = library['slots'][0]['cams']['1']['id']
        with self.get('/api/audio', t=START, **query) as reply:
            self.assertEqual((reply.headers['X-Rate'], reply.read()), ('0', b''))

    def test_unreadable_end_is_an_empty_reply(self):
        Video(seconds=40, channel=3, without_headers=(20, 40)).save(self.source)
        library = self.get_json('/api/library')
        camera = next(slot['cams']['3'] for slot in library['slots'] if '3' in slot['cams'])
        query = {'lib': library['key'], 'id': camera['id'], 'epoch': START}
        with self.get('/api/segment', t=START, **query) as reply:
            following = reply.headers['X-Next']
        with self.get('/api/segment', off=following, **query) as reply:
            self.assertEqual(reply.status, 204)

    def test_requests_about_a_closed_folder_are_refused(self):
        old = self.get_json('/api/library')['key']
        self.app.open_folder(self.source)
        self.assert_refused(409, self.get, '/api/segment', lib=old, id=0, t=START, epoch=START)
        self.assert_refused(409, self.post, '/api/estimate', {'lib': old, 'ids': [0], 'format': 'original'})

    def test_window_counts_while_a_folder_is_being_read(self):
        reading, finish = threading.Event(), threading.Event()

        def slow_scan(folder, progress, drive=None):
            reading.set()
            finish.wait(10)
            return FolderLibrary(folder)
        with mock.patch.object(server, 'FolderLibrary', slow_scan):
            scan = threading.Thread(target=self.app.current_library)
            scan.start()
            reading.wait(10)
            self.app.close_after = 0
            with self.get('/api/alive') as reply:
                reply.readline()
                closes = self.app.should_close()
            finish.set()
            scan.join()
        self.assertFalse(closes)

    def test_scan_progress_and_stopping(self):
        states = []

        def slow_scan(folder, progress, drive=None):
            progress(3, 10)
            states.append(self.get_json('/api/scan'))
            self.app.closing = True
            progress(4, 10)
        with mock.patch.object(server, 'FolderLibrary', slow_scan):
            with self.assertRaises(RecordingError):
                self.app.open_folder(self.source)
        self.assertEqual(states, [{'done': 3, 'total': 10}])
        self.assertEqual(self.get_json('/api/scan'), {'done': 0, 'total': 0})

    def test_closes_after_the_window(self):
        self.app.close_after = 0
        self.assertTrue(self.app.should_close())
        self.app.window_opened()
        self.assertFalse(self.app.should_close())
        self.app.window_closed()
        self.assertFalse(self.app.should_close())
        self.app.close_after = 0
        self.assertTrue(self.app.should_close())

    def test_download(self):
        library = self.get_json('/api/library')
        wanted = {'lib': library['key'], 'ids': [0, 1], 'format': 'original'}
        estimate = self.post('/api/estimate', wanted)
        self.assertEqual((estimate['count'], estimate['have']), (2, 0))
        key = self.post('/api/download', wanted)['key']
        while (status := self.get_json('/api/job', key=key))['state'] == 'running':
            time.sleep(.01)
        self.assertEqual((status['state'], status['saved']), ('done', 2))
        self.assert_refused(422, self.post, '/api/download', {**wanted, 'ids': []})
        self.assert_refused(400, self.post, '/api/download', {**wanted, 'format': 'exe'})

    def test_mp4_without_ffmpeg_is_refused_before_starting(self):
        key = self.get_json('/api/library')['key']
        requests = {'/api/estimate': {'lib': key, 'ids': [0], 'format': 'mp4'},
                    '/api/download': {'lib': key, 'ids': [0], 'format': 'mp4'},
                    '/api/export': {'lib': key, 'start': START, 'end': START + 10, 'cams': [1]}}
        with mock.patch('owlback.ffmpeg.find_ffmpeg', return_value=None):
            for path, data in requests.items():
                with self.subTest(path), self.assertRaises(urllib.error.HTTPError) as caught:
                    self.post(path, data)
                with caught.exception as error:
                    self.assertEqual((error.code, json.load(error)['error']['code']), (422, 'ffmpeg_missing'))
        self.assertEqual(self.app.jobs, {})

    def test_one_job_at_a_time(self):
        release, together, results = threading.Event(), threading.Barrier(5), []

        def start():
            together.wait()
            try:
                results.append(self.app.start_job(lambda: SlowJob(release)))
            except RecordingError as e:
                results.append(e)
        threads = [threading.Thread(target=start) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        release.set()
        self.assertEqual(sum(isinstance(result, str) for result in results), 1)

    def test_a_window_opened_later_finds_the_running_job(self):
        self.assertEqual(self.get_json('/api/running'), {})
        release = threading.Event()
        self.addCleanup(release.set)
        key = self.app.start_job(lambda: SlowJob(release))
        running = self.get_json('/api/running')
        self.assertEqual((running['key'], running['kind'], running['state']), (key, 'export', 'running'))
        self.assertGreaterEqual(running['elapsed'], 0)
        release.set()
        self.app.jobs[key].thread.join(10)
        self.assertEqual(self.get_json('/api/running'), {})

    def post_picture(self, data, channel=2):
        url = self.address('/api/snapshot', channel=channel, time=START + 61)
        with urllib.request.urlopen(url, data) as reply:
            return json.load(reply)['path']

    def test_snapshot(self):
        picture = server.PNG_SIGNATURE + b'picture'
        first, second = self.post_picture(picture), self.post_picture(picture)
        self.assertEqual(os.path.basename(first), 'Canal2_20260310_080101.png')
        self.assertEqual(os.path.basename(second), 'Canal2_20260310_080101 (2).png')
        self.assertEqual(read_file(first), picture)
        self.assert_refused(400, self.post_picture, b'GIF89a')
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        self.addCleanup(connection.close)
        connection.putrequest('POST', self.address('/api/snapshot', channel=2, time=START))
        connection.putheader('Content-Length', str(server.MAX_PICTURE + 1))
        connection.endheaders()
        self.assertEqual(connection.getresponse().status, 413)

    def test_missing_folder_is_explained(self):
        app = server.App(os.path.join(self.source, 'missing'), self.config)
        with self.assertRaisesRegex(RecordingError, 'folder_missing'):
            app.current_library()


class SettingsTest(FolderTestCase):
    def test_round_trip_and_defaults(self):
        path = os.path.join(self.dest, 'config.json')
        self.assertTrue(Settings.load(path).dest)
        Settings('a', 'b').save(path)
        self.assertEqual(Settings.load(path), Settings('a', 'b'))
        self.assertEqual(os.listdir(self.dest), ['config.json'])
        for broken in ('{', '[]', '{"folder": 3, "other": 1}'):
            with open(path, 'w') as f:
                f.write(broken)
            self.assertEqual(Settings.load(path).folder, '')

    def test_moved_from_the_project_folder(self):
        """Saved settings are read from where they were until they are saved in the new place."""
        old, new = os.path.join(self.source, 'config.json'), os.path.join(self.dest, 'Owlback', 'config.json')
        Settings('a', 'b').save(old)
        settings = Settings.load(new, old)
        self.assertEqual(settings, Settings('a', 'b'))
        settings.folder = 'c'
        settings.save(new)
        self.assertEqual(Settings.load(new, old).folder, 'c')
        self.assertEqual(Settings.load(old).folder, 'a')

    def test_page_changes(self):
        settings = Settings()
        settings.update({'date_folders': True, 'volume': 0, 'side_width': 10_000, 'language': 'en'})
        self.assertEqual((settings.date_folders, settings.volume, settings.side_width, settings.language),
                         (True, 0.0, 640, 'en'))
        for wrong in ({'folder': 'x'}, {'dest': 'x'}, {'volume': '1'}, {'side_width': True}, {'other': 1}):
            with self.assertRaises(ValueError):
                settings.update({'keep_awake': False, **wrong})
            self.assertTrue(settings.keep_awake)
        settings.update({'language': 'xx'})
        self.assertEqual(settings.language, 'pt-BR')


class KeepAwakeTest(ServerTestCase):
    def flags(self):
        calls = []
        awake = keep_awake.KeepAwake(self.app.awake_flags, calls.append)
        awake.check()
        awake.check()
        return calls

    def test_only_while_working(self):
        self.assertEqual(self.flags(), [])
        release = threading.Event()
        self.addCleanup(release.set)
        self.app.start_job(lambda: SlowJob(release))
        self.assertEqual(self.flags(), [keep_awake.SYSTEM])
        self.post('/api/settings', {'keep_awake': False})
        self.assertEqual(self.flags(), [])

    def test_while_playing_if_chosen(self):
        self.post('/api/playing', {'playing': True})
        self.assertEqual(self.flags(), [])
        self.assertEqual(self.post('/api/settings', {'keep_awake_playing': True})['keep_awake_playing'], True)
        self.assertEqual(self.flags(), [keep_awake.SYSTEM | keep_awake.DISPLAY])
        self.post('/api/playing', {'playing': False})
        self.assertEqual(self.flags(), [])

    def test_settings_are_saved(self):
        self.post('/api/settings', {'side_collapsed': True})
        self.assertTrue(Settings.load(self.config).side_collapsed)
        self.assertEqual(self.get_json('/api/settings')['dest'], self.dest)
        self.assert_refused(400, self.post, '/api/settings', {'folder': 'C:/'})
