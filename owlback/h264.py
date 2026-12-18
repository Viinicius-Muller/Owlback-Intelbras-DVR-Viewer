"""The little H.264 the player needs: splitting a picture into NAL units."""
import re
import struct

SLICE_IDR, SPS, PPS, ACCESS_UNIT_DELIMITER = 5, 7, 8, 9
START_CODE = re.compile(rb'\x00\x00\x01')


def nal_type(nal):
    return nal[0] & 31


def split_nals(data):
    nals = (nal.rstrip(b'\x00') for nal in START_CODE.split(data)[1:])
    return [nal for nal in nals if nal]


def find_sps(data):
    return next((nal for nal in split_nals(data) if nal_type(nal) == SPS), None)


def with_length(nal):
    """MP4 stores the size before each NAL unit instead of a start code."""
    return struct.pack('>I', len(nal)) + nal
