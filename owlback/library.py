"""The recordings of a folder, grouped by time."""
import os
import re
import secrets
from abc import ABC, abstractmethod
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from owlback.formats import dhav
from owlback.timestamps import DAY, format_stamp

PLATE = re.compile(r'(?<![A-Z0-9])[A-Z]{3}-?\d[A-Z0-9]\d{2}(?![A-Z0-9])', re.I)
UNSUPPORTED_EXTENSIONS = {'.264': 'Arquivos .264 ainda não são suportados'}
EMPTY = 'Arquivos vazios (0 bytes)'
UNKNOWN = 'Arquivos .dav em um formato não suportado'
UNREADABLE = 'Arquivos que não puderam ser lidos'
MAX_LISTED = 300                # unsupported files sent to the page, for each reason
RECENT_SLOTS = 12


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

    copies_are_files = True     # each recording is a file that can be copied with its own name

    def __init__(self, folder):
        self.folder = folder
        self.key = secrets.token_hex(6)     # ids only make sense together with it
        self.recordings = []
        self.unsupported = defaultdict(list)    # reason -> relative paths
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
        slots = []
        for recording in self.recordings:
            slot = next((s for s in reversed(slots[-RECENT_SLOTS:]) if s.fits(recording)), None)
            if slot:
                slot.add(recording)
            else:
                slots.append(Slot(recording.start, recording.end, {recording.channel: recording}))
        return sorted(slots, key=lambda s: s.start)

    def to_json(self):
        return {'key': self.key, 'folder': self.folder, 'total': len(self.recordings),
                'channels': sorted({r.channel for r in self.recordings}),
                'unsupported': [{'reason': reason, 'count': len(paths), 'paths': sorted(paths)[:MAX_LISTED]}
                                for reason, paths in sorted(self.unsupported.items())],
                'slots': [slot.to_json() for slot in self.slots()]}


class FolderLibrary(Library):
    def __init__(self, folder):
        super().__init__(folder)
        other_names = []
        for path, size in walk_files(folder):
            name = os.path.basename(path)
            extension = os.path.splitext(name)[1].lower()
            if extension in UNSUPPORTED_EXTENSIONS:
                self.reject(path, UNSUPPORTED_EXTENSIONS[extension])
            elif extension != dhav.EXTENSION:
                continue
            elif not size:
                self.reject(path, EMPTY)
            elif description := dhav.describe_name(name):
                self.recordings.append(dhav.DavFile(*description, path, size))
            else:
                other_names.append((path, size))
        self.add_by_content(other_names)
        self.number(lambda r: (r.start, r.channel, r.path))

    def add_by_content(self, files):
        with ThreadPoolExecutor(8) as pool:
            for (path, size), found in zip(files, pool.map(describe_or_reason, files)):
                if isinstance(found, str):
                    self.reject(path, found)
                else:
                    self.recordings.append(dhav.DavFile(*found, path, size))

    def reject(self, path, reason):
        self.unsupported[reason].append(os.path.relpath(path, self.folder))

    def vehicle(self, recording):
        """The plate found in the folder names, or the name of the open folder."""
        plates = PLATE.findall(os.path.dirname(recording.path))
        return plates[-1].upper() if plates else os.path.basename(self.folder.rstrip('\\/')) or 'Gravações'

    def base_name(self, recording):
        standard = dhav.STANDARD_NAME.match(os.path.basename(recording.path))
        middle = standard[2] if standard else self.vehicle(recording).replace('_', '-')
        return '_'.join(filter(None, [f'Canal{recording.channel}', middle,
                                      format_stamp(recording.start), format_stamp(recording.end)]))

    def former_paths(self, recording, name):
        return [os.path.join(self.vehicle(recording), format_stamp(recording.start, DAY), name)]


def describe_or_reason(file):
    """(channel, start, end), or the reason why the file cannot be used."""
    try:
        return dhav.describe_content(file[0]) or UNKNOWN
    except OSError:
        return UNREADABLE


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
