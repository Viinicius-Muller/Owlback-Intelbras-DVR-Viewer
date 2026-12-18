"""Recorder times as "naive seconds": its wall clock converted as if it were UTC."""
import calendar
import time

FILE_NAME = '%Y%m%d%H%M%S'
DAY = '%Y-%m-%d'


def parse_stamp(text):
    return calendar.timegm(time.strptime(text, FILE_NAME))


def format_stamp(t, pattern=FILE_NAME):
    return time.strftime(pattern, time.gmtime(t))
