"""Entrega Clara: protótipo local de um portal de aprovação."""
import argparse
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
import hashlib
import hmac
from html import escape
from pathlib import Path
import re
from socketserver import ThreadingMixIn
import sqlite3
import ssl
import time
from threading import BoundedSemaphore
from urllib.parse import parse_qs, urlsplit
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

import agreements
import agreement_views
import auth
import identity
import invites
import marketplace
import notifications
import delivery_files
import scope_changes
import review
from mail_delivery import smtp_sender
from auth import digest, token

BASE = Path(__file__).resolve().parent
WEEK = 7 * 86400
REVIEW_WINDOW = 3 * 86400
CONTRACT_OPS = {"contrato", "contrato-publicar", "contrato-confirmar", "contrato-baixar"}
MATERIAL_KINDS = {"site": "Site", "video": "Vídeo demonstrativo", "file": "Arquivo", "link": "Link externo"}
STATES = {"draft": "Sem entrega", "waiting": "Aguardando revisão",
          "changes": "Ajustes solicitados", "approved": "Aprovado"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, owner TEXT NOT NULL, title TEXT NOT NULL,
    client TEXT NOT NULL, invite_seed TEXT UNIQUE NOT NULL, expires INTEGER NOT NULL,
    created INTEGER NOT NULL, client_email TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS own_projects ON projects(owner, created);
CREATE TABLE IF NOT EXISTS deliveries (
    project TEXT NOT NULL REFERENCES projects(id), version INTEGER NOT NULL,
    link TEXT NOT NULL, note TEXT NOT NULL, stage TEXT NOT NULL
        CHECK(stage IN ('waiting','changes','approved')),
    feedback TEXT NOT NULL DEFAULT '', sent INTEGER NOT NULL, reviewed INTEGER,
    PRIMARY KEY(project, version)
);
CREATE TABLE IF NOT EXISTS delivery_material (
    project TEXT NOT NULL, version INTEGER NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('site','video','file','link')),
    release_ref TEXT NOT NULL, video_url TEXT NOT NULL,
    PRIMARY KEY(project, version),
    FOREIGN KEY(project, version) REFERENCES deliveries(project, version)
);
CREATE TABLE IF NOT EXISTS delivery_approvals (
    project TEXT NOT NULL, version INTEGER NOT NULL, reviewer TEXT NOT NULL,
    PRIMARY KEY(project, version),
    FOREIGN KEY(project, version) REFERENCES deliveries(project, version)
);
CREATE TABLE IF NOT EXISTS proposals (
    project TEXT PRIMARY KEY REFERENCES projects(id), scope TEXT NOT NULL,
    due TEXT NOT NULL, cents INTEGER NOT NULL, terms TEXT NOT NULL,
    updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS proposal_versions (
    project TEXT NOT NULL REFERENCES projects(id), version INTEGER NOT NULL,
    scope TEXT NOT NULL, due TEXT NOT NULL, cents INTEGER NOT NULL, terms TEXT NOT NULL,
    shared INTEGER NOT NULL, owner_accepted INTEGER, client_accepted INTEGER, revoked INTEGER,
    PRIMARY KEY(project, version)
);
"""
LOCAL_HOST = re.compile(r"(?:127[.]0[.]0[.]1|localhost)(?::[0-9]{1,5})?", re.ASCII)
PROJECT_ROUTE = re.compile(r"/projetos/([a-f0-9]{24})(?:/(entregar|renovar|destinatario|proposta|proposta-publicar|proposta-aceitar|material|comprovante|alterar-escopo|decidir-escopo|contrato|contrato-publicar|contrato-confirmar|contrato-baixar))?")
GUEST_ROUTE = re.compile(r"/revisao/([a-f0-9]{64})(?:/(responder|aprovar-entrega|codigo|verificar|aceitar-proposta|vincular|material|comprovante|problema-acesso|acesso-resolvido))?")


CLIENT_ROUTE = re.compile(r"/contratacoes/([a-f0-9]{24})(?:/(responder|aprovar-entrega|aceitar-proposta|material|comprovante|problema-acesso|acesso-resolvido|alterar-escopo|decidir-escopo|contrato|contrato-publicar|contrato-confirmar|contrato-baixar))?")


def e(value):
    return escape(str(value), quote=True)


def stamp(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime("%d/%m/%Y · %H:%M UTC")


def form_key(credential, action):
    return hmac.new(credential.encode("ascii"), action.encode(), hashlib.sha256).hexdigest()


def hidden(credential, action):
    return f'<input type="hidden" name="csrf" value="{form_key(credential, action)}">'


def badge(state):
    return f'<span class="badge {state}">{STATES[state]}</span>'


def label(text, name, maxlength, *, placeholder="", optional=False, kind="text", autocomplete=""):
    required = "" if optional else " required"
    mark = ' <span class="muted">(opcional)</span>' if optional else ""
    attrs = f'name="{name}" maxlength="{maxlength}" placeholder="{e(placeholder)}"{required}'
    if autocomplete:
        attrs += f' autocomplete="{e(autocomplete)}"'
    field = f"<textarea {attrs} rows=\"3\"></textarea>" if kind == "area" else f'<input type="{kind}" {attrs}>'
    return f'<label><span>{text}{mark}</span>{field}</label>'


THEMES = {"system": "Usar tema do dispositivo", "light": "Claro", "dark": "Escuro"}


ICONS = {
    "brand": '<path d="m5 12 4 4 10-10"/>',
    "home": '<path d="m3 10 9-7 9 7M5 9v11h14V9m-9 11v-6h4v6"/>',
    "work": '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 7V4h8v3M3 12h18m-10 0v2h2v-2"/>',
    "talk": '<path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H5l1.7-3.4A7.5 7.5 0 1 1 20 11.5Z"/><path d="M9 11.5h7m-7 3h4"/>',
    "hire": '<path d="M7 3h7l4 4v14H6V3h1Zm7 0v5h4m-9 5h6m-6 4h6"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "bell": '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9m-8 12a2 2 0 0 0 4 0"/>',
    "account": '<circle cx="12" cy="8" r="3"/><path d="M5 21v-2a7 7 0 0 1 14 0v2"/>',
    "chevron": '<path d="m7 10 5 5 5-5"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19m0-14-1.5 1.5m-11 11L5 19"/>',
    "theme": '<path d="M20 15A8 8 0 0 1 9 4a8 8 0 1 0 11 11Z"/>',
    "arrow": '<path d="M4 12h15m-6-6 6 6-6 6"/>',
    "lock": '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
    "exit": '<path d="M10 4H4v16h6m-1-8h12m-4-4 4 4-4 4"/>',
}


def icon(name):
    return (f'<svg class="nav-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24"'
            f' fill="none" stroke="currentColor" stroke-width="1.8"'
            f' stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')


def nav_section(path):
    if path in {"/criar", "/projetos/novo", "/oportunidades/nova"}:
        return "/criar"
    section = "/" + path.partition("/")[2].partition("/")[0]
    if section in {"/conta", "/aparencia"}:
        return "/conta"
    if section in {"/", "/projetos"}:
        return "/"
    if section in {"/oportunidades", "/negociacoes", "/contratacoes", "/notificacoes"}:
        return section
    return None


def theme_return(path):
    if path in {"/", "/criar", "/projetos/novo", "/contratacoes", "/conta", "/modo", "/aparencia",
                "/oportunidades", "/oportunidades/nova", "/oportunidades/minhas", "/negociacoes", "/notificacoes"}:
        return path
    if re.fullmatch(r"/(?:projetos|contratacoes|oportunidades|negociacoes)/[a-f0-9]{24}", path):
        return path
    return "/"


def theme_switch(session, theme, path):
    items = "".join(
        f'<button name="theme" value="{key}" aria-label="{label}" title="{label}"'
        f' aria-pressed="{str(theme == key).lower()}">{icon(glyph)}</button>'
        for key, label, glyph in (("light", "Tema claro", "sun"), ("dark", "Tema escuro", "theme"))
    )
    return (f'<form class="theme-switch" method="post" action="/aparencia" aria-label="Tema da interface">'
            f'{hidden(session, "/aparencia")}<input type="hidden" name="return_to"'
            f' value="{e(theme_return(path))}">{items}</form>')


def workspace_nav(session, usage, mode, theme, path, *, show_switch, unread=0):
    count = f'<span class="bell-count">{min(unread, 99)}{("+" if unread > 99 else "")}</span>' if unread else ""
    accessible = ("Notificações: 1 não lida" if unread == 1 else
                  f"Notificações: {unread} não lidas" if unread else "Notificações")
    bell = (f'<a class="workspace-bell" href="/notificacoes" data-nav="/notificacoes"'
            f' aria-label="{accessible}" title="Notificações">{icon("bell")}{count}</a>')
    links = (
        ("/", "Início", "home"), ("/oportunidades", "Oportunidades", "work"),
        ("/negociacoes", "Negociações", "talk"), ("/contratacoes", "Contratações", "hire"),
    )
    items = "".join(
        f'<a href="{url}" data-nav="{url}">{icon(glyph)}<span>{label}</span></a>'
        for url, label, glyph in links
    )
    switch = mode_selector(session, mode) if show_switch and usage == "both" else ""
    if show_switch and usage in identity.MODES:
        switch = f'<div class="workspace-mode"><span class="mode-label">Modo {identity.MODES[usage]}</span></div>'
    return f"""<nav class="workspace-nav" aria-label="Menu principal">{items}</nav>
<div class="workspace-actions">
<a class="nav-create" href="/criar" aria-label="Criar novo" data-nav="/criar">{icon("plus")}<span>Criar novo</span></a>
{bell}<details class="workspace-account">
<summary aria-label="Conta" data-nav="/conta">{icon("account")}<span>Conta</span>{icon("chevron")}</summary>
<div class="account-panel">
<a href="/conta">{icon("account")}Minha conta</a>
<a href="/aparencia">{icon("theme")}Mais opções de tema</a>
<form class="session-nav" method="post" action="/sair">{hidden(session, "/sair")}
<button type="submit">{icon("exit")}Sair</button></form>
</div></details></div>
<div class="workspace-controls">{switch}{theme_switch(session, theme, path)}</div>"""


def mode_selector(session, mode, *, onboarding=False):
    items = "".join(
        f'<button name="mode" value="{key}" aria-pressed="{str(key == mode).lower()}">'
        f'{icon("hire" if key == "hire" else "work")}{label}</button>'
        for key, label in identity.MODES.items()
    )
    style = "mode-choice" if onboarding else "workspace-mode"
    return (f'<div class="{style}"><form class="mode-selector" method="post" action="/modo"'
            f' aria-label="Escolher modo de trabalho">{hidden(session, "/modo")}{items}</form></div>')


def usage_fields(usage=None):
    descriptions = {
        "hire": "Publicar trabalhos e receber propostas.",
        "freelance": "Buscar trabalhos e enviar propostas.",
        "both": "Alternar entre contratar e prestar serviços.",
    }
    choices = "".join(
        f'<label class="usage-option"><input type="radio" name="usage" value="{key}"'
        f'{" checked" if key == usage else ""} required><span>{label}'
        f'<small>{descriptions[key]}</small></span></label>'
        for key, label in identity.USAGES.items()
    )
    return f'<fieldset class="usage-fields"><legend>Como você quer usar o Entrega Clara?</legend>{choices}</fieldset>'


def page(title, body, *, guest=False, session=None):
    mark = f'<span class="identity"><span class="logo">{icon("brand")}</span>Entrega Clara</span>'
    brand = mark if guest else f'<a href="/">{mark}</a>'
    tip = "Portal do cliente" if guest else "Área do freelancer"
    nav = "<!--workspace-nav-->" if session else f'<span class="top-label">{tip}</span>'
    bar = "bar workspace-bar" if session else "bar"
    body_class = ' class="workspace"' if session else ""
    return f"""<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} | Entrega Clara</title><link rel="stylesheet" href="/style.css"></head>
