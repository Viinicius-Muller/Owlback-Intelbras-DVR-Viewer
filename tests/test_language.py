"""The texts of the page: the same keys in every language, and none missing."""
import glob
import json
import os
import re
import unittest

from owlback.config import LANGUAGES, ROOT, WEB_FOLDER


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def texts(language):
    return json.loads(read(os.path.join(WEB_FOLDER, 'lang', f'{language}.json')))


def used_in_the_page():
    """Keys written in full in index.html and in the scripts."""
    page = read(os.path.join(WEB_FOLDER, 'index.html'))
    keys = set(re.findall(r'data-t(?:-title|-label)?="([\w.]+)"', page))
    for path in glob.glob(os.path.join(WEB_FOLDER, 'js', '*.js')):
        script = read(path)
        keys |= set(re.findall(r"\bt\('([\w.]*\w)'", script))
        keys |= {f'{key}.{form}' for key in re.findall(r"\btn\('([\w.]+)'", script) for form in ('one', 'other')}
        for first, second in re.findall(r"\bt\(\w+ \? '([\w.]+)' : '([\w.]+)'", script):
            keys |= {first, second}
    return keys


def sent_by_the_server():
    """Codes of RecordingError and of messages, as error.<code>."""
    codes = set()
    for path in glob.glob(os.path.join(ROOT, 'owlback', '**', '*.py'), recursive=True):
        code = read(path)
        codes |= set(re.findall(r"(?:RecordingError|NoVideoError|message)\('(\w+)'", code))
    library = read(os.path.join(ROOT, 'owlback', 'library.py'))
    codes |= set(re.findall(r"'(\w+_(?:videos|files))'", library))
    codes |= {'h265', 'system_error', 'unexpected_error'}
    return {'error.' + code for code in codes}


class LanguageTest(unittest.TestCase):
    def test_same_keys_in_every_language(self):
        first, *others = LANGUAGES
        for language in others:
            self.assertEqual(set(texts(language)), set(texts(first)), language)

    def test_same_values_shown_in_every_language(self):
        names = lambda text: sorted(re.findall(r'\{(\w+)\}', text))
        first, *others = LANGUAGES
        for language in others:
            for key, text in texts(first).items():
                self.assertEqual(names(texts(language)[key]), names(text), f'{language} {key}')

    def test_nothing_missing(self):
        known = set(texts(LANGUAGES[0]))
        self.assertEqual(used_in_the_page() - known, set())
        self.assertEqual(sent_by_the_server() - known, set())
        self.assertGreater(len(sent_by_the_server()), 30)
