"""Ouvre le navigateur associé à HTTP par le système, avec son moteur installé."""
import os
import shutil
import subprocess
import sys
import webbrowser


def open_url(url):
    # PyInstaller adjusts the library search path for its own binaries. System
    # browsers and desktop services must resolve their system libraries.
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
        else:
            env.pop("LD_LIBRARY_PATH", None)
    if sys.platform == "win32":
        os.startfile(url)
    elif sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", url], env=env, check=True)
    else:
        # Dispatch the association itself, including user profiles and Flatpak wrappers.
        if shutil.which("gio"):
            subprocess.run(["gio", "open", url], env=env, check=True)
        elif shutil.which("xdg-open"):
            process = subprocess.Popen(["xdg-open", url], env=env, start_new_session=True)
            try:
                if process.wait(timeout=2):
                    raise OSError("Le navigateur par défaut n’a pas pu ouvrir TECd.")
            except subprocess.TimeoutExpired:
                pass  # Some browsers keep the opener running for the entire session.
        elif not webbrowser.open_new(url):
            raise OSError("Choisissez un navigateur par défaut pour ouvrir TECd.")
