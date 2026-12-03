from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.cookiejar import Cookie, CookieJar
from pathlib import Path
import os
import re
import socket
import sqlite3
import ssl
from tempfile import TemporaryDirectory
from socketserver import ThreadingMixIn
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from wsgiref.simple_server import WSGIServer, make_server

from app import App, LocalRequestHandler, form_key, make_local_server
import auth
import identity
import review
from backup import copy_database

DEMO_PASSWORD = 'senha fictícia 2026'


class StayHere(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ConcurrentWSGI(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class PortalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now = 1_800_000_000
        self.file = Path(tmp.name) / "test.sqlite3"
        self.outbox = []
        self.app = App(self.file, clock=lambda: self.now,
                       send_code=lambda email, code: self.outbox.append((email, code)))
        cert = os.environ.get("EC_TEST_TLS_CERT")
        key = os.environ.get("EC_TEST_TLS_KEY")
        tls = None
        self.test_client_tls = None
        if cert and key:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            tls.load_cert_chain(cert, key)
            self.test_client_tls = ssl.create_default_context(cafile=cert)
        if self._testMethodName == "test_two_final_accepts_create_only_one_project" and tls is None:
            self.server = make_server("127.0.0.1", 0, self.app, server_class=ConcurrentWSGI,
                                      handler_class=LocalRequestHandler)
        else:
            self.server = make_local_server(self.app, 0, tls=tls)
        self.addCleanup(self.server.server_close)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.server.shutdown)
        self.base = f'{"https" if tls else "http"}://127.0.0.1:{self.server.server_port}'
        self.owner = self.browser()
        self.guest = self.browser()
        self.register(self.owner, "freelancer@example.com")

    def browser(self, cookies=None):
        return build_opener(HTTPCookieProcessor(cookies if cookies is not None else CookieJar()),
                            HTTPSHandler(context=self.test_client_tls), StayHere())

    def register(self, browser, email, password=DEMO_PASSWORD, *, name="Pessoa Teste", kind="freelancer", business="", confirm=True, usage="freelance"):
        status, signup, headers = self.call(browser, "/cadastro")
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        result = self.post(browser, "/cadastro", signup, email=email, password=password,
                           name=name, profile_kind=kind, business=business, usage=usage)
        self.assertEqual(result[0], 303)
        self.assertEqual(result[2]["Location"], "/")
        self.assertIn("HttpOnly", result[2]["Set-Cookie"])
        if confirm:
            profile = self.call(browser, "/conta")[1]
            sent = self.post(browser, "/conta/codigo", profile)
            self.assertEqual(sent[0], 200)
            recipient, code = self.outbox.pop()
            self.assertEqual(recipient, email.lower())
            self.assertEqual(self.post(browser, "/conta/verificar", sent[1], code=code)[0], 303)
        return result[2]

    def login(self, browser, email, password):
        status, form, _ = self.call(browser, "/entrar")
        self.assertEqual(status, 200)
        return self.post(browser, "/entrar", form, email=email, password=password)

    def call(self, browser, path, fields=None, *, headers=None, raw=None):
        body = raw if raw is not None else (None if fields is None else urlencode(fields).encode())
        request = Request(self.base + path, data=body, headers=headers or {})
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
        status, panel, headers = self.call(self.owner, "/projetos/novo")
        self.assertEqual(status, 200)
        result = self.post(self.owner, "/projetos", panel, title="Site <Sol>", client="Ateliê Sol", client_email="cliente@example.com")
        self.assertEqual(result[0], 303)
        owner_url = result[2]["Location"]
        body = self.call(self.owner, owner_url)[1]
        self.assertIn("Site &lt;Sol&gt;", body)
        guest_url = re.search(r'href="(/revisao/[a-f0-9]+)"', body)[1]
        return owner_url, guest_url, body

    def request_review_code(self, browser, guest_url):
        status, gate, _ = self.call(browser, guest_url)
        self.assertEqual(status, 200)
        self.assertIn("Confirme seu acesso", gate)
        result = self.post(browser, guest_url + "/codigo", gate)
        self.assertEqual(result[0], 200)
        return result[1], self.outbox[-1][1]

    def verify_guest(self, browser, guest_url):
        form, code = self.request_review_code(browser, guest_url)
        self.assertEqual(self.post(browser, guest_url + "/verificar", form, code=code)[0], 303)

    def send_first(self, *, verify=True):
        owner_url, guest_url, body = self.new_project()
        result = self.post(self.owner, owner_url + "/entregar", body, link="https://example.com/", note="Primeira versão")
        self.assertEqual(result[0], 303)
        if verify:
            self.verify_guest(self.guest, guest_url)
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
        status, confirmation, _ = self.post(self.guest, action, client, version=2,
                                             decision="approved", feedback="Revisado")
        self.assertEqual(status, 200)
        self.assertIn("Confirmar aprovação?", confirmation)
        self.assertIn("recusar a entrega ou pedir ajustes", confirmation)
        self.assertIn(f'href="{guest_url}">Voltar sem aprovar', confirmation)
        self.assertNotIn("Entrega aprovada", self.call(self.guest, guest_url)[1])
        self.assertNotIn("Revisado", self.call(self.owner, owner_url)[1])
        final = guest_url + "/aprovar-entrega"
        self.assertEqual(self.post(self.guest, final, confirmation, version=1)[0], 409)
        self.assertEqual(self.post(self.guest, final, confirmation, version=2, feedback="Revisado")[0], 303)
        self.assertEqual(self.post(self.guest, final, confirmation, version=2)[0], 409)
        client = self.call(self.guest, guest_url)[1]
        self.assertIn("Revisado", client)
        self.assertNotIn("Pedir ajustes", client)
        for text in ("Entrega aprovada", "Versão 1", "Versão 2", "Trocar a cor", "Cor atualizada"):
            self.assertIn(text, client)
        self.assertNotIn('name="decision"', client)

    def test_owner_isolation_and_csrf(self):
        owner_url, guest_url, local = self.new_project()
        self.assertEqual(self.call(self.guest, "/")[2]["Location"], "/entrar")
        self.assertEqual(self.call(self.guest, owner_url)[0], 404)
        other_jar = CookieJar()
        other = self.browser(other_jar)
        self.register(other, "outra@example.com")
        panel = self.call(other, "/")[1]
        self.assertNotIn("Site &lt;Sol&gt;", panel)
        self.assertEqual(self.call(other, owner_url)[0], 404)
        self.assertEqual(self.post(other, "/projetos", self.call(other, "/projetos/novo")[1],
                                   title="Projeto da segunda conta", client="Outro cliente", client_email="outro@example.com")[0], 303)
        self.assertNotIn("Projeto da segunda conta", self.call(self.owner, "/")[1])
        session = next(cookie.value for cookie in other_jar if cookie.name == auth.SESSION)
        for operation in ("renovar", "entregar"):
            path = owner_url + "/" + operation
            self.assertEqual(self.call(other, path, {"csrf": form_key(session, path)})[0], 404)
        self.assertEqual(self.call(self.guest, guest_url)[0], 200)
        self.assertEqual(self.call(self.owner, owner_url + "/entregar", {"link": "https://example.com/"})[0], 403)
        self.assertEqual(self.post(self.owner, owner_url + "/entregar", local, link="javascript:alert(1)")[0], 400)
        self.assertNotIn("Registrar entrega", self.call(self.guest, guest_url)[1])

    def test_account_can_log_in_on_another_browser(self):
        owner_url, _, _ = self.new_project()
        browser = self.browser()
        self.assertEqual(self.login(browser, "FREELANCER@example.com", "senha errada 2026")[0], 401)
        self.assertEqual(self.login(browser, "FREELANCER@example.com", DEMO_PASSWORD)[0], 303)
        self.assertIn("Site &lt;Sol&gt;", self.call(browser, owner_url)[1])
        with self.app.db() as db:
            account = db.execute("SELECT salt,password_hash FROM accounts").fetchone()
            self.assertNotEqual(account["password_hash"], DEMO_PASSWORD)
            self.assertTrue(account["salt"])

    def test_logout_revokes_session_and_expiry_requires_login(self):
        jar = CookieJar()
        browser = self.browser(jar)
        self.assertEqual(self.login(browser, "freelancer@example.com", DEMO_PASSWORD)[0], 303)
        previous = next(cookie for cookie in jar if cookie.name == auth.SESSION)
        panel = self.call(browser, "/")[1]
        self.assertEqual(self.call(browser, "/sair", {"csrf": "invalid"})[0], 403)
        self.assertEqual(self.post(browser, "/sair", panel)[2]["Location"], "/entrar")
        jar.set_cookie(previous)
        self.assertEqual(self.call(browser, "/")[2]["Location"], "/entrar")
        self.assertEqual(self.login(browser, "freelancer@example.com", DEMO_PASSWORD)[0], 303)
        self.now += auth.SESSION_AGE
        self.assertEqual(self.call(browser, "/")[2]["Location"], "/entrar")

    def test_signup_rejects_short_password_and_existing_account(self):
        browser = self.browser()
        self.assertEqual(self.call(browser, "/cadastro", {"email": "nova@example.com", "password": DEMO_PASSWORD})[0], 403)
        form = self.call(browser, "/cadastro")[1]
        self.assertEqual(self.post(browser, "/cadastro", form,
                                   email="nova@example.com", password="curta")[0], 400)
        self.assertEqual(self.post(browser, "/cadastro", form,
                                   email="FREELANCER@example.com", password="uma senha diferente", name="Pessoa Teste", profile_kind="freelancer", usage="freelance")[0], 409)
        self.assertEqual(self.login(browser, "freelancer@example.com", DEMO_PASSWORD)[0], 303)

    def test_repeated_password_failures_are_limited(self):
        browser = self.browser()
        for _ in range(auth.LOGIN_LIMIT):
            self.assertEqual(self.login(browser, "freelancer@example.com", "senha errada 2026")[0], 401)
        self.assertEqual(self.login(browser, "freelancer@example.com", DEMO_PASSWORD)[0], 429)
        self.now += auth.LOGIN_WINDOW
        self.assertEqual(self.login(browser, "freelancer@example.com", DEMO_PASSWORD)[0], 303)

    def test_legacy_import_keeps_existing_delivery_and_link(self):
        legacy = auth.token()
        pid = auth.token()[:24]
        guest_token = auth.token()
        jar = CookieJar()
        jar.set_cookie(Cookie(0, auth.LEGACY, legacy, None, False, "127.0.0.1", False,
                              False, "/", True, False, None, True, None, None, {}))
        browser = self.browser(jar)
        with self.app.db() as db:
            db.execute("INSERT INTO projects (id,owner,title,client,invite_seed,expires,created) VALUES (?,?,?,?,?,?,?)",
                       (pid, auth.digest(legacy), "Projeto anterior", "Cliente", guest_token,
                        self.now + 1000, self.now))
            db.execute("""INSERT INTO deliveries (project,version,link,note,stage,sent)
                          VALUES (?,1,'https://example.com/','Nota original','waiting',?)""", (pid, self.now))
        owner_url = f"/projetos/{pid}"
        self.assertEqual(self.call(browser, owner_url)[0], 404)
        self.assertNotIn("Importar projetos", self.call(self.owner, "/")[1])
        self.assertEqual(self.login(browser, "freelancer@example.com", DEMO_PASSWORD)[0], 303)
        self.assertEqual(self.call(browser, owner_url)[0], 404)
        panel = self.call(browser, "/")[1]
        self.assertIn("Importar projetos deste navegador", panel)
        self.assertEqual(self.post(browser, "/projetos/importar", panel)[0], 303)
        self.assertIn("Nota original", self.call(self.owner, owner_url)[1])
        self.assertEqual(self.call(self.guest, f"/revisao/{guest_token}")[0], 404)
        updated = self.call(self.owner, owner_url)[1]
        self.assertNotIn(f'action="{owner_url}/destinatario"', updated)
        self.assertNotRegex(updated, r'href="/revisao/[a-f0-9]+"')
        self.assertIn("Para outro cliente, crie um novo projeto.", updated)
        self.assertNotIn("Importar projetos", self.call(browser, "/")[1])

    def test_review_link_is_not_stored_and_survives_restart(self):
        owner_url, guest_url, _ = self.new_project()
        pid = owner_url.rsplit("/", 1)[-1]
        with self.app.db() as db:
            row = db.execute("SELECT id,invite_seed FROM projects WHERE id=?", (pid,)).fetchone()
        identifier = guest_url.rsplit("/", 1)[-1]
        self.assertNotEqual(row["invite_seed"], identifier)
        self.assertNotIn(identifier, self.file.read_bytes().decode("latin-1"))
        replacement = App(self.file, clock=lambda: self.now)
        self.assertEqual(replacement.project_view("f" * 64, self.project_row(pid), [], self.now)
                         .count(guest_url), 1)
        self.assertEqual(self.call(self.guest, guest_url)[0], 200)

    def project_row(self, pid):
        with self.app.db() as db:
            return db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()

    def test_old_database_migrates_without_reusing_invites(self):
        old_file = self.file.with_name("old.sqlite3")
        old_token = auth.token()
        pid = auth.token()[:24]
        with closing(sqlite3.connect(old_file)) as db, db:
            db.execute("""CREATE TABLE projects (id TEXT PRIMARY KEY,owner TEXT NOT NULL,
                title TEXT NOT NULL,client TEXT NOT NULL,token TEXT UNIQUE NOT NULL,
                expires INTEGER NOT NULL,created INTEGER NOT NULL)""")
            db.execute("INSERT INTO projects VALUES (?,?,?,?,?,?,?)",
                       (pid, "owner", "Projeto anterior", "Cliente", old_token, self.now + 1000, self.now))
        restored = App(old_file)
        with restored.db() as db:
            row = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        self.assertNotIn("token", row.keys())
        self.assertNotEqual(row["invite_seed"], old_token)
        self.assertEqual(row["expires"], 0)
        self.assertEqual(row["title"], "Projeto anterior")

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
        self.verify_guest(self.guest, guest_url)
        status, client, _ = self.call(self.guest, guest_url)
        self.assertEqual(status, 200)
        self.assertIn("Nenhum material enviado", client)
        self.assertNotIn('name="decision"', client)

    def test_local_requests_require_a_local_host(self):
        self.assertEqual(self.call(self.owner, "/", headers={"Host": "outside.example"})[0], 400)
        self.assertEqual(self.call(self.owner, "/")[0], 200)

    def test_authenticated_form_only_accepts_same_origin(self):
        _, panel, _ = self.call(self.owner, "/projetos/novo")
        csrf = re.search(r'action="/projetos">.*?name="csrf" value="([a-f0-9]+)"', panel)[1]
        fields = {"csrf": csrf, "title": "Origem de teste", "client": "Cliente",
                  "client_email": "cliente@example.com"}
        self.assertEqual(self.call(self.owner, "/projetos", fields, headers={"Origin": "https://outside.example"})[0], 403)
        self.assertEqual(self.call(self.owner, "/projetos", fields, headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.call(self.owner, "/projetos", fields, headers={"Origin": "null"})[0], 403)
        self.assertEqual(self.call(self.owner, "/projetos", fields,
                                  headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"})[0], 303)
        self.assertIn("Origem de teste", self.call(self.owner, "/")[1])
        self.assertEqual(self.call(self.owner, "/projetos", fields, headers={"Origin": self.base})[0], 303)

    def test_bad_form_encoding_is_rejected(self):
        self.assertEqual(self.call(self.owner, "/projetos", raw=b"title=%ff")[0], 400)
        self.assertEqual(self.call(self.owner, "/projetos", raw=b"title=a&title=b")[0], 400)
        self.assertEqual(self.call(self.owner, "/projetos", raw=b"note=" + b"a" * 16000)[0], 400)

    def test_guest_headers_and_credentials_are_not_reflected_in_errors(self):
        _, guest_url = self.send_first()
        status, _, headers = self.call(self.guest, guest_url)
        self.assertEqual(status, 200)
        for name, expected in {"Cache-Control": "no-store", "X-Frame-Options": "DENY",
                               "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}.items():
            self.assertEqual(headers[name], expected)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertNotIn("Set-Cookie", headers)
        self.now += 7 * 86400
        status, body, _ = self.call(self.guest, guest_url)
        self.assertEqual(status, 404)
        self.assertNotIn(guest_url, body)
        self.assertNotIn("Site &lt;Sol&gt;", body)

    def test_expired_and_replaced_links_cannot_submit_previous_forms(self):
        owner_url, guest_url = self.send_first()
        review = self.call(self.guest, guest_url)[1]
        now = self.now
        self.now += 7 * 86400
        self.assertEqual(self.post(self.guest, guest_url + "/responder", review,
                                   version=1, decision="approved")[0], 404)
        self.now = now
        owner = self.call(self.owner, owner_url)[1]
        self.assertEqual(self.post(self.owner, owner_url + "/renovar", owner)[0], 303)
        self.assertEqual(self.post(self.guest, guest_url + "/responder", review,
                                   version=1, decision="approved")[0], 404)
        owner = self.call(self.owner, owner_url)[1]
        self.assertIn("Aguardando revisão", owner)

    def test_database_stores_salted_passwords_and_session_digests(self):
        jar = CookieJar()
        browser = self.browser(jar)
        headers = self.register(browser, "segunda@example.com")
        session = next(cookie.value for cookie in jar if cookie.name == auth.SESSION)
        for flag in ("HttpOnly", "SameSite=Lax", "Path=/"):
            self.assertIn(flag, headers["Set-Cookie"])
        with self.app.db() as db:
            users = db.execute("SELECT salt,password_hash FROM accounts").fetchall()
            self.assertEqual(len({row["salt"] for row in users}), 2)
            self.assertEqual(len({row["password_hash"] for row in users}), 2)
            tokens = {row[0] for row in db.execute("SELECT credential_hash FROM sessions")}
            self.assertNotIn(session, tokens)
            self.assertIn(auth.digest(session), tokens)

    def test_delivery_text_is_rendered_as_text_in_both_portals(self):
        owner_url, guest_url, project = self.new_project()
        self.verify_guest(self.guest, guest_url)
        note = 'Logotipo <horizontal> & "versão clara"'
        self.assertEqual(self.post(self.owner, owner_url + "/entregar", project,
                                   link="https://example.com/", note=note)[0], 303)
        for browser, path in ((self.owner, owner_url), (self.guest, guest_url)):
            _, document, _ = self.call(browser, path)
            self.assertNotIn(note, document)
            self.assertIn('Logotipo &lt;horizontal&gt; &amp; &quot;versão clara&quot;', document)

    def test_forwarded_invite_reveals_no_project_information(self):
        owner_url, guest_url = self.send_first(verify=False)
        _, gate, _ = self.call(self.guest, guest_url)
        for private in ("Site &lt;Sol&gt;", "Ateliê Sol", "cliente@example.com", "Primeira versão",
                        "https://example.com/", "Histórico de entregas", 'name="decision"'):
            self.assertNotIn(private, gate)
        self.assertEqual(self.call(self.guest, guest_url + "/responder",
                                   {"decision": "approved", "version": "1"})[0], 403)
        self.verify_guest(self.guest, guest_url)
        self.assertEqual(self.outbox[-1][0], "cliente@example.com")
        forwarded = self.browser()
        self.assertNotIn("Primeira versão", self.call(forwarded, guest_url)[1])
        self.assertIn("Primeira versão", self.call(self.guest, guest_url)[1])

    def test_code_is_browser_bound_and_cannot_be_reused(self):
        _, guest_url = self.send_first(verify=False)
        other = self.browser()
        form, code = self.request_review_code(self.guest, guest_url)
        _, other_form, _ = self.call(other, guest_url)
        path = guest_url + "/verificar"
        self.assertEqual(self.post(other, path, other_form, code=code)[0], 403)
        self.assertEqual(self.post(self.guest, path, form, code=code)[0], 303)
        with self.app.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM review_codes").fetchone()[0], 0)
        self.now += review.GRANT_AGE
        _, fresh, _ = self.call(self.guest, guest_url)
        self.assertNotIn("Primeira versão", fresh)
        self.assertEqual(self.post(self.guest, path, fresh, code=code)[0], 403)

    def test_expiry_and_attempt_limits_for_codes(self):
        _, guest_url = self.send_first(verify=False)
        form, code = self.request_review_code(self.guest, guest_url)
        self.assertEqual(self.post(self.guest, guest_url + "/codigo", form)[0], 429)
        self.now += review.CODE_AGE
        self.assertEqual(self.post(self.guest, guest_url + "/verificar", form, code=code)[0], 403)
        form, code = self.request_review_code(self.guest, guest_url)
        wrong = "00000000" if code != "00000000" else "00000001"
        for _ in range(review.ATTEMPTS):
            self.assertEqual(self.post(self.guest, guest_url + "/verificar", form, code=wrong)[0], 403)
        self.assertEqual(self.post(self.guest, guest_url + "/verificar", form, code=code)[0], 403)

    def test_other_browser_requests_do_not_invalidate_code_and_are_limited(self):
        _, guest_url = self.send_first(verify=False)
        form, code = self.request_review_code(self.guest, guest_url)
        for _ in range(review.SEND_LIMIT - 1):
            self.request_review_code(self.browser(), guest_url)
        other = self.browser()
        _, gate, _ = self.call(other, guest_url)
        self.assertEqual(self.post(other, guest_url + "/codigo", gate)[0], 429)
        self.assertEqual(len(self.outbox), review.SEND_LIMIT)
        self.assertEqual(self.post(self.guest, guest_url + "/verificar", form, code=code)[0], 303)

    def test_recipient_change_revokes_existing_access_before_sharing(self):
        owner_url, original, panel = self.new_project()
        self.verify_guest(self.guest, original)
        self.assertEqual(self.post(self.owner, owner_url + "/destinatario", panel,
                                   client_email="novo@example.com")[0], 303)
        self.assertEqual(self.call(self.guest, original)[0], 404)
        _, panel, _ = self.call(self.owner, owner_url)
        fresh = re.search(r'href="(/revisao/[a-f0-9]+)"', panel)[1]
        self.assertNotIn("Primeira versão", self.call(self.guest, fresh)[1])
        self.verify_guest(self.guest, fresh)
        self.assertEqual(self.outbox[-1][0], "novo@example.com")

    def test_no_mail_sender_never_grants_access(self):
        _, guest_url = self.send_first(verify=False)
        self.app.send_code = None
        _, gate, _ = self.call(self.guest, guest_url)
        self.assertEqual(self.post(self.guest, guest_url + "/codigo", gate)[0], 503)
        self.assertNotIn("Primeira versão", self.call(self.guest, guest_url)[1])
        self.assertFalse(self.outbox)

    def test_access_grant_is_scoped_to_one_project(self):
        _, first = self.send_first()
        _, second = self.send_first(verify=False)
        self.assertNotEqual(first, second)
        self.assertIn("Primeira versão", self.call(self.guest, first)[1])
        self.assertNotIn("Primeira versão", self.call(self.guest, second)[1])
        approved_form = self.call(self.guest, first)[1]
        self.now += review.GRANT_AGE
        self.assertEqual(self.post(self.guest, first + "/responder", approved_form,
                                   version=1, decision="approved")[0], 403)

    def test_migration_preserves_projects_created_without_recipient_column(self):
        old = self.file.with_name("old.sqlite3")
        with closing(sqlite3.connect(old)) as db, db:
            db.execute("""CREATE TABLE projects (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
                client TEXT NOT NULL, token TEXT UNIQUE NOT NULL, expires INTEGER NOT NULL,
                created INTEGER NOT NULL)""")
            db.execute("INSERT INTO projects VALUES (?,?,?,?,?,?,?)",
                       ("old", "legacy", "Projeto original", "Cliente", "old-invite", self.now, self.now))
        migrated = App(old)
        App(old)
        with migrated.db() as db:
            row = db.execute("SELECT title, client_email FROM projects WHERE id='old'").fetchone()
            self.assertEqual(tuple(row), ("Projeto original", ""))

    def test_private_proposal_keeps_amount_and_scope_out_of_guest_portal(self):
        owner_url, guest_url = self.send_first()
        panel = self.call(self.owner, owner_url)[1]
        payload = dict(scope="Manutenção <privada>", due="2027-02-18",
                       amount="1350,45", terms="Duas rodadas")
        action = owner_url + "/proposta"
        self.assertEqual(self.post(self.owner, action, panel, **payload)[0], 303)
        owner = self.call(self.owner, owner_url)[1]
        self.assertIn("Manutenção &lt;privada&gt;", owner)
        self.assertIn('value="1350,45"', owner)
        guest = self.call(self.guest, guest_url)[1]
        for text in ("Manutenção", "1350,45", "Duas rodadas", "Rascunho da proposta"):
            self.assertNotIn(text, guest)
        jar = CookieJar()
        other = self.browser(jar)
        self.register(other, "outra@example.com")
        session = next(cookie.value for cookie in jar if cookie.name == auth.SESSION)
        self.assertEqual(self.call(other, action, {**payload, "csrf": form_key(session, action)})[0], 404)
        self.assertIn("Manutenção &lt;privada&gt;", self.call(self.owner, owner_url)[1])

    def test_invalid_proposal_does_not_overwrite_saved_draft(self):
        owner_url, _, panel = self.new_project()
        action = owner_url + "/proposta"
        self.assertEqual(self.post(self.owner, action, panel, scope="Escopo original",
                                   due="2027-02-18", amount="100")[0], 303)
        self.assertEqual(self.post(self.owner, action, panel, scope="Não gravar",
                                   due="2027-02-30", amount="1,999")[0], 400)
        current = self.call(self.owner, owner_url)[1]
        self.assertIn("Escopo original", current)
        self.assertNotIn("Não gravar", current)

    def test_backup_restore_preserves_records_and_invalidates_access(self):
        owner_url, guest_url = self.send_first()
        panel = self.call(self.owner, owner_url)[1]
        self.post(self.owner, owner_url + "/proposta", panel, scope="Escopo do backup",
                  due="2027-03-01", amount="500")
        archive = self.file.with_name("archive.sqlite3")
        restored = self.file.with_name("restored.sqlite3")
        copy_database(self.file, archive)
        copy_database(archive, restored)
        restored_app = App(restored)
        with restored_app.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT note FROM deliveries").fetchone()[0], "Primeira versão")
            self.assertEqual(db.execute("SELECT scope FROM proposals").fetchone()[0], "Escopo do backup")
            self.assertEqual(db.execute("SELECT expires FROM projects").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM review_grants").fetchone()[0], 0)
        with self.assertRaises(FileExistsError):
            copy_database(self.file, archive)
        self.assertIn("Primeira versão", self.call(self.guest, guest_url)[1])

        # Verify revocation and recovery through the restored portal, not just table contents.
        with make_local_server(restored_app, 0) as restored_server:
            thread = Thread(target=restored_server.serve_forever, daemon=True)
            thread.start()
            original_base = self.base
            self.base = f"http://127.0.0.1:{restored_server.server_port}"
            try:
                self.assertEqual(self.call(self.owner, owner_url)[0], 404)
                self.assertEqual(self.call(self.guest, guest_url)[0], 404)
                returning = self.browser()
                self.assertEqual(self.login(returning, "freelancer@example.com", DEMO_PASSWORD)[0], 303)
                _, project, _ = self.call(returning, owner_url)
                self.assertIn("Primeira versão", project)
                self.assertIn("Escopo do backup", project)
            finally:
                self.base = original_base
                restored_server.shutdown()
                thread.join(2)

    def test_unconfirmed_company_profile_cannot_enter_work_area(self):
        company = self.browser()
        self.register(company, "equipe@example.com", kind="empresa", name="Marina Teste",
                      business="Oficina Horizonte", confirm=False)
        self.assertEqual(self.call(company, "/")[2]["Location"], "/conta")
        profile = self.call(company, "/conta")[1]
        self.assertIn("Oficina Horizonte", profile)
        self.assertIn('value="empresa" selected', profile)
        self.assertNotIn("Oficina Horizonte", self.call(self.owner, "/conta")[1])
        _, body, _ = self.call(self.guest, "/conta")
        self.assertNotIn("Oficina Horizonte", body)
        sent = self.post(company, "/conta/codigo", profile)
        self.assertEqual(sent[0], 200)
        recipient, code = self.outbox[-1]
        self.assertEqual(recipient, "equipe@example.com")
        self.assertEqual(self.post(company, "/conta/verificar", sent[1], code=code)[0], 303)
        self.assertEqual(self.call(company, "/")[0], 200)

    def test_profile_is_editable_and_company_name_is_required(self):
        profile = self.call(self.owner, "/conta")[1]
        self.assertEqual(self.post(self.owner, "/conta/perfil", profile, name="Pessoa",
                                   profile_kind="empresa", business="")[0], 400)
        self.assertEqual(self.post(self.owner, "/conta/perfil", profile, name="Nome Público",
                                   profile_kind="freelancer", business="Estúdio Mar")[0], 303)
        self.assertIn("Estúdio Mar", self.call(self.owner, "/conta")[1])

    def test_password_reset_revokes_previous_sessions_and_requires_same_browser(self):
        old = self.browser()
        self.login(old, "freelancer@example.com", DEMO_PASSWORD)
        resetter = self.browser()
        form = self.call(resetter, "/recuperar")[1]
        known = self.post(resetter, "/recuperar/codigo", form, email="freelancer@example.com")
        self.assertEqual(known[0], 200)
        self.assertIn("Se a conta existir", known[1])
        self.assertEqual(self.post(resetter, "/recuperar/codigo", form, email="ausente@example.com")[1], known[1])
        _, code = self.outbox[-1]
        values = {"email": "freelancer@example.com", "code": code, "password": "outra senha fictícia 2026"}
        unrelated = self.browser()
        fresh = self.call(unrelated, "/recuperar")[1]
        self.assertEqual(self.post(unrelated, "/recuperar/senha", fresh, **values)[0], 403)
        self.assertEqual(self.post(resetter, "/recuperar/senha", known[1], **values)[0], 303)
        self.assertEqual(self.call(old, "/")[2]["Location"], "/entrar")
        self.assertEqual(self.call(self.owner, "/")[2]["Location"], "/entrar")
        self.assertEqual(self.login(resetter, "freelancer@example.com", DEMO_PASSWORD)[0], 401)
        self.assertEqual(self.login(resetter, "freelancer@example.com", values["password"])[0], 303)
        self.assertEqual(self.call(resetter, "/")[0], 200)
        with self.app.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM account_codes").fetchone()[0], 0)

    def test_account_confirmation_code_expires(self):
        company = self.browser()
        self.register(company, "pendente@example.com", confirm=False)
        profile = self.call(company, "/conta")[1]
        _, form, _ = self.post(company, "/conta/codigo", profile)
        _, code = self.outbox[-1]
        self.now += identity.CODE_AGE
        self.assertEqual(self.post(company, "/conta/verificar", form, code=code)[0], 403)
        self.assertEqual(self.call(company, "/")[2]["Location"], "/conta")

    def test_shared_proposal_needs_verified_client_and_records_two_acceptances(self):
        owner_url, guest_url = self.send_first(verify=False)
        panel = self.call(self.owner, owner_url)[1]
        self.post(self.owner, owner_url + "/proposta", panel, scope="Escopo V1 confidencial",
                  due="2027-03-05", amount="750,00", terms="Uma revisão")
        panel = self.call(self.owner, owner_url)[1]
        self.assertEqual(self.post(self.owner, owner_url + "/proposta-publicar", panel)[0], 303)
        self.assertNotIn("Escopo V1 confidencial", self.call(self.guest, guest_url)[1])
        self.verify_guest(self.guest, guest_url)
        client = self.call(self.guest, guest_url)[1]
        self.assertIn("Escopo V1 confidencial", client)
        self.assertIn("R$ 750,00", client)
        panel = self.call(self.owner, owner_url)[1]
        owner_action = owner_url + "/proposta-aceitar"
        client_action = guest_url + "/aceitar-proposta"
        stale_owner_form = panel
        self.assertEqual(self.post(self.owner, owner_action, stale_owner_form, version=1)[0], 303)
        self.assertEqual(self.post(self.guest, client_action, client, version=1)[0], 303)
        with self.app.db() as db:
            row = db.execute("SELECT * FROM proposal_versions").fetchone()
            self.assertEqual(row["owner_accepted"], self.now)
            self.assertEqual(row["client_accepted"], self.now)
            self.assertEqual(db.execute("SELECT stage FROM deliveries").fetchone()[0], "waiting")

        self.now += 10
        panel = self.call(self.owner, owner_url)[1]
        self.post(self.owner, owner_url + "/proposta", panel, scope="Escopo V2 confidencial",
                  due="2027-03-06", amount="800")
        self.assertNotIn("Escopo V2 confidencial", self.call(self.guest, guest_url)[1])
        panel = self.call(self.owner, owner_url)[1]
        self.assertEqual(self.post(self.owner, owner_url + "/proposta-publicar", panel)[0], 303)
        self.assertEqual(self.post(self.guest, client_action, client, version=1)[0], 409)
        self.assertEqual(self.post(self.owner, owner_action, stale_owner_form, version=1)[0], 409)
        client = self.call(self.guest, guest_url)[1]
        self.assertIn("Escopo V2 confidencial", client)
        with self.app.db() as db:
            old, fresh = db.execute("SELECT * FROM proposal_versions ORDER BY version").fetchall()
            self.assertIsNotNone(old["owner_accepted"])
            self.assertIsNotNone(old["client_accepted"])
            self.assertIsNone(fresh["owner_accepted"])
            self.assertIsNone(fresh["client_accepted"])

    def test_recipient_cannot_change_after_sharing_or_delivery(self):
        for kind in ("proposal", "delivery"):
            with self.subTest(kind=kind):
                owner_url, guest_url, original = self.new_project()
                if kind == "proposal":
                    self.post(self.owner, owner_url + "/proposta", original, scope="Termos do projeto",
                              due="2027-03-05", amount="750")
                    panel = self.call(self.owner, owner_url)[1]
                    self.assertEqual(self.post(self.owner, owner_url + "/proposta-publicar", panel)[0], 303)
                else:
                    self.assertEqual(self.post(self.owner, owner_url + "/entregar", original,
                                               link="https://example.com/", note="Primeira versão")[0], 303)
                self.assertEqual(self.post(self.owner, owner_url + "/destinatario", original,
                                           client_email="novo@example.com")[0], 409)
                panel = self.call(self.owner, owner_url)[1]
                self.assertNotIn(f'action="{owner_url}/destinatario"', panel)
                guest = self.browser()
                self.verify_guest(guest, guest_url)
                self.assertEqual(self.outbox[-1][0], "cliente@example.com")
                self.assertIn("Termos do projeto" if kind == "proposal" else "Primeira versão",
                              self.call(guest, guest_url)[1])

    def test_default_disables_file_forms_and_storage_but_links_still_work(self):
        from test_delivery_files import form, CONTENT_TYPE

        owner, _, view = self.new_project()
        route = owner + "/entregar"
        self.assertNotIn('name="attachment"', view)
        self.assertNotIn('enctype="multipart/form-data"', view)
        self.assertEqual(self.call(self.owner, route, raw=form(("attachment", b"Amostra", "nota.txt")),
                                   headers={"Content-Type": CONTENT_TYPE})[0], 415)
        self.assertEqual(self.post(self.owner, route, view, material_kind="file")[0], 415)
        self.assertEqual(self.post(self.owner, route, view, material_kind="site", link="https://example.com/",
                                   release_ref="v1")[0], 303)
        self.assertIn("Abrir site", self.call(self.owner, owner)[1])

    def test_default_blocks_download_of_existing_demo_attachment(self):
        from test_delivery_files import form, CONTENT_TYPE

        self.app.attachments_demo = True
        owner, review_url, view = self.new_project()
        route = owner + "/entregar"
        csrf = re.search(r'name="csrf" value="([a-f0-9]+)"', view.split(f'action="{route}"',1)[1])[1]
        upload = form(("csrf", csrf.encode(), None), ("attachment", b"Amostra", "nota.txt"))
        self.assertEqual(self.call(self.owner, route, raw=upload, headers={"Content-Type": CONTENT_TYPE})[0], 303)
        self.verify_guest(self.guest, review_url)
        self.assertEqual(self.call(self.guest, review_url + "/material?v=1")[0], 200)
        self.app.attachments_demo = False
        self.assertIn("anexo histórico", self.call(self.guest, review_url)[1])
        self.assertEqual(self.call(self.guest, review_url + "/material?v=1")[0], 404)
        self.assertEqual(self.call(self.owner, owner + "/material?v=1")[0], 404)

    def test_multipart_requires_verified_owner_and_rejects_when_quota_is_full(self):
        self.app.attachments_demo = True
        from unittest.mock import patch
        import delivery_files
        from test_delivery_files import form, CONTENT_TYPE

        project, _, panel = self.new_project()
        route = project + "/entregar"
        headers = {"Content-Type": CONTENT_TYPE}
        attached = form(("attachment", b"Conteudo", "nota.txt"))
        visitor = self.browser()
        self.register(visitor, "observador-upload@example.com")
        self.assertEqual(self.call(visitor, route, raw=attached, headers=headers)[0], 404)
        section = panel.split(f'action="{route}"', 1)[1].split("</form>", 1)[0]
        csrf = re.search(r'name="csrf" value="([a-f0-9]+)"', section)[1]
        body = form(("csrf", csrf.encode(), None), ("attachment", b"Conteudo", "nota.txt"))
        with patch.object(delivery_files, "MAX_PROJECT_BYTES", 2):
            self.assertEqual(self.call(self.owner, route, raw=body, headers=headers)[0], 409)
        self.assertNotIn("Baixar nota.txt", self.call(self.owner, project)[1])
        self.assertEqual(self.call(self.owner, route, raw=body, headers=headers)[0], 303)
        self.assertIn("Baixar nota.txt", self.call(self.owner, project)[1])

    def test_cookie_security_flags_match_transport(self):
        browser = self.browser()
        headers = self.call(browser, "/entrar")[2]
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual("; Secure" in headers["Set-Cookie"], self.base.startswith("https:"))
        headers = self.login(browser, "freelancer@example.com", DEMO_PASSWORD)[2]
        self.assertTrue(all(("; Secure" in value) == self.base.startswith("https:")
                            for value in headers.get_all("Set-Cookie")))
        _, guest_url = self.send_first(verify=False)
        cookie = self.call(self.guest, guest_url)[2]["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertEqual("; Secure" in cookie, self.base.startswith("https:"))

    def test_stylesheet_served(self):
        status, body, headers = self.call(self.owner, "/style.css")
        self.assertEqual(status, 200)
        self.assertIn("text/css", headers["Content-Type"])
        self.assertIn("@media", body)


    def publish_opportunity(self, hirer, title="Landing page exemplo"):
        path = "/oportunidades/nova"
        _, view, _ = self.call(hirer, path)
        status, _, headers = self.post(hirer, path, view, title=title, summary="Resumo do trabalho no feed.",
                                       category="Desenvolvimento", due="2027-05-10", amount="1200")
        self.assertEqual(status, 303)
        return headers["Location"]

    def submit_bid(self, browser, listing, scope="Escopo privado"):
        view = self.call(browser, listing)[1]
        status, _, headers = self.post(browser, listing + "/propor", view, scope=scope,
                                       due="2027-05-10", amount="980", terms="Uma rodada de revisão")
        self.assertEqual(status, 303)
        return headers["Location"]

    def market_accept(self, browser, url, version):
        view = self.call(browser, url)[1]
        return self.post(browser, url + "/aceitar", view, version=version)

    def test_website_and_demo_video_record_release_on_the_approved_version(self):
        self.app.attachments_demo = True
        project, review_url, form = self.new_project()
        action = project + "/entregar"
        self.assertIn('name="material_kind"', form)
        self.assertEqual(self.post(self.owner, action, form,
                                   material_kind="site", link="https://example.com/site")[0], 400)
        self.assertEqual(self.post(self.owner, action, form, material_kind="site",
                                   link="https://example.com/site", release_ref="v1.2.0",
                                   video_url="http://example.com/video")[0], 400)
        boundary = "EntregaClaraSite"
        section = form.split(f'action="{action}"', 1)[1].split("</form>", 1)[0]
        csrf = re.search(r'name="csrf" value="([a-f0-9]+)"', section)[1]
        fields = {"csrf": csrf, "material_kind": "site", "link": "https://example.com/site",
                  "release_ref": "v1.2.0", "video_url": "https://example.com/video", "note": "Sem anexos"}
        body = "".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                       for k,v in fields.items())
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename=""\r\n'
                 f'Content-Type: application/octet-stream\r\n\r\n\r\n--{boundary}--\r\n')
        self.assertEqual(self.call(self.owner, action, raw=body.encode(),
                                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})[0], 303)
        self.verify_guest(self.guest, review_url)
        page = self.call(self.guest, review_url)[1]
        for expected in ("Abrir site", "Assistir ao vídeo demonstrativo", "v1.2.0",
                         'href="https://example.com/site"', 'href="https://example.com/video"'):
            self.assertIn(expected, page)
        status, preview, _ = self.post(self.guest, review_url + "/responder", page, version=1, decision="approved")
        self.assertEqual(status, 200)
        self.assertIn("v1.2.0", preview)
        self.assertIn("não congela esse conteúdo", preview)
        self.assertEqual(self.post(self.guest, review_url + "/aprovar-entrega", preview, version=1)[0], 303)
        _, receipt, _ = self.call(self.guest, review_url + "/comprovante?v=1")
        self.assertIn("Tipo de material: Site", receipt)
        self.assertIn("Versão informada: v1.2.0", receipt)
        self.assertNotIn("https://example.com", receipt)

        video_project, _, video_form = self.new_project()
        self.assertEqual(self.post(self.owner, video_project + "/entregar", video_form,
                                   material_kind="video", link="https://example.com/demo")[0], 303)
        self.assertIn("Assistir ao vídeo", self.call(self.owner, video_project)[1])

    def test_inbox_and_review_material_from_notification(self):
        self.app.attachments_demo = True
        import hashlib
        hirer, observer = self.browser(), self.browser()
        self.register(hirer, "contratante-alerta@example.com")
        self.register(observer, "observador-alerta@example.com")
        listing = self.publish_opportunity(hirer, "Projeto com material versionado")
        negotiation = self.submit_bid(self.owner, listing, "Escopo original")
        _, inbox, _ = self.call(hirer, "/notificacoes")
        self.assertIn("Você recebeu uma proposta", inbox)
        self.assertIn('aria-label="Notificações: 1 não lida"', inbox)
        self.assertNotIn("Você recebeu uma proposta", self.call(observer, "/notificacoes")[1])
        action = "/notificacoes/abrir"
        alert = re.search(r'name="id" value="([0-9]+)"', inbox)[1]
        status, _, headers = self.post(hirer, action, inbox, id=alert)
        self.assertEqual((status, headers["Location"]), (303, negotiation))
        self.assertIn("Lida", self.call(hirer, "/notificacoes")[1])
        self.assertEqual(self.market_accept(hirer, negotiation, "1")[0], 303)
        self.assertEqual(self.market_accept(self.owner, negotiation, "1")[0], 303)
        client = re.search(r'href="(/contratacoes/[a-f0-9]{24})"', self.call(hirer, "/contratacoes")[1])[1]
        owner = client.replace("/contratacoes/", "/projetos/")
        owner_page = self.call(self.owner, owner)[1]
        self.assertIn("Combinado atual", owner_page)
        self.assertEqual(self.post(self.owner, owner + "/alterar-escopo", owner_page, scope="Inclui revisão extra",
                                   due="2027-07-01", amount="1200", terms="Nova etapa")[0], 303)
        self.assertIn("Alteração no combinado para revisar", self.call(hirer, "/notificacoes")[1])
        cp = self.call(hirer, client)[1]
        self.assertIn("Escopo original", cp)
        self.assertEqual(self.post(hirer, client + "/decidir-escopo", cp, version="1", decision="accepted")[0], 303)
        cp = self.call(hirer, client)[1]
        self.assertIn("Combinado atual (inclui alteração aceita)", cp)
        self.assertIn("Escopo original", cp)
        self.assertIn("Inclui revisão extra", cp)
        owner_page = self.call(self.owner, owner)[1]
        self.assertEqual(self.post(self.owner, owner + "/entregar", owner_page, link="https://example.com/")[0], 303)
        self.assertIn("Nova entrega para revisar", self.call(hirer, "/notificacoes")[1])
        self.now += 2 * 86400
        self.assertIn("Revisões próximas", self.call(hirer, "/notificacoes")[1])
        cp = self.call(hirer, client)[1]
        self.assertEqual(self.post(hirer, client + "/problema-acesso", cp, version="1")[0], 303)
        self.assertIn("não conseguiu abrir o material", self.call(self.owner, "/notificacoes")[1])
        self.assertEqual(self.post(hirer, client + "/responder", cp, version="1", decision="approved")[0], 409)
        cp = self.call(hirer, client)[1]
        self.assertNotIn("Revisar aprovação", cp)
        self.assertIn("Já consigo abrir o material", cp)
        op = self.call(self.owner, owner)[1]
        delivery = owner + "/entregar"
        fragment = op.split(f'action="{delivery}"',1)[1].split("</form>",1)[0]
        csrf = re.search(r'name="csrf" value="([a-f0-9]+)"', fragment)[1]
        sample = "Material fixo da versão 2."
        boundary = "EcIntegrationForm123"
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="csrf"\r\n\r\n{csrf}\r\n'
                f'--{boundary}\r\nContent-Disposition: form-data; name="attachment"; filename="Entrega.txt"\r\n'
                f'Content-Type: text/plain\r\n\r\n{sample}\r\n--{boundary}--\r\n').encode()
        self.assertEqual(self.call(self.owner, delivery, raw=body,
                                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})[0], 303)
        download = client + "/material?v=2"
        self.assertEqual(self.call(observer, download)[0], 404)
        status, content, headers = self.call(hirer, download)
        self.assertEqual((status, content), (200, sample))
        self.assertIn("attachment;", headers["Content-Disposition"])
        _, confirmation, _ = self.post(hirer, client + "/responder", self.call(hirer, client)[1],
                                       version="2", decision="approved")
        self.assertEqual(self.post(hirer, client + "/aprovar-entrega", confirmation, version="2")[0], 303)
        receipt = client + "/comprovante?v=2"
        self.assertEqual(self.call(observer, receipt)[0], 404)
        status, content, _ = self.call(hirer, receipt)
        self.assertEqual(status, 200)
        self.assertIn(hashlib.sha256(sample.encode()).hexdigest(), content)
        self.assertIn("Versão da entrega: 2", content)
        self.assertIn("Substituída", self.call(hirer, client)[1])
        self.assertIn("A entrega foi aprovada", self.call(self.owner, "/notificacoes")[1])

    def test_private_contract_has_explicit_separate_confirmations(self):
        import hashlib
        hirer, observer = self.browser(), self.browser()
        self.register(hirer, "contrato-cliente@example.com")
        self.register(observer, "contrato-observador@example.com")
        self.assertIn("não é fiador", self.call(self.browser(), "/como-funciona")[1])
        listing = self.publish_opportunity(hirer)
        negotiation = self.submit_bid(self.owner, listing, "Escopo negociado")
        self.assertEqual(self.market_accept(hirer, negotiation, "1")[0], 303)
        self.assertEqual(self.market_accept(self.owner, negotiation, "1")[0], 303)
        client = re.search(r'href="(/contratacoes/[a-f0-9]{24})"', self.call(hirer, "/contratacoes")[1])[1]
        owner = client.replace("/contratacoes/", "/projetos/")
        self.assertEqual(self.call(hirer, client + "/contrato")[0], 404)
        self.app.agreement_demo = True
        self.assertEqual(self.call(observer, client + "/contrato")[0], 404)
        draft = self.call(self.owner, owner + "/contrato")[1]
        self.assertIn("Escopo negociado", draft)
        self.assertIn("sem afastar as responsabilidades legais", draft)
        fields = dict(object="Criar página e documentar a publicação.", milestones="Uma etapa com página e formulário funcionando.",
                      review="Três dias úteis após acesso. Uma rodada.", payment="R$ 980,00 no marco, fora da plataforma.",
                      handover="Repositório e domínio do contratante. Sem suporte mensal.",
                      disputes="Aviso por escrito e acerto proporcional conforme o trabalho.")
        self.assertEqual(self.post(self.owner, owner+"/contrato-publicar", draft, **fields)[0], 303)
        doc1 = self.call(hirer, client+"/contrato")[1]
        digest1 = re.search(r'name="sha256" value="([a-f0-9]{64})"', doc1)[1]
        self.assertIn("Minuta do contrato disponível", self.call(hirer, "/notificacoes")[1])
        self.assertIn("Freelancer: Pendente", doc1)
        self.assertEqual(self.post(hirer, client+"/contrato-confirmar", doc1, version=1, sha256=digest1)[0], 400)
        self.assertEqual(self.post(hirer, client+"/contrato-confirmar", doc1, version=1, sha256=digest1, ack="sim")[0], 303)
        self.assertIn("Freelancer: Pendente", self.call(hirer, client+"/contrato")[1])
        draft = self.call(self.owner, owner+"/contrato")[1]
        fields["review"] = "Quatro dias úteis após acesso. Duas rodadas."
        self.assertEqual(self.post(self.owner, owner+"/contrato-publicar", draft, **fields)[0], 303)
        self.assertEqual(self.post(hirer, client+"/contrato-confirmar", doc1, version=1, sha256=digest1, ack="sim")[0], 409)
        doc2 = self.call(hirer, client+"/contrato")[1]
        digest2 = re.search(r'name="sha256" value="([a-f0-9]{64})"', doc2)[1]
        self.assertNotEqual(digest1,digest2)
        self.assertIn("Contratante: Pendente", doc2)
        owner_doc = self.call(self.owner, owner+"/contrato")[1]
        self.assertEqual(self.post(self.owner, owner+"/contrato-confirmar", owner_doc, version=2,
                                   sha256=digest2, ack="sim")[0], 303)
        self.assertEqual(self.post(hirer, client+"/contrato-confirmar", doc2, version=2, sha256=digest2, ack="sim")[0], 303)
        self.assertIn("Confirmada pelas duas partes", self.call(hirer, client+"/contrato")[1])
        self.assertIn("Arquivada", self.call(hirer, client+"/contrato?v=1")[1])
        self.assertEqual(self.call(observer, client+"/contrato-baixar?v=2")[0], 404)
        status, export, headers = self.call(hirer, client+"/contrato-baixar?v=2")
        self.assertEqual(status, 200)
        self.assertIn("attachment;", headers["Content-Disposition"])
        self.assertIn("não é fiador", export)
        exact_body = export.split("\n\n",1)[1]
        self.assertEqual(hashlib.sha256(exact_body.encode()).hexdigest(), digest2)
        self.assertNotIn("Substituir a minuta pendente", self.call(self.owner, owner+"/contrato")[1])
        self.assertNotIn("Entrega aprovada", self.call(hirer, client)[1])

    def test_market_separates_feed_bids_and_projects(self):
        hirer, other, visitor = self.browser(), self.browser(), self.browser()
        self.register(hirer, "cliente@example.com")
        self.register(other, "outra@example.com")
        self.assertEqual(self.call(visitor, "/oportunidades")[0], 303)
        listing = self.publish_opportunity(hirer, "Landing <Sol>")
        feed = self.call(self.owner, "/oportunidades")[1]
        self.assertIn("Landing &lt;Sol&gt;", feed)
        self.assertNotIn("cliente@example.com", feed)
        first = self.submit_bid(self.owner, listing, "Orçamento confidencial Alfa")
        second = self.submit_bid(other, listing, "Orçamento confidencial Beta")
        self.assertEqual(self.call(other, first)[0], 404)
        self.assertEqual(self.call(self.owner, second)[0], 404)
        self.assertNotIn("Orçamento confidencial", self.call(other, "/oportunidades")[1])
        self.assertIn(first, self.call(hirer, "/negociacoes")[1])
        self.assertIn(second, self.call(hirer, "/negociacoes")[1])
        self.assertIn(first, self.call(self.owner, "/negociacoes")[1])
        self.assertNotIn(second, self.call(self.owner, "/negociacoes")[1])

        self.assertEqual(self.market_accept(self.owner, first, "1")[0], 303)
        old_form = self.call(hirer, first)[1]
        self.assertEqual(self.post(hirer, first + "/revisar", old_form, version="1", scope="Escopo alterado",
                                   due="2027-06-10", amount="1100")[0], 303)
        self.assertEqual(self.post(hirer, first + "/aceitar", old_form, version="1")[0], 409)
        self.assertEqual(self.market_accept(hirer, first, "2")[0], 303)
        self.assertIn("Nenhum projeto para revisar", self.call(hirer, "/contratacoes")[1])
        self.assertEqual(self.market_accept(self.owner, first, "2")[0], 303)
        self.assertNotIn(listing, self.call(other, "/oportunidades")[1])
        self.assertIn(listing, self.call(hirer, "/oportunidades/minhas")[1])
        self.assertIn("Negociação encerrada", self.call(other, second)[1])

        buyer = self.call(hirer, "/contratacoes")[1]
        pid = re.search(r'/contratacoes/([a-f0-9]{24})', buyer)[1]
        seller_url, buyer_url = f"/projetos/{pid}", f"/contratacoes/{pid}"
        self.assertIn(seller_url, self.call(self.owner, "/")[1])
        self.assertNotIn(seller_url, self.call(hirer, "/")[1])
        self.assertEqual(self.call(hirer, seller_url)[0], 404)
        self.assertEqual(self.call(self.owner, buyer_url)[0], 404)
        self.assertEqual(self.call(other, buyer_url)[0], 404)

        seller_form = self.call(self.owner, seller_url)[1]
        self.assertEqual(self.post(self.owner, seller_url + "/entregar", seller_form,
                                   link="https://example.com/entrega", note="Entrega de teste")[0], 303)
        buyer_form = self.call(hirer, buyer_url)[1]
        status, confirmation, _ = self.post(hirer, buyer_url + "/responder", buyer_form,
                                             version="1", decision="approved")
        self.assertEqual(status, 200)
        self.assertIn("desfazer a aprovação", confirmation)
        self.assertIn("Pedir ajustes", self.call(hirer, buyer_url)[1])
        self.assertEqual(self.post(hirer, buyer_url + "/aprovar-entrega", confirmation, version="1")[0], 303)
        self.assertIn("Entrega aprovada", self.call(hirer, buyer_url)[1])
        restored = copy_database(self.file, self.file.with_name("restored.sqlite3"))
        with closing(sqlite3.connect(restored)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hires").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM project_clients").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM negotiation_versions").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)

        # The same session can now contract for another job without giving up paid-side access.
        second_listing = self.publish_opportunity(self.owner, "Outro trabalho")
        self.assertIn(second_listing, self.call(self.owner, "/oportunidades/minhas")[1])
        self.assertIn(seller_url, self.call(self.owner, "/")[1])

    def test_verified_client_claims_invite_without_changing_owner_access(self):
        registered = self.guest
        self.register(registered, "cliente@example.com")
        owner_url, review_url = self.send_first(verify=False)
        chosen = "/contratacoes/" + owner_url.rsplit("/", 1)[1]
        self.assertEqual(self.call(registered, chosen)[0], 404)
        self.verify_guest(registered, review_url)
        view = self.call(registered, review_url)[1]
        self.assertIn("Guardar na minha conta", view)
        result = self.post(registered, review_url + "/vincular", view)
        self.assertEqual(result[0], 303)
        self.assertEqual(result[2]["Location"], chosen)
        self.assertIn(chosen, self.call(registered, "/contratacoes")[1])
        self.assertEqual(self.call(self.owner, chosen)[0], 404)
        self.now += 8 * 86400
        # Sessions live for seven days too. The linked project survives after a fresh login.
        returning = self.browser()
        self.assertEqual(self.login(returning, "cliente@example.com", DEMO_PASSWORD)[0], 303)
        self.assertEqual(self.call(returning, review_url)[0], 404)
        self.assertEqual(self.call(returning, chosen)[0], 200)

    def test_same_email_is_not_two_sides_and_unverified_account_has_no_feed(self):
        view = self.call(self.owner, "/projetos/novo")[1]
        self.assertEqual(self.post(self.owner, "/projetos", view, title="Teste", client="Cliente",
                                   client_email="Freelancer@EXAMPLE.COM")[0], 400)
        listing = self.publish_opportunity(self.owner)
        self.assertNotIn('action="' + listing + '/propor"', self.call(self.owner, listing)[1])
        unverified = self.browser()
        self.register(unverified, "semconfirmar@example.com", confirm=False)
        self.assertEqual(self.call(unverified, "/oportunidades")[2]["Location"], "/conta")
        self.assertEqual(self.call(unverified, "/negociacoes")[2]["Location"], "/conta")

    def test_two_final_accepts_create_only_one_project(self):
        hirer, other = self.browser(), self.browser()
        self.register(hirer, "cliente@example.com")
        self.register(other, "outra@example.com")
        listing = self.publish_opportunity(hirer)
        left = self.submit_bid(self.owner, listing)
        right = self.submit_bid(other, listing)
        self.assertEqual(self.market_accept(self.owner, left, "1")[0], 303)
        self.assertEqual(self.market_accept(other, right, "1")[0], 303)
        left_doc = self.call(hirer, left)[1]
        right_doc = self.call(hirer, right)[1]

        with ThreadPoolExecutor(2) as pool:
            final_left = pool.submit(self.post, hirer, left + "/aceitar", left_doc, version="1")
            final_right = pool.submit(self.post, hirer, right + "/aceitar", right_doc, version="1")
            self.assertEqual(sorted([final_left.result()[0], final_right.result()[0]]), [303, 409])

        with self.app.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM hires").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM projects").fetchone()[0], 1)
            winner = db.execute("SELECT negotiation FROM hires").fetchone()[0]
        win_path = "/negociacoes/" + winner + "/aceitar"
        win_doc = left_doc if win_path.startswith(left) else right_doc
        self.assertEqual(self.post(hirer, win_path, win_doc, version="1")[0], 303)
        with self.app.db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM projects").fetchone()[0], 1)


    def test_market_update_preserves_existing_projects_and_proposals(self):
        owner_url, guest_url = self.send_first()
        panel = self.call(self.owner, owner_url)[1]
        self.assertEqual(self.post(self.owner, owner_url + "/proposta", panel, scope="Proposta anterior",
                                   due="2027-05-10", amount="970")[0], 303)
        panel = self.call(self.owner, owner_url)[1]
        self.assertEqual(self.post(self.owner, owner_url + "/proposta-publicar", panel)[0], 303)
        with self.app.db() as db:
            for name in ("hires", "negotiation_versions", "negotiations", "opportunities", "project_clients"):
                db.execute(f"DROP TABLE {name}")
        App(self.file, clock=lambda: self.now, send_code=None)
        owner_view = self.call(self.owner, owner_url)[1]
        guest_view = self.call(self.guest, guest_url)[1]
        for view in (owner_view, guest_view):
            self.assertIn("Proposta anterior", view)
            self.assertIn("Primeira versão", view)
        self.assertIn("Ainda não há trabalhos", self.call(self.owner, "/oportunidades")[1])

    def test_listing_contact_is_not_published_and_closed_listing_stops_new_bids(self):
        form = self.call(self.owner, "/oportunidades/nova")[1]
        result = self.post(self.owner, "/oportunidades/nova", form, title="Trabalho exemplo",
                           summary="Use teste@example.org.", category="Desenvolvimento", due="2027-05-10")
        self.assertEqual(result[0], 400)
        self.assertIn("Remova e-mails e links", result[1])
        self.assertNotIn("Trabalho exemplo", self.call(self.owner, "/oportunidades")[1])
        hirer = self.browser()
        self.register(hirer, "cliente@example.com")
        post = self.publish_opportunity(hirer)
        before_close = self.call(self.owner, post)[1]
        self.assertEqual(self.post(hirer, post + "/encerrar", self.call(hirer, post)[1])[0], 303)
        self.assertIn("Anúncio encerrado", self.call(hirer, post)[1])
        self.assertEqual(self.call(self.owner, post)[0], 404)
        self.assertEqual(self.post(self.owner, post + "/propor", before_close, scope="Rascunho",
                                   due="2027-05-10", amount="100")[0], 404)


    def test_create_screen_separates_visibility_before_any_write(self):
        home = self.call(self.owner, "/")[1]
        self.assertIn('class="banner-cta" href="/oportunidades"', home)
        self.assertIn('class="shortcut" href="/negociacoes"', home)
        self.assertIn('class="shortcut" href="/projetos/novo"', home)
        self.assertIn("Meus projetos", home)
        self.assertIn('href="/criar"', home)
        self.assertNotIn('action="/projetos"', home)
        options = self.call(self.owner, "/criar")[1]
        self.assertIn("Nada é publicado nesta etapa", options)
        self.assertIn('href="/oportunidades/nova"', options)
        self.assertIn('href="/projetos/novo"', options)
        self.assertNotIn('method="post" action="/projetos"', options)
        self.assertEqual(self.call(self.browser(), "/criar")[2]["Location"], "/entrar")
        new_project = self.call(self.owner, "/projetos/novo")[1]
        self.assertIn("O projeto não aparece no feed", new_project)
        listing = self.call(self.owner, "/oportunidades/nova")[1]
        self.assertIn("Anúncio no feed", listing)
        self.assertIn("Publicar no feed", listing)

    def test_signup_requires_a_work_usage_independent_of_person_or_company(self):
        browser = self.browser()
        form = self.call(browser, "/cadastro")[1]
        self.assertIn("Como você quer usar o Entrega Clara?", form)
        self.assertIn("Pessoa física", form)
        fields = dict(email="pessoa@example.com", password=DEMO_PASSWORD, name="Pessoa Teste",
                      profile_kind="freelancer")
        for usage in ("", "invalid"):
            self.assertEqual(self.post(browser, "/cadastro", form, usage=usage, **fields)[0], 400)
        browser = self.browser()
        self.register(browser, "pessoa@example.com", usage="hire")
        home = self.call(browser, "/")[1]
        self.assertIn("Painel do contratante", home)
        self.assertNotIn('class="mode-selector"', home)
        self.assertIn("Modo Contratante", home)
        self.assertEqual(self.call(browser, "/modo")[2]["Location"], "/")

    def test_two_modes_prompt_once_switch_and_remember_across_logins(self):
        person = self.browser()
        self.register(person, "ambos@example.com", usage="both", kind="empresa", business="Estúdio")
        self.assertEqual(self.call(person, "/")[2]["Location"], "/modo")
        chooser = self.call(person, "/modo")[1]
        self.assertIn("Como você quer entrar?", chooser)
        self.assertEqual(self.post(person, "/modo", chooser, mode="invalid")[0], 400)
        self.assertEqual(self.post(person, "/modo", chooser, mode="hire")[0], 303)
        hire = self.call(person, "/")[1]
        self.assertIn("Painel do contratante", hire)
        self.assertIn('value="hire" aria-pressed="true"', hire)
        self.assertNotIn("Meus projetos", hire)
        self.assertEqual(self.post(person, "/modo", hire, mode="freelance")[0], 303)
        freelance = self.call(person, "/")[1]
        self.assertIn("Meus projetos", freelance)
        self.assertIn('value="freelance" aria-pressed="true"', freelance)
        self.assertEqual(self.post(person, "/sair", freelance)[0], 303)
        self.assertEqual(self.login(person, "ambos@example.com", DEMO_PASSWORD)[0], 303)
        self.assertIn('value="freelance" aria-pressed="true"', self.call(person, "/")[1])
        self.assertIn("Modo Freelancer", self.call(self.owner, "/")[1])

    def test_existing_account_keeps_data_and_can_configure_usage(self):
        project, _ = self.send_first()
        with self.app.db() as db:
            db.execute("DELETE FROM workspace_preferences")
        self.assertEqual(self.call(self.owner, "/")[2]["Location"], "/modo")
        chooser = self.call(self.owner, "/modo")[1]
        self.assertEqual(self.post(self.owner, "/modo", chooser, mode="hire")[0], 303)
        self.assertEqual(self.call(self.owner, project)[0], 200)
        profile = self.call(self.owner, "/conta")[1]
        self.assertEqual(self.post(self.owner, "/conta/modos", profile, usage="freelance")[0], 303)
        self.assertNotIn('class="mode-selector"', self.call(self.owner, "/")[1])
        self.assertIn(project, self.call(self.owner, "/")[1])

    def test_idle_browser_connection_does_not_block_the_preview(self):
        with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=2):
            self.assertEqual(self.call(self.guest, "/entrar")[0], 200)
            self.assertEqual(self.call(self.owner, "/style.css")[0], 200)

    def test_workspace_navigation_marks_only_the_current_section(self):
        for path, section, current in [
            ("/", "/", "page"),
            ("/negociacoes", "/negociacoes", "page"),
            ("/oportunidades/minhas", "/oportunidades", "location"),
            ("/contratacoes", "/contratacoes", "page"),
            ("/projetos/novo", "/criar", "location"),
            ("/oportunidades/nova", "/criar", "location"),
            ("/aparencia", "/conta", "location"),
        ]:
            with self.subTest(path=path):
                status, html, _ = self.call(self.owner, path)
                self.assertEqual(status, 200)
                self.assertEqual(html.count("aria-current="), 1)
                self.assertIn(f'data-nav="{section}" aria-current="{current}"', html)
                self.assertIn('<details class="workspace-account">', html)
                self.assertIn('method="post" action="/sair"', html)
        self.assertNotIn('aria-label="Menu principal"', self.call(self.guest, "/entrar")[1])

    def test_header_theme_switch_keeps_the_page_and_accepts_only_local_views(self):
        _, page, _ = self.call(self.owner, "/negociacoes")
        self.assertIn('aria-label="Tema claro"', page)
        self.assertIn('aria-label="Tema escuro"', page)
        self.assertIn('name="return_to" value="/negociacoes"', page)
        result = self.post(self.owner, "/aparencia", page, theme="dark", return_to="/negociacoes")
        self.assertEqual(result[2]["Location"], "/negociacoes")
        _, page, _ = self.call(self.owner, "/negociacoes")
        self.assertIn('title="Tema escuro" aria-pressed="true"', page)
        result = self.post(self.owner, "/aparencia", page, theme="light", return_to="//example.com")
        self.assertEqual(result[2]["Location"], "/")

    def test_theme_remembers_valid_choice_for_this_browser_only(self):
        _, form, _ = self.call(self.owner, "/aparencia")
        self.assertIn('value="system" checked', form)
        self.assertEqual(self.post(self.owner, "/aparencia", form, theme="invalid")[0], 400)
        code, _, headers = self.post(self.owner, "/aparencia", form, theme="dark")
        self.assertEqual(code, 303)
        self.assertIn("ec_theme=dark", headers["Set-Cookie"])
        self.assertEqual("Secure" in headers["Set-Cookie"], self.base.startswith("https:"))
        self.assertIn('data-theme="dark"', self.call(self.owner, "/criar")[1])
        self.assertNotIn('data-theme=', self.call(self.browser(), "/entrar")[1])
        _, form, _ = self.call(self.owner, "/aparencia")
        self.assertEqual(self.post(self.owner, "/aparencia", form, theme="light")[0], 303)
        self.assertIn('data-theme="light"', self.call(self.owner, "/")[1])
        self.assertEqual(self.post(self.owner, "/aparencia", form, theme="system")[0], 303)
        self.assertNotIn('data-theme=', self.call(self.owner, "/")[1])


if __name__ == "__main__":
    unittest.main()
