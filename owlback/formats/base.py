"""What every recording format has in common.

A format only explains how to find and read its frames (FrameSource). Seeking,
timing and splitting into segments are the same for all of them.
"""
from abc import ABC, abstractmethod
from bisect import bisect_right
from dataclasses import dataclass, field

from owlback import h264
from owlback.audio import AudioChunk

SEGMENT_SECONDS = 20.0
MAX_SEGMENT_BYTES = 48 << 20
GAP_SECONDS = 2.0               # clock jump that counts as a hole in the recording
MAX_AUDIO_OFFSET = 1.0          # seconds between a sound frame and the picture before it
LATE_SOUND = 0.25               # sound frames are saved up to this late, after the next picture
LAST_FRAME_SECONDS = 0.1        # duration given to a frame with nothing after it
SEARCH_CHUNK = 256 << 10
SPS_SEARCH_BYTES = 512          # the SPS is at the very beginning of a key frame


class RecordingError(Exception):
    """A problem to show to the user: the code of its message in web/lang, and the values the message shows."""

    def __init__(self, code, **values):
        super().__init__(code)
        self.code, self.values = code, values

    def __str__(self):
        return f'{self.code} {self.values}' if self.values else self.code


class NoVideoError(RecordingError):
    """There is nothing to play from this point to the end."""


class H265Error(RecordingError):
    def __init__(self):
        super().__init__('h265')


def message(code, **values):
    """Text for the page to translate. Values may be messages too."""
    return {'code': code, 'values': values}


def describe(error):
    """Any exception as a message."""
    if isinstance(error, RecordingError):
        return message(error.code, **error.values)
    if isinstance(error, OSError):
        return message('system_error', detail=error.strerror or str(error))
    return message('unexpected_error', detail=f'{type(error).__name__}: {error}')


@dataclass(eq=False)
class Recording(ABC):
    """One camera over one continuous period."""
    channel: int
    start: float
    end: float
    id: int = field(default=-1, init=False)

    file_name = ''              # when it is a whole file, which is copied with its own name
    extension = '.dav'          # of a copy in the original format
    group = None                # the same for recordings that play together, when the format knows it

    @property
    @abstractmethod
    def size(self):
        """Size in bytes, which may be an estimate."""

    @property
    @abstractmethod
    def location(self):
        """Path of a file that holds at least part of it."""

    def originals(self):
        """What to save to have the original video: itself, or the files it was made from."""
        return [self]

    @abstractmethod
    def open(self):
        """The FrameSource to read it, to be used in a `with`."""


@dataclass(slots=True)
class Frame:
    """Position and times of a frame in the file."""
    position: int
    end: int                    # position of the next frame
    payload_position: int
    payload_size: int
    is_video: bool
    is_key: bool
    date: int                   # whole seconds
    counter: int                # milliseconds, with no relation to the date
    is_audio: bool


@dataclass(slots=True)
class VideoFrame:
    time: float
    data: bytes                 # NAL units, each with its length before it
    is_key: bool


@dataclass(slots=True)
class Segment:
    """Frames of a continuous stretch, each with its precise time."""
    frames: list
    start: float
    end: float
    next_position: int          # -1 at the end of the recording
    has_gap: bool               # the next segment does not continue this one
    sps: bytes
    pps: bytes
    width: int
    height: int
    audio: list = field(default_factory=list)     # AudioChunk, when asked for
    has_audio: bool = False


