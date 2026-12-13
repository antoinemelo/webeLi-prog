"""Assemble le site signé du commit et ses dépendances pour la plateforme courante."""
import argparse
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import sysconfig
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tec_release


def build(output, preview):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        source = subprocess.check_output(["git", "archive", "--format=zip", "HEAD"], cwd=ROOT)
        raw, files = tec_release.payload(source)
        with ZipFile(io.BytesIO(source)) as archive:
            signature = archive.read("RELEASE.sig")
        tec_release.verify_signature(raw, signature)
        info = tec_release.manifest(raw)
        if preview:
            files = {name: (ROOT / name).read_bytes() for name in files}
            info.update(files={name: tec_release.sha(content) for name, content in files.items()}, preview=True)
            metadata = {"RELEASE.json": json.dumps(info).encode()}
        else:
            sources = subprocess.check_output(["git", "ls-tree", "-r", "-z", "HEAD", "--", "desktop",
                                               ".github/workflows/desktop.yml"], cwd=ROOT)
            if tec_release.sha(sources) != info.get("desktop_sources"):
                raise SystemExit("Le manifeste signé ne correspond pas aux sources du bureau. Pour un essai local, utilisez --preview.")
            subprocess.run(["git", "diff", "--quiet", "HEAD", "--", "desktop", *tec_release.LAUNCHERS], cwd=ROOT, check=True)
            metadata = {"RELEASE.json": raw, "RELEASE.sig": signature}
        site = work / "site"
        for name, content in (files | metadata).items():
            dest = site / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
        options = [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--windowed", "--name", "TECd",
            "--workpath", str(work / "build"), "--specpath", str(work), "--distpath", str(output),
            "--paths", str(ROOT), "--add-data", f"{site}:site", "--osx-bundle-identifier", "li.webe.tec",
            "--icon", str(site / "assets/images" / ("tec-favicon.ico" if sys.platform == "win32" else "tec-512.png")),
        ]
        licenses = work / "Licences"
        shutil.copytree(ROOT / "desktop/licences", licenses)
        python_license = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
        if python_license.exists():
            shutil.copyfile(python_license, licenses / "CPython.txt")
        options.extend(["--additional-hooks-dir", str(ROOT / "desktop/hooks")])
        if sys.platform.startswith("linux"):
            library = Path(os.environ.get("TEC_BUILD_LIBRARY_DIR", "/usr/lib/x86_64-linux-gnu")) / "libxcb-cursor.so.0"
            if not library.is_file():
                raise SystemExit("Installez libxcb-cursor0 sur la machine de construction ou indiquez TEC_BUILD_LIBRARY_DIR.")
            options.extend(["--add-binary", f"{library}:."])
        import importlib.metadata
        for package in ("PySide6", "PySide6_Essentials", "PySide6_Addons", "shiboken6", "cryptography", "cffi", "certifi", "PyInstaller"):
            dist = importlib.metadata.distribution(package)
            for path in dist.files or []:
                if not any(word in path.name.lower() for word in ("license", "copying", "notice", "credits", "attribution")):
                    continue
                dest = licenses / package / str(path).replace("..", "_")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(path), dest)
        shutil.copyfile(ROOT / "desktop/NOTICE.md", licenses / "TEC.md")
        options.extend(["--add-data", f"{licenses}:Licences", str(ROOT / "desktop/app.py")])
        subprocess.run(options, cwd=ROOT, check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "dist/desktop")
    parser.add_argument("--preview", action="store_true", help="Construire un essai local avec les changements en cours.")
    args = parser.parse_args()
    build(args.output.resolve(), args.preview)
