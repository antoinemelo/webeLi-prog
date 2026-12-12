"""Exercise the hosted contact endpoint with a local mail capture."""
import json
from http.client import HTTPConnection
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from email import policy
from email.parser import BytesParser

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("php") and shutil.which("cat"), "PHP et un transport de test requis")
class ContactTests(unittest.TestCase):
    def test_mail_delivery_validation_and_shared_quota(self):
        drivers = subprocess.check_output(["php", "-r", "echo implode(',', PDO::getAvailableDrivers());"], text=True)
        if "sqlite" not in drivers.split(","):
            self.skipTest("PDO SQLite requis")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shutil.copyfile(ROOT / "admin/index.php", folder / "index.php")
            (folder / "instance.php").write_text("<?php return ['state'=>__DIR__, 'origin'=>'https://tec.test'];")
            (folder / ".env.contact.php").write_text("<?php return 'team@example.test';")
            # Simulate the TLS terminator and sendmail, without any external delivery.
            (folder / "router.php").write_text("<?php $_SERVER['HTTPS']='on'; require __DIR__.'/index.php';")
            transport = folder / "capture"
            transport.write_text('#!/bin/sh\ncat > "$(dirname "$0")/mail.txt"\n')
            transport.chmod(0o700)
            with subprocess.Popen(["php", "-d", f"sendmail_path={transport}", "-S", "127.0.0.1:0", "router.php"],
                                  cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) as server:
                try:
                    port = int(re.search(r"127\.0\.0\.1:(\d+)", server.stderr.readline()).group(1))

                    def request(payload=None, origin="https://tec.test"):
                        conn = HTTPConnection("127.0.0.1", port, timeout=5)
                        try:
                            headers = {"Host": "tec.test", "Origin": origin, "Content-Type": "application/json"}
                            conn.request("GET" if payload is None else "POST", "/?contact=1",
                                         body=json.dumps(payload) if payload is not None else None, headers=headers)
                            response = conn.getresponse()
                            return response.status, json.loads(response.read())
                        finally:
                            conn.close()

                    form = {"reply": "writer@example.test", "message": "Une question à propos de TEC.", "website": ""}
                    self.assertEqual(request(), (200, {"available": True}))
                    self.assertEqual(request(form, "https://autre.test")[0], 403)
                    for override in ({"reply": "incorrect"}, {"message": ""}, {"message": "a" * 4001},
                                     {"website": "rempli"}, {"to": "unused@example.test"}):
                        self.assertEqual(request(form | override)[0], 422)
                    mail = folder / "mail.txt"
                    self.assertFalse(mail.exists())
                    self.assertEqual(request(form), (202, {"accepted": True}))
                    payload = BytesParser(policy=policy.default).parsebytes(mail.read_bytes())
                    self.assertEqual(str(payload["To"]), "team@example.test")
                    self.assertEqual(str(payload["Reply-To"]), form["reply"])
                    self.assertEqual(payload.get_content(), form["message"])
                    transport.write_text("#!/bin/sh\nexit 1\n")
                    self.assertEqual(request(form), (503, {"accepted": False}))
                    for _ in range(2):
                        self.assertEqual(request(form)[0], 503)
                    self.assertEqual(request(form)[0], 429)
                finally:
                    server.terminate()
