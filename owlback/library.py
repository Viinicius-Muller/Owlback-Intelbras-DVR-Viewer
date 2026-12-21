"""The recordings of a folder, grouped by time."""
import os
import re
import secrets
from abc import ABC, abstractmethod
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from owlback.formats import block_volume, dhav, h264_file
from owlback.formats.base import message
from owlback.formats.hourly import Video, join_by_hour
from owlback.index_cache import FolderIndex
from owlback.timestamps import DAY, format_stamp

PLATE = re.compile(r'(?<![A-Z0-9])[A-Z]{3}-?\d[A-Z0-9]\d{2}(?![A-Z0-9])', re.I)
RECORDER_EXTENSIONS = {dhav.EXTENSION, h264_file.EXTENSION}
COMMON_EXTENSIONS = {'.mp4', '.avi', '.mkv', '.mov'}
# why a file is not used, and its message in web/lang
COMMON, EMPTY, UNKNOWN, UNREADABLE = 'common_videos', 'empty_files', 'unknown_files', 'unreadable_files'
MAX_LISTED = 300                # unsupported files sent to the page, for each reason
RECENT_SLOTS = 12
MAX_OVERLAP = 60                # seconds that a recorder repeats between one video and the next


@dataclass
class Slot:
    """Cameras that recorded at the same time."""
    start: float
    end: float
    cameras: dict               # channel -> Recording

    def fits(self, recording):
        """Is this camera missing here, and does it cover more than half of the same period?"""
        overlap = min(self.end, recording.end) - max(self.start, recording.start)
        longest = max(self.end - self.start, recording.end - recording.start)
        return recording.channel not in self.cameras and overlap > longest / 2

    def add(self, recording):
        self.cameras[recording.channel] = recording
        self.start, self.end = min(self.start, recording.start), max(self.end, recording.end)

    def to_json(self):
        return {'start': self.start, 'end': self.end,
                'cams': {channel: {'id': r.id, 'start': r.start, 'end': r.end}
                         for channel, r in sorted(self.cameras.items())}}


class Library(ABC):
    """Recordings in order; the id of each one is its position in the list."""

    def __init__(self, folder):
        self.folder = folder
        self.key = secrets.token_hex(6)     # ids only make sense together with it
        self.recordings = []
        self.unsupported = defaultdict(list)    # (reason, extension) -> relative paths
        self.known_copies = {}      # used by downloads: is this file a copy of that recording?

    def number(self, order):
        self.recordings.sort(key=order)
        for i, recording in enumerate(self.recordings):
            recording.id = i

    @abstractmethod
    def base_name(self, recording):
        """File name for a download, without extension."""

    @abstractmethod
    def former_paths(self, recording, name):
        """Where older versions saved it, relative to the destination."""

    def slots(self):
        groups, slots = {}, []
        for recording in self.recordings:
            if recording.group is not None:
                slot = groups.get(recording.group)
            else:
                slot = next((s for s in reversed(slots[-RECENT_SLOTS:]) if s.fits(recording)), None)
            if slot:
                slot.add(recording)
                continue
            slot = Slot(recording.start, recording.end, {recording.channel: recording})
            if recording.group is not None:
                groups[recording.group] = slot
            else:
                slots.append(slot)
        return sorted([*slots, *groups.values()], key=lambda s: s.start)

    def to_json(self):
        return {'key': self.key, 'folder': self.folder, 'total': len(self.recordings),
                'channels': sorted({r.channel for r in self.recordings}),
                'originals': sorted({r.extension.lower() for r in self.recordings}),
                'unsupported': [{'reason': message(reason, extension=extension), 'count': len(paths),
                                 'paths': sorted(paths)[:MAX_LISTED]}
                                for (reason, extension), paths in sorted(self.unsupported.items())],
                'slots': [slot.to_json() for slot in self.slots()]}


