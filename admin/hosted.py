"""Adapter for the local PHP gateway on shared hosting."""
import fcntl
import io
import json
import os
from email.message import Message
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from site_admin import AdminHandler, admin_state, atomic_write, open_admin


class HostedRequest(AdminHandler):
    def __init__(self, admin):
        env = os.environ
        self.path = "/admin/?" + env.get("QUERY_STRING", "")
        self.command = env["REQUEST_METHOD"]
        self.server = SimpleNamespace(site_admin=admin)
        self.client_address = ("127.0.0.1", 0)
        self.connection = SimpleNamespace(settimeout=lambda seconds: None)
        self.headers = Message()
        for name, value in {"Host": urlsplit(admin.origin).netloc, "X-Forwarded-Proto": "https",
                            "Cookie": env.get("HTTP_COOKIE", ""), "Origin": env.get("HTTP_ORIGIN", ""),
                            "Content-Type": env.get("CONTENT_TYPE", ""), "Content-Length": env["CONTENT_LENGTH"]}.items():
            self.headers[name] = value
        self.rfile = sys.stdin.buffer
        self.wfile = io.BytesIO()

    def send_response(self, status):
        self.send_header("Status", str(status))

    def send_header(self, name, value):
        self.wfile.write(f"{name}: {value}\r\n".encode("ascii"))

    def end_headers(self):
        self.wfile.write(b"\r\n")


def main():
    os.umask(0o022)
    state = admin_state(ROOT)
    store = state / "web-sessions.json"
    with (state / "sessions.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        admin = open_admin(ROOT, "127.0.0.1")
        if store.exists():
            data = json.loads(store.read_bytes())
            if data["account"] == admin.digest.hex():
                admin.sessions = data["sessions"]
        request = HostedRequest(admin)
        request.serve_admin()
        # Older hosted versions expect this key if an installation is rolled back.
        data = dict(account=admin.digest.hex(), sessions=admin.sessions, failures=[])
        atomic_write(store, json.dumps(data).encode(), 0o600)
    sys.stdout.buffer.write(request.wfile.getvalue())


if __name__ == "__main__":
    main()
