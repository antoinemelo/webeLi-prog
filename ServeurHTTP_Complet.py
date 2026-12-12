#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse
from pathlib import Path
import argparse
import mimetypes
import os
import sys
import time
import socket
import threading
import shutil
import subprocess
import tempfile
from site_admin import AdminHandler, open_admin
from python_bridge import BRIDGE_PATH, PythonBridge, PythonBridgeHandler


# =========================
# CONFIG
# =========================
HOST = "0.0.0.0"
PORT = 8000
ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_INDEX = "index.html"
CACHE_SECONDS = 60


# =========================
# MIME TYPES
# =========================
EXTRA_MIME = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".svg": "image/svg+xml",
    ".json": "application/json; charset=utf-8",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}
for ext, ctype in EXTRA_MIME.items():
    mimetypes.add_type(ctype, ext, strict=False)


# =========================
# IP AUTO-DETECTION
# =========================
def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


# =========================
# CONNECTION COUNTER
# =========================
active_connections = 0
counter_lock = threading.Lock()

def inc_connections():
    global active_connections
    with counter_lock:
        active_connections += 1
        return active_connections

def dec_connections():
    global active_connections
    with counter_lock:
        active_connections -= 1
        return active_connections


# =========================
# HANDLER
# =========================
class StaticHandler(AdminHandler, PythonBridgeHandler, SimpleHTTPRequestHandler):
    server_version = "StaticSchoolHTTP/1.2"
    cache_seconds = CACHE_SECONDS

    def setup(self):
        super().setup()
        current = inc_connections()
        print(f"🔵 +1 connexion | {current} sont actuellement actives")

    def finish(self):
        try:
            super().finish()
        finally:
            current = dec_connections()
            print(f"⚪ Connexion -1  | Actives : {current}")

    def translate_path(self, path):
        parsed = urlparse(path)
        clean = unquote(parsed.path).lstrip("/")
        candidate = (ROOT_DIR / clean).resolve()

        if any(part.startswith(".") for part in Path(clean).parts) or candidate.suffix.lower() == ".php":
            return str(ROOT_DIR / "__forbidden__")
        root = str(ROOT_DIR)
        cand = str(candidate)
        if cand != root and not cand.startswith(root + os.sep):
            return str(ROOT_DIR / "__forbidden__")

        return str(candidate)

    def do_GET(self):
        if self.is_admin_path():
            return self.serve_admin()
        if Path(unquote(urlparse(self.path).path)).suffix.lower() in {".php", ".phtml", ".php3", ".php4", ".php5", ".phps"}:
            self.send_error(403, "PHP necessite le mode --php")
            return
        parsed = urlparse(self.path)
        url_path = unquote(parsed.path)

        if url_path.endswith("/"):
            self.path = url_path + DEFAULT_INDEX
        else:
            fs_path = Path(self.translate_path(self.path))
            if fs_path.exists() and fs_path.is_dir():
                self.send_response(301)
                self.send_header("Location", url_path + "/")
                self.end_headers()
                return

        super().do_GET()

    def do_HEAD(self):
        if Path(unquote(urlparse(self.path).path)).suffix.lower() in {".php", ".phtml", ".php3", ".php4", ".php5", ".phps"}:
            self.send_error(403, "PHP necessite le mode --php")
            return
        super().do_HEAD()

    def end_headers(self):
        # Shared memory lets the Python Worker read live files and request input
        # without blocking the page. The glossary iframe needs the same policy.
        path = urlparse(self.path).path
        if path.startswith(("/labs/python/", "/assets/aide/")):
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        if self.is_admin_path() or path.startswith(BRIDGE_PATH) or self.cache_seconds <= 0:
            self.send_header("Cache-Control", "no-store, max-age=0")
        else:
            self.send_header("Cache-Control", f"public, max-age={self.cache_seconds}")

        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin" if self.is_admin_path() else "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        super().end_headers()

    def log_message(self, fmt, *args):
        ts = time.strftime("%H:%M:%S")
        sys.stderr.write(f"[{ts}] {self.client_address[0]} {fmt % args}\n")


