"""Windows' folder dialog, in a separate process because tkinter needs the main thread."""
import json
import os
import subprocess
import sys

from owlback.config import FROZEN
from owlback.ffmpeg import NO_WINDOW

PICK_FOLDER = '--pick-folder'   # Owlback.exe has no Python to run SCRIPT with: it runs SCRIPT itself when given this
SCRIPT = '''
import json, sys, tkinter as tk
from tkinter import filedialog
root = tk.Tk()
root.withdraw()
root.attributes("-topmost", True)
path = filedialog.askdirectory(parent=root, title=sys.argv[1], initialdir=sys.argv[2], mustexist=True)
sys.stdout.write(json.dumps(path or ""))
'''


def pick_folder(title, start):
    """The chosen folder, or '' if the user gave up."""
    command = [sys.executable, PICK_FOLDER] if FROZEN else [sys.executable, '-I', '-c', SCRIPT]
    result = subprocess.run([*command, title, start], stdout=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    path = json.loads(result.stdout or b'""')
    return os.path.normpath(path) if path else ''
