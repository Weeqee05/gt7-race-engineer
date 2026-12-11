"""Stage documentation, dependency notices and an exact NSIS uninstall file list."""

import shutil
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def stage():
    app = ROOT / "dist" / "GT7RaceEngineer"
    if not (app / "GT7RaceEngineer.exe").is_file():
        raise RuntimeError("Сначала соберите Windows EXE")
    shutil.copy2(ROOT / "README.md", app / "README.md")
    shutil.copytree(ROOT / "docs", app / "docs", dirs_exist_ok=True)
    notices = app / "Licenses"
    notices.mkdir(exist_ok=True)
    for f in (ROOT / "gt7" / "assets").glob("NOTICE-*.txt"):
        shutil.copy2(f, notices / f.name)
    for name in (
        "numpy",
        "pyqtgraph",
        "pycryptodome",
        "PySide6",
        "PySide6-Essentials",
        "PySide6-Addons",
        "shiboken6",
        "pyinstaller",
    ):
        dist = metadata.distribution(name)
        for f in dist.files or ():
            if ".dist-info/" not in f.as_posix() or f.suffix.lower() not in (
                ".txt",
                ".rst",
                ".md",
                "",
            ):
                continue
            if not any(
                word in f.name.lower()
                for word in ("license", "copying", "lgpl", "gpl", "copyright", "bsd", "apache")
            ):
                continue
            src = Path(dist.locate_file(f))
            if src.is_file():
                shutil.copy2(src, notices / (name + "-" + f.name))
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        shutil.copy2(python_license, notices / "Python-LICENSE.txt")

    def nsis_path(p):
        return "$INSTDIR\\" + str(p.relative_to(app)).replace("/", "\\").replace("$", "$$")

    entries = list(app.rglob("*"))
    files = [f'Delete "{nsis_path(p)}"' for p in entries if p.is_file()]
    dirs = [
        f'RMDir "{nsis_path(p)}"'
        for p in sorted(entries, key=lambda p: -len(p.parts))
        if p.is_dir()
    ]
    out = ROOT / "build" / "uninstall-files.nsh"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(files + dirs) + "\n", encoding="utf-8-sig")


if __name__ == "__main__":
    stage()
