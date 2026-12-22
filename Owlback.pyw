#!python3.12
"""Open Owlback in its own window (double click). It is also what Owlback.exe runs."""
import json
import os
import subprocess
import sys
import webbrowser

ROOT = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))    # _MEIPASS: in Owlback.exe
sys.path.insert(0, ROOT)


def open_window(url):
    roots = [os.environ.get(v, '') for v in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')]
    for tail in (r'Microsoft\Edge\Application\msedge.exe', r'Google\Chrome\Application\chrome.exe'):
        for root in roots:
            exe = os.path.join(root, tail)
            if root and os.path.isfile(exe):
                subprocess.Popen([exe, f'--app={url}', '--window-size=1440,900'])
                browser_window.apply_icon()
                return
    webbrowser.open(url)


def opening_failed():
    """In the chosen language. Nothing of owlback is used: importing it may be what failed."""
    try:
        config = os.path.join(os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'Owlback', 'config.json')
        if not os.path.exists(config):
            config = os.path.join(ROOT, 'config.json')     # where it was before
        with open(config, encoding='utf-8') as f:
            language = json.load(f).get('language', 'pt-BR')
        with open(os.path.join(ROOT, 'web', 'lang', f'{os.path.basename(language)}.json'), encoding='utf-8') as f:
            return json.load(f)['app.openingFailed']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 'Não foi possível abrir o leitor:'


if sys.argv[1:2] == ['--pick-folder']:     # Owlback.exe asking itself for the folder dialog: see folder_picker
    from owlback.folder_picker import SCRIPT
    del sys.argv[1]
    exec(SCRIPT)
    sys.exit()

try:
    from owlback import browser_window, server, tray
    if not tray.ask_running_to_open():      # already running, in the tray: it shows its window
        server.serve(on_ready=open_window, tray=True)
except Exception as e:
    import tkinter.messagebox as mb
    mb.showerror('Owlback', f'{opening_failed()}\n{e}')
