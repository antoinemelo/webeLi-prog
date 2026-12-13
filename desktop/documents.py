"""Fichiers choisis dans le bureau, accessibles au moyen d’identifiants de session."""
import codecs
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import tokenize
import unicodedata

import tec_release
from desktop.workspace import MAX_BYTES

EXTENSIONS = {".py", ".txt", ".js", ".html", ".htm", ".css", ".md", ".markdown", ".sql",
              ".sqlite", ".db", ".zip", ".json", ".csv", ".svg", ".png", ".gif", ".jpg", ".jpeg", ".webp"}


def read_file(path):
    if not path.is_file():
        raise ValueError("Le fichier choisi n’est plus disponible.")
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        size = info.st_size
        if size > MAX_BYTES:
            raise ValueError("Le fichier dépasse 32 Mio.")
        content = stream.read(size + 1)
        if len(content) != size or os.fstat(stream.fileno()).st_mtime_ns != info.st_mtime_ns:
            raise ValueError("Le fichier a changé pendant la lecture. Rouvrez-le.")
    return content, info.st_mtime_ns // 1_000_000


def python_encoding(content):
    try:
        return tokenize.detect_encoding(io.BytesIO(content).readline)[0]
    except SyntaxError as exc:
        raise ValueError("Encodage Python inconnu. Vérifiez le début du script.") from exc


