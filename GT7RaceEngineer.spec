# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH)
app = Analysis(
    [str(root / "run_engineer.py")],
    pathex=[str(root)],
    datas=[(str(root / "gt7" / "assets"), "gt7/assets")],
    hiddenimports=[],
    hooksconfig={},
    excludes=["matplotlib", "scipy", "IPython", "OpenGL", "tkinter", "PyQt5", "PyQt6",
              "PySide2", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore"],
    noarchive=False,
)
# Keep Qt's Russian and base translations; the application has a single UI language.
app.datas = [entry for entry in app.datas if not entry[0].endswith(".qm")
             or entry[0].endswith(("_ru.qm", "_en.qm"))]
archive = PYZ(app.pure)
exe = EXE(archive, app.scripts, [], exclude_binaries=True, name="GT7RaceEngineer",
          console=False, debug=False, strip=False, upx=False,
          icon=str(root/"gt7"/"assets"/"icon.ico"), version=str(root/"installer"/"version.txt"))
COLLECT(exe, app.binaries, app.datas, strip=False, upx=False, name="GT7RaceEngineer")
