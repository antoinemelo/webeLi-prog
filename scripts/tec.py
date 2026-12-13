#!/usr/bin/env python3
"""Publier TEC, initialiser le site web ou préparer une copie locale autonome."""
from __future__ import annotations

import argparse
import base64
from contextlib import chdir
from datetime import datetime, timezone
from ftplib import Error as FTPError, FTP_TLS, error_perm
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
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tec_release as release
from site_admin import password_hash

DEFAULT_REMOTE = f"git@github.com:{release.REPO}.git"
WEB_DIR = "/www/webe.li/tec"
PRIVATE_DIR = "/.informaticli/tec-webe-li"
FTPS_HOST = "sl95.web.hostpoint.ch"
LEGACY_VERSION = "2026Q4.5"
OPERATION_ERRORS = (OSError, ValueError, release.ReleaseError, FTPError, subprocess.CalledProcessError, BadZipFile)


def git(*args, binary=False):
    result = subprocess.run(["git", *args], cwd=ROOT, capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip() or f"Git a refusé {args[0]}.")
    return result.stdout if binary else result.stdout.decode().strip()


def git_archive(revision):
    # git archive applies checkout conversions; signatures cover canonical repository bytes.
    return git("-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", "--format=zip", revision, binary=True)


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


def check_before_publish():
    print("Vérification des fichiers du projet…", flush=True)
    subprocess.run([sys.executable, "tools/check_project.py"], cwd=ROOT, check=True)
    print("Exécution des tests automatiques…", flush=True)
    tests = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "--buffer", "--quiet"],
                           cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    if tests.returncode:
        raise ValueError(f"Échec des tests automatiques.\n{tests.stdout.rstrip()}")
    # Keep an unfamiliar unittest summary intact rather than guessing its counts.
    summary = re.search(r"^Ran (\d+) tests? in [^\n]+\n\s*OK(?: \(skipped=(\d+)\))?\s*\Z", tests.stdout, re.M)
    if not summary:
        print(tests.stdout.strip() or "Tests réussis.")
        return
    total = int(summary[1])
    skipped = int(summary[2] or 0)
    passed = total - skipped
    message = f"{passed} {'test réussi' if passed == 1 else 'tests réussis'}"
    if skipped:
        message += f", {skipped} {'test ignoré' if skipped == 1 else 'tests ignorés'} sur ce poste"
    print(message + ".", flush=True)


def publish(remote, additions):
    check_before_publish()
    print("Préparation de la publication…", flush=True)
    git("fetch", "--no-tags", remote, "refs/heads/" + release.BRANCH)
    remote_head = git("rev-parse", "FETCH_HEAD")
    git("merge-base", "--is-ancestor", remote_head, "HEAD")
    # Tracked project changes and explicit new files only. Local accounts stay outside Git.
    for name in additions:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or not path.is_file() or path.is_symlink():
            raise ValueError(f"Nouveau fichier invalide : {name}")
        if (not release.managed(path.as_posix()) and path.parts[0] not in {"scripts", "tools", "tests", "docs", "desktop"}
                and path.as_posix() != ".github/workflows/desktop.yml"):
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
    with ZipFile(io.BytesIO(git_archive(tree))) as z:
        hashes = {n: release.sha(z.read(n)) for n in z.namelist() if release.managed(n)}
        old = release.manifest(z.read(release.MANIFEST)) if release.MANIFEST in z.namelist() else None
    desktop_files = git("ls-tree", "-r", "-z", tree, "--", "desktop", ".github/workflows/desktop.yml", binary=True)
    desktop_sources = release.sha(desktop_files)
    if old is None or old["files"] != hashes or old.get("desktop_sources") != desktop_sources:
        version = next_version(old["version"] if old else None)
        raw = (json.dumps(dict(format=1, application="webeLi-tec", version=version, files=hashes, desktop_sources=desktop_sources),
                          ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        release.manifest(raw)
        release.write(ROOT / release.MANIFEST, raw)
        git("add", "--", release.MANIFEST)
    else:
        version = old["version"]
    raw = (ROOT / release.MANIFEST).read_bytes()
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)], input=raw,
                               check=True, capture_output=True).stdout
    release.verify_signature(raw, signature)
    release.write(ROOT / "RELEASE.sig", signature)
    git("add", "--", "RELEASE.sig")
    if git("diff", "--cached", "--name-only"):
        git("-c", "user.name=WebeLi TEC", "-c", "user.email=noreply@webe.li",
            "commit", "-m", f"Publier TEC {version}")
    commit = git("rev-parse", "HEAD")
    new_release = bool(git("diff", "--name-only", remote_head, commit, "--", release.MANIFEST))
    print(f"Synchronisation de la branche {release.BRANCH} avec GitHub…", flush=True)
    git("push", remote, "HEAD:refs/heads/" + release.BRANCH)
    if new_release:
        print(f"TEC {version} a été envoyé sur GitHub (commit {commit[:12]}).")
        print(f"Suivre la construction des archives TECd sur https://github.com/{release.REPO}/actions/workflows/desktop.yml")
        print(f"Les archives seront disponibles après validation sur https://github.com/{release.REPO}/releases")
        print("Pour mettre à jour TECw, ouvrez Admin → Vérifier sur GitHub.")
    elif commit == remote_head:
        print(f"GitHub est déjà à jour (TEC {version}, commit {commit[:12]}).")
    else:
        print(f"Modifications envoyées sur GitHub (commit {commit[:12]}). La version de TEC reste {version}.")
    return commit


