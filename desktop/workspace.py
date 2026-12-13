"""Instantané portable des ateliers, avec copie de secours dans la session locale."""
import base64
import json
import os
import hashlib
from pathlib import Path
import sqlite3
import tempfile

from site_admin import DIAGNOSTICS, GLOSSARY, read_diagnostics, glossary_read
from tec_release import sha, write

FORMAT = "tec-travaux-1"
MAX_BYTES = 32 * 1024 * 1024
REFERENCES = (GLOSSARY, DIAGNOSTICS)


def read_optional(path):
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ValueError(f"Fichier trop volumineux : {path}")
        return path.read_bytes()
    except FileNotFoundError:
        return None


def digest(raw):
    return sha(raw) if raw is not None else None


def unpack(raw):
    if raw is None:
        return {}, {}
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("Format de travaux TEC inconnu.")
    storage = data.get("storage")
    if not isinstance(storage, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in storage.items()):
        raise ValueError("Travaux TEC invalides.")
    refs = data.get("references")
    if not isinstance(refs, dict) or not refs.keys() <= set(REFERENCES):
        raise ValueError("Ressources TEC invalides.")
    if any(not isinstance(value, str) for value in refs.values()):
        raise ValueError("Données des ressources TEC invalides.")
    return storage, {name: base64.b64decode(value, validate=True) for name, value in refs.items()}


class WorkspaceBusy(ValueError):
    pass


class Workspace:
    def __init__(self, folder, local):
        self.folder = folder.resolve()
        self.path = self.folder / "travaux.tec.json"
        key = hashlib.sha256(os.fsencode(self.folder)).hexdigest()[:20]
        self.local = local / "travaux" / key
        self.local.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.pending = self.local / "travaux-secours.tec.json"
        self.folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.folder, prefix=".tec-"):
            pass
        self.lock = sqlite3.connect(self.local / "session.sqlite", timeout=0)
        try:
            self.lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            self.lock.close()
            raise WorkspaceBusy("Ce dossier de travaux est déjà ouvert dans cette session.") from exc
        try:
            self.load()
        except Exception:
            self.lock.close()
            raise

    def load(self):
        raw = read_optional(self.path)
        self.base = digest(raw)
        if self.pending.is_file():
            pending = json.loads(self.pending.read_bytes())
            base = pending.pop("_base")
            saved = json.dumps(pending, ensure_ascii=True, separators=(",", ":")).encode()
            if digest(saved) == self.base:
                self.pending.unlink()
            elif base == self.base:
                raw = saved
            else:
                raise ValueError(f"Deux versions des travaux existent. La copie locale est dans {self.pending}.")
        self.storage, self.references = unpack(raw)

    def restore_references(self, site):
        for name, raw in self.references.items():
            if name == DIAGNOSTICS:
                read_diagnostics(raw)
            else:
                candidate = self.local / "lexique-import.db"
                write(candidate, raw, 0o600)
                glossary_read(candidate)
            write(site / name, raw)

    def save(self, storage, site, manifest):
        refs = {}
        for name in REFERENCES:
            raw = (site / name).read_bytes()
            if sha(raw) != manifest["files"][name]:
                refs[name] = base64.b64encode(raw).decode()
        snapshot = dict(format=FORMAT, storage=storage, references=refs)
        document = json.dumps(snapshot, ensure_ascii=True, separators=(",", ":")).encode()
        if len(document) > MAX_BYTES:
            raise ValueError("Travaux trop volumineux. Exportez le projet de l’atelier.")
        new = digest(document)
        if new == self.base and not self.pending.exists():
            return
        # Journal first. A failed network write leaves the student's work locally recoverable.
        write(self.pending, json.dumps(dict(snapshot, _base=self.base), ensure_ascii=True, separators=(",", ":")).encode(), 0o600)
        lock = self.folder / ".tec-enregistrement"
        try:
            lock.mkdir()
        except FileExistsError as exc:
            raise ValueError(f"Enregistrement occupé. Copie locale dans {self.pending}") from exc
        try:
            existing = digest(read_optional(self.path))
            if existing not in (self.base, new):
                raise ValueError(f"Travaux modifiés sur un autre poste. Copie locale dans {self.pending}")
            if existing != new:
                write(self.path, document, 0o600)
            self.base = new
            self.pending.unlink(missing_ok=True)
        finally:
            lock.rmdir()
