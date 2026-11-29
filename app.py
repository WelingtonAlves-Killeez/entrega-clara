"""Entrega Clara: protótipo local de um portal de aprovação."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
from html import escape
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit
from wsgiref.simple_server import WSGIRequestHandler, make_server

BASE = Path(__file__).resolve().parent
COOKIE = "ec_workspace"
WEEK = 7 * 86400
STATES = {"draft": "Sem entrega", "waiting": "Aguardando revisão",
          "changes": "Ajustes solicitados", "approved": "Aprovado"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
    client TEXT NOT NULL, token TEXT UNIQUE NOT NULL, expires INTEGER NOT NULL,
    created INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS own_projects ON projects(owner, created);
CREATE TABLE IF NOT EXISTS deliveries (
    project TEXT NOT NULL REFERENCES projects(id), version INTEGER NOT NULL,
    link TEXT NOT NULL, note TEXT NOT NULL, stage TEXT NOT NULL
        CHECK(stage IN ('waiting','changes','approved')),
    feedback TEXT NOT NULL DEFAULT '', sent INTEGER NOT NULL, reviewed INTEGER,
    PRIMARY KEY(project, version)
);
"""
OWNER_TOKEN = re.compile(r"[a-f0-9]{64}")
PROJECT_ROUTE = re.compile(r"/projetos/([a-f0-9]{24})(?:/(entregar|renovar))?")
GUEST_ROUTE = re.compile(r"/revisao/([a-f0-9]{64})(?:/(responder))?")


def e(value):
    return escape(str(value), quote=True)


def stamp(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime("%d/%m/%Y · %H:%M UTC")


def token():
    return secrets.token_hex(32)


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


def form_key(credential, action):
    return hmac.new(credential.encode("ascii"), action.encode(), hashlib.sha256).hexdigest()


def hidden(credential, action):
    return f'<input type="hidden" name="csrf" value="{form_key(credential, action)}">'


def badge(state):
    return f'<span class="badge {state}">{STATES[state]}</span>'


def label(text, name, maxlength, *, placeholder="", optional=False, kind="text"):
    required = "" if optional else " required"
    mark = ' <span class="muted">(opcional)</span>' if optional else ""
    attrs = f'name="{name}" maxlength="{maxlength}" placeholder="{e(placeholder)}"{required}'
    field = f"<textarea {attrs} rows=\"3\"></textarea>" if kind == "area" else f'<input type="{kind}" {attrs}>'
    return f'<label>{text}{mark}{field}</label>'


def page(title, body, *, guest=False):
    mark = '<span class="identity"><span class="logo" aria-hidden="true">✓</span>Entrega Clara</span>'
    brand = mark if guest else f'<a href="/">{mark}</a>'
    tip = "Portal do cliente" if guest else "Área do freelancer"
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} | Entrega Clara</title><link rel="stylesheet" href="/style.css"></head>
<body><header><div class="bar">{brand}<span class="top-label">{tip}</span></div></header>
<main id="conteudo" class="shell">{body}</main>
<footer><div class="shell"><span>Entrega Clara</span><span>Protótipo local · Use dados fictícios</span></div></footer>
</body></html>"""


def delivery_link(row, text="Abrir entrega", *, primary=False):
    style = "button-link" if primary else "file-link"
    return (f'<a class="{style}" href="{e(row["link"])}" target="_blank"'
            f' rel="noopener noreferrer">{text} <span aria-hidden="true">↗</span></a>')


def current_delivery(row):
    note = f'<p class="pre">{e(row["note"])}</p>' if row["note"] else ""
    return f"""<section class="panel current-delivery" aria-labelledby="current-delivery">
<p class="eyebrow">Material mais recente</p>
<h2 id="current-delivery">Versão {row["version"]}</h2>
<p class="delivery-date">Enviada em {stamp(row["sent"])}</p>
{note}{delivery_link(row, "Abrir material em nova aba", primary=True)}</section>"""


def history(rows):
    if not rows:
        return '<p class="empty">A primeira versão e as próximas decisões aparecem aqui.</p>'
    items = []
    for row in rows:
        note = f'<p class="pre">{e(row["note"])}</p>' if row["note"] else ""
        review = ""
        if row["reviewed"] is not None:
            comment = f'<p class="pre">{e(row["feedback"])}</p>' if row["feedback"] else ""
            review = f'<div class="review"><small>Resposta · {stamp(row["reviewed"])}</small>{comment}</div>'
        items.append(f"""<li class="version"><div class="version-head"><div><strong>Versão {row["version"]}</strong>
