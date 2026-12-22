"""Local HTTP server: the page, the video segments and the actions of the interface.

Only this PC can connect, and every request to the API needs the key created
when the server starts.
"""
import json
import os
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from owlback import audio, browser_window, keep_awake, mp4
from owlback.config import CONFIG_FILE, OLD_CONFIG_FILE, WEB_FOLDER, Settings
from owlback.export import DOWNLOAD_FORMATS, Download, Export, save_picture
from owlback.folder_picker import pick_folder
from owlback.formats import dhfs
from owlback.formats.base import SEGMENT_SECONDS, NoVideoError, RecordingError, describe, message
from owlback.library import FolderLibrary
from owlback.tray import Tray

CONTENT_TYPES = {'.html': 'text/html', '.css': 'text/css', '.js': 'text/javascript', '.json': 'application/json'}
MAX_BODY = 1 << 20
MAX_PICTURE = 64 << 20          # a snapshot, as PNG
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
MAX_EXPORT_SECONDS = 24 * 3600
MAX_SCALE = 16
HEARTBEAT = 2                   # seconds
PLAYING_LEASE = 45              # the page tells again while it keeps playing
STARTUP_TIMEOUT, CLOSED_TIMEOUT = 50, 10
OPENING_TIMEOUT = 10            # a window that has not loaded by then is not coming


class StaleLibraryError(RecordingError):
    """The page asked for something from a folder that is no longer open."""


