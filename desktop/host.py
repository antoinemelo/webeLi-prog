"""Serve les ateliers à un navigateur local et synchronise le dossier de l’élève."""
from http.cookies import CookieError, SimpleCookie
from io import BytesIO
import json
from pathlib import Path
import secrets
import select
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit

import tec_release
from ServeurHTTP_Web import StaticHandler, create_server
from desktop import accounts
from desktop.documents import DesktopFiles
from site_admin import AdminError, MIN_PASSWORD_LENGTH, hidden
from desktop.workspace import MAX_BYTES, REFERENCES
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve


class Runtime:
    def __init__(self, local, bundle, workspace, policies, updates):
        self.temp = tempfile.TemporaryDirectory(dir=local)
        self.site = Path(self.temp.name)
        self.local, self.workspace, self.updates = local, workspace, updates
        self.manifest = tec_release.installed(bundle)
        self.available_version = None
        self.release_checked = threading.Event()
        for name in (*REFERENCES, "RELEASE.json"):
            target = self.site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bundle / name, target)
        workspace.restore_references(self.site)
        self.lock = threading.RLock()
        self.disk_lock = threading.Lock()
        self.last_error = ""
        self.values = dict(workspace.storage)
        self.revisions = {}
        self.seeds = {}
        self.reopen_key = secrets.token_urlsafe(32)
        self.files = DesktopFiles(local)
        self.editors = {}
        self.session_id = secrets.token_hex(16)
        self.setup_csrf = secrets.token_urlsafe(32)
        self.window_check = None
        self.pages = {}
        self.connections = set()
        self.close_grace = 12
        self.close_after = time.monotonic() + 180
        self.server = create_server(port=0, root=bundle, cache_seconds=0, handler=Handler)
        self.server.runtime = self
        self.port = self.server.server_port
        self.tokens = {host: secrets.token_urlsafe(32) for host in ("localhost", "127.0.0.1")}
        self.cookie = f"TECd_{self.port}"
        self.policies = policies
        self.writer = serve(self.receive_final_edits, "127.0.0.1", 0, max_size=MAX_BYTES,
                            origins=[f"http://{host}:{self.port}" for host in self.tokens], compression=None,
                            process_request=self.authorize_writer)
        self.writer_port = self.writer.socket.getsockname()[1]
        self.writer_thread = threading.Thread(target=self.writer.serve_forever, daemon=True)
        self.writer_thread.start()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        if updates:
            threading.Thread(target=self.check_startup_release, daemon=True).start()
        else:
            self.release_checked.set()

    def check_startup_release(self):
        try:
            _, candidate = self.updates.check()
            if tec_release.version_key(candidate["version"]) > tec_release.version_key(self.manifest["version"]):
                self.available_version = candidate["version"]
        except (tec_release.ReleaseError, ValueError, TypeError, KeyError, OSError):
            pass  # The workshops open normally during an offline evaluation.
        finally:
            self.release_checked.set()

    def check_stage(self, stage):
        if self.window_check:
            tec_release.write(self.window_check.with_suffix(".etape"), stage.encode(), 0o600)

    def authorize_writer(self, connection, request):
        host = request.headers.get("Host", "").partition(":")[0]
        if (request.path != "/travaux" or host not in self.tokens
                or request.headers.get("Host") != f"{host}:{self.writer_port}"
                or request.headers.get("Origin") != f"http://{host}:{self.port}"
                or not self.has_session(request.headers.get("Cookie", ""), host)):
            return connection.respond(403, "Session inconnue.")

    def has_session(self, cookie, host):
        try:
            jar = SimpleCookie()
            jar.load(cookie)
            entry = jar.get(self.cookie)
            return entry and secrets.compare_digest(entry.value.encode(), self.tokens[host].encode())
        except (CookieError, ValueError):
            return False

    def receive_final_edits(self, connection):
        with self.lock:
            self.connections.add(connection)
        try:
            for message in connection:
                if connection.request.headers["Origin"] != f"http://127.0.0.1:{self.port}":
                    connection.close(1008)
                    return
                data = json.loads(message)
                if isinstance(data, list) and data in (["editor", "python"], ["editor", "home"]):
                    with self.lock:
                        self.editors[connection] = data[1]
                else:
                    self.sync(data)
        except ConnectionClosed:
            pass
        except (ValueError, OSError):
            connection.close(1011, "Enregistrement impossible")
        finally:
            with self.lock:
                self.connections.discard(connection)
                self.editors.pop(connection, None)
                self.close_after = time.monotonic() + self.close_grace

    def set_policy_folder(self, directory):
        path = accounts.account_path(directory)
        state = self.local / "admin" / path.stem
        admin = None
        if path.is_file():
            state.mkdir(mode=0o700, parents=True, exist_ok=True)
            admin = accounts.DesktopAdmin(self.site, state, path)
            admin.updates = self.updates
        self.server.site_admin = admin
        self.policies = directory

    def open_python(self, path, reuse=True):
        key = self.files.python_document(path)
        if reuse:
            with self.lock:
                editors = sorted(reversed(self.editors), key=lambda c: self.editors[c] != "python")
            for editor in editors:
                try:
                    editor.send(json.dumps({"openPython": key}))
                    return None
                except ConnectionClosed:
                    continue
        return self.invitation(document=key)

    def invitation(self, admin=False, document=None):
        host = "localhost" if admin else "127.0.0.1"
        with self.lock:
            now = time.monotonic()
            self.close_after = max(self.close_after, now + 30)
            self.seeds = {k: v for k, v in self.seeds.items() if v[1] > now}
            seed = secrets.token_urlsafe(32)
            target = "/admin/" if admin else "/?ouvrir"
            if document:
                target = "/labs/python/?ouvrir&document=" + document
            self.seeds[seed] = (host, now + 180, target)
        return f"http://{host}:{self.port}/_tecd/open/{seed}"

    def presence(self, page, opened):
        if len(page) != 32 or any(c not in "0123456789abcdef" for c in page):
            raise ValueError("Page inconnue.")
        with self.lock:
            now = time.monotonic()
            if opened:
                self.pages[page] = now
            else:
                self.pages.pop(page, None)
            self.close_after = now + self.close_grace

    def native_windows_closed(self):
        # Cocoa has already closed the last native window. Allow final writes to
        # drain, keeping the session alive for any other connected editors.
        with self.lock:
            self.close_grace = 2
            if not self.seeds:
                self.close_after = time.monotonic() + self.close_grace

    def finished(self):
        if self.updates and self.updates.installing.locked():
            return False
        with self.lock:
            now = time.monotonic()
            return not self.connections and now > self.close_after and all(now - active > 180 for active in self.pages.values())

    def redeem(self, host, seed):
        with self.lock:
            grant = self.seeds.pop(seed, None)
            return grant[2] if grant and grant[0] == host and grant[1] > time.monotonic() else None

    def sync(self, updates):
        if not isinstance(updates, dict):
            raise ValueError("Enregistrement invalide.")
        with self.lock:
            for key, entry in updates.items():
                if (not isinstance(entry, list) or len(entry) != 2 or not isinstance(entry[0], int)
                        or not (entry[1] is None or isinstance(entry[1], str))):
                    raise ValueError("Valeur de stockage invalide.")
            for key, (revision, value) in updates.items():
                if revision > self.revisions.get(key, -1):
                    self.revisions[key] = revision
                    if value is None:
                        self.values.pop(key, None)
                    else:
                        self.values[key] = value
        self.persist()

    def persist(self):
        # Request threads never hold the in-memory lock during USB/network I/O.
        with self.disk_lock:
            with self.lock:
                values = self.values.copy()
            try:
                self.workspace.save(values, self.site, self.manifest)
                self.last_error = ""
            except (ValueError, OSError) as exc:
                self.last_error = str(exc)
                raise

    def close(self):
        self.files.closing.set()
        self.writer.shutdown()
        self.writer_thread.join()
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()
        try:
            self.persist()
        finally:
            self.workspace.lock.close()
            self.temp.cleanup()


