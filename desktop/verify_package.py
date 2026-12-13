"""Teste l’archive décompressée dans deux sessions élèves avec le réseau de TEC coupé."""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop.accounts import account_path, create_account


def verify(program):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        policies = base / "comptes"
        policies.mkdir()
        password = secrets.token_urlsafe(18)
        create_account(account_path(policies), password)
        for turn in (1, 2):
            data = base / f"Élève {turn}" / "TEC-Données"
            if turn == 2:
                shutil.copytree(base / "Élève 1" / "TEC-Données", data)
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            address = f"127.0.0.1:{port}"
            env = dict(os.environ, TEC_SESSION_DIR=str(base / f"session {turn}"), TEC_TEST_CDP="http://"+address,
                       QTWEBENGINE_REMOTE_DEBUGGING=address, TEC_EXPECT_RESTORE=str(turn == 2))
            proc = subprocess.Popen([str(program), "--donnees", str(data), "--postes", str(base / "comptes")], env=env)
            try:
                subprocess.run(["node", str(Path(__file__).with_name("check-window.cjs"))], env=dict(env, TEC_TEST_PASSWORD=password), check=True, timeout=300)
                if proc.wait(timeout=20) != 0:
                    raise RuntimeError("La fenêtre TECd a quitté avec une erreur.")
                record = json.loads((data / "travaux.tec.json").read_bytes())
                if record["storage"].get("tec-smoke") != "travail local de l’élève":
                    raise RuntimeError("Travaux absents du dossier personnel")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("program", type=Path)
    verify(parser.parse_args().program.resolve())
