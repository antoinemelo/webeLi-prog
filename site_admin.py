"""Administration des versions et du compte de cette instance."""

import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import sqlite3
import sys
import tempfile
import threading
import time

import tec_release
from html import escape
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parent
ADMIN_PATHS = {"/admin/", "/admin/index.html"}
COOKIE = "webeli_admin"
SESSION_TTL = 30 * 60
MIN_PASSWORD_LENGTH = 8
LOGIN_WINDOW = 60
MAX_LOGIN_FAILURES = 5
MAX_FORM_BYTES = 3 * 1024 * 1024 + 4096


class AdminError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1,
                          maxmem=64 * 1024**2, dklen=32)


def atomic_write(path, content, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as output:
        tmp = Path(output.name)
        try:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
            output.close()
            tmp.chmod(mode)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def admin_state(root):
    base = Path.home() / ".config" / "informaticli"
    instance_id = hashlib.sha256(os.fsencode(root.resolve())).hexdigest()[:16]
    state = Path(os.environ.get("INFORMATICLI_ADMIN_DIR", base / "instances" / instance_id)).expanduser().resolve()
    if state.is_relative_to(root) or root.is_relative_to(state):
        raise ValueError("Choisissez un dossier administratif privé en dehors du site.")
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix" and state.stat().st_mode & 0o077:
        raise ValueError("Réservez le dossier administratif à son propriétaire (chmod 700).")
    return state


def open_admin(root, host):
    state = admin_state(root)
    origin = os.environ.get("INFORMATICLI_ADMIN_ORIGIN", "").rstrip("/")
    if origin:
        parsed = urlsplit(origin)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path or parsed.query or parsed.fragment or host != "127.0.0.1"):
            raise ValueError("Le proxy nécessite une origine HTTPS et --host 127.0.0.1.")
    account = state / "account.json"
    if not account.exists():
        if not sys.stdin.isatty():
            raise ValueError("Pour créer le compte admin, lancez une première fois --admin dans un terminal.")
        password = getpass.getpass(f"Choisissez un mot de passe pour admin ({MIN_PASSWORD_LENGTH} caractères minimum) : ")
        if len(password) < MIN_PASSWORD_LENGTH or password != getpass.getpass("Confirmez le mot de passe : "):
            raise ValueError("Mot de passe trop court ou confirmation différente.")
        salt = secrets.token_bytes(16)
        record = {"salt": salt.hex(), "hash": password_hash(password, salt).hex()}
        with open(os.open(account, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as stream:
            json.dump(record, stream)
    if (state / "installation-pending").exists():
        with tec_release.instance_lock(state):
            tec_release.recover(root, state)
    return SiteAdmin(root, state, origin)


class SiteAdmin:
    def __init__(self, root, state, origin=""):
        self.root, self.state = root, state
        self.origin = origin
        self.digest = None
        self.sessions = {}
        self.lock = threading.RLock()
        self.refresh_account()

    def refresh_account(self):
        record = json.loads((self.state / "account.json").read_bytes())
        digest = bytes.fromhex(record["hash"])
        if digest != self.digest:
            self.salt, self.digest = bytes.fromhex(record["salt"]), digest
            self.sessions.clear()

    def request_origin(self, host, peer, forwarded_proto):
        if not ipaddress.ip_address(peer).is_loopback:
            return None
        if self.origin:
            if host == urlsplit(self.origin).netloc and forwarded_proto == "https":
                return self.origin
        elif host.split(":")[0] in {"localhost", "127.0.0.1"} and forwarded_proto is None:
            return "http://" + host
        return None

    def verify_password(self, password, username="admin"):
        # Share the attempt budget across processes, restarts and client addresses.
        db = sqlite3.connect(self.state / "login-limits.sqlite", timeout=3)
        try:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS failures (attempt REAL NOT NULL)")
            now = time.time()
            count, last = db.execute("SELECT COUNT(*), MAX(attempt) FROM failures").fetchone()
            if count >= MAX_LOGIN_FAILURES and last + LOGIN_WINDOW > now:
                raise AdminError(429, "Trop de tentatives. Réessayez dans une minute.")
            db.execute("DELETE FROM failures WHERE attempt <= ?", (now - LOGIN_WINDOW,))
            valid = hmac.compare_digest(password_hash(password, self.salt), self.digest) and len(password) >= MIN_PASSWORD_LENGTH
            if valid and username == "admin":
                db.execute("DELETE FROM failures")
            else:
                db.execute("INSERT INTO failures VALUES (?)", (now,))
            db.commit()
        except sqlite3.Error as exc:
            raise AdminError(503, "Connexion momentanément indisponible.") from exc
        finally:
            db.close()
        if not valid or username != "admin":
            raise AdminError(403, "Identifiant ou mot de passe incorrect.")

    def login(self, username, password):
        with self.lock:
            self.refresh_account()
            self.verify_password(password, username)
            now = time.time()
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            token = secrets.token_urlsafe(32)
            self.sessions[token] = (secrets.token_urlsafe(32), now + SESSION_TTL)
            return token

    def session(self, token):
        with self.lock:
            self.refresh_account()
            csrf, expiry = self.sessions.get(token, (None, 0))
            if expiry <= time.time():
                self.sessions.pop(token, None)
                return None
            self.sessions[token] = (csrf, time.time() + SESSION_TTL)
            return csrf

    def change_password(self, token, current, new, confirmation):
        with self.lock, tec_release.instance_lock(self.state):
            if not self.session(token):
                raise AdminError(403, "Session expirée. Reconnectez-vous.")
            self.verify_password(current)
            if len(new) < MIN_PASSWORD_LENGTH:
                raise AdminError(400, f"Utilisez au moins {MIN_PASSWORD_LENGTH} caractères pour le nouveau mot de passe.")
            if new != confirmation:
                raise AdminError(400, "La confirmation diffère du nouveau mot de passe.")
            if new == current:
                raise AdminError(400, "Choisissez un mot de passe différent du mot de passe actuel.")
            salt = secrets.token_bytes(16)
            digest = password_hash(new, salt)
            record = {"salt": salt.hex(), "hash": digest.hex()}
            atomic_write(self.state / "account.json", json.dumps(record).encode(), 0o600)
            self.salt, self.digest = salt, digest
            self.sessions.clear()


def fields(raw):
    parsed = parse_qs(raw, keep_blank_values=True, max_num_fields=10, errors="strict")
    if any(len(values) != 1 for values in parsed.values()):
        raise ValueError("Paramètre répété")
    return {name: values[0] for name, values in parsed.items()}


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(value, quote=True)}">'


def login_panel():
    return f'''<div class="admin-card"><h2>Connexion</h2><p>Connectez-vous pour gérer les mises à jour de cette instance.</p>
<form method="post" action="./"><input type="hidden" name="action" value="login">
<label for="username">Identifiant</label><input id="username" name="username" value="admin" autocomplete="username" required>
<label for="password">Mot de passe</label><input id="password" type="password" name="password" autocomplete="current-password" minlength="{MIN_PASSWORD_LENGTH}" required>
<div class="actions"><button class="primary">Se connecter</button></div></form></div>'''


def account_bar(csrf, link):
    return f'''<div class="session-bar"><span>Compte <strong>admin</strong> · {link}</span>
<form method="post" action="./">{hidden("csrf", csrf)}{hidden("action", "logout")}<button>Se déconnecter</button></form></div>'''


def password_panel(csrf):
    bar = account_bar(csrf, '<a href="./">Versions et mises à jour</a>')
    return bar + f'''<section class="admin-card"><h2>Modifier mon mot de passe</h2>
<form method="post" action="./">{hidden("csrf", csrf)}{hidden("action", "change_password")}
<input type="hidden" name="username" value="admin" autocomplete="username">
<label for="current">Mot de passe actuel</label><input type="password" id="current" name="current" autocomplete="current-password" required>
<label for="new">Nouveau mot de passe ({MIN_PASSWORD_LENGTH} caractères minimum)</label><input type="password" id="new" name="new" autocomplete="new-password" minlength="{MIN_PASSWORD_LENGTH}" required>
<label for="confirmation">Confirmer le nouveau mot de passe</label><input type="password" id="confirmation" name="confirmation" autocomplete="new-password" minlength="{MIN_PASSWORD_LENGTH}" required>
<p>Après l’enregistrement, reconnectez-vous avec votre nouveau mot de passe sur chaque appareil.</p>
<div class="actions"><button class="primary">Enregistrer le mot de passe</button></div></form></section>'''


def versions_panel(admin, csrf, candidate=None):
    info = tec_release.installed(admin.root)
    current = escape(info["version"]) if info else "installation initiale"
    bar = account_bar(csrf, '<a href="./?account=password">Modifier mon mot de passe</a>')
    panel = bar + f'''<section class="admin-card"><h2>Versions et mises à jour</h2>
<p>Version installée : <strong>{current}</strong></p>
<form action="./" method="post">{hidden("csrf", csrf)}{hidden("action", "check_release")}
<button>Vérifier sur GitHub</button></form>'''
    if candidate:
        commit, release = candidate
        version = escape(release["version"])
        if info == release:
            panel += "<p>Cette instance est à jour.</p>"
        elif info and tec_release.version_key(release["version"]) <= tec_release.version_key(info["version"]):
            panel += "<p>GitHub ne propose aucune version plus récente.</p>"
        else:
            panel += f'''<p>Version disponible : <strong>{version}</strong> · <code>{commit[:12]}</code></p>
<form action="./" method="post">{hidden("action", "install_release")}{hidden("csrf", csrf)}{hidden("commit", commit)}
<button class="primary">Installer la version {version}</button></form>'''
    return panel + "</section>"


class AdminHandler:
    """Routes d'administration partagées par les deux lanceurs Python."""

    def is_admin_path(self):
        return urlsplit(self.path).path in ADMIN_PATHS

    def admin_page(self, status, panel, message="", *, error=False):
        template = (ROOT / "admin/index.html").read_text(encoding="utf-8")
        before, _, rest = template.partition("<!-- admin-panel -->")
        _, _, after = rest.partition("<!-- /admin-panel -->")
        notice = ""
        if message:
            css = "notice error" if error else "notice"
            notice = f'<p class="{css}" role="status">{escape(message)}</p>'
        body = (before + notice + panel + after).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def admin_redirect(self, destination, cookie=None):
        self.send_response(303)
        self.send_header("Location", destination)
        self.send_header("Content-Length", "0")
        if cookie is not None:
            value = f"{COOKIE}={cookie}; HttpOnly; SameSite=Strict"
            if not cookie:
                value += "; Max-Age=0"
            if self.server.site_admin.origin:
                value += "; Secure"
            self.send_header("Set-Cookie", value)
        self.end_headers()

    def admin_form(self):
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            raise AdminError(415, "Format de formulaire inconnu.")
        length = int(self.headers.get("Content-Length", "0"))
        if self.headers.get("Transfer-Encoding") or not 0 < length <= MAX_FORM_BYTES:
            raise AdminError(413, "Taille du formulaire invalide.")
        self.connection.settimeout(20)
        return fields(self.rfile.read(length).decode("utf-8"))

    def serve_admin(self):
        admin = getattr(self.server, "site_admin", None)
        if admin is None:
            if self.command == "GET":
                return super().do_GET()
            return self.admin_page(403, "", "L’administration est désactivée.", error=True)
        origin = admin.request_origin(self.headers.get("Host", ""), self.client_address[0],
                                      self.headers.get("X-Forwarded-Proto"))
        if not origin:
            return self.admin_page(403, '<a href="../">Retour aux ateliers</a>',
                                   "Ouvrez l’administration sur le serveur local ou à son adresse HTTPS configurée.")
        data = {}
        csrf = None
        try:
            jar = SimpleCookie()
            jar.load(self.headers.get("Cookie", ""))
            token = jar[COOKIE].value if COOKIE in jar else ""
            csrf = admin.session(token)
            if self.command == "POST":
                if self.headers.get("Origin") != origin:
                    raise AdminError(403, "Origine du formulaire refusée.")
                data = self.admin_form()
                action = data.get("action")
                if action == "login":
                    cookie = admin.login(data.get("username", ""), data.get("password", ""))
                    return self.admin_redirect("./", cookie)
                if not csrf or not hmac.compare_digest(csrf.encode(), data.get("csrf", "").encode()):
                    raise AdminError(403, "Session expirée ou formulaire invalide. Reconnectez-vous.")
                if action == "check_release":
                    return self.admin_page(200, versions_panel(admin, csrf, tec_release.latest()))
                if action == "install_release":
                    with admin.lock:
                        if not admin.session(token):
                            raise AdminError(403, "Session expirée. Reconnectez-vous.")
                        restart = tec_release.apply_latest(admin.root, admin.state, data.get("commit", ""))
                    self.admin_redirect("./?versions=1&installed=1")
                    if restart and getattr(self.server, "can_restart", False):
                        self.server.restart_requested = True
                        threading.Thread(target=self.server.shutdown, daemon=True).start()
                    return
                if action == "logout":
                    with admin.lock:
                        admin.sessions.pop(token, None)
                    return self.admin_redirect("./", "")
                if action == "change_password":
                    admin.change_password(token, data.get("current", ""), data.get("new", ""), data.get("confirmation", ""))
                    return self.admin_redirect("./?password=changed", "")
                raise AdminError(400, "Commande inconnue.")
            query = fields(urlsplit(self.path).query)
            if not csrf:
                message = "Mot de passe modifié. Reconnectez-vous." if query.get("password") == "changed" else ""
                return self.admin_page(200, login_panel(), message)
            if query.get("account") == "password":
                return self.admin_page(200, password_panel(csrf))
            message = "Version installée." if query.get("installed") == "1" else ""
            return self.admin_page(200, versions_panel(admin, csrf), message)
        except tec_release.ReleaseError as exc:
            return self.admin_page(409, '<a href="./?versions=1">Retour aux versions</a>', str(exc), error=True)
        except (AdminError, OSError, ValueError, CookieError) as exc:
            status, message = 400, "Formulaire invalide."
            if isinstance(exc, AdminError):
                status, message = exc.status, str(exc)
            elif isinstance(exc, OSError):
                status, message = 500, "Impossible d’accéder aux données de cette instance. Vérifiez les droits du serveur."
            panel = '<a href="./">Retour à l’administration</a>' if csrf else login_panel()
            if csrf and data.get("action") == "change_password":
                panel = password_panel(csrf)
            return self.admin_page(status, panel, message, error=True)

    def do_POST(self):
        if self.is_admin_path():
            return self.serve_admin()
        return super().do_POST()
