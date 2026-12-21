# PyInstaller: Owlback.exe and the folder it needs. Run by build.ps1.
import os

ROOT = os.path.dirname(SPECPATH)
ICON = os.path.join(ROOT, 'branding', 'kit', 'icons', 'owlback.ico')

a = Analysis(
    [os.path.join(ROOT, 'Owlback.pyw')],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, 'web'), 'web'), (ICON, os.path.join('branding', 'kit', 'icons'))],
    hiddenimports=['tkinter.filedialog'],       # only in the folder dialog, which is run from a string
    excludes=['unittest', 'pydoc', 'doctest'],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='Owlback', icon=ICON, console=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name='Owlback', upx=False)
