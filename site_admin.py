"""Administration des versions et du compte de cette instance."""

import contextlib
import re
import shutil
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
MAX_FORM_BYTES = 6 * 1024 * 1024 + 4096


class AdminError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def password_hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1,
                          maxmem=64 * 1024**2, dklen=32)


atomic_write = tec_release.write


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


GLOSSARY = "assets/aide/aide.db"
GLOSSARY_TABLES = {
    "LANGUES": ("id", "code", "nom"),
    "THEMES": ("id", "nom"),
    "CHAPITRES": ("id", "id_theme", "id_langue", "rang", "titre"),
    "SOUS_CHAPITRES": ("id", "id_chapitre", "rang", "titre"),
    "TERMES": ("id", "id_chapitre", "id_souschapitre", "rang", "terme", "explication", "exemple"),
}


def glossary_read(path):
    with contextlib.closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {name: [dict(row) for row in db.execute(f'SELECT {",".join(cols)} FROM {name} ORDER BY id')]
                  for name, cols in GLOSSARY_TABLES.items()}
        return {"version": db.execute("PRAGMA user_version").fetchone()[0], "tables": tables}


def glossary_check(tables):
    if not isinstance(tables, dict) or tables.keys() != GLOSSARY_TABLES.keys():
        raise ValueError("Structure de lexique inconnue.")
    for name, cols in GLOSSARY_TABLES.items():
        rows = tables[name]
        if not isinstance(rows, list) or len(rows) > 25000:
            raise ValueError("Taille du lexique invalide.")
        ids = set()
        for row in rows:
            if not isinstance(row, dict) or row.keys() != set(cols):
                raise ValueError("Champs du lexique invalides.")
            for col, value in row.items():
                if value is None and col in ("id_chapitre", "id_souschapitre", "rang", "exemple"):
                    continue
                if col == "rang" or col == "id" or col.startswith("id_"):
                    if type(value) is not int or not (0 if col == "rang" else 1) <= value <= 2147483647:
                        raise ValueError("Identifiant ou rang invalide.")
                elif (not isinstance(value, str) or len(value) > 32000
                      or (col in {"nom", "code", "titre", "terme"} and not value.strip())):
                    raise ValueError("Texte de lexique invalide.")
            if row["id"] in ids:
                raise ValueError("Identifiant dupliqué.")
            ids.add(row["id"])
    parents = {row["id"]: row["id_chapitre"] for row in tables["SOUS_CHAPITRES"]}
    for row in tables["TERMES"]:
        chapter, sub = row["id_chapitre"], row["id_souschapitre"]
        if sub is not None and chapter is not None and parents.get(sub) != chapter:
            raise ValueError("Le sous-chapitre appartient à un autre chapitre.")


DIAGNOSTICS = tec_release.DIAGNOSTICS
REFERENCE_LIMIT = 2 * 1024 * 1024


def data_version(value):
    if type(value) is not int or not 0 <= value < 2147483647:
        raise ValueError("Numéro de version invalide.")
    return value


def read_diagnostics(raw):
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get("format") != "tec-diagnostics-1":
        raise ValueError("Format de base des explications inconnu.")
    data_version(data.get("version"))
    entries = data.get("entries")
    if not isinstance(entries, dict) or len(entries) > 5000:
        raise ValueError("Liste d’explications invalide.")
    for key, messages in entries.items():
        if (not re.fullmatch(r"(python|javascript|sql|html|css|markdown)\.[A-Za-z][A-Za-z0-9_]{0,79}", key)
                or not isinstance(messages, dict) or not messages or not messages.keys() <= {"fr", "de", "en"}
                or any(not isinstance(v, str) or not v.strip() or len(v) > 4000 for v in messages.values())):
            raise ValueError("Chaque explication doit préciser l’atelier, le type d’erreur et sa traduction.")
    result = {"format": "tec-diagnostics-1", "version": data["version"], "entries": entries}
    if "examples" in data:
        examples = data["examples"]
        if not isinstance(examples, dict) or not examples.keys() <= entries.keys():
            raise ValueError("Chaque exemple doit appartenir à une erreur existante.")
        for key, texts in examples.items():
            if (not isinstance(texts, dict) or not texts.keys() <= entries[key].keys()
                    or any(not isinstance(v, str) or len(v) > 32000 for v in texts.values())):
                raise ValueError("Chaque exemple doit avoir une explication dans la même langue.")
        result["examples"] = examples
    if "order" in data:
        order = data["order"]
        if (not isinstance(order, list) or not all(isinstance(k, str) for k in order)
                or len(order) != len(entries) or set(order) != set(entries)):
            raise ValueError("L’ordre doit contenir chaque erreur une seule fois.")
        result["order"] = order
    return result


