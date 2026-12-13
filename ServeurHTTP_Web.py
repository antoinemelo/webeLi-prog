#!/usr/bin/env python3
"""Serveur local des six ateliers TEC, utilisable depuis un lanceur graphique."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import socket
import sys
from urllib.parse import unquote, urlsplit, urlunsplit

from python_bridge import BRIDGE_PATH, PythonBridge, PythonBridgeHandler
from site_admin import AdminHandler, open_admin


HOST = "127.0.0.1"
PORT = 8000
ROOT_DIR = Path(__file__).resolve().parent
CACHE_SECONDS = 60
PHP_SUFFIXES = {".php", ".phtml", ".php3", ".php4", ".php5", ".phps"}


def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return HOST


class WorkshopServer(ThreadingHTTPServer):
    # Editors load scripts, fonts and the runtime in parallel at startup.
    request_queue_size = 64


class StaticHandler(AdminHandler, PythonBridgeHandler, SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".wasm": "application/wasm",
        ".svg": "image/svg+xml",
        ".woff": "font/woff",
        ".woff2": "font/woff2",
    }

    def __init__(self, *args, directory=ROOT_DIR, **kwargs):
        super().__init__(*args, directory=directory, **kwargs)

    def translate_path(self, path):
        root = Path(self.directory)
        requested = Path(unquote(urlsplit(path).path).lstrip("/"))
        candidate = (root / requested).resolve()
        if not candidate.is_relative_to(root):
            raise PermissionError
        for name in (requested, candidate.relative_to(root)):
            if name.suffix.lower() in PHP_SUFFIXES or any(part.startswith(".") for part in name.parts):
                raise PermissionError
        return str(candidate)

    def send_head(self):
        parsed = urlsplit(self.path)
        if parsed.path.endswith("/"):
            self.path = urlunsplit(parsed._replace(path=parsed.path + "index.html"))
        try:
            return super().send_head()
        except (ValueError, PermissionError, RuntimeError):
            self.send_error(403)
            return None

    def list_directory(self, path):
        self.send_error(404)
        return None

    def do_GET(self):
        if self.is_admin_path():
            return self.serve_admin()
        return super().do_GET()

    def end_headers(self):
        path = urlsplit(self.path).path
        if path.startswith(("/labs/python/", "/assets/aide/")):
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        cache = getattr(getattr(self, "server", None), "cache_seconds", CACHE_SECONDS)
        if self.is_admin_path() or path.startswith(BRIDGE_PATH) or cache <= 0:
            self.send_header("Cache-Control", "no-store, max-age=0")
        else:
            self.send_header("Cache-Control", f"public, max-age={cache}")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin" if self.is_admin_path() else "no-referrer")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        super().end_headers()


def create_server(host=HOST, port=PORT, *, root=ROOT_DIR, admin=None, cache_seconds=CACHE_SECONDS, handler=StaticHandler):
    """Construit une instance indépendante. Le lanceur contrôle son cycle de vie."""
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    server = WorkshopServer((host, port), partial(handler, directory=root))
    server.site_root = root
    server.site_admin = admin
    server.python_bridge = PythonBridge()
    server.cache_seconds = max(0, cache_seconds)
    return server


def argument_parser(default_host=HOST):
    parser = argparse.ArgumentParser(description="Serveur local TEC")
    parser.add_argument("--host", default=default_host, help="Adresse d’écoute")
    parser.add_argument("--port", type=int, default=PORT, help="Port HTTP")
    parser.add_argument("--racine", type=Path, default=ROOT_DIR, help="Dossier du site TEC")
    parser.add_argument("--cache-secondes", type=int, default=CACHE_SECONDS, help="Durée du cache (0 pour désactiver)")
    parser.add_argument("--admin", action="store_true", help="Activer le compte administrateur de cette instance")
    return parser


def parse_args(argv=None):
    return argument_parser().parse_args(argv)


def serve(args):
    try:
        root = args.racine.resolve(strict=True)
        admin = open_admin(root, args.host) if args.admin else None
        server = create_server(args.host, args.port, root=root, admin=admin, cache_seconds=args.cache_secondes)
    except (ValueError, OSError, KeyError) as exc:
        print(f"Démarrage de TEC impossible : {exc}", file=sys.stderr)
        return 1
    with server:
        server.can_restart = True
        address = get_local_ip() if args.host == "0.0.0.0" else args.host
        print(f"TEC · {root}\nhttp://{address}:{server.server_port}/\nArrêt avec Ctrl+C", flush=True)
        if admin:
            print("Administration activée pour cette instance.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    if getattr(server, "restart_requested", False):
        os.execv(sys.executable, [sys.executable, *sys.argv])
    return 0


def main(argv=None):
    return serve(parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
