"""Locations and the user's preferences."""
import json
import os
import sys
from dataclasses import asdict, dataclass, fields

FROZEN = getattr(sys, 'frozen', False)     # running as Owlback.exe, built by PyInstaller
# The page and the icon. In Owlback.exe they are unpacked next to it, in _internal.
ROOT = sys._MEIPASS if FROZEN else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The installed program, or the project folder. The installer puts ffmpeg here, in ffmpeg\ffmpeg.exe.
APP_FOLDER = os.path.dirname(sys.executable) if FROZEN else ROOT
WEB_FOLDER = os.path.join(ROOT, 'web')
# Settings and caches: not next to the program, where Windows does not let it write once installed.
DATA_FOLDER = CACHE_FOLDER = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'Owlback')
CONFIG_FILE = os.path.join(DATA_FOLDER, 'config.json')
OLD_CONFIG_FILE = None if FROZEN else os.path.join(ROOT, 'config.json')    # where it was, read until moved


def write_json(path, data, **options):
    """All or nothing. Losing a preference or a cache is not worth interrupting the user."""
    partial = path + '.partial'
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(partial, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, **options)
        os.replace(partial, path)
    except OSError:
        pass


def default_destination():
    return os.path.join(os.path.expanduser('~'), 'Videos')


LANGUAGES = ('pt-BR', 'en')
SIDE_WIDTH = 300                    # pixels, the list on the left
MIN_SIDE_WIDTH, MAX_SIDE_WIDTH = 220, 640
FOR_THE_PAGE = ('keep_awake', 'keep_awake_playing', 'date_folders', 'close_to_tray', 'language', 'side_width',
                'side_collapsed', 'volume')


def converted(value, expected):
    """The value as the type the setting has, or None. JSON has no separate type for 1.0."""
    if expected is float and type(value) is int:
        return float(value)
    return value if type(value) is expected else None


@dataclass
class Settings:
    folder: str = ''                # last folder opened
    dest: str = ''                  # where files are saved
    keep_awake: bool = True         # while downloading or exporting
    keep_awake_playing: bool = False
    date_folders: bool = False      # downloads go to dest\yyyy-mm-dd
    close_to_tray: bool = False     # closing the window leaves Owlback running, by the clock
    language: str = LANGUAGES[0]
    side_width: int = SIDE_WIDTH
    side_collapsed: bool = False
    volume: float = 1.0

    def __post_init__(self):
        self.dest = self.dest or default_destination()
        self.language = self.language if self.language in LANGUAGES else LANGUAGES[0]
        self.side_width = min(MAX_SIDE_WIDTH, max(MIN_SIDE_WIDTH, self.side_width))
        self.volume = min(1.0, max(0.0, self.volume))

    @classmethod
    def load(cls, path, old_path=None):
        """Missing or invalid values fall back to the defaults. old_path is read if path does not exist yet."""
        if old_path and not os.path.exists(path):
            path = old_path
        try:
            with open(path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        values = {f.name: converted(saved.get(f.name), f.type) for f in fields(cls)}
        return cls(**{name: value for name, value in values.items() if value is not None})

    def save(self, path):
        write_json(path, asdict(self), indent=1)

    def for_page(self):
        return {name: getattr(self, name) for name in ('dest', *FOR_THE_PAGE)}

    def update(self, changes):
        """Change what the page may change. Raises ValueError, changing nothing, if a value is not valid."""
        types = {f.name: f.type for f in fields(self)}
        values = {}
        for name, value in changes.items():
            if name not in FOR_THE_PAGE or converted(value, types[name]) is None:
                raise ValueError(name)
            values[name] = converted(value, types[name])
        for name, value in values.items():
            setattr(self, name, value)
        self.__post_init__()