def provided_diagnostics(admin):
    info = tec_release.installed(admin.root)
    if not info or DIAGNOSTICS not in info["files"]:
        raise AdminError(404, "Cette instance ne dispose pas de manifeste de diffusion.")
    digest = info["files"][DIAGNOSTICS]
    for path in (admin.state / "catalogues" / (digest + ".json"), admin.root / DIAGNOSTICS):
        if path.is_file():
            raw = path.read_bytes()
            if tec_release.sha(raw) == digest:
                return read_diagnostics(raw)
    commit, remote = tec_release.latest()
    if remote["files"].get(DIAGNOSTICS) != digest:
        raise AdminError(409, "Installez la version Git courante avant de charger son catalogue.")
    raw = tec_release.download(f"https://raw.githubusercontent.com/{tec_release.REPO}/{commit}/{DIAGNOSTICS}", REFERENCE_LIMIT)
    if tec_release.sha(raw) != digest:
        raise AdminError(409, "Le catalogue reçu diffère du manifeste installé.")
    return read_diagnostics(raw)


def preview_diagnostics(admin, csrf, incoming, base):
    data = read_diagnostics(incoming)
    path = admin.root / DIAGNOSTICS
    with tec_release.instance_lock(admin.state):
        raw = path.read_bytes()
        if tec_release.sha(raw) != base:
            raise AdminError(409, "Les explications ont changé. Rechargez la page.")
        old = read_diagnostics(raw)
        before, after = old["entries"], data["entries"]
        old_examples, examples = old.get("examples", {}), data.get("examples", {})
        common = before.keys() & after.keys()
        edited = [k for k in common if before[k] != after[k] or old_examples.get(k) != examples.get(k)]
        reordered = old.get("order", list(before)) != data.get("order", list(after))
        changed = before.keys() != after.keys() or edited or reordered
        if not changed and data["version"] <= old["version"]:
            reference_draft(admin, csrf, "diagnostics").unlink(missing_ok=True)
            return {"draft": None, "summary": ["Le contenu correspond à la version installée."]}
        data["version"] = data_version(max(data["version"], old["version"] + 1))
        staged = (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()
        if len(staged) > REFERENCE_LIMIT:
            raise ValueError("Base trop volumineuse.")
        atomic_write(reference_draft(admin, csrf, "diagnostics"), staged, 0o600)
        return {"draft": tec_release.sha(staged), "summary": [
            f'Version {data["version"]} · {len(after.keys()-before.keys())} ajout(s), '
            f'{len(edited)} modification(s), '
            f'{len(before.keys()-after.keys())} suppression(s).']
            + (["Ordre de classement modifié."] if reordered else [])
            + ["Modifié · " + k for k in sorted(edited)[:12]]}


def reference_draft(admin, csrf, kind):
    return admin.state / (kind + "-" + hashlib.sha256(csrf.encode()).hexdigest() + ".draft")


def glossary_preview(admin, csrf, tables, base, version=0):
    version = data_version(version)
    path = admin.root / GLOSSARY
    with tec_release.instance_lock(admin.state):
        if tec_release.sha(path.read_bytes()) != base:
            raise AdminError(409, "Le lexique a changé. Rechargez la version en cours.")
        glossary_check(tables)
        old = glossary_read(path)
        destination = reference_draft(admin, csrf, "glossary")
        counts = []
        changed = False
        for name in GLOSSARY_TABLES:
            before = {r["id"]: r for r in old["tables"][name]}
            after = {r["id"]: r for r in tables[name]}
            changed |= before != after
            counts.append(f'{name} · {len(after.keys()-before.keys())} ajout(s), '
                          f'{sum(before[k]!=after[k] for k in before.keys() & after.keys())} modification(s), '
                          f'{len(before.keys()-after.keys())} suppression(s)')
        if not changed and version <= old["version"]:
            destination.unlink(missing_ok=True)
            return {"base": base, "draft": None, "summary": counts}
        with tempfile.TemporaryDirectory(dir=admin.state) as tmp:
            staged = Path(tmp) / "draft.db"
            shutil.copyfile(path, staged)
            with contextlib.closing(sqlite3.connect(staged)) as db, db:
                db.execute("PRAGMA foreign_keys=ON")
                for name in reversed(GLOSSARY_TABLES):
                    db.execute("DELETE FROM " + name)
                for name, cols in GLOSSARY_TABLES.items():
                    db.executemany(f'INSERT INTO {name} ({",".join(cols)}) VALUES ({",".join("?" for _ in cols)})',
                                   (tuple(row[c] for c in cols) for row in tables[name]))
                if db.execute("PRAGMA foreign_key_check").fetchone():
                    raise ValueError("Référence invalide dans le lexique.")
                db.execute(f'PRAGMA user_version={data_version(max(version, old["version"] + 1))}')
            raw = staged.read_bytes()
            if len(raw) > REFERENCE_LIMIT or len(json.dumps(tables, ensure_ascii=False).encode()) + 128 > REFERENCE_LIMIT:
                raise ValueError("Le lexique dépasse la limite de transfert de 2 Mio.")
            atomic_write(destination, raw, 0o600)
        stamp = tec_release.sha(raw)
        return {"base": base, "draft": stamp, "summary": counts}


def publish_reference(admin, csrf, kind, base, draft):
    glossary = kind == "glossary"
    path = admin.root / (GLOSSARY if glossary else DIAGNOSTICS)
    staged = reference_draft(admin, csrf, kind)
    with tec_release.instance_lock(admin.state):
        old = path.read_bytes()
        if tec_release.sha(old) != base or not staged.is_file():
            raise AdminError(409, "La prévisualisation a expiré.")
        raw = staged.read_bytes()
        if tec_release.sha(raw) != draft:
            raise AdminError(409, "Le brouillon a changé. Prévisualisez de nouveau.")
        previous = "glossary-previous.db" if glossary else "diagnostics-previous.json"
        if not glossary:
            info = tec_release.installed(admin.root)
            if info and info["files"].get(DIAGNOSTICS) == base:
                tec_release.write(admin.state / "catalogues" / (base + ".json"), old, 0o600)
        atomic_write(admin.state / previous, old, 0o600)
        tec_release.write(path, raw)
        staged.unlink()


def reference_panel(csrf, kind):
    glossary = kind == "lexicon"
    export_format = "SQLite" if glossary else "JSON"
    accept = ".db,.sqlite,.json" if glossary else ".json"
    sql = '<script defer src="../assets/js/dist/sql-js@1.13.0/sql-wasm.js"></script>' if glossary else ''
    supplement = '' if glossary else '<button id="ref-provided">Compléter avec le catalogue TEC installé</button>'
    public_view = "../assets/aide/lexique.html" if glossary else "../assets/aide/erreurs.html"
    tabs = ''.join(
        f'<a class="nav-link{" active" if key == kind else ""}" href="./?{key}=edit"'
        + (' aria-current="page"' if key == kind else '') + f'>{label}</a>'
        for key, label in (("lexicon", "Lexiques"), ("diagnostics", "Explications des erreurs"))
    )
    return account_bar(csrf, '<a href="./">Retour aux versions</a>') + f'''
<section class="reference" id="{kind}" data-csrf="{escape(csrf)}">
<nav class="nav nav-underline ref-tabs" aria-label="Bases pédagogiques">{tabs}</nav>
<div class="ref-toolbar"><span id="ref-version"></span>
<button type="button" id="ref-import"><i class="bi bi-upload"></i> Importer</button>
<input hidden type="file" id="ref-file" accept="{accept}">
<a class="ref-action" href="./?export={kind}"><i class="bi bi-download"></i> Télécharger la base enregistrée ({export_format})</a>
<a class="ref-action" href="{public_view}" target="_blank" rel="noopener">Vue élève ↗</a>
<details id="ref-transfer"><summary>Versions</summary><div>
<button id="ref-check">Vérifier sur webe.li</button><button id="ref-download" hidden>Télécharger la version disponible</button>
{supplement}<button id="ref-restore">Charger la version précédente</button></div></details></div>
<div class="ref-savebar"><p id="ref-status" role="status">Chargement de la base…</p>
<button type="button" id="ref-preview" disabled aria-controls="ref-summary">Voir les changements</button>
<button type="button" id="ref-publish" class="primary" disabled><i class="bi bi-floppy" aria-hidden="true"></i> Enregistrer dans la base active</button></div>
<pre id="ref-summary" hidden></pre>
<div class="ref-workspace">
<section class="ref-sidebar" aria-label="Structure"><div class="ref-side-head"><h2>Structure</h2>
<input type="search" id="ref-search" placeholder="Rechercher…" aria-label="Rechercher dans la structure"></div>
<nav id="ref-tree" aria-label="Arborescence"></nav></section>
<section class="ref-sheet" aria-label="Fiche sélectionnée"><div id="ref-detail"></div></section>
</div></section>
{sql}<script defer src="../assets/js/reference-model.js?v=1"></script>
<script defer src="../assets/js/reference-editor.js?v=tec-dialog-1"></script>'''


def versions_panel(admin, csrf, candidate=None):
    info = tec_release.installed(admin.root)
    current = escape(info["version"]) if info else "installation initiale"
    desktop = getattr(admin, "updates", None)
    ready = desktop.installed_update() if desktop else None
    label = "Version en cours" if desktop else "Version installée"
    bar = account_bar(csrf, '<a href="./?account=password">Modifier mon mot de passe</a>')
    panel = bar + f'''<section class="admin-card"><h2>Versions et mises à jour</h2>
<p>{label} : <strong>{current}</strong></p>
<form action="./" method="post">{hidden("csrf", csrf)}{hidden("action", "check_release")}
<button>Vérifier sur GitHub</button></form>'''
    if ready:
        panel += (f"<p>Version installée pour la prochaine ouverture : <strong>{escape(ready[0])}</strong>.</p>"
                  "<p>Fermez toutes les fenêtres de TECd, y compris Admin, puis rouvrez l’application.</p>")
    if candidate and (not ready or tec_release.version_key(candidate[1]["version"]) > tec_release.version_key(ready[0])):
        commit, release = candidate
        version = escape(release["version"])
        if info == release or (desktop and info and info["version"] == release["version"]):
            panel += "<p>Cette instance est à jour.</p>"
        elif info and tec_release.version_key(release["version"]) <= tec_release.version_key(info["version"]):
            panel += "<p>La branche Git ne propose aucune version plus récente.</p>"
        else:
            progress_id = ' id="desktop-update"' if desktop else ''
            panel += f'''<p>Version disponible : <strong>{version}</strong> · <code>{commit[:12]}</code></p>
<form{progress_id} action="./" method="post">{hidden("action", "install_release")}{hidden("csrf", csrf)}{hidden("commit", commit)}
<button class="primary">Installer la version {version}</button></form>'''
            if desktop:
                panel += '''<div id="update-progress" class="notice" hidden>
<p role="status" id="update-status"></p><progress aria-label="Progression du téléchargement"></progress></div>
<script defer src="../assets/js/desktop-update.js"></script>'''
    return panel + """</section><section class="admin-card"><h2>Lexiques</h2><a href="./?lexicon=edit">Gérer et mettre à jour les lexiques</a></section>
<section class="admin-card"><h2>Explications des erreurs</h2><a href="./?diagnostics=edit">Gérer les explications des ateliers</a></section>"""


class AdminHandler:
    """Routes d'administration partagées par les deux lanceurs Python."""

    def is_admin_path(self):
        return urlsplit(self.path).path in ADMIN_PATHS

    def admin_template(self):
        return (getattr(self.server, "site_root", ROOT) / "admin/index.html").read_text(encoding="utf-8")

    def admin_page(self, status, panel, message="", *, error=False):
        template = self.admin_template()
        if 'class="reference"' in panel:
            template = template.replace("<!-- reference-styles -->",
                '<link rel="stylesheet" href="../assets/css/dist/bootstrap@5.3.8/bootstrap_min.css">'
                '<link rel="stylesheet" href="../assets/css/dist/bootstrap-icons@1.13.1/bootstrap-icons_min.css">')
            template = template.replace("<h1>Administration</h1>", "<h1>Ressources pédagogiques</h1>")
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
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self' 'wasm-unsafe-eval'; connect-src 'self'; img-src 'self'; font-src 'self'; manifest-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(body)

    def admin_json(self, value):
        body = json.dumps(value, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def desktop_install_stream(self, updates, digest):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        connected = True

        def report(stage, received=0, total=0, error=""):
            nonlocal connected
            if connected:
                try:
                    data = dict(stage=stage, received=received, total=total, error=error)
                    self.wfile.write((json.dumps(data) + "\n").encode())
                    self.wfile.flush()
                except OSError:
                    connected = False  # Finish installing even if the settings window closes.
        report("prepare")
        try:
            updates.install(digest, report)
        except tec_release.ReleaseError as exc:
            report("error", error=str(exc))
        else:
            report("done")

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

    def admin_form(self, authenticated):
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            raise AdminError(415, "Format de formulaire inconnu.")
        length = int(self.headers.get("Content-Length", "0"))
        if self.headers.get("Transfer-Encoding") or not 0 < length <= (MAX_FORM_BYTES if authenticated else 16384):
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
                data = self.admin_form(bool(csrf))
                action = data.get("action")
                if action == "login":
                    cookie = admin.login(data.get("username", ""), data.get("password", ""))
                    return self.admin_redirect("./", cookie)
                if not csrf or not hmac.compare_digest(csrf.encode(), data.get("csrf", "").encode()):
                    raise AdminError(403, "Session expirée ou formulaire invalide. Reconnectez-vous.")
                if action == "lex_preview":
                    return self.admin_json(glossary_preview(admin, csrf, json.loads(data["tables"]), data["base"], int(data.get("version", 0))))
                if action in {"reference_versions", "lex_remote", "diagnostics_remote"}:
                    feeds = {"reference_versions": "versions", "lex_remote": "lexicon", "diagnostics_remote": "diagnostics"}
                    remote = tec_release.download(tec_release.FEED + feeds[action], REFERENCE_LIMIT)
                    return self.admin_json(json.loads(remote))
                if action == "diagnostics_preview":
                    return self.admin_json(preview_diagnostics(admin, csrf, data["contents"], data["base"]))
                if action == "diagnostics_publish":
                    publish_reference(admin, csrf, "diagnostics", data["base"], data["draft"])
                    return self.admin_json({"published": True})
                if action == "lex_publish":
                    publish_reference(admin, csrf, "glossary", data["base"], data["draft"])
                    return self.admin_json({"published": True})
                if action == "check_release":
                    candidate = admin.updates.check() if hasattr(admin, "updates") else tec_release.latest()
                    return self.admin_page(200, versions_panel(admin, csrf, candidate))
                if action == "install_release":
                    with admin.lock:
                        if not admin.session(token):
                            raise AdminError(403, "Session expirée. Reconnectez-vous.")
                        if hasattr(admin, "updates"):
                            if self.headers.get("Accept") == "application/x-ndjson":
                                return self.desktop_install_stream(admin.updates, data.get("commit", ""))
                            admin.updates.install(data.get("commit", ""))
                            return self.admin_page(200, versions_panel(admin, csrf), "Mise à jour installée.")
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
            if query.get("export") in {"lexicon", "diagnostics"}:
                glossary = query["export"] == "lexicon"
                path = admin.root / (GLOSSARY if glossary else DIAGNOSTICS)
                body = path.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.sqlite3" if glossary else "application/json")
                self.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return
            if query.get("diagnostics") == "edit":
                return self.admin_page(200, reference_panel(csrf, "diagnostics"))
            if query.get("diagnostics") == "provided":
                return self.admin_json(provided_diagnostics(admin))
            if query.get("diagnostics") in {"data", "previous"}:
                active = query["diagnostics"] == "data"
                path = admin.root / DIAGNOSTICS if active else admin.state / "diagnostics-previous.json"
                if not path.exists():
                    raise AdminError(404, "Aucune version précédente disponible.")
                raw = path.read_bytes()
                return self.admin_json(read_diagnostics(raw) | {"base": tec_release.sha(raw)})
            if query.get("lexicon") == "edit":
                return self.admin_page(200, reference_panel(csrf, "lexicon"))
            if query.get("lexicon") in {"data", "previous"}:
                path = admin.root / GLOSSARY if query["lexicon"] == "data" else admin.state / "glossary-previous.db"
                if not path.exists():
                    raise AdminError(404, "Aucune version précédente disponible.")
                with tec_release.instance_lock(admin.state):
                    return self.admin_json(glossary_read(path) | {"base": tec_release.sha(path.read_bytes())})
            if query.get("account") == "password":
                return self.admin_page(200, password_panel(csrf))
            message = "Version installée." if query.get("installed") == "1" else ""
            return self.admin_page(200, versions_panel(admin, csrf), message)
        except tec_release.ReleaseError as exc:
            return self.admin_page(409, '<a href="./?versions=1">Retour aux versions</a>', str(exc), error=True)
        except (AdminError, OSError, ValueError, KeyError, sqlite3.Error, CookieError) as exc:
            status, message = 400, "Formulaire invalide."
            if isinstance(exc, AdminError):
                status, message = exc.status, str(exc)
            elif csrf and data.get("action") == "lex_preview" and isinstance(exc, sqlite3.IntegrityError):
                message = "Vérifiez les références entre les termes, les chapitres, les ateliers et les langues, ainsi que les doublons."
            elif csrf and data.get("action") in {"lex_preview", "diagnostics_preview"} and isinstance(exc, ValueError):
                message = str(exc)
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
