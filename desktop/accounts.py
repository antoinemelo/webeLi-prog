"""Identité administrative du poste et récupération hors ligne par établissement."""
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from site_admin import AdminError, MIN_PASSWORD_LENGTH, SiteAdmin, password_hash
import tec_release


def machine():
    return platform.node().casefold()


def account_path(directory):
    return Path(directory) / (hashlib.sha256(machine().encode()).hexdigest()[:24] + ".json")


def verifier(password):
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Le mot de passe doit comporter au moins {MIN_PASSWORD_LENGTH} caractères.")
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "hash": password_hash(password, salt).hex()}


def create_account(path, password, public=None):
    if public:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public))
    record = dict(verifier(password), machine=machine(), recovery=public)
    # Exclusive creation preserves an existing administrator.
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        json.dump(record, out)


def make_recovery_key(path, password):
    if len(password) < 12:
        raise ValueError("Choisissez au moins 12 caractères pour la clé de secours.")
    key = Ed25519PrivateKey.generate()
    content = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.BestAvailableEncryption(password.encode()))
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as out:
        out.write(content)
    return public_hex(key)


def public_hex(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def sign_challenge(path, password, challenge):
    if not challenge.startswith("TEC-RESET-1/") or len(challenge) > 700:
        raise ValueError("Défi TEC invalide.")
    key = serialization.load_pem_private_key(path.read_bytes(), password.encode())
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Clé de récupération TEC attendue.")
    return base64.b64encode(key.sign(challenge.encode())).decode()


class DesktopAdmin(SiteAdmin):
    def __init__(self, root, state, policy):
        self.policy = policy
        self.challenge = None
        super().__init__(root, state)

    def refresh_account(self):
        record = json.loads(self.policy.read_bytes())
        if record["machine"] != machine():
            raise ValueError("Ce compte est configuré pour un autre poste.")
        digest = bytes.fromhex(record["hash"])
        if digest != self.digest:
            self.salt, self.digest = bytes.fromhex(record["salt"]), digest
            self.sessions.clear()
            self.challenge = None
        return record

    def replace_password(self, record, password):
        record.update(verifier(password))
        tec_release.write(self.policy, json.dumps(record).encode(), self.policy.stat().st_mode & 0o777)
        self.refresh_account()

    def change_password(self, token, current, new, confirmation):
        with self.lock:
            if not self.session(token):
                raise AdminError(403, "Reconnectez-vous.")
            self.verify_password(current)
            if new != confirmation or new == current:
                raise AdminError(400, "Choisissez et confirmez un nouveau mot de passe.")
            self.replace_password(self.refresh_account(), new)

    def begin_recovery(self):
        with self.lock:
            record = self.refresh_account()
            if not record.get("recovery"):
                raise ValueError("Aucune clé de secours configurée pour ce poste.")
            challenge = f"TEC-RESET-1/{machine()}/{self.digest.hex()}/{secrets.token_hex(24)}"
            self.challenge = (challenge, time.monotonic() + 600)
            return challenge

    def finish_recovery(self, challenge, signature, new):
        with self.lock:
            record = self.refresh_account()
            current = self.challenge
            if not current or time.monotonic() > current[1] or challenge != current[0]:
                raise ValueError("Défi expiré. Demandez un nouveau défi.")
            key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(record["recovery"]))
            try:
                key.verify(base64.b64decode(signature, validate=True), challenge.encode())
            except InvalidSignature as exc:
                raise ValueError("Réponse de secours incorrecte.") from exc
            self.replace_password(record, new)
