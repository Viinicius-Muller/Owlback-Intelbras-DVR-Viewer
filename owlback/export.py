"""Saving recordings: a clip as MP4, or whole recordings as MP4 or in the original format."""
import math
import os
import secrets
import shutil
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from time import monotonic

from owlback import audio
from owlback.ffmpeg import partial_path, require_ffmpeg, save_clips
from owlback.formats.base import NoVideoError, RecordingError, Segment, describe, message
from owlback.timestamps import format_stamp

NOTICEABLE_GAP = 2              # seconds missing before the user is told
RESERVED_SPACE = 256 << 20      # always left free on the disk
DISK_FULL = 64 << 20
COPY_CHUNK = 4 << 20
COMPARED_BYTES = 1 << 16
MP4_SEARCH, MP4_SEARCH_CHUNK = 8 << 20, 1 << 20
MAX_FAILURES_IN_A_ROW = 3
ORIGINAL, MP4 = DOWNLOAD_FORMATS = 'original', 'mp4'
DATE_FOLDER = '%Y-%m-%d'


@dataclass
class Clip:
    """Frames of a segment that are inside the chosen range, and the sound that goes with them."""
    frames: list
    end: float
    segment: Segment
    audio: list

    @property
    def start(self):
        return self.frames[0].time


class ClipReader:
    """Iterates over the clips of the range [start, end] of one camera, across its recordings."""

    def __init__(self, recordings, start=-math.inf, end=math.inf):
        self.recordings = sorted(recordings, key=lambda r: r.start)
        self.start, self.end = start, end
        self.done = start           # everything before this was already read
        self.unreadable = 0         # recordings with no readable video from some point to the end

    def __iter__(self):
        for recording in self.recordings:
            if self.done >= self.end:
                return
            if recording.end > self.done and recording.start < self.end:
                yield from self.read(recording)

    def read(self, recording):
        try:
            with recording.open() as source:
                yield from self.clips(recording, source)
        except NoVideoError:
            self.unreadable += 1    # what was already read is kept

    def clips(self, recording, source):
        wanted = self.done if self.done > recording.start + 1 else None
        position, continues_at = source.locate(wanted) if wanted is not None else 0, None
        while position >= 0:
            segment = source.read_segment(position, wanted, continues_at, audio=True)
            position, continues_at, wanted = segment.next_position, None if segment.has_gap else segment.end, None
            frames = [frame for frame in segment.frames if frame.time < self.end]
            if not frames:
                return
            end = max(min(segment.end, self.end), frames[-1].time + 0.001)
            yield Clip(frames, end, segment, audio.cut(segment.audio, frames[0].time, end))
            self.done = max(self.done, end)
            if segment.end >= self.end:
                return


class Job(ABC):
    """Work done in the background, followed by the page through status().

    kind tells the page which dialog shows it.
    """
    kind = ''

    def __init__(self, folder):
        self.folder = folder
        self.state, self.progress, self.error, self.cancelled = 'running', 0.0, None, False
        self.thread, self.started = threading.Thread(target=self.run, daemon=True), 0.0

    @abstractmethod
    def work(self):
        """Do it, checking self.cancelled often."""

    def check(self):
        """Raise RecordingError if it cannot start."""

    def start(self):
        self.started = monotonic()
        self.thread.start()

    def is_running(self):
        return self.thread.is_alive()

    def cancel(self):
        self.cancelled = True

    def run(self):
        try:
            self.work()
            self.state = 'cancelled' if self.cancelled else 'done'
        except Exception as e:
            self.error, self.state = describe(e), 'error'

    def status(self):
        """elapsed, in seconds, is the same for every window that follows the job, even one opened late."""
        return {'state': self.state, 'progress': self.progress, 'error': self.error,
                'elapsed': monotonic() - self.started}