<body{body_class}><a class="skip" href="#conteudo">Ir para o conteúdo</a>
<header><div class="{bar}">{brand}{nav}</div></header>
<main id="conteudo" class="shell">{body}</main>
<footer><div class="shell"><span>Entrega Clara</span><a href="/como-funciona">Papel da plataforma</a>
<span>Demonstração · Apenas dados fictícios</span></div></footer>
</body></html>"""


def proposal_values(fields):
    scope = fields.get("scope", "")
    due = fields.get("due", "")
    amount = fields.get("amount", "")
    terms = fields.get("terms", "")
    if not 1 <= len(scope) <= 4000 or len(terms) > 2000:
        return None
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due):
        return None
    try:
        date.fromisoformat(due)
    except ValueError:
        return None
    value = re.fullmatch(r"([0-9]{1,8})(?:[,.]([0-9]{1,2}))?", amount)
    if not value:
        return None
    cents = int(value[1]) * 100 + int((value[2] or "").ljust(2, "0"))
    return (scope, due, cents, terms) if cents > 0 else None


def recipient_has_history(db, project):
    return bool(db.execute("""
        SELECT EXISTS(SELECT 1 FROM deliveries WHERE project=?)
            OR EXISTS(SELECT 1 FROM proposal_versions WHERE project=?)
    """, (project, project)).fetchone()[0])


def is_https_link(value):
    if not value or len(value) > 1500 or any(ch.isspace() or ord(ch) < 32 for ch in value) or "\\" in value:
        return False
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and url.username is None and url.password is None
    except ValueError:
        return False


def delivery_link(row, text="Abrir entrega", *, primary=False, base=""):
    style = "button-link" if primary else "file-link"
    if row["file_name"]:
        if not row["download_allowed"]:
            return '<p class="muted">Esta versão tem um anexo histórico. Downloads estão desativados neste ambiente.</p>'
        return (f'<a class="{style}" href="{base}/material?v={row["version"]}">Baixar {e(row["file_name"])}</a>'
                '<p class="muted">Arquivo preservado nesta versão.</p>')
    caption = {"site": "Abrir site", "video": "Assistir ao vídeo"}.get(row["material_kind"], text)
    main = (f'<a class="{style}" href="{e(row["link"])}" target="_blank"'
            f' rel="noopener noreferrer">{caption} <span aria-hidden="true">↗</span></a>')
    if row["video_url"]:
        main += (f' <a class="file-link" href="{e(row["video_url"])}" target="_blank" rel="noopener noreferrer">'
                 "Assistir ao vídeo demonstrativo</a>")
    return main


def delivery_reference(row):
    return (f'<p class="muted">Versão informada: <strong>{e(row["release_ref"])}</strong></p>'
            if row["release_ref"] else "")


def current_delivery(row, base):
    note = f'<p class="pre">{e(row["note"])}</p>' if row["note"] else ""
    return f"""<section class="panel current-delivery" aria-labelledby="current-delivery">
<p class="eyebrow">Material mais recente</p>
<h2 id="current-delivery">Versão {row["version"]}</h2>
<p class="delivery-date">Enviada em {stamp(row["sent"])}</p>
{note}{delivery_reference(row)}{delivery_link(row, "Abrir material em nova aba", primary=True, base=base)}
{'' if row["file_name"] else '<p class="muted">Link externo: o Entrega Clara não congela seu conteúdo nem controla as permissões.</p>'}
</section>"""


def history(rows, base):
    if not rows:
        return '<p class="empty">A primeira versão e as próximas decisões aparecem aqui.</p>'
    items = []
    for row in rows:
        note = f'<p class="pre">{e(row["note"])}</p>' if row["note"] else ""
        review = ""
        if row["reviewed"] is not None:
            comment = f'<p class="pre">{e(row["feedback"])}</p>' if row["feedback"] else ""
            review = f'<div class="review"><small>Resposta · {stamp(row["reviewed"])}</small>{comment}</div>'
        access = ""
        if row["access_reported"] is not None:
            status = "resolvido" if row["access_resolved"] is not None else "pendente"
            access = f'<p class="muted">Problema de acesso registrado em {stamp(row["access_reported"])} ({status}).</p>'
        receipt = (f'<a class="file-link" href="{base}/comprovante?v={row["version"]}">Baixar comprovante</a>'
                   if row["stage"] == "approved" else "")
        status_badge = ('<span class="badge">Substituída</span>'
                        if row["version"] != rows[0]["version"] and row["stage"] == "waiting"
                        else badge(row["stage"]))
        items.append(f"""<li class="version"><div class="version-head"><div><strong>Versão {row["version"]}</strong>
<small>Enviada em {stamp(row["sent"])}</small></div>{status_badge}</div>
{note}{delivery_reference(row)}{delivery_link(row, base=base)}{access}{review}{receipt}</li>""")
    return '<ol class="versions">' + "".join(items) + "</ol>"


class App:
    def __init__(self, dbfile, *, clock=time.time, send_code=None, agreement_demo=False,
                 attachments_demo=False, public_host=None, beta_allowlist=None):
        self.agreement_demo = agreement_demo
        self.attachments_demo = attachments_demo
        self.public_host = public_host
        self.beta_allowlist = beta_allowlist
        self.upload_slots = BoundedSemaphore(2)
        self.dbfile = dbfile
        self.clock = clock
        self.send_code = send_code
        self.code_key = bytes.fromhex(token())
        self.invite_key = invites.load_key(dbfile)
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA + auth.SCHEMA + review.SCHEMA + identity.SCHEMA + marketplace.SCHEMA
                             + notifications.SCHEMA + delivery_files.SCHEMA + scope_changes.SCHEMA + agreements.SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(projects)")}
            if "token" in columns and "invite_seed" not in columns:
                db.execute("ALTER TABLE projects RENAME COLUMN token TO invite_seed")
                ids = db.execute("SELECT id FROM projects").fetchall()
                for project in ids:
                    pid = project["id"]
                    db.execute("UPDATE projects SET invite_seed=?, expires=0 WHERE id=?", (token(), pid))
                    review.revoke(db, pid)
            if "client_email" not in columns:
                db.execute("ALTER TABLE projects ADD COLUMN client_email TEXT NOT NULL DEFAULT ''")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.dbfile, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db

    def __call__(self, env, start):
        def respond(status, content="", headers=(), content_type="text/html; charset=utf-8"):
            if content_type.startswith("text/html"):
                if theme in {"light", "dark"}:
                    content = content.replace('<html lang="pt-BR">',
                                              f'<html lang="pt-BR" data-theme="{theme}">', 1)
                if "<!--workspace-nav-->" in content and account:
                    content = content.replace("<!--workspace-nav-->",
                        workspace_nav(session, usage, mode, theme, path,
                                      show_switch=confirmed and path != "/modo", unread=unread), 1)
                section = nav_section(path)
                if section:
                    current = "page" if path == section and section != "/conta" else "location"
                    marker = f'data-nav="{section}"'
                    content = content.replace(marker, f'{marker} aria-current="{current}"', 1)
            body = content if isinstance(content, bytes) else content.encode("utf-8")
            start(status, [
                ("Content-Type", content_type), ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("X-Frame-Options", "DENY"),
                ("Content-Security-Policy", "default-src 'none'; style-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),
                *headers])
            return [body]

        def redirect(path, headers=()):
            return respond("303 See Other", headers=[("Location", path), *headers])

        def error(code, title, explanation, *, guest=False):
            return respond(code, page(title, '<section class="panel error"><p class="eyebrow">Entrega Clara</p>'
                f'<h1>{e(title)}</h1><p>{e(explanation)}</p></section>', guest=guest))

        cookies = auth.read_cookies(env.get("HTTP_COOKIE", ""))
        theme = cookies.get(auth.THEME, "system")
        path, method = env["PATH_INFO"], env["REQUEST_METHOD"]
        host = env.get("HTTP_HOST", "").lower()
        scheme = env["wsgi.url_scheme"]
        valid_origin = host == self.public_host and scheme == "https" if self.public_host else LOCAL_HOST.fullmatch(host)
        if not valid_origin:
            return error("400 Bad Request", "Endereço não permitido",
                         "Abra o Entrega Clara pelo endereço oficial deste ambiente.")

        now = int(self.clock())
        guest = GUEST_ROUTE.fullmatch(path)
        owner_path = PROJECT_ROUTE.fullmatch(path)
        client_path = CLIENT_ROUTE.fullmatch(path)
        market_path = marketplace.ROUTE.fullmatch(path)
        if path == "/style.css" and method == "GET":
            return respond("200 OK", (BASE / "style.css").read_text(encoding="utf-8"),
                           content_type="text/css; charset=utf-8")

        browser = cookies.get(auth.REVIEW)
        session = cookies.get(auth.SESSION)
        account = None
        secure = scheme == "https"
        confirmed = False
        unread = 0
        usage, mode = "both", None
        if session:
            with self.db() as db:
                account = auth.session_account(db, session, now)
                if account and self.beta_allowlist is not None and account["email"] not in self.beta_allowlist:
                    account = None
                if account:
                    confirmed = bool(db.execute("SELECT 1 FROM confirmed_accounts WHERE account_id=?",
                                                (account["id"],)).fetchone())
                    if confirmed:
                        unread = notifications.unread(db, account["id"])
                    usage, last_mode = identity.workspace(db, account["id"])
                    mode = last_mode if usage == "both" else usage
        owner = account["id"] if account else None
        form_token = cookies.get(auth.PREAUTH)
        account_paths = {"/entrar", "/cadastro", "/recuperar", "/recuperar/codigo", "/recuperar/senha"}
        profile_paths = {"/conta", "/conta/perfil", "/conta/codigo", "/conta/verificar"}

        if path in {"/entrar", "/cadastro", "/recuperar"} and method == "GET":
            if owner:
                return redirect("/")
            headers = []
            if not form_token:
                form_token = token()
                headers.append(auth.cookie(auth.PREAUTH, form_token, auth.FORM_AGE, secure=secure))
            content = self.recovery_view(form_token) if path == "/recuperar" else self.account_view(path, form_token)
            return respond("200 OK", content, headers)

        if path == "/como-funciona" and method == "GET":
            return respond("200 OK", page("Papel da plataforma", f"""<section class="hero compact">
