"""Fragmented MP4, without re-encoding the video."""
import struct

MATRIX = struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
TIMESCALE = 1000                # times in milliseconds
KEY_SAMPLE, DELTA_SAMPLE = 0x02000000, 0x01010000


def box(name, *parts):
    content = b''.join(parts)
    return struct.pack('>I', len(content) + 8) + name + content


def full_box(name, version, flags, *parts):
    return box(name, struct.pack('>I', version << 24 | flags), *parts)


def init_segment(segment):
    """File header: codec and picture size."""
    sps, pps, width, height = segment.sps, segment.pps, segment.width, segment.height
    avcc = box(b'avcC', b'\x01' + sps[1:4] + b'\xff\xe1' + struct.pack('>H', len(sps)) + sps
               + b'\x01' + struct.pack('>H', len(pps)) + pps)
    avc1 = box(b'avc1', bytes(6), struct.pack('>H', 1), bytes(16), struct.pack('>HH', width, height),
               struct.pack('>III', 0x480000, 0x480000, 0), struct.pack('>H', 1), bytes(32),
               struct.pack('>Hh', 24, -1), avcc)
    stbl = box(b'stbl', full_box(b'stsd', 0, 0, struct.pack('>I', 1), avc1),
               full_box(b'stts', 0, 0, bytes(4)), full_box(b'stsc', 0, 0, bytes(4)),
               full_box(b'stsz', 0, 0, bytes(8)), full_box(b'stco', 0, 0, bytes(4)))
    dinf = box(b'dinf', full_box(b'dref', 0, 0, struct.pack('>I', 1), full_box(b'url ', 0, 1)))
    minf = box(b'minf', full_box(b'vmhd', 0, 1, bytes(8)), dinf, stbl)
    mdia = box(b'mdia', full_box(b'mdhd', 0, 0, struct.pack('>IIIIHH', 0, 0, TIMESCALE, 0, 0x55C4, 0)),
               full_box(b'hdlr', 0, 0, bytes(4), b'vide', bytes(12), b'Video\0'), minf)
    tkhd = full_box(b'tkhd', 0, 3, struct.pack('>IIIII', 0, 0, 1, 0, 0), bytes(16), MATRIX,
                    struct.pack('>II', width << 16, height << 16))
    mvhd = full_box(b'mvhd', 0, 0, struct.pack('>IIII', 0, 0, TIMESCALE, 0), struct.pack('>IH', 0x10000, 0x100),
                    bytes(10), MATRIX, bytes(24), struct.pack('>I', 2))
    mvex = box(b'mvex', full_box(b'trex', 0, 0, struct.pack('>IIIII', 1, 1, 0, 0, 0)))
    return (box(b'ftyp', b'isom', struct.pack('>I', 512), b'isomiso6avc1mp41')
            + box(b'moov', mvhd, box(b'trak', tkhd, mdia), mvex))


def fragment(frames, end, epoch, sequence=1, scale=1):
    """The frames, up to `end`. epoch: recording time of second 0 of the video.

    scale: how many seconds of recording fit in 1 s of video.
    """
    times = [max(0, round((frame.time - epoch) * TIMESCALE / scale)) for frame in frames]
    times.append(max(times[-1] + 1, round((end - epoch) * TIMESCALE / scale)))
    samples = b''.join(struct.pack('>III', max(0, following - time), len(frame.data),
                                   KEY_SAMPLE if frame.is_key else DELTA_SAMPLE)
                       for frame, time, following in zip(frames, times, times[1:]))

    def moof(data_offset):
        trun = full_box(b'trun', 0, 0x000701, struct.pack('>Ii', len(frames), data_offset), samples)
        return box(b'moof', full_box(b'mfhd', 0, 0, struct.pack('>I', sequence)),
                   box(b'traf', full_box(b'tfhd', 0, 0x020000, struct.pack('>I', 1)),
                       full_box(b'tfdt', 1, 0, struct.pack('>Q', times[0])), trun))
    return moof(len(moof(0)) + 8) + box(b'mdat', *[frame.data for frame in frames])
