"""Exercise the administrator's real forms against an isolated site copy."""

import hashlib
import os
import secrets
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from ServeurHTTP_Web import StaticHandler
from site_admin import AdminError, SiteAdmin, open_admin, password_hash


class QuietHandler(StaticHandler):
    setup = SimpleHTTPRequestHandler.setup
    finish = SimpleHTTPRequestHandler.finish

    def log_message(self, *args):
        pass


class Form(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.inputs = {}
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and "name" in attrs:
            self.inputs[attrs["name"]] = attrs.get("value", "")


class AdminTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "site"
        self.root.mkdir()
        (self.root / "index.html").write_text("Accueil", encoding="utf-8")
        lab = self.root / "labs/python"
        lab.mkdir(parents=True)
        self.source = lab / "runner.py"
        self.original = b'print("initial")\r\n'
        self.source.write_bytes(self.original)
        self.name = "labs/python/runner.py"
        self.password = secrets.token_urlsafe(16)
        salt = secrets.token_bytes(16)
        self.admin = SiteAdmin(self.root, Path(tmp.name) / "private", salt, password_hash(self.password, salt))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        self.server.site_admin = self.admin
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = ""

    def request(self, path="/admin/", data=None, origin=None):
        headers = {"Cookie": self.cookie}
        method, body = "GET", None
        if data is not None:
            method, body = "POST", urlencode(data)
            headers.update({"Origin": origin or self.origin,
                            "Content-Type": "application/x-www-form-urlencoded"})
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            cookie = response.getheader("Set-Cookie")
            if cookie:
                self.cookie = cookie.split(";")[0]
            return response.status, dict(response.getheaders()), response.read().decode()
        finally:
            conn.close()

    def login(self):
        status, headers, _ = self.request(data=dict(action="login", username="admin", password=self.password))
        self.assertEqual(status, 303)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])

    def test_first_launch_creates_private_account_reused_after_restart(self):
        private = self.root.parent / "configuration"
        with patch.dict(os.environ, {"INFORMATICLI_ADMIN_DIR": str(private), "INFORMATICLI_ADMIN_ORIGIN": ""}):
            with patch("sys.stdin.isatty", return_value=True), patch("getpass.getpass", return_value=self.password):
                first = open_admin(self.root, "127.0.0.1")
            self.assertNotIn(self.password, (private / "account.json").read_text(encoding="utf-8"))
            token = first.login("admin", self.password)
            second = open_admin(self.root, "127.0.0.1")
            self.assertIsNone(second.session(token))
            self.assertTrue(second.session(second.login("admin", self.password)))
        with patch.dict(os.environ, {"INFORMATICLI_ADMIN_DIR": str(self.root / "private")}):
            with self.assertRaises(ValueError):
                open_admin(self.root, "127.0.0.1")

    def test_disabled_admin_explains_setup_and_refuses_writes(self):
        self.server.site_admin = None
        status, _, body = self.request()
        self.assertEqual(status, 200)
        self.assertIn("Activer l’accès administrateur", body)
        self.assertNotIn('type="password"', body)
        self.assertEqual(self.request(data={"action": "save"})[0], 403)

    def test_anonymous_access_login_origin_and_logout(self):
        path = "/admin/?file=" + self.name
        status, headers, body = self.request(path)
        self.assertEqual(status, 200)
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertEqual(headers["Referrer-Policy"], "same-origin")
        self.assertNotIn('id="source"', body)
        self.assertEqual(self.request(data=dict(action="save", file=self.name))[0], 403)
        self.assertEqual(self.request(data=dict(action="login", username="admin", password="invalid"))[0], 403)
        login = dict(action="login", username="admin", password=self.password)
        self.assertEqual(self.request(data=login, origin="https://other.invalid")[0], 403)
        self.login()
        csrf = Form(self.request(path)[2]).inputs["csrf"]
        old_cookie = self.cookie
        self.assertEqual(self.request(data=dict(action="logout", csrf=csrf))[0], 303)
        self.cookie = old_cookie
        self.assertNotIn('id="source"', self.request(path)[2])

    def test_save_conflict_restore_and_csrf(self):
        self.login()
        path = "/admin/?file=" + self.name
        form = Form(self.request(path)[2]).inputs
        form["content"] = 'print("modifié")\n'
        self.assertEqual(self.request(data={**form, "csrf": ""})[0], 403)
        self.assertEqual(self.request(data=form, origin="https://other.invalid")[0], 403)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(self.request(data=form)[0], 303)
        self.assertEqual(self.source.read_bytes(), 'print("modifié")\r\n'.encode())
        self.assertEqual(self.admin.backup(self.name).read_bytes(), self.original)
        stale = {**form, "content": "ma saisie <script>"}
        status, _, body = self.request(data=stale)
        self.assertEqual(status, 409)
        self.assertIn("ma saisie &lt;script&gt;", body)
        self.assertEqual(self.admin.backup(self.name).read_bytes(), self.original)
        previous = self.request(path + "&previous=1")[2]
        restore = Form(previous).inputs
        self.assertIn("initial", previous)
        restore["content"] = self.original.decode()
        self.assertEqual(self.request(data=restore)[0], 303)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_only_public_sources_can_be_written(self):
        secret = self.root.parent / "outside.txt"
        secret.write_text("privé", encoding="utf-8")
        (self.root / "site_admin.py").touch()
        (self.root / ".private.html").touch()
        (self.root / "link.html").symlink_to(secret)
        self.assertEqual(set(self.admin.sources()), {"index.html", self.name})
        self.login()
        form = Form(self.request()[2]).inputs
        for name in ("../outside.txt", "site_admin.py", "link.html", ".private.html", "new.html"):
            self.assertEqual(self.request(data={**form, "file": name, "content": "texte"})[0], 404)
        self.assertEqual(secret.read_text(encoding="utf-8"), "privé")

    def test_versions_are_offline_until_authenticated_post_with_csrf(self):
        with patch("tec_release.latest") as latest, patch("tec_release.apply_latest") as install:
            latest.return_value = ("a" * 40, {"version": "2026Q4.1"})
            self.assertEqual(self.request(data={"action": "check_release"})[0], 403)
            self.login()
            _, _, screen = self.request("/admin/?versions=1")
            csrf = Form(screen).inputs["csrf"]
            self.assertIn("Vérifier sur GitHub", screen)
            latest.assert_not_called()
            self.assertEqual(self.request(data={"action": "install_release", "commit": "a"*40})[0], 403)
            install.assert_not_called()
            status, _, screen = self.request(data={"action": "check_release", "csrf": csrf})
            self.assertEqual(status, 200)
            self.assertIn("Installer la version 2026Q4.1", screen)
            install.return_value = False
            status, _, _ = self.request(data={"action": "install_release", "commit": "a"*40, "csrf": csrf})
            self.assertEqual(status, 303)
            install.assert_called_once_with(self.root, self.admin.state, "a"*40)

    def test_insecure_network_and_untrusted_proxy(self):
        check = self.admin.request_origin
        self.assertIsNone(check("127.0.0.1", "192.168.1.7", None))
        self.assertIsNone(check("classe.example", "127.0.0.1", None))
        self.assertIsNone(check("127.0.0.1", "127.0.0.1", "https"))
        self.admin.origin = "https://classe.example"
        self.assertIsNone(check("classe.example", "127.0.0.1", "http"))
        self.assertIsNone(check("autre.example", "127.0.0.1", "https"))
        self.assertEqual(check("classe.example", "127.0.0.1", "https"), self.admin.origin)

    def test_failed_logins_are_limited_and_expired_sessions_cannot_save(self):
        self.login()
        form = Form(self.request()[2]).inputs
        token = self.cookie.split("=", 1)[1]
        self.admin.sessions[token] = (form["csrf"], 0)
        status, _, body = self.request(data={**form, "content": "saisie à récupérer"})
        self.assertEqual(status, 403)
        self.assertIn("saisie à récupérer", body)
        self.assertEqual((self.root / "index.html").read_text(encoding="utf-8"), "Accueil")
        for _ in range(5):
            self.assertEqual(self.request(data=dict(action="login", password="incorrect"))[0], 403)
        self.assertEqual(self.request(data=dict(action="login", username="admin", password=self.password))[0], 429)

    def test_conflicting_threads_cannot_both_save(self):
        from concurrent.futures import ThreadPoolExecutor

        revision = hashlib.sha256(self.original).hexdigest()

        def save(content):
            try:
                self.admin.save(self.name, content, revision)
            except AdminError as exc:
                return exc.status
            return 200

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(save, ["premier", "second"])), [200, 409])
        self.assertEqual(self.admin.backup(self.name).read_bytes(), self.original)
