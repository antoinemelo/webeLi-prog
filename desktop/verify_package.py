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


def diagnose_mac(proc, base):
    print(f"Processus TECd {proc.pid}, statut {proc.poll()}", flush=True)
    if proc.poll() is None:
        report = base / "sample.txt"
        subprocess.run(["/usr/bin/sample", str(proc.pid), "1", "-file", str(report)], check=False, timeout=20)
        if report.is_file():
            lines = report.read_text(errors="replace").splitlines()
            first = next((n for n, line in enumerate(lines) if "Call graph:" in line), 0)
            print("\n".join(lines[first:first + 90]), flush=True)
    reports = Path.home() / "Library/Logs/DiagnosticReports"
    for pattern in ("TECd*.ips", "QtWebEngineProcess*.ips"):
        paths = sorted(reports.glob(pattern), key=lambda p: p.stat().st_mtime)
        if paths:
            with paths[-1].open(errors="replace") as stream:
                stream.readline()
                record = json.load(stream)
            print(paths[-1].name, record.get("exception"), record.get("termination"), flush=True)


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
            except (subprocess.SubprocessError, RuntimeError):
                if sys.platform == "darwin":
                    try:
                        diagnose_mac(proc, base)
                    except (OSError, ValueError, subprocess.SubprocessError) as exc:
                        print(f"Diagnostic macOS indisponible : {exc}", flush=True)
                raise
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=20)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("program", type=Path)
    verify(parser.parse_args().program.resolve())