def snapshot(commit, *, local_shortcuts=False):
    archive = git_archive(commit)
    raw, files = release.payload(archive)
    if local_shortcuts:
        # Launch shortcuts belong to desktop copies. Older web updaters validate
        # a fixed set of root filenames in the signed site manifest.
        with ZipFile(io.BytesIO(archive)) as tree:
            for name in ("ServeurHTTP_Complet.bat", "ServeurHTTP_PHP.py"):
                if name in tree.namelist():
                    files[name] = tree.read(name)
    return raw, files


def build_instance(dest):
    dest = dest.expanduser().resolve()
    if dest.exists() or dest.is_relative_to(ROOT):
        raise ValueError("Choisissez un nouveau dossier hors du dépôt de développement.")
    raw, files = snapshot("HEAD", local_shortcuts=True)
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


def migration_catalogue(commit, info):
    """Adapt the signed Git commit to the catalogue understood by the installed 2026Q4.5."""
    signature = release.download(f"https://raw.githubusercontent.com/{release.REPO}/{commit}/RELEASE.sig", 4096)
    archive = release.download(f"https://codeload.github.com/{release.REPO}/zip/{commit}", release.LIMIT)
    raw, files = release.payload(archive, info)
    release.verify_signature(raw, signature, ROOT / release.PUBLIC_KEY)
    catalogue = {name: base64.b64encode(data).decode("ascii") for name, data in
                 (("manifest", raw), ("signature", signature))}
    # The old installer expects the manifest and signature at the archive root.
    # Fixed entry timestamps also make interrupted transfers repeatable.
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as flat:
        for name, content in sorted((files | {release.MANIFEST: raw, "RELEASE.sig": signature}).items()):
            flat.writestr(ZipInfo(name), content, compress_type=ZIP_DEFLATED)
    return release.sha(raw), json.dumps(catalogue).encode("ascii"), buffer.getvalue()


def check_migration_site(raw, public_key, expected):
    installed = release.manifest(raw) if raw else None
    if not installed or installed["version"] != LEGACY_VERSION:
        raise ValueError("Cette réparation concerne uniquement TEC 2026Q4.5.")
    if expected is not None and installed != expected:
        raise ValueError("Le manifeste de l’hébergement diffère de celui servi par webe.li.")
    if public_key != (ROOT / release.PUBLIC_KEY).read_bytes():
        raise ValueError("La clé de diffusion installée diffère de celle du poste de publication.")


def write_catalogue(info, revision, catalogue, package, read, write):
    previous = read("release.json")
    if previous is not None:
        try:
            metadata = json.loads(previous)
            raw = base64.b64decode(metadata["manifest"], validate=True)
            signature = base64.b64decode(metadata["signature"], validate=True)
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError("Le catalogue privé existant est illisible. Vérifiez le dossier de distribution.") from error
        release.verify_signature(raw, signature, ROOT / release.PUBLIC_KEY)
        cached_version = release.version_key(release.manifest(raw)["version"])
        if release.sha(raw) != revision and cached_version >= release.version_key(info["version"]):
            raise ValueError("Un catalogue de version égale ou plus récente est déjà disponible.")
    # Publish the pointer only after the archive has been transferred and verified.
    name = revision + ".zip"
    write(name, package, read(name))
    write("release.json", catalogue, previous)


