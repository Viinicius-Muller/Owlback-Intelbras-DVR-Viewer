"""Keeps the index of folders that take minutes to read."""
import hashlib
import json
import os

from owlback.config import CACHE_FOLDER, write_json

VERSION = 3                     # to be changed when the content of the index changes


class FolderIndex:
    """The saved index of one folder, valid while its files are the same."""

    def __init__(self, folder, paths, content=None):
        """content: what else changes when the files change, as the dates of some do not."""
        name = digest(os.path.normcase(os.path.abspath(folder)))[:32] + '.json'
        self.path = os.path.join(CACHE_FOLDER, name)
        self.files = digest([VERSION, [describe(path) for path in paths], content])

    def load(self):
        """The index, or None if there is no valid one."""
        try:
            with open(self.path, encoding='utf-8') as f:
                saved = json.load(f)
            return saved['index'] if saved['files'] == self.files else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save(self, index):
        write_json(self.path, {'files': self.files, 'index': index})


def digest(data):
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def describe(path):
    try:
        info = os.stat(path)
        return [os.path.basename(path), info.st_size, info.st_mtime_ns]
    except OSError:
        return [os.path.basename(path)]