<small>Enviada em {stamp(row["sent"])}</small></div>{badge(row["stage"])}</div>
{note}{delivery_link(row)}{review}</li>""")
    return '<ol class="versions">' + "".join(items) + "</ol>"


class App:
    def __init__(self, dbfile, *, clock=time.time):
        self.dbfile = dbfile
        self.clock = clock
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.dbfile, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    def __call__(self, env, start):
        def respond(status, content="", headers=(), content_type="text/html; charset=utf-8"):
            body = content.encode("utf-8")
            start(status, [
                ("Content-Type", content_type), ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("Content-Security-Policy", "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),
                *headers])
            return [body]

        def redirect(path, headers=()):
            return respond("303 See Other", headers=[("Location", path), *headers])

        def error(code, title, explanation, *, guest=False):
            return respond(code, page(title, '<section class="panel error"><p class="eyebrow">Entrega Clara</p>'
                f'<h1>{e(title)}</h1><p>{e(explanation)}</p></section>', guest=guest))

        path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
        now = int(self.clock())
        guest = GUEST_ROUTE.fullmatch(path)
        owner_path = PROJECT_ROUTE.fullmatch(path)
        owner = None
        try:
            cookies = SimpleCookie(env.get("HTTP_COOKIE", ""))
            if COOKIE in cookies and OWNER_TOKEN.fullmatch(cookies[COOKIE].value):
                owner = cookies[COOKIE].value
        except CookieError:
            pass

        if path == "/style.css" and method == "GET":
            return respond("200 OK", (BASE / "style.css").read_text(encoding="utf-8"),
                           content_type="text/css; charset=utf-8")

        if method == "POST":
            credential = guest[1] if guest else owner
            if not credential:
                return error("403 Forbidden", "Sessão necessária", "Abra o painel novamente.")
            try:
                length = int(env.get("CONTENT_LENGTH") or "0")
                if not 0 < length <= 16000 or env.get("CONTENT_TYPE", "").split(";")[0] != "application/x-www-form-urlencoded":
                    raise ValueError
                form = parse_qs(env["wsgi.input"].read(length).decode(), keep_blank_values=True, max_num_fields=8)
                if any(len(v) != 1 for v in form.values()):
                    raise ValueError
                fields = {k: v[0].strip() for k, v in form.items()}
                if not hmac.compare_digest(fields.pop("csrf", "").encode(), form_key(credential, path).encode()):
                    return error("403 Forbidden", "Formulário inválido", "Volte à página e recarregue antes de tentar.", guest=bool(guest))
            except ValueError:
                return error("400 Bad Request", "Não foi possível ler o formulário", "Volte e confira os dados.", guest=bool(guest))
        elif method != "GET":
            return error("405 Method Not Allowed", "Operação não disponível", "Abra o painel novamente.")

        if path == "/" and method == "GET":
            headers = []
            if owner is None:
                owner = token()
                headers.append(("Set-Cookie", f"{COOKIE}={owner}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000"))
            with self.db() as db:
                projects = db.execute("""SELECT p.*, COALESCE(
                    (SELECT stage FROM deliveries d WHERE d.project=p.id ORDER BY version DESC LIMIT 1),
                    'draft') AS stage FROM projects p WHERE owner=? ORDER BY created DESC, id DESC""", (digest(owner),)).fetchall()
            return respond("200 OK", self.dashboard(owner, projects), headers)

        if path == "/projetos" and method == "POST":
            title, client = fields.get("title", ""), fields.get("client", "")
            if not (1 <= len(title) <= 100 and 1 <= len(client) <= 80):
                return error("400 Bad Request", "Confira o nome do projeto e do cliente", "O nome do projeto e o do cliente são obrigatórios.")
            project_id = secrets.token_hex(12)
            with self.db() as db:
                db.execute("INSERT INTO projects VALUES (?,?,?,?,?,?,?)",
                           (project_id, digest(owner), title, client, token(), now + WEEK, now))
            return redirect(f"/projetos/{project_id}")

        if owner_path or guest:
            is_guest = bool(guest)
            ident, operation = guest.groups() if guest else owner_path.groups()
            if not is_guest and not owner:
                return error("404 Not Found", "Projeto não encontrado", "Abra este projeto no navegador em que ele foi criado.")
            with self.db() as db:
                if method == "POST":
                    db.execute("BEGIN IMMEDIATE")
                if is_guest:
                    project = db.execute("SELECT * FROM projects WHERE token=? AND expires>?", (ident, now)).fetchone()
                else:
                    project = db.execute("SELECT * FROM projects WHERE id=? AND owner=?", (ident, digest(owner))).fetchone()
                if project is None:
                    return error("404 Not Found", "Link não disponível", "O link pode ter expirado ou sido trocado. Peça um novo ao responsável." if is_guest else "Abra o projeto no navegador em que ele foi criado.", guest=is_guest)
                pid = project["id"]
                rows = db.execute("SELECT * FROM deliveries WHERE project=? ORDER BY version DESC", (pid,)).fetchall()
                current = rows[0] if rows else None
                if method == "GET" and operation is None:
                    content = self.client_view(project, rows) if is_guest else self.project_view(owner, project, rows, now)
                    return respond("200 OK", content)
                if method == "POST" and operation == "renovar":
                    db.execute("UPDATE projects SET token=?, expires=? WHERE id=?", (token(), now + WEEK, pid))
                    return redirect(f"/projetos/{pid}")
                if method == "POST" and operation == "entregar":
                    if current and current["stage"] != "changes":
                        return error("409 Conflict", "A revisão ainda não permite uma nova versão", "Só é possível enviar uma nova versão depois de um pedido de ajuste.")
                    link, note = fields.get("link", ""), fields.get("note", "")
                    try:
                        url = urlsplit(link)
                        valid_link = (url.scheme == "https" and bool(url.hostname) and url.username is None
                                      and url.password is None and not any(c.isspace() for c in link)
                                      and "\\" not in link and not any(ord(c) < 32 for c in link))
                    except ValueError:
                        valid_link = False
                    if not valid_link or len(link) > 1500 or len(note) > 1000:
                        return error("400 Bad Request", "Confira o link da entrega", "Use um link HTTPS válido e uma nota de até 1.000 caracteres.")
                    version = (current["version"] + 1) if current else 1
                    db.execute("""INSERT INTO deliveries (project,version,link,note,stage,sent)
                        VALUES (?,?,?,?,'waiting',?)""", (pid, version, link, note, now))
                    return redirect(f"/projetos/{pid}")
                if method == "POST" and operation == "responder":
                    decision, feedback = fields.get("decision", ""), fields.get("feedback", "")
                    if decision not in {"approved", "changes"} or len(feedback) > 1000 or (decision == "changes" and not feedback):
                        return error("400 Bad Request", "Confira a resposta", "Para pedir ajustes, descreva o que falta em até 1.000 caracteres.", guest=True)
                    if not current or current["stage"] != "waiting" or fields.get("version") != str(current["version"]):
                        return error("409 Conflict", "Essa versão já mudou", "Reabra o link para ver a versão atual.", guest=True)
                    db.execute("UPDATE deliveries SET stage=?,feedback=?,reviewed=? WHERE project=? AND version=?",
                               (decision, feedback, now, pid, current["version"]))
                    return redirect(f"/revisao/{ident}")
        return error("404 Not Found", "Página não encontrada", "Confira o endereço.", guest=bool(guest))

    @staticmethod
    def dashboard(owner, projects):
        stats = [("Projetos", len(projects)), ("Em revisão", sum(p["stage"] == "waiting" for p in projects)),
                 ("Aprovados", sum(p["stage"] == "approved" for p in projects))]
        counts = "".join(f'<div><strong>{value}</strong><span>{name}</span></div>' for name, value in stats)
        listing = "".join(f'<li><a href="/projetos/{p["id"]}"><div><strong>{e(p["title"])}</strong>'
                          f'<small>{e(p["client"])}</small></div>{badge(p["stage"])}</a></li>' for p in projects)
        results = f'<ul class="project-list">{listing}</ul>' if listing else '<p class="empty">Nenhum projeto ainda. Cadastre seu primeiro projeto para começar.</p>'
        return page("Painel", f"""<section class="hero"><p class="eyebrow">Painel do freelancer</p>
