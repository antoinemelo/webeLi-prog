"""Installation côte à côte d’une distribution officielle dans un dossier accessible."""
import hashlib
import errno
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

import tec_release as release


def package_name():
    if sys.platform == "darwin":
        arch = "arm64" if platform.machine() == "arm64" else "x64"
        return f"TECd-macOS-{arch}.zip"
    return "TECd-Windows-x64.zip" if sys.platform == "win32" else "TECd-Debian-amd64.tar.gz"


def executable(folder):
    if sys.platform == "darwin":
        return folder / "TECd.app" / "Contents" / "MacOS" / "TECd"
    return folder / "TECd" / ("TECd.exe" if sys.platform == "win32" else "TECd")


def latest():
    data = json.loads(release.download(f"https://api.github.com/repos/{release.REPO}/releases/latest", 256000))
    version = data["tag_name"].removeprefix("v")
    release.version_key(version)
    for asset in data["assets"]:
        if asset["name"] == package_name():
            digest = (asset.get("digest") or "").removeprefix("sha256:")
            if len(digest) != 64 or len(bytes.fromhex(digest)) != 32:
                raise release.ReleaseError("L’archive GitHub ne contient pas d’empreinte SHA-256 valide.")
            return version, digest, asset
    raise release.ReleaseError("Le paquet de cette plateforme n’est pas encore disponible.")


def installed_version(folder, key):
    site = (folder / "TECd.app/Contents/Resources/site" if sys.platform == "darwin"
            else folder / "TECd/_internal/site")
    raw = (site / release.MANIFEST).read_bytes()
    release.verify_signature(raw, (site / "RELEASE.sig").read_bytes(), key)
    return release.manifest(raw)["version"]


def validate_zip(archive):
    for info in archive.infolist():
        path = PurePosixPath(info.filename)
        if (path.is_absolute() or not path.parts or path.parts[0] not in {"TECd", "TECd.app", "__MACOSX"}
                or ".." in path.parts or "\\" in info.filename or ":" in info.filename):
            raise ValueError("Chemin inattendu dans le paquet.")
        if stat.S_ISLNK(info.external_attr >> 16):
            if sys.platform != "darwin":
                raise ValueError("Lien inattendu dans le paquet Windows.")
            target = archive.read(info).decode()
            normalized = PurePosixPath(os.path.normpath(str(path.parent / target)))
            if normalized.is_absolute() or normalized.parts[:1] != path.parts[:1]:
                raise ValueError("Lien extérieur au paquet.")


