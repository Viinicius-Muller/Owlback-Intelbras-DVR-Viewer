import os
import unittest
from unittest import mock

from owlback.formats.base import message
from owlback.library import COMMON, EMPTY, MAX_LISTED, UNKNOWN, UNREADABLE, FolderLibrary, Stages
from support import FolderTestCase
from synthetic import START, Video


class FolderLibraryTest(FolderTestCase):
    def touch(self, name, data=b''):
        path = os.path.join(self.source, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'wb') as f:
            f.write(data)

    def test_groups_cameras_by_time(self):
        for start in (START + 60, START):
            for channel in (2, 1):
                Video(start, 30, channel).save(os.path.join(self.source, str(channel)))
        library = FolderLibrary(self.source)
        self.assertEqual([(r.id, r.start - START, r.channel) for r in library.recordings],
                         [(0, 0, 1), (1, 0, 2), (2, 60, 1), (3, 60, 2)])
        self.assertEqual([(s.start - START, sorted(s.cameras)) for s in library.slots()], [(0, [1, 2]), (60, [1, 2])])
        self.assertEqual(library.recordings[0].size, os.path.getsize(library.recordings[0].path))

    def test_same_camera_twice_goes_to_two_slots(self):
        Video().save(os.path.join(self.source, 'a'))
        Video().save(os.path.join(self.source, 'b'))
        self.assertEqual([len(s.cameras) for s in FolderLibrary(self.source).slots()], [1, 1])

    def test_other_names_are_read_from_the_content(self):
        Video(channel=4).save(self.source, 'renamed.DAV')
        recording, = FolderLibrary(self.source).recordings
        self.assertEqual((recording.channel, recording.start), (4, START))

    def test_unsupported_files_have_a_reason(self):
        self.touch(Video().file_name())
        self.touch('0001.dav', b'x' * 100)
        self.touch('sub/a.264', b'x')
        self.touch('movie.MP4', b'x')
        self.touch('notes.txt', b'x')
        library = FolderLibrary(self.source)
        self.assertEqual(library.recordings, [])
        self.assertEqual(library.unsupported, {
            (EMPTY, ''): [Video().file_name()], (COMMON, ''): ['movie.MP4'], (UNKNOWN, '.dav'): ['0001.dav'],
            (UNKNOWN, '.264'): [os.path.join('sub', 'a.264')]})
        unknown = {'reason': message(UNKNOWN, extension='.264'), 'count': 1, 'paths': [os.path.join('sub', 'a.264')]}
        self.assertIn(unknown, library.to_json()['unsupported'])

    def test_unreadable_file_does_not_stop_the_scan(self):
        self.touch('a.dav', b'x')
        with mock.patch('owlback.formats.dhav.describe_content', side_effect=OSError):
            self.assertEqual(list(FolderLibrary(self.source).unsupported), [(UNREADABLE, '')])

    def test_progress_of_files_read_one_by_one(self):
        for name in ('a.264', 'b.264', 'c.264'):
            self.touch(name, b'x')
        seen = []
        FolderLibrary(self.source, lambda *state: seen.append(state))
        self.assertEqual(seen, [(1, 3), (2, 3), (3, 3)])

    def test_long_lists_are_cut(self):
        for i in range(MAX_LISTED + 5):
            self.touch(f'{i}.264', b'x')
        group, = FolderLibrary(self.source).to_json()['unsupported']
        self.assertEqual((group['count'], len(group['paths'])), (MAX_LISTED + 5, MAX_LISTED))

    def test_names(self):
        folder = os.path.join(self.source, 'ABC-1D23', 'March')
        Video().save(folder)
        Video(START + 60).save(folder, 'x.dav')
        library = FolderLibrary(self.source)
        self.assertEqual([library.base_name(r) for r in library.recordings],
                         ['Canal1_Regular_20260310080000_20260310080030',
                          'Canal1_ABC-1D23_20260310080100_20260310080129'])
        self.assertEqual(library.former_paths(library.recordings[0], 'n'),
                         [os.path.join('ABC-1D23', '2026-03-10', 'n')])


class StagesTest(unittest.TestCase):
    def test_never_goes_back(self):
        seen = []
        progress = Stages(lambda *state: seen.append(state), 2)
        for done, total in ((1, 3), (2, 3), (3, 3), (1, 2), (2, 2)):
            progress(done, total)
        self.assertEqual([done / total for done, total in seen], [1 / 6, 2 / 6, 3 / 6, 3 / 4, 1])

    def test_more_stages_than_expected_are_shown_as_finished(self):
        seen = []
        progress = Stages(lambda *state: seen.append(state), 1)
        for done, total in ((1, 2), (2, 2), (1, 3), (2, 3)):
            progress(done, total)
        self.assertEqual([done / total for done, total in seen], [0.5, 1, 1, 1])