class Export(Job):
    """Save the range [start, end] as one MP4 for each camera."""
    kind = 'export'

    def __init__(self, cameras, start, end, folder):
        super().__init__(folder)
        self.cameras, self.start_time, self.end_time = cameras, start, end     # channel -> recordings
        self.outputs, self.warnings = [], []

    def status(self):
        return {**super().status(), 'start': self.start_time, 'end': self.end_time, 'outputs': self.outputs,
                'warnings': self.warnings}

    def check(self):
        require_ffmpeg()

    def work(self):
        for i, channel in enumerate(sorted(self.cameras)):
            if self.cancelled:
                return
            self.export_camera(channel, i)
        if self.cancelled:
            return
        if not self.outputs:
            raise RecordingError('no_recording_in_range')
        self.progress = 1.0

    def free_path(self, channel):
        base = os.path.join(self.folder, f"Canal{channel}_{format_stamp(self.start_time, '%Y%m%d_%H%M%S')}"
                                         f"_a_{format_stamp(self.end_time, '%Y%m%d_%H%M%S')}")
        return next(path for path in numbered_paths(base, '.mp4') if not os.path.exists(path))

    def export_camera(self, channel, index):
        clips, written, files = ClipReader(self.cameras[channel], self.start_time, self.end_time), 0.0, 0

        def keep(partial):
            nonlocal files
            final = self.free_path(channel)
            os.rename(partial, final)       # on Windows this fails if the target exists
            self.outputs.append(final)
            files += 1

        def advance(clip):
            nonlocal written
            written += clip.end - max(clip.start, self.start_time)
            part = (clip.end - self.start_time) / (self.end_time - self.start_time)
            self.progress = (index + min(1, max(0, part))) / len(self.cameras)
        try:
            save_clips(clips, lambda: os.path.splitext(self.free_path(channel))[0], keep, advance,
                       lambda: self.cancelled)
        except OSError as e:
            raise RecordingError('export_failed', folder=self.folder, reason=describe(e))
        if not self.cancelled:
            self.warn(channel, files, self.end_time - self.start_time - written, clips.unreadable)

    def warn(self, channel, files, missing, unreadable):
        if unreadable:
            self.warnings.append(message('camera_unreadable_part', camera=channel))
        if not files:
            self.warnings.append(message('camera_without_recording', camera=channel))
            return
        if files > 1:
            self.warnings.append(message('camera_resolution_changes', camera=channel, files=files))
        if missing > NOTICEABLE_GAP:
            self.warnings.append(message('camera_time_missing', camera=channel, seconds=round(missing)))


def numbered_paths(base, extension):
    """base.ext, base (2).ext, base (3).ext..."""
    yield base + extension
    n = 2
    while True:
        yield f'{base} ({n}){extension}'
        n += 1


def save_picture(data, folder, channel, time):
    """Save a snapshot without overwriting anything. Returns its path."""
    base = os.path.join(folder, f"Canal{channel}_{format_stamp(time, '%Y%m%d_%H%M%S')}")
    for path in numbered_paths(base, '.png'):
        try:
            f = open(path, 'xb')
        except FileExistsError:
            continue
        try:
            with f:
                f.write(data)
        except OSError:
            os.remove(path)         # nothing half written stays
            raise
        return path


def contains_near_start(f, data):
    """Is `data` in the first megabytes of the file?"""
    read = b''
    while len(read) < MP4_SEARCH:
        chunk = f.read(MP4_SEARCH_CHUNK)
        if not chunk:
            return False
        overlap = max(0, len(read) - len(data))
        read += chunk
        if read.find(data, overlap) >= 0:
            return True
    return False


@dataclass
class DownloadItem:
    recording: object
    path: str
    size: int