<h1>Entregas sem ruído.</h1><p>Organize versões, pedidos de ajuste e aprovações em um só lugar.</p></section>
<section class="stats" aria-label="Resumo dos projetos">{counts}</section>
<div class="grid"><section class="panel"><p class="eyebrow">Acompanhamento</p><h2>Seus projetos</h2>{results}</section>
<section class="panel"><p class="eyebrow">Começar</p><h2>Novo projeto</h2>
<form method="post" action="/projetos">{hidden(owner, "/projetos")}
{label("Nome do projeto","title",100,placeholder="Ex.: Site do Ateliê Sol")}
{label("Cliente","client",80,placeholder="Ex.: Ateliê Sol")}
<button>Criar projeto</button></form></section></div>""")

    @staticmethod
    def project_view(owner, project, rows, now):
        pid = project["id"]
        state = rows[0]["stage"] if rows else "draft"
        review_path = f'/revisao/{project["token"]}'
        renewal = f"/projetos/{pid}/renovar"
        submit = f"/projetos/{pid}/entregar"
        send = ""
        if state in {"draft", "changes"}:
            next_ver = 1 if not rows else rows[0]["version"] + 1
            send = f"""<section class="panel"><p class="eyebrow">Próximo passo</p><h2>Enviar versão {next_ver}</h2>
