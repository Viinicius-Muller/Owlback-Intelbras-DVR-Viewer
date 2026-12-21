"""MP4 files, written by ffmpeg: the video is copied, the sound converted to AAC."""
import os
import secrets
import shutil
import subprocess

from owlback import audio, mp4
from owlback.config import APP_FOLDER
from owlback.formats.base import RecordingError

BUNDLED_PATH = os.path.join(APP_FOLDER, 'ffmpeg', 'ffmpeg.exe')    # put there by the installer
USUAL_PATH = r'C:\ffmpeg\bin\ffmpeg.exe'
WINGET_LINKS = r'Microsoft\WinGet\Links'    # where winget puts the programs it installs, per user or machine
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
AUDIO_BITRATE = '32k'                   # enough for the 8 kHz mono sound of the recorders


def ffmpeg_places():
    """Where ffmpeg may be, in order.

    The winget folders are named because the PATH Owlback started with does not have them until it restarts.
    """
    winget = [os.path.join(os.environ[name], WINGET_LINKS, 'ffmpeg.exe')
              for name in ('LOCALAPPDATA', 'ProgramFiles') if os.environ.get(name)]
    return [BUNDLED_PATH, shutil.which('ffmpeg'), USUAL_PATH, *winget]


def find_ffmpeg():
    """Looked up each time, so that ffmpeg can be installed while Owlback is open."""
    return next((path for path in ffmpeg_places() if path and os.path.isfile(path)), None)


def require_ffmpeg():
    path = find_ffmpeg()
    if not path:
        raise RecordingError('ffmpeg_missing')
    return path


def partial_path(path):
    """Temporary name while a file is being written."""
    return f'{path}.{secrets.token_hex(4)}.partial'


class Mp4File:
    """One MP4 being written, under a temporary name.

    It has sound if the first clip has: the sound track then runs the whole length, silent where there is none.
    """

    def __init__(self, clip, path):
        self.path = path
        self.format = clip.segment.sps, clip.segment.pps
        self.sequence, self.duration = 0, 0.0
        self.audio_rate = clip.audio[0].rate if clip.audio else 0
        self.audio_samples = 0          # already written
        self.process = subprocess.Popen(
            [require_ffmpeg(), '-v', 'error', '-n', '-f', 'mp4', '-i', 'pipe:0', '-c:v', 'copy',
             '-c:a', 'aac', '-b:a', AUDIO_BITRATE, '-movflags', '+faststart', '-f', 'mp4', path],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        self.header = mp4.init_segment(clip.segment, self.audio_rate)

    def accepts(self, segment):
        return self.format == (segment.sps, segment.pps)

    def add(self, clip):
        """Append the clip. Holes between clips are left out."""
        self.sequence += 1
        epoch, length = clip.start - self.duration, clip.end - clip.start
        sound = None
        if self.audio_rate:
            count = round((self.duration + length) * self.audio_rate) - self.audio_samples
            sound = self.audio_samples, audio.fill(clip.audio, clip.start, count, self.audio_rate)
            self.audio_samples += count
        data = mp4.fragment(clip.frames, clip.end, epoch, self.sequence, audio=sound)
        self.process.stdin.write(self.header + data)
        self.header = b''
        self.duration += length

    def finish(self):
        self.process.stdin.close()
        if self.process.wait() != 0:
            raise RecordingError('ffmpeg_failed')

    def discard(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait()
        try:
            self.process.stdin.close()
        except OSError:
            pass
        if os.path.exists(self.path):
            os.remove(self.path)


def save_clips(clips, base_path, on_file, on_clip, is_cancelled):
    """Write the clips as MP4, starting another file whenever the picture format changes.

    on_file receives the temporary path of each finished file and must take it away.
    """
    current = None

    def finish():
        nonlocal current
        current.finish()
        on_file(current.path)
        current = None
    try:
        for clip in clips:
            if is_cancelled():
                return
            if current and not current.accepts(clip.segment):
                finish()
            if not current:
                current = Mp4File(clip, partial_path(base_path()))
            current.add(clip)
            on_clip(clip)
        if current:
            finish()
    finally:
        if current:
            current.discard()
