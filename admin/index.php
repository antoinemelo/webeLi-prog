<?php
declare(strict_types=1);
// The hosting account supplies the instance path and the canonical HTTPS origin.
$config = __DIR__ . '/instance.php';
header('Cache-Control: no-store');
header('Referrer-Policy: same-origin');
header('X-Content-Type-Options: nosniff');
if (!is_file($config)) {
    readfile(__DIR__ . '/index.html');
    exit;
}
$instance = require $config;
if (($_SERVER['HTTPS'] ?? '') !== 'on' || 'https://' . ($_SERVER['HTTP_HOST'] ?? '') !== $instance['origin']) {
    http_response_code(403);
    exit('Utilisez l’adresse HTTPS configurée pour cette instance.');
}
$method = $_SERVER['REQUEST_METHOD'];
if (!in_array($method, ['GET', 'HEAD', 'POST'], true)) {
    http_response_code(405);
    exit;
}
$limit = 3 * 1024 * 1024 + 4096;
$input = file_get_contents('php://input', false, null, 0, $limit + 1);
if ($input === false || strlen($input) > $limit) {
    http_response_code(413);
    exit;
}
$env = [
    'PATH' => '/usr/local/bin:/usr/bin:/bin',
    'INFORMATICLI_ADMIN_DIR' => $instance['state'],
    'INFORMATICLI_ADMIN_ORIGIN' => $instance['origin'],
    'REQUEST_METHOD' => $method === 'HEAD' ? 'GET' : $method,
    'QUERY_STRING' => $_SERVER['QUERY_STRING'] ?? '',
    'HTTP_COOKIE' => $_SERVER['HTTP_COOKIE'] ?? '',
    'HTTP_ORIGIN' => $_SERVER['HTTP_ORIGIN'] ?? '',
    'CONTENT_TYPE' => $_SERVER['CONTENT_TYPE'] ?? '',
    'CONTENT_LENGTH' => (string)strlen($input),
    'PYTHONDONTWRITEBYTECODE' => '1',
];
// Fixed program, no shell. A temporary stream also handles large source edits.
$stream = tmpfile();
fwrite($stream, $input);
rewind($stream);
$program = $instance['python'];
$process = proc_open([$program, __DIR__ . '/hosted.py'], [$stream, ['pipe', 'w'], ['file', 'php://stderr', 'a']], $pipes, dirname(__DIR__), $env);
if (!is_resource($process)) {
    http_response_code(503);
    exit('Serveur d’administration indisponible.');
}
$output = stream_get_contents($pipes[1]);
fclose($pipes[1]);
if (proc_close($process) !== 0 || !$output || !str_contains($output, "\r\n\r\n")) {
    http_response_code(503);
    exit('Serveur d’administration indisponible. Vérifiez la configuration de cette instance.');
}
[$headers, $body] = explode("\r\n\r\n", $output, 2);
foreach (explode("\r\n", $headers) as $header) {
    [$name, $value] = explode(':', $header, 2);
    if ($name === 'Status') {
        http_response_code((int)trim($value));
    } elseif (in_array($name, ['Location', 'Set-Cookie', 'Content-Type', 'Content-Security-Policy'], true)) {
        header($header);
    }
}
if ($method !== 'HEAD') {
    echo $body;
}