<h1>Papel da plataforma</h1><p>O Entrega Clara facilita o contato e organiza os registros do projeto.</p></section>
<section class="panel"><h2>O que cabe a cada parte</h2><p>{e(agreement_views.PLATFORM)}</p>
<p>O aceite dos termos é distinto da aprovação de uma entrega. Nesta demonstração não há assinatura formal,
recebimento, custódia, estorno ou liberação de dinheiro.</p></section>""", session=session if owner else None))

        fields = {}
        upload = None
        if method == "POST":
            origin = env.get("HTTP_ORIGIN")
            fetch_site = env.get("HTTP_SEC_FETCH_SITE")
            cross_site = fetch_site == "cross-site"
            # A browser can send Origin: null with Referrer-Policy: no-referrer.
            private_same_origin = origin == "null" and fetch_site == "same-origin"
            if cross_site or (origin is not None and origin != f"{scheme}://{host}" and not private_same_origin):
                return error("403 Forbidden", "Origem não permitida",
                             "Abra o formulário diretamente no Entrega Clara.", guest=bool(guest))
            if guest:
                credential = browser
            elif owner:
                credential = session
            else:
                credential = form_token if path in account_paths else None
            if not credential:
                return error("403 Forbidden", "Sessão necessária", "Abra a página novamente.", guest=bool(guest))
            try:
                length = int(env.get("CONTENT_LENGTH") or "0")
                content_type = env.get("CONTENT_TYPE", "")
                kind = content_type.split(";", 1)[0].lower()
                multipart = bool(owner_path and owner_path[2] == "entregar" and kind == "multipart/form-data")
                if multipart and not self.attachments_demo:
                    return error("415 Unsupported Media Type", "Anexos desativados",
                                 "Use um link HTTPS com acesso restrito para entregar o material.")
                wide = market_path or (owner_path and owner_path[2] in {"entregar", "proposta", "alterar-escopo"}) or (
                    client_path and client_path[2] == "alterar-escopo")
                contract_form = (owner_path or client_path) and (owner_path or client_path)[2] == "contrato-publicar"
                limit = delivery_files.MAX_BODY_BYTES if multipart else 150_000 if contract_form else 80_000 if wide else 16_000
                if not 0 < length <= limit or (not multipart and kind != "application/x-www-form-urlencoded"):
                    raise ValueError
                if multipart:
                    # Don't read large bodies from unverified accounts or unrelated users.
                    with self.db() as db:
                        permitted = confirmed and db.execute(
                            "SELECT 1 FROM projects WHERE id=? AND owner=?", (owner_path[1], owner)
                        ).fetchone()
                    if not permitted:
                        return error("404 Not Found", "Projeto não encontrado",
                                     "Entre na conta responsável por este projeto.")
                    if not self.upload_slots.acquire(blocking=False):
                        return respond("503 Service Unavailable",
                                       page("Envios ocupados", "<h1>Envios ocupados</h1><p>Tente novamente em alguns segundos.</p>"),
                                       [("Retry-After", "5")])
                    try:
                        body = env["wsgi.input"].read(length)
                        if len(body) != length:
                            raise ValueError
                        fields, upload = delivery_files.parse_multipart(content_type, body)
                    finally:
                        self.upload_slots.release()
                else:
                    body = env["wsgi.input"].read(length)
                    if len(body) != length:
                        raise ValueError
                    form = parse_qs(body.decode("utf-8"), keep_blank_values=True,
                                    errors="strict", max_num_fields=8)
                    if any(len(v) != 1 for v in form.values()):
                        raise ValueError
                    fields = {k: v[0] if k == "password" else v[0].strip() for k, v in form.items()}
                if not hmac.compare_digest(fields.pop("csrf", "").encode(), form_key(credential, path).encode()):
                    return error("403 Forbidden", "Formulário inválido", "Volte à página e recarregue antes de tentar.", guest=bool(guest))
            except delivery_files.UploadError as exc:
                return error("400 Bad Request", "Confira o arquivo", str(exc))
            except ValueError:
                return error("400 Bad Request", "Não foi possível ler o formulário", "Volte e confira os dados.", guest=bool(guest))
        elif method != "GET":
            return error("405 Method Not Allowed", "Operação não disponível", "Abra o painel novamente.")

        if path in {"/recuperar/codigo", "/recuperar/senha"} and method == "POST":
            if owner:
                return redirect("/conta")
            email = auth.email_key(fields.get("email", ""))
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                record = db.execute("SELECT id,email FROM accounts WHERE email=?", (email,)).fetchone()
                if self.beta_allowlist is not None and email not in self.beta_allowlist:
                    record = None
                if path.endswith("/codigo"):
                    if record:
                        try:
                            identity.issue(db, record, "reset", form_token, now, self.code_key, self.send_code)
                        except review.MailUnavailable:
                            db.rollback()
                    return respond("200 OK", self.recovery_view(form_token,
                        "Se a conta existir e o envio estiver disponível, você receberá um código."))
                password = fields.get("password", "")
                if not 12 <= len(password) <= 128:
                    return respond("400 Bad Request", self.recovery_view(form_token,
                        "Use uma senha de 12 a 128 caracteres."))
                if not record or not identity.consume(db, record["id"], "reset", form_token,
                        fields.get("code", ""), now, self.code_key):
                    return respond("403 Forbidden", self.recovery_view(form_token, "Código inválido ou expirado."))
                identity.reset_password(db, record["id"], password, now)
            return redirect("/entrar", [auth.cookie(auth.PREAUTH, secure=secure)])

        if path in {"/entrar", "/cadastro"} and method == "POST":
            if owner:
                return redirect("/")
            email = auth.email_key(fields.get("email", ""))
            password = fields.get("password", "")
            if not email or not (12 <= len(password) <= 128):
                return respond("400 Bad Request", self.account_view(
                    path, form_token, "Confira o e-mail e use uma senha de 12 a 128 caracteres."))
            if self.beta_allowlist is not None and email not in self.beta_allowlist:
                if path == "/cadastro":
                    return respond("403 Forbidden", self.account_view(
                        path, form_token, "O cadastro da beta está disponível apenas para convidados."))
                return respond("401 Unauthorized", self.account_view(
                    path, form_token, "E-mail ou senha incorretos."))
            with self.db() as db:
                if path == "/cadastro":
                    profile = identity.profile_values(fields)
                    chosen_usage = fields.get("usage")
                    if chosen_usage not in identity.USAGES:
                        return respond("400 Bad Request", self.account_view(path, form_token,
                            "Escolha se você quer contratar, prestar serviços ou ambos."))
                    if not profile:
                        return respond("400 Bad Request", self.account_view(path, form_token,
                            "Informe seu nome e, se for empresa, o nome da empresa."))
                    account_id = auth.create_account(db, email, password, now)
                    if not account_id:
                        return respond("409 Conflict", self.account_view(
                            path, form_token, "Não foi possível criar a conta com esse e-mail. Tente entrar."))
                    identity.save_profile(db, account_id, profile)
                    identity.save_workspace(db, account_id, chosen_usage)
                else:
                    state, account_id = auth.check_login(db, email, password, now)
                    if state == "limited":
                        return respond("429 Too Many Requests", self.account_view(
                            path, form_token, "Muitas tentativas. Aguarde alguns minutos e tente novamente."),
                            [("Retry-After", str(auth.LOGIN_WINDOW))])
                    if not account_id:
                        return respond("401 Unauthorized", self.account_view(
                            path, form_token, "E-mail ou senha incorretos."))
                new_session = auth.start_session(db, account_id, now)
            return redirect("/", [
                auth.cookie(auth.SESSION, new_session, auth.SESSION_AGE, secure=secure),
                auth.cookie(auth.PREAUTH, secure=secure),
            ])

        if path == "/conta/modos" and method == "POST":
            chosen = fields.get("usage")
            if chosen not in identity.USAGES:
                return error("400 Bad Request", "Escolha como usar a conta", "Volte a Minha conta.")
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if not auth.session_account(db, session, now):
                    return redirect("/entrar")
                old_usage, last = identity.workspace(db, owner)
                remembered = (last if old_usage == "both" else old_usage) if chosen == "both" else None
                identity.save_workspace(db, owner, chosen, remembered)
            return redirect("/conta")

        if path in profile_paths:
            if not owner:
                return redirect("/entrar")
            with self.db() as db:
                if method == "POST":
                    db.execute("BEGIN IMMEDIATE")
                profile = db.execute("SELECT * FROM account_profiles WHERE account_id=?", (owner,)).fetchone()
                content = lambda message="": self.profile_view(session, account, profile, confirmed, usage, message)
                if path == "/conta" and method == "GET":
                    return respond("200 OK", content())
                if method == "POST" and path == "/conta/perfil":
                    values = identity.profile_values(fields)
                    if not values:
                        return respond("400 Bad Request", content("Confira o nome e o tipo de perfil."))
                    identity.save_profile(db, owner, values)
                    return redirect("/conta")
                if method == "POST" and path == "/conta/codigo" and not confirmed:
                    try:
                        sent = identity.issue(db, account, "verify", session, now, self.code_key, self.send_code)
                    except review.MailUnavailable:
                        db.rollback()
                        return respond("503 Service Unavailable", content("Envio de e-mail indisponível."))
                    message = "Confira seu e-mail." if sent else "Aguarde antes de solicitar outro código."
                    return respond("200 OK" if sent else "429 Too Many Requests", content(message))
                if method == "POST" and path == "/conta/verificar" and not confirmed:
                    if not identity.consume(db, owner, "verify", session, fields.get("code", ""), now, self.code_key):
                        return respond("403 Forbidden", content("Código inválido ou expirado."))
                    identity.confirm(db, owner, now)
                    return redirect("/conta")
            return redirect("/conta")

        if path == "/sair" and method == "POST":
            with self.db() as db:
                auth.close_session(db, session)
            return redirect("/entrar", [auth.cookie(auth.SESSION, secure=secure)])

        if path == "/aparencia":
            if not owner:
                return redirect("/entrar")
            if method == "POST":
                choice = fields.get("theme")
                if choice not in THEMES:
                    return error("400 Bad Request", "Escolha um tema", "Selecione Claro, Escuro ou Usar tema do dispositivo.")
                destination = theme_return(fields.get("return_to", path))
                return redirect(destination, [auth.cookie(auth.THEME, choice, 365 * 86400, secure=secure)])
            if method == "GET":
                return respond("200 OK", self.appearance(session, theme))

        inbox_area = path in {"/notificacoes", "/notificacoes/abrir", "/notificacoes/ler-todas"}
        account_area = inbox_area or market_path or client_path or path in {"/contratacoes", "/criar", "/projetos/novo", "/modo"}
        if account_area and not owner:
            return redirect("/entrar")
        if owner and not confirmed and not guest and (path == "/" or path.startswith("/projetos") or account_area):
            if method == "GET":
                return redirect("/conta")
            return error("403 Forbidden", "Confirme o e-mail da conta", "Abra Minha conta para confirmar seu e-mail.")

        if inbox_area:
            if method == "POST" and path != "/notificacoes":
                with self.db() as db:
                    db.execute("BEGIN IMMEDIATE")
                    if not auth.session_account(db, session, now):
                        return redirect("/entrar")
                    if path == "/notificacoes/ler-todas":
                        notifications.clear(db, owner, now)
                        return redirect("/notificacoes")
                    alert_id = fields.get("id", "")
                    destination = notifications.open_item(db, owner, int(alert_id), now) if re.fullmatch(
                        r"[0-9]{1,18}", alert_id) else None
                    if destination:
                        return redirect(destination)
                    return error("404 Not Found", "Notificação não encontrada", "Volte às notificações.")
            if method == "GET" and path == "/notificacoes":
                with self.db() as db:
                    inbox = notifications.items(db, owner)
                    reminders = notifications.approaching_review(db, owner, now)
                return respond("200 OK", self.inbox_view(session, inbox, reminders))
            return error("405 Method Not Allowed", "Operação não disponível", "Volte às notificações.")

        if path == "/modo":
            if method == "GET":
                if usage != "both":
                    return redirect("/")
                return respond("200 OK", page("Escolher modo", f"""<section class="panel mode-intro">
<p class="eyebrow">SEU ESPAÇO DE TRABALHO</p><h1>Como você quer entrar?</h1>
<p>Escolha um modo para começar. Você pode alternar a qualquer momento pelo topo da página.</p>
{mode_selector(session, mode, onboarding=True)}</section>""", session=session))
            selected = fields.get("mode")
            if selected not in identity.MODES:
                return error("400 Bad Request", "Modo inválido", "Escolha Contratante ou Freelancer.")
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if not auth.session_account(db, session, now):
                    return redirect("/entrar")
                current_usage, _ = identity.workspace(db, owner)
                if current_usage != "both":
                    return error("403 Forbidden", "Este modo não está ativo",
                                 "Em Minha conta, você pode escolher usar os dois modos.")
                identity.save_workspace(db, owner, current_usage, selected)
            return redirect("/")

        if market_path:
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE" if method == "POST" else "BEGIN")
                if method == "POST" and not auth.session_account(db, session, now):
                    return redirect("/entrar")
                return marketplace.handle(db, path, method, fields, owner, session, now,
                                          page=page, e=e, hidden=hidden, label=label, proposal_values=proposal_values,
                                          stamp=stamp, respond=respond, redirect=redirect, error=error, mode=mode)

        if path == "/contratacoes" and method == "GET":
            with self.db() as db:
                projects = db.execute("""SELECT p.id,p.title FROM projects p JOIN project_clients c ON c.project=p.id
                    WHERE c.account=? AND p.owner<>c.account ORDER BY c.linked DESC,p.id DESC""", (owner,)).fetchall()
            items = "".join(f'<li><a href="/contratacoes/{p["id"]}"><strong>{e(p["title"])}</strong></a></li>' for p in projects)
            listing = f'<ul class="project-list">{items}</ul>' if items else "<p>Nenhum projeto para revisar ainda.</p>"
            return respond("200 OK", page("Minhas contratações", f"""<section class="hero compact">
