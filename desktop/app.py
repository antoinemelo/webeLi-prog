"""Lance les ateliers dans le navigateur par défaut du poste."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
from http.client import HTTPConnection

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


def existing_session(marker):
    try:
        port, token = json.loads(marker.read_bytes())
        conn = HTTPConnection("127.0.0.1", int(port), timeout=1)
        try:
            conn.request("POST", "/_tecd/reopen", headers={"Authorization": "Bearer " + token})
            response = conn.getresponse()
            if response.status == 200:
                seed = json.loads(response.read(2048))["seed"]
                if isinstance(seed, str) and seed.isascii() and len(seed) == 43:
                    return f"http://127.0.0.1:{port}/_tecd/open/{seed}"
        finally:
            conn.close()
    except (ValueError, KeyError, OSError, EOFError):
        pass


def launch(url, receipt, local, result=None):
    if receipt:
        tec_release.write(receipt, url.encode(), 0o600)
    elif result and sys.platform == "darwin":
        import faulthandler
        with result.with_suffix(".trace").open("w") as trace:
            faulthandler.dump_traceback_later(45, repeat=True, file=trace)
            try:
                system_browser.open_url(url, local, result)
            finally:
                faulthandler.cancel_dump_traceback_later()
    else:
        system_browser.open_url(url, local, result)


def main():
    parser = argparse.ArgumentParser(description="TECd portable")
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
    frozen = getattr(sys, "frozen", False)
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
        updates = Updates(bundle, Path(os.environ.get("TEC_VERSIONS") or origin / "TEC-Versions"),
                          local / "versions", bundle / tec_release.PUBLIC_KEY)
        newer = updates.installed_launcher()
        if newer and frozen:
            options = ["--installation-origine", str(origin)]
            for flag, value in (("--donnees",args.donnees),("--postes",args.postes),("--session-file",args.session_file)):
                if value:
                    options.extend([flag, str(value)])
            if args.reglages:
                options.append("--reglages")
            subprocess.Popen([str(newer), *options], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            return 0
        prefs = local / "preferences.json"
        settings = json.loads(prefs.read_bytes()) if prefs.exists() else {}
        portable = origin / "TEC-Données"
        folder = Path(args.donnees or os.environ.get("TEC_DONNEES") or
                      (origin / settings["workspace"] if settings.get("workspace") else
                       portable if portable.is_dir() else Path.home() / "Documents/TEC-Données"))
        marker = session_marker(local, folder)
        try:
            workspace = Workspace(folder, local)
        except WorkspaceBusy:
            if args.reglages:
                raise ValueError("Fermez les ateliers avant d’ouvrir les réglages avancés.")
            for _ in range(30):
                url = existing_session(marker)
                if url:
                    launch(url, args.session_file, local)
                    return 0
                time.sleep(.1)
            raise ValueError("La session TECd est en cours de fermeture. Rouvrez l’application.")
        shared = origin / "TEC-Postes"
        policies = Path(args.postes or os.environ.get("TEC_POSTES") or settings.get("policies") or
                        (shared if shared.is_dir() else local / "comptes"))
        runtime = Runtime(local, bundle, workspace, policies, updates)
        try:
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
                launch(runtime.invitation(), args.session_file, local, args.verifier_fenetre)
                if args.verifier_fenetre and not args.verifier_fenetre.is_file():
                    raise OSError("La fenêtre a quitté avant la fin du contrôle.")
                while not args.verifier_fenetre and not runtime.finished():
                    time.sleep(1)
        finally:
            marker.unlink(missing_ok=True)
            runtime.close()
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
