#!/usr/bin/env python3
"""Publier TEC, initialiser le site web ou préparer une copie locale autonome."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from ftplib import FTP_TLS, error_perm
from getpass import getpass
import io
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tec_release as release
from site_admin import password_hash

DEFAULT_REMOTE = f"git@github.com:{release.REPO}.git"


def git(*args, binary=False):
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip() or f"Git a refusé {args[0]}.")
    return result.stdout if binary else result.stdout.decode().strip()


def next_version(old):
    now = datetime.now(timezone.utc)
    quarter = (now.month - 1) // 3 + 1
    prefix = f"{now.year}Q{quarter}"
    counter = release.version_key(old)[2] + 1 if old and old.startswith(prefix + ".") else 1
    version = f"{prefix}.{counter}"
    if old and release.version_key(version) <= release.version_key(old):
        raise ValueError("La date locale précède la dernière version publiée.")
    return version


def publisher_key():
    folder = Path(os.environ.get("TEC_SIGNING_DIR") or Path.home() / ".config" / "informaticli" / "tec-signing").expanduser().resolve()
    if folder.is_relative_to(ROOT):
        raise ValueError("La clé privée doit être conservée hors du dépôt.")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = folder / "publisher.pem"
    public = ROOT / release.PUBLIC_KEY
    if not key.exists():
        if public.exists():
            raise ValueError(f"Restaurez la clé privée de diffusion dans {key}.")
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            private = Path(temp) / "key.pem"
            subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072",
                            "-out", str(private)], check=True, stderr=subprocess.PIPE)
            private.chmod(0o600)
            os.link(private, key)
    encoded = subprocess.check_output(["openssl", "pkey", "-in", str(key), "-pubout"])
    if public.exists() and encoded != public.read_bytes():
        raise ValueError("La clé privée ne correspond pas à la clé publique du site.")
    release.write(public, encoded)
    git("add", "--", release.PUBLIC_KEY)
    return key


def distribution(commit, key):
    raw, files = snapshot(commit)
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)], input=raw,
                               check=True, capture_output=True).stdout
    release.verify_signature(raw, signature)
    package = io.BytesIO()
    with ZipFile(package, "w", ZIP_DEFLATED) as archive:
        for name, data in (files | {release.MANIFEST: raw, "RELEASE.sig": signature}).items():
            archive.writestr(name, data)
    version = release.manifest(raw)["version"]
    dest = ROOT / "dist" / f"TEC-{version}.zip"
    release.write(dest, package.getvalue())
    return dest


def publish(remote, additions):
    subprocess.run([sys.executable, "tools/check_project.py"], cwd=ROOT, check=True)
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=ROOT, check=True)
    git("fetch", "--no-tags", remote, "refs/heads/" + release.BRANCH)
    git("merge-base", "--is-ancestor", "FETCH_HEAD", "HEAD")
    # Tracked project changes and explicit new files only. Local accounts stay outside Git.
    for name in additions:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or not path.is_file() or path.is_symlink():
            raise ValueError(f"Nouveau fichier invalide : {name}")
        if not release.managed(path.as_posix()) and path.parts[0] not in {"scripts", "tools", "tests", "docs"}:
            raise ValueError(f"Fichier hors du projet de diffusion : {name}")
    key = publisher_key()
    if additions:
        git("add", "--", *additions)
    git("add", "-u", "--", ".")
    staged = git("diff", "--cached", "--name-only", "-z", binary=True).decode().split("\0")
    for name in filter(None, staged):
        if name.startswith(("partage/", "admin/instance.php")) or any(part.startswith(".env") for part in PurePosixPath(name).parts):
            raise ValueError(f"Données privées présentes dans l’index : {name}")
    tree = git("write-tree")
    with ZipFile(io.BytesIO(git("archive", "--format=zip", tree, binary=True))) as z:
        hashes = {n: release.sha(z.read(n)) for n in z.namelist() if release.managed(n)}
        old = release.manifest(z.read(release.MANIFEST)) if release.MANIFEST in z.namelist() else None
    if old is None or old["files"] != hashes:
        version = next_version(old["version"] if old else None)
        raw = (json.dumps(dict(format=1, application="webeLi-tec", version=version, files=hashes),
                          ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        release.manifest(raw)
        release.write(ROOT / release.MANIFEST, raw)
        git("add", "--", release.MANIFEST)
    else:
        version = old["version"]
    if git("diff", "--cached", "--name-only"):
        git("-c", "user.name=WebeLi TEC", "-c", "user.email=noreply@webe.li",
            "commit", "-m", f"Publier TEC {version}")
    commit = git("rev-parse", "HEAD")
    package = distribution(commit, key)
    git("push", remote, "HEAD:refs/heads/" + release.BRANCH)
    print(f"Paquet signé à déposer depuis Admin : {package}")
    print(f"GitHub · {release.BRANCH} · {version} · {commit}", flush=True)
    return commit


def snapshot(commit):
    return release.payload(git("archive", "--format=zip", commit, binary=True))


def build_instance(dest):
    dest = dest.expanduser().resolve()
    if dest.exists() or dest.is_relative_to(ROOT):
        raise ValueError("Choisissez un nouveau dossier hors du dépôt de développement.")
    raw, files = snapshot("HEAD")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "site"
        for name, data in (files | {release.MANIFEST: raw}).items():
            dest_file = staged / name
            dest_file.parent.mkdir(parents=True, exist_ok=True)
            dest_file.write_bytes(data)
        staged.rename(dest)
    print(f"Instance {release.manifest(raw)['version']} prête dans {dest}.")
    print("Depuis ce dossier, lancez python3 ServeurHTTP_Web.py pour ouvrir les ateliers.")
    print("Pour gérer les mises à jour, lancez python3 ServeurHTTP_Web.py --admin.")


def ftp_read(ftp, name):
    data = io.BytesIO()
    try:
        ftp.retrbinary("RETR " + name, data.write)
    except error_perm as exc:
        if str(exc).startswith("550") and posixpath.basename(name) not in {n for n, _ in ftp.mlsd(posixpath.dirname(name) or ".")}:
            return None
        raise
    return data.getvalue()


def ftp_dir(ftp, name, private=False):
    for part in reversed([PurePosixPath(name), *PurePosixPath(name).parents]):
        if str(part) in {".", "/"}:
            continue
        try:
            ftp.cwd(str(part))
        except error_perm:
            ftp.mkd(str(part))
            if private:
                ftp.sendcmd("SITE CHMOD 700 " + str(part))


def ftp_create(ftp, name, content, private=False, previous=None):
    parent = posixpath.dirname(name)
    ftp_dir(ftp, parent, private)
    existing = ftp_read(ftp, name)
    if existing == content:
        return
    if existing is not None and existing != previous:
        raise ValueError(f"Le fichier existant diffère du fichier d’amorçage : {name}")
    temp = posixpath.join(parent, ".tec-" + secrets.token_hex(10))
    try:
        ftp.storbinary("STOR " + temp, io.BytesIO(content))
        if private:
            ftp.sendcmd("SITE CHMOD 600 " + temp)
        if ftp_read(ftp, temp) != content:
            raise ValueError(f"Transfert FTPS incomplet : {name}")
        ftp.rename(temp, name)
    finally:
        try:
            ftp.delete(temp)
        except error_perm:
            pass


def bootstrap(args):
    url = args.url.rstrip("/")
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("L’adresse publique doit être une URL HTTPS.")
    for path in (args.web_dir, args.private_dir):
        if not re.fullmatch(r"/[\w./-]+", path) or ".." in PurePosixPath(path).parts or path == "/":
            raise ValueError(f"Chemin FTPS invalide : {path}")
    if PurePosixPath(args.private_dir).is_relative_to("/www") or PurePosixPath(args.private_dir).is_relative_to(args.web_dir):
        raise ValueError("Le dossier privé doit se trouver en dehors des racines publiées.")
    ftps_user = os.environ.get("TEC_FTPS_USER") or input("Compte FTPS : ")
    ftps_password = os.environ.get("TEC_FTPS_PASSWORD") or getpass("Mot de passe FTPS : ")
    receipt = args.access_file.expanduser().resolve()
    if receipt.is_relative_to(ROOT):
        raise ValueError("Conservez le fichier d’accès hors du dépôt.")
    with FTP_TLS(context=ssl.create_default_context(), timeout=30) as ftp:
        ftp.connect(args.ftps_host)
        ftp.login(ftps_user, ftps_password)
        ftp.prot_p()
        ftp.cwd(args.web_dir)
        if ftp_read(ftp, args.web_dir + "/index.html") is None:
            raise ValueError("L’accueil TEC est introuvable dans la destination FTPS.")
        live = ftp_read(ftp, args.web_dir + "/" + release.MANIFEST)
        if live:
            info = release.manifest(live)
            print(f"Instance déjà installée ({info['version']}). Ouvrez {url}/admin/ pour les mises à jour.")
            return
        mailbox = ROOT / "admin/.env.contact.php"
        if mailbox.is_file():
            ftp_create(ftp, args.web_dir + "/admin/.env.contact.php", mailbox.read_bytes(), private=True)
        commit = publish(args.remote, args.add)
        raw, files = snapshot(commit)
        version = release.manifest(raw)["version"]
        if receipt.exists():
            if os.name == "posix" and receipt.stat().st_mode & 0o077:
                raise ValueError("Le fichier d’accès doit être privé (0600).")
            account = json.loads(receipt.read_bytes())
            if account["url"] != url:
                raise ValueError("Ce fichier d’accès correspond à un autre site.")
        else:
            receipt.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            password = secrets.token_urlsafe(24)
            salt = secrets.token_bytes(16)
            account = dict(url=url, username="admin", password=password, salt=salt.hex(),
                           hash=password_hash(password, salt).hex())
            with open(os.open(receipt, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as stream:
                json.dump(account, stream, indent=2)
        ftp_create(ftp, args.private_dir + "/account.json", json.dumps({k: account[k] for k in ("salt", "hash")}).encode(), True)
        marker = args.private_dir + "/bootstrap-commit"
        prior = ftp_read(ftp, marker)
        revision = release.sha(raw)
        for name in ["site_admin.py", "tec_release.py", "admin/hosted.py", "admin/index.html",
                     "admin/.htaccess", "admin/index.php", "admin/editor.js", release.PUBLIC_KEY]:
            ftp_create(ftp, args.web_dir + "/" + name, files[name])
        artifact = ROOT / "dist" / f"TEC-{version}.zip"
        with ZipFile(artifact) as signed:
            catalog = release.catalogue(raw, signed.read("RELEASE.sig"))
        store = args.private_dir + "/distribution/"
        ftp_create(ftp, store + revision + ".zip", artifact.read_bytes(), private=True)
        ftp_create(ftp, store + "release.json", json.dumps(catalog).encode(), private=True)
        relative_state = posixpath.relpath(args.private_dir, args.web_dir)
        # JSON double-quoted literals are valid PHP strings for these restricted values.
        if not re.fullmatch(r"/[\w./-]+", args.python) or not re.fullmatch(r"[a-zA-Z0-9.-]+(:[0-9]+)?", parts.netloc):
            raise ValueError("Origine ou interpréteur non reconnu.")
        config = ("<?php\nreturn ['state' => dirname(__DIR__) . " + json.dumps("/" + relative_state)
                  + ", 'origin' => " + json.dumps("https://" + parts.netloc) + ", 'python' => "
                  + json.dumps(args.python) + "];\n")
        ftp_create(ftp, args.web_dir + "/admin/instance.php", config.encode())
        ftp_create(ftp, marker, revision.encode(), True, previous=prior)
    print(f"Amorçage prêt. Installez {version} depuis {url}/admin/. Accès : {receipt}")


def menu():
    print("TEC · Diffusion des versions\n"
          "  1  Publier et pousser une version sur GitHub\n"
          "  2  Préparer une copie pour une installation locale\n"
          "  3  Première mise en ligne (GitHub et hébergement web)\n"
          "  0  Quitter")
    while True:
        choice = input("Votre choix : ").strip()
        if choice == "0":
            return []
        if choice == "1":
            return ["publish"]
        if choice == "2":
            folder = input("Nouveau dossier de destination (Entrée pour annuler) : ").strip()
            return ["instance", folder] if folder else []
        if choice == "3":
            return ["bootstrap"]
        print("Saisissez 1, 2, 3 ou 0.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    push = commands.add_parser("publish", help="publier et pousser une version sur GitHub")
    first = commands.add_parser("bootstrap", help="première publication GitHub + activation du site via FTPS et HTTPS")
    for command in (push, first):
        command.add_argument("--add", action="append", default=[], metavar="FICHIER", help="inclure un nouveau fichier")
        command.add_argument("--remote", default=DEFAULT_REMOTE, help="transport Git de publication")
    first.add_argument("--url", default="https://webe.li/tec")
    first.add_argument("--web-dir", default="/www/webe.li/tec")
    first.add_argument("--private-dir", default="/.informaticli/tec-webe-li")
    first.add_argument("--ftps-host", default="sl95.web.hostpoint.ch")
    first.add_argument("--python", default="/usr/local/bin/python3")
    first.add_argument("--access-file", type=Path, default=Path.home()/".config/informaticli/access/webe-li-tec.json")
    package = commands.add_parser("instance", help="préparer le logiciel local depuis le commit publié")
    package.add_argument("dossier", type=Path)
    try:
        arguments = sys.argv[1:] or menu()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if not arguments:
        return
    args = parser.parse_args(arguments)
    os.chdir(ROOT)
    if args.command == "publish":
        publish(args.remote, args.add)
        print("Sur chaque instance, ouvrez Administration → Versions et mises à jour, "
              "puis déposez le paquet signé sur webe.li ou choisissez « Vérifier sur webe.li », puis « Installer ».")
    elif args.command == "bootstrap":
        bootstrap(args)
    else:
        build_instance(args.dossier)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, release.ReleaseError, error_perm, subprocess.CalledProcessError) as error:
        sys.exit(f"Publication TEC : {error}")