<h1>Minhas contratações</h1><p>Acompanhe os projetos em que você contratou o serviço.</p>
<p><a class="button-link" href="/criar">Criar novo</a></p></section>
<div class="grid"><section class="panel"><h2>Projetos para revisar</h2>{listing}</section>
<section class="panel"><h2>Anúncios e propostas</h2><p><a href="/oportunidades/minhas">Meus anúncios</a></p>
<p><a href="/negociacoes">Ver propostas recebidas</a></p></section></div>""", session=session))

        if path == "/projetos/importar" and method == "POST":
            legacy = cookies.get(auth.LEGACY)
            if legacy:
                with self.db() as db:
                    db.execute("UPDATE projects SET owner=? WHERE owner=?", (owner, digest(legacy)))
            return redirect("/", [auth.cookie(auth.LEGACY, secure=secure)])

        if path == "/" and method == "GET":
            if not owner:
                return redirect("/entrar")
            if mode is None:
                return redirect("/modo")
            if mode == "hire":
                with self.db() as db:
                    listings = db.execute("""SELECT id,title,closed FROM opportunities WHERE hirer=?
                        ORDER BY published DESC,id DESC LIMIT 10""", (owner,)).fetchall()
                return respond("200 OK", self.hire_dashboard(session, listings))
            with self.db() as db:
                legacy = cookies.get(auth.LEGACY)
                can_import = legacy and db.execute(
                    "SELECT 1 FROM projects WHERE owner=? LIMIT 1", (digest(legacy),)
                ).fetchone()
                projects = db.execute("""SELECT p.*, COALESCE(
                    (SELECT stage FROM deliveries d WHERE d.project=p.id ORDER BY version DESC LIMIT 1),
                    'draft') AS stage FROM projects p WHERE owner=? ORDER BY created DESC, id DESC""", (owner,)).fetchall()
            return respond("200 OK", self.dashboard(session, projects, account["email"], can_import))

        if path == "/criar" and method == "GET":
            return respond("200 OK", self.create_options(session))
        if path == "/projetos/novo" and method == "GET":
            return respond("200 OK", self.private_form(session))

        if path == "/projetos" and method == "POST":
            title, client = fields.get("title", ""), fields.get("client", "")
            email = auth.email_key(fields.get("client_email", ""))
            if not (1 <= len(title) <= 100 and 1 <= len(client) <= 80 and email):
                return error("400 Bad Request", "Confira os dados do projeto", "Informe o nome do projeto, o nome e o e-mail do cliente.")
            if email == account["email"]:
                return error("400 Bad Request", "Use o e-mail do cliente", "O freelancer e o cliente precisam ser partes distintas.")
            if self.beta_allowlist is not None and email not in self.beta_allowlist:
                return error("403 Forbidden", "Cliente ainda não convidado", "Use um endereço autorizado nesta beta.")
            project_id = token()[:24]
            with self.db() as db:
                db.execute("""INSERT INTO projects (id,owner,title,client,invite_seed,expires,created,client_email)
                              VALUES (?,?,?,?,?,?,?,?)""",
                           (project_id, owner, title, client, token(), now + WEEK, now, email))
            return redirect(f"/projetos/{project_id}")

        if owner_path or guest or client_path:
            is_guest = bool(guest)
            is_client = bool(client_path)
            ident, operation = (guest or client_path or owner_path).groups()
            if not is_guest and not owner:
                return error("404 Not Found", "Projeto não encontrado", "Entre na conta responsável por este projeto.")
            with self.db() as db:
                db.execute("BEGIN IMMEDIATE" if method == "POST" else "BEGIN")
                if method == "POST" and not is_guest and not auth.session_account(db, session, now):
                    return redirect("/entrar")
                if is_guest:
                    project = db.execute("SELECT * FROM projects WHERE id=? AND expires>?",
                                         (ident[:24], now)).fetchone()
                    if project and not invites.matches(self.invite_key, project, ident):
                        project = None
                elif is_client:
                    project = db.execute("""SELECT p.* FROM projects p JOIN project_clients c ON c.project=p.id
                        WHERE p.id=? AND c.account=? AND p.owner<>c.account AND p.client_email=?""",
                        (ident, owner, account["email"])).fetchone()
                else:
                    project = db.execute("SELECT * FROM projects WHERE id=? AND owner=?", (ident, owner)).fetchone()
                if project is None:
                    return error("404 Not Found", "Link não disponível", "O link pode ter expirado ou sido trocado. Peça um novo ao responsável." if is_guest else "Entre na conta responsável por este projeto.", guest=is_guest)
                pid = project["id"]
                holder = db.execute("SELECT account FROM project_clients WHERE project=?", (pid,)).fetchone()
                hire = db.execute("SELECT negotiation FROM hires WHERE project=?", (pid,)).fetchone()
                owner_mail = db.execute("SELECT email FROM accounts WHERE id=?", (project["owner"],)).fetchone()
                distinct = not owner_mail or owner_mail["email"] != project["client_email"]
                claimable = False
                if is_guest:
                    if not project["client_email"] or not distinct or hire or (
                            self.beta_allowlist is not None and project["client_email"] not in self.beta_allowlist):
                        return error("404 Not Found", "Link não disponível",
                                     "Peça um novo convite ao responsável.", guest=True)
                    gate_path = f"/revisao/{ident}"
                    allowed = review.allowed(db, pid, browser, now)
                    if method == "GET" and operation is None and not allowed:
                        headers = []
                        if not browser:
                            browser = token()
                            headers.append(auth.cookie(auth.REVIEW, browser, review.BROWSER_AGE, secure=secure))
                        return respond("200 OK", self.review_gate(gate_path, browser), headers)
                    if method == "POST" and operation in {"codigo", "verificar"}:
                        if allowed:
                            return redirect(gate_path)
                        if operation == "codigo":
                            try:
                                wait = review.issue(db, project, browser, now, self.code_key, self.send_code)
                            except review.MailUnavailable:
                                db.rollback()
                                return respond("503 Service Unavailable", self.review_gate(
                                    gate_path, browser, "O envio do código não está disponível neste ambiente."))
                            if wait:
                                return respond("429 Too Many Requests", self.review_gate(
                                    gate_path, browser, "Aguarde antes de pedir outro código."),
                                    [("Retry-After", str(wait))])
                            return respond("200 OK", self.review_gate(
                                gate_path, browser, "Confira a mensagem enviada ao e-mail cadastrado."))
                        if review.verify(db, project, browser, fields.get("code", ""), now, self.code_key):
                            return redirect(gate_path)
                        return respond("403 Forbidden", self.review_gate(
                            gate_path, browser, "Código inválido ou expirado. Se precisar, solicite outro."))
                    if not allowed:
                        return error("403 Forbidden", "Confirme seu acesso", "Volte ao convite para verificar o e-mail.", guest=True)
                    claimable = bool(confirmed and owner != project["owner"] and account["email"] == project["client_email"]
                                     and (holder is None or holder["account"] == owner))
                    if method == "POST" and operation == "vincular":
                        if not claimable or not auth.session_account(db, session, now):
                            return error("403 Forbidden", "Não foi possível vincular", "Entre com a conta verificada que recebeu o convite.", guest=True)
                        db.execute("INSERT INTO project_clients VALUES (?,?,?) ON CONFLICT(project) DO NOTHING", (pid, owner, now))
                        return redirect(f"/contratacoes/{pid}")
                elif method == "POST" and operation == "destinatario":
                    email = auth.email_key(fields.get("client_email", ""))
                    if not email:
                        return error("400 Bad Request", "Confira o e-mail do cliente", "Informe um endereço válido.")
                    if email == account["email"]:
                        return error("400 Bad Request", "Use o e-mail do cliente", "O freelancer e o cliente precisam ser partes distintas.")
                    if self.beta_allowlist is not None and email not in self.beta_allowlist:
                        return error("403 Forbidden", "Cliente ainda não convidado", "Use um endereço autorizado nesta beta.")
                    if email != project["client_email"]:
                        if holder or recipient_has_history(db, pid):
                            return error("409 Conflict", "Destinatário não pode ser trocado",
                                         "Este projeto já tem histórico compartilhado. Crie um novo projeto para outro cliente.")
                        db.execute("UPDATE projects SET client_email=?, invite_seed=?, expires=? WHERE id=?",
                                   (email, token(), now + WEEK, pid))
                        review.revoke(db, pid)
                        db.execute("UPDATE proposal_versions SET revoked=? WHERE project=? AND revoked IS NULL", (now, pid))
                    return redirect(f"/projetos/{pid}")
                contract_panel = ""
                contract_base = f"/{'contratacoes' if is_client else 'projetos'}/{pid}"
                contract_available = bool(not is_guest and self.agreement_demo and holder and owner_mail
                    and project["client_email"].endswith("@example.com") and owner_mail["email"].endswith("@example.com")
                    and agreements.can_access(db, pid, owner))
                if contract_available:
                    contract_panel = f'<section class="panel"><h2>Contrato do projeto</h2><p>Minuta de teste e confirmação dos termos em separado.</p><a class="button-link" href="{contract_base}/contrato">Abrir contrato do projeto</a></section>'
                if operation in CONTRACT_OPS:
                    if not contract_available:
                        return error("404 Not Found", "Contrato não encontrado", "A minuta de teste só fica disponível a participantes verificados.")
                    original = db.execute("""SELECT v.* FROM hires h JOIN negotiation_versions v
                       ON v.negotiation=h.negotiation AND v.version=h.version WHERE h.project=?""",
                       (pid,)).fetchone() if hire else db.execute("""SELECT * FROM proposal_versions
                       WHERE project=? AND revoked IS NULL AND owner_accepted IS NOT NULL
                       AND client_accepted IS NOT NULL ORDER BY version DESC LIMIT 1""", (pid,)).fetchone()
                    return self.contract_route(db, project, contract_base, method, operation, fields, owner, session, now,
                                               is_client, original, env, respond, redirect, error)
                shared = db.execute("""SELECT * FROM proposal_versions WHERE project=?
                    AND revoked IS NULL ORDER BY version DESC LIMIT 1""", (pid,)).fetchone()
                if hire and method == "POST" and operation in {"proposta", "proposta-publicar", "proposta-aceitar", "aceitar-proposta", "renovar"}:
                    return error("409 Conflict", "Projeto de uma contratação", "Consulte a proposta aceita em Negociações.")
                if method == "POST" and operation == "proposta-publicar":
                    draft = db.execute("SELECT * FROM proposals WHERE project=?", (pid,)).fetchone()
                    if not distinct or not draft or not project["client_email"]:
                        return error("409 Conflict", "Proposta ainda não está pronta", "Salve o rascunho e confirme o destinatário.")
                    values = tuple(draft[k] for k in ("scope", "due", "cents", "terms"))
                    if shared and values == tuple(shared[k] for k in ("scope", "due", "cents", "terms")):
                        return redirect(f"/projetos/{pid}#proposta")
                    version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM proposal_versions WHERE project=?", (pid,)).fetchone()[0]
                    db.execute("""INSERT INTO proposal_versions (project,version,scope,due,cents,terms,shared)
                        VALUES (?,?,?,?,?,?,?)""", (pid, version, *values, now))
                    return redirect(f"/projetos/{pid}#proposta")
                if method == "POST" and operation in {"proposta-aceitar", "aceitar-proposta"}:
                    if not distinct:
                        return error("409 Conflict", "As partes precisam ser distintas", "Cadastre o e-mail correto do cliente.")
                    if not shared or fields.get("version") != str(shared["version"]):
                        return error("409 Conflict", "A proposta foi atualizada",
                                     "Reabra a página para conferir a versão atual.", guest=is_guest)
                    column = "client_accepted" if is_guest or is_client else "owner_accepted"
                    db.execute(f"UPDATE proposal_versions SET {column}=COALESCE({column},?) WHERE project=? AND version=?",
                               (now, pid, shared["version"]))
                    area = "revisao" if is_guest else "contratacoes" if is_client else "projetos"
                    return redirect(f"/{area}/{ident}#proposta")
                rows = db.execute("""SELECT d.*,f.name AS file_name,f.sha256 AS file_hash,
                    i.reported AS access_reported,i.resolved AS access_resolved,a.reviewer,
                    COALESCE(m.kind,CASE WHEN f.name IS NULL THEN 'link' ELSE 'file' END) AS material_kind,
                    COALESCE(m.release_ref,'') AS release_ref, COALESCE(m.video_url,'') AS video_url
                    FROM deliveries d LEFT JOIN delivery_files f USING(project,version)
                    LEFT JOIN delivery_access_issues i USING(project,version)
                    LEFT JOIN delivery_approvals a USING(project,version)
                    LEFT JOIN delivery_material m USING(project,version)
                    WHERE d.project=? ORDER BY d.version DESC""", (pid,)).fetchall()
                rows = [dict(row, download_allowed=self.attachments_demo) for row in rows]
                current = rows[0] if rows else None
                issue_open = current and current["access_reported"] is not None and current["access_resolved"] is None
                area = "revisao" if is_guest else "contratacoes" if is_client else "projetos"
                base = f"/{area}/{ident}"
                if method == "GET" and operation in {"material", "comprovante"}:
                    versions = [env.get("QUERY_STRING", "")[2:]] if re.fullmatch(r"v=[0-9]{1,9}", env.get("QUERY_STRING", "")) else []
                    selected = next((r for r in rows if versions == [str(r["version"])]), None)
                    if selected is None:
                        return error("404 Not Found", "Versão não encontrada", "Confira o histórico.", guest=is_guest)
                    if operation == "material" and selected["file_name"] and self.attachments_demo:
                        item = delivery_files.lookup(db, pid, selected["version"])
                        headers = [h for h in delivery_files.download_headers(item)
                                   if h[0].lower() not in {"content-type", "cache-control", "x-content-type-options", "content-length"}]
                        return respond("200 OK", item["data"], headers, "application/octet-stream")
                    if operation == "comprovante" and selected["stage"] == "approved":
                        receipt = self.approval_receipt(project, selected)
                        return respond("200 OK", receipt, [("Content-Disposition", 'attachment; filename="comprovante-entrega.txt"')],
                                       "text/plain; charset=utf-8")
                    return error("404 Not Found", "Arquivo não encontrado", "Confira o histórico.", guest=is_guest)
                if method == "POST" and operation in {"problema-acesso", "acesso-resolvido"}:
                    if not current or current["stage"] != "waiting" or fields.get("version") != str(current["version"]):
                        return error("409 Conflict", "Essa versão já mudou", "Reabra a entrega atual.", guest=is_guest)
                    version = current["version"]
                    if operation == "problema-acesso":
                        if current["file_name"]:
                            return error("409 Conflict", "Arquivo anexado", "Use o botão de download ou descreva a dificuldade no comentário.", guest=is_guest)
                        updated = db.execute("""INSERT INTO delivery_access_issues VALUES(?,?,?,NULL)
                            ON CONFLICT(project,version) DO UPDATE SET reported=excluded.reported,resolved=NULL
                            WHERE delivery_access_issues.resolved IS NOT NULL""", (pid,version,now))
                        if updated.rowcount:
                            notifications.add(db, project["owner"], "access_issue", "owner", pid, now)
                    else:
                        updated = db.execute("""UPDATE delivery_access_issues SET resolved=?
                            WHERE project=? AND version=? AND resolved IS NULL""", (now,pid,version))
                        if updated.rowcount:
                            notifications.add(db, project["owner"], "access_restored", "owner", pid, now)
                    return redirect(base)
                scope_panel = ""
                if not is_guest and holder and (operation in {"alterar-escopo", "decidir-escopo"} or
                                                (method == "GET" and operation is None)):
                    original = db.execute("""SELECT v.* FROM hires h JOIN negotiation_versions v
                       ON v.negotiation=h.negotiation AND v.version=h.version WHERE h.project=?""",
                       (pid,)).fetchone() if hire else None
                    if not hire and shared and shared["owner_accepted"] is not None and shared["client_accepted"] is not None:
                        original = shared
                    if original:
                        try:
                            amendments = scope_changes.list_changes(db, pid, owner)
                            if method == "POST":
                                other = project["owner"] if is_client else holder["account"]
                                target = "owner" if is_client else "client"
                                if operation == "alterar-escopo":
                                    new_terms = proposal_values(fields)
                                    active = next((row for row in amendments if row["status"] == "accepted"), original)
                                    if new_terms == tuple(active[k] for k in ("scope","due","cents","terms")):
                                        raise scope_changes.ChangeConflict("Altere pelo menos um termo do combinado atual.")
                                    scope_changes.propose(db, pid, owner, new_terms, now)
                                    notifications.add(db, other, "scope_proposal", target, pid, now)
                                else:
                                    scope_changes.decide(db, pid, owner, fields.get("version"), fields.get("decision"), now)
                                    notifications.add(db, other, "scope_decision", target, pid, now)
                                return redirect(base + "#combinado")
                            scope_panel = self.scope_panel(base, session, owner, original, amendments)
                        except scope_changes.ChangeNotFound:
                            if method == "POST":
                                return error("404 Not Found", "Alteração não disponível", "Confira o projeto e a sua conta.")
                        except scope_changes.ChangeConflict as exc:
                            return error("409 Conflict", "Alteração não registrada", str(exc))
                        except scope_changes.InvalidChange as exc:
                            return error("400 Bad Request", "Confira a alteração", str(exc))
                if method == "GET" and operation is None:
                    if is_guest or is_client:
                        content = self.client_view(project, rows, session if is_client else browser, shared,
                                                   signed_in=is_client, claimable=claimable and holder is None, hire=hire,
                                                   guest_id=ident if is_guest else None, scope_panel=scope_panel,
                                                   contract_panel=contract_panel)
                    else:
                        draft = db.execute("SELECT * FROM proposals WHERE project=?", (pid,)).fetchone()
                        content = self.project_view(session, project, rows, now, draft, shared, hire=hire,
                                                    linked=bool(holder), recipient_locked=bool(rows or shared or recipient_has_history(db, pid)),
                                                    same_recipient=not distinct, scope_panel=scope_panel,
                                                    contract_panel=contract_panel)
                    return respond("200 OK", content)
                if method == "POST" and operation == "proposta":
                    values = proposal_values(fields)
                    if not values:
                        return error("400 Bad Request", "Confira o rascunho",
                                     "Informe escopo, uma data válida e um valor positivo em reais.")
                    db.execute("""INSERT INTO proposals VALUES (?,?,?,?,?,?)
                        ON CONFLICT(project) DO UPDATE SET scope=excluded.scope, due=excluded.due,
                        cents=excluded.cents, terms=excluded.terms, updated=excluded.updated""",
                        (pid, *values, now))
                    return redirect(f"/projetos/{pid}#proposta")
                if method == "POST" and operation == "renovar":
                    db.execute("UPDATE projects SET invite_seed=?, expires=? WHERE id=?", (token(), now + WEEK, pid))
                    review.revoke(db, pid)
                    return redirect(f"/projetos/{pid}")
                if method == "POST" and operation == "entregar":
                    if current and current["stage"] != "changes" and not issue_open:
                        return error("409 Conflict", "A revisão ainda não permite uma nova versão", "Só é possível enviar uma nova versão depois de um pedido de ajuste.")
                    link, note = fields.get("link", ""), fields.get("note", "")
                    kind = fields.get("material_kind") or ("file" if upload else "link")
                    release_ref, video_url = fields.get("release_ref", ""), fields.get("video_url", "")
                    if kind not in MATERIAL_KINDS or len(note) > 1000 or (
                            release_ref and (len(release_ref) > 120 or not release_ref.isprintable())):
                        return error("400 Bad Request", "Confira o material",
                                     "Escolha um tipo, uma referência de até 120 caracteres e uma nota de até 1.000.")
                    if kind == "file":
                        if not self.attachments_demo:
                            return error("415 Unsupported Media Type", "Anexos desativados",
                                         "Use um link HTTPS com acesso restrito para entregar o material.")
                        if not upload or link or video_url:
                            return error("400 Bad Request", "Confira o arquivo", "Selecione um arquivo sem preencher os campos de link.")
                    elif upload or not is_https_link(link) or (
                            video_url and (kind != "site" or video_url == link or not is_https_link(video_url))):
                        return error("400 Bad Request", "Confira os links",
                                     "Use um link HTTPS para o material. Somente Site aceita um vídeo complementar.")
                    if kind == "site" and not release_ref:
                        return error("400 Bad Request", "Informe a versão do site",
                                     "Use a versão publicada, a tag ou a referência da release para identificar o que foi entregue.")
                    if upload and not delivery_files.has_capacity(db, pid, owner, len(upload.data)):
                        return error("409 Conflict", "Limite de anexos atingido",
                                     "Use um link HTTPS com acesso restrito ou fale com o responsável pelo ambiente de teste.")
                    version = (current["version"] + 1) if current else 1
                    db.execute("""INSERT INTO deliveries (project,version,link,note,stage,sent)
                        VALUES (?,?,?,?,'waiting',?)""", (pid, version, link, note, now))
                    db.execute("INSERT INTO delivery_material VALUES (?,?,?,?,?)",
                               (pid, version, kind, release_ref, video_url))
                    if upload:
                        delivery_files.store(db, pid, version, upload)
                    if issue_open:
                        db.execute("UPDATE delivery_access_issues SET resolved=? WHERE project=? AND version=?",
                                   (now, pid, current["version"]))
                    if holder:
                        notifications.add(db, holder["account"], "delivery", "client", pid, now)
                    return redirect(f"/projetos/{pid}")
                if method == "POST" and operation in {"responder", "aprovar-entrega"}:
                    decision = "approved" if operation == "aprovar-entrega" else fields.get("decision", "")
                    feedback = fields.get("feedback", "")
                    if decision not in {"approved", "changes"} or len(feedback) > 1000 or (decision == "changes" and not feedback):
                        return error("400 Bad Request", "Confira a resposta", "Para pedir ajustes, descreva o que falta em até 1.000 caracteres.", guest=True)
                    if not current or current["stage"] != "waiting" or fields.get("version") != str(current["version"]):
                        return error("409 Conflict", "Essa versão já mudou", "Reabra o link para ver a versão atual.", guest=True)
                    if decision == "approved" and issue_open:
                        return error("409 Conflict", "O acesso ainda está pendente",
                                     "Confirme que consegue abrir o material antes de aprovar.", guest=is_guest)
                    if operation == "responder" and decision == "approved":
                        return respond("200 OK", self.approval_confirmation(
                            project, current, base, session if is_client else browser,
                            feedback, signed_in=is_client))
                    db.execute("UPDATE deliveries SET stage=?,feedback=?,reviewed=? WHERE project=? AND version=?",
                               (decision, feedback, now, pid, current["version"]))
                    if issue_open:
                        db.execute("UPDATE delivery_access_issues SET resolved=? WHERE project=? AND version=?",
                                   (now,pid,current["version"]))
                    if decision == "approved":
                        reviewer = ("Conta do contratante: " + (db.execute(
                            "SELECT name FROM account_profiles WHERE account_id=?", (owner,)).fetchone()
                            or [project["client"]])[0]) if is_client else "Convidado verificado"
                        db.execute("INSERT INTO delivery_approvals VALUES (?,?,?)", (pid,current["version"],reviewer))
                    notifications.add(db, project["owner"], "approved" if decision == "approved" else "revision",
                                      "owner", pid, now)
                    return redirect(base)
        return error("404 Not Found", "Página não encontrada", "Confira o endereço.", guest=bool(guest))

    @staticmethod
    def contract_route(db, project, base, method, operation, fields, actor, session, now,
                       is_client, original, env, respond, redirect, error):
        pid = project["id"]
        destination = base + "/contrato"
        try:
            rows = agreements.list_versions(db, pid, actor)
            latest = rows[0] if rows else None
            if method == "GET" and operation in {"contrato", "contrato-baixar"}:
                query = env.get("QUERY_STRING", "")
                if query and not re.fullmatch(r"v=[1-9][0-9]{0,8}", query):
                    return error("404 Not Found", "Versão não encontrada", "Abra o histórico do contrato.")
                row = next((item for item in rows if str(item["version"]) == query[2:]), None) if query else latest
                if query and row is None:
                    return error("404 Not Found", "Versão não encontrada", "Abra o histórico do contrato.")
                if operation == "contrato-baixar":
                    if row is None:
                        return error("404 Not Found", "Minuta indisponível", "Abra o contrato do projeto.")
                    return respond("200 OK", agreement_views.download(row, latest, stamp),
                        [("Content-Disposition", f'attachment; filename="contrato-teste-v{row["version"]}.txt"')],
                        "text/plain; charset=utf-8")
                return respond("200 OK", agreement_views.render(base, session, rows, row, not is_client, original,
                    page=page, hidden=hidden, stamp=stamp, money=marketplace.money, day=marketplace.day))
            if method == "POST" and operation in {"contrato-publicar", "contrato-confirmar"}:
                parties = agreements.parties(db, pid, actor)
                if operation == "contrato-publicar":
                    if is_client:
                        raise agreements.AgreementNotFound("Só o freelancer pode disponibilizar a minuta.")
                    new_body = agreement_views.compose(project["title"], parties, fields)
                    row = agreements.publish(db, pid, actor, new_body, now)
                    if not latest or latest["version"] != row["version"]:
                        notifications.add(db, parties["client_id"], "contract_pending", "client", pid, now)
                else:
                    if fields.get("ack") != "sim":
                        raise agreements.InvalidAgreement("Leia a minuta e marque a confirmação antes de continuar.")
                    prior = latest["client_accepted" if is_client else "owner_accepted"] if latest else None
                    row = agreements.confirm(db, pid, actor, fields.get("version"), fields.get("sha256"), now)
                    if prior is None:
                        other = parties["owner_id"] if is_client else parties["client_id"]
                        kind = "contract_final" if agreement_views.is_final(row) else "contract_partial"
                        notifications.add(db, other, kind, "owner" if is_client else "client", pid, now)
                return redirect(destination)
        except agreements.AgreementNotFound:
            return error("404 Not Found", "Contrato não encontrado", "A minuta de teste só fica disponível a participantes verificados.")
        except agreements.AgreementConflict as exc:
            return error("409 Conflict", "Confirmação não registrada", str(exc))
        except ValueError as exc:
            return error("400 Bad Request", "Confira a minuta", str(exc))
        return error("405 Method Not Allowed", "Operação não disponível", "Abra o contrato do projeto.")

    @staticmethod
    def inbox_view(session, inbox, reminders):
        action = "/notificacoes/abrir"
        clear = "/notificacoes/ler-todas"
        rows = "".join(f"""<li class="version">
