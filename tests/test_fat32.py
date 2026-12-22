import os
import struct
import tempfile
import unittest
from unittest import mock

from owlback.formats import fat32
from owlback.formats.extents import Extent, read_extents

SECTOR = 512                    # also the size of a cluster here
RESERVED, COPIES, TABLE_SECTORS = 4, 2, 1
ROOT, END = 2, 0x0FFFFFFF
ENTRY = struct.Struct('<11sB8xH4xHI')
FILE, LONG_NAME, VOLUME_NAME, FOLDER = 0x20, 0x0F, 0x08, 0x10


def volume(entries, links=None, active=None, clusters=None):
    """A FAT32 volume. entries: (name of 11 bytes, attributes, clusters, content); links: changes to the table.

    active: the only copy of the table kept up to date; the other is empty.
    clusters: how many the volume says it has, if not all those written.
    """
    table, sectors, folder = [0x0FFFFFF8, END, END] + [0] * (TABLE_SECTORS * SECTOR // 4 - 3), {}, b''
    for name, attributes, chain, content in entries:
        for cluster, following in zip(chain, chain[1:] + [END]):
            table[cluster] = following
        for i, cluster in enumerate(chain):
            sectors[cluster] = content[i * SECTOR:(i + 1) * SECTOR]
        first = chain[0] if chain else 0
        folder += ENTRY.pack(name, attributes, first >> 16, first & 0xFFFF, len(content))
    for cluster, following in (links or {}).items():
        table[cluster] = following
    sectors[ROOT] = folder
    data = b''.join(sectors.get(cluster, b'').ljust(SECTOR, b'\0') for cluster in range(ROOT, max(sectors) + 1))
    clusters = len(data) // SECTOR if clusters is None else clusters
    boot = bytearray(RESERVED * SECTOR)
    fat32.GEOMETRY.pack_into(boot, fat32.GEOMETRY_AT, SECTOR, 1, RESERVED, COPIES)
    fat32.NUMBER.pack_into(boot, fat32.TOTAL_SECTORS_AT, RESERVED + COPIES * TABLE_SECTORS + clusters)
    fat32.NUMBER.pack_into(boot, fat32.TABLE_SECTORS_AT, TABLE_SECTORS)
    fat32.FLAGS.pack_into(boot, fat32.FLAGS_AT, 0 if active is None else fat32.ONE_TABLE | active)
    fat32.NUMBER.pack_into(boot, fat32.ROOT_AT, ROOT)
    boot[fat32.MARK_AT:fat32.MARK_AT + len(fat32.MARK)] = fat32.MARK
    table = struct.pack(f'<{len(table)}I', *table)
    tables = [table if active in (None, copy) else bytes(len(table)) for copy in range(COPIES)]
    return bytes(boot) + b''.join(tables) + data


class Fat32Test(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.device = os.path.join(folder.name, 'device')
        self.whole, self.pieces = os.urandom(3 * SECTOR - 100), os.urandom(3 * SECTOR)

    def write(self, entries, **layout):
        with open(self.device, 'wb') as f:
            f.write(volume(entries, **layout))
        return fat32.Fat32(self.device).root_files()

    def test_files_in_one_piece_and_in_pieces(self):
        files = self.write([(b'0001       ', FILE, [3, 4, 5], self.whole),
                            (b'0002    DAV', FILE, [8, 6, 7], self.pieces)])
        self.assertEqual(sorted(files), ['0001', '0002.DAV'])
        self.assertEqual(len(files['0001']), 1)
        self.assertEqual(len(files['0002.DAV']), 2)
        self.assertEqual(read_extents(files['0001']), self.whole)
        self.assertEqual(read_extents(files['0002.DAV']), self.pieces)

    def test_entries_that_are_not_files(self):
        files = self.write([(b'LONG NAME  ', LONG_NAME, [], b''),
                            (b'\xe5OLD       ', FILE, [3], b'x' * 10),
                            (b'CARD       ', VOLUME_NAME, [], b''),
                            (b'FOLDER     ', FOLDER, [4], b''),
                            (b'SHORT      ', FILE, [5], self.whole),     # its clusters hold less than its size
                            (b'LOOP       ', FILE, [6, 7], self.whole),
                            (b'0001       ', FILE, [8, 9, 10], self.whole),
                            (b'\0AFTER     ', FILE, [11], b'x')],
                           links={7: 6})
        self.assertEqual(sorted(files), ['0001'])

    def test_only_the_active_table_is_up_to_date(self):
        files = self.write([(b'0001       ', FILE, [3, 4, 5], self.whole)], active=1)
        self.assertEqual(read_extents(files['0001']), self.whole)

    def test_chain_past_the_end_of_the_volume(self):
        files = self.write([(b'0001       ', FILE, [3, 4, 5], self.whole),
                            (b'0002       ', FILE, [6, 7, 8], self.pieces)], clusters=5)     # 2 to 6
        self.assertEqual(sorted(files), ['0001'])

    def test_card(self):
        self.write([(b'0001       ', FILE, [3, 4, 5], self.whole)])
        with mock.patch.object(fat32, 'device_path', return_value=self.device):
            card = fat32.read_card('E:')
        piece = Extent(os.path.join('E:' + os.sep, '0001'), 100, 700)
        self.assertEqual(read_extents(card.locate(piece)), self.whole[100:800])
        elsewhere = Extent(os.path.join('E:' + os.sep, 'folder', '0001'), 0, 10)
        self.assertEqual(card.locate(elsewhere), [elsewhere])

    def test_not_fat32(self):
        with open(self.device, 'wb') as f:
            f.write(bytes(RESERVED * SECTOR))
        with mock.patch.object(fat32, 'device_path', return_value=self.device):
            self.assertIsNone(fat32.read_card('E:'))
            for at, field, value in ((fat32.GEOMETRY_AT, 'H', 513), (fat32.TABLE_SECTORS_AT, 'I', 1 << 30)):
                with self.subTest(at=at), open(self.device, 'r+b') as f:
                    f.write(volume([(b'0001       ', FILE, [3], b'x')]))
                    f.seek(at)
                    f.write(struct.pack('<' + field, value))      # the mark is there, the layout makes no sense
                self.assertIsNone(fat32.read_card('E:'))
        with mock.patch.object(fat32, 'device_path', return_value=self.device + '-missing'):
            self.assertIsNone(fat32.read_card('E:'))


if __name__ == '__main__':
    unittest.main()
