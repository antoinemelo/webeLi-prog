"""Crée ou extrait l’archive portable de la plateforme de construction."""
import argparse
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from desktop.updates import executable, extract_linux, package_name, validate_zip


def pack(directory):
    target = directory / package_name()
    if not executable(directory).is_file():
        raise ValueError("Exécutable TECd absent.")
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        staged = Path(tmp) / target.name
        write_archive(directory, staged)
        staged.replace(target)
    print(f"{target} · {target.stat().st_size / 2**20:.1f} Mio", flush=True)


def write_archive(directory, target):
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/ditto", "-c", "-k", "--keepParent", str(directory / "TECd.app"), str(target)], check=True)
    elif sys.platform == "win32":
        with ZipFile(target, "w", ZIP_DEFLATED, compresslevel=5) as archive:
            for path in sorted((directory / "TECd").rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(directory))
    else:
        with tarfile.open(target, "w:gz", compresslevel=5) as archive:
            archive.add(directory / "TECd", arcname="TECd")


def unpack(package, dest):
    dest.mkdir(parents=True, exist_ok=True)
    if package.name.endswith(".tar.gz"):
        extract_linux(package, dest)
    else:
        with ZipFile(package) as archive:
            validate_zip(archive)
            if sys.platform == "win32":
                archive.extractall(dest)
        if sys.platform == "darwin":
            subprocess.run(["/usr/bin/ditto", "-x", "-k", str(package), str(dest)], check=True)
    return executable(dest)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--extract", type=Path)
    args = p.parse_args()
    if args.extract:
        unpack(args.directory / package_name(), args.extract)
    else:
        pack(args.directory)
