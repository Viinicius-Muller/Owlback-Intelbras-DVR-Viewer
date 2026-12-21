"""Keeping Windows from sleeping while something is being saved or watched.

Only automatic sleep is held off: closing the lid or choosing Sleep still works.
"""
import ctypes
import threading
import time

ES_CONTINUOUS, SYSTEM, DISPLAY = 0x80000000, 0x1, 0x2
CHECK_INTERVAL = 5                  # seconds


def set_execution_state(flags):
    try:
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | flags)
    except AttributeError:
        pass                        # not Windows


class KeepAwake:
    """Windows ties the request to the thread that made it, so a single thread makes them all.

    wanted() returns what has to stay on: 0, SYSTEM or SYSTEM | DISPLAY.
    """

    def __init__(self, wanted, apply=set_execution_state):
        self.wanted, self.apply, self.flags = wanted, apply, 0

    def check(self):
        flags = self.wanted()
        if flags != self.flags:
            self.apply(flags)
            self.flags = flags

    def run(self):
        while True:
            self.check()
            time.sleep(CHECK_INTERVAL)

    def start(self):
        threading.Thread(target=self.run, daemon=True).start()
