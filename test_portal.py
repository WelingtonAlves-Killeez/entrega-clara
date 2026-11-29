from http.cookiejar import CookieJar
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener
from wsgiref.simple_server import make_server

from app import App, LocalRequestHandler


class StayHere(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PortalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1_800_000_000
        self.file = Path(tmp.name) / "test.sqlite3"
        app = App(self.file, clock=lambda: self.now)
        self.server = make_server("127.0.0.1", 0, app, handler_class=LocalRequestHandler)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.owner = self.browser()
        self.guest = self.browser()

    @staticmethod
    def browser():
        return build_opener(HTTPCookieProcessor(CookieJar()), StayHere())

    def call(self, browser, path, fields=None):
        body = None if fields is None else urlencode(fields).encode()
        request = Request(self.base + path, data=body)
        try:
            reply = browser.open(request, timeout=3)
        except HTTPError as error:
            reply = error
        with reply:
            return reply.status, reply.read().decode(), reply.headers

    def post(self, browser, action, document, **fields):
        section = document.split(f'action="{action}"', 1)[1].split("</form>", 1)[0]
        fields["csrf"] = re.search(r'name="csrf" value="([a-f0-9]+)"', section)[1]
        return self.call(browser, action, fields)

    def new_project(self):
        status, panel, headers = self.call(self.owner, "/")
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        result = self.post(self.owner, "/projetos", panel, title="Site <Sol>", client="Ateliê Sol")
        self.assertEqual(result[0], 303)
        owner_url = result[2]["Location"]
        body = self.call(self.owner, owner_url)[1]
        self.assertIn("Site &lt;Sol&gt;", body)
        guest_url = re.search(r'href="(/revisao/[a-f0-9]+)"', body)[1]
        return owner_url, guest_url, body

    def send_first(self):
        owner_url, guest_url, body = self.new_project()
        result = self.post(self.owner, owner_url + "/entregar", body, link="https://example.com/", note="Primeira versão")
        self.assertEqual(result[0], 303)
        return owner_url, guest_url

    def test_revision_until_approval(self):
        owner_url, guest_url = self.send_first()
        status, client, headers = self.call(self.guest, guest_url)
        self.assertEqual(status, 200)
        self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertIn("Revisar versão 1", client)
        action = guest_url + "/responder"
        self.assertEqual(self.post(self.guest, action, client, version=1, decision="changes", feedback="")[0], 400)
        self.assertEqual(self.post(self.guest, action, client, version=1, decision="changes", feedback="Trocar a cor")[0], 303)
        self.assertEqual(self.post(self.guest, action, client, version=1, decision="approved")[0], 409)

        owner = self.call(self.owner, owner_url)[1]
        self.assertIn("Trocar a cor", owner)
        self.assertEqual(self.post(self.owner, owner_url + "/entregar", owner,
                                   link="https://example.com/v2", note="Cor atualizada")[0], 303)
        client = self.call(self.guest, guest_url)[1]
        self.assertIn("Revisar versão 2", client)
        material = client.split('class="panel current-delivery"', 1)[1].split("</section>", 1)[0]
        self.assertIn('href="https://example.com/v2"', material)
        self.assertNotIn("Versão 1", material)
        self.assertIn("2 versões", client)
        self.assertEqual(self.post(self.guest, action, client, version=1, decision="approved")[0], 409)
        self.assertEqual(self.post(self.guest, action, client, version=2, decision="approved")[0], 303)
        client = self.call(self.guest, guest_url)[1]
        for text in ("Entrega aprovada", "Versão 1", "Versão 2", "Trocar a cor", "Cor atualizada"):
            self.assertIn(text, client)
        self.assertNotIn('name="decision"', client)

    def test_owner_isolation_and_csrf(self):
        owner_url, guest_url, local = self.new_project()
        self.call(self.guest, "/")
        self.assertEqual(self.call(self.guest, owner_url)[0], 404)
        self.assertNotIn("Site &lt;Sol&gt;", self.call(self.guest, "/")[1])
        self.assertEqual(self.call(self.owner, owner_url + "/entregar", {"link": "https://example.com/"})[0], 403)
        self.assertEqual(self.post(self.owner, owner_url + "/entregar", local, link="javascript:alert(1)")[0], 400)
        self.assertNotIn("Registrar entrega", self.call(self.guest, guest_url)[1])

    def test_review_link_expiry_and_rotation(self):
        owner_url, old_url, body = self.new_project()
        self.assertEqual(self.call(self.guest, old_url)[0], 200)
        self.assertEqual(self.post(self.owner, owner_url + "/renovar", body)[0], 303)
        self.assertEqual(self.call(self.guest, old_url)[0], 404)
        body = self.call(self.owner, owner_url)[1]
        fresh_url = re.search(r'href="(/revisao/[a-f0-9]+)"', body)[1]
        self.assertNotEqual(fresh_url, old_url)
        self.assertEqual(self.call(self.guest, fresh_url)[0], 200)
        self.now += 7 * 86400
        self.assertEqual(self.call(self.guest, fresh_url)[0], 404)

    def test_review_before_first_delivery(self):
        _, guest_url, _ = self.new_project()
        status, client, _ = self.call(self.guest, guest_url)
        self.assertEqual(status, 200)
        self.assertIn("Nenhum material enviado", client)
        self.assertNotIn('name="decision"', client)

    def test_stylesheet_served(self):
        status, body, headers = self.call(self.owner, "/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["Content-Type"])
        self.assertIn("@media", body)


if __name__ == "__main__":
    unittest.main()
