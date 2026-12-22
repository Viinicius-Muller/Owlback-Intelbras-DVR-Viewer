"""Where the files of a FAT32 card lie on its device. Read-only.

Windows takes about 65 ms to open a file of a recorder card for the first time,
as it follows the clusters of all its 128 MB. Checking one block in each of 400
files took 25 s; read from the device, the same headers take under a second.
"""
import os
import struct

from owlback.formats.extents import SECTOR, Extent, cut_extents, device_path, read_at, read_extents, total_length

MARK, MARK_AT = b'FAT32   ', 0x52
# bytes per sector, sectors per cluster, reserved sectors, copies of the table
GEOMETRY, GEOMETRY_AT = struct.Struct('<HBHB'), 0x0B
NUMBER, FLAGS = struct.Struct('<I'), struct.Struct('<H')
TOTAL_SECTORS_AT, TABLE_SECTORS_AT, FLAGS_AT, ROOT_AT = 0x20, 0x24, 0x28, 0x2C
ONE_TABLE, ACTIVE_TABLE = 0x80, 0x0F    # copies not kept the same: only the active one is up to date
# name, extension, attributes, high half of the first cluster, low half, size
ENTRY = struct.Struct('<8s3sB8xH4xHI')
END_OF_ENTRIES, DELETED = 0, 0xE5
NOT_A_FILE = 0x18               # folder or volume name; long names are marked as volume names
FIRST_CLUSTER, LAST_CLUSTER, CLUSTER_BITS = 2, 0x0FFFFFF8, 0x0FFFFFFF
SECTOR_SIZES = {512, 1024, 2048, 4096}
MAX_TABLE = 256 << 20           # bytes; the table of a 2 TB card with clusters of 32 KB


class Fat32:
    """The layout of a FAT32 volume and its table of clusters."""

    def __init__(self, device):
        boot = read_at(device, 0, SECTOR)
        if boot[MARK_AT:MARK_AT + len(MARK)] != MARK:
            raise ValueError('not FAT32')
        sector, per_cluster, reserved, copies = GEOMETRY.unpack_from(boot, GEOMETRY_AT)
        total_sectors, = NUMBER.unpack_from(boot, TOTAL_SECTORS_AT)
        table_sectors, = NUMBER.unpack_from(boot, TABLE_SECTORS_AT)
        flags, = FLAGS.unpack_from(boot, FLAGS_AT)
        self.root, = NUMBER.unpack_from(boot, ROOT_AT)
        active = flags & ACTIVE_TABLE if flags & ONE_TABLE else 0
        if sector not in SECTOR_SIZES or not per_cluster or not 0 < table_sectors * sector <= MAX_TABLE \
                or active >= copies:
            raise ValueError('not a FAT32 layout')
        data_start = reserved + copies * table_sectors          # in sectors
        self.device = device
        self.cluster_size = sector * per_cluster
        self.data_start = data_start * sector
        self.end = FIRST_CLUSTER + max(0, total_sectors - data_start) // per_cluster     # first cluster past the volume
        table = read_at(device, (reserved + active * table_sectors) * sector, table_sectors * sector)
        self.table = memoryview(table).cast('I')

    def extents(self, cluster):
        """Where the device holds the file that starts at this cluster. Clusters in a row make one Extent.

        The chain of clusters ends at one outside the table or the volume, or at one seen before.
        """
        runs, seen, end = [], set(), min(LAST_CLUSTER, len(self.table), self.end)     # [first cluster, count]
        while FIRST_CLUSTER <= cluster < end and cluster not in seen:
            seen.add(cluster)
            if runs and sum(runs[-1]) == cluster:
                runs[-1][1] += 1
            else:
                runs.append([cluster, 1])
            cluster = self.table[cluster] & CLUSTER_BITS
        return [Extent(self.device, self.data_start + (first - FIRST_CLUSTER) * self.cluster_size,
                       count * self.cluster_size) for first, count in runs]

    def root_files(self):
        """{name: [Extent]} of the files in the root folder, if their clusters hold their whole size."""
        folder = read_extents(self.extents(self.root))
        files = {}
        for at in range(0, len(folder) - ENTRY.size + 1, ENTRY.size):
            name, extension, attributes, high, low, size = ENTRY.unpack_from(folder, at)
            if name[0] == END_OF_ENTRIES:
                break
            if name[0] == DELETED or attributes & NOT_A_FILE:
                continue
            extents = cut_extents(self.extents(high << 16 | low), 0, size)
            if total_length(extents) == size:
                files[short_name(name, extension)] = extents
        return files


def short_name(name, extension):
    name, extension = name.rstrip(b' ').decode('latin-1'), extension.rstrip(b' ').decode('latin-1')
    return f'{name}.{extension}' if extension else name


class CardFiles:
    """Reads the files in the root of a card from its device."""

    def __init__(self, files):
        self.files = files      # normalised path -> [Extent] on the device

    def locate(self, extent):
        """Where the device holds this piece of a file; the piece itself for a file it does not know."""
        found = self.files.get(os.path.normcase(extent.path))
        return cut_extents(found, extent.offset, extent.offset + extent.length) if found else [extent]

    def agrees(self, places):
        """Do the device and Windows give these files the same size, and the same sector at each (path, offset)?"""
        try:
            for path, offset in places:
                sector = Extent(path, offset, SECTOR)
                known = self.files.get(os.path.normcase(path))
                if known is None or total_length(known) != os.path.getsize(path) \
                        or read_extents(self.locate(sector)) != read_extents([sector]):
                    return False
        except OSError:
            return False
        return True


def read_card(drive):
    """The CardFiles of a FAT32 card such as 'E:', or None if its device cannot be read this way."""
    try:
        files = Fat32(device_path(drive)).root_files()
    except (OSError, ValueError):
        return None             # another file system, or a device without permission
    folder = drive + os.sep
    return CardFiles({os.path.normcase(os.path.join(folder, name)): extents for name, extents in files.items()})
