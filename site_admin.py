"""Administration optionnelle des sources publiques des ateliers."""

import getpass
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import stat
import sys
import tempfile
import threading
import time

import tec_release
from html import escape
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit


ROOT = Path(__file__).resolve().parent
LABS = ("html", "javascript", "markdown", "python", "sql", "dactylo")
PUBLIC_SOURCES = (
    "*.html", "labs/*.html", "assets/css/*.css", "assets/js/*.js",
    "assets/js/exercices/*.txt", "assets/aide/*.html", "assets/liens/*.html",
    "assets/index.html", "exam/*.html", "blockchain/index.html",
    "labs/python/*.py", "labs/python/*.js", "labs/python/*.json",
    *(f"labs/{lab}/index.html" for lab in LABS),
)
ADMIN_PATHS = {"/admin/", "/admin/index.html"}
COOKIE = "webeli_admin"
SESSION_TTL = 30 * 60
MAX_SOURCE = 1024 * 1024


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


def open_admin(root, host):
    base = Path.home() / ".config" / "informaticli"
    instance_id = hashlib.sha256(os.fsencode(root.resolve())).hexdigest()[:16]
    state = Path(os.environ.get("INFORMATICLI_ADMIN_DIR", base / "instances" / instance_id)).expanduser().resolve()
    if state.is_relative_to(root) or root.is_relative_to(state):
        raise ValueError("Choisissez un dossier administratif privé en dehors du site.")
    origin = os.environ.get("INFORMATICLI_ADMIN_ORIGIN", "").rstrip("/")
    if origin:
        parsed = urlsplit(origin)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path or parsed.query or parsed.fragment or host != "127.0.0.1"):
            raise ValueError("Le proxy nécessite une origine HTTPS et --host 127.0.0.1.")
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name == "posix" and state.stat().st_mode & 0o077:
        raise ValueError("Réservez le dossier administratif à son propriétaire (chmod 700).")
    account = state / "account.json"
    if not account.exists():
        if not sys.stdin.isatty():
            raise ValueError("Pour créer le compte admin, lancez une première fois --admin dans un terminal.")
        password = getpass.getpass("Choisissez un mot de passe pour admin (12 caractères minimum) : ")
        if len(password) < 12 or password != getpass.getpass("Confirmez le mot de passe : "):
            raise ValueError("Mot de passe trop court ou confirmation différente.")
        salt = secrets.token_bytes(16)
        record = {"salt": salt.hex(), "hash": password_hash(password, salt).hex()}
        with open(os.open(account, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as stream:
            json.dump(record, stream)
    record = json.loads(account.read_text(encoding="utf-8"))
    if (state / "installation-pending").exists():
        with tec_release.instance_lock(state):
            tec_release.recover(root, state)
    return SiteAdmin(root, state, bytes.fromhex(record["salt"]), bytes.fromhex(record["hash"]), origin)


class SiteAdmin:
    def __init__(self, root, state, salt, digest, origin=""):
        self.root, self.state = root, state
        self.salt, self.digest, self.origin = salt, digest, origin
        self.sessions = {}
        self.failures = []
        self.lock = threading.Lock()

    def request_origin(self, host, peer, forwarded_proto):
        if not ipaddress.ip_address(peer).is_loopback:
            return None
        if self.origin:
            if host == urlsplit(self.origin).netloc and forwarded_proto == "https":
                return self.origin
        elif host.split(":")[0] in {"localhost", "127.0.0.1"} and forwarded_proto is None:
            return "http://" + host
        return None

    def login(self, username, password):
        with self.lock:
            now = time.time()
            self.failures = [t for t in self.failures if t > now - 60]
            if len(self.failures) >= 5:
                raise AdminError(429, "Trop de tentatives. Réessayez dans une minute.")
            valid = hmac.compare_digest(password_hash(password, self.salt), self.digest)
            if not valid or username != "admin":
                self.failures.append(now)
                raise AdminError(403, "Identifiant ou mot de passe incorrect.")
            self.failures.clear()
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            token = secrets.token_urlsafe(32)
            self.sessions[token] = (secrets.token_urlsafe(32), now + SESSION_TTL)
            return token

    def session(self, token):
        with self.lock:
            csrf, expiry = self.sessions.get(token, (None, 0))
            if expiry <= time.time():
                self.sessions.pop(token, None)
                return None
            self.sessions[token] = (csrf, time.time() + SESSION_TTL)
            return csrf

    def sources(self):
        return sorted({
            path.relative_to(self.root).as_posix()
            for pattern in PUBLIC_SOURCES for path in self.root.glob(pattern)
            if path.is_file() and path.resolve() == path and not path.name.startswith(".")
        })

    def target(self, name):
        if name not in self.sources():
            raise AdminError(404, "Ce fichier ne fait pas partie des sources modifiables.")
        path = self.root / name
        if path.stat().st_size > MAX_SOURCE:
            raise AdminError(413, "Le fichier dépasse la limite de 1 Mio.")
        return path

    def backup(self, name):
        return self.state / "previous" / name

    def save(self, name, content, revision):
        with self.lock, tec_release.instance_lock(self.state):
            tec_release.recover(self.root, self.state)
            path = self.target(name)
            original = path.read_bytes()
            if hashlib.sha256(original).hexdigest() != revision:
                raise AdminError(409, "Ce fichier a changé depuis son ouverture. Copiez votre saisie avant de recharger la version actuelle.")
            normalized = content.replace("\r\n", "\n").replace("\r", "\n")
            if b"\r\n" in original and b"\n" not in original.replace(b"\r\n", b""):
                normalized = normalized.replace("\n", "\r\n")
            updated = normalized.encode("utf-8")
            if len(updated) > MAX_SOURCE or "\x00" in content:
                raise AdminError(400, "Le contenu doit être un texte UTF-8 de 1 Mio au maximum.")
            if original != updated:
                backup = self.backup(name)
                backup.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(backup, original, 0o600)
                atomic_write(path, updated, stat.S_IMODE(path.stat().st_mode))


def fields(raw):
    parsed = parse_qs(raw, keep_blank_values=True, max_num_fields=10, errors="strict")
    if any(len(values) != 1 for values in parsed.values()):
        raise ValueError("Paramètre répété")
    return {name: values[0] for name, values in parsed.items()}


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(value, quote=True)}">'


def login_panel():
    return '''<div class="admin-card"><h2>Connexion</h2><p>Connectez-vous pour modifier les fichiers du site et des ateliers.</p>
<form method="post" action="./"><input type="hidden" name="action" value="login">
<label for="username">Identifiant</label><input id="username" name="username" value="admin" autocomplete="username" required>
<label for="password">Mot de passe</label><input id="password" type="password" name="password" autocomplete="current-password" required>
<div class="actions"><button class="primary">Se connecter</button></div></form></div>'''


def editor_panel(admin, csrf, name, previous=False, draft=None, revision=None):
    path = admin.target(name)
    original = path.read_bytes()
    revision = revision if revision is not None else hashlib.sha256(original).hexdigest()
    backup = admin.backup(name)
    if previous and not backup.is_file():
        raise AdminError(404, "Aucune version précédente pour ce fichier.")
    content = draft if draft is not None else (backup.read_bytes() if previous else original).decode("utf-8")
    groups = {"Site et ressources": [], "Fichiers communs": [],
              **{label: [] for label in ("HTML / CSS", "JavaScript", "Markdown", "Python", "SQL", "Dactylo")},
              "Exercices de frappe": []}
    labels = dict(zip(LABS, ("HTML / CSS", "JavaScript", "Markdown", "Python", "SQL", "Dactylo")))
    for item in admin.sources():
        parts = Path(item).parts
        if item.startswith("assets/js/exercices/"):
            group = "Exercices de frappe"
        elif item.startswith("assets/js/"):
            prefix = Path(item).stem.split("-")[0].split("_")[0]
            group = labels.get(prefix, "Fichiers communs")
        elif len(parts) == 3 and parts[0] == "labs":
            group = labels[parts[1]]
        else:
            group = "Site et ressources"
        selected = " selected" if item == name else ""
        groups[group].append(f'<option{selected}>{escape(item)}</option>')
    choices = [f'<optgroup label="{label}">{"".join(options)}</optgroup>'
               for label, options in groups.items() if options]
    csrf_field = hidden("csrf", csrf)
    previous_link = ""
    if backup.is_file():
        url = "./?" + urlencode({"file": name, "previous": "1"})
        previous_link = f'<a href="{escape(url)}">Consulter la version précédente</a>'
    current_url = escape("./?" + urlencode({"file": name}))
    draft_flag = "true" if previous or draft is not None else "false"
    return f'''<div class="session-bar"><span>Compte <strong>admin</strong> · <a href="./?versions=1">Versions et mises à jour</a></span>
<form method="post" action="./">{csrf_field}{hidden("action", "logout")}<button>Se déconnecter</button></form></div>
<form method="get" action="./" class="file-picker"><div><label for="file">Fichier du site ou d’un atelier</label>
<select name="file" id="file">{"".join(choices)}</select></div><button>Ouvrir le fichier</button></form>
<form method="post" action="./" id="source-form">{csrf_field}{hidden("action", "save")}{hidden("file", name)}{hidden("revision", revision)}
<label for="source">Code de <code>{escape(name)}</code></label>
<textarea id="source" name="content" spellcheck="false" autocapitalize="off" data-draft="{draft_flag}">
{escape(content)}</textarea>
<div class="actions"><button class="primary">Enregistrer sur le site</button><a href="{current_url}">Recharger le fichier</a>
{previous_link}</div></form>'''


def versions_panel(admin, csrf, candidate=None):
    info = tec_release.installed(admin.root)
    current = escape(info["version"]) if info else "installation initiale"
    panel = f'''<p><a href="./">← Éditeur du site</a></p><section class="admin-card"><h2>Versions et mises à jour</h2>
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
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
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
        if self.headers.get("Transfer-Encoding") or not 0 < length <= 3 * MAX_SOURCE + 4096:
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
                if action == "save" and {"content", "file", "revision"} <= data.keys():
                    admin.save(data["file"], data["content"], data["revision"])
                    return self.admin_redirect("./?" + urlencode({"file": data["file"], "saved": "1"}))
                raise AdminError(400, "Commande inconnue.")
            if not csrf:
                return self.admin_page(200, login_panel())
            query = fields(urlsplit(self.path).query)
            if query.get("versions") == "1":
                message = "Version installée." if query.get("installed") == "1" else ""
                return self.admin_page(200, versions_panel(admin, csrf), message)
            previous = query.get("previous") == "1"
            message = "Version précédente. Enregistrez pour la restaurer." if previous else ""
            if query.get("saved") == "1":
                message = "Fichier enregistré sur le site."
            panel = editor_panel(admin, csrf, query.get("file", "index.html"), previous)
            return self.admin_page(200, panel, message)
        except tec_release.ReleaseError as exc:
            return self.admin_page(409, '<a href="./?versions=1">Retour aux versions</a>', str(exc), error=True)
        except (AdminError, OSError, ValueError, CookieError) as exc:
            status, message = 400, "Formulaire invalide."
            if isinstance(exc, AdminError):
                status, message = exc.status, str(exc)
            elif isinstance(exc, OSError):
                status, message = 500, "Impossible de lire ou d’enregistrer le fichier. Vérifiez les droits du serveur."
            panel = '<a href="./">Retour à l’administration</a>' if csrf else login_panel()
            if csrf and data.get("action") == "save" and status in (400, 409, 500) and {"file", "content", "revision"} <= data.keys():
                try:
                    panel = editor_panel(admin, csrf, data["file"], draft=data["content"], revision=data["revision"])
                except (AdminError, OSError, ValueError):
                    pass
            if not csrf and data.get("action") == "save" and isinstance(data.get("content"), str):
                panel += ('<label for="draft">Votre saisie à copier avant de vous reconnecter</label>'
                          f'<textarea readonly id="draft">\n{escape(data["content"])}</textarea>')
            return self.admin_page(status, panel, message, error=True)

    def do_POST(self):
        if self.is_admin_path():
            return self.serve_admin()
        return super().do_POST()
