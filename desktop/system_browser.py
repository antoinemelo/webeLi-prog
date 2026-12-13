"""Fenêtre TECd utilisant le moteur déjà installé sur le poste."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
import tempfile


def system_environment():
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def default_desktop(env):
    # The desktop's browser preference may differ from its handler for individual URLs.
    for cmd in (["xdg-settings", "get", "default-web-browser"],
                ["xdg-mime", "query", "default", "x-scheme-handler/http"]):
        try:
            entry = subprocess.check_output(cmd, env=env, text=True, timeout=3,
                                            stderr=subprocess.DEVNULL).strip()
            if entry and Path(entry).name == entry and entry.endswith(".desktop"):
                return entry
        except (OSError, subprocess.SubprocessError):
            continue
    return ""


def linux_engine(env):
    entry = default_desktop(env)
    engines = {"chromium": ("chromium", "chromium-browser"), "firefox": ("firefox", "firefox-esr"),
               "firefox-esr": ("firefox-esr", "firefox"), "chrome": ("google-chrome", "google-chrome-stable"),
               "brave": ("brave-browser", "brave"), "vivaldi": ("vivaldi-stable", "vivaldi"),
               "edge": ("microsoft-edge", "microsoft-edge-stable"), "epiphany": ("gjs",)}
    identity = entry.lower()
    family = next((key for key in ("firefox-esr", "chromium", "firefox", "brave", "vivaldi", "edge",
                                   "epiphany", "chrome") if key in identity), None)
    if family:
        roots = [env.get("XDG_DATA_HOME") or str(Path.home() / ".local/share"),
                 *(env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")]
        if family != "epiphany":
            for root in roots:
                file = Path(root) / "applications" / entry
                if not file.is_file():
                    continue
                section = ""
                for line in file.read_text(encoding="utf-8").splitlines():
                    if line.startswith("["):
                        section = line
                    if section == "[Desktop Entry]" and line.startswith("Exec="):
                        args = shlex.split(line[5:])
                        if args and Path(args[0]).name == "flatpak" and "run" in args:
                            # Place app flags after the Flatpak application ID.
                            args = [a for a in args if a not in {"--file-forwarding", "@@", "@@u"} and not a.startswith("%")]
                            return family, args
                        if args and any(name in Path(args[0]).name.lower() for name in engines[family]) and shutil.which(args[0]):
                            return family, [args[0]]
                        break
        for name in engines[family]:
            if program := shutil.which(name):
                return family, [program]
    for name, family in (("chromium", "chromium"), ("google-chrome", "chrome"), ("firefox-esr", "firefox"),
                         ("firefox", "firefox"), ("gjs", "epiphany")):
        if program := shutil.which(name):
            return family, [program]
    raise OSError("TECd nécessite Chromium, Firefox ou WebKitGTK pour afficher les ateliers.")


def open_linux(url, local, result=None):
    env = system_environment()
    family, command = linux_engine(env)
    firefox = family.startswith("firefox")
    temporary = tempfile.TemporaryDirectory(prefix="fenetre-firefox-", dir=local) if firefox else None
    profile = Path(temporary.name) if temporary else local / ("fenetre-" + family)
    profile.mkdir(mode=0o700, parents=True, exist_ok=True)
    if firefox:
        (profile / "user.js").write_text(
            'user_pref("browser.shell.checkDefaultBrowser", false);\n'
            'user_pref("browser.aboutwelcome.enabled", false);\n'
            'user_pref("dom.allow_scripts_to_close_windows", true);\n', encoding="utf-8")
        args = ["--no-remote", "--profile", str(profile), "--kiosk", url]
    elif family == "epiphany":
        args = [str(Path(__file__).with_name("gtk-window.js")), url]
    else:
        args = ["--class=li.webe.tecd", "--name=TECd", "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--disable-background-networking", "--disable-session-crashed-bubble",
                "--user-data-dir=" + str(profile), "--app=" + url]
    proc = subprocess.Popen([*command, *args], env=env, start_new_session=True)
    if result:
        try:
            for _ in range(900):
                if result.is_file():
                    return
                if proc.poll() is not None:
                    raise OSError("La fenêtre de contrôle TECd a quitté avant la fin du test.")
                time.sleep(.2)
            raise OSError("La fenêtre de contrôle TECd ne répond pas.")
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
    if temporary:
        try:
            proc.wait()
        finally:
            temporary.cleanup()
    return proc


def open_url(url, local, result=None, open_document=None, close_session=None):
    if sys.platform.startswith("linux"):
        return open_linux(url, local, result)
    if result:
        result.with_suffix(".moteur").write_text("Import de la fenêtre native", encoding="utf-8")
    import webview

    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.settings["ALLOW_FILE_URLS"] = False
    window = webview.create_window("TECd", url, width=1100, height=760, min_size=(500, 400),
                                   text_select=True)
    if sys.platform == "darwin":
        from desktop.mac_documents import listen
        listen(window, open_document, close_session)
    if result:
        result.with_suffix(".moteur").write_text("Fenêtre créée, démarrage de la boucle graphique", encoding="utf-8")
        def loaded():
            try:
                details = window.evaluate_js(
                    "JSON.stringify({page:location.hostname+location.pathname.replace(/open.*/, 'open'),"
                    "ready:document.readyState,title:document.title,tiles:document.querySelectorAll('a.tool').length})")
                result.with_suffix(".moteur").write_text(str(details), encoding="utf-8")
            except Exception:
                pass  # A document may already be navigating when the notification arrives.
        window.events.loaded += loaded

    def finish_check():
        for _ in range(500):
            if result.is_file():
                break
            time.sleep(.2)
        if sys.platform == "darwin":
            from PyObjCTools import AppHelper
            AppHelper.callAfter(window.native.performClose_, None)
        else:
            window.destroy()

    webview.start(finish_check if result else None, gui="edgechromium" if sys.platform == "win32" else "cocoa",
                  private_mode=sys.platform == "darwin", storage_path=str(local / "fenetre"))
