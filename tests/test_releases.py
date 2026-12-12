import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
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

    def test_signed_deposit_and_offline_install(self):
        self.install("2026Q4.1", {}, bootstrap=True)
        raw, files = package("2026Q4.2", {})
        data = archive(raw, files, self.key)
        revision, info = release.deposit(self.root, self.state, data)
        self.assertEqual(revision, release.sha(raw))
        with patch.object(release, "download", side_effect=AssertionError("réseau")):
            release.apply_latest(self.root, self.state, revision)
        self.assertEqual(info, release.installed(self.root))
        fake = io.BytesIO()
        with ZipFile(io.BytesIO(data)) as src, ZipFile(fake, "w") as out:
            for name in src.namelist():
                out.writestr(name, b"changed" if name == "RELEASE.sig" else src.read(name))
        with self.assertRaises(release.ReleaseError):
            release.deposit(self.root, self.state, fake.getvalue())

    def test_version_number_is_monotone(self):
        v = tec.next_version(None)
        self.assertGreater(release.version_key(tec.next_version(v)), release.version_key(v))

    def test_menu_dispatches_publication_and_can_quit_without_changes(self):
        with patch("sys.argv", ["scripts/tec.py"]), patch("builtins.print"), patch.object(tec, "publish") as publish:
            with patch("builtins.input", side_effect=["invalide", "1"]):
                tec.main()
            publish.assert_called_once_with(tec.DEFAULT_REMOTE, [])
            publish.reset_mock()
            with patch("builtins.input", return_value="0"):
                tec.main()
            publish.assert_not_called()
