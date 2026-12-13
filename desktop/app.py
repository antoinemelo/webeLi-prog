"""Fenêtre de travail portable pour les six ateliers TEC."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
from shiboken6 import delete

from PySide6.QtCore import QStandardPaths, QTimer, QUrl
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QMainWindow, QMessageBox, QTabWidget
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineUrlRequestInterceptor
from PySide6.QtWebEngineWidgets import QWebEngineView

import tec_release
from site_admin import AdminError
from ServeurHTTP_Web import StaticHandler, create_server
from desktop import accounts, admin_ui
from desktop.updates import Updates
from desktop.workspace import REFERENCES, Workspace

ROOT = Path(__file__).resolve().parents[1]
WORLD = 1  # Chromium's isolated application world, separate from workshop JavaScript.
FLUSH = "window.TecEditor?.flush();window.dispatchEvent(new Event('pagehide'));void 0"


def distribution_folder():
    if not getattr(sys, "frozen", False):
        return ROOT
    app = Path(sys.executable).resolve()
    return app.parents[3] if sys.platform == "darwin" else app.parent.parent


class DesktopHandler(StaticHandler):
    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass  # A workshop tab can navigate away while Chromium is reading its assets.

    def admin_template(self):
        return super().admin_template().replace("TECw", "TECd")

    def copyfile(self, source, output):
        # Both edition names are four ASCII bytes, preserving Content-Length.
        path = Path(source.name)
        if path.suffix == ".html" or path.name in {"tec-logo.svg", "manifest.json", "dico.js"}:
            output.write(source.read().replace(b"TECw", b"TECd"))
        else:
            super().copyfile(source, output)

    def translate_path(self, path):
        candidate = Path(super().translate_path(path))
        name = candidate.relative_to(self.directory).as_posix()
        if name in REFERENCES:
            return str(self.server.overlay / name)
        if name not in self.server.static_files:
            raise PermissionError
        return str(candidate)

    def log_message(self, fmt, *args):
        # A windowed application has no terminal, including on Windows.
        pass

    def parse_request(self):
        if not super().parse_request():
            return False
        if (self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}"
                or self.headers.get("X-TEC-Session") != self.server.desktop_token):
            self.send_error(403)
            return False
        return True

    def do_GET(self):
        if self.path == "/desktop-storage":
            body = b"<!doctype html><title>TEC</title>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.is_admin_path() and self.server.site_admin is None:
            return self.admin_page(200, "<p>Pour associer le compte de ce poste, ouvrez le menu de la fenêtre Administration → Configurer ce poste.</p>")
        return super().do_GET()


class Runtime:
    def __init__(self, args, local, bundle, origin, settings, workspace, updates):
        self.temp = tempfile.TemporaryDirectory(dir=local)
        self.site = Path(self.temp.name) / "site"
        self.manifest = tec_release.installed(bundle)
        self.local = local
        self.preferences = local / "preferences.json"
        self.settings = settings
        self.origin = origin
        self.workspace = workspace
        self.policies = Path(args.postes or os.environ.get("TEC_POSTES") or self.settings.get("policies") or origin / "TEC-Postes")
        for name in (*REFERENCES, "RELEASE.json"):
            target = self.site / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bundle / name, target)
        self.workspace.restore_references(self.site)
        self.updates = updates
        self.server = create_server(port=0, root=bundle, cache_seconds=0, handler=DesktopHandler)
        self.server.overlay = self.site
        self.server.static_files = self.manifest["files"].keys() | {"RELEASE.json"}
        self.server.desktop_token = secrets.token_urlsafe(32)
        self.set_policy_folder(self.policies, remember=False)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/"
        self.writer = ThreadPoolExecutor(max_workers=1)

    def set_policy_folder(self, directory, remember=True):
        path = accounts.account_path(directory)
        state = self.local / "admin" / path.stem
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        admin = accounts.DesktopAdmin(self.site, state, path) if path.is_file() else None
        if admin:
            admin.updates = self.updates
        self.server.site_admin = admin
        self.policies = directory
        if remember:
            self.settings["policies"] = str(directory)
            self.save_preferences()

    def save_preferences(self):
        tec_release.write(self.preferences, json.dumps(self.settings).encode(), 0o600)

    def save_storage(self, snapshot):
        self.workspace.save(json.loads(snapshot), self.site, self.manifest)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.writer.shutdown(wait=True)
        self.workspace.lock.close()
        self.temp.cleanup()


class LocalRequests(QWebEngineUrlRequestInterceptor):
    def __init__(self, server, parent, admin=False):
        super().__init__(parent)
        self.port = server.server_port
        self.token = server.desktop_token.encode()
        self.admin = admin

    def interceptRequest(self, request):
        url = request.requestUrl()
        if url.scheme() in ("data", "about", "blob") or (url.scheme() == "chrome" and url.host() == "credits"):
            return
        if url.scheme() != "http" or url.host() != "127.0.0.1" or url.port() != self.port:
            request.block(True)
        elif not self.admin and url.path().split("/")[1:2] == ["admin"]:
            request.block(True)
        else:
            request.setHttpHeader(b"X-TEC-Session", self.token)


class TabPage(QWebEnginePage):
    def __init__(self, window, view, admin):
        super().__init__(window.admin_profile if admin else window.profile, view)
        self.window = window
        self.admin = admin

    def acceptNavigationRequest(self, url, nav_type, main_frame):
        if main_frame and url.toString().startswith(self.window.runtime.url):
            admin = url.path().split("/")[1:2] == ["admin"]
            if admin != self.admin:
                QTimer.singleShot(0, lambda: self.window.tab(url, admin))
                return False
        return super().acceptNavigationRequest(url, nav_type, main_frame)


class Window(QMainWindow):
    def __init__(self, runtime):
        super().__init__()
        self.runtime = runtime
        self.ready = self.closing = self.finished = self.reading = False
        self.last_snapshot = None
        self.pending = None
        self.setWindowTitle("TECd")
        self.setWindowIcon(QIcon(str(runtime.server.site_root / "assets/images/tec-192.png")))
        self.resize(1200, 800)
        self.tabs = QTabWidget(self)
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.setCentralWidget(self.tabs)
        self.profile = QWebEngineProfile(self)
        self.admin_profile = QWebEngineProfile(self)
        self.guards = []
        for profile in (self.profile, self.admin_profile):
            profile.setHttpUserAgent(profile.httpUserAgent() + " TEC-Desktop")
            guard = LocalRequests(runtime.server, profile, profile is self.admin_profile)
            self.guards.append(guard)
            profile.setUrlRequestInterceptor(guard)
            profile.downloadRequested.connect(self.download)
        self.reader = QWebEnginePage(self.profile, self)
        self.reader.loadFinished.connect(self.restore)
        self.reader.load(QUrl(runtime.url + "desktop-storage"))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.snapshot)
        self.timer.setInterval(1200)
        file_menu = self.menuBar().addMenu("TECd")
        for label, action in (("Accueil", lambda: self.tab(QUrl(runtime.url))),
                              ("Dossier des travaux…", self.choose_workspace),
                              ("Enregistrer les travaux", lambda: self.snapshot(force=True)),
                              ("Quitter", self.close)):
            file_menu.addAction(label, action)
        admin_menu = self.menuBar().addMenu("Administration")
        for label, action in (("Connexion", self.open_admin), ("Configurer ce poste…", lambda: admin_ui.configure(self)),
                              ("Récupérer le compte…", lambda: admin_ui.recover(self)),
                              ("Créer une clé de secours…", lambda: admin_ui.create_key(self)),
                              ("Répondre à un défi…", lambda: admin_ui.respond(self))):
            admin_menu.addAction(label, lambda checked=False, fn=action: self.dialog(fn))
        self.menuBar().addMenu("Aide").addAction("Crédits du moteur", lambda: self.tab(QUrl("chrome://credits/")))
        self.statusBar().showMessage(str(runtime.workspace.folder))

    def dialog(self, callback):
        try:
            callback()
        except admin_ui.Cancelled:
            pass
        except (OSError, ValueError, TypeError, KeyError, AdminError) as exc:
            QMessageBox.warning(self, "TEC", str(exc))

    def restore(self, ok):
        if not ok:
            QMessageBox.critical(self, "TEC", "Le serveur local est inaccessible.")
            self.finished = True
            self.close()
            return
        values = json.dumps(self.runtime.workspace.storage, ensure_ascii=True)
        script = "for (const [k,v] of Object.entries(JSON.parse(" + json.dumps(values) + "))) localStorage.setItem(k,v); true"
        script += "; globalThis.tecDirty=true; addEventListener('storage',()=>{globalThis.tecDirty=true}); true"
        self.reader.runJavaScript(script, WORLD, self.started)

    def started(self, ok):
        if ok is not True:
            QMessageBox.critical(self, "TEC", "Les travaux n’ont pas pu être restaurés.")
            self.finished = True
            self.close()
            return
        self.ready = True
        self.tab(QUrl(self.runtime.url))
        self.timer.start()

    def tab(self, url=None, admin=False):
        view = QWebEngineView(self.tabs)
        page = TabPage(self, view, admin)
        view.setPage(page)
        self.tabs.setCurrentIndex(self.tabs.addTab(view, "TECd"))
        view.titleChanged.connect(lambda title: self.tabs.setTabText(self.tabs.indexOf(view), title or "TECd"))
        view.printRequested.connect(lambda: self.print_pdf(page))
        page.newWindowRequested.connect(lambda request: request.openIn(self.tab(admin=admin).page()))
        page.windowCloseRequested.connect(lambda: self.close_tab(self.tabs.indexOf(view)))
        if url:
            view.load(url)
        return view

    def print_pdf(self, page):
        path, _ = QFileDialog.getSaveFileName(self, "Exporter en PDF", str(self.runtime.workspace.folder / "atelier.pdf"), "PDF (*.pdf)")
        if path:
            page.printToPdf(path)

    def close_tab(self, index):
        if self.tabs.count() <= 1:
            self.close()
        elif index >= 0:
            view = self.tabs.widget(index)
            def remove(_):
                index = self.tabs.indexOf(view)
                if index >= 0:
                    self.tabs.removeTab(index)
                    view.deleteLater()
            view.page().runJavaScript(FLUSH, 0, remove)

    def open_admin(self):
        if self.runtime.server.site_admin:
            self.tab(QUrl(self.runtime.url + "admin/"), True)
        else:
            QMessageBox.information(self, "Administration", "Choisissez « Configurer ce poste » dans le menu Administration.")

    def download(self, item):
        name = Path(item.downloadFileName()).name
        filename, _ = QFileDialog.getSaveFileName(self, "Enregistrer", str(self.runtime.workspace.folder / name))
        if not filename:
            item.cancel()
            return
        target = Path(filename)
        item.setDownloadDirectory(str(target.parent))
        item.setDownloadFileName(target.name)
        item.accept()

    def choose_workspace(self):
        folder = QFileDialog.getExistingDirectory(self, "Dossier contenant les travaux TEC", str(self.runtime.workspace.folder))
        if folder:
            self.runtime.settings["workspace"] = workspace_preference(Path(folder), self.runtime.origin)
            self.runtime.save_preferences()
            QMessageBox.information(self, "TEC", "Le nouveau dossier sera ouvert au prochain lancement.")

    def snapshot(self, force=False):
        if not self.ready or self.reading or self.finished:
            return
        if self.pending:
            if not self.pending.done():
                return
            try:
                self.pending.result()
                self.statusBar().showMessage("Travaux enregistrés · " + str(self.runtime.workspace.folder))
            except (OSError, ValueError) as exc:
                self.last_snapshot = None
                self.statusBar().showMessage("Sauvegarde à reprendre · " + str(exc))
                if self.closing:
                    self.closing = False
                    self.setEnabled(True)
                    choice = QMessageBox.question(self, "Travaux non synchronisés",
                        f"{exc}\nCopie de secours : {self.runtime.workspace.pending}\nQuitter malgré cette erreur ?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
                    if choice == QMessageBox.StandardButton.Yes:
                        self.finished = True
                        self.close()
                    self.pending = None
                    return
            self.pending = None
        stamps = tuple((self.runtime.site / path).stat().st_mtime_ns for path in ("assets/aide/aide.db", "assets/aide/diagnostics.json"))
        full = force or self.last_snapshot != stamps
        capture = "globalThis.tecDirty=false; JSON.stringify(Object.fromEntries(Object.entries(localStorage)))"
        script = capture if full else "if(globalThis.tecDirty){" + capture + "}"
        self.reading = True
        self.reader.runJavaScript(script, WORLD, lambda raw: self.received(raw, stamps))

    def received(self, raw, stamps):
        self.reading = False
        if not self.ready:
            return
        rt = self.runtime
        if raw:
            self.last_snapshot = stamps
            self.pending = rt.writer.submit(rt.save_storage, raw)
        elif self.closing:
            self.finished = True
            self.close()

    def closeEvent(self, event):
        if self.finished or not self.ready:
            self.ready = False
            self.timer.stop()
            event.accept()
            return
        event.ignore()
        if self.closing:
            return
        self.closing = True
        self.setEnabled(False)
        self.timer.stop()
        remaining = self.tabs.count()
        def flushed(_):
            nonlocal remaining
            remaining -= 1
            if remaining == 0:
                self.last_snapshot = None
                self.timer.start(150)
        for i in range(remaining):
            self.tabs.widget(i).page().runJavaScript(FLUSH, 0, flushed)

    def dispose(self):
        # Qt requires all pages to be destroyed before their associated profiles.
        delete(self.reader)
        delete(self.tabs)
        delete(self.admin_profile)
        delete(self.profile)


def workspace_preference(folder, origin):
    return "TEC-Données" if folder.resolve() == (origin / "TEC-Données").resolve() else str(folder.resolve())


def open_workspace(requested, settings, local, origin):
    if requested:
        return Workspace(requested, local)
    saved = settings.get("workspace")
    if saved:
        try:
            return Workspace(origin / saved, local)
        except (ValueError, OSError, KeyError) as exc:
            QMessageBox.warning(None, "Dossier des travaux inaccessible", str(exc))
    documents = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation))
    personal = documents / "TEC-Données"
    try:
        personal.mkdir(parents=True, exist_ok=True)
    except OSError:
        personal = Path.home()
    suggested = origin / "TEC-Données"
    while True:
        folder = QFileDialog.getExistingDirectory(None, "Choisissez votre dossier personnel de travaux TEC",
                                                  str(suggested if suggested.is_dir() else personal))
        if not folder:
            return None
        try:
            workspace = Workspace(Path(folder), local)
        except (ValueError, OSError, KeyError) as exc:
            QMessageBox.warning(None, "Dossier des travaux inaccessible", str(exc))
            continue
        settings["workspace"] = workspace_preference(Path(folder), origin)
        tec_release.write(local / "preferences.json", json.dumps(settings).encode(), 0o600)
        return workspace


def main():
    parser = argparse.ArgumentParser(description="TECd portable")
    parser.add_argument("--donnees", type=Path)
    parser.add_argument("--postes", type=Path)
    parser.add_argument("--installation-origine", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if getattr(sys, "frozen", False) and not ssl.get_default_verify_paths().cafile:
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    app = QApplication([sys.argv[0]])
    app.setApplicationName("TEC")
    app.setApplicationDisplayName("TECd")
    app.setOrganizationName("TEC")
    local = Path(os.environ.get("TEC_SESSION_DIR") or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    local.mkdir(mode=0o700, parents=True, exist_ok=True)
    bundle = Path(sys._MEIPASS) / "site" if getattr(sys, "frozen", False) else ROOT
    origin = args.installation_origine or distribution_folder()
    try:
        updates = Updates(bundle, Path(os.environ.get("TEC_VERSIONS") or origin / "TEC-Versions"),
                          local / "versions", bundle / tec_release.PUBLIC_KEY)
        newer = updates.installed_launcher()
        if newer and getattr(sys, "frozen", False):
            environ = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
            options = ["--installation-origine", str(origin)]
            if args.donnees:
                options.extend(["--donnees", str(args.donnees)])
            if args.postes:
                options.extend(["--postes", str(args.postes)])
            subprocess.Popen([str(newer), *options], env=environ)
            return 0
        prefs = local / "preferences.json"
        settings = json.loads(prefs.read_bytes()) if prefs.is_file() else {}
        workspace = open_workspace(args.donnees, settings, local, origin)
        if workspace is None:
            return 0
        rt = Runtime(args, local, bundle, origin, settings, workspace, updates)
    except (OSError, ValueError, KeyError, tec_release.ReleaseError) as exc:
        QMessageBox.critical(None, "Démarrage de TEC", str(exc))
        return 1
    with_shutdown = Window(rt)
    with_shutdown.show()
    try:
        return app.exec()
    finally:
        with_shutdown.dispose()
        rt.close()


if __name__ == "__main__":
    sys.exit(main())