<div><strong>{e(notifications.LABELS[item["kind"]])}</strong>
<small>{stamp(item["created"])} · {"Nova" if item["read_at"] is None else "Lida"}</small></div>
<form method="post" action="{action}">{hidden(session, action)}
<input type="hidden" name="id" value="{item["id"]}"><button>Abrir atualização</button></form></li>"""
                       for item in inbox)
        due = "".join(f'<li><a href="/contratacoes/{item["id"]}"><strong>{e(item["title"])}</strong></a>'
                      f' <small>Revisão sugerida até {stamp(item["sent"] + REVIEW_WINDOW)}</small></li>'
                      for item in reminders)
        reminder_panel = f'<section class="panel"><h2>Revisões próximas ou atrasadas</h2><ul>{due}</ul></section>' if due else ""
        mark = (f'<form method="post" action="{clear}">{hidden(session, clear)}'
                '<button class="secondary">Marcar todas como lidas</button></form>') if any(
                    item["read_at"] is None for item in inbox) else ""
        messages = f'<ol class="versions">{rows}</ol>' if rows else '<p>Nenhuma atualização por enquanto.</p>'
        return page("Notificações", f"""<section class="hero compact"><h1>Notificações</h1>
<p>Acompanhe mudanças nas suas propostas, projetos e entregas.</p></section>{reminder_panel}
<section class="panel notification-list"><h2>Atualizações</h2>{mark}{messages}</section>""", session=session)

    @staticmethod
    def account_view(path, form_token, message=""):
        signup = path == "/cadastro"
        title = "Criar conta" if signup else "Entrar"
        intro = ("Crie sua conta local para guardar seus projetos."
                 if signup else "Entre para acompanhar suas entregas e aprovações.")
        alternative = ('Já tem conta? <a href="/entrar">Entrar</a>' if signup
                       else 'Ainda não tem conta? <a href="/cadastro">Criar conta</a>')
        alert = f'<p class="notice" role="alert">{e(message)}</p>' if message else ""
        extras = App.profile_fields() + usage_fields() if signup else ""
        recovery = "" if signup else '<p><a href="/recuperar">Esqueci minha senha</a></p>'
        password_kind = "new-password" if signup else "current-password"
        return page(title, f"""<div class="grid auth-layout">
