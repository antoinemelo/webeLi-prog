"""Assemble le site signé du commit et ses dépendances pour la plateforme courante."""
import argparse
import io
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import sysconfig
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tec_release
from scripts.tec import git_archive


def build(output, preview):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        source = git_archive("HEAD")
        raw, files = tec_release.payload(source)
        with ZipFile(io.BytesIO(source)) as archive:
            signature = archive.read("RELEASE.sig")
        tec_release.verify_signature(raw, signature)
        info = tec_release.manifest(raw)
        if preview:
            # A preview must include new workshop resources and omit deleted ones.
            paths = subprocess.check_output(
                ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
            ).decode().split("\0")
            files = {name: (ROOT / name).read_bytes() for name in paths
                     if tec_release.managed(name) and (ROOT / name).is_file()}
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
        for module in ("PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy", "cefpython3",
                       "webview.platforms.qt", "webview.platforms.cef"):
            options.extend(["--exclude-module", module])
        if sys.platform == "win32":
            options.extend(["--hidden-import", "webview.platforms.winforms", "--hidden-import", "webview.platforms.edgechromium"])
        elif sys.platform == "darwin":
            options.extend(["--hidden-import", "webview.platforms.cocoa",
                            "--add-data", f"{ROOT / 'desktop/mac-file-panel.js'}:desktop"])
        licenses = work / "Licences"
        licenses.mkdir()
        python_license = Path(sysconfig.get_path("stdlib")) / "LICENSE.txt"
        if python_license.exists():
            shutil.copyfile(python_license, licenses / "CPython.txt")
        # On Debian/Ubuntu the Tcl/Tk notices live outside the runtime directories.
        for component in ("tcl", "tk"):
            notice = Path(f"/usr/share/doc/lib{component}8.6/copyright")
            if notice.is_file():
                shutil.copyfile(notice, licenses / (component + ".txt"))
        import importlib.metadata
        packages = ["cryptography", "cffi", "certifi", "websockets", "PyInstaller"]
        if sys.platform in {"win32", "darwin"}:
            packages.extend(["pywebview", "bottle", "proxy_tools", "typing_extensions"])
            if sys.platform == "win32":
                packages.extend(["pythonnet", "clr-loader"])
            else:
                packages.extend(d.metadata["Name"] for d in importlib.metadata.distributions()
                                if d.metadata["Name"].lower().startswith("pyobjc"))
        for package in packages:
            dist = importlib.metadata.distribution(package)
            for path in dist.files or []:
                if not any(word in path.name.lower() for word in ("license", "copying", "notice", "credits", "attribution")):
                    continue
                dest = licenses / package / str(path).replace("..", "_")
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(dist.locate_file(path), dest)
        shutil.copyfile(ROOT / "desktop/NOTICE.md", licenses / "TEC.md")
        options.extend(["--add-data", f"{licenses}:Licences"])
        for script in ("browser.js", "documents.js", "worker.js", "window-check.js", "gtk-window.js"):
            options.extend(["--add-data", f"{ROOT / 'desktop' / script}:desktop"])
        options.append(str(ROOT / "desktop/app.py"))
        subprocess.run(options, cwd=ROOT, check=True)
        if sys.platform == "darwin":
            # WKWebView connects to the two loopback origins of this signed app.
            app = output / "TECd.app"
            plist = app / "Contents/Info.plist"
            version = info["version"]
            info = plistlib.loads(plist.read_bytes())
            number = ".".join(map(str, tec_release.version_key(version)))
            info.update(CFBundleName="TECd", CFBundleDisplayName="TECd", CFBundleShortVersionString=number,
                        CFBundleVersion=number)
            credits = app / "Contents/Resources/Credits.html"
            credits.write_text(f'<!doctype html><meta charset="utf-8"><p>Les ateliers de WebeLi pour la classe.</p>'
                              f'<p>Édition {version}</p><p><a href="https://webe.li/tec/">webe.li/tec</a></p>',
                              encoding="utf-8")
            info["CFBundleDocumentTypes"] = [{"CFBundleTypeName": "Script Python", "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Alternate", "LSItemContentTypes": ["public.python-script"],
                "CFBundleTypeExtensions": ["py"]}]
            info["NSAppTransportSecurity"] = {"NSExceptionDomains": {
                host: {"NSExceptionAllowsInsecureHTTPLoads": True} for host in ("127.0.0.1", "localhost")}}
            plist.write_bytes(plistlib.dumps(info))
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", str(app)], check=True)
            subprocess.run(["/usr/bin/codesign", "--verify", "--strict", str(app)], check=True)
        if sys.platform.startswith("linux"):
            for script in ("Installer-TECd.sh", "Desinstaller-TECd.sh"):
                shutil.copy2(ROOT / "desktop" / script, output / "TECd" / script)
        elif sys.platform == "win32":
            shutil.copy2(ROOT / "desktop/Associer-Python.cmd", output / "TECd/Associer-Python.cmd")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=ROOT / "dist/desktop")
    parser.add_argument("--preview", action="store_true", help="Construire un essai local avec les changements en cours.")
    args = parser.parse_args()
    build(args.output.resolve(), args.preview)