class App:
    """State shared by all requests."""

    def __init__(self, folder=None, config=CONFIG_FILE):
        self.token = secrets.token_urlsafe(24)
        self.config = config
        self.settings = Settings.load(config, OLD_CONFIG_FILE if config == CONFIG_FILE else None)
        if folder:
            self.settings.folder = folder
        self.library = None
        self.scan_lock, self.picker_lock = threading.Lock(), threading.Lock()
        self.scan = 0, 0            # files read and total, while a folder that takes long is being read
        self.jobs, self.jobs_lock = {}, threading.Lock()
        self.windows, self.windows_lock = 0, threading.Lock()
        self.close_after, self.closing, self.quitting = time.monotonic() + STARTUP_TIMEOUT, False, False
        self.opening_until = 0.0    # while a window that was asked for has not loaded yet
        self.tray = None            # only where there is a window to show again
        self.playing_until = 0.0

    # ------------------------------------------------ recordings

    def current_library(self):
        with self.scan_lock:
            if self.library is None:
                if not os.path.isdir(self.settings.folder):
                    raise RecordingError('folder_missing', path=self.settings.folder)
                self.library = self.read_folder(self.settings.folder)
            return self.library

    def read_folder(self, folder, drive=None):
        try:
            return FolderLibrary(folder, self.report_scan, drive)
        finally:
            self.scan = 0, 0

    def report_scan(self, done, total):
        if self.closing:
            raise RecordingError('player_closed')
        self.scan = done, total

    def library_of(self, key):
        library = self.library
        if library is None or library.key != key:
            raise StaleLibraryError('folder_changed')
        return library

    def open_folder(self, folder):
        with self.scan_lock:
            self.library = self.read_folder(folder)
        self.settings.folder = folder
        self.settings.save(self.config)

    def open_card(self):
        """Open the recorder card. With more than one, switch between them."""
        with self.scan_lock:        # one reading at a time, even after two clicks
            cards = dhfs.find_cards()
            if not cards:
                raise RecordingError('no_card')
            current = getattr(self.library, 'drive', None)
            following = (cards.index(current) + 1) % len(cards) if current in cards else 0
            drive = cards[following]
            # an older recorder card holds numbered files, read as a folder
            self.library = dhfs.CardLibrary(drive) if dhfs.is_card(drive) else self.read_folder(drive + '\\', drive)
            return self.library

    def destination(self):
        if not os.path.isdir(self.settings.dest):
            raise RecordingError('destination_missing')
        return self.settings.dest

    # ------------------------------------------------ jobs

    def start_job(self, create):
        """Start the job returned by create(). Only one runs at a time."""
        with self.jobs_lock:
            if self.is_busy():
                raise RecordingError('job_running')
            job, key = create(), secrets.token_hex(6)
            job.check()
            self.jobs[key] = job
            job.start()
        return key

    def running_job(self):
        """The key of the job running, or None."""
        return next((key for key, job in list(self.jobs.items()) if job.is_running()), None)

    def is_busy(self):
        return self.running_job() is not None

    # ------------------------------------------------ preferences

    def change_settings(self, changes):
        self.settings.update(changes)
        self.settings.save(self.config)
        self.update_tray()

    def set_playing(self, playing):
        self.playing_until = time.monotonic() + PLAYING_LEASE if playing else 0.0

    def awake_flags(self):
        """What Windows must keep on now. The screen may turn off during a download."""
        if not self.settings.keep_awake:
            return 0
        if self.settings.keep_awake_playing and time.monotonic() < self.playing_until:
            return keep_awake.SYSTEM | keep_awake.DISPLAY
        return keep_awake.SYSTEM if self.is_busy() else 0

    # ------------------------------------------------ lifetime

    def window_opening(self):
        self.opening_until = time.monotonic() + OPENING_TIMEOUT

    def is_window_opening(self):
        return time.monotonic() < self.opening_until

    def window_opened(self):
        with self.windows_lock:
            self.windows += 1
            self.opening_until = 0.0

    def window_closed(self):
        with self.windows_lock:
            self.windows -= 1
            self.close_after = time.monotonic() + CLOSED_TIMEOUT

    def stays_in_tray(self):
        return self.tray is not None and self.settings.close_to_tray

    def update_tray(self):
        """The icon is there while closing the window leaves Owlback running."""
        if self.stays_in_tray():
            self.tray.show()
        elif self.tray:
            self.tray.hide()

    def quit(self):
        """Close even with a window open, stopping what is running."""
        self.quitting = True
        for job in list(self.jobs.values()):
            job.cancel()

    def should_close(self):
        if self.quitting:
            return not self.is_busy()
        return (not self.windows and time.monotonic() > self.close_after and not self.is_busy()
                and not self.stays_in_tray())


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    app = None

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.route('GET')

    def do_POST(self):
        self.route('POST')

    def route(self, method):
        url = urlparse(self.path)
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        size = int(self.headers.get('Content-Length') or 0)
        if size > (MAX_PICTURE if url.path in RAW_BODY else MAX_BODY):
            self.close_connection = True
            return self.reply_error(413, message('too_large'))
        body = self.rfile.read(size)
        if method == 'GET' and url.path in STATIC_FILES:
            return self.send_file(STATIC_FILES[url.path])
        if not secrets.compare_digest(query.get('k', '').encode(), self.app.token.encode()):
            return self.reply_error(403, message('access_denied'))
        action = ROUTES.get((method, url.path))
        if not action:
            return self.reply_error(404, message('not_found'))
        try:
            if method == 'GET':
                action(self, query)
            else:
                action(self, {**query, 'body': body} if url.path in RAW_BODY else json.loads(body or b'{}'))
        except ConnectionError:
            self.close_connection = True
        except StaleLibraryError as e:
            self.reply_error(409, describe(e))
        except (RecordingError, OSError) as e:
            self.reply_error(422, describe(e))
        except (KeyError, ValueError, IndexError, TypeError) as e:
            self.reply_error(400, message('bad_request', detail=f'{type(e).__name__}: {e}'))

    # ------------------------------------------------ replies

    def reply(self, data, code=200, content_type='application/json', headers=()):
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def reply_json(self, data, code=200):
        self.reply(json.dumps(data, ensure_ascii=False).encode(), code, 'application/json; charset=utf-8')

    def reply_error(self, code, error):
        self.reply_json({'error': error}, code)

    def send_file(self, path):
        with open(path, 'rb') as f:
            self.reply(f.read(), content_type=CONTENT_TYPES[os.path.splitext(path)[1]] + '; charset=utf-8')

    # ------------------------------------------------ GET

    def get_page(self, _):
        self.send_file(os.path.join(WEB_FOLDER, 'index.html'))

    def get_alive(self, _):
        """Connection that stays open for as long as the window exists."""
        self.close_connection = True
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.app.window_opened()
        try:
            while True:
                self.wfile.write(b': ok\n\n')
                self.wfile.flush()
                time.sleep(HEARTBEAT)
        finally:
            self.app.window_closed()

    def get_library(self, _):
        self.reply_json({**self.app.current_library().to_json(), 'dest': self.app.settings.dest})

    def get_settings(self, _):
        self.reply_json(self.app.settings.for_page())

    def get_scan(self, _):
        done, total = self.app.scan
        self.reply_json({'done': done, 'total': total})

    def read_requested(self, query, **options):
        """The segment from a time (t) or, to continue, from the position given by the previous one (off).

        None if nothing else can be read: the recording ends there.
        """
        recording = find_recordings(self.app.library_of(query['lib']), [query['id']])[0]
        with recording.open() as source:
            if 'off' not in query:
                return source.read_at_time(float(query['t']), **options)
            continues_at = float(query['base']) if 'base' in query else None
            try:
                return source.read_segment(int(query['off']), None, continues_at, **options)
            except NoVideoError:
                return None

    def get_segment(self, query):
        """Video, as MP4."""
        epoch, scale = float(query['epoch']), int(query.get('scale', 1))
        if not 1 <= scale <= MAX_SCALE:
            raise ValueError('scale')
        options = {'seconds': 6 * SEGMENT_SECONDS, 'keys_only': True} if scale > 1 else {}
        segment = self.read_requested(query, **options)
        if not segment:
            return self.reply(b'', 204)
        data = mp4.init_segment(segment) + mp4.fragment(segment.frames, segment.end, epoch, scale=scale)
        self.reply(data, content_type='video/mp4', headers=[
            ('X-Start', f'{segment.start:.3f}'), ('X-End', f'{segment.end:.3f}'),
            ('X-Next', str(segment.next_position)), ('X-Gap', '1' if segment.has_gap else '0'),
            ('X-Codec', 'avc1.' + segment.sps[1:4].hex().upper()), ('X-Audio', '1' if segment.has_audio else '0')])

    def get_audio(self, query):
        """Sound, as 16-bit PCM. Its rate is 0 where the recording has none."""
        segment = self.read_requested(query, audio=True)
        if not segment:
            return self.reply(b'', 204)
        chunks = audio.cut(segment.audio, float(query['t'])) if 't' in query else segment.audio
        start, rate, data = audio.join(chunks) or (segment.start, 0, b'')
        self.reply(data, content_type='application/octet-stream', headers=[
            ('X-Start', f'{start:.3f}'), ('X-Rate', str(rate)), ('X-End', f'{segment.end:.3f}'),
            ('X-Next', str(segment.next_position)), ('X-Gap', '1' if segment.has_gap else '0')])

    def get_job(self, query):
        self.reply_json(self.app.jobs[query['key']].status())

    def get_running(self, _):
        """The job running, if any, for a window opened after it started: it follows it too."""
        key = self.app.running_job()
        job = self.app.jobs.get(key)
        self.reply_json({'key': key, 'kind': job.kind, **job.status()} if job else {})

    # ------------------------------------------------ POST

    def post_folder(self, data):
        """Choose the folder with the recordings. An empty path means the user gave up."""
        settings = self.app.settings
        path = self.pick(data['title'], os.path.dirname(settings.folder))
        if path:
            self.app.open_folder(path)
        self.reply_json({'path': path})

    def post_destination(self, data):
        settings = self.app.settings
        path = self.pick(data['title'], settings.dest)
        if path:
            settings.dest = path
            settings.save(self.app.config)
        self.reply_json({'path': path})

    def post_settings(self, data):
        self.app.change_settings(data)
        self.reply_json(self.app.settings.for_page())

    def post_playing(self, data):
        self.app.set_playing(bool(data['playing']))
        self.reply_json({})

    def pick(self, title, start):
        if not self.app.picker_lock.acquire(blocking=False):
            return ''               # the dialog is already open
        try:
            return pick_folder(title, start)
        finally:
            self.app.picker_lock.release()

    def post_card(self, _):
        self.reply_json({'path': self.app.open_card().folder})

    def post_export(self, data):
        start, end = float(data['start']), float(data['end'])
        if not 0 < end - start <= MAX_EXPORT_SECONDS:
            raise RecordingError('export_range')
        library, channels = self.app.library_of(data['lib']), {int(channel) for channel in data['cams']}
        if not channels:
            raise RecordingError('choose_camera')
        cameras = {channel: [r for r in library.recordings if r.channel == channel] for channel in channels}
        self.reply_json({'key': self.app.start_job(
            lambda: Export(cameras, start, end, self.app.destination()))})

    def download(self, data):
        if data['format'] not in DOWNLOAD_FORMATS:
            raise ValueError('format')
        library = self.app.library_of(data['lib'])
        return Download(library, find_recordings(library, data['ids']), data['format'], self.app.destination(),
                        self.app.settings.date_folders)

    def post_estimate(self, data):
        self.reply_json(self.download(data).estimate())

    def post_download(self, data):
        self.reply_json({'key': self.app.start_job(lambda: self.download(data))})

    def post_snapshot(self, data):
        """A PNG made by the page from the video, in the body; channel and time in the address."""
        if not data['body'].startswith(PNG_SIGNATURE):
            raise ValueError('png')
        path = save_picture(data['body'], self.app.destination(), int(data['channel']), float(data['time']))
        self.reply_json({'path': path})

    def post_cancel(self, data):
        self.app.jobs[data['key']].cancel()
        self.reply_json({})