<section class="hero compact"><p class="eyebrow">Área do freelancer</p>
<h1>Entregue com clareza.</h1><p>Organize as versões, concentre os pedidos de ajuste e mantenha um registro do que foi aprovado.</p></section>
<section class="panel"><h2>{title}</h2><p>{intro}</p>{alert}
<form method="post" action="{path}">{hidden(form_token, path)}
{label("E-mail", "email", 254, kind="email", autocomplete="username")}
{label("Senha", "password", 128, kind="password", autocomplete=password_kind, placeholder="12 a 128 caracteres" if signup else "")}
{extras}<button>{title}</button></form><p>{alternative}</p>{recovery}</section></div>""")

    @staticmethod
    def profile_fields(profile=None):
        name = profile["name"] if profile else ""
        business = profile["business"] if profile else ""
        kind = profile["kind"] if profile else "freelancer"
        company = " selected" if kind == "empresa" else ""
        return f"""<label>Seu nome (ou responsável da empresa)
<input name="name" value="{e(name)}" maxlength="100" autocomplete="name" required></label>
<label>Como você se apresenta<select name="profile_kind">
<option value="freelancer">Pessoa física</option><option value="empresa"{company}>Empresa</option></select></label>
<label>Nome comercial ou da empresa
<input name="business" value="{e(business)}" maxlength="120" autocomplete="organization"
 placeholder="Obrigatório para perfil de empresa"></label>"""

    @staticmethod
    def profile_view(session, account, profile, confirmed, usage, message=""):
        notice = f'<p class="notice" role="status">{e(message)}</p>' if message else ""
        status = "<p>E-mail confirmado.</p>" if confirmed else f"""<p>Confirme o e-mail para acessar seus projetos.</p>
<form method="post" action="/conta/codigo">{hidden(session, "/conta/codigo")}<button>Solicitar código</button></form>
<form method="post" action="/conta/verificar">{hidden(session, "/conta/verificar")}
{App.code_field()}<button>Confirmar código</button></form>"""
        return page("Minha conta", f"""<section class="hero compact"><p class="eyebrow">Área de trabalho</p>
<h1>Minha conta</h1><p>{e(account["email"])}</p>
<p>Com este mesmo login, você pode contratar e prestar serviços.</p></section>
<div class="grid"><section class="panel"><h2>Perfil</h2>
<form method="post" action="/conta/perfil">{hidden(session, "/conta/perfil")}
{App.profile_fields(profile)}<button>Salvar perfil</button></form>
<form method="post" action="/conta/modos">{hidden(session, "/conta/modos")}
{usage_fields(usage)}<button>Salvar modos de uso</button></form></section>
<section class="panel"><h2>Verificação do e-mail</h2>{notice}{status}</section></div>""", session=session)

    @staticmethod
    def code_field():
        return ('<label>Código de 8 dígitos<input name="code" inputmode="numeric" '
                'autocomplete="one-time-code" minlength="8" maxlength="8" required></label>')

    @staticmethod
    def recovery_view(form_token, message=""):
        notice = f'<p class="notice" role="status">{e(message)}</p>' if message else ""
        email = label("E-mail da conta", "email", 254, kind="email", autocomplete="username")
        return page("Recuperar acesso", f"""<section class="panel gate">
<h1>Recuperar acesso</h1><p>Solicite um código e redefina a senha no mesmo navegador.</p>{notice}
<form method="post" action="/recuperar/codigo">{hidden(form_token, "/recuperar/codigo")}{email}
<button class="secondary">Solicitar código</button></form>
<form method="post" action="/recuperar/senha">{hidden(form_token, "/recuperar/senha")}{email}{App.code_field()}
{label("Nova senha", "password", 128, kind="password", autocomplete="new-password")}
<button>Redefinir senha</button></form><p><a href="/entrar">Voltar</a></p></section>""")

    @staticmethod
    def hire_dashboard(session, listings):
        items = "".join(
            f'<li><a href="/oportunidades/{row["id"]}"><strong>{e(row["title"])}</strong>'
            f'<span class="badge">{"Aberto" if row["closed"] is None else "Encerrado"}</span></a></li>'
            for row in listings
        )
        results = (f'<ul class="project-list">{items}</ul>' if items else
                   '<p>Seus anúncios vão aparecer aqui depois que você publicar.</p>')
        return page("Painel do contratante", f"""<section class="workspace-banner hire-banner">
<div class="banner-copy"><p class="banner-label">MODO CONTRATANTE</p>
<h1>Encontre quem pode fazer o trabalho.</h1>
<p>Publique uma oportunidade, compare propostas em privado e acompanhe o que contratou.</p>
<a class="banner-cta" href="/oportunidades/nova">Preparar anúncio {icon("arrow")}</a></div>
<div class="flow-art" aria-hidden="true"><div class="flow-orbit"></div>
<div class="flow-card flow-front"><div class="flow-check">{icon("hire")}</div>
<div class="flow-lines"><span></span><span></span></div></div></div></section>
<div class="overview-grid"><section class="panel overview-projects">
<div class="overview-heading"><span class="feature-icon">{icon("work")}</span>
<div><h2>Meus anúncios</h2><p>Os dez anúncios mais recentes desta conta.</p></div></div>
{results}<p><a href="/oportunidades/minhas">Ver todos os meus anúncios</a></p></section>
<aside class="panel overview-shortcuts"><h2>Acessos rápidos</h2>
<a class="shortcut" href="/negociacoes"><span class="feature-icon">{icon("talk")}</span>
<span><strong>Propostas recebidas</strong><small>Converse e compare propostas</small></span>{icon("arrow")}</a>
<a class="shortcut" href="/contratacoes"><span class="feature-icon">{icon("hire")}</span>
<span><strong>Minhas contratações</strong><small>Entregas para revisar</small></span>{icon("arrow")}</a>
</aside></div>""", session=session)

    @staticmethod
    def dashboard(session, projects, email, can_import):
        stats = [("Total de projetos", len(projects)), ("Em revisão", sum(p["stage"] == "waiting" for p in projects)),
                 ("Aprovados", sum(p["stage"] == "approved" for p in projects))]
        counts = "".join(f'<div><strong>{value}</strong><span>{name}</span></div>' for name, value in stats)
        listing = "".join(f'<li><a href="/projetos/{p["id"]}"><div><strong>{e(p["title"])}</strong>'
                          f'<small>{e(p["client"])}</small></div>{badge(p["stage"])}</a></li>' for p in projects)
        results = f'<ul class="project-list">{listing}</ul>' if listing else f'''<div class="project-empty">
<span class="feature-icon">{icon("folder")}</span><h3>Nenhum projeto ainda</h3>
<p>Projetos que você criar ou assumir por aqui aparecem nesta lista.</p>
<a href="/criar">Escolher como começar {icon("arrow")}</a></div>'''
        import_panel = ""
        if can_import:
            import_panel = f"""<section class="panel legacy-panel"><h2>Projetos da versão anterior</h2>
<p>Se forem seus, traga para {e(email)} os projetos criados neste navegador antes do login.</p>
<form method="post" action="/projetos/importar">{hidden(session, "/projetos/importar")}
<button class="secondary">Importar projetos deste navegador</button></form></section>"""
        return page("Painel", f"""<section class="workspace-banner" aria-labelledby="overview-title">
<div class="banner-copy"><p class="banner-label">MODO FREELANCER</p>
<h1 id="overview-title">Da proposta à entrega.</h1>
<p>Encontre freelas, negocie o trabalho e acompanhe cada entrega no mesmo lugar.</p>
<a class="banner-cta" href="/oportunidades">Explorar oportunidades {icon("arrow")}</a></div>
<div class="flow-art" aria-hidden="true">
<div class="flow-orbit"></div><div class="flow-card flow-back">{icon("talk")}<span></span></div>
<div class="flow-card flow-front"><div class="flow-check">{icon("brand")}</div><div class="flow-lines"><span></span><span></span></div></div>
</div></section>
<div class="overview-grid">
<section class="panel overview-projects" id="meus-servicos" aria-labelledby="projects-title">
<div class="overview-heading"><span class="feature-icon">{icon("folder")}</span>
<div><h2 id="projects-title">Meus projetos</h2><p>Trabalhos que você está entregando.</p></div></div>
<div class="stats project-stats" aria-label="Resumo dos projetos">{counts}</div>{results}</section>
<aside class="panel overview-shortcuts" aria-labelledby="shortcuts-title">
<h2 id="shortcuts-title">Acessos rápidos</h2>
<a class="shortcut" href="/negociacoes"><span class="feature-icon">{icon("talk")}</span>
<span><strong>Propostas enviadas</strong><small>Acompanhe seus contatos e contrapropostas</small></span>{icon("arrow")}</a>
<a class="shortcut" href="/projetos/novo"><span class="feature-icon">{icon("lock")}</span>
<span><strong>Criar projeto privado</strong><small>Para um cliente que você já tem</small></span>{icon("arrow")}</a>
</aside></div>{import_panel}""", session=session)

    @staticmethod
    def create_options(session):
        return page("Criar novo", f"""<p><a class="back" href="/">Voltar ao início</a></p>
