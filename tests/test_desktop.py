from http.client import HTTPConnection
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import tec_release as release
from desktop import updates
from desktop.workspace import REFERENCES, Workspace, unpack
from scripts import tec

ROOT = Path(__file__).resolve().parents[1]


class BuildTests(unittest.TestCase):
    def test_archive_keeps_signed_bytes_with_windows_git_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=root, check=True)
            with patch.object(tec, "ROOT", root):
                source = b"print(1)\nprint(2)\n"
                (root / "atelier.py").write_bytes(source)
                tec.git("-c", "core.autocrlf=false", "add", "atelier.py")
                tree = tec.git("write-tree")
                tec.git("config", "core.autocrlf", "true")
                tec.git("config", "core.eol", "crlf")
                with ZipFile(io.BytesIO(tec.git_archive(tree))) as archive:
                    self.assertEqual(archive.read("atelier.py"), source)


@unittest.skipUnless(updates.sys.platform.startswith("linux"), "Menu Debian")
class DesktopMenuTests(unittest.TestCase):
    def test_desktop_browser_wins_over_http_handler(self):
        from desktop import system_browser
        with tempfile.TemporaryDirectory() as tmp:
            env = {"XDG_DATA_HOME": tmp, "XDG_DATA_DIRS": tmp}
            with patch.object(subprocess, "check_output", return_value="chromium.desktop") as settings, \
                 patch.object(shutil, "which", side_effect=lambda name: "/usr/bin/" + name), \
                 patch.object(subprocess, "Popen") as start, patch.object(system_browser, "system_environment", return_value=env):
                system_browser.open_linux("http://127.0.0.1:5010/", Path(tmp))
            settings.assert_called_once()
            self.assertEqual(settings.call_args.args[0], ["xdg-settings", "get", "default-web-browser"])
            command = start.call_args.args[0]
            self.assertEqual(command[0], "/usr/bin/chromium")
            self.assertIn("--app=http://127.0.0.1:5010/", command)

    def test_personal_uninstall_keeps_work_accounts_and_unrelated_files(self):
        from desktop import linux_menu
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            program = base / "source/TECd"
            site = program.parent / "_internal/site"
            (site / "assets/images").mkdir(parents=True)
            shutil.copyfile(ROOT / "RELEASE.json", site / "RELEASE.json")
            (site / "assets/images/tec-192.png").write_bytes(b"icon")
            program.write_bytes(b"program")
            program.chmod(0o755)
            version = release.installed(ROOT)["version"]
            home = base / "data"
            entry = linux_menu.install(program, version, home)
            installed = home / "tecd-programmes" / version
            keep = [installed / "TEC-Données/travaux.tec.json", installed / "TECd/mon-script.py",
                    home / "TEC/TEC/comptes/poste.json"]
            for path in keep:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("à garder")
            trash = base / "trash"
            trash.mkdir()
            def move(cmd, **kwargs):
                self.assertEqual(cmd[:3], ["gio", "trash", "--"])
                for item in cmd[3:]:
                    shutil.move(item, trash / Path(item).name)
            with patch.object(subprocess, "run", side_effect=move):
                linux_menu.uninstall(home)
            self.assertFalse(entry.exists())
            self.assertFalse((installed / "TECd/TECd").exists())
            self.assertTrue(all(p.read_text() == "à garder" for p in keep))


