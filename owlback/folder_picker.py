"""Windows' folder dialog, in a separate process because tkinter needs the main thread."""
import json
import os
import subprocess
import sys

from owlback.ffmpeg import NO_WINDOW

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
    result = subprocess.run([sys.executable, '-I', '-c', SCRIPT, title, start], stdout=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    path = json.loads(result.stdout or b'""')
    return os.path.normpath(path) if path else ''