<section class="view-intro"><p class="eyebrow">ETAPA 1 DE 2 · VISIBILIDADE</p>
<h1>O que você quer criar?</h1><p>Escolha quem poderá ver o trabalho. Nada é publicado nesta etapa.</p></section>
<div class="choice-grid creation-choices">
<section class="panel visibility-card">
<span class="feature-icon">{icon("work")}</span><p class="eyebrow">Visível no feed</p><h2>Publicar oportunidade</h2>
<p>Estou buscando um freelancer. Contas verificadas veem o anúncio, mas as propostas são privadas.</p>
<a class="button-link primary-link" href="/oportunidades/nova">Preparar anúncio {icon("arrow")}</a></section>
<section class="panel visibility-card">
<span class="feature-icon">{icon("lock")}</span><p class="eyebrow">Visível só por convite</p><h2>Criar projeto privado</h2>
<p>Já tenho um cliente. O projeto fica fora do feed e só podemos acessá-lo nós dois.</p>
<a class="button-link" href="/projetos/novo">Preparar projeto privado {icon("arrow")}</a></section></div>""", session=session)

    @staticmethod
    def private_form(session):
        return page("Criar projeto privado", f"""<p><a class="back" href="/criar">Voltar à escolha</a></p>
<section class="panel form-width"><p class="eyebrow">Etapa 2 de 2 · Projeto privado</p>
<h1>Criar projeto privado</h1><p>O projeto não aparece no feed. Use esta opção se você já tem um cliente e quer acompanhar as entregas por convite.</p>
<form method="post" action="/projetos">{hidden(session, "/projetos")}
{label("Nome do projeto","title",100,placeholder="Ex.: Site do Ateliê Sol")}
{label("Nome do cliente","client",80,placeholder="Ex.: Ateliê Sol")}
{label("E-mail do cliente","client_email",254,placeholder="cliente@example.com",kind="email")}
<button>Criar projeto privado</button></form></section>""", session=session)

    @staticmethod
    def appearance(session, theme):
        options = "".join(f'<label class="theme-option"><input type="radio" name="theme" value="{key}"'
                          f'{" checked" if key == theme else ""}><span>{text}</span></label>'
                          for key, text in THEMES.items())
        return page("Tema", f"""<p><a class="back" href="/">Voltar ao início</a></p>
<section class="panel form-width"><p class="eyebrow">Preferências</p><h1>Aparência</h1>
<p>Escolha como você prefere ver o Entrega Clara neste navegador.</p>
<form method="post" action="/aparencia">{hidden(session, "/aparencia")}
<fieldset class="theme-options"><legend>Tema</legend>{options}</fieldset>
<button>Salvar tema</button></form></section>""", session=session)

    def project_view(self, session, project, rows, now, draft=None, shared=None, *, hire=None, linked=False, recipient_locked=False, same_recipient=False, scope_panel="", contract_panel=""):
        pid = project["id"]
        state = rows[0]["stage"] if rows else "draft"
        review_path = f"/revisao/{invites.identifier(self.invite_key, project)}"
        renewal = f"/projetos/{pid}/renovar"
        recipient = f"/projetos/{pid}/destinatario"
        proposal_path = f"/projetos/{pid}/proposta"
        proposal = App.proposal_view(session, proposal_path, draft)
        if draft and project["client_email"]:
            publish = proposal_path + "-publicar"
            proposal += f"""<section class="panel"><h2>Disponibilizar proposta</h2>
<p>O cliente verificado verá uma cópia dos termos salvos. Mudar o rascunho não altera a versão compartilhada.</p>
<form method="post" action="{publish}">{hidden(session, publish)}<button>Compartilhar versão salva</button></form></section>"""
        if shared:
            proposal += App.shared_proposal(shared, session, proposal_path + "-aceitar", is_guest=False)
        submit = f"/projetos/{pid}/entregar"
        send = ""
        if state == "waiting":
            send = f'<section class="panel"><h2>Aguardando o contratante</h2><p>Revisão sugerida até {stamp(rows[0]["sent"] + REVIEW_WINDOW)}.</p></section>'
        issue_open = bool(rows and rows[0]["access_reported"] is not None and rows[0]["access_resolved"] is None)
        if state in {"draft", "changes"} or issue_open:
            next_ver = 1 if not rows else rows[0]["version"] + 1
            hint = "<p>O contratante informou que não consegue acessar o material. Envie uma nova versão com acesso corrigido.</p>" if issue_open else ""
            encoding = ' enctype="multipart/form-data"' if self.attachments_demo else ""
            file_option = '<option value="file">Arquivo</option>' if self.attachments_demo else ""
            file_field = ('<label>Arquivo (até 5 MiB)<input type="file" name="attachment" '
                          'accept=".pdf,.png,.jpg,.jpeg,.txt"></label>') if self.attachments_demo else ""
            file_help = " Se escolher <strong>Arquivo</strong>, deixe os links em branco." if self.attachments_demo else ""
            send = f"""<section class="panel"><p class="eyebrow">Sua vez</p><h2>Enviar versão {next_ver}</h2>{hint}
<form method="post" action="{submit}"{encoding}>{hidden(session, submit)}
<label>Tipo de entrega<select name="material_kind" required>
<option value="" selected>Selecione o tipo</option><option value="site">Site</option>
<option value="video">Vídeo demonstrativo</option>{file_option}
</select></label>
<p>Para <strong>Site</strong>, preencha o link principal e a versão publicada. Para <strong>Vídeo</strong>, coloque o vídeo no link principal.{file_help}</p>
{label("Link principal do site ou vídeo","link",1500,placeholder="https://example.com/versao-1",kind="url",optional=True)}
<label>Versão ou referência da release (obrigatória para Site)
<input name="release_ref" maxlength="120" placeholder="Ex.: v1.2.0 ou tag de publicação"></label>
{label("Vídeo complementar (só para Site)","video_url",1500,placeholder="https://example.com/video",kind="url",optional=True)}
{file_field}
<small>Confira as permissões no serviço externo. Não inclua senhas no link ou na nota.</small>
{label("Nota para o cliente","note",1000,optional=True,kind="area")}
<button>Registrar entrega</button></form></section>"""
        link_label = "Abrir visão do cliente" if project["expires"] > now else "Link expirado"
        link_control = f'<a href="{review_path}" target="_blank" rel="noopener noreferrer">{link_label}</a>' if project["expires"] > now else link_label
        if not project["client_email"]:
            link_control = "Cadastre o e-mail do cliente para liberar o convite"
        recipient_form = f"""<form method="post" action="{recipient}">{hidden(session, recipient)}
{label("Novo e-mail do cliente","client_email",254,kind="email")}
<button class="secondary">Salvar destinatário</button><small>Trocar o e-mail invalida o convite anterior. Confira o destinatário antes de compartilhar propostas ou enviar entregas.</small></form>"""
        if same_recipient:
            link_control = "Convite indisponível até corrigir o destinatário"
            proposal = '<section class="panel"><h2>Confira as partes</h2><p>Este projeto antigo usa o mesmo e-mail nos dois lados. Se ainda não houver compartilhamento, corrija o destinatário. Caso contrário, crie um novo projeto.</p></section>'
        if linked or recipient_locked:
            recipient_form = "<p>O destinatário não pode ser trocado após o vínculo, uma proposta compartilhada ou uma entrega. Para outro cliente, crie um novo projeto.</p>"
        sharing = f"""<section class="panel"><p class="eyebrow">Compartilhamento</p><h2>Link de revisão</h2>
<p>O convite exige um código enviado ao e-mail cadastrado. Nesta versão ele só funciona neste computador.</p>
<p>Destinatário: {e(project["client_email"] or "Não cadastrado")}</p>
{recipient_form}
<p class="review-link">{link_control}<small>Válido até {stamp(project["expires"])}</small></p>
<form method="post" action="{renewal}">{hidden(session, renewal)}
<button class="secondary">Trocar link</button><small>O endereço antigo deixa de funcionar.</small></form></section>"""
        if hire:
            proposal = f'<section class="panel"><h2>Proposta aceita</h2><p><a href="/negociacoes/{hire["negotiation"]}">Ver os termos em Negociações</a></p></section>'
            sharing = '<section class="panel"><h2>Acesso do contratante</h2><p>O projeto aparece em “Minhas contratações” para a conta que aceitou a proposta.</p></section>'
        return page(project["title"], f"""<p><a class="back" href="/">Voltar ao painel</a></p><section class="hero compact">
<p class="eyebrow">Projeto · {e(project["client"])}</p><h1>{e(project["title"])}</h1>{badge(state)}</section>
<div class="grid"><div class="stack"><section class="panel"><p class="eyebrow">Linha do tempo</p><h2>Histórico de entregas</h2>{history(rows, f"/projetos/{pid}")}</section>{contract_panel}{scope_panel}{proposal}</div>
<div class="stack">{send}{sharing}</div></div>""", session=session)

    @staticmethod
    def proposal_view(session, path, draft):
        amount = ""
        if draft:
            amount = f'{draft["cents"] // 100},{draft["cents"] % 100:02d}'
        scope, due, terms = (draft["scope"], draft["due"], draft["terms"]) if draft else ("", "", "")
        updated = f'<p>Salvo em {stamp(draft["updated"])}</p>' if draft else ""
        return f"""<section class="panel" id="proposta">
<p class="eyebrow">Visível apenas para você</p><h2>Rascunho da proposta</h2>
<p>Organize as condições antes de negociar. Este rascunho não é enviado ao cliente nem registra aceite.</p>
{updated}<form method="post" action="{path}">{hidden(session, path)}
<label>Escopo<textarea name="scope" rows="4" maxlength="4000" required>{e(scope)}</textarea></label>
<div class="proposal-fields">
<label>Prazo<input name="due" type="date" value="{e(due)}" required></label>
<label>Valor em reais<input name="amount" inputmode="decimal" value="{e(amount)}" maxlength="11" placeholder="Ex.: 1250,00" required></label>
</div>
<label>Condições de revisão <small>(opcional)</small><textarea name="terms" rows="3" maxlength="2000">{e(terms)}</textarea></label>
<button class="secondary">Salvar rascunho</button></form></section>"""

    @staticmethod
    def shared_proposal(proposal, credential, action, *, is_guest):
        cents = proposal["cents"]
        amount = f"R$ {cents // 100},{cents % 100:02d}"
        due = date.fromisoformat(proposal["due"]).strftime("%d/%m/%Y")
        owner = stamp(proposal["owner_accepted"]) if proposal["owner_accepted"] is not None else "Pendente"
        client = stamp(proposal["client_accepted"]) if proposal["client_accepted"] is not None else "Pendente"
        accepted = proposal["client_accepted"] if is_guest else proposal["owner_accepted"]
        form = f"""<form method="post" action="{action}">{hidden(credential, action)}
<input name="version" type="hidden" value="{proposal["version"]}"><button>Aceitar esta versão</button></form>""" if accepted is None else ""
        return f"""<section class="panel shared-proposal"{' id="proposta"' if is_guest else ''}>
<p class="eyebrow">Termos compartilhados</p><h2>Proposta · Versão {proposal["version"]}</h2>
<p><strong>Valor:</strong> {amount} · <strong>Prazo:</strong> {due}</p>
<p class="pre"><strong>Escopo:</strong> {e(proposal["scope"])}</p>
<p class="pre"><strong>Condições:</strong> {e(proposal["terms"] or "Não informadas")}</p>
<p><strong>Aceite do freelancer:</strong> {owner}<br><strong>Aceite do cliente:</strong> {client}</p>{form}
<p class="review-disclaimer">Este aceite registra a versão proposta. Não é assinatura eletrônica de contrato.</p></section>"""

    @staticmethod
    def review_gate(path, browser, message=""):
        send_path = path + "/codigo"
        verify_path = path + "/verificar"
        notice = f'<p class="notice" role="status">{e(message)}</p>' if message else ""
        return page("Confirme seu acesso", f"""<section class="panel gate">