def find_recordings(library, ids):
    ids = {int(i) for i in ids}
    if ids and min(ids) < 0:
        raise ValueError('id')
    return [library.recordings[i] for i in ids]


def find_static_files():
    """{address: path} of everything the page loads. Nothing else is served."""
    files = {}
    for folder, _, names in os.walk(WEB_FOLDER):
        for name in names:
            if os.path.splitext(name)[1] in CONTENT_TYPES and name != 'index.html':
                path = os.path.join(folder, name)
                files['/' + os.path.relpath(path, WEB_FOLDER).replace(os.sep, '/')] = path
    return files


STATIC_FILES = find_static_files()
ROUTES = {
    ('GET', '/'): Handler.get_page,
    ('GET', '/api/alive'): Handler.get_alive,
    ('GET', '/api/library'): Handler.get_library,
    ('GET', '/api/scan'): Handler.get_scan,
    ('GET', '/api/settings'): Handler.get_settings,
    ('GET', '/api/segment'): Handler.get_segment,
    ('GET', '/api/audio'): Handler.get_audio,
    ('GET', '/api/job'): Handler.get_job,
    ('GET', '/api/running'): Handler.get_running,
    ('POST', '/api/folder'): Handler.post_folder,
    ('POST', '/api/destination'): Handler.post_destination,
    ('POST', '/api/settings'): Handler.post_settings,
    ('POST', '/api/playing'): Handler.post_playing,
    ('POST', '/api/card'): Handler.post_card,
    ('POST', '/api/export'): Handler.post_export,
    ('POST', '/api/estimate'): Handler.post_estimate,
    ('POST', '/api/download'): Handler.post_download,
    ('POST', '/api/cancel'): Handler.post_cancel,
    ('POST', '/api/snapshot'): Handler.post_snapshot,
}
RAW_BODY = {'/api/snapshot'}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass                    # window closed in the middle of a transfer


