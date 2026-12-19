"""Locations and the user's preferences."""
import json
import os
from dataclasses import asdict, dataclass, fields

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_FILE = os.path.join(ROOT, 'config.json')
WEB_FOLDER = os.path.join(ROOT, 'web')
CACHE_FOLDER = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'Owlback')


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


@dataclass
class Settings:
    folder: str = ''                # last folder opened
    dest: str = ''                  # where files are saved

    def __post_init__(self):
        self.dest = self.dest or default_destination()

    @classmethod
    def load(cls, path):
        """Missing or invalid values fall back to the defaults."""
        try:
            with open(path, encoding='utf-8') as f:
                saved = json.load(f)
        except (OSError, ValueError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        return cls(**{f.name: saved[f.name] for f in fields(cls) if isinstance(saved.get(f.name), f.type)})

    def save(self, path):
        write_json(path, asdict(self), indent=1)
