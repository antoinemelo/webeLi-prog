import json
from pathlib import Path
import subprocess
import sys
import threading
from tkinter import TclError, Menu, StringVar, filedialog, messagebox, simpledialog, ttk

import tec_release
from desktop import accounts, system_browser
from site_admin import AdminError


class Cancelled(Exception):
    pass


def ask(window, title, message, secret=False):
    kwargs = {"show":"*"} if secret else {}
    value = simpledialog.askstring(title, message, parent=window.root, **kwargs)
    if value is None:
        raise Cancelled
    return value


def password(window, title):
    first = ask(window, title, "Nouveau mot de passe", True)
    if first != ask(window, title, "Confirmer le mot de passe", True):
        raise ValueError("Les deux mots de passe diffèrent.")
    return first


def choose_key(window):
    filename = filedialog.askopenfilename(parent=window.root, title="Clé privée de secours")
    if not filename:
        raise Cancelled
    return Path(filename)


def display_value(window, title, label, value):
    simpledialog.askstring(title, label, initialvalue=value, parent=window.root)


def create_key(window):
    filename = filedialog.asksaveasfilename(parent=window.root, title="Conserver la clé privée", initialfile="secours-tec.pem")
    if filename:
        key = accounts.make_recovery_key(Path(filename), password(window, "Protéger la clé privée"))
        display_value(window, "Clé de secours", "Clé publique à copier lors de la configuration des postes", key)


def configure(window):
    current = window.runtime.server.site_admin
    if current:
        current.verify_password(ask(window, "Configurer ce poste", "Mot de passe Admin actuel", True))
    folder = filedialog.askdirectory(parent=window.root, title="Dossier des comptes de postes", initialdir=window.runtime.policies)
    if folder:
        folder = Path(folder)
        policy = accounts.account_path(folder)
        if not policy.exists():
            public = ask(window, "Secours de l’établissement", "Clé publique de secours (facultatif)").strip()
            accounts.create_account(policy, password(window, "Compte Admin de ce poste"), public or None)
        window.runtime.set_policy_folder(folder)
        window.remember("policies", str(folder))
        window.open(admin=True)


def recover(window):
    admin = window.runtime.server.site_admin
    if not admin:
        raise ValueError("Sélectionnez le dossier des comptes de postes.")
    challenge = admin.begin_recovery()
    display_value(window, "Récupérer le compte Admin", "Défi à transmettre au responsable", challenge)
    response = ask(window, "Récupérer le compte Admin", "Réponse signée du responsable").strip()
    admin.finish_recovery(challenge, response, password(window, "Compte Admin du poste"))
    messagebox.showinfo("TECd", "Mot de passe modifié. Reconnectez-vous.", parent=window.root)


def respond(window):
    challenge = ask(window, "Autoriser une récupération", "Défi transmis par le poste").strip()
    key = choose_key(window)
    response = accounts.sign_challenge(key, ask(window, "Clé privée", "Mot de passe de la clé", True), challenge)
    display_value(window, "Réponse de secours", "Réponse à transmettre au poste", response)


class SettingsWindow:
    def __init__(self, root, runtime, origin, settings, receipt):
        self.root, self.runtime, self.origin, self.settings = root, runtime, origin, settings
        self.receipt = receipt
        self.message = StringVar(root)
        root.title("Réglages avancés · TECd")
        root.resizable(True, False)
        root.protocol("WM_DELETE_WINDOW", self.close)
        menu = Menu(root)
        admin = Menu(menu, tearoff=False)
        for label, callback in (("Connexion", lambda: self.open(True)), ("Configurer ce poste…", lambda: configure(self)),
                                ("Récupérer le compte…", lambda: recover(self)), ("Créer une clé de secours…", lambda: create_key(self)),
                                ("Répondre à un défi…", lambda: respond(self))):
            admin.add_command(label=label, command=lambda f=callback: self.guard(f))
        menu.add_cascade(label="Administration", menu=admin)
        root.configure(menu=menu)
        body = ttk.Frame(root, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="TECd", font=("TkDefaultFont", 20, "bold")).pack(anchor="w")
        ttk.Label(body, text=str(runtime.workspace.folder), wraplength=500).pack(anchor="w", pady=(6,10))
        actions = ttk.Frame(body)
        actions.pack(anchor="w")
        ttk.Button(actions, text="Ouvrir les ateliers", command=self.open).pack(side="left")
        ttk.Button(actions, text="Dossier des travaux…", command=self.choose_workspace).pack(side="left", padx=8)
        ttk.Button(actions, text="Quitter", command=self.close).pack(side="left")
        ttk.Label(body, textvariable=self.message, wraplength=500).pack(anchor="w", pady=(10,0))
        root.after(500, self.poll)

    def guard(self, callback):
        try:
            callback()
        except Cancelled:
            pass
        except (AdminError, OSError, ValueError, KeyError, TclError) as exc:
            messagebox.showerror("TECd", str(exc), parent=self.root)

    def open(self, admin=False):
        url = self.runtime.invitation(admin)
        if self.receipt:
            tec_release.write(self.receipt, url.encode(), 0o600)
            return
        def launch():
            try:
                if sys.platform.startswith("linux"):
                    system_browser.open_url(url, self.runtime.local)
                else:
                    command = [sys.executable]
                    if not getattr(sys, "frozen", False):
                        command.extend(["-m", "desktop.app"])
                    subprocess.Popen([*command, "--fenetre", url])
            except (OSError, subprocess.SubprocessError) as exc:
                self.launch_error = str(exc)
        self.launch_error = ""
        threading.Thread(target=launch, daemon=True).start()

    def remember(self, key, value):
        self.settings[key] = value
        tec_release.write(self.runtime.local / "preferences.json", json.dumps(self.settings).encode(), 0o600)

    def choose_workspace(self):
        chosen = filedialog.askdirectory(parent=self.root, initialdir=self.runtime.workspace.folder, title="Dossier personnel des travaux")
        if chosen:
            path = Path(chosen).resolve()
            self.remember("workspace", "TEC-Données" if path == self.origin / "TEC-Données" else str(path))
            messagebox.showinfo("TECd", "Ce dossier sera ouvert au prochain lancement.", parent=self.root)

    def poll(self):
        self.message.set(self.runtime.last_error or getattr(self, "launch_error", "") or
                         "Fermez les ateliers dans votre navigateur avant de quitter TECd.")
        self.root.after(500, self.poll)

    def close(self):
        try:
            self.runtime.persist()
        except (ValueError, OSError) as exc:
            if not messagebox.askyesno("Travaux non synchronisés", f"{exc}\nQuitter malgré cette erreur ?", parent=self.root):
                self.root.after(500, self.poll)
                return
        self.root.quit()