<p class="eyebrow">Revisão privada</p><h1>Confirme seu acesso</h1>
<p>Peça um código para o e-mail cadastrado pelo responsável. Use o mesmo navegador para informar o código.</p>
{notice}<form method="post" action="{send_path}">{hidden(browser, send_path)}
<button class="secondary">Solicitar código</button></form>
<form method="post" action="{verify_path}">{hidden(browser, verify_path)}
<label>Código de 8 dígitos
<input name="code" inputmode="numeric" autocomplete="one-time-code" minlength="8" maxlength="8" required></label>
<button>Confirmar código</button></form></section>""", guest=True)

    @staticmethod
    def scope_panel(base, session, account, original, amendments):
        def show(row):
            return (f'<p class="pre"><strong>Escopo:</strong> {e(row["scope"])}</p>'
                    f'<p><strong>Valor:</strong> {marketplace.money(row["cents"])} · '
                    f'<strong>Prazo:</strong> {marketplace.day(row["due"])}</p>'
                    f'<p class="pre"><strong>Condições:</strong> {e(row["terms"] or "Não informadas")}</p>')
        pending = next((row for row in amendments if row["status"] == "pending"), None)
        latest = next((row for row in amendments if row["status"] == "accepted"), original)
        change_path, decision_path = base + "/alterar-escopo", base + "/decidir-escopo"
        controls = ""
        if pending and pending["author"] == account:
            controls = "<p>Aguardando resposta da outra parte. O combinado atual não mudou.</p>"
        elif pending:
            version = pending["version"]
            controls = f"""<form method="post" action="{decision_path}">{hidden(session,decision_path)}
<input type="hidden" name="version" value="{version}">
<div class="actions"><button name="decision" value="accepted">Aceitar alteração {version}</button>
<button class="secondary" name="decision" value="declined">Recusar alteração</button></div></form>"""
        else:
            value = f'{latest["cents"] // 100},{latest["cents"] % 100:02d}'
            controls = f"""<details><summary>Propor alteração no combinado</summary>
<p>Para trabalho novo ou mudança de prazo ou preço. Pedidos de correção da entrega ficam na revisão.</p>
<form method="post" action="{change_path}">{hidden(session,change_path)}
<label>Escopo revisado<textarea name="scope" maxlength="4000" required>{e(latest["scope"])}</textarea></label>
<label>Novo prazo<input name="due" type="date" value="{e(latest["due"])}" required></label>
<label>Valor total em reais<input name="amount" inputmode="decimal" maxlength="11" value="{value}" required></label>
<label>Condições (opcional)<textarea name="terms" maxlength="2000">{e(latest["terms"])}</textarea></label>
<button>Propor alteração</button></form></details>"""
        status_names = {"pending":"Aguardando resposta", "accepted":"Aceita", "declined":"Recusada"}
        history_items = "".join(f'<section><h3>Alteração {row["version"]} · {status_names[row["status"]]}</h3>'
                                f'<small>Proposta em {stamp(row["proposed"])}</small>{show(row)}</section>'
                                for row in amendments)
        later = f'<details><summary>Ver alterações ({len(amendments)})</summary>{history_items}</details>' if history_items else ""
        proposed = ('<section><h3>Alteração pendente</h3>' + show(pending) + '</section>') if pending else ""
        headline = "Combinado atual (inclui alteração aceita)" if latest is not original else "Combinado atual"
        return f"""<section class="panel" id="combinado"><h2>{headline}</h2>{show(latest)}
<details><summary>Ver acordo original</summary>{show(original)}</details>
{proposed}{controls}{later}</section>"""

    @staticmethod
    def approval_receipt(project, row):
        material = (f'Arquivo: {row["file_name"]}\nSHA-256: {row["file_hash"]}'
                    if row["file_name"] else "Link externo: o conteúdo do arquivo não foi preservado pelo Entrega Clara.")
        title = " ".join(project["title"].split())
        reviewer = " ".join((row["reviewer"] or "Contratante (registro anterior)").split())
        reference = f"Versão informada: {row['release_ref']}\n" if row["release_ref"] else ""
        return (f"Entrega Clara | Comprovante de aprovação\nProjeto: {title}\n"
                f"Tipo de material: {MATERIAL_KINDS[row['material_kind']]}\n{reference}"
                f"Versão da entrega: {row['version']}\n"
                f"Quem aprovou: {reviewer}\n"
                f"Data e hora: {stamp(row['reviewed'])}\n{material}\n"
                "Este registro não é uma assinatura nem um comprovante de pagamento.\n")

    @staticmethod
    def approval_confirmation(project, delivery, base, credential, feedback, *, signed_in):
        version = delivery["version"]
        material = (f'<p>Arquivo preservado: <strong>{e(delivery["file_name"])}</strong>.</p>'
                    if delivery["file_name"] else
                    "<p>Material por link externo. O Entrega Clara não congela esse conteúdo.</p>")
        action = base + "/aprovar-entrega"
        comment = f'<p><strong>Comentário:</strong> {e(feedback)}</p>' if feedback else ""
        nav = {"session": credential} if signed_in else {"guest": True}
        return page("Confirmar aprovação", f"""<section class="panel">
<p class="eyebrow">Última etapa</p><h1>Confirmar aprovação?</h1>
<p>Você vai aprovar a versão {version} da entrega de <strong>{e(project["title"])}</strong>.</p>
{material}{delivery_reference(delivery)}
<p><strong>Após confirmar, não será possível desfazer a aprovação, recusar a entrega ou pedir ajustes pelo site.</strong></p>
<p>Este é um registro de revisão. Não assina contrato, não libera pagamento e não afasta direitos aplicáveis.</p>
{comment}
<form method="post" action="{action}">{hidden(credential, action)}
<input type="hidden" name="version" value="{version}">
<input type="hidden" name="feedback" value="{e(feedback)}">
<div class="actions"><a class="button-link" href="{base}">Voltar sem aprovar</a>
<button>Confirmar aprovação</button></div></form></section>""", **nav)

    @staticmethod
    def client_view(project, rows, credential, shared=None, *, signed_in=False, claimable=False, hire=None, guest_id=None, scope_panel="", contract_panel=""):
        base = f'/contratacoes/{project["id"]}' if signed_in else f"/revisao/{guest_id}"
        accept_path = base + "/aceitar-proposta"
        proposal = App.shared_proposal(shared, credential, accept_path, is_guest=True) if shared else ""
        back = '<p><a href="/contratacoes">Voltar às minhas contratações</a></p>' if signed_in else ""
        if hire:
            proposal = f'<section class="panel"><h2>Proposta aceita</h2><p><a href="/negociacoes/{hire["negotiation"]}">Ver os termos em Negociações</a></p></section>'
        if claimable:
            claim = base + "/vincular"
            proposal += f"""<section class="panel"><h2>Guardar na minha conta</h2>
<p>Vincule este projeto para encontrá-lo em Minhas contratações, mesmo depois que o convite expirar.</p>
<form method="post" action="{claim}">{hidden(credential, claim)}<button>Vincular projeto</button></form></section>"""
        nav = {"session": credential} if signed_in else {"guest": True}
        if not rows:
            return page(project["title"], f"""{back}<section class="hero compact"><p class="eyebrow">Portal de revisão</p>
<h1>{e(project["title"])}</h1><p>Cliente: {e(project["client"])}</p></section>
<section class="panel"><h2>Nenhum material enviado</h2>
<p>A primeira entrega vai aparecer aqui assim que o responsável enviar.</p></section>{contract_panel}{scope_panel}{proposal}""", **nav)

        current = rows[0]
        state = current["stage"]
        if state == "waiting":
            action = base + "/responder"
            version = current["version"]
            issue_open = current["access_reported"] is not None and current["access_resolved"] is None
            access_operation = "acesso-resolvido" if issue_open else "problema-acesso"
            access_action = f"{base}/{access_operation}"
            access_label = "Já consigo abrir o material" if issue_open else "Não consigo abrir o material"
            access_form = (f'<form method="post" action="{access_action}">{hidden(credential, access_action)}'
                           f'<input type="hidden" name="version" value="{version}">'
                           f'<button class="secondary">{access_label}</button></form>') if not current["file_name"] else ""
            approve = '<button name="decision" value="approved">Revisar aprovação</button>' if not issue_open else ""
            next_step = ("Problema de acesso registrado. O freelancer pode corrigir o acesso ou enviar outra versão."
                         if issue_open else f"Sua vez de revisar. Prazo sugerido: {stamp(current['sent'] + REVIEW_WINDOW)}. Nada é aprovado automaticamente.")
            decision = f"""<section class="panel"><p class="eyebrow">Sua decisão</p>
<h2>Revisar versão {current["version"]}</h2>
<p><strong>{next_step}</strong></p>
<p>Confira o material antes de decidir. Se algo precisar mudar, descreva o ajuste no comentário.</p>
<form method="post" action="{action}">{hidden(credential, action)}
<input type="hidden" name="version" value="{current["version"]}">
{label("Comentário","feedback",1000,placeholder="Ex.: Atualizar a cor do botão principal",optional=True,kind="area")}
<div class="actions">{approve}
<button name="decision" value="changes" class="secondary">Pedir ajustes</button></div></form>{access_form}
<p class="review-disclaimer">A aprovação registra a decisão sobre esta entrega. Não é uma assinatura de contrato.</p></section>"""
        else:
            title, message = (
                ("Entrega aprovada", "A aprovação ficou registrada no histórico.")
                if state == "approved"
                else ("Ajustes registrados", "A próxima versão aparecerá neste mesmo endereço.")
            )
            decision = f'<section class="panel"><h2>{title}</h2><p>{message}</p></section>'
        count = f"{len(rows)} versão" if len(rows) == 1 else f"{len(rows)} versões"
        return page(project["title"], f"""{back}<section class="hero compact">
<p class="eyebrow">Portal de revisão</p><h1>{e(project["title"])}</h1>
<p>Cliente: {e(project["client"])}</p>{badge(state)}</section>
<div class="grid review-grid">{current_delivery(current, base)}{decision}</div>
<details class="panel history-panel" open><summary><span>Histórico de entregas</span>
<small>{count}</small></summary>{history(rows, base)}</details>{contract_panel}{scope_panel}{proposal}""", **nav)


class LocalRequestHandler(WSGIRequestHandler):
    timeout = 15

    def log_message(self, format, *args):
        # The default request and protocol-error logs can include private review URLs.
        pass


class TLSRequestHandler(LocalRequestHandler):
    def get_environ(self):
        environ = super().get_environ()
        environ["HTTPS"] = "on"
        return environ


class LocalServer(ThreadingMixIn, WSGIServer):
    # A browser can open a connection before it sends a request.
    daemon_threads = True

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(15)
        return connection, address


def make_local_server(app, port, *, tls=None):
    handler = TLSRequestHandler if tls else LocalRequestHandler
    server = make_server("127.0.0.1", port, app, server_class=LocalServer, handler_class=handler)
    if tls:
        try:
            server.socket = tls.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
        except (ValueError, OSError):
            server.server_close()
            raise
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8063, type=int)
    parser.add_argument("--db", default=BASE / "entrega-clara.sqlite3", type=Path)
    parser.add_argument("--tls-cert", type=Path, help="Certificado PEM da homologação local")
    parser.add_argument("--tls-key", type=Path, help="Chave PEM da homologação local")
    parser.add_argument("--contratos-demo", action="store_true", help="Habilita contratos para contas fictícias example.com")
    parser.add_argument("--anexos-demo", action="store_true", help="Habilita anexos apenas para homologação local")
    mail = parser.add_mutually_exclusive_group()
    mail.add_argument("--demo-email", action="store_true", help="Simula e-mail no terminal para endereços de exemplo")
    mail.add_argument("--smtp-email", action="store_true", help="Usa SMTP com TLS e configurações de ambiente")
    args = parser.parse_args()
    if bool(args.tls_cert) != bool(args.tls_key):
        parser.error("Forneça --tls-cert e --tls-key juntos.")
    tls = None
    if args.tls_cert:
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            tls.load_cert_chain(args.tls_cert, args.tls_key)
        except (OSError, ValueError) as error:
            parser.error(f"Não foi possível carregar o certificado: {error}")
    try:
        send_code = smtp_sender() if args.smtp_email else review.demo_send if args.demo_email else None
    except ValueError as error:
        parser.error(str(error))
    with make_local_server(App(args.db, send_code=send_code, agreement_demo=args.contratos_demo,
                               attachments_demo=args.anexos_demo), args.port, tls=tls) as server:
        scheme = "https" if tls else "http"
        print(f"Entrega Clara: {scheme}://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
