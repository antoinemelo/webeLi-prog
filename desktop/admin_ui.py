from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QInputDialog, QLineEdit, QMessageBox

from desktop import accounts


class Cancelled(Exception):
    pass


def ask(window, title, message, secret=False, value=""):
    mode = QLineEdit.EchoMode.Password if secret else QLineEdit.EchoMode.Normal
    result, ok = QInputDialog.getText(window, title, message, mode, value)
    if not ok:
        raise Cancelled
    return result


def password(window, title):
    first = ask(window, title, "Nouveau mot de passe", True)
    if first != ask(window, title, "Confirmer le mot de passe", True):
        raise ValueError("Les deux mots de passe diffèrent.")
    return first


def choose_key(window):
    filename, _ = QFileDialog.getOpenFileName(window, "Clé privée de secours")
    if not filename:
        raise Cancelled
    return Path(filename)


def create_key(window):
    filename, _ = QFileDialog.getSaveFileName(window, "Conserver la clé privée sur votre appareil", "secours-tec.pem")
    if not filename:
        return
    public = accounts.make_recovery_key(Path(filename), password(window, "Protéger la clé privée"))
    QInputDialog.getText(window, "Clé de secours créée", "Clé publique à fournir lors de la configuration des postes",
                         QLineEdit.EchoMode.Normal, public)


def configure(window):
    current = window.runtime.server.site_admin
    if current is not None:
        current.verify_password(ask(window, "Configurer ce poste", "Mot de passe Admin actuel", True))
    folder = QFileDialog.getExistingDirectory(window, "Dossier des comptes de postes de l’établissement",
                                               str(window.runtime.policies))
    if not folder:
        return
    folder = Path(folder)
    policy = accounts.account_path(folder)
    if not policy.exists():
        public = ask(window, "Secours de l’établissement", "Clé publique de secours (facultatif)").strip()
        accounts.create_account(policy, password(window, "Compte Admin de ce poste"), public or None)
    window.runtime.set_policy_folder(folder)
    window.open_admin()


def recover(window):
    admin = window.runtime.server.site_admin
    if not admin:
        raise ValueError("Sélectionnez le dossier des comptes de postes.")
    challenge = admin.begin_recovery()
    QInputDialog.getText(window, "Récupérer le compte Admin", "Transmettez ce défi au responsable (valable 10 minutes)",
                         QLineEdit.EchoMode.Normal, challenge)
    response = ask(window, "Récupérer le compte Admin", "Réponse signée du responsable").strip()
    admin.finish_recovery(challenge, response, password(window, "Compte Admin du poste"))
    QMessageBox.information(window, "TEC", "Mot de passe modifié. Reconnectez-vous.")


def respond(window):
    challenge = ask(window, "Autoriser une récupération", "Défi transmis par le poste").strip()
    key = choose_key(window)
    response = accounts.sign_challenge(key, ask(window, "Clé privée", "Mot de passe de la clé", True), challenge)
    QInputDialog.getText(window, "Réponse de secours", "Réponse à transmettre au poste",
                         QLineEdit.EchoMode.Normal, response)
