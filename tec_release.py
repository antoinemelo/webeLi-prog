"""Paquets TEC provenant de la branche de diffusion. Aucune requête au démarrage."""
from __future__ import annotations

import base64
import subprocess
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import stat
import tempfile
from urllib.error import URLError
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

REPO = "antoinemelo/webeLi-prog"
BRANCH = "main"
MANIFEST = "RELEASE.json"
SPECIAL = {"admin/.htaccess", "assets/aide/.htaccess", "labs/python/.htaccess", "admin/index.php"}
LAUNCHERS = {"ServeurHTTP_Web.py", "ServeurHTTP_Complet.py", "ServeurFTP_Fichiers.py",
             "ServeurHTTP_Fichiers.py", "python_bridge.py", "site_admin.py", "tec_release.py", "requirements.txt"}
SEEDS = {"assets/aide/aide.db", "assets/aide/diagnostics.json", "assets/liens/link.db", "assets/supports/Th_Ex.pdf"}
LIMIT = 64 * 1024 * 1024


class ReleaseError(Exception):
    pass


def sha(data):
    return hashlib.sha256(data).hexdigest()


def managed(name):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        return False
    p = PurePosixPath(name)
    if not p.parts or p.as_posix() != name or p.is_absolute() or ".." in p.parts:
        return False
    if name in SPECIAL or name in LAUNCHERS or name in SEEDS:
        return True
    if any(part.startswith(".") or part == "__pycache__" for part in p.parts):
        return False
    if len(p.parts) == 1:
        return p.suffix == ".html"
    if p.parts[0] == "admin":
        return name in {"admin/index.html", "admin/editor.js", "admin/hosted.py"}
    if p.parts[0] not in {"assets", "labs", "exam", "blockchain"}:
        return False
    if p.suffix == ".py":
        return p.parts[:2] == ("labs", "python")
    return p.suffix.lower() in {".html", ".js", ".css", ".json", ".svg", ".ico", ".woff", ".woff2",
                                ".wasm", ".png", ".jpg", ".jpeg", ".gif", ".txt", ".zip", ".pdf"} or p.name == "LICENSE"


def version_key(version):
    match = re.fullmatch(r"(\d{4})Q([1-4])\.([1-9]\d{0,7})", str(version))
    if not match:
        raise ReleaseError("Version TEC non reconnue.")
    return tuple(map(int, match.groups()))


def manifest(raw):
    try:
        data = json.loads(raw)
        files = data["files"]
        if data["application"] != "webeLi-tec" or data["format"] != 1 or not isinstance(files, dict):
            raise ValueError
        version_key(data["version"])
        if not {"index.html", "site_admin.py", "tec_release.py", "admin/index.php"} <= files.keys():
            raise ValueError
        if len(files) > 5000 or any(not managed(n) or not re.fullmatch(r"[0-9a-f]{64}", v) for n, v in files.items()):
            raise ValueError
    except (TypeError, ValueError, KeyError) as exc:
        raise ReleaseError("Manifeste TEC invalide.") from exc
    return data


def download(url, limit):
    try:
        request = Request(url, headers={"User-Agent": "WebeLi-TEC-updater", "Cache-Control": "no-cache"})
        with urlopen(request, timeout=30) as response:
            data = response.read(limit + 1)
    except (URLError, TimeoutError, OSError) as exc:
        raise ReleaseError("Le dépôt de versions webe.li est indisponible. La version installée reste utilisable.") from exc
    if len(data) > limit:
        raise ReleaseError("Téléchargement trop volumineux.")
    return data


FEED = "https://webe.li/tec/admin/index.php?feed="
PUBLIC_KEY = "assets/updates/tec-public.txt"


