"""Démarre le lanceur empaqueté et vérifie les ateliers dans un navigateur système."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop.accounts import account_path


def test_browser():
    options = [os.environ.get("CHROME_BIN"), os.environ.get("CHROMIUM_EXECUTABLE")]
    if sys.platform == "win32":
        for key in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            for path in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
                options.append(str(Path(os.environ.get(key, ".")) / path))
    elif sys.platform == "darwin":
        options.append("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    else:
        options.extend(shutil.which(name) for name in ("google-chrome", "chromium", "chromium-browser"))
    for path in options:
        if path and Path(path).is_file():
            return path
    raise RuntimeError("Le test graphique nécessite Chrome ou Chromium installé sur la machine de validation.")


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def verify_mac_close_buttons(program, base):
    local = base / "session bouton rouge"
    data = base / "travaux bouton rouge"
    keys = {"html": "html_editor_code_v1", "javascript": "js_editor_code_v1", "markdown": "md_editor_code_v1",
            "python": "py_editor_code_v1", "sql": "sql_editor_code_v3", "dactylo": "typing_scores"}
    for screen in ("accueil", *keys):
        receipt = base / ("accueil.json" if screen == "accueil" else f"fermer-{screen}.json")
        subprocess.run([str(program), "--donnees", str(data), "--verifier-fenetre", str(receipt)],
                       env=dict(os.environ, TEC_SESSION_DIR=str(local)), check=True, timeout=60)
        report = json.loads(receipt.read_bytes())
        expected = {"ok": True, "path": "/", "tiles": 6} if screen == "accueil" else {"ok": True, "path": f"/labs/{screen}/"}
        if report != expected or any(local.glob("session-*.json")):
            raise RuntimeError(f"Fermeture incomplète depuis {screen} · {report}")
        if screen != "accueil":
            saved = json.loads((data / "travaux.tec.json").read_bytes())["storage"].get(keys[screen])
            if screen == "dactylo":
                if not any(score["rate"] == 0 for score in json.loads(saved or "{}").values()):
                    raise RuntimeError("Score de Dactylo absent après fermeture.")
            elif saved != f"brouillon {screen}":
                raise RuntimeError(f"Brouillon de {screen} absent après fermeture.")
        print(f"Bouton rouge vérifié depuis {screen}.", flush=True)


def verify_documents(program, base, local, data):
    receipt = base / "documents.json"
    # Finder can supply decomposed characters even for a name created in NFC.
    first = base / unicodedata.normalize("NFD", "Élève A.py")
    second = base / "Élève B.py"
    for path in (first, second):
        path.write_bytes(("# " + unicodedata.normalize("NFC", path.name)).encode())
    env = dict(os.environ, TEC_SESSION_DIR=str(local), TEC_DONNEES=str(data))
    cold = [str(program), "--verifier-fenetre", str(receipt), "--", str(first)]
    warm = [str(program), "--"]
    if sys.platform == "darwin":
        app = str(program.parents[2])
        cold = ["/usr/bin/open", "-n", "-W", "-a", app, str(first), "--env", "TEC_SESSION_DIR=" + env["TEC_SESSION_DIR"],
                "--args", "--donnees", env["TEC_DONNEES"], "--verifier-fenetre", str(receipt)]
        warm = ["/usr/bin/open", "-a", app]
    start = time.monotonic()
    process = subprocess.Popen(cold, env=env)
    try:
        for path in (first, second):
            for _ in range(600):
                if path.read_bytes().endswith("# enregistré".encode()):
                    break
                if receipt.is_file() or process.poll() is not None:
                    break
                time.sleep(.1)
            if not path.read_bytes().endswith("# enregistré".encode()):
                details = receipt.read_text() if receipt.is_file() else "Le document n’a pas été enregistré."
                raise RuntimeError(f"{path.name} · {details}")
            print(f"{unicodedata.normalize('NFC', path.name)} ouvert et enregistré en {time.monotonic() - start:.2f} s", flush=True)
            start = time.monotonic()
            subprocess.run([*warm, str(second if path == first else first)], env=env, check=True, timeout=30)
        if process.wait(timeout=40) or not json.loads(receipt.read_bytes())["ok"]:
            raise RuntimeError("Échec du contrôle des fichiers Python.")
        if sys.platform == "darwin":
            saved = json.loads((data / "travaux.tec.json").read_bytes())["storage"]
            if (any(local.glob("session-*.json"))
                    or not saved.get("py_editor_code_v1", "").endswith("# brouillon à la fermeture")
                    or not first.read_bytes().endswith("# enregistré".encode())):
                raise RuntimeError("La fermeture par le bouton rouge n’a pas libéré la session ou conservé le brouillon Python.")
    finally:
        stop(process)


def verify(program):
    if sys.platform == "darwin":
        contents = program.parents[1]
        resources = contents / "Resources"
        version = json.loads((resources / "site/RELEASE.json").read_bytes())["version"]
        plist = plistlib.loads((contents / "Info.plist").read_bytes())
        if (plist.get("CFBundleDisplayName") != "TECd" or not plist.get("CFBundleShortVersionString")
                or version not in (resources / "Credits.html").read_text(encoding="utf-8")
                or not (resources / "desktop/mac-file-panel.js").is_file()):
            raise RuntimeError("Le panneau de fichiers ou les informations À propos de TECd sont incomplets.")
    browser = test_browser()
    if sys.platform.startswith("linux"):
        for script in ("Installer-TECd.sh", "Desinstaller-TECd.sh"):
            path = program.with_name(script)
            if not path.is_file() or not os.access(path, os.X_OK):
                raise RuntimeError(f"Script Debian absent ou non exécutable : {script}")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        local = base / "session fenêtre"
        data = base / "travaux fenêtre"
        if sys.platform == "darwin":
            verify_mac_close_buttons(program, base)
            verify_documents(program, base, local, data)
        else:
            verify_documents(program, base, base / "profil documents", base / "données documents")
        policies = base / "comptes"
        policies.mkdir()
        password = secrets.token_urlsafe(18)
        receipt = base / "fenetre.json"
        env = dict(os.environ, TEC_SESSION_DIR=str(local))
        command = [str(program)]
        if sys.platform == "darwin":
            command = ["/usr/bin/open", "-W", "-n", str(program.parents[2]), "--env",
                       "TEC_SESSION_DIR=" + env["TEC_SESSION_DIR"], "--args"]
        try:
            subprocess.run([*command, "--donnees", str(data), "--postes", str(policies),
                            "--verifier-fenetre", str(receipt)], env=env, check=True, timeout=200)
        except subprocess.SubprocessError as error:
            stage = receipt.with_suffix(".etape")
            details = stage.read_text(encoding="utf-8") if stage.is_file() else "Initialisation du lanceur"
            backend = receipt.with_suffix(".moteur")
            if backend.is_file():
                details += " · " + backend.read_text(encoding="utf-8")
            trace = receipt.with_suffix(".trace")
            if trace.is_file():
                details += "\n" + trace.read_text(encoding="utf-8", errors="replace")[-3500:]
            raise RuntimeError("Dernière étape de la fenêtre TECd : " + details) from error
        if not receipt.is_file():
            stage = receipt.with_suffix(".etape")
            raise RuntimeError("Fenêtre fermée avant validation · " + (stage.read_text() if stage.is_file() else "démarrage"))
        report = json.loads(receipt.read_text(encoding="utf-8"))
        if not report["ok"]:
            raise RuntimeError(f"Fenêtre native : {report}")
        print("Fenêtre TECd vérifiée : accueil, cadenas, Dactylo et SQL · " + report["engine"], flush=True)
        for turn in (1, 2):
            data = base / f"Élève {turn}" / "TEC-Données"
            if turn == 2:
                shutil.copytree(base / "Élève 1" / "TEC-Données", data)
            receipt = base / f"start{turn}.url"
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = dict(os.environ, TEC_SESSION_DIR=str(base / f"session {turn}"), TEC_TEST_CDP=f"http://127.0.0.1:{port}",
                       TEC_EXPECT_RESTORE=str(turn == 2))
            proc = subprocess.Popen([str(program), "--donnees", str(data), "--postes", str(policies), "--session-file", str(receipt)], env=env)
            try:
                for _ in range(600):
                    if receipt.exists():
                        break
                    if proc.poll() is not None:
                        raise RuntimeError(f"Le lanceur a quitté avec le code {proc.returncode}")
                    time.sleep(.2)
                if turn == 1 and account_path(policies).exists():
                    raise RuntimeError("Le démarrage a créé un compte Admin avant la demande.")
                url = receipt.read_text()
                chrome = subprocess.Popen([browser, "--headless=new", "--no-first-run", "--no-default-browser-check",
                                           "--disable-background-networking", "--no-proxy-server",
                                           "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost, EXCLUDE 127.0.0.1",
                                           f"--user-data-dir={base / f'profil{turn}'}",
                                           f"--remote-debugging-port={port}", url], stderr=subprocess.DEVNULL)
                try:
                    subprocess.run(["node", str(Path(__file__).with_name("check-window.cjs"))],
                                   env=dict(env, TEC_TEST_PASSWORD=password), check=True, timeout=240)
                    if proc.wait(timeout=25) != 0:
                        raise RuntimeError("Erreur de fermeture du lanceur.")
                    record = json.loads((data / "travaux.tec.json").read_bytes())
                    if record["storage"].get("tec-smoke") != "travail local de l’élève":
                        raise RuntimeError("Travaux absents du dossier personnel")
                finally:
                    stop(chrome)
            finally:
                stop(proc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("program", type=Path)
    verify(parser.parse_args().program.resolve())