# =========================
# MAIN
# =========================
def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Serveur statique InformaticLi")
    parser.add_argument("--host", default=HOST, help="Adresse d'ecoute")
    parser.add_argument("--port", type=int, default=PORT, help="Port HTTP")
    parser.add_argument(
        "--cache-secondes",
        type=int,
        default=CACHE_SECONDS,
        help="Duree du cache navigateur (0 pour desactiver)",
    )
    parser.add_argument("--php", action="store_true", help="Executer PHP avec son serveur integre (PHP doit etre installe)")
    parser.add_argument("--admin", action="store_true", help="Activer le compte admin pour les mises à jour de cette instance")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    os.chdir(ROOT_DIR)
    ip = get_local_ip() if args.host == "0.0.0.0" else args.host

    if args.php and args.admin:
        print("L’administration utilise le serveur Python. Relancez sans --php.", file=sys.stderr)
        return 1

    if args.php:
        php = shutil.which("php")
        if not php:
            print("Erreur : PHP est introuvable. Installez PHP et ajoutez-le au PATH.", file=sys.stderr)
            return 1
        # The router controls headers while PHP handles PHP execution and static files.
        router = r'''<?php
$path = parse_url($_SERVER["REQUEST_URI"], PHP_URL_PATH);
if (str_starts_with($path, "/labs/python/") || str_starts_with($path, "/assets/aide/")) {
    header("Cross-Origin-Opener-Policy: same-origin");
    header("Cross-Origin-Embedder-Policy: require-corp");
}
header("X-Content-Type-Options: nosniff");
header("Referrer-Policy: no-referrer");
header("Permissions-Policy: camera=(), microphone=(), geolocation=()");
return false;
'''
        print("\n========= Serveur WEB + PHP =========", flush=True)
        print(f"Racine  : {ROOT_DIR}\nLocal   : http://127.0.0.1:{args.port}/\nReseau  : http://{ip}:{args.port}/\nArret   : CTRL+C\n=====================================", flush=True)
        try:
            with tempfile.TemporaryDirectory(prefix="serveur_router_") as tmp:
                router_path = Path(tmp) / "router.php"
                router_path.write_text(router.replace('str_starts_with($path, "/labs/python/")', 'strpos($path, "/labs/python/") === 0').replace('str_starts_with($path, "/assets/aide/")', 'strpos($path, "/assets/aide/") === 0'), encoding="utf-8")
                return subprocess.call([php, "-S", f"{args.host}:{args.port}", "-t", str(ROOT_DIR), str(router_path)])
        except KeyboardInterrupt:
            print("\nServeur arrete.")
            return 0

    try:
        admin = open_admin(ROOT_DIR, args.host) if args.admin else None
    except (ValueError, OSError, KeyError) as exc:
        print(f"Configuration de l’administration : {exc}", file=sys.stderr)
        return 1
    StaticHandler.cache_seconds = max(0, args.cache_secondes)
    httpd = ThreadingHTTPServer((args.host, args.port), StaticHandler)
    httpd.python_bridge = PythonBridge()
    httpd.site_admin = admin
    httpd.can_restart = True
    if admin:
        admin_address = admin.origin or f"http://127.0.0.1:{args.port}"
        print(f"Administration activée pour {admin_address} (rubrique Administration).", flush=True)

    print("\n========= Serveur WEB ============")
    print(f"Racine  : {ROOT_DIR}")
    print(f"Reseau  : http://{ip}:{args.port}/")
    print("Arrêt   : CTRL+C")
    print("===================================\n")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        print("\nServeur arrêté.")
    if getattr(httpd, "restart_requested", False):
        os.execv(sys.executable, [sys.executable, *sys.argv])


if __name__ == "__main__":
    sys.exit(main())
