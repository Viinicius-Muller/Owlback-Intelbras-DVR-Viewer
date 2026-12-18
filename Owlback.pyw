#!python3.12
"""Open Owlback in its own window (double click)."""
import os
import subprocess
import sys
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def open_window(url):
    roots = [os.environ.get(v, '') for v in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')]
    for tail in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
        for root in roots:
            exe = os.path.join(root, tail)
            if root and os.path.isfile(exe):
                subprocess.Popen([exe, f'--app={url}', '--window-size=1440,900'])
                window_icon.apply()
                return
    webbrowser.open(url)


try:
    from owlback import server, window_icon
    server.serve(on_ready=open_window)
except Exception as e:
    import tkinter.messagebox as mb
    mb.showerror('Owlback', f'Não foi possível abrir o leitor:\n{e}')