def prepare_migration(ftp, info, revision, catalogue, package, *, expected=None):
    check_migration_site(ftp_read(ftp, WEB_DIR + "/" + release.MANIFEST),
                         ftp_read(ftp, WEB_DIR + "/" + release.PUBLIC_KEY), expected)
    ftp.cwd(PRIVATE_DIR)
    folder = PRIVATE_DIR + "/distribution/"
    ftp_dir(ftp, folder, private=True)

    def write(name, content, previous):
        ftp_create(ftp, folder + name, content, private=True, previous=previous)

    write_catalogue(info, revision, catalogue, package, lambda name: ftp_read(ftp, folder + name), write)


def hostpoint_mount():
    """Find the TEC hosting account already connected in the Linux file manager."""
    if not sys.platform.startswith("linux"):
        return None
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    try:
        entries = list((runtime / "gvfs").iterdir())
    except OSError:
        # An unavailable desktop mount must not prevent using the FTPS account.
        return None
    matches = []
    for path in entries:
        protocol, _, options = path.name.partition(":")
        fields = dict(item.split("=", 1) for item in options.split(",") if "=" in item)
        if protocol not in ("ftp", "ftps", "ftpis", "sftp") or fields.get("host", "").lower() != FTPS_HOST:
            continue
        try:
            has_site = (path / WEB_DIR.lstrip("/") / release.MANIFEST).is_file()
            if has_site and (path / PRIVATE_DIR.lstrip("/")).is_dir():
                matches.append(path)
        except OSError:
            continue
    if len(matches) == 1:
        return matches[0]
    if matches:
        print("Plusieurs connexions Hostpoint correspondent à TEC. Utilisation du compte FTPS.")
    return None


def prepare_mounted_migration(mount, live, info, revision, catalogue, package):
    web = mount / WEB_DIR.lstrip("/")
    check_migration_site((web / release.MANIFEST).read_bytes(), (web / release.PUBLIC_KEY).read_bytes(), live)
    folder = release.safe_path(mount, PRIVATE_DIR.lstrip("/") + "/distribution")
    folder.mkdir(mode=0o700, exist_ok=True)

    def read(name):
        try:
            return release.safe_path(folder, name).read_bytes()
        except FileNotFoundError:
            return None

    def write(name, content, previous):
        if previous == content:
            return
        temp = folder / (".tec-" + secrets.token_hex(12))
        stream = temp.open("xb")
        try:
            with stream:
                stream.write(content)
            if temp.read_bytes() != content:
                raise ValueError(f"Transfert Hostpoint incomplet : {name}")
            if read(name) != previous:
                raise ValueError(f"Le fichier {name} a changé. Relancez la vérification.")
            temp.replace(folder / name)
        finally:
            temp.unlink(missing_ok=True)

    write_catalogue(info, revision, catalogue, package, read, write)


def repair_hosted_updates():
    try:
        live = release.manifest(release.download("https://webe.li/tec/RELEASE.json", 1024 * 1024))
    except release.ReleaseError as error:
        raise ValueError("Impossible de lire le manifeste installé sur https://webe.li/tec/RELEASE.json.") from error
    commit, info = release.latest()
    if live == info:
        print(f"webe.li/tec est à jour : {live['version']} (GitHub {commit[:12]}).")
        return
    if live["version"] == info["version"]:
        raise ValueError(f"Les manifestes de webe.li et de GitHub diffèrent pour la version {live['version']}.")
    if release.version_key(live["version"]) > release.version_key(info["version"]):
        print(f"Version installée : {live['version']}. La dernière version sur GitHub est {info['version']}.")
        return
    if live["version"] != LEGACY_VERSION:
        print(f"Version installée : {live['version']}. Version disponible sur GitHub : {info['version']}.")
        print(f"Ouvrez https://webe.li/tec/admin/ → Vérifier sur GitHub → Installer la version {info['version']}.")
        return
    revision, catalogue, package = migration_catalogue(commit, info)
    print(f"Version Git vérifiée : {info['version']} ({commit[:12]}). Préparation du catalogue privé de webe.li.")
    mount = hostpoint_mount()
    if mount is not None:
        print("Utilisation de la connexion Hostpoint ouverte sur ce poste.")
        prepare_mounted_migration(mount, live, info, revision, catalogue, package)
    else:
        user = os.environ.get("TEC_FTPS_USER") or input("Compte FTPS Hostpoint : ")
        password = os.environ.get("TEC_FTPS_PASSWORD") or getpass("Mot de passe FTPS Hostpoint : ")
        with FTP_TLS(context=ssl.create_default_context(), timeout=30) as ftp:
            ftp.connect(FTPS_HOST)
            ftp.login(user, password)
            ftp.prot_p()
            prepare_migration(ftp, info, revision, catalogue, package, expected=live)
    if json.loads(release.download(release.FEED + "release", 2 * 1024 * 1024)) != json.loads(catalogue):
        raise ValueError("Le catalogue servi par webe.li diffère de celui préparé.")
    print(f"Ouvrez https://webe.li/tec/admin/ → Vérifier sur webe.li → Installer la version {info['version']}.")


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
        for name in ["site_admin.py", "tec_release.py", "admin/hosted.py", "admin/index.html",
                     "admin/.htaccess", "admin/index.php", release.PUBLIC_KEY]:
            ftp_create(ftp, args.web_dir + "/" + name, files[name])
        relative_state = posixpath.relpath(args.private_dir, args.web_dir)
        # JSON double-quoted literals are valid PHP strings for these restricted values.
        if not re.fullmatch(r"/[\w./-]+", args.python) or not re.fullmatch(r"[a-zA-Z0-9.-]+(:[0-9]+)?", parts.netloc):
            raise ValueError("Origine ou interpréteur non reconnu.")
        config = ("<?php\nreturn ['state' => dirname(__DIR__) . " + json.dumps("/" + relative_state)
                  + ", 'origin' => " + json.dumps("https://" + parts.netloc) + ", 'python' => "
                  + json.dumps(args.python) + "];\n")
        ftp_create(ftp, args.web_dir + "/admin/instance.php", config.encode())
        ftp_create(ftp, marker, commit.encode(), True, previous=prior)
    print(f"Amorçage prêt. Installez {version} depuis {url}/admin/. Accès : {receipt}")