class Download(Job):
    """Save whole recordings, as MP4 or as they are (identical copies)."""
    kind = 'download'

    def __init__(self, library, recordings, file_format, folder, date_folders=False):
        super().__init__(folder)
        self.library, self.is_copy, self.date_folders = library, file_format == ORIGINAL, date_folders
        self.items, taken = [], set()
        if self.is_copy:
            recordings = dict.fromkeys(original for r in recordings for original in r.originals())
        for recording in sorted(recordings, key=lambda r: (r.start, r.channel)):
            path = self.choose_path(recording, taken)
            taken.add(path.lower())
            self.items.append(DownloadItem(recording, path, recording.size))
        self.pending = [item for item in self.items if not os.path.exists(item.path)]
        self.skipped = len(self.items) - len(self.pending)
        self.total_bytes = sum(item.size for item in self.pending)
        self.bytes = self.processed = self.saved = self.with_gaps = 0
        self.failures, self.folders = [], []

    # ------------------------------------------------ where each recording goes

    def choose_path(self, recording, taken):
        name = self.library.base_name(recording)
        if self.is_copy and recording.file_name:
            name = os.path.splitext(recording.file_name)[0]
        flat, dated = name, os.path.join(format_stamp(recording.start, DATE_FOLDER), name)
        chosen, other = (dated, flat) if self.date_folders else (flat, dated)
        path = self.first_path_for(recording, chosen, taken)
        if not os.path.exists(path):
            # downloaded before with the other choice, or by an older version
            for former in [other, *self.library.former_paths(recording, name)]:
                old = self.first_path_for(recording, former, taken)
                if os.path.exists(old):
                    return old
        return path

    def first_path_for(self, recording, name, taken):
        """First path that is free or already holds this recording. name is relative to the destination."""
        extension = recording.extension if self.is_copy else '.mp4'
        return next(path for path in numbered_paths(os.path.join(self.folder, name), extension)
                    if path.lower() not in taken and (not os.path.exists(path) or self.is_same(recording, path)))

    def is_same(self, recording, path):
        """Different vehicles produce the same names, so compare the beginning of the video."""
        info, known = os.stat(path), self.library.known_copies
        if self.is_copy and recording.file_name and info.st_size != recording.size:
            return False
        key = recording, path, info.st_mtime_ns, info.st_size
        if key not in known:
            known[key] = self.starts_the_same(recording, path)
        return known[key]

    def starts_the_same(self, recording, path):
        with recording.open() as source, open(path, 'rb') as existing:
            if self.is_copy:
                return source.read_at(0, COMPARED_BYTES) == existing.read(COMPARED_BYTES)
            return contains_near_start(existing, source.read_segment(0, seconds=1).frames[0].data)

    # ------------------------------------------------ before starting

    def estimate(self):
        """Also tells, before the user tries, that MP4 needs ffmpeg."""
        if not self.is_copy:
            require_ffmpeg()
        return {'count': len(self.items), 'have': self.skipped, 'bytes': self.total_bytes,
                'free': max(0, shutil.disk_usage(self.folder).free - RESERVED_SPACE)}

    def check(self):
        if not self.items:
            raise RecordingError('choose_day_and_camera')
        if self.is_copy and self.is_inside_library():
            raise RecordingError('destination_inside_folder')
        free = self.estimate()['free']
        if self.total_bytes > free:
            raise RecordingError('does_not_fit', needed_size=self.total_bytes, free_size=free)

    def is_inside_library(self):
        if not os.path.isdir(self.library.folder):
            return False
        library = os.path.join(os.path.realpath(self.library.folder), '').lower()
        return any(os.path.realpath(item.path).lower().startswith(library) for item in self.items)

    # ------------------------------------------------ saving

    def status(self):
        return {**super().status(), 'count': self.processed, 'todo': len(self.pending), 'skipped': self.skipped,
                'saved': self.saved, 'bytes': min(self.bytes, self.total_bytes), 'total': self.total_bytes,
                'failed': self.failures, 'folders': self.folders, 'holes': self.with_gaps}

    def work(self):
        failures_in_a_row = 0
        for item in self.pending:
            start = self.bytes
            try:
                self.save(item)
                failures_in_a_row = 0
            except (RecordingError, OSError) as e:
                self.failures.append(message('file_failed', name=os.path.basename(item.path), reason=describe(e)))
                if self.is_disk_full():
                    raise RecordingError('disk_full')
                was_io = any(isinstance(error, OSError) for error in (e, e.__cause__, e.__context__))
                failures_in_a_row = failures_in_a_row + 1 if was_io else 0
                if failures_in_a_row == MAX_FAILURES_IN_A_ROW:
                    raise RecordingError('three_failures')
            if self.cancelled:
                return
            self.processed += 1
            self.advance(start + item.size)

    def save(self, item):
        folder = os.path.dirname(item.path)
        os.makedirs(folder, exist_ok=True)
        (self.copy if self.is_copy else self.convert)(item)
        if self.cancelled:
            return
        self.saved += 1
        if folder not in self.folders:
            self.folders.append(folder)

    def is_disk_full(self):
        try:
            return shutil.disk_usage(self.folder).free < DISK_FULL
        except OSError:
            return False

    def advance(self, done):
        self.bytes = done
        self.progress = min(1, done / (self.total_bytes or 1))

    def copy(self, item):
        partial, before, copied = partial_path(item.path), self.bytes, 0
        try:
            with item.recording.open() as source, open(partial, 'xb') as out:
                while not self.cancelled:
                    data = source.stream.read(min(COPY_CHUNK, source.size - copied))
                    if not data:
                        break
                    out.write(data)
                    copied += len(data)
                    self.advance(before + copied)
            if self.cancelled:
                return
            if copied != source.size:
                raise RecordingError('read_ended_early') from OSError()
            os.rename(partial, item.path)
        finally:
            if os.path.exists(partial):
                os.remove(partial)

    def convert(self, item):
        recording, before = item.recording, self.bytes
        clips, partials = ClipReader([recording]), []
        first = last = None
        written = 0.0

        def advance(clip):
            nonlocal first, last, written
            first, last = clip.start if first is None else first, clip.end
            written += clip.end - clip.start
            part = (clip.end - recording.start) / (recording.end - recording.start)
            self.advance(before + item.size * min(1, max(0, part)))
        try:
            save_clips(clips, lambda: os.path.splitext(item.path)[0], partials.append, advance,
                       lambda: self.cancelled)
            if self.cancelled:
                return
            if not partials:
                raise RecordingError('no_readable_video')
            rename_parts(partials, item.path)
            self.with_gaps += bool(clips.unreadable or last - first - written > NOTICEABLE_GAP)
        finally:
            for partial in partials:
                if os.path.exists(partial):
                    os.remove(partial)


def rename_parts(partials, path):
    """Give the final names. The main one goes last: it only exists if everything finished."""
    base, extension = os.path.splitext(path)
    for number in range(len(partials), 1, -1):
        name = f'{base}_parte{number}{extension}'
        if os.path.exists(name):
            name = f'{base}_parte{number}_{secrets.token_hex(2)}{extension}'
        os.rename(partials[number - 1], name)
    os.rename(partials[0], path)
