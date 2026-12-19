"""Recordings of one camera over one clock hour, made by joining and cutting videos.

Some recorders save a whole day in one video, or a few seconds per event. Cut by
the hour, all cameras line up and play together.
"""
from dataclasses import dataclass, field
from itertools import accumulate
from typing import NamedTuple

from owlback.formats.base import FrameSource, Recording
from owlback.formats.extents import cut_extents, open_source, total_length

JOIN_TOLERANCE = 5              # seconds between pieces that count as continuous
HOUR = 3600


@dataclass(eq=False)
class Video(Recording):
    """One continuous video of the recorder, possibly spread over the disk."""
    extents: list
    source_class: type[FrameSource]

    @property
    def size(self):
        return total_length(self.extents)

    @property
    def location(self):
        return self.extents[0].path

    def open(self):
        return open_source(self.source_class, self.extents)

    def trim(self):
        """Leave out what does not belong to the video, if that was not done before."""


class Piece(NamedTuple):
    """Part of a video used in a recording."""
    start: int
    end: int
    video: Video

    def size(self):
        return self.video.size * min(1, (self.end - self.start) / (self.video.end - self.video.start))

    def extents(self):
        """Where the piece is, cut at key frames."""
        video = self.video
        video.trim()
        if self.start <= video.start and self.end >= video.end:
            return video.extents
        with video.open() as source:
            low = first_key_from(source, self.start) if self.start > video.start else 0
            high = first_key_from(source, self.end) if self.end < video.end else source.size
        return cut_extents(video.extents, low, high)


@dataclass(eq=False)
class HourRecording(Recording):
    pieces: list
    group: tuple = ()           # the same for all cameras of the recorder in this hour
    extents: list = field(default=None, init=False)     # of each piece, once they are known

    @property
    def size(self):
        """Estimate from the duration, without reading the videos."""
        return round(sum(piece.size() for piece in self.pieces))

    @property
    def location(self):
        return self.pieces[0].video.location

    @property
    def extension(self):
        return self.pieces[0].video.extension

    def originals(self):
        """The whole files, or only this hour when the videos are not files."""
        videos = [piece.video for piece in self.pieces]
        return videos if all(video.file_name for video in videos) else [self]

    def open(self):
        if self.extents is None:
            self.extents = [piece.extents() for piece in self.pieces]
        source = open_source(self.pieces[0].video.source_class, [e for own in self.extents for e in own])
        source.joins = list(accumulate(total_length(own) for own in self.extents[:-1]))
        return source


def first_key_from(source, time):
    """Position of the first key frame at or after this time."""
    key = source.find_key(source.locate(time))
    while key and key.date < time:
        key = source.find_key(key.position + 1)
    return key.position if key else source.size


def uncovered(pieces, start, end):
    """Parts (start, end) of a period that no piece covers."""
    parts, is_alone = [], True
    for piece in sorted(pieces, key=lambda p: p.start):
        if piece.end <= start or piece.start >= end:
            continue
        is_alone = False
        if piece.start - start > JOIN_TOLERANCE:
            parts.append((start, piece.start))
        start = max(start, piece.end)
    if end - start > JOIN_TOLERANCE or is_alone:
        parts.append((start, end))
    return parts


def without_overlaps(videos):
    """Pieces that cover the whole time of one camera only once."""
    pieces = []
    for video in sorted(videos, key=lambda v: v.start):
        for start, end in uncovered(pieces, video.start, video.end):
            # small leftovers at the joins go to the whole recording
            start = video.start if start - video.start <= JOIN_TOLERANCE else start
            end = video.end if video.end - end <= JOIN_TOLERANCE else end
            pieces.append(Piece(start, end, video))
    return sorted(pieces, key=lambda p: p.start)


def split_by_hour(pieces):
    """{clock hour: pieces}"""
    hours = {}
    for start, end, video in pieces:
        while start < end:
            hour = start // HOUR
            limit = (hour + 1) * HOUR
            limit = end if end - limit <= JOIN_TOLERANCE else limit
            hours.setdefault(hour, []).append(Piece(start, limit, video))
            start = limit
    return hours


def join_by_hour(videos, group=(), recording_class=HourRecording):
    """One recording for each camera and clock hour."""
    cameras = {}
    for video in videos:
        cameras.setdefault(video.channel, []).append(video)
    return [recording_class(channel, pieces[0].start, max(p.end for p in pieces), pieces, (*group, hour))
            for channel, own in cameras.items()
            for hour, pieces in split_by_hour(without_overlaps(own)).items()]