def make_server(app):
    return Server(('127.0.0.1', 0), type('BoundHandler', (Handler,), {'app': app}))


def close_when_unused(app, server):
    """Stop once the window is closed and no job is running, or once quit is chosen in the tray."""
    while not app.should_close():
        time.sleep(HEARTBEAT)
    app.closing = True
    server.shutdown()


def tray_labels(language):
    """The tray's menu (open, quit), in the language of the page."""
    with open(os.path.join(WEB_FOLDER, 'lang', f'{language}.json'), encoding='utf-8') as f:
        texts = json.load(f)
    return texts['tray.open'], texts['tray.quit']


def make_tray(app, open_window):
    """The icon that keeps Owlback running without its window: it shows the window again, or quits."""
    def show_window():
        # a double click asks twice, the second time before the window exists
        if not browser_window.bring_to_front() and not app.is_window_opening():
            open_window()

    def quit_all():
        app.quit()
        browser_window.close_all()

    return Tray(browser_window.ICON, lambda: tray_labels(app.settings.language), show_window, quit_all)


def serve(folder=None, on_ready=print, tray=False):
    """on_ready(address) opens the window. With tray, also whenever the tray is asked for the window."""
    app = App(folder)
    server = make_server(app)

    def open_window():
        app.window_opening()
        loads = folder or app.library is not None       # what was open is shown again
        on_ready(f'http://127.0.0.1:{server.server_port}/?k={app.token}' + ('&load=1' if loads else ''))

    if tray:
        app.tray = make_tray(app, open_window)
        app.update_tray()
    threading.Thread(target=close_when_unused, args=(app, server), daemon=True).start()
    keep_awake.KeepAwake(app.awake_flags).start()
    open_window()
    try:
        server.serve_forever()
    finally:
        if app.tray:
            app.tray.hide()
