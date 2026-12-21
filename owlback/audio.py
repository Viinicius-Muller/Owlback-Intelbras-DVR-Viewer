"""Sound of the recordings, decoded to 16-bit PCM.

The recorders use G.711 (A-law or µ-law) and IMA ADPCM in the DVI4 layout of
HiSilicon chips: the state comes first, then two samples per byte, high half first.
"""
import math
import struct
import sys
from array import array
from dataclasses import dataclass

STEPS = (7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
         107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724,
         796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026,
         4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500,
         20350, 22385, 24623, 27086, 29794, 32767)
INDEX_CHANGES = (-1, -1, -1, -1, 2, 4, 6, 8)
JOIN_TOLERANCE = 0.02           # seconds of difference between chunks that is not a hole


@dataclass(slots=True)
class AudioChunk:
    time: float                 # of the first sample
    rate: int                   # samples per second
    samples: array              # 16-bit, mono


def alaw_value(code):
    code ^= 0x55
    exponent, mantissa = (code >> 4) & 7, code & 15
    value = (mantissa << 4) + 8 if exponent == 0 else ((mantissa << 4) + 0x108) << (exponent - 1)
    return value if code & 0x80 else -value


def ulaw_value(code):
    code = ~code & 0xFF
    exponent, mantissa = (code >> 4) & 7, code & 15
    value = (((mantissa << 3) + 0x84) << exponent) - 0x84
    return -value if code & 0x80 else value


ALAW = tuple(alaw_value(code) for code in range(256))
ULAW = tuple(ulaw_value(code) for code in range(256))


def decode_alaw(data):
    return array('h', (ALAW[code] for code in data))


def decode_ulaw(data):
    return array('h', (ULAW[code] for code in data))


def decode_pcm16(data):
    samples = array('h', data[:len(data) // 2 * 2])
    if sys.byteorder == 'big':
        samples.byteswap()
    return samples


def decode_ima(data, sample, index):
    """Two samples per byte, high half first, from the given state."""
    samples = array('h')
    index = min(max(index, 0), len(STEPS) - 1)
    for byte in data:
        for code in (byte >> 4, byte & 15):
            step = STEPS[index]
            difference = step >> 3
            if code & 1:
                difference += step >> 2
            if code & 2:
                difference += step >> 1
            if code & 4:
                difference += step
            sample = sample - difference if code & 8 else sample + difference
            sample = min(max(sample, -32768), 32767)
            index = min(max(index + INDEX_CHANGES[code & 7], 0), len(STEPS) - 1)
            samples.append(sample)
    return samples


def decode_dvi4(data):
    """The state (first sample, step index) and then the samples."""
    if len(data) < 4:
        return array('h')
    sample, index = struct.unpack_from('<hB', data)
    return decode_ima(data[4:], sample, index)


def cut(chunks, start, end=math.inf):
    """The part of the chunks between two times."""
    result = []
    for chunk in chunks:
        skip = max(0, round((start - chunk.time) * chunk.rate))
        keep = len(chunk.samples) if end == math.inf else round((end - chunk.time) * chunk.rate)
        if skip < min(keep, len(chunk.samples)):
            result.append(AudioChunk(chunk.time + skip / chunk.rate, chunk.rate, chunk.samples[skip:keep]))
    return result


def fill(chunks, start, count, rate):
    """Exactly `count` samples from `start`, as little-endian 16-bit PCM: silence where there is no sound."""
    samples = array('h', bytes(2 * count))
    for chunk in chunks:
        if chunk.rate != rate:
            continue
        at = round((chunk.time - start) * rate)
        part = chunk.samples[max(0, -at):max(0, count - at)]
        samples[max(0, at):max(0, at) + len(part)] = part
    if sys.byteorder == 'big':
        samples.byteswap()
    return samples.tobytes()


def join(chunks):
    """(time of the first sample, rate, little-endian 16-bit PCM) of the chunks one after the other.

    Holes become silence. Chunks with another rate than the first are left out.
    """
    if not chunks:
        return None
    start, rate = chunks[0].time, chunks[0].rate
    samples = array('h')
    for chunk in chunks:
        if chunk.rate != rate:
            continue
        missing = round((chunk.time - start) * rate) - len(samples)
        if missing > JOIN_TOLERANCE * rate:
            samples.extend(array('h', bytes(2 * missing)))
        samples.extend(chunk.samples)
    if sys.byteorder == 'big':
        samples.byteswap()
    return start, rate, samples.tobytes()
