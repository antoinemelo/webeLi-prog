import hashlib
import base64
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import tec_release as release
from scripts import tec


def package(version, files):
    files = dict.fromkeys(["index.html", "admin/index.php", "tec_release.py", "site_admin.py"], b"initial") | files
    hashes = {n: hashlib.sha256(v).hexdigest() for n, v in files.items()}
    raw = json.dumps(dict(application="webeLi-tec", format=1, version=version, files=hashes)).encode()
    return raw, files


def archive(raw, files, key):
    stream = io.BytesIO()
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key)], input=raw,
                               capture_output=True, check=True).stdout
    with ZipFile(stream, "w") as z:
        for name, data in (files | {release.MANIFEST: raw, "RELEASE.sig": signature}).items():
            z.writestr(name, data)
    return stream.getvalue()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "site"
        self.state = Path(tmp.name) / "private"
        self.root.mkdir()
        self.key = Path(tmp.name) / "private.pem"
        public = self.root / release.PUBLIC_KEY
        public.parent.mkdir(parents=True)
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                        "-out", str(self.key)], capture_output=True, check=True)
        public.write_bytes(subprocess.check_output(["openssl", "pkey", "-in", str(self.key), "-pubout"]))

    def install(self, version, files, **kwargs):
        return release.install(self.root, self.state, *package(version, files), **kwargs)

    def test_local_instance_resolves_destination_from_callers_directory(self):
        with patch.object(tec.sys, "argv", ["tec.py", "instance", "salle"]), \
                patch.object(tec, "build_instance") as build, patch.object(tec.os, "chdir") as chdir:
            tec.main()
        build.assert_called_once_with(Path("salle"))
        chdir.assert_not_called()

    def test_local_shortcuts_ship_in_instance_but_keep_the_web_manifest_compatible(self):
        raw, files = package("2026Q4.6", {})
        shortcuts = {"ServeurHTTP_Complet.bat": b"@echo off", "ServeurHTTP_PHP.py": b"from ServeurHTTP_Complet import main"}
        binary = archive(raw, files | shortcuts, self.key)
        with patch.object(tec, "git", return_value=binary):
            dest = self.root.parent / "Copie TEC"
            tec.build_instance(dest)
            for name, contents in shortcuts.items():
                self.assertEqual((dest / name).read_bytes(), contents)
            self.assertEqual(tec.snapshot("HEAD"), (raw, files))
        self.assertEqual(release.installed(dest)["files"].keys(), files.keys())

    def test_checked_upgrade_preserves_edits_data_and_deletes_only_owned_files(self):
        old = {"assets/js/obsolete.js": b"old", "assets/aide/aide.db": b"seed", "labs/html/index.html": b"old"}
        self.install("2026Q4.1", old, bootstrap=True)
        share = self.root / "partage" / "cours.txt"
        share.parent.mkdir()
        share.write_text("eleve")
        (self.root / "assets/aide/aide.db").write_bytes(b"school")
        (self.root / "index.html").write_bytes(b"local")
        new = {"assets/aide/aide.db": b"other", "labs/html/index.html": b"new"}
        raw, files = package("2026Q4.2", new)
        info = release.manifest(raw)
        revision = "b" * 40
        with patch.object(release, "latest", return_value=(revision, info)), patch.object(release, "download", return_value=archive(raw, files, self.key)) as get:
            with self.assertRaises(release.ReleaseError):
                release.apply_latest(self.root, self.state, "c" * 40)
            release.apply_latest(self.root, self.state, revision)
            release.apply_latest(self.root, self.state, revision)
            self.assertEqual(get.call_count, 1)
        self.assertFalse((self.root / "assets/js/obsolete.js").exists())
        self.assertEqual((self.root / "labs/html/index.html").read_bytes(), b"new")
        self.assertEqual((self.root / "index.html").read_bytes(), b"local")
        self.assertEqual((self.root / "assets/aide/aide.db").read_bytes(), b"school")
        self.assertEqual(share.read_text(), "eleve")

    def test_archive_tampering_invalid_paths_and_local_conflict(self):
        raw, files = package("2026Q4.1", {})
        with self.assertRaises(release.ReleaseError):
            release.payload(archive(raw, files | {"index.html": b"modified"}, self.key))
        for name in ("../a", ".", "/app.css", "admin/instance.php", "partage/db.html", "assets/.git/secret.js"):
            self.assertFalse(release.managed(name), name)
        self.install("2026Q4.1", {}, bootstrap=True)
        (self.root / "index.html").write_bytes(b"personal")
        with self.assertRaisesRegex(release.ReleaseError, "Modification locale"):
            self.install("2026Q4.2", {"index.html": b"change", "assets/another.html": b"new"})
        self.assertFalse((self.root / "assets/another.html").exists())

    def test_interrupted_update_restores_all_changes_and_can_retry(self):
        self.install("2026Q4.1", {}, bootstrap=True)
        new = {"admin/index.php": b"gateway", "index.html": b"changed"}
        real_write = release.write
        def fail_once(path, content, mode=0o644):
            if path.name == "index.html" and content == b"changed":
                raise OSError("écriture interrompue")
            real_write(path, content, mode)
        with patch.object(release, "write", side_effect=fail_once), self.assertRaises(OSError):
            self.install("2026Q4.2", new)
        self.assertEqual((self.root / "admin/index.php").read_bytes(), b"initial")
        self.assertEqual(release.installed(self.root)["version"], "2026Q4.1")
        self.install("2026Q4.2", new)
        self.assertEqual(release.installed(self.root)["version"], "2026Q4.2")

    def test_initial_install_requires_commit_bound_permission(self):
        raw, files = package("2026Q4.1", {})
        with patch.object(release, "latest", return_value=("a"*40, release.manifest(raw))), patch.object(release, "download", return_value=archive(raw, files, self.key)):
            with self.assertRaisesRegex(release.ReleaseError, "Initialisez"):
                release.apply_latest(self.root, self.state, "a"*40)
            (self.state / "bootstrap-commit").write_text("a"*40)
            release.apply_latest(self.root, self.state, "a"*40)
            self.assertFalse((self.state / "bootstrap-commit").exists())

    def test_github_commit_archive_requires_the_publishers_signature(self):
        self.install("2026Q4.1", {}, bootstrap=True)
        raw, files = package("2026Q4.2", {"index.html": b"new"})
        commit = "1" * 40
        good = archive(raw, files, self.key)
        ref = json.dumps({"object": {"type": "commit", "sha": commit}}).encode()
        for signature in (b"invalid", None, True):
            stream = io.BytesIO()
            with ZipFile(io.BytesIO(good)) as source, ZipFile(stream, "w") as dest:
                for name in source.namelist():
                    data = source.read(name)
                    if name == "RELEASE.sig" and signature is not True:
                        if signature is None:
                            continue
                        data = signature
                    dest.writestr("repo-" + commit + "/" + name, data)
            with patch.object(release, "download", side_effect=[ref, raw, stream.getvalue()]) as fetch:
                if signature is True:
                    release.apply_latest(self.root, self.state, commit)
                    self.assertEqual((self.root / "index.html").read_bytes(), b"new")
                else:
                    with self.assertRaises(release.ReleaseError):
                        release.apply_latest(self.root, self.state, commit)
                    self.assertEqual((self.root / "index.html").read_bytes(), b"initial")
                self.assertIn(commit, fetch.call_args_list[1].args[0])
                self.assertTrue(fetch.call_args_list[2].args[0].endswith("/zip/" + commit))
        with patch.object(release, "download", side_effect=[ref,raw]) as fetch:
            self.assertFalse(release.apply_latest(self.root, self.state, commit))
            self.assertEqual(fetch.call_count, 2)

    def test_upgrade_keeps_custom_diagnostics_and_offers_new_catalogue(self):
        for custom in (False, True):
            with self.subTest(custom=custom):
                root = self.root / str(custom)
                root.mkdir()
                key = release.DIAGNOSTICS
                release.install(root,self.state,*package("2026Q4.1",{key:b"old"}),bootstrap=True)
                if custom:
                    (root / key).write_bytes(b"custom")
                release.install(root,self.state,*package("2026Q4.2",{key:b"new"}))
                self.assertEqual((root / key).read_bytes(), b"custom" if custom else b"new")
                cached = self.state / "catalogues" / (release.sha(b"new") + ".json")
                self.assertEqual(cached.read_bytes(), b"new")

    def test_version_number_is_monotone(self):
        v = tec.next_version(None)
        self.assertGreater(release.version_key(tec.next_version(v)), release.version_key(v))

    def test_migration_adapts_only_the_verified_git_payload(self):
        raw, files = package("2026Q4.6", {})
        git_zip = io.BytesIO()
        with ZipFile(io.BytesIO(archive(raw, files, self.key))) as signed, ZipFile(git_zip, "w") as out:
            signature = signed.read("RELEASE.sig")
            for name in signed.namelist():
                out.writestr("repo-commit/" + name, signed.read(name))
            out.writestr("repo-commit/tests/test.py", b"not distributed")
        commit = "a" * 40
        with patch.object(tec, "ROOT", self.root):
            with patch.object(release, "download", side_effect=[signature, git_zip.getvalue()]) as fetch:
                revision, pointer, flat = tec.migration_catalogue(commit, release.manifest(raw))
                self.assertTrue(all(commit in c.args[0] for c in fetch.call_args_list))
            with patch.object(release, "download", side_effect=[b"invalid", git_zip.getvalue()]):
                with self.assertRaises(release.ReleaseError):
                    tec.migration_catalogue(commit, release.manifest(raw))
        self.assertEqual(revision, release.sha(raw))
        metadata = json.loads(pointer)
        self.assertEqual(base64.b64decode(metadata["manifest"]), raw)
        self.assertEqual(base64.b64decode(metadata["signature"]), signature)
        with ZipFile(io.BytesIO(flat)) as migrated:
            self.assertEqual(set(migrated.namelist()), set(files) | {"RELEASE.json", "RELEASE.sig"})
            self.assertEqual(migrated.read("RELEASE.sig"), signature)
        self.assertEqual(release.payload(flat), (raw, files))

    def test_migration_publishes_private_pointer_last_and_retries(self):
        raw, _ = package("2026Q4.5", {})
        new_raw, files = package("2026Q4.6", {})
        info = release.manifest(new_raw)
        signature = subprocess.run(["openssl","dgst","-sha256","-sign",str(self.key)], input=new_raw,
                                   check=True, capture_output=True).stdout
        pointer = json.dumps({"manifest":base64.b64encode(new_raw).decode(),
                              "signature":base64.b64encode(signature).decode()}).encode()
        folder = tec.PRIVATE_DIR + "/distribution/"
        public = {tec.WEB_DIR + "/RELEASE.json":raw,
                  tec.WEB_DIR + "/" + release.PUBLIC_KEY:(self.root / release.PUBLIC_KEY).read_bytes()}
        remote = dict(public)
        args = (Mock(), info, release.sha(new_raw), pointer, archive(new_raw, files, self.key))
        writes = []
        def create(ftp, name, content, private=False, previous=None):
            self.assertTrue(private)
            self.assertTrue(name.startswith(folder))
            self.assertEqual(remote.get(name), previous)
            writes.append(name)
            remote[name] = content
        with patch.object(tec, "ROOT", self.root), patch.object(tec, "ftp_dir"), \
                patch.object(tec, "ftp_read", side_effect=lambda ftp, name: remote.get(name)):
            with patch.object(tec, "ftp_create", side_effect=OSError("interrupted")), self.assertRaises(OSError):
                tec.prepare_migration(*args)
            self.assertEqual(remote, public)
            with patch.object(tec, "ftp_create", side_effect=create):
                tec.prepare_migration(*args)
                tec.prepare_migration(*args)
                self.assertEqual(writes, [folder + args[2] + ".zip", folder + "release.json"] * 2)
                remote[tec.WEB_DIR + "/RELEASE.json"] = new_raw
                with self.assertRaisesRegex(ValueError, "uniquement TEC"):
                    tec.prepare_migration(*args)

    def test_repair_menu_and_current_git_release(self):
        with patch("sys.argv", ["scripts/tec.py"]), patch("builtins.input", side_effect=["4", "0"]), \
                patch("builtins.print"), patch.object(tec, "repair_hosted_updates") as repair:
            tec.main()
            repair.assert_called_once_with()
        raw, _ = package("2026Q4.6", {})
        with patch.object(release, "download", return_value=raw), patch("builtins.print") as output, \
                patch.object(tec, "hostpoint_mount") as mount, patch.object(tec, "FTP_TLS") as ftps, \
                patch.object(release, "latest", return_value=("a"*40, release.manifest(raw))):
            tec.repair_hosted_updates()
            self.assertIn("à jour", output.call_args.args[0])
            mount.assert_not_called()
            ftps.assert_not_called()

    def test_repair_directs_new_releases_to_admin_and_detects_same_version_conflict(self):
        raw, _ = package("2026Q4.6", {})
        with patch.object(release, "download", return_value=raw), patch("builtins.print") as output, \
                patch.object(tec, "migration_catalogue") as build, patch.object(release, "latest") as latest:
            new, _ = package("2026Q4.7", {})
            latest.return_value = ("b"*40, release.manifest(new))
            tec.repair_hosted_updates()
            self.assertIn("Vérifier sur GitHub → Installer la version 2026Q4.7", output.call_args.args[0])
            changed, _ = package("2026Q4.6", {"index.html":b"changed"})
            latest.return_value = ("c"*40, release.manifest(changed))
            with self.assertRaisesRegex(ValueError, "manifestes.*diffèrent"):
                tec.repair_hosted_updates()
            build.assert_not_called()

    def test_repair_uses_existing_hostpoint_mount_and_resumes_private_transfer(self):
        old, _ = package("2026Q4.5", {})
        raw, files = package("2026Q4.6", {})
        flat = archive(raw, files, self.key)
        with ZipFile(io.BytesIO(flat)) as z:
            pointer = json.dumps({"manifest":base64.b64encode(raw).decode(),
                                  "signature":base64.b64encode(z.read("RELEASE.sig")).decode()}).encode()
        runtime = self.root.parent / "runtime"
        mount = runtime / "gvfs" / ("ftp:host=" + tec.FTPS_HOST + ",user=test")
        web = mount / tec.WEB_DIR.lstrip("/")
        state = mount / tec.PRIVATE_DIR.lstrip("/")
        state.mkdir(parents=True)
        key = web / release.PUBLIC_KEY
        key.parent.mkdir(parents=True)
        key.write_bytes((self.root / release.PUBLIC_KEY).read_bytes())
        (web / release.MANIFEST).write_bytes(old)
        folder = state / "distribution"

        def download(url, limit):
            if url == release.FEED + "release":
                return (folder / "release.json").read_bytes()
            self.assertEqual(url, "https://webe.li/tec/RELEASE.json")
            return old

        with patch.dict(os.environ, {"XDG_RUNTIME_DIR":str(runtime)}), patch("sys.platform", "linux"), \
                patch.object(tec, "ROOT", self.root), patch.object(tec, "FTP_TLS") as ftps, \
                patch.object(release, "download", side_effect=download), patch("builtins.print"), \
                patch.object(release, "latest", return_value=("a"*40, release.manifest(raw))), \
                patch.object(tec, "migration_catalogue", return_value=(release.sha(raw), pointer, flat)):
            replace = Path.replace
            def interrupt_pointer(path, target):
                if target.name == "release.json":
                    raise OSError("transfert interrompu")
                return replace(path, target)
            with patch.object(Path, "replace", new=interrupt_pointer), self.assertRaises(OSError):
                tec.repair_hosted_updates()
            self.assertEqual([p.name for p in folder.iterdir()], [release.sha(raw) + ".zip"])
            for _ in range(2):
                tec.repair_hosted_updates()
            self.assertEqual((folder / (release.sha(raw) + ".zip")).read_bytes(), flat)
            self.assertEqual((folder / "release.json").read_bytes(), pointer)
            self.assertEqual((web / release.MANIFEST).read_bytes(), old)
            key.write_bytes(b"different key")
            with self.assertRaisesRegex(ValueError, "clé de diffusion"):
                tec.repair_hosted_updates()
            ftps.assert_not_called()

    def test_menu_dispatches_publication_and_can_quit_without_changes(self):
        with patch("sys.argv", ["scripts/tec.py"]), patch("builtins.print"), \
                patch.object(tec, "publish") as publish, patch.object(tec, "bootstrap") as bootstrap:
            with patch("builtins.input", side_effect=["invalide", "1", "3", "0"]):
                tec.main()
            publish.assert_called_once_with(tec.DEFAULT_REMOTE, [])
            bootstrap.assert_called_once()
            publish.reset_mock()
            with patch("builtins.input", return_value="0"):
                tec.main()
            publish.assert_not_called()

    def test_menu_resumes_after_cancellation_or_error_and_keeps_relative_destinations(self):
        start = Path.cwd()
        seen = []
        def record(path):
            seen.append((Path.cwd(), path))

        choices = ["2", "", "2", KeyboardInterrupt(), "4", "2", "-salle", "0"]
        with patch.object(tec, "ROOT", self.root), patch("sys.argv", ["tec.py"]), \
                patch("builtins.input", side_effect=choices), patch("builtins.print") as output, \
                patch.object(tec, "repair_hosted_updates", side_effect=OSError("hors ligne")), \
                patch.object(tec, "build_instance", side_effect=record):
            tec.main()
        self.assertEqual(seen, [(start, Path("-salle"))])
        output.assert_any_call("Opération impossible : hors ligne", file=tec.sys.stderr)