class FolderLibrary(Library):
    def __init__(self, folder, progress=lambda done, total: None, drive=None):
        super().__init__(folder)
        self.drive = drive          # the recorder card that holds the folder, if any
        self.videos = defaultdict(list)         # recorder -> videos to be joined by hour
        numbered, others = self.sort_files()
        self.add_others(others)
        for own_folder, paths in numbered.items():
            self.videos[own_folder, 'numbered'] = self.read_numbered(own_folder, sorted(paths), progress)
        for recorder, own in self.videos.items():
            for i, compatible in enumerate(split_conflicts(own)):
                self.recordings += join_by_hour(compatible, (recorder, i))
        self.number(lambda r: (r.start, r.channel, r.location))

    def sort_files(self):
        """({folder: numbered files}, [(path, size)] of those that have to be identified)"""
        numbered, others = defaultdict(list), []
        for path, size in walk_files(self.folder):
            name = os.path.basename(path)
            extension = os.path.splitext(name)[1].lower()
            if extension in COMMON_EXTENSIONS:
                self.reject(path, COMMON)
            elif extension not in RECORDER_EXTENSIONS and not block_volume.is_numbered(name, size):
                continue            # 0001, 0002... without extension are the files of a recorder card
            elif not size:
                self.reject(path, EMPTY)
            elif description := dhav.describe_name(name):
                self.recordings.append(dhav.DavFile(*description, path, size))
            elif block_volume.is_numbered(name, size):
                numbered[os.path.dirname(path)].append(path)
            else:
                others.append((path, size))
        return numbered, others

    def add_others(self, files):
        with ThreadPoolExecutor(8) as pool:
            for (path, _), found in zip(files, pool.map(identify, files)):
                if isinstance(found, str):
                    self.reject(path, found)
                elif isinstance(found, Video):
                    self.videos[h264_file.recorder_folder(path)].append(found)
                else:
                    self.recordings.append(found)

    def read_numbered(self, folder, paths, progress):
        index = block_volume.find_index(paths)
        saved = FolderIndex(folder, paths, index and index.digest())
        rows = saved.load()
        if rows is not None:
            return block_volume.from_rows(rows, paths)
        videos, unreadable = block_volume.read_videos(paths, progress, index)
        for path in unreadable:
            self.reject(path, UNREADABLE)
        if not videos:
            for path in set(paths) - set(unreadable):
                self.reject(path, UNKNOWN)
        elif not unreadable:
            saved.save(block_volume.to_rows(videos, paths))
        return videos

    def to_json(self):
        return {**super().to_json(), 'card': self.drive} if self.drive else super().to_json()

    def reject(self, path, reason):
        extension = os.path.splitext(path)[1].lower() if reason == UNKNOWN else ''
        self.unsupported[reason, extension].append(os.path.relpath(path, self.folder))

    def vehicle(self, recording):
        """The plate found in the folder names, or the name of the open folder."""
        plates = PLATE.findall(os.path.dirname(recording.location))
        # file names are the same in every language
        return plates[-1].upper() if plates else os.path.basename(self.folder.rstrip('\\/')) or 'Gravações'

    def base_name(self, recording):
        standard = dhav.STANDARD_NAME.match(recording.file_name)
        middle = standard[2] if standard else self.vehicle(recording).replace('_', '-')
        return '_'.join(filter(None, [f'Canal{recording.channel}', middle,
                                      format_stamp(recording.start), format_stamp(recording.end)]))

    def former_paths(self, recording, name):
        return [os.path.join(self.vehicle(recording), format_stamp(recording.start, DAY), name)]


def identify(file):
    """The DavFile or H264File, or the reason why the file cannot be used."""
    path, size = file
    try:
        if video := h264_file.find_by_name(path, size):
            return video
        if description := dhav.describe_content(path):
            return dhav.DavFile(*description, path, size)
        return h264_file.find_by_content(path, size) or UNKNOWN
    except OSError:
        return UNREADABLE


def split_conflicts(videos):
    """Lists in which every camera has a single video at a time.

    The same camera twice means a copy, or files of another recorder in the same
    folder. Each list is shown on its own, so nothing is hidden.
    """
    lists = []                  # [(videos, {channel: end of its last one})]
    for video in sorted(videos, key=lambda v: (v.start, v.channel, v.location)):
        for own, ends in lists:
            if min(video.end, ends.get(video.channel, video.start)) - video.start <= MAX_OVERLAP:
                break
        else:
            own, ends = [], {}
            lists.append((own, ends))
        own.append(video)
        ends[video.channel] = max(video.end, ends.get(video.channel, video.end))
    return [own for own, _ in lists]


def walk_files(folder):
    """(path, size) of every file below the folder. On Windows the listing already has the sizes."""
    pending = [folder]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    if entry.is_dir():
                        if not entry.is_junction() and not entry.is_symlink():
                            pending.append(entry.path)
                    else:
                        yield entry.path, entry.stat().st_size or current_size(entry.path)
        except OSError:
            continue            # no permission, or the disk was removed


def current_size(path):
    """The listing may still say 0 for a file that was just written."""
    try:
        return os.path.getsize(path)
    except OSError:
        return 0
