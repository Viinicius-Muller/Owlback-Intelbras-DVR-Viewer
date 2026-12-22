"""The Owlback icon in the notification area, next to the clock.

While it is there, closing the window leaves Owlback running: clicking the icon
shows the window again, and its menu quits. A hidden window receives the clicks;
a second start of Owlback finds it and asks it for the window instead of starting
again. Any failure of the icon itself just leaves no icon.
"""
import contextlib
import ctypes
import threading
from ctypes import wintypes

WINDOW_CLASS, TOOLTIP = 'OwlbackTray', 'Owlback'
WM_NULL, WM_DESTROY, WM_CLOSE, WM_LBUTTONUP, WM_RBUTTONUP = 0x0000, 0x0002, 0x0010, 0x0202, 0x0205
WM_ICON, WM_OPEN = 0x8001, 0x8002   # WM_APP + n: a click on the icon, a second start asking for the window
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x1, 0x2, 0x4
IMAGE_ICON, LR_LOADFROMFILE, SM_CXSMICON = 1, 0x10, 49
MF_STRING, MF_SEPARATOR, TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x0, 0x800, 0x2, 0x100
OPEN, QUIT = 1, 2                   # menu items
ASFW_ANY = 0xFFFFFFFF               # any process may bring its window to the front, once
PER_MONITOR_AWARE = -4              # the icon at the size of the screen, not enlarged from 16 pixels
WAIT = 5                            # seconds, at most, for the icon's thread to start or end

LRESULT = wintypes.LPARAM
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [('style', wintypes.UINT), ('lpfnWndProc', WNDPROC), ('cbClsExtra', ctypes.c_int),
                ('cbWndExtra', ctypes.c_int), ('hInstance', wintypes.HINSTANCE), ('hIcon', wintypes.HICON),
                ('hCursor', wintypes.HANDLE), ('hbrBackground', wintypes.HBRUSH),
                ('lpszMenuName', wintypes.LPCWSTR), ('lpszClassName', wintypes.LPCWSTR)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('hWnd', wintypes.HWND), ('uID', wintypes.UINT),
                ('uFlags', wintypes.UINT), ('uCallbackMessage', wintypes.UINT), ('hIcon', wintypes.HICON),
                ('szTip', wintypes.WCHAR * 128), ('dwState', wintypes.DWORD), ('dwStateMask', wintypes.DWORD),
                ('szInfo', wintypes.WCHAR * 256), ('uVersion', wintypes.UINT),
                ('szInfoTitle', wintypes.WCHAR * 64), ('dwInfoFlags', wintypes.DWORD),
                ('guidItem', ctypes.c_byte * 16), ('hBalloonIcon', wintypes.HICON)]


HWND, UINT, INT, BOOL, TEXT = wintypes.HWND, wintypes.UINT, ctypes.c_int, wintypes.BOOL, wintypes.LPCWSTR
MESSAGE = ctypes.POINTER(wintypes.MSG)
USER32 = {                          # function: (result, *arguments)
    'RegisterClassW': (wintypes.ATOM, ctypes.POINTER(WNDCLASSW)),
    'UnregisterClassW': (BOOL, TEXT, wintypes.HINSTANCE),
    'CreateWindowExW': (HWND, wintypes.DWORD, TEXT, TEXT, wintypes.DWORD, INT, INT, INT, INT, HWND,
                        wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID),
    'DefWindowProcW': (LRESULT, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM),
    'DestroyWindow': (BOOL, HWND),
    'FindWindowW': (HWND, TEXT, TEXT),
    'PostMessageW': (BOOL, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM),
    'RegisterWindowMessageW': (UINT, TEXT),
    'GetMessageW': (BOOL, MESSAGE, HWND, UINT, UINT),
    'TranslateMessage': (BOOL, MESSAGE),
    'DispatchMessageW': (LRESULT, MESSAGE),
    'PostQuitMessage': (None, INT),
    'GetSystemMetrics': (INT, INT),
    'LoadImageW': (wintypes.HANDLE, wintypes.HINSTANCE, TEXT, UINT, INT, INT, UINT),
    'DestroyIcon': (BOOL, wintypes.HICON),
    'CreatePopupMenu': (wintypes.HMENU,),
    'AppendMenuW': (BOOL, wintypes.HMENU, UINT, ctypes.c_size_t, TEXT),
    'SetMenuDefaultItem': (BOOL, wintypes.HMENU, UINT, UINT),
    'TrackPopupMenu': (BOOL, wintypes.HMENU, UINT, INT, INT, INT, HWND, wintypes.LPVOID),
    'DestroyMenu': (BOOL, wintypes.HMENU),
    'GetCursorPos': (BOOL, ctypes.POINTER(wintypes.POINT)),
    'SetForegroundWindow': (BOOL, HWND),
    'AllowSetForegroundWindow': (BOOL, wintypes.DWORD),
}
SHELL32 = {'Shell_NotifyIconW': (BOOL, wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW))}


