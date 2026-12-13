"""Installation personnelle de TECd dans le menu freedesktop."""
import os
from pathlib import Path
import shutil
import tempfile

from tec_release import write, version_key


def exec_argument(path):
    value = str(path)
    if any(c in value for c in "\r\n\0"):
        raise ValueError("Chemin incompatible avec le menu des applications.")
    for char in ('\\', '"', '`', '$'):
        value = value.replace(char, '\\' + char)
    return '"' + value.replace('\\', '\\\\').replace('%', '%%') + '"'


def install(program, version, data_home):
    version_key(version)
    base = data_home / "tecd-programmes"
    base.mkdir(parents=True, exist_ok=True)
    dest = base / version
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=base) as tmp:
            stage = Path(tmp) / "version"
            shutil.copytree(program.parent, stage / "TECd", symlinks=True)
            stage.rename(dest)
    app = dest / "TECd" / "TECd"
    if not app.is_file() or not os.access(app, os.X_OK):
        raise ValueError("La copie de TECd est incomplète.")
    icon = data_home / "icons/hicolor/192x192/apps/li.webe.tecd.png"
    write(icon, (app.parent / "_internal/site/assets/images/tec-192.png").read_bytes())
    entry = data_home / "applications/li.webe.tecd.desktop"
    text = ("[Desktop Entry]\nVersion=1.0\nType=Application\nName=TECd\n"
            "Comment=Ateliers de programmation, de rédaction et de dactylographie\n"
            f"Exec={exec_argument(app)}\nIcon=li.webe.tecd\nTerminal=false\nCategories=Education;Development;\n")
    write(entry, text.encode(), 0o644)
    return entry