def verify_signature(raw, signature, public_key=None):
    """Verify the release manifest with the installed publisher key."""
    key = public_key or Path(__file__).resolve().parent / PUBLIC_KEY
    if not key.is_file():
        raise ReleaseError("Clé publique de diffusion TEC absente.")
    try:
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding
        from cryptography.exceptions import InvalidSignature
    except ImportError:
        with tempfile.TemporaryDirectory() as directory:
            sig = Path(directory) / "signature"
            sig.write_bytes(signature)
            try:
                checked = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(key),
                                          "-signature", str(sig)], input=raw, capture_output=True, timeout=15)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ReleaseError("Installer OpenSSL ou le module Python cryptography pour vérifier la signature.") from exc
            if checked.returncode:
                raise ReleaseError("Signature du paquet TEC invalide.")
    else:
        try:
            verifier = serialization.load_pem_public_key(key.read_bytes())
            verifier.verify(signature, raw, padding.PKCS1v15(), hashes.SHA256())
        except (InvalidSignature, ValueError, TypeError) as exc:
            raise ReleaseError("Signature du paquet TEC invalide.") from exc


def catalogue(raw, signature):
    return {"manifest": base64.b64encode(raw).decode(), "signature": base64.b64encode(signature).decode()}


def read_catalogue(data, public_key=None):
    try:
        entry = json.loads(data)
        raw = base64.b64decode(entry["manifest"], validate=True)
        signature = base64.b64decode(entry["signature"], validate=True)
    except (ValueError, KeyError, TypeError) as exc:
        raise ReleaseError("Catalogue TEC invalide.") from exc
    verify_signature(raw, signature, public_key)
    return sha(raw), manifest(raw)


def latest():
    return read_catalogue(download(FEED + "release", 2 * 1024 * 1024))


def signed_payload(data, expected=None, public_key=None):
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            if archive.getinfo("RELEASE.sig").file_size > 4096 or archive.getinfo(MANIFEST).file_size > 1024 * 1024:
                raise ReleaseError("Signature ou manifeste trop volumineux.")
            signature = archive.read("RELEASE.sig")
            raw = archive.read(MANIFEST)
    except (KeyError, BadZipFile) as exc:
        raise ReleaseError("Paquet TEC signé attendu.") from exc
    verify_signature(raw, signature, public_key)
    manifest_raw, files = payload(data, expected)
    return manifest_raw, files, signature


def deposit(root, state, data):
    raw, files, signature = signed_payload(data, public_key=root / PUBLIC_KEY)
    info = manifest(raw)
    revision = sha(raw)
    folder = state / "distribution"
    with instance_lock(state):
        pointer = folder / "release.json"
        if pointer.exists():
            old_id, old = read_catalogue(pointer.read_bytes(), root / PUBLIC_KEY)
            if old_id != revision and version_key(old["version"]) >= version_key(info["version"]):
                raise ReleaseError("Une version égale ou plus récente est déjà disponible.")
        write(folder / (revision + ".zip"), data, 0o600)
        write(pointer, json.dumps(catalogue(raw, signature)).encode(), 0o600)
    return revision, info


def payload(archive, expected=None):
    try:
        with ZipFile(io.BytesIO(archive)) as z:
            manifests = [n for n in z.namelist() if n == MANIFEST or
                         re.fullmatch(r"[^/]+/RELEASE\.json", n)]
            if len(manifests) != 1 or len(z.namelist()) != len(set(z.namelist())):
                raise ReleaseError("Archive TEC ambiguë.")
            prefix = manifests[0][:-len(MANIFEST)]
            if z.getinfo(manifests[0]).file_size > 1024 * 1024:
                raise ReleaseError("Manifeste trop volumineux.")
            raw = z.read(manifests[0])
            info = manifest(raw)
            if expected is not None and info != expected:
                raise ReleaseError("Le manifeste téléchargé ne correspond pas à la version choisie.")
            items = {}
            total = 0
            for name, digest in info["files"].items():
                entry = z.getinfo(prefix + name)
                total += entry.file_size
                if total > LIMIT or stat.S_ISLNK(entry.external_attr >> 16):
                    raise ReleaseError("Contenu de l’archive non pris en charge.")
                content = z.read(entry)
                if sha(content) != digest:
                    raise ReleaseError(f"Empreinte incorrecte pour {name}.")
                items[name] = content
            return raw, items
    except (KeyError, BadZipFile, RuntimeError) as exc:
        raise ReleaseError("Archive TEC incomplète ou illisible.") from exc


