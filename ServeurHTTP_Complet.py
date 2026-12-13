#!/usr/bin/env python3
"""Lanceur réseau de TEC, avec exécution PHP en option."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from ServeurHTTP_Web import argument_parser, serve

HOST = "0.0.0.0"
PHP_ROUTER = r'''<?php
$url = parse_url($_SERVER["REQUEST_URI"]);
$path = rawurldecode($url["path"] ?? "/");
if (strpos($path, "\\") !== false || strpos($path, "\0") !== false || preg_match('~(?:^|/)\.[^/]*~', $path)) {
    http_response_code(403);
    return true;
}
if (!preg_match('~^/(?:labs/python|assets/aide)(?:/|$)~', $path)) {
    return false;
}

// PHP's built-in server discards router headers when it serves a static file.
$root = realpath($_SERVER["DOCUMENT_ROOT"]);
$file = realpath($root . $path);
if ($file !== false && is_dir($file)) {
    if (substr($path, -1) !== "/") {
        $query = isset($url["query"]) ? "?" . $url["query"] : "";
        header("Location: " . $url["path"] . "/" . $query, true, 301);
        return true;
    }
    $file = realpath($file . DIRECTORY_SEPARATOR . "index.html");
}
$types = ["html" => "text/html; charset=utf-8", "py" => "text/plain; charset=utf-8",
          "js" => "application/javascript", "css" => "text/css", "json" => "application/json",
          "db" => "application/octet-stream"];
$type = $file ? ($types[strtolower(pathinfo($file, PATHINFO_EXTENSION))] ?? null) : null;
if (!$type || !is_file($file) || strpos($file, $root . DIRECTORY_SEPARATOR) !== 0) {
    http_response_code(404);
    return true;
}
header("Cross-Origin-Opener-Policy: same-origin");
header("Cross-Origin-Embedder-Policy: require-corp");
header("X-Content-Type-Options: nosniff");
header("Content-Type: " . $type);
header("Content-Length: " . filesize($file));
if ($_SERVER["REQUEST_METHOD"] !== "HEAD") {
    readfile($file);
}
return true;
'''


def parse_args(argv=None):
    parser = argument_parser(HOST)
    parser.add_argument("--php", action="store_true", help="Utiliser le serveur intégré de PHP")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    if not args.php:
        return serve(args)
    if args.admin:
        print("L’administration locale utilise le serveur Python. Relancez sans --php.", file=sys.stderr)
        return 1
    php = shutil.which("php")
    if not php:
        print("PHP est introuvable. Ajoutez-le au PATH.", file=sys.stderr)
        return 1
    try:
        root = args.racine.resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="tec-php-") as tmp:
            router = Path(tmp) / "router.php"
            router.write_text(PHP_ROUTER, encoding="utf-8")
            return subprocess.call([php, "-S", f"{args.host}:{args.port}", "-t", str(root), str(router)], cwd=root)
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"Démarrage de PHP impossible : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