<form method="post" action="{submit}">{hidden(owner, submit)}
{label("Link da entrega","link",1500,placeholder="https://example.com/versao-1",kind="url")}
{label("Nota para o cliente","note",1000,optional=True,kind="area")}
<button>Registrar entrega</button></form></section>"""
        link_label = "Abrir visão do cliente" if project["expires"] > now else "Link expirado"
        link_control = f'<a href="{review_path}" target="_blank" rel="noopener noreferrer">{link_label}</a>' if project["expires"] > now else link_label
        return page(project["title"], f"""<p><a class="back" href="/">Voltar ao painel</a></p><section class="hero compact">
<p class="eyebrow">Projeto · {e(project["client"])}</p><h1>{e(project["title"])}</h1>{badge(state)}</section>
<div class="grid"><section class="panel"><p class="eyebrow">Linha do tempo</p><h2>Histórico de entregas</h2>{history(rows)}</section>
<div class="stack">{send}<section class="panel"><p class="eyebrow">Compartilhamento</p><h2>Link de revisão</h2>
<p>Abra a visão do cliente e copie o endereço para testar. Nesta versão ele só funciona neste computador.</p>
<p class="review-link">{link_control}<small>Válido até {stamp(project["expires"])}</small></p>
<form method="post" action="{renewal}">{hidden(owner, renewal)}
<button class="secondary">Trocar link</button><small>O endereço antigo deixa de funcionar.</small></form></section></div></div>""")

    @staticmethod
    def client_view(project, rows):
        if not rows:
            return page(project["title"], f"""<section class="hero compact"><p class="eyebrow">Portal de revisão</p>
<h1>{e(project["title"])}</h1><p>Cliente: {e(project["client"])}</p></section>
<section class="panel"><h2>Nenhum material enviado</h2>
<p>A primeira entrega vai aparecer aqui assim que o responsável enviar.</p></section>""", guest=True)

        current = rows[0]
        state = current["stage"]
        if state == "waiting":
            action = f'/revisao/{project["token"]}/responder'
            decision = f"""<section class="panel"><p class="eyebrow">Sua decisão</p>
<h2>Revisar versão {current["version"]}</h2>
<p>Confira o material antes de aprovar. Se algo precisar mudar, descreva o ajuste no comentário.</p>
<form method="post" action="{action}">{hidden(project["token"], action)}
<input type="hidden" name="version" value="{current["version"]}">
{label("Comentário","feedback",1000,placeholder="Ex.: Atualizar a cor do botão principal",optional=True,kind="area")}
<div class="actions"><button name="decision" value="approved">Aprovar entrega</button>
<button name="decision" value="changes" class="secondary">Pedir ajustes</button></div></form></section>"""
        else:
            title, message = (
                ("Entrega aprovada", "A aprovação ficou registrada no histórico.")
                if state == "approved"
                else ("Ajustes registrados", "A próxima versão aparecerá neste mesmo endereço.")
            )
            decision = f'<section class="panel"><h2>{title}</h2><p>{message}</p></section>'
        count = f"{len(rows)} versão" if len(rows) == 1 else f"{len(rows)} versões"
        return page(project["title"], f"""<section class="hero compact">
<p class="eyebrow">Portal de revisão</p><h1>{e(project["title"])}</h1>
<p>Cliente: {e(project["client"])}</p>{badge(state)}</section>
<div class="grid review-grid">{current_delivery(current)}{decision}</div>
<details class="panel history-panel" open><summary><span>Histórico de entregas</span>
<small>{count}</small></summary>{history(rows)}</details>""", guest=True)


class LocalRequestHandler(WSGIRequestHandler):
    def log_request(self, code='-', size='-'):
        # Review links contain a bearer credential; do not log request URLs.
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8063, type=int)
    parser.add_argument("--db", default=BASE / "entrega-clara.sqlite3", type=Path)
    args = parser.parse_args()
    with make_server("127.0.0.1", args.port, App(args.db), handler_class=LocalRequestHandler) as server:
        print(f"Entrega Clara: http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
