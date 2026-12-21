#!python3.12
"""Open Owlback in its own window (double click)."""
import json
import os
import subprocess
import sys
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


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


def opening_failed():
    """In the chosen language. Nothing of owlback is used: importing it may be what failed."""
    try:
        with open(os.path.join(ROOT, 'config.json'), encoding='utf-8') as f:
            language = json.load(f).get('language', 'pt-BR')
        with open(os.path.join(ROOT, 'web', 'lang', f'{os.path.basename(language)}.json'), encoding='utf-8') as f:
            return json.load(f)['app.openingFailed']
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return 'Não foi possível abrir o leitor:'


try:
    from owlback import server, window_icon
    server.serve(on_ready=open_window)
except Exception as e:
    import tkinter.messagebox as mb
    mb.showerror('Owlback', f'{opening_failed()}\n{e}')
