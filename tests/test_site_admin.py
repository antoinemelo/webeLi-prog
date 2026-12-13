"""Exercise the administrator's real forms against an isolated site copy."""

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from html.parser import HTMLParser
from http.client import HTTPConnection
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from ServeurHTTP_Web import StaticHandler
from site_admin import AdminError, DIAGNOSTICS, GLOSSARY, ROOT, glossary_read, open_admin, password_hash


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
        private = self.root.parent / "private"
        private.mkdir(mode=0o700)
        self.account = private / "account.json"
        self.account.write_text(json.dumps({"salt": salt.hex(), "hash": password_hash(self.password, salt).hex()}))
        environment = patch.dict(os.environ, {"INFORMATICLI_ADMIN_DIR": str(private), "INFORMATICLI_ADMIN_ORIGIN": ""})
        environment.start()
        self.addCleanup(environment.stop)
        self.admin = open_admin(self.root, "127.0.0.1")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
        self.server.site_admin = self.admin
        self.port = self.server.server_port
        self.origin = f"http://127.0.0.1:{self.port}"
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = ""

    def request(self, path="/admin/", data=None, origin=None, accept=None):
        headers = {"Cookie": self.cookie}
        if accept:
            headers["Accept"] = accept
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
        self.assertIn("Connexion", self.request(path)[2])

    def test_dashboard_and_old_editor_urls_only_offer_updates_and_account(self):
        self.login()
        for path in ("/admin/", "/admin/?file=" + self.name + "&previous=1"):
            status, _, page = self.request(path)
            self.assertEqual(status, 200)
            self.assertIn("Versions et mises à jour", page)
            self.assertIn("Modifier mon mot de passe", page)
            self.assertNotIn("<textarea", page)
        csrf = Form(page).inputs["csrf"]
        self.assertEqual(self.request(data=dict(action="save", csrf=csrf, file=self.name,
                                                revision="", content="modifié"))[0], 400)
        self.assertNotIn("Déposer une version", page)
        self.assertEqual(self.request(data=dict(action="release_chunk",csrf=csrf))[0],400)
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_reference_data_roundtrip_independent_versions_and_stale_preview(self):
        for name in [GLOSSARY, DIAGNOSTICS]:
            target = self.root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.login()
        csrf = Form(self.request()[2]).inputs["csrf"]
        def get_json(route):
            status, _, content = self.request("/admin/?" + route)
            self.assertEqual(status, 200)
            return json.loads(content)
        def post(action, **data):
            status, _, content = self.request(data=dict(action=action, csrf=csrf, **data))
            self.assertEqual(status, 200, content)
            return json.loads(content)

        glossary = get_json("lexicon=data")
        errors = get_json("diagnostics=data")
        tables = glossary["tables"]
        with patch("site_admin.atomic_write", side_effect=AssertionError("écriture inutile")):
            unchanged = post("lex_preview", tables=json.dumps(tables), base=glossary["base"])
        self.assertIsNone(unchanged["draft"])
        old_text = tables["TERMES"][0]["explication"]
        tables["TERMES"][0]["explication"] = "Texte portable"
        preview = post("lex_preview", tables=json.dumps(tables), base=glossary["base"], version=45)
        self.assertEqual(glossary_read(self.root / GLOSSARY)["tables"]["TERMES"][0]["explication"], old_text)
        post("lex_publish", base=glossary["base"], draft=preview["draft"])
        self.assertEqual(self.request(data=dict(action="lex_publish", csrf=csrf, base=glossary["base"], draft=preview["draft"]))[0], 409)
        self.assertEqual(get_json("lexicon=data")["version"], 45)
        self.assertEqual(get_json("lexicon=previous")["tables"]["TERMES"][0]["explication"], old_text)
        self.assertEqual(get_json("diagnostics=data"), errors)
        with closing(HTTPConnection("127.0.0.1", self.port)) as client:
            client.request("GET", "/admin/?export=lexicon", headers={"Cookie":self.cookie})
            response = client.getresponse()
            self.assertEqual(response.getheader("Content-Disposition"), 'attachment; filename="aide.db"')
            self.assertEqual(response.read(), (self.root / GLOSSARY).read_bytes())

        export = get_json("export=diagnostics")
        export["version"] = 52
        export["entries"]["python.NameError"]["fr"] = "Un nom manque."
        export["examples"]["python.NameError"]["fr"] = "age = 12\nprint(age)"
        export["order"] = list(reversed(export.get("order", list(export["entries"]))))
        review = post("diagnostics_preview", contents=json.dumps(export), base=errors["base"])
        self.assertEqual(get_json("diagnostics=data"), errors)
        post("diagnostics_publish", draft=review["draft"], base=errors["base"])
        self.assertEqual(get_json("export=diagnostics"), export)
        self.assertEqual(get_json("lexicon=data")["version"], 45)
        self.assertEqual(get_json("diagnostics=previous")["entries"], errors["entries"])
        refreshed = get_json("diagnostics=data")
        self.assertIsNone(post("diagnostics_preview", contents=json.dumps(export), base=refreshed["base"])["draft"])
        with patch("tec_release.download", return_value=json.dumps({"lexicon":46,"diagnostics":53}).encode()) as download:
            self.assertEqual(post("reference_versions"), {"lexicon":46,"diagnostics":53})
            self.assertTrue(download.call_args.args[0].endswith("feed=versions"))
        export["entries"]["python.NameError"]["fr"] = []
        self.assertEqual(self.request(data=dict(action="diagnostics_preview", csrf=csrf, contents=json.dumps(export), base=refreshed["base"]))[0], 400)

    def password_form(self):
        status, _, page = self.request("/admin/?account=password")
        self.assertEqual(status, 200)
        self.assertIn('autocomplete="current-password"', page)
        form = Form(page).inputs
        new = secrets.token_urlsafe(24)
        return {**form, "current": self.password, "new": new, "confirmation": new}

    def test_change_password_rejects_invalid_requests_without_echoing_secrets(self):
        self.login()
        form = self.password_form()
        before = self.account.read_bytes()
        for replacement, status in (({"csrf": ""}, 403), ({"current": "incorrect"}, 403),
                                    ({"new": "court"}, 400), ({"confirmation": ""}, 400)):
            actual, _, page = self.request(data={**form, **replacement})
            self.assertEqual(actual, status)
            self.assertNotIn(form["new"], page)
            self.assertNotIn(self.password, page)
        self.assertEqual(self.request(data=form, origin="https://autre.invalid")[0], 403)
        with patch("site_admin.atomic_write", side_effect=OSError):
            self.assertEqual(self.request(data=form)[0], 500)
        self.assertEqual(self.account.read_bytes(), before)
        self.login()

    def test_changed_password_survives_restart_and_revokes_all_sessions(self):
        second = open_admin(self.root, "127.0.0.1")
        second_token = second.login("admin", self.password)
        self.login()
        old_cookie = self.cookie
        self.login()
        form = self.password_form()
        status, headers, _ = self.request(data=form)
        self.assertEqual(status, 303)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertIn("Mot de passe modifié", self.request(headers["Location"].replace("./", "/admin/"))[2])
        self.cookie = old_cookie
        self.assertIn("Connexion", self.request()[2])
        self.assertIsNone(second.session(second_token))
        with self.assertRaises(AdminError):
            second.login("admin", self.password)
        self.assertNotIn(form["new"], self.account.read_text())
        if os.name == "posix":
            self.assertEqual(self.account.stat().st_mode & 0o777, 0o600)
        restarted = open_admin(self.root, "127.0.0.1")
        self.assertTrue(restarted.session(restarted.login("admin", form["new"])))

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

    def test_desktop_installer_streams_progress_after_authorization(self):
        self.admin.updates = service = Mock()
        service.installed_update.return_value = None
        service.check.return_value = ("a" * 64, {"version": "2026Q4.1"})
        def install(digest, report):
            self.assertEqual(digest, "a" * 64)
            report("download", 10, 20)
            report("verify")
            report("install")
        service.install.side_effect = install
        form = {"action":"install_release", "commit":"a" * 64}
        self.assertEqual(self.request(data=form, accept="application/x-ndjson")[0], 403)
        service.install.assert_not_called()
        self.login()
        form["csrf"] = Form(self.request()[2]).inputs["csrf"]
        _, _, page = self.request(data={"action":"check_release", "csrf":form["csrf"]})
        self.assertIn('id="desktop-update"', page)
        status, headers, body = self.request(data=form, accept="application/x-ndjson")
        self.assertEqual(status, 200)
        self.assertIn("application/x-ndjson", headers["Content-Type"])
        events = [json.loads(line) for line in body.splitlines()]
        self.assertEqual([e["stage"] for e in events], ["prepare", "download", "verify", "install", "done"])
        self.assertEqual((events[1]["received"], events[1]["total"]), (10, 20))

    @unittest.skipUnless(os.environ.get("PLAYWRIGHT_MODULE"), "Navigateur de validation Playwright")
    def test_admin_gets_feedback_before_the_update_request_reaches_the_server(self):
        self.admin.updates = service = Mock()
        service.installed_update.return_value = None
        service.check.return_value = ("a" * 64, {"version": "2026Q4.1"})
        self.login()
        script = """
const assert = require('node:assert/strict');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE);
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM_EXECUTABLE});
  try {
    const context = await browser.newContext();
    const [name, value] = process.env.TEC_TEST_COOKIE.split('=');
    await context.addCookies([{url:process.env.TEC_TEST_ORIGIN, name, value}]);
    const page = await context.newPage();
    await page.goto(process.env.TEC_TEST_ORIGIN + '/admin/');
    for (const action of ['check_release', 'install_release']) {
      const form = page.locator('form').filter({has:page.locator('input[value="' + action + '"]')});
      const request = page.waitForRequest(req => req.method() === 'POST'
        && new URLSearchParams(req.postData()).get('action') === action);
      const feedback = await form.evaluate(el => {
        const button = el.querySelector('button');
        button.click();
        el.requestSubmit();
        const bar = document.querySelector('#update-progress progress');
        return {locked:button.disabled, waiting:bar.getBoundingClientRect().width > 0 && !bar.hasAttribute('value'),
          message:document.getElementById('update-status').textContent};
      });
      assert(feedback.locked && feedback.waiting);
      assert.match(feedback.message, action === 'check_release' ? /Recherche/ : /Préparation/);
      assert.equal(new URL((await request).url()).pathname, '/admin/');
      if (action === 'check_release') await page.locator('#desktop-update').waitFor();
    }
    await page.waitForURL('**/?versions=1&installed=1');
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
"""
        env = dict(os.environ, TEC_TEST_ORIGIN=self.origin, TEC_TEST_COOKIE=self.cookie)
        subprocess.run(["node", "-e", script], env=env, check=True, timeout=45)
        service.check.assert_called_once()
        service.install.assert_called_once()

    def test_insecure_network_and_untrusted_proxy(self):
        check = self.admin.request_origin
        self.assertIsNone(check("127.0.0.1", "192.168.1.7", None))
        self.assertIsNone(check("classe.example", "127.0.0.1", None))
        self.assertIsNone(check("127.0.0.1", "127.0.0.1", "https"))
        self.admin.origin = "https://classe.example"
        self.assertIsNone(check("classe.example", "127.0.0.1", "http"))
        self.assertIsNone(check("autre.example", "127.0.0.1", "https"))
        self.assertEqual(check("classe.example", "127.0.0.1", "https"), self.admin.origin)

    def test_failed_logins_are_limited_and_expired_sessions_cannot_change_password(self):
        self.login()
        form = self.password_form()
        token = self.cookie.split("=", 1)[1]
        self.admin.sessions[token] = (form["csrf"], 0)
        status, _, body = self.request(data=form)
        self.assertEqual(status, 403)
        self.assertNotIn(self.password, body)
        self.assertEqual((self.root / "index.html").read_text(encoding="utf-8"), "Accueil")
        for _ in range(5):
            self.assertEqual(self.request(data=dict(action="login", password="incorrect"))[0], 403)
        self.assertEqual(self.request(data=dict(action="login", username="admin", password=self.password))[0], 429)
        restarted = open_admin(self.root, "127.0.0.1")
        with self.assertRaises(AdminError) as blocked:
            restarted.login("admin", self.password)
        self.assertEqual(blocked.exception.status, 429)
        with patch("site_admin.time.time", return_value=time.time() + 61):
            self.assertTrue(restarted.login("admin", self.password))

    def test_eight_character_minimum_at_creation_and_rotation(self):
        initial = secrets.token_hex(4)
        private = self.root.parent / "eight"
        with patch.dict(os.environ, {"INFORMATICLI_ADMIN_DIR": str(private)}), patch("sys.stdin.isatty", return_value=True):
            with patch("getpass.getpass", return_value=initial[:-1]), self.assertRaises(ValueError):
                open_admin(self.root, "127.0.0.1")
            with patch("getpass.getpass", return_value=initial):
                created = open_admin(self.root, "127.0.0.1")
            self.assertTrue(created.login("admin", initial))
        self.login()
        form = self.password_form()
        self.assertEqual(self.request(data={**form, "new": initial[:-1], "confirmation": initial[:-1]})[0], 400)
        self.assertEqual(self.request(data={**form, "new": initial, "confirmation": initial})[0], 303)
        self.assertTrue(self.admin.login("admin", initial))

    @unittest.skipUnless(os.name == "posix", "Passerelle hébergée Unix")
    def test_hosted_requests_share_rotated_account_and_invalidate_old_cookie(self):
        origin = "https://classe.example"

        def hosted(data=None, cookie="", query=""):
            body = urlencode(data or {}).encode()
            env = dict(os.environ, INFORMATICLI_ADMIN_ORIGIN=origin, REQUEST_METHOD="POST" if data else "GET",
                       QUERY_STRING=query, HTTP_COOKIE=cookie, HTTP_ORIGIN=origin,
                       CONTENT_TYPE="application/x-www-form-urlencoded", CONTENT_LENGTH=str(len(body)))
            response = subprocess.run([sys.executable, str(ROOT / "admin/hosted.py")], input=body,
                                      capture_output=True, check=True, env=env).stdout.decode()
            headers, page = response.split("\r\n\r\n", 1)
            return dict(line.split(": ", 1) for line in headers.split("\r\n")), page

        login = dict(action="login", username="admin", password=self.password)
        headers, _ = hosted(login)
        cookie = headers["Set-Cookie"].split(";")[0]
        headers, page = hosted(cookie=cookie, query="account=password")
        new = secrets.token_urlsafe(24)
        form = dict(Form(page).inputs, current=self.password, new=new, confirmation=new)
        self.assertEqual(hosted(form, cookie)[0]["Status"], "303")
        self.assertIn("Connexion", hosted(cookie=cookie)[1])
        self.assertEqual(hosted(login)[0]["Status"], "403")
        self.assertEqual(hosted({**login, "password": new})[0]["Status"], "303")
