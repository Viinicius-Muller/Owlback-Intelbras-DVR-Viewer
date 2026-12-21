"""Fragmented MP4, without re-encoding the video."""
import struct

MATRIX = struct.pack('>9I', 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
TIMESCALE = 1000                # times in milliseconds
KEY_SAMPLE, DELTA_SAMPLE = 0x02000000, 0x01010000
VIDEO_TRACK, AUDIO_TRACK = 1, 2
SAMPLE_BYTES = 2                # of the sound, 16-bit mono


def box(name, *parts):
    content = b''.join(parts)
    return struct.pack('>I', len(content) + 8) + name + content


def full_box(name, version, flags, *parts):
    return box(name, struct.pack('>I', version << 24 | flags), *parts)


def init_segment(segment, audio_rate=0):
    """File header: codec and picture size, and a sound track if audio_rate is given."""
    tracks = [video_track(segment)] + ([audio_track(audio_rate)] if audio_rate else [])
    mvhd = full_box(b'mvhd', 0, 0, struct.pack('>IIII', 0, 0, TIMESCALE, 0), struct.pack('>IH', 0x10000, 0x100),
                    bytes(10), MATRIX, bytes(24), struct.pack('>I', len(tracks) + 1))
    defaults = [(VIDEO_TRACK, 1, 0, 0, 0)] + ([(AUDIO_TRACK, 1, 1, SAMPLE_BYTES, 0)] if audio_rate else [])
    mvex = box(b'mvex', *[full_box(b'trex', 0, 0, struct.pack('>IIIII', *values)) for values in defaults])
    return (box(b'ftyp', b'isom', struct.pack('>I', 512), b'isomiso6avc1mp41')
            + box(b'moov', mvhd, *tracks, mvex))


def track(track_id, kind, timescale, media_header, sample_entry, width=0, height=0):
    stbl = box(b'stbl', full_box(b'stsd', 0, 0, struct.pack('>I', 1), sample_entry),
               full_box(b'stts', 0, 0, bytes(4)), full_box(b'stsc', 0, 0, bytes(4)),
               full_box(b'stsz', 0, 0, bytes(8)), full_box(b'stco', 0, 0, bytes(4)))
    dinf = box(b'dinf', full_box(b'dref', 0, 0, struct.pack('>I', 1), full_box(b'url ', 0, 1)))
    minf = box(b'minf', media_header, dinf, stbl)
    name = b'Video\0' if kind == b'vide' else b'Sound\0'
    mdia = box(b'mdia', full_box(b'mdhd', 0, 0, struct.pack('>IIIIHH', 0, 0, timescale, 0, 0x55C4, 0)),
               full_box(b'hdlr', 0, 0, bytes(4), kind, bytes(12), name), minf)
    volume = 0 if kind == b'vide' else 0x100
    tkhd = full_box(b'tkhd', 0, 3, struct.pack('>IIIII', 0, 0, track_id, 0, 0), bytes(8),
                    struct.pack('>HHHH', 0, 0, volume, 0), MATRIX, struct.pack('>II', width << 16, height << 16))
    return box(b'trak', tkhd, mdia)


def video_track(segment):
    sps, pps, width, height = segment.sps, segment.pps, segment.width, segment.height
    avcc = box(b'avcC', b'\x01' + sps[1:4] + b'\xff\xe1' + struct.pack('>H', len(sps)) + sps
               + b'\x01' + struct.pack('>H', len(pps)) + pps)
    avc1 = box(b'avc1', bytes(6), struct.pack('>H', 1), bytes(16), struct.pack('>HH', width, height),
               struct.pack('>III', 0x480000, 0x480000, 0), struct.pack('>H', 1), bytes(32),
               struct.pack('>Hh', 24, -1), avcc)
    return track(VIDEO_TRACK, b'vide', TIMESCALE, full_box(b'vmhd', 0, 1, bytes(8)), avc1, width, height)


def audio_track(rate):
    """16-bit mono little-endian PCM: one sample per MP4 sample, timed in samples."""
    sowt = box(b'sowt', bytes(6), struct.pack('>H', 1), bytes(8), struct.pack('>HHHH', 1, 16, 0, 0),
               struct.pack('>I', rate << 16))
    return track(AUDIO_TRACK, b'soun', rate, full_box(b'smhd', 0, 0, bytes(4)), sowt)


def fragment(frames, end, epoch, sequence=1, scale=1, audio=None):
    """The frames, up to `end`. epoch: recording time of second 0 of the video.

    scale: how many seconds of recording fit in 1 s of video.
    audio: (first sample's place in the sound track, PCM) to go with them.
    """
    times = [max(0, round((frame.time - epoch) * TIMESCALE / scale)) for frame in frames]
    times.append(max(times[-1] + 1, round((end - epoch) * TIMESCALE / scale)))
    samples = b''.join(struct.pack('>III', max(0, following - time), len(frame.data),
                                   KEY_SAMPLE if frame.is_key else DELTA_SAMPLE)
                       for frame, time, following in zip(frames, times, times[1:]))
    video_size = sum(len(frame.data) for frame in frames)

    def moof(data_offset):
        trun = full_box(b'trun', 0, 0x000701, struct.pack('>Ii', len(frames), data_offset), samples)
        tracks = [box(b'traf', full_box(b'tfhd', 0, 0x020000, struct.pack('>I', VIDEO_TRACK)),
                      full_box(b'tfdt', 1, 0, struct.pack('>Q', times[0])), trun)]
        if audio:
            first, pcm = audio
            tracks.append(box(b'traf', full_box(b'tfhd', 0, 0x020000, struct.pack('>I', AUDIO_TRACK)),
                              full_box(b'tfdt', 1, 0, struct.pack('>Q', first)),
                              full_box(b'trun', 0, 0x000001, struct.pack('>Ii', len(pcm) // SAMPLE_BYTES,
                                                                        data_offset + video_size))))
        return box(b'moof', full_box(b'mfhd', 0, 0, struct.pack('>I', sequence)), *tracks)
    return moof(len(moof(0)) + 8) + box(b'mdat', *[frame.data for frame in frames], *([audio[1]] if audio else []))