class Handler(StaticHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def parse_request(self):
        if not super().parse_request():
            return False
        self.rt = self.server.runtime
        self.host = self.headers.get("Host", "").partition(":")[0]
        if self.host not in self.rt.tokens or self.headers["Host"] != f"{self.host}:{self.rt.port}":
            self.send_error(403)
            return False
        self.route = urlsplit(self.path).path
        if self.command == "POST" and self.route in {"/_tecd/reopen", "/_tecd/version"} and self.host == "127.0.0.1":
            if secrets.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + self.rt.reopen_key).encode()):
                return True
            self.send_error(403)
            return False
        if self.command == "GET" and self.route.startswith("/_tecd/open/"):
            return True
        if not self.rt.has_session(self.headers.get("Cookie", ""), self.host):
            self.send_error(403)
            return False
        return True

    def reply(self, data, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def redirect(self, url, cookie=None):
        self.send_response(303)
        self.send_header("Location", url)
        self.send_header("Content-Length", "0")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()

    def send_header(self, keyword, value):
        if keyword == "Content-Security-Policy" and self.host == "localhost":
            value = value.replace("connect-src 'self';", f"connect-src 'self' ws://localhost:{self.rt.writer_port};")
        super().send_header(keyword, value)

    def runtime_scripts(self, restore=False, files=False):
        resource = "/_tecd/runtime.js?ouvrir" if restore else "/_tecd/runtime.js"
        scripts = f'<script src="{resource}"></script>'
        if files:
            scripts += '<script src="/_tecd/documents.js"></script>'
        if self.rt.window_check:
            query = "?documents" if self.rt.window_check.name == "documents.json" else ""
            scripts += f'<script defer src="/_tecd/check.js{query}"></script>'
        return scripts

    def admin_template(self):
        return super().admin_template().replace("TECw", "TECd").replace("<head>", "<head>" + self.runtime_scripts(), 1)

    def translate_path(self, path):
        candidate = Path(super().translate_path(path))
        name = candidate.relative_to(self.directory).as_posix()
        if self.host == "localhost" and (not name.startswith("assets/") or candidate.suffix.lower() in {".html", ".htm"}):
            raise PermissionError
        if name in REFERENCES:
            return str(self.rt.site / name)
        if name != "RELEASE.json" and name not in self.rt.manifest["files"]:
            raise PermissionError
        return str(candidate)

    def send_head(self):
        path = self.route + "index.html" if self.route.endswith("/") else self.route
        if path.endswith(".html") or Path(path).name in {"dico.js", "tec-logo.svg", "manifest.json"}:
            try:
                filename = Path(self.translate_path(path))
                raw = filename.read_bytes().replace(b"TECw", b"TECd")
                if path.endswith(".html") and self.host == "127.0.0.1":
                    restore = path in {"/index.html", "/labs/python/index.html"} and "ouvrir" in urlsplit(self.path).query.split("&")
                    editor = path in {f"/labs/{lab}/index.html" for lab in ("dactylo", "html", "javascript", "markdown", "python", "sql")}
                    raw = raw.replace(b"<head>", b"<head>" + self.runtime_scripts(restore, editor).encode(), 1)
                self.send_response(200)
                self.send_header("Content-Type", self.guess_type(str(filename)))
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                return BytesIO(raw)
            except (OSError, ValueError):
                self.send_error(404)
                return None
        return super().send_head()

    def do_GET(self):
        if self.rt.window_check and self.route in {"/", "/admin/", "/labs/dactylo/", "/labs/sql/"}:
            self.rt.check_stage("Affichage de " + self.route)
        if self.route.startswith("/_tecd/open/"):
            target = self.rt.redeem(self.host, self.route.rsplit("/",1)[-1])
            if not target:
                return self.send_error(403)
            cookie = f"{self.rt.cookie}={self.rt.tokens[self.host]}; Path=/; HttpOnly; SameSite=Lax"
            return self.redirect(target, cookie)
        if self.route == "/_tecd/check.js" and self.rt.window_check:
            return self.reply(Path(__file__).with_name("window-check.js").read_bytes(), "text/javascript; charset=utf-8")
        if self.route == "/_tecd/runtime.js":
            script = Path(__file__).with_name("browser.js").read_bytes()
            if self.host == "127.0.0.1" and urlsplit(self.path).query == "ouvrir":
                with self.rt.lock:
                    initial = [self.rt.session_id, list(self.rt.values.items())]
                script = b"globalThis.tecInitialStorage=" + json.dumps(initial, separators=(",", ":")).encode() + b";\n" + script
            return self.reply(script.replace(b"__WRITER_PORT__", str(self.rt.writer_port).encode()), "text/javascript; charset=utf-8")
        if self.host == "127.0.0.1":
            if self.route == "/_tecd/update-status":
                self.rt.release_checked.wait(32)
                return self.admin_json({"version": self.rt.available_version})
            if self.route == "/_tecd/documents.js":
                return self.reply(Path(__file__).with_name("documents.js").read_bytes(), "text/javascript; charset=utf-8")
            if self.is_admin_path():
                mode = self.headers.get("Sec-Fetch-Mode")
                if mode != "navigate" and (mode is not None or "text/html" not in self.headers.get("Accept", "")):
                    return self.send_error(403)
                return self.redirect(self.rt.invitation(admin=True))
            if self.route == "/tec-workspace-worker.js":
                return self.reply(Path(__file__).with_name("worker.js").read_bytes(), "text/javascript; charset=utf-8")
            if self.route == "/_tecd/state":
                with self.rt.lock:
                    raw = json.dumps(self.rt.values).encode()
                self.send_response(200)
                self.send_header("X-TEC-Session", self.rt.session_id)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
        elif self.is_admin_path() and self.server.site_admin is None:
            try:
                with self.rt.lock:
                    if self.server.site_admin is None:
                        self.rt.set_policy_folder(self.rt.policies)
            except (OSError, KeyError, ValueError):
                return self.admin_page(503, '<a href="../">Retour aux ateliers</a>',
                                       "Le compte Admin du poste est inaccessible.", error=True)
            if self.server.site_admin is None:
                return self.activation_form()
        elif self.host == "localhost" and not self.is_admin_path() and not self.route.startswith(("/assets/", "/admin/")):
            return self.redirect(self.rt.invitation())
        return super().do_GET()

    def activation_form(self, message="", status=200):
        panel = f"""<section class="admin-card"><h2>Activer le compte Admin</h2>
<form method="post" action="./">{hidden("action", "activate")}{hidden("csrf", self.rt.setup_csrf)}
<label for="password">Choisissez un mot de passe (au moins {MIN_PASSWORD_LENGTH} caractères)</label>
<input id="password" name="password" type="password" minlength="{MIN_PASSWORD_LENGTH}" autocomplete="new-password" required>
<label for="confirmation">Confirmez le mot de passe</label>
<input id="confirmation" name="confirmation" type="password" autocomplete="new-password" required>
<div class="actions"><button class="primary">Activer et se connecter</button></div></form></section>"""
        return self.admin_page(status, panel, message, error=bool(message))

    def activate(self):
        try:
            form = self.admin_form(False)
            if form.get("action") != "activate" or not secrets.compare_digest(
                    form.get("csrf", "").encode(), self.rt.setup_csrf.encode()):
                raise AdminError(403, "Rouvrez le cadenas pour activer le compte.")
            password = form.get("password", "")
            if password != form.get("confirmation"):
                raise ValueError("Les deux mots de passe diffèrent.")
            with self.rt.lock:
                self.rt.policies.mkdir(mode=0o700, parents=True, exist_ok=True)
                accounts.create_account(accounts.account_path(self.rt.policies), password)
                self.rt.set_policy_folder(self.rt.policies)
                token = self.server.site_admin.login("admin", password)
            return self.admin_redirect("./", token)
        except FileExistsError:
            self.rt.set_policy_folder(self.rt.policies)
            return self.admin_redirect("./")
        except AdminError as exc:
            return self.activation_form(str(exc), exc.status)
        except ValueError as exc:
            return self.activation_form(str(exc), 400)
        except OSError:
            return self.activation_form("Ce compte est géré par le responsable du poste.", 403)

    def admin_json(self, value):
        if isinstance(value, dict) and value.get("published"):
            self.rt.persist()
        return super().admin_json(value)

    def do_POST(self):
        if self.route == "/_tecd/version" and self.host == "127.0.0.1":
            return self.reply(json.dumps({"version": self.rt.manifest["version"]}).encode(), "application/json")
        if self.route == "/_tecd/reopen" and self.host == "127.0.0.1":
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 <= size <= 65536:
                    return self.send_error(400)
                invitation = self.rt.open_python(json.loads(self.rfile.read(size))["file"]) if size else self.rt.invitation()
                result = {"seed": invitation.rsplit("/", 1)[1]} if invitation else {"handled": True}
            except (KeyError, OSError, ValueError, TypeError) as exc:
                return self.reply(json.dumps({"error": str(exc)}).encode(), "application/json", 400)
            return self.reply(json.dumps(result).encode(), "application/json")
        if self.headers.get("Origin") != "http://" + self.headers["Host"]:
            return self.send_error(403)
        if self.host == "127.0.0.1" and self.route.startswith("/_tecd/files/"):
            return self.document_request()
        if self.route == "/_tecd/check" and self.rt.window_check:
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 < size <= 2048:
                return self.send_error(400)
            tec_release.write(self.rt.window_check, self.rfile.read(size), 0o600)
            return self.reply(b"{}", "application/json")
        if self.route.startswith("/_tecd/page/"):
            resource = self.route.removeprefix("/_tecd/page/").split("/")
            if len(resource) != 2 or resource[1] not in {"open", "close"}:
                return self.send_error(400)
            try:
                self.rt.presence(resource[0], resource[1] == "open")
            except ValueError:
                return self.send_error(400)
            return self.reply(b"{}", "application/json")
        if self.host == "localhost":
            if self.is_admin_path() and self.server.site_admin is None:
                return self.activate()
            if not self.is_admin_path():
                return self.send_error(403)
            return super().do_POST()
        if self.route == "/_tecd/sync":
            try:
                size = int(self.headers.get("Content-Length", "-1"))
                if not 0 <= size <= MAX_BYTES:
                    return self.send_error(413)
                self.rt.sync(json.loads(self.rfile.read(size)))
                return self.reply(b"{}", "application/json")
            except (OSError, ValueError) as exc:
                return self.reply(json.dumps({"error":str(exc)}).encode(), "application/json", 409)
        if self.is_admin_path():
            return self.send_error(403)
        return super().do_POST()

    def document_request(self):
        files = self.rt.files
        action, _, key = self.route.removeprefix("/_tecd/files/").partition("/")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 <= size <= (MAX_BYTES if action in {"write", "download"} else 16384):
                return self.send_error(413)
            if action == "pick" and not key:
                result = files.pick(json.loads(self.rfile.read(size)), self.file_request_closed)
            elif action == "download" and not key:
                content = self.rfile.read(size)
                if len(content) != size:
                    raise ValueError("Le transfert du fichier est incomplet.")
                result = files.download(unquote(self.headers.get("X-TEC-Filename", ""), errors="strict"),
                                        content, self.file_request_closed)
            elif action == "info":
                result = dict(files.describe(key), lastModified=files.paths[key].stat().st_mtime_ns // 1_000_000)
            elif action == "read":
                content, revision, modified = files.read(key)
                self.send_response(200)
                self.send_header("Content-Type", self.guess_type(str(files.paths[key])))
                self.send_header("X-TEC-Revision", revision)
                self.send_header("X-TEC-Modified", str(modified))
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
                self.wfile.write(content)
                return
            elif action == "write":
                result = {"revision": files.write(key, self.rfile.read(size), self.headers.get("If-Match")),
                          "modified": files.paths[key].stat().st_mtime_ns // 1_000_000}
            else:
                return self.send_error(404)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            return self.reply(json.dumps({"error": str(exc)}).encode(), "application/json", 409)
        return self.reply(json.dumps(result).encode(), "application/json")

    def file_request_closed(self):
        # While the native panel is open, closing the editor aborts its fetch.
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and not self.connection.recv(1, socket.MSG_PEEK)
        except (OSError, ValueError):
            return True