class FrameSource(ABC):
    """An open recording. Positions are byte offsets in `stream`."""

    KEY_SIGNATURE = b''         # bytes found in every key frame...
    KEY_OFFSET = 0              # ...and how far they are from its start

    def __init__(self, stream, size):
        self.stream, self.size = stream, size
        self.joins = []         # positions where one video ends and another starts

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.stream.close()

    @abstractmethod
    def frame_at(self, position):
        """The Frame that starts here, or None if there is no valid one."""

    @abstractmethod
    def is_intact(self, frame):
        """Is this really a frame, and not bytes that look like one?"""

    @abstractmethod
    def elapsed(self, previous, frame):
        """Seconds between two frames, according to the recorder."""

    @abstractmethod
    def picture_size(self, key_frame):
        """(width, height). Raises RecordingError if the codec is not supported."""

    def decode_audio(self, frame):
        """(rate, 16-bit samples) of an audio frame, or None if its format is not known."""
        return None

    def audio_offset(self, picture, frame):
        """Seconds from a picture to a sound frame, by the counter. Sound may be saved a little late."""
        return (frame.counter - picture.counter) / 1000

    def fits(self, frame):
        """Does the frame end inside its own video? The last one may be only half written."""
        i = bisect_right(self.joins, frame.position)
        return frame.end <= (self.joins[i] if i < len(self.joins) else self.size)

    def read_at(self, position, size):
        self.stream.seek(position)
        return self.stream.read(size)

    def payload(self, frame, limit=None):
        size = frame.payload_size if limit is None else min(limit, frame.payload_size)
        return self.read_at(frame.payload_position, size)

    def find_key(self, position, limit=None):
        """First valid key frame between position and limit, or None."""
        limit = (self.size if limit is None else min(limit, self.size)) + self.KEY_OFFSET
        position += self.KEY_OFFSET
        tail = b''
        while position < limit:
            chunk = self.read_at(position, SEARCH_CHUNK)
            if not chunk:
                return None
            data, base = tail + chunk, position - len(tail)
            i = data.find(self.KEY_SIGNATURE)
            while i >= 0:
                if base + i >= limit:
                    return None
                frame = self.frame_at(base + i - self.KEY_OFFSET)
                if frame and self.is_intact(frame):
                    return frame
                i = data.find(self.KEY_SIGNATURE, i + 1)
            tail = data[1 - len(self.KEY_SIGNATURE):]
            position += len(chunk)
        return None

    def locate(self, time):
        """Position of a key frame at least 1 s before `time` (or the first one)."""
        first = self.find_key(0)
        if not first:
            raise NoVideoError('no_frames')
        wanted = int(time) - 1
        if first.date >= wanted:
            return first.position
        low, high = first.position, self.size
        while high - low > SEARCH_CHUNK:
            middle = (low + high) // 2
            key = self.find_key(middle, high)
            if key and key.date <= wanted:
                low = key.position
            else:
                high = middle
        while True:             # one by one inside the last stretch
            key = self.find_key(low + 1)
            if not key or key.date > wanted:
                return low
            low = key.position

    def read_segment(self, position, wanted=None, continues_at=None, seconds=SEGMENT_SECONDS, keys_only=False,
                     audio=False):
        """Read from the key frame at `position` until about `seconds` past the useful start.

        wanted: drop the pictures that are not needed to show this time.
        continues_at: exact time of the first frame, when continuing the previous segment.
        keys_only: for high speeds.
        audio: also read the sound, on the same clock as the pictures.

        Stretches without readable video are skipped.
        """
        while True:
            reader = SegmentReader(self, wanted, continues_at, seconds, keys_only, audio)
            segment = reader.read(position)
            if segment:
                return segment
            if reader.next_position < 0:
                raise NoVideoError('unreadable_stretch')
            position, continues_at = reader.next_position, None

    def read_at_time(self, time, **options):
        return self.read_segment(self.locate(time), time, **options)


