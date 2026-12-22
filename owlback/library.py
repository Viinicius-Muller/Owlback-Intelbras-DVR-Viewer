"""The recordings of a folder, grouped by time."""
import ctypes
import os
import re
import secrets
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass

from owlback.formats import block_volume, dhav, fat32, h264_file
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
DRIVE_REMOVABLE = 2
NUMBERED_STAGES = 2
IDENTIFY_THREADS = 8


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


class Stages:
    """One progress for work done in stages, each an equal part of it: the total never goes back.

    A stage starts when the count of what is done starts again. One more than
    expected is shown as finished.
    """

    def __init__(self, progress, count):
        self.progress, self.count = progress, max(1, count)
        self.stage, self.last = -1, None

    def __call__(self, done, total):
        if self.last is None or done <= self.last:
            self.stage += 1
        self.last = done
        if self.stage < self.count:
            self.progress(self.stage * total + done, self.count * total)
        else:
            self.progress(1, 1)


class FolderLibrary(Library):
    def __init__(self, folder, progress=lambda done, total: None, drive=None):
        super().__init__(folder)
        self.drive = drive          # the recorder card that holds the folder, if any
        self.videos = defaultdict(list)         # recorder -> videos to be joined by hour
        numbered, others = self.sort_files()
        # files read one by one; for each folder of numbered files, its headers, then its recordings
        progress = Stages(progress, bool(others) + NUMBERED_STAGES * len(numbered))
        self.add_others(others, progress)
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

    def add_others(self, files, progress):
        with block_volume.reading_pool(IDENTIFY_THREADS) as pool:
            for done, ((path, _), found) in enumerate(zip(files, pool.map(identify, files)), 1):
                progress(done, len(files))
                if isinstance(found, str):
                    self.reject(path, found)
                elif isinstance(found, Video):
                    self.videos[h264_file.recorder_folder(path)].append(found)
                else:
                    self.recordings.append(found)

    def read_numbered(self, folder, paths, progress):
        drive = self.drive or card_drive(folder)
        locate = card_reader(drive, paths) if drive else block_volume.same_place
        index = block_volume.find_index(paths)
        # On a card, what the index leaves out is read every time: the recorder may have written
        # there, and it never changes the dates of its files. Elsewhere it would take too long.
        survey = block_volume.survey(index, progress, locate) if index and drive else None
        saved = saved_index(folder, paths, index, survey, drive)
        rows = saved and saved.load()
        if rows is not None:
            return block_volume.from_rows(rows, paths)
        if index and not drive:
            survey = block_volume.survey(index, progress, locate)
        videos, unreadable = block_volume.read_videos(paths, progress, survey, locate)
        for path in unreadable:
            self.reject(path, UNREADABLE)
        if not videos:
            for path in set(paths) - set(unreadable):
                self.reject(path, UNKNOWN)
        elif saved and not unreadable:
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


def card_drive(folder):
    """The drive, such as 'E:', when the folder is the whole of a removable one, as a recorder card is."""
    drive, rest = os.path.splitdrive(os.path.abspath(folder))
    whole = drive and rest in ('\\', '/')
    return drive if whole and ctypes.windll.kernel32.GetDriveTypeW(drive + '\\') == DRIVE_REMOVABLE else None


def card_reader(drive, paths):
    """Where to read the numbered files of a card: its device, as Windows takes long to open each file."""
    card = fat32.read_card(drive)
    return card.locate if card and card.agrees(block_volume.check_places(paths)) else block_volume.same_place


def saved_index(folder, paths, index, survey, on_card):
    """The FolderIndex of numbered files, or None if nothing would show that it is out of date.

    On a card, only the survey sees what the recorder wrote: it changes neither the
    dates of the files nor, outside the blocks it lists, its index.
    """
    if survey:
        return FolderIndex(folder, paths, survey.digest)
    return None if on_card else FolderIndex(folder, paths, index and index.digest())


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