def menu():
    print("TEC · Diffusion des versions\n"
          "  1  Publier et pousser une version sur GitHub\n"
          "  2  Préparer une copie pour une installation locale\n"
          "  3  Première mise en ligne (GitHub et hébergement web)\n"
          "  4  Vérifier la version de webe.li/tec et réparer l’ancien catalogue si nécessaire\n"
          "  0  Quitter")
    while True:
        choice = input("Votre choix : ").strip()
        if choice == "0":
            return None
        if choice == "1":
            return ["publish"]
        if choice == "2":
            folder = input("Nouveau dossier de destination (Entrée pour annuler) : ").strip()
            return ["instance", "--", folder] if folder else []
        if choice == "3":
            return ["bootstrap"]
        if choice == "4":
            return ["repair"]
        print("Saisissez 1, 2, 3, 4 ou 0.")


def run_command(args):
    if args.command == "instance":
        build_instance(args.dossier)
        return
    with chdir(ROOT):
        if args.command == "publish":
            publish(args.remote, args.add)
        elif args.command == "bootstrap":
            bootstrap(args)
        elif args.command == "repair":
            repair_hosted_updates()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    push = commands.add_parser("publish", help="publier et pousser une version sur GitHub")
    first = commands.add_parser("bootstrap", help="première publication GitHub + activation du site via FTPS et HTTPS")
    commands.add_parser("repair", help="comparer webe.li à GitHub et préparer la transition depuis 2026Q4.5")
    for command in (push, first):
        command.add_argument("--add", action="append", default=[], metavar="FICHIER", help="inclure un nouveau fichier")
        command.add_argument("--remote", default=DEFAULT_REMOTE, help="transport Git de publication")
    first.add_argument("--url", default="https://webe.li/tec")
    first.add_argument("--web-dir", default=WEB_DIR)
    first.add_argument("--private-dir", default=PRIVATE_DIR)
    first.add_argument("--ftps-host", default=FTPS_HOST)
    first.add_argument("--python", default="/usr/local/bin/python3")
    first.add_argument("--access-file", type=Path, default=Path.home()/".config/informaticli/access/webe-li-tec.json")
    package = commands.add_parser("instance", help="préparer le logiciel local depuis le commit publié")
    package.add_argument("dossier", type=Path)
    if len(sys.argv) > 1:
        run_command(parser.parse_args())
        return
    while True:
        try:
            arguments = menu()
            if arguments is None:
                return
            if arguments:
                run_command(parser.parse_args(arguments))
        except EOFError:
            print()
            return
        except KeyboardInterrupt:
            print("\nOpération annulée.")
        except OPERATION_ERRORS as error:
            print(f"Opération impossible : {error}", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Opération interrompue.")
    except OPERATION_ERRORS as error:
        sys.exit(f"Publication TEC : {error}")