def load(name, signatures):
    """The library with the types of its functions: handles keep all their 64 bits."""
    library = ctypes.WinDLL(name, use_last_error=True)
    for function, (result, *arguments) in signatures.items():
        getattr(library, function).restype = result
        getattr(library, function).argtypes = arguments
    return library


def ask_running_to_open():
    """Ask the Owlback already in the tray to show its window. False if there is none."""
    user32 = load('user32', USER32)
    hwnd = user32.FindWindowW(WINDOW_CLASS, None)
    if not hwnd:
        return False
    user32.AllowSetForegroundWindow(ASFW_ANY)
    return bool(user32.PostMessageW(hwnd, WM_OPEN, 0, 0))


class Tray:
    """The icon, shown and hidden from any thread. A thread of its own creates it and handles its clicks.

    labels() gives the menu's texts (open, quit) each time it opens, so they follow the chosen language.
    on_open and on_quit run in that thread. Choosing quit removes the icon before calling on_quit.
    """

    def __init__(self, icon_path, labels, on_open, on_quit):
        self.icon_path, self.labels, self.on_open, self.on_quit = icon_path, labels, on_open, on_quit
        self.user32, self.shell32 = load('user32', USER32), load('shell32', SHELL32)
        self.lock, self.thread = threading.Lock(), None
        self.hwnd = self.icon = None
        self.taskbar_created = self.user32.RegisterWindowMessageW('TaskbarCreated')   # Explorer restarted
        self.window_procedure = WNDPROC(self.handle)    # kept: Windows calls it while the window exists

    def show(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            created = threading.Event()
            self.thread = threading.Thread(target=self.run, args=(created,), daemon=True)
            self.thread.start()
            created.wait(WAIT)

    def hide(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                self.user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
                self.thread.join(WAIT)

    # ------------------------------------------------ in the icon's thread

    def run(self, created):
        try:
            self.hwnd = self.create_window()
        finally:
            created.set()
        if self.hwnd:
            self.add_icon()
            self.handle_messages()
        self.user32.UnregisterClassW(WINDOW_CLASS, None)    # the next one comes with the procedure of its Tray

    def create_window(self):
        """Hidden, but not message-only: those neither hear that Explorer restarted nor show a menu."""
        with contextlib.suppress(AttributeError):           # before Windows 10 1607
            self.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(PER_MONITOR_AWARE))
        size = self.user32.GetSystemMetrics(SM_CXSMICON)
        self.icon = self.user32.LoadImageW(None, self.icon_path, IMAGE_ICON, size, size, LR_LOADFROMFILE)
        self.user32.RegisterClassW(ctypes.byref(WNDCLASSW(lpfnWndProc=self.window_procedure,
                                                          lpszClassName=WINDOW_CLASS)))
        return self.user32.CreateWindowExW(0, WINDOW_CLASS, None, 0, 0, 0, 0, 0, None, None, None, None)

    def handle_messages(self):
        """Until the window is destroyed."""
        message = wintypes.MSG()
        while self.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            self.user32.TranslateMessage(ctypes.byref(message))
            self.user32.DispatchMessageW(ctypes.byref(message))

    def notify_data(self):
        return NOTIFYICONDATAW(cbSize=ctypes.sizeof(NOTIFYICONDATAW), hWnd=self.hwnd, uID=1,
                               uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP, uCallbackMessage=WM_ICON,
                               hIcon=self.icon, szTip=TOOLTIP)

    def add_icon(self):
        self.shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self.notify_data()))

    def handle(self, hwnd, message, wparam, lparam):
        if message == WM_OPEN or (message == WM_ICON and lparam == WM_LBUTTONUP):
            self.open()
        elif message == WM_ICON and lparam == WM_RBUTTONUP:
            self.show_menu()
        elif message == self.taskbar_created:
            self.add_icon()                 # the new Explorer has none of the icons the old one had
        elif message == WM_DESTROY:
            self.shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self.notify_data()))
            self.user32.DestroyIcon(self.icon)
            self.user32.PostQuitMessage(0)
        else:
            return self.user32.DefWindowProcW(hwnd, message, wparam, lparam)
        return 0

    def open(self):
        self.user32.AllowSetForegroundWindow(ASFW_ANY)      # so the window comes to the front
        self.on_open()

    def show_menu(self):
        open_label, quit_label = self.labels()
        menu = self.user32.CreatePopupMenu()
        self.user32.AppendMenuW(menu, MF_STRING, OPEN, open_label)
        self.user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        self.user32.AppendMenuW(menu, MF_STRING, QUIT, quit_label)
        self.user32.SetMenuDefaultItem(menu, OPEN, False)
        cursor = wintypes.POINT()
        self.user32.GetCursorPos(ctypes.byref(cursor))
        self.user32.SetForegroundWindow(self.hwnd)          # or the menu stays open after a click elsewhere
        choice = self.user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD, cursor.x, cursor.y, 0,
                                            self.hwnd, None)
        self.user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        self.user32.DestroyMenu(menu)
        if choice == OPEN:
            self.open()
        elif choice == QUIT:
            self.user32.DestroyWindow(self.hwnd)            # the icon goes at once; a new start finds no window
            self.on_quit()