def choose_files(local, options, cancelled=lambda: False):
    if sys.platform == "darwin":
        if cancelled():
            return []
        # The system helper is accessory-only. Never relaunch TECd for a file panel.
        script = Path(__file__).with_name("mac-file-panel.js")
        with subprocess.Popen(["/usr/bin/osascript", "-l", "JavaScript", str(script), json.dumps(options)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            while True:
                try:
                    output, error = proc.communicate(timeout=.25)
                    break
                except subprocess.TimeoutExpired:
                    if cancelled():
                        proc.kill()
                        proc.communicate()
                        return []
            if proc.returncode:
                raise OSError(error.strip() or "Le panneau de fichiers macOS est indisponible.")
            return [Path(item) for item in json.loads(output)]
    # Tk runs on the main thread of a short-lived process.
    with tempfile.TemporaryDirectory(dir=local) as temp:
        exchange = Path(temp) / "choix.json"
        exchange.write_text(json.dumps(options), encoding="utf-8")
        command = [sys.executable]
        if not getattr(sys, "frozen", False):
            command += ["-m", "desktop.app"]
        subprocess.run([*command, "--dialogue-fichier", str(exchange)], check=True,
                       cwd=Path(__file__).resolve().parents[1],
                       env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
        return [Path(item) for item in json.loads(exchange.read_text(encoding="utf-8"))]


def show_dialog(exchange):
    from tkinter import Tk, filedialog
    opts = json.loads(exchange.read_text(encoding="utf-8"))
    root = Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
        patterns = tuple("*" + ext for ext in opts["extensions"])
        types = [("Fichiers de l’atelier", patterns), ("Tous les fichiers", "*")] if patterns else []
        if opts["save"]:
            name = opts["name"]
            result = filedialog.asksaveasfilename(parent=root, title="Enregistrer sous", initialfile=name,
                        defaultextension=Path(name).suffix, filetypes=types)
            paths = [result] if result else []
        else:
            result = filedialog.askopenfilename(parent=root, title="Ouvrir", filetypes=types, multiple=opts["multiple"])
            paths = list(result) if opts["multiple"] else [result] if result else []
        exchange.write_text(json.dumps(paths), encoding="utf-8")
    finally:
        root.destroy()


class DesktopFiles:
    def __init__(self, local):
        self.local = local
        self.paths = {}
        self.identifiers = {}
        self.lock = threading.Lock()
        self.dialog = threading.Lock()
        self.closing = threading.Event()

    def grant(self, path):
        path = path.resolve()
        with self.lock:
            if path not in self.identifiers:
                key = secrets.token_urlsafe(32)
                self.identifiers[path] = key
                self.paths[key] = path
            return self.identifiers[path]

    def describe(self, key):
        path = self.paths[key]
        canonical = os.path.normcase(str(path))
        if sys.platform == "darwin":
            canonical = unicodedata.normalize("NFC", canonical)
        identity = hashlib.sha256(os.fsencode(canonical)).hexdigest()
        return {"id": key, "fileKey": identity, "name": path.name}

    def python_document(self, name):
        path = Path(name).absolute()
        if path.suffix.lower() != ".py" or not path.is_file():
            raise ValueError("Choisissez un fichier Python (.py) existant.")
        if path.stat().st_size > MAX_BYTES:
            raise ValueError("Le fichier dépasse 32 Mio.")
        return self.grant(path)

    def pick(self, options, disconnected=lambda: False):
        if not isinstance(options, dict) or not isinstance(options.get("extensions", []), list):
            raise ValueError("Options de sélection de fichier invalides.")
        name = str(options.get("name", "")).replace("\\", "/").rsplit("/", 1)[-1]
        extensions = [ext for ext in options.get("extensions", []) if isinstance(ext, str) and ext in EXTENSIONS]
        save = options.get("save") is True
        if save and (not name or Path(name).suffix.lower() not in EXTENSIONS or any(ord(c) < 32 for c in name)):
            raise ValueError("Nom de fichier invalide.")
        with self.dialog:
            paths = choose_files(self.local, dict(save=save, multiple=options.get("multiple") is True,
                                                  name=name, extensions=extensions),
                                 lambda: self.closing.is_set() or disconnected())
        result = []
        for path in paths:
            if save and path.suffix.lower() not in EXTENSIONS:
                raise ValueError("Choisissez une extension de document de l’atelier.")
            key = self.grant(path)
            revision = self.revision(path) if save else None
            result.append(dict(self.describe(key), revision=revision))
        return result

    def download(self, name, content, disconnected=lambda: False):
        # A download grants one write to the user's selection, never a reusable handle.
        if not name or name in {".", ".."} or any(c in "/\\" or ord(c) < 32 for c in name):
            raise ValueError("Nom de téléchargement invalide.")
        if Path(name).suffix.lower() == ".py":
            # The editor sends Unicode text as UTF-8, even for a script with a coding cookie.
            content = content.decode("utf-8").encode(python_encoding(content))
        with self.dialog:
            paths = choose_files(self.local, dict(save=True, name=name, extensions=[], download=True),
                                 lambda: self.closing.is_set() or disconnected())
            if not paths:
                return False
            path = paths[0]
            with self.lock:
                if path.is_symlink() or (path.exists() and not path.is_file()):
                    raise ValueError("Cette destination ne peut pas être modifiée.")
                mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
                tec_release.write(path, content, mode)
        return True

    @staticmethod
    def revision(path):
        return tec_release.sha(read_file(path)[0]) if path.exists() else "new"

    def read(self, key):
        path = self.paths[key]
        raw, modified = read_file(path)
        content = raw.decode(python_encoding(raw)).encode("utf-8") if path.suffix.lower() == ".py" else raw
        return content, tec_release.sha(raw), modified

    def write(self, key, content, revision):
        # Reject concurrent edits, including a change made by a second editor.
        with self.lock:
            path = self.paths[key]
            if path.is_symlink() or path.suffix.lower() not in EXTENSIONS:
                raise ValueError("Cette destination ne peut pas être modifiée.")
            original = read_file(path)[0] if path.exists() else None
            if (tec_release.sha(original) if original is not None else "new") != revision:
                raise ValueError("Le fichier a changé sur le poste. Rouvrez-le ou utilisez Enregistrer sous.")
            if path.suffix.lower() == ".py":
                text = content.decode("utf-8")
                encoding = python_encoding(content)
                if original and original.startswith(codecs.BOM_UTF8) and encoding == "utf-8":
                    encoding = "utf-8-sig"
                if original and b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b""):
                    text = text.replace("\r\n", "\n").replace("\n", "\r\n")
                content = text.encode(encoding)
            mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
            tec_release.write(path, content, mode)
            return tec_release.sha(content)

