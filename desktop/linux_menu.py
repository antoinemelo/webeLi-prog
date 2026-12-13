"""Installation personnelle de TECd dans le menu freedesktop."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from tec_release import ReleaseError, installed, write, version_key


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
    return write_entry(app, data_home)


def write_entry(app, data_home, origin=None):
    entry = data_home / "applications/li.webe.tecd.desktop"
    launcher = exec_argument(app)
    if origin:
        launcher += " --installation-origine " + exec_argument(origin)
    text = ("[Desktop Entry]\nVersion=1.0\nType=Application\nName=TECd\n"
            "Comment=Ateliers de programmation, de rédaction et de dactylographie\n"
            f"Exec={launcher} -- %f\nIcon=li.webe.tecd\nStartupWMClass=li.webe.tecd\nTerminal=false\nCategories=Education;Development;\n"
            "MimeType=text/x-python;text/x-python3;\n"
            "Actions=Uninstall;\n\n[Desktop Action Uninstall]\nName=Désinstaller TECd\n"
            f"Exec={exec_argument(app)} --desinstaller-menu\n")
    if entry.is_file() and entry.read_bytes() == text.encode():
        return entry
    write(entry, text.encode(), 0o644)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(entry.parent)], check=False)
    return entry


def refresh_updated_entry(app, origin, data_home):
    entry = data_home / "applications/li.webe.tecd.desktop"
    if origin.parent != data_home / "tecd-programmes" or not entry.is_file():
        return
    registered = exec_argument(origin / "TECd/TECd")
    source_arg = " --installation-origine " + exec_argument(origin) + " -- %f"
    command = next((line[5:] for line in entry.read_text(encoding="utf-8").splitlines()
                    if line.startswith("Exec=")), "")
    if command in (registered, registered + " -- %f") or command.endswith(source_arg):
        write_entry(app, data_home, origin)


def uninstall(data_home):
    base = data_home / "tecd-programmes"
    targets = []
    folders = []
    if base.is_dir() and not base.is_symlink():
        for version in base.iterdir():
            folder = version / "TECd"
            if version.is_symlink() or folder.is_symlink() or not folder.is_dir():
                continue
            try:
                version_key(version.name)
                manifest = installed(folder / "_internal/site")
                if not manifest or manifest["version"] != version.name:
                    continue
            except (OSError, ValueError, KeyError, ReleaseError):
                continue
            for name in ("TECd", "_internal", "Installer-TECd.sh", "Desinstaller-TECd.sh"):
                path = folder / name
                if path.exists():
                    targets.append(path)
            folders.extend([folder, version])
    for process in Path("/proc").iterdir():
        if not process.name.isdecimal() or int(process.name) in {os.getpid(), os.getppid()}:
            continue
        try:
            if Path(os.readlink(process / "exe")) in targets:
                raise ValueError("Fermez TECd avant de le désinstaller.")
        except OSError:
            continue
    targets.extend(p for p in (data_home / "applications/li.webe.tecd.desktop",
                               data_home / "icons/hicolor/192x192/apps/li.webe.tecd.png") if p.is_file())
    if targets:
        from desktop.system_browser import system_environment
        subprocess.run(["gio", "trash", "--", *map(str, targets)], env=system_environment(), check=True)
    for directory in [*folders, base]:
        try:
            directory.rmdir()
        except OSError:
            pass  # Preserve nonempty directories, e.g. an individual pupil's workspace.