def extract_linux(package, destination):
    # PyInstaller needs relative library symlinks. Create them only after all regular files.
    links = []
    if any(destination.iterdir()):
        raise ValueError("Choisissez un dossier vide pour extraire TECd.")
    root = (destination / "TECd").resolve()
    total = 0
    with tarfile.open(package, "r|gz") as archive:
        for index, item in enumerate(archive):
            path = PurePosixPath(item.name)
            if (not path.parts or path.parts[0] != "TECd" or ".." in path.parts
                    or "\\" in item.name or index > 20000):
                raise ValueError("Chemin inattendu dans le paquet Debian.")
            dest = destination / path
            if item.isdir():
                dest.mkdir(parents=True, exist_ok=True)
            elif item.isfile():
                total += item.size
                if total > 3 * 1024**3:
                    raise ValueError("Archive Debian trop volumineuse.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with archive.extractfile(item) as src, dest.open("xb") as out:
                    shutil.copyfileobj(src, out, length=1024 * 1024)
                dest.chmod(0o755 if item.mode & 0o111 else 0o644)
            elif item.issym() and not Path(item.linkname).is_absolute():
                links.append((dest, item.linkname))
            else:
                raise ValueError("Entrée inattendue dans le paquet Debian.")
    for dest, target in links:
        if not (dest.parent / target).resolve().is_relative_to(root):
            raise ValueError("Lien extérieur au paquet Debian.")
        dest.symlink_to(target)


class Updates:
    def __init__(self, root, shared, local, public_key, legacy=None):
        self.current = release.installed(root)["version"]
        package = package_name().split(".")[0]
        self.shared = shared / package
        self.local = local / package
        self.search_dirs = list(dict.fromkeys([self.shared, self.local] + ([legacy / package] if legacy else [])))
        self.key = public_key
        self.installing = threading.Lock()

    @classmethod
    def for_installation(cls, bundle, origin, local):
        personal = local / "versions"
        adjacent = origin / "TEC-Versions"
        configured = os.environ.get("TEC_VERSIONS")
        mac_default = sys.platform == "darwin" and not configured
        shared = personal if mac_default else Path(configured or adjacent)
        return cls(bundle, shared, personal, bundle / release.PUBLIC_KEY, legacy=adjacent if mac_default else None)

    def installed_update(self):
        choices = []
        for base in self.search_dirs:
            try:
                folders = list(base.iterdir())
            except OSError:
                continue
            for folder in folders:
                app = executable(folder)
                if not app.is_file():
                    continue
                try:
                    version = release.version_key(folder.name)
                except release.ReleaseError:
                    continue
                if version > release.version_key(self.current):
                    try:
                        if installed_version(folder, self.key) == folder.name:
                            choices.append((version, folder.name, app))
                    except (OSError, release.ReleaseError):
                        continue
        return max(choices, key=lambda item: item[0])[1:] if choices else None

    def installed_launcher(self):
        ready = self.installed_update()
        return ready[1] if ready else None

    def check(self):
        version, digest, _ = latest()
        return digest, {"version": version}

    def install(self, chosen, report=None):
        if not self.installing.acquire(blocking=False):
            raise release.ReleaseError("Une installation est déjà en cours.")
        try:
            self._install(chosen, report or (lambda *args: None))
        except (BadZipFile, tarfile.TarError, subprocess.SubprocessError, OSError, ValueError, KeyError) as exc:
            raise release.ReleaseError("L’archive n’a pas pu être installée. Vérifiez la connexion et le dossier des versions.") from exc
        finally:
            self.installing.release()

    def _install(self, chosen, report):
        version, digest, asset = latest()
        if digest != chosen or release.version_key(version) <= release.version_key(self.current):
            raise release.ReleaseError("La version proposée a changé. Vérifiez-la à nouveau.")
        ready = self.installed_update()
        if ready and ready[0] == version:
            return
        try:
            self.shared.mkdir(parents=True, exist_ok=True)
            temp = tempfile.TemporaryDirectory(dir=self.shared)
            base = self.shared
        except OSError as exc:
            if exc.errno not in (errno.EROFS, errno.EACCES, errno.EPERM):
                raise
            self.local.mkdir(parents=True, exist_ok=True)
            temp = tempfile.TemporaryDirectory(dir=self.local)
            base = self.local
        with temp as tmp:
            folder = Path(tmp)
            package = folder / "archive"
            filename = package_name()
            url = f"https://github.com/{release.REPO}/releases/download/v{version}/{filename}"
            if asset["browser_download_url"] != url or not 0 < asset["size"] <= 1024**3:
                raise release.ReleaseError("Métadonnées de distribution inattendues.")
            hasher = hashlib.sha256()
            total = 0
            report("download", 0, asset["size"])
            with urlopen(Request(url, headers={"User-Agent": "TEC-desktop"}), timeout=60) as src, package.open("wb") as out:
                while chunk := src.read(1024 * 1024):
                    total += len(chunk)
                    if total > asset["size"]:
                        raise release.ReleaseError("Taille de téléchargement incorrecte.")
                    hasher.update(chunk)
                    out.write(chunk)
                    report("download", total, asset["size"])
            report("verify")
            if total != asset["size"] or hasher.hexdigest() != digest:
                raise release.ReleaseError("Téléchargement incomplet ou empreinte incorrecte.")
            stage = folder / "installation"
            stage.mkdir()
            report("install")
            if filename.endswith(".tar.gz"):
                extract_linux(package, stage)
            else:
                with ZipFile(package) as archive:
                    validate_zip(archive)
                    if sys.platform == "win32":
                        archive.extractall(stage)
                if sys.platform == "darwin":
                    subprocess.run(["/usr/bin/ditto", "-x", "-k", str(package), str(stage)], check=True)
            if installed_version(stage, self.key) != version or not executable(stage).is_file():
                raise release.ReleaseError("La version embarquée ne correspond pas au téléchargement.")
            dest = base / version
            if not dest.exists():
                stage.rename(dest)
            if not executable(dest).is_file() or installed_version(dest, self.key) != version:
                raise release.ReleaseError("L’installation précédente est incomplète.")
