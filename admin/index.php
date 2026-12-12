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
if (isset($_GET['feed']) && in_array($method, ['GET', 'HEAD'], true)) {
    $folder = $instance['state'] . '/distribution/';
    if ($_GET['feed'] === 'diagnostics') {
        $path = dirname(__DIR__) . '/assets/aide/diagnostics.json';
        if (!is_file($path)) { http_response_code(404); exit; }
        header('Content-Type: application/json; charset=utf-8');
        if ($method === 'GET') readfile($path);
        exit;
    }
    if (in_array($_GET['feed'], ['versions', 'lexicon'], true)) {
        try {
            $db = new PDO('sqlite:' . dirname(__DIR__) . '/assets/aide/aide.db', null, null,
                [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_DEFAULT_FETCH_MODE => PDO::FETCH_ASSOC]);
            $db->exec('PRAGMA query_only=ON');
            $db->beginTransaction();
            if ($_GET['feed'] === 'versions') {
                $lexicon = (int)$db->query('PRAGMA user_version')->fetchColumn();
                $errors = json_decode(file_get_contents(dirname(__DIR__) . '/assets/aide/diagnostics.json'), true, 16, JSON_THROW_ON_ERROR);
                $db->commit();
                header('Content-Type: application/json; charset=utf-8');
                if ($method === 'GET') echo json_encode(['lexicon' => $lexicon, 'diagnostics' => $errors['version']], JSON_THROW_ON_ERROR);
                exit;
            }
            $tables = [];
            foreach (['LANGUES', 'THEMES', 'CHAPITRES', 'SOUS_CHAPITRES', 'TERMES'] as $name) {
                $tables[$name] = $db->query("SELECT * FROM $name ORDER BY id")->fetchAll();
            }
            $version = (int)$db->query('PRAGMA user_version')->fetchColumn();
            $db->commit();
            header('Content-Type: application/json; charset=utf-8');
            if ($method === 'GET') echo json_encode(['version' => $version, 'tables' => $tables], JSON_THROW_ON_ERROR);
        } catch (Throwable $error) { http_response_code(503); }
        exit;
    }
    $revision = $_GET['revision'] ?? '';
    if ($_GET['feed'] === 'release') {
        $path = $folder . 'release.json';
        header('Content-Type: application/json');
    } elseif ($_GET['feed'] === 'package' && is_string($revision) && preg_match('/^[a-f0-9]{64}$/D', $revision)) {
        $path = $folder . $revision . '.zip';
        header('Content-Type: application/zip');
    } else { http_response_code(404); exit; }
    if (!is_file($path)) { http_response_code(404); exit; }
    header('Content-Length: ' . filesize($path));
    if ($method === 'GET') readfile($path);
    exit;
}
if (($_GET['contact'] ?? '') === '1') {
    handleContact($instance, $method);
    exit;
}
if (!in_array($method, ['GET', 'HEAD', 'POST'], true)) {
    http_response_code(405);
    exit;
}
$limit = 6 * 1024 * 1024 + 4096;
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
// Pass the form body to the fixed Python entry point.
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
    } elseif (in_array($name, ['Location', 'Set-Cookie', 'Content-Type', 'Content-Disposition', 'Content-Security-Policy'], true)) {
        header($header);
    }
}
if ($method !== 'HEAD') {
    echo $body;
}

function contactResponse(int $status, array $result = []): void {
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($result);
}

function reserveContactSlot(string $state, string $address): bool {
    $db = new PDO('sqlite:' . $state . '/contact-limits.sqlite', null, null, [
        PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION, PDO::ATTR_TIMEOUT => 3,
    ]);
    $db->exec('CREATE TABLE IF NOT EXISTS attempts (client TEXT NOT NULL, sent INTEGER NOT NULL)');
    $db->exec('BEGIN IMMEDIATE');
    $now = time();
    $client = hash('sha256', $address);
    $db->prepare('DELETE FROM attempts WHERE sent <= ?')->execute([$now - 3600]);
    $count = $db->prepare('SELECT COUNT(*), COUNT(CASE WHEN client = ? THEN 1 END) FROM attempts');
    $count->execute([$client]);
    [$total, $perClient] = $count->fetch(PDO::FETCH_NUM);
    $count->closeCursor();
    $allowed = $total < 40 && $perClient < 4;
    if ($allowed) {
        $db->prepare('INSERT INTO attempts (client, sent) VALUES (?, ?)')->execute([$client, $now]);
    }
    $db->exec('COMMIT');
    return $allowed;
}

function handleContact(array $instance, string $method): void {
    // The mailbox and counters are private to the hosting instance.
    $mailbox = __DIR__ . '/.env.contact.php';
    $recipient = is_file($mailbox) ? require $mailbox : null;
    if (!is_string($recipient) || !filter_var($recipient, FILTER_VALIDATE_EMAIL) || !is_callable('mail') ||
        !class_exists('PDO') || !in_array('sqlite', PDO::getAvailableDrivers(), true)) {
        contactResponse(503);
        return;
    }
    if ($method === 'GET') {
        contactResponse(200, ['available' => true]);
        return;
    }
    if ($method !== 'POST') {
        header('Allow: GET, POST');
        contactResponse(405);
        return;
    }
    if (($_SERVER['HTTP_ORIGIN'] ?? '') !== $instance['origin']) {
        contactResponse(403);
        return;
    }
    if (strtolower(trim(explode(';', $_SERVER['CONTENT_TYPE'] ?? '')[0])) !== 'application/json') {
        contactResponse(415);
        return;
    }
    $raw = file_get_contents('php://input', false, null, 0, 32769);
    if ($raw === false || strlen($raw) > 32768) {
        contactResponse(413);
        return;
    }
    $form = json_decode($raw, true, 4);
    $reply = $form['reply'] ?? null;
    $message = $form['message'] ?? null;
    if (!is_array($form) || array_diff(array_keys($form), ['reply', 'message', 'website']) ||
        ($form['website'] ?? null) !== '' || !is_string($reply) || strlen($reply) > 254 ||
        preg_match('/[\x00-\x20\x7f]/', $reply) || !filter_var($reply, FILTER_VALIDATE_EMAIL) ||
        !is_string($message) || trim($message) === '' || !preg_match('/\A.{1,4000}\z/us', $message) ||
        preg_match('/[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]/', $message)) {
        contactResponse(422);
        return;
    }
    try {
        if (!reserveContactSlot($instance['state'], $_SERVER['REMOTE_ADDR'] ?? '')) {
            header('Retry-After: 3600');
            contactResponse(429);
            return;
        }
        $headers = [
            'From' => 'TEC <noreply@webe.li>', 'Reply-To' => $reply,
            'MIME-Version' => '1.0', 'Content-Type' => 'text/plain; charset=UTF-8',
            'Content-Transfer-Encoding' => 'base64',
        ];
        $accepted = mail($recipient, 'Contact TEC', chunk_split(base64_encode($message)), $headers);
        contactResponse($accepted ? 202 : 503, ['accepted' => $accepted]);
    } catch (Throwable $error) {
        contactResponse(503);
    }
}
