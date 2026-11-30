from io import BytesIO
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

from review import MailUnavailable
from serve_beta import beta_app, beta_settings, server_options


class BetaTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outbox = []
        self.app = beta_app(Path(tmp.name) / "beta.sqlite3", "beta.example.com",
                            "alice@example.com,bob@example.com",
                            lambda email, code: self.outbox.append((email, code)))

    def request(self, path, *, method="GET", scheme="https", host="beta.example.com",
                data=None, headers=None):
        env = {}
        setup_testing_defaults(env)
        body = urlencode(data or {}).encode()
        env.update(PATH_INFO=path, REQUEST_METHOD=method, HTTP_HOST=host, CONTENT_LENGTH=str(len(body)),
                   CONTENT_TYPE="application/x-www-form-urlencoded", **{"wsgi.url_scheme": scheme,
                   "wsgi.input": BytesIO(body)})
        env.update(headers or {})
        reply = []
        result = b"".join(self.app(env, lambda status, headers: reply.extend([status, headers])))
        return int(reply[0][:3]), dict(reply[1]), result.decode("utf-8")

    def test_beta_configuration_listens_only_on_loopback(self):
        for host in ("", "http://beta.example.com", "beta.example.com:8064", "beta.local", "127.0.0.1"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                beta_settings(host, "alice@example.com")
        self.assertEqual(server_options(8064)["host"], "127.0.0.1")
        self.assertEqual(server_options(8064)["url_scheme"], "https")
        self.assertFalse(self.app.attachments_demo)
        self.assertFalse(self.app.agreement_demo)

    def test_exact_https_origin_and_secure_cookies(self):
        self.assertEqual(self.request("/entrar", host="other.example.com")[0], 400)
        self.assertEqual(self.request("/entrar", scheme="http",
                                      headers={"HTTP_X_FORWARDED_PROTO":"https"})[0], 400)
        status, headers, _ = self.request("/entrar")
        self.assertEqual(status, 200)
        self.assertIn("Secure", headers["Set-Cookie"])
        self.assertIn("no-store", headers["Cache-Control"])

    def test_signup_and_mail_are_limited_to_invited_addresses(self):
        _, headers, html = self.request("/cadastro")
        cookie = headers["Set-Cookie"].split(";", 1)[0]
        csrf = re.search(r'name="csrf" value="([a-f0-9]+)"', html)[1]
        form = dict(csrf=csrf, password="senha de teste longa", name="Alice Teste",
                    profile_kind="freelancer", usage="freelance")
        for address, status in (("observador@example.net", 403), ("alice@example.com", 303)):
            result = self.request("/cadastro", method="POST", data=dict(form, email=address),
                                  headers={"HTTP_COOKIE":cookie})
            self.assertEqual(result[0], status)
        # WSGI keeps both cookie headers; the test's dict retains only the last.
        with self.app.db() as db:
            from auth import start_session
            account = db.execute("SELECT id FROM accounts WHERE email=?", ("alice@example.com",)).fetchone()
            session = "ec_session=" + start_session(db, account["id"], int(self.app.clock()))
        self.assertEqual(self.request("/conta", headers={"HTTP_COOKIE":session})[0], 200)
        self.app.beta_allowlist = frozenset({"bob@example.com"})
        self.assertNotEqual(self.request("/conta", headers={"HTTP_COOKIE":session})[0], 200)
        with self.assertRaises(MailUnavailable):
            self.app.send_code("observador@example.net", "12345678")
        self.app.send_code("alice@example.com", "12345678")
        self.assertEqual(self.outbox, [("alice@example.com","12345678")])


if __name__ == "__main__":
    unittest.main()