class DesktopFileTests(unittest.TestCase):
    def setUp(self):
        from desktop.documents import DesktopFiles
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.files = DesktopFiles(self.folder)

    def test_first_save_uses_only_the_selected_path(self):
        target = self.folder / "Élève.py"
        options = {"save": True, "name": target.name, "extensions": [".py"]}
        with patch("desktop.documents.choose_files", return_value=[]):
            self.assertEqual(self.files.pick(options), [])
        with patch("desktop.documents.choose_files", return_value=[target]):
            item, = self.files.pick(options)
        with self.assertRaises(KeyError):
            self.files.write(str(target), b"abc", "new")
        self.assertFalse(target.exists())
        content = 'print("réussi")'.encode()
        revision = self.files.write(item["id"], content, item["revision"])
        self.assertEqual(self.files.read(item["id"]), (content, revision, target.stat().st_mtime_ns // 1_000_000))
        self.assertEqual(self.files.python_document(target), item["id"])
        target.write_bytes(b"# modification externe")
        with self.assertRaises(ValueError):
            self.files.write(item["id"], b"replacement", revision)
        self.assertEqual(target.read_bytes(), b"# modification externe")

    def test_download_is_one_copy_and_cancellation_preserves_it(self):
        target = self.folder / "données.zip"
        with patch("desktop.documents.choose_files", return_value=[target]):
            self.assertTrue(self.files.download(target.name, bytes(range(256))))
        with patch("desktop.documents.choose_files", return_value=[]):
            self.assertFalse(self.files.download(target.name, b"autre contenu"))
        self.assertEqual(target.read_bytes(), bytes(range(256)))
        self.assertFalse(self.files.paths)
        script = self.folder / "élève.py"
        source = "# coding: latin-1\nnom = 'Zoé'\n"
        with patch("desktop.documents.choose_files", return_value=[script]):
            self.files.download(script.name, source.encode())
        self.assertEqual(script.read_bytes(), source.encode("latin-1"))

    def test_mac_panel_stops_when_the_request_closes(self):
        from desktop.documents import choose_files
        with patch("sys.platform", "darwin"), patch("desktop.documents.subprocess.Popen") as start:
            proc = start.return_value.__enter__.return_value
            proc.communicate.side_effect = [subprocess.TimeoutExpired("osascript", .25), ("", "")]
            self.assertEqual(choose_files(self.folder, {"save": True}, iter([False, True]).__next__), [])
            self.assertEqual(start.call_args.args[0][0], "/usr/bin/osascript")
            proc.kill.assert_called_once()

    @unittest.skipUnless(shutil.which("node"), "Node.js pour simuler la géométrie AppKit")
    def test_mac_file_panel_centers_with_and_without_geometry(self):
        script = """
const assert = require('node:assert/strict');
const vm = require('node:vm');
const screens = {count:1, objectAtIndex:i => displays[i]};
const displays = [{frame:'main'}, {frame:'left', visibleFrame:{origin:{x:-1600,y:30}, size:{width:1600,height:900}}}];
const appKit = {NSScreen:{screens}, NSEvent:{mouseLocation:{x:-800,y:500}},
  NSPointInRect:(_, frame) => frame === 'left', NSMakePoint:(x,y) => [x,y]};
const context = vm.createContext({ObjC:{import() {}}, $:appKit});
vm.runInContext(require('node:fs').readFileSync(process.argv[1], 'utf8'), context);
let nativeCenters = 0, position;
const panel = {get center() { nativeCenters++; }, setFrameOrigin(point) { position = point; }};
context.centerPanel(panel);
assert.equal(nativeCenters, 1);
screens.count = 2;
context.centerPanel(panel); // Intel can return undefined for panel.frame.
assert.equal(nativeCenters, 2);
assert.equal(position, undefined);
panel.frame = {size:{width:600,height:400}};
context.centerPanel(panel);
assert.deepEqual(position, [-1100,280]);
"""
        subprocess.run(["node", "-e", script, str(ROOT / "desktop/mac-file-panel.js")], check=True, timeout=10)

    @unittest.skipUnless(sys.platform == "darwin", "Panneau AppKit de macOS")
    def test_native_mac_save_panel_configuration(self):
        # Only the test entry point is visible to osascript. AppKit uses a private
        # destination, without opening a modal dialog or browsing the user's Downloads.
        source = (ROOT / "desktop/mac-file-panel.js").read_text(encoding="utf-8")
        script = "const testPanel = (() => {\n" + source + "\nreturn makePanel;\n})();\n" + """
function run(argv) {
  const directory = $.NSURL.fileURLWithPathIsDirectory(argv[0], true);
  console.log('Création du panneau AppKit');
  const panel = testPanel({save:true, name:'Élève.py', extensions:['.py'], download:true}, directory);
  console.log('Lecture du panneau AppKit');
  return JSON.stringify([ObjC.unwrap(panel.nameFieldStringValue), ObjC.unwrap(panel.title),
    ObjC.unwrap(panel.directoryURL.path), Number($.NSApplication.sharedApplication.activationPolicy)]);
}"""
        probe = self.folder / "panel.js"
        probe.write_text(script, encoding="utf-8")
        command = ["/usr/bin/osascript", "-l", "JavaScript", str(probe), str(self.folder)]
        try:
            reply = subprocess.run(command, capture_output=True, timeout=90)
        except subprocess.TimeoutExpired as error:
            self.fail(f"Le panneau macOS ne répond pas : {error.stderr!r}")
        self.assertEqual(reply.returncode, 0, reply.stderr.decode(errors="replace"))
        name, title, directory, policy = json.loads(reply.stdout)
        self.assertEqual((name, title, policy), ("Élève.py", "Télécharger", 1))
        self.assertTrue(self.folder.samefile(directory))

    def test_python_text_preserves_declared_encoding_and_line_endings(self):
        target = self.folder / "élève.py"
        original = '# coding: latin-1\r\nprint("été")\r\n'
        target.write_bytes(original.encode("latin-1"))
        key = self.files.python_document(target)
        text, revision, _ = self.files.read(key)
        self.assertEqual(text.decode(), original)
        edited = original.replace("été", "après")
        self.files.write(key, edited.replace("\r\n", "\n").encode(), revision)
        self.assertEqual(target.read_bytes(), edited.encode("latin-1"))


@unittest.skipUnless(importlib.util.find_spec("cryptography") and importlib.util.find_spec("websockets"), "Dépendances du paquet TECd")
class DesktopStartTests(unittest.TestCase):
    def setUp(self):
        from desktop.host import Runtime

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        workspace = Workspace(self.base / "documents", self.base / "local")
        self.runtime = Runtime(self.base / "local", ROOT, workspace, self.base / "comptes", None)
        self.addCleanup(self.runtime.close)

    def test_reopening_running_workspace_issues_only_one_use_links(self):
        from desktop.app import existing_session

        marker = self.base / "session.json"
        marker.write_text(json.dumps([self.runtime.port, self.runtime.reopen_key]))
        version = self.runtime.manifest["version"]
        self.assertIsNone(existing_session(marker, "9999Q4.1"))
        self.assertFalse(self.runtime.seeds)
        invitation = existing_session(marker, version)
        seed = invitation.split("/")[-1]
        self.assertTrue(self.runtime.redeem("127.0.0.1", seed))
        self.assertFalse(self.runtime.redeem("127.0.0.1", seed))
        marker.write_text(json.dumps([self.runtime.port, "invalid"]))
        self.assertIsNone(existing_session(marker, version))
        self.assertFalse((self.base / "comptes").exists())

    def test_startup_release_check_is_optional_offline_and_compares_versions(self):
        from unittest.mock import Mock
        self.runtime.updates = service = Mock()
        self.runtime.manifest["version"] = "2026Q4.9"
        service.check.side_effect = release.ReleaseError("hors ligne")
        self.runtime.release_checked.clear()
        self.runtime.check_startup_release()
        self.assertTrue(self.runtime.release_checked.is_set())
        self.assertIsNone(self.runtime.available_version)
        service.check.side_effect = None
        for version, expected in [("2026Q4.8", None), ("2026Q4.9", None), ("2026Q4.10", "2026Q4.10")]:
            service.check.return_value = ("digest", {"version": version})
            self.runtime.check_startup_release()
            self.assertEqual(self.runtime.available_version, expected)

    def test_new_launcher_waits_for_old_workspace_to_save_and_unlock(self):
        from types import SimpleNamespace
        from desktop import app
        folder = self.base / "partage"
        local = self.base / "profil"
        previous = Workspace(folder, local)
        self.addCleanup(previous.lock.close)
        args = SimpleNamespace(reglages=False, session_file=self.base / "lien", verifier_fenetre=None)

        def close_previous(_delay):
            previous.save({"script": "dernière frappe"}, self.runtime.site, self.runtime.manifest)
            previous.lock.close()

        with patch.object(app.time, "sleep", side_effect=close_previous), patch.object(app, "launch") as launch:
            reopened = app.open_workspace(folder, local, app.session_marker(local, folder), self.runtime.manifest["version"], args)
        self.addCleanup(reopened.lock.close)
        launch.assert_not_called()
        self.assertEqual(reopened.storage["script"], "dernière frappe")

    def test_saved_edits_channel_requires_the_workshop_session(self):
        from websockets.exceptions import InvalidStatus
        from websockets.sync.client import connect

        url = f"ws://127.0.0.1:{self.runtime.writer_port}/travaux"
        origin = f"http://127.0.0.1:{self.runtime.port}"
        with self.assertRaises(InvalidStatus):
            with connect(url, origin=origin, proxy=None):
                pass
        cookie = {"Cookie": f"{self.runtime.cookie}={self.runtime.tokens['127.0.0.1']}"}
        with self.assertRaises(InvalidStatus):
            with connect(url, origin="http://localhost", additional_headers=cookie, proxy=None):
                pass
        with connect(url, origin=origin, additional_headers=cookie, proxy=None) as writer:
            writer.send(json.dumps({"script": [1, "bonjour"]}))
        # The server may still be finishing its last disk write when close returns.
        import time
        for _ in range(100):
            if self.runtime.workspace.path.exists():
                break
            time.sleep(.02)
        self.assertEqual(unpack(self.runtime.workspace.path.read_bytes())[0]["script"], "bonjour")

    def test_admin_activation_requires_admin_origin_and_form_token(self):
        from urllib.parse import urlencode

        instance = self.runtime
        connection = HTTPConnection("127.0.0.1", instance.port)
        self.addCleanup(connection.close)
        for host, origin, token in (("127.0.0.1", "127.0.0.1", instance.setup_csrf),
                                    ("localhost", "127.0.0.1", instance.setup_csrf),
                                    ("localhost", "localhost", "invalid")):
            headers = {"Cookie": f"{instance.cookie}={instance.tokens[host]}", "Host": f"{host}:{instance.port}",
                       "Origin": f"http://{origin}:{instance.port}", "Content-Type": "application/x-www-form-urlencoded"}
            body = urlencode(dict(action="activate", csrf=token, password="classroom-password", confirmation="classroom-password"))
            connection.request("POST", "/admin/", body, headers)
            response = connection.getresponse()
            response.read()
            self.assertEqual(response.status, 403)
        self.assertFalse((self.base / "comptes").exists())


class PortableWorkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.site = self.base / "site"
        for name in REFERENCES:
            dest = self.site / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        self.manifest = {"files": {n: release.sha((self.site / n).read_bytes()) for n in REFERENCES}}

    def opened(self, folder="élève", session="session A"):
        workspace = Workspace(self.base / folder, self.base / session)
        self.addCleanup(workspace.lock.close)
        return workspace

    def test_work_moves_with_personal_folder(self):
        one = self.opened()
        one.save({"lang": "de", "code": "prénom"}, self.site, self.manifest)
        old = one.path.stat().st_mtime_ns
        one.save({"lang": "de", "code": "prénom"}, self.site, self.manifest)
        self.assertEqual(one.path.stat().st_mtime_ns, old)
        shutil.copytree(one.folder, self.base / "clé")
        other = self.opened("clé", "session B")
        self.assertEqual(other.storage["code"], "prénom")
        self.assertFalse(other.references)

    def test_concurrent_edit_preserves_both_and_local_journal_is_portable(self):
        one = self.opened()
        with self.assertRaisesRegex(ValueError, "déjà ouvert"):
            self.opened()
        other = self.opened(session="session B")
        one.save({"answer": "A"}, self.site, self.manifest)
        with self.assertRaisesRegex(ValueError, "autre poste"):
            other.save({"answer": "B"}, self.site, self.manifest)
        self.assertEqual(unpack(other.pending.read_bytes())[0]["answer"], "B")
        self.assertEqual(unpack(one.path.read_bytes())[0]["answer"], "A")

    def test_disconnected_write_replays_on_next_launch(self):
        one = self.opened()
        one.save({"answer": "1"}, self.site, self.manifest)
        one.folder.rename(self.base / "débranché")
        with self.assertRaises(OSError):
            one.save({"answer": "2"}, self.site, self.manifest)
        one.lock.close()
        (self.base / "débranché").rename(one.folder)
        restarted = self.opened()
        self.assertEqual(restarted.storage, {"answer": "2"})
        restarted.save(restarted.storage, self.site, self.manifest)
        self.assertFalse(restarted.pending.exists())

    def test_custom_reference_survives_moving(self):
        one = self.opened()
        path = self.site / release.DIAGNOSTICS
        changed = json.dumps(json.loads(path.read_bytes()), ensure_ascii=True).encode()
        path.write_bytes(changed)
        one.save({}, self.site, self.manifest)
        one.lock.close()
        shutil.copyfile(ROOT / release.DIAGNOSTICS, path)
        self.opened().restore_references(self.site)
        self.assertEqual(path.read_bytes(), changed)


@unittest.skipUnless(importlib.util.find_spec("cryptography"), "Module de récupération facultatif")
class DesktopAccountTests(unittest.TestCase):
    def test_station_identity_and_offline_recovery(self):
        from desktop import accounts
        from site_admin import AdminError
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            key = root / "école.pem"
            public = accounts.make_recovery_key(key, "phrase secrète de test")
            with patch.object(accounts, "machine", return_value="école-01"):
                policy = accounts.account_path(root)
                with self.assertRaises(ValueError):
                    accounts.create_account(policy, "court")
                accounts.create_account(policy, "premier-secret", public)
                admin = accounts.DesktopAdmin(ROOT, root, policy)
                token = admin.login("admin", "premier-secret")
                challenge = admin.begin_recovery()
                answer = accounts.sign_challenge(key, "phrase secrète de test", challenge)
                with patch("desktop.accounts.time.monotonic", return_value=float("inf")):
                    with self.assertRaises(ValueError):
                        admin.finish_recovery(challenge, answer, "autre-secret")
                admin.finish_recovery(challenge, answer, "autre-secret")
                with self.assertRaises(ValueError):
                    admin.finish_recovery(challenge, answer, "encore-un-secret")
                self.assertFalse(admin.session(token))
                with self.assertRaises(AdminError):
                    admin.login("admin", "premier-secret")
                self.assertTrue(admin.login("admin", "autre-secret"))
            with patch.object(accounts, "machine", return_value="école-02"):
                self.assertNotEqual(policy, accounts.account_path(root))
                with self.assertRaises(ValueError):
                    accounts.DesktopAdmin(ROOT, root, policy)


class UpdateTests(unittest.TestCase):
    def test_mac_installs_in_profile_and_reads_older_adjacent_versions(self):
        with tempfile.TemporaryDirectory() as tmp, patch("sys.platform", "darwin"), patch.dict(os.environ, TEC_VERSIONS=""):
            origin, local = Path(tmp) / "Applications", Path(tmp) / "profil"
            service = updates.Updates.for_installation(ROOT, origin, local)
            self.assertEqual(service.shared.parent, local / "versions")
            self.assertFalse(origin.exists())
            service.current = "2000Q1.1"
            version = release.installed(ROOT)["version"]
            def install(base):
                folder = base / version
                program = updates.executable(folder)
                program.parent.mkdir(parents=True)
                program.touch()
                site = folder / "TECd.app/Contents/Resources/site"
                site.mkdir(parents=True)
                for name in ("RELEASE.json", "RELEASE.sig"):
                    shutil.copyfile(ROOT / name, site / name)
                return program
            legacy = install(origin / "TEC-Versions" / service.local.name)
            self.assertEqual(service.installed_launcher(), legacy)
            personal = install(service.local)
            self.assertEqual(service.installed_launcher(), personal)
            with patch.dict(os.environ, TEC_VERSIONS=str(Path(tmp) / "école")):
                managed = updates.Updates.for_installation(ROOT, origin, local)
                self.assertEqual(managed.shared.parent, Path(tmp) / "école")

    def test_asset_names_match_web_downloads_and_builds(self):
        portal = (ROOT / "assets/js/portal.js").read_text()
        pipeline = (ROOT / ".github/workflows/desktop.yml").read_text()
        for system, arch in (("linux", "x86_64"), ("win32", "AMD64"), ("darwin", "arm64"), ("darwin", "x86_64")):
            with patch("sys.platform", system), patch("platform.machine", return_value=arch):
                self.assertIn(updates.package_name(), portal)
                self.assertIn(updates.package_name(), pipeline)

    def test_rejects_invalid_zip_paths(self):
        for name in ("TECd/../external", "TECd/C:file", "/TECd/x"):
            with ZipFile(io.BytesIO(), "w") as archive:
                archive.writestr(name, b"")
                with self.assertRaises(ValueError):
                    updates.validate_zip(archive)

    @unittest.skipUnless(os.name == "posix" and updates.sys.platform != "darwin", "Distribution Debian")
    def test_verified_archive_is_selected_only_after_complete_install(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            service = updates.Updates(ROOT, base / "shared", base / "local", ROOT / release.PUBLIC_KEY)
            service.current = "2000Q1.1"
            version = release.installed(ROOT)["version"]
            buffer = io.BytesIO()
            with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
                for source, name in ((ROOT / "RELEASE.json", "TECd/_internal/site/RELEASE.json"),
                                     (ROOT / "RELEASE.sig", "TECd/_internal/site/RELEASE.sig"),
                                     (ROOT / "index.html", "TECd/TECd")):
                    archive.add(source, arcname=name)
            raw = buffer.getvalue()
            digest = hashlib.sha256(raw).hexdigest()
            asset = {"size": len(raw), "browser_download_url":
                f"https://github.com/{release.REPO}/releases/download/v{version}/{updates.package_name()}"}
            with patch.object(updates, "latest", return_value=(version, digest, asset)):
                with patch.object(updates, "urlopen", return_value=io.BytesIO(raw[:-5])):
                    with self.assertRaises(release.ReleaseError):
                        service.install(digest)
                self.assertIsNone(service.installed_launcher())
                with patch.object(updates, "urlopen", return_value=io.BytesIO(raw)):
                    events = []
                    service.install(digest, lambda *event: events.append(event))
                with patch.object(updates, "urlopen") as download:
                    service.install(digest)
                    download.assert_not_called()
            self.assertEqual(events[0], ("download", 0, len(raw)))
            self.assertEqual(events[-3:], [("download", len(raw), len(raw)), ("verify",), ("install",)])
            chosen = service.installed_launcher()
            self.assertEqual(chosen, updates.executable(service.shared / version))
            self.assertEqual(service.installed_update(), (version, chosen))
            from types import SimpleNamespace
            from site_admin import versions_panel
            old = base / "ancien"
            old.mkdir()
            manifest = dict(release.installed(ROOT), version=service.current)
            (old / "RELEASE.json").write_text(json.dumps(manifest))
            panel = versions_panel(SimpleNamespace(updates=service, root=old), "csrf", (digest, {"version": version}))
            self.assertIn("Version en cours : <strong>2000Q1.1", panel)
            self.assertIn("prochaine ouverture : <strong>" + version, panel)
            self.assertNotIn("Installer la version", panel)
            (chosen.parent / "_internal/site/RELEASE.sig").write_bytes(b"invalid")
            self.assertIsNone(service.installed_launcher())
