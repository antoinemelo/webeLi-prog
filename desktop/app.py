"""Lance les ateliers dans le navigateur par défaut du poste."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import threading
import time
from http.client import HTTPConnection, HTTPException

import tec_release
from desktop import linux_menu, system_browser
from desktop.host import Runtime
from desktop.updates import Updates
from desktop.workspace import Workspace, WorkspaceBusy

ROOT = Path(__file__).resolve().parents[1]


def local_data():
    if os.environ.get("TEC_SESSION_DIR"):
        return Path(os.environ["TEC_SESSION_DIR"])
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / "TEC" / "TEC"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/TEC/TEC"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "TEC/TEC"


def distribution_folder():
    if not getattr(sys, "frozen", False):
        return ROOT
    app = Path(sys.executable).resolve()
    return app.parents[3] if sys.platform == "darwin" else app.parent.parent


def session_marker(local, folder):
    name = hashlib.sha256(os.fsencode(folder.resolve())).hexdigest()
    return local / f"session-{name}.json"


def existing_session(marker, minimum_version, document=None):
    try:
        port, token = json.loads(marker.read_bytes())
        conn = HTTPConnection("127.0.0.1", int(port), timeout=1)
        try:
            headers = {"Authorization": "Bearer " + token}
            # Older launchers keep a workspace locked briefly after the window closes.
            # Asking them to reopen would extend their lifetime and display the old site.
            conn.request("POST", "/_tecd/version", headers=headers)
            status = conn.getresponse()
            if status.status != 200:
                return None
            active = json.loads(status.read(2048))["version"]
            if tec_release.version_key(active) < tec_release.version_key(minimum_version):
                return None
            body = json.dumps({"file": str(document)}).encode() if document else None
            conn.request("POST", "/_tecd/reopen", body=body, headers=headers)
            response = conn.getresponse()
            if response.status == 200:
                reply = json.loads(response.read(2048))
                if document and reply.get("handled"):
                    return True
                seed = reply["seed"]
                if isinstance(seed, str) and seed.isascii() and len(seed) == 43:
                    return f"http://127.0.0.1:{port}/_tecd/open/{seed}"
        finally:
            conn.close()
    except (ValueError, KeyError, OSError, HTTPException, EOFError, tec_release.ReleaseError):
        pass


def open_workspace(folder, local, marker, version, args):
    start = time.monotonic()
    notice = None
    cancelled = False

    def cancel():
        nonlocal cancelled
        cancelled = True

    try:
        while not cancelled:
            try:
                return Workspace(folder, local)
            except WorkspaceBusy:
                if args.reglages:
                    raise ValueError("Fermez les ateliers avant d’ouvrir les réglages avancés.")
            url = existing_session(marker, version, getattr(args, "document", None))
            if url:
                if url is not True:
                    launch(url, args.session_file, local)
                return None
            if notice is None and time.monotonic() - start >= 2 and not args.session_file and not args.verifier_fenetre:
                from tkinter import Tk, ttk
                notice = Tk()
                notice.title("Ouvrir TECd")
                notice.protocol("WM_DELETE_WINDOW", cancel)
                ttk.Label(notice, padding=18, wraplength=400, text=(
                    "Fermez les fenêtres et les onglets de l’ancienne session TECd, y compris Admin. "
                    f"La version {version} s’ouvrira dès que vos travaux seront enregistrés."
                )).pack()
                ttk.Button(notice, text="Annuler", command=cancel).pack(pady=(0, 12))
            if notice:
                notice.update()
            time.sleep(.35)
    finally:
        if notice:
            notice.destroy()


def launch(url, receipt, local, result=None, open_document=None, close_session=None):
    if receipt:
        tec_release.write(receipt, url.encode(), 0o600)
    elif result and sys.platform == "darwin":
        import faulthandler
        with result.with_suffix(".trace").open("w") as trace:
            faulthandler.dump_traceback_later(45, repeat=True, file=trace)
            try:
                system_browser.open_url(url, local, result, open_document, close_session)
            finally:
                faulthandler.cancel_dump_traceback_later()
    else:
        system_browser.open_url(url, local, result, open_document, close_session)


def main():
    parser = argparse.ArgumentParser(description="TECd portable")
    parser.add_argument("document", type=Path, nargs="?", help="Fichier .py à ouvrir dans l’atelier Python")
    parser.add_argument("--dialogue-fichier", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--associer-python", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--donnees", type=Path)
    parser.add_argument("--postes", type=Path)
    parser.add_argument("--installer-menu", action="store_true", help="Installer TECd pour l’utilisateur Debian")
    parser.add_argument("--desinstaller-menu", action="store_true", help="Retirer la copie installée dans le menu Debian")
    parser.add_argument("--session-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--installation-origine", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--reglages", action="store_true", help="Ouvrir les réglages avancés du poste")
    parser.add_argument("--verifier-fenetre", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--fenetre", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.dialogue_fichier:
        from desktop.documents import show_dialog
        show_dialog(args.dialogue_fichier)
        return 0
    frozen = getattr(sys, "frozen", False)
    if args.associer_python:
        if sys.platform != "win32" or not frozen:
            parser.error("Cette option s’utilise depuis la distribution Windows.")
        from desktop.windows_documents import register
        from tkinter import messagebox
        register(Path(sys.executable).resolve())
        messagebox.showinfo("TECd", "Pour ouvrir les scripts par double-clic, cliquez droit sur un fichier .py, "
                            "choisissez Ouvrir avec, puis TECd et Toujours.")
        return 0
    bundle = Path(sys._MEIPASS) / "site" if frozen else ROOT
    if args.installer_menu or args.desinstaller_menu:
        if not sys.platform.startswith("linux") or not frozen:
            parser.error("Cette option s’utilise depuis la distribution Debian.")
        home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        if args.desinstaller_menu:
            from tkinter import messagebox
            if messagebox.askyesno("Désinstaller TECd", "Mettre la copie installée et son raccourci à la corbeille ? Vos travaux et votre compte Admin sont conservés."):
                try:
                    linux_menu.uninstall(home)
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    messagebox.showerror("Désinstaller TECd", str(exc))
                    return 1
            return 0
        print(linux_menu.install(Path(sys.executable).resolve(), tec_release.installed(bundle)["version"], home))
        return 0
    if frozen and not ssl.get_default_verify_paths().cafile:
        import certifi
        os.environ.setdefault("SSL_CERT_FILE", certifi.where())
    local = local_data()
    local.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.fenetre:
        from urllib.parse import urlsplit
        parsed = urlsplit(args.fenetre)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"} or not parsed.path.startswith("/_tecd/open/"):
            parser.error("Adresse de fenêtre TECd invalide.")
        system_browser.open_url(args.fenetre, local)
        return 0
    origin = args.installation_origine or distribution_folder()
    root = None
    try:
        if args.document is not None:
            args.document = args.document.absolute()
            if args.document.suffix.lower() != ".py" or not args.document.is_file():
                raise ValueError("Choisissez un fichier Python (.py) existant.")
        updates = Updates.for_installation(bundle, origin, local)
        newer = updates.installed_launcher()
        if newer and frozen:
            options = ["--installation-origine", str(origin)]
            for flag, value in (("--donnees",args.donnees),("--postes",args.postes),("--session-file",args.session_file),
                                ("--verifier-fenetre", args.verifier_fenetre)):
                if value:
                    options.extend([flag, str(value)])
            if args.reglages:
                options.append("--reglages")
            if args.document:
                options.extend(["--", str(args.document)])
            env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
            if sys.platform == "darwin":
                os.execve(newer, [str(newer), *options], env)
            subprocess.Popen([str(newer), *options], env=env)
            return 0
        if frozen and args.installation_origine and sys.platform.startswith("linux"):
            data_home = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
            try:
                linux_menu.refresh_updated_entry(Path(sys.executable).resolve(), origin, data_home)
            except OSError:
                pass  # A read-only menu must not prevent opening the workspace.
        prefs = local / "preferences.json"
        settings = json.loads(prefs.read_bytes()) if prefs.exists() else {}
        portable = origin / "TEC-Données"
        folder = Path(args.donnees or os.environ.get("TEC_DONNEES") or
                      (origin / settings["workspace"] if settings.get("workspace") else
                       portable if portable.is_dir() else Path.home() / "Documents/TEC-Données"))
        marker = session_marker(local, folder)
        workspace = open_workspace(folder, local, marker, updates.current, args)
        if workspace is None:
            return 0
        shared = origin / "TEC-Postes"
        policies = Path(args.postes or os.environ.get("TEC_POSTES") or settings.get("policies") or
                        (shared if shared.is_dir() else local / "comptes"))
        runtime = Runtime(local, bundle, workspace, policies, updates)
        with ExitStack() as session:
            session.callback(runtime.close)
            session.callback(marker.unlink, missing_ok=True)

            def close_session(retry):
                if not updates.installing.acquire(blocking=False):
                    def wait_for_update():
                        with updates.installing:
                            pass
                        retry()
                    threading.Thread(target=wait_for_update, daemon=True).start()
                    return False
                try:
                    session.close()
                finally:
                    updates.installing.release()
                return True

            runtime.window_check = args.verifier_fenetre
            runtime.check_stage("Ouverture du moteur du poste")
            tec_release.write(marker, json.dumps([runtime.port, runtime.reopen_key]).encode(), 0o600)
            if args.reglages:
                runtime.set_policy_folder(policies)
                from tkinter import Tk
                from desktop.admin_ui import SettingsWindow
                root = Tk()
                SettingsWindow(root, runtime, origin, settings, args.session_file)
                root.mainloop()
            else:
                url = runtime.open_python(args.document, reuse=False) if args.document else runtime.invitation()
                launch(url, args.session_file, local, args.verifier_fenetre, runtime.open_python, close_session)
                native_mac = sys.platform == "darwin" and not args.session_file
                if native_mac:
                    runtime.native_windows_closed()
                if args.verifier_fenetre and not args.verifier_fenetre.is_file():
                    raise OSError("La fenêtre a quitté avant la fin du contrôle.")
                while (native_mac or not args.verifier_fenetre) and not runtime.finished():
                    time.sleep(1)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tec_release.ReleaseError) as exc:
        if args.session_file or args.verifier_fenetre:
            raise
        from tkinter import messagebox
        messagebox.showerror("TECd", str(exc), parent=root)
        return 1
    finally:
        if root is not None:
            root.destroy()
    return 0


if __name__ == "__main__":
    sys.exit(main())
