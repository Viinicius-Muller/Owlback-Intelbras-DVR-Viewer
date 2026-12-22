"""The Owlback window, an Edge or Chrome --app window: its icon, and the tray's actions on it.

Edge and Chrome build the icon of an --app window by enlarging the 16 px tab
icon, which looks pixelated in the taskbar. This replaces it with the right
sizes from the .ico file. Any failure just leaves the browser's icon in place.
"""
import ctypes
import os
import threading
import time
from ctypes import wintypes

from owlback.config import ROOT

ICON = os.path.join(ROOT, 'branding', 'kit', 'icons', 'owlback.ico')
WINDOW_CLASS, TITLE = 'Chrome_WidgetWin_1', 'Owlback'
WM_SETICON, ICON_SMALL, ICON_BIG = 0x80, 0, 1
IMAGE_ICON, LR_LOADFROMFILE, SMTO_ABORTIFHUNG = 1, 0x10, 2
WM_CLOSE, SW_RESTORE = 0x10, 9


def load_user32():
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                           wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsIconic.argtypes = user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    return user32


def find_windows(user32):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        text = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, text, 64)
        if text.value == WINDOW_CLASS:
            user32.GetWindowTextW(hwnd, text, 64)
            if text.value == TITLE:
                found.append(hwnd)
        return True
    user32.EnumWindows(visit, 0)
    return found


def keep_icon(seconds):
    """Apply the icon for a while: the browser sets its own when the page loads."""
    user32, icons = load_user32(), {}
    end = time.time() + seconds
    while time.time() < end:
        for hwnd in find_windows(user32):
            scale = (user32.GetDpiForWindow(hwnd) or 96) / 96
            for kind, base in ((ICON_SMALL, 16), (ICON_BIG, 32)):
                size = round(base * scale)
                if size not in icons:
                    icons[size] = user32.LoadImageW(None, ICON, IMAGE_ICON, size, size, LR_LOADFROMFILE)
                if icons[size]:
                    user32.SendMessageTimeoutW(hwnd, WM_SETICON, kind, icons[size], SMTO_ABORTIFHUNG, 500, None)
        time.sleep(1)


def apply_icon(seconds=20):
    """Icons belong to this process, which lives for as long as the window does."""
    threading.Thread(target=keep_icon, args=(seconds,), daemon=True).start()


def bring_to_front():
    """Show an open window in front of the others. False if none is open."""
    user32 = load_user32()
    windows = find_windows(user32)
    if windows:
        if user32.IsIconic(windows[0]):
            user32.ShowWindow(windows[0], SW_RESTORE)
        user32.SetForegroundWindow(windows[0])
    return bool(windows)


def close_all():
    """As their close button does."""
    user32 = load_user32()
    for hwnd in find_windows(user32):
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