def safe_path(root, name):
    path = root / name
    if path.resolve() != path or not path.resolve().is_relative_to(root):
        raise ReleaseError(f"Chemin lié ou externe refusé : {name}")
    return path


def write(path, content, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
            f.close()
            tmp.chmod(mode)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


@contextlib.contextmanager
def instance_lock(state):
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(state / "installation.lock", timeout=2)
    try:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise ReleaseError("Une autre modification est en cours sur cette instance.") from exc
        yield
    finally:
        db.close()


def recover(root, state):
    pending = state / "installation-pending"
    if not pending.exists():
        return
    for name, existed in json.loads((pending / "plan.json").read_text(encoding="utf-8")).items():
        if name != MANIFEST and not managed(name):
            raise ReleaseError("Chemin invalide dans la sauvegarde.")
        dest = safe_path(root, name)
        if existed:
            saved = pending / "original" / name
            write(dest, saved.read_bytes(), stat.S_IMODE(saved.stat().st_mode))
        else:
            dest.unlink(missing_ok=True)
    # A crash during cleanup must not leave a partially deleted rollback journal.
    completed = pending.rename(state / ("recovered-" + os.urandom(8).hex()))
    shutil.rmtree(completed, ignore_errors=True)


def installed(root):
    path = root / MANIFEST
    return manifest(path.read_bytes()) if path.is_file() else None


def install(root, state, raw, contents, *, bootstrap=False):
    """Called with verified payload. The journal is complete before any public write."""
    new = manifest(raw)
    with instance_lock(state):
        recover(root, state)
        old = installed(root)
        if old == new:
            return False
        if not old and not bootstrap:
            raise ReleaseError("Initialisez cette instance avec le script de publication.")
        if old and version_key(new["version"]) <= version_key(old["version"]):
            raise ReleaseError("La version proposée doit être plus récente.")
        previous = old["files"] if old else {}
        changed = {}
        for name in sorted(set(previous) | set(new["files"])):
            target = safe_path(root, name)
            current = sha(target.read_bytes()) if target.exists() else None
            wanted = new["files"].get(name)
            if current == wanted or (name in SEEDS and current is not None):
                continue
            if old and name in previous and previous[name] == wanted:
                continue  # local edits in files untouched by the new release
            if old and current != previous.get(name):
                raise ReleaseError(f"Modification locale à conserver ou à réconcilier avant la mise à jour : {name}")
            changed[name] = contents[name] if wanted is not None else None
        changed[MANIFEST] = raw
        pending = state / "installation-pending"
        with tempfile.TemporaryDirectory(dir=state) as tmp:
            stage = Path(tmp) / "journal"
            stage.mkdir()
            plan = {}
            for name in changed:
                target = safe_path(root, name)
                plan[name] = target.is_file()
                if plan[name]:
                    backup = stage / "original" / name
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup)
            (stage / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            stage.rename(pending)
        try:
            for name, content in changed.items():
                target = safe_path(root, name)
                if content is None:
                    target.unlink()
                else:
                    mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else 0o644
                    write(target, content, mode)
            pending.rename(state / ("before-" + new["version"] + "-" + os.urandom(4).hex()))
        except BaseException:
            recover(root, state)
            raise
        return bool(set(changed) & {name for name in LAUNCHERS if name.endswith(".py")})


def apply_latest(root, state, selected):
    local = state / "distribution" / "release.json"
    key = root / PUBLIC_KEY
    cached = read_catalogue(local.read_bytes(), key) if local.is_file() else None
    if cached and cached[0] == selected:
        commit, info = cached
        source = (local.parent / (commit + ".zip")).read_bytes
    else:
        commit, info = latest()
        source = lambda: download(FEED + "package&revision=" + commit, LIMIT)
    if selected != commit:
        raise ReleaseError("Une nouvelle publication est disponible. Vérifiez de nouveau sa version.")
    if installed(root) == info:
        return False
    raw, files, _ = signed_payload(source(), info, key)
    permit = state / "bootstrap-commit"
    first = permit.is_file() and permit.read_text(encoding="ascii").strip() == commit
    restart = install(root, state, raw, files, bootstrap=first)
    if first:
        permit.unlink(missing_ok=True)
    return restart