class SegmentReader:
    """Builds one Segment, frame by frame."""

    def __init__(self, source, wanted, continues_at, seconds, keys_only, with_audio=False):
        self.source, self.wanted, self.continues_at = source, wanted, continues_at
        self.seconds, self.keys_only, self.with_audio = seconds, keys_only, with_audio
        self.frames, self.bytes, self.audio, self.has_audio = [], 0, [], False
        self.sps = self.pps = self.picture_size = None
        self.time = 0.0             # of the last frame, counted from the first one
        self.previous = None
        self.first_date = None
        self.origin = None          # time of the first frame: the largest (date - time) is
                                    # the moment when the recorder's second ticked over
        self.next_position, self.has_gap = -1, False

    def read(self, position):
        """The Segment, or None if there was no readable video."""
        while position is not None:
            position = self.step(position)
        return self.build() if self.frames and self.sps and self.pps else None

    def step(self, position):
        """Read the frame at `position`. Returns where to go on, or None to stop."""
        frame = self.source.frame_at(position)
        if not frame:
            return self.skip_damage(position)
        if frame.is_audio:
            self.has_audio = True
            if self.with_audio and self.previous:
                self.add_audio(frame)
        if not frame.is_video or not (self.previous or frame.is_key):
            return frame.end
        elapsed = self.source.elapsed(self.previous, frame) if self.previous else 0.0
        if not 0 <= elapsed <= GAP_SECONDS:
            return self.stop_at_gap(frame)
        time = self.time + elapsed
        if frame.is_key and self.frames and self.is_complete(frame, time):
            self.time, self.next_position = time, frame.position
            return None
        self.advance(frame, time)
        if frame.is_key or not self.keys_only:
            self.add(frame)
        return frame.end

    def skip_damage(self, position):
        key = self.source.find_key(position + 1)
        if not key:
            return None
        if not self.frames:
            return key.position
        self.next_position, self.has_gap = key.position, True
        return None

    def stop_at_gap(self, frame):
        key = frame if frame.is_key else self.source.find_key(frame.position)
        self.next_position, self.has_gap = key.position if key else -1, True

    def is_complete(self, key, time):
        """Should the segment end before this key frame?"""
        if time >= self.target_seconds() or self.bytes > MAX_SEGMENT_BYTES:
            return True
        sps = h264.find_sps(self.source.payload(key, SPS_SEARCH_BYTES))
        return bool(sps and self.sps and sps != self.sps)      # the picture format changed

    def target_seconds(self):
        if self.wanted is None:
            return self.seconds
        start = self.first_date if self.continues_at is None else self.continues_at
        return max(self.wanted - start, 0) + self.seconds

    def advance(self, frame, time):
        if self.previous is None:
            self.first_date = frame.date
        self.time, self.previous = time, frame
        origin = frame.date - time
        self.origin = origin if self.origin is None else max(self.origin, origin)

    def add(self, frame):
        if frame.is_key and self.picture_size is None:
            self.picture_size = self.source.picture_size(frame)
        data = bytearray()
        for nal in h264.split_nals(self.source.payload(frame)):
            kind = h264.nal_type(nal)
            if kind == h264.SPS:
                self.sps = self.sps or nal
            elif kind == h264.PPS:
                self.pps = self.pps or nal
            elif kind != h264.ACCESS_UNIT_DELIMITER:
                data += h264.with_length(nal)
        if data:
            self.frames.append(VideoFrame(self.time, bytes(data), frame.is_key))
            self.bytes += len(data)

    def add_audio(self, frame):
        """Timed from the last picture. Its counter is shared with the pictures."""
        offset = self.source.audio_offset(self.previous, frame)
        decoded = self.source.decode_audio(frame) if abs(offset) <= MAX_AUDIO_OFFSET else None
        if decoded:
            self.audio.append(AudioChunk(self.time + offset, *decoded))

    def build(self):
        origin, end = self.origin, self.time
        if self.continues_at is not None and abs(self.continues_at - origin) < 1.5:
            origin = self.continues_at
        if self.next_position < 0 or self.has_gap:
            end += LAST_FRAME_SECONDS
        for frame in self.frames:
            frame.time += origin
        for chunk in self.audio:
            chunk.time += origin
        frames = self.frames[self.first_useful():]
        sound_from = frames[0].time - LATE_SOUND
        audio = sorted((chunk for chunk in self.audio if chunk.time >= sound_from), key=lambda chunk: chunk.time)
        return Segment(frames, frames[0].time, origin + end, self.next_position, self.has_gap,
                       self.sps, self.pps, *self.picture_size, audio, self.has_audio)

    def first_useful(self):
        """Index of the last key frame up to the wanted time."""
        if self.wanted is None:
            return 0
        return max((i for i, f in enumerate(self.frames) if f.is_key and f.time <= self.wanted), default=0)
