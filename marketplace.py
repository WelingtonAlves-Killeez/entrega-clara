"""Oportunidades, candidaturas privadas e abertura do projeto após o acordo."""
from datetime import date
import re

from auth import token
import notifications

SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunities (
    id TEXT PRIMARY KEY, hirer TEXT NOT NULL REFERENCES accounts(id),
    title TEXT NOT NULL, summary TEXT NOT NULL, category TEXT NOT NULL,
    due TEXT NOT NULL, cents INTEGER, published INTEGER NOT NULL, closed INTEGER
);
CREATE INDEX IF NOT EXISTS opportunities_feed ON opportunities(closed, published, id);
CREATE INDEX IF NOT EXISTS opportunities_hirer ON opportunities(hirer, published);
CREATE TABLE IF NOT EXISTS negotiations (
    id TEXT PRIMARY KEY, opportunity TEXT NOT NULL REFERENCES opportunities(id),
    freelancer TEXT NOT NULL REFERENCES accounts(id),
    UNIQUE(opportunity, freelancer)
);
CREATE INDEX IF NOT EXISTS negotiations_freelancer ON negotiations(freelancer);
CREATE TABLE IF NOT EXISTS negotiation_versions (
    negotiation TEXT NOT NULL REFERENCES negotiations(id), version INTEGER NOT NULL,
    author TEXT NOT NULL REFERENCES accounts(id), scope TEXT NOT NULL, due TEXT NOT NULL,
    cents INTEGER NOT NULL, terms TEXT NOT NULL, posted INTEGER NOT NULL,
    hirer_accept INTEGER, freelancer_accept INTEGER, PRIMARY KEY(negotiation, version)
);
CREATE TABLE IF NOT EXISTS hires (
    opportunity TEXT PRIMARY KEY REFERENCES opportunities(id),
    negotiation TEXT NOT NULL UNIQUE, version INTEGER NOT NULL,
    project TEXT NOT NULL UNIQUE REFERENCES projects(id), agreed INTEGER NOT NULL,
    FOREIGN KEY(negotiation,version) REFERENCES negotiation_versions(negotiation,version)
);
CREATE TABLE IF NOT EXISTS project_clients (
    project TEXT PRIMARY KEY REFERENCES projects(id),
    account TEXT NOT NULL REFERENCES accounts(id), linked INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS client_projects ON project_clients(account, linked);
"""
ROUTE = re.compile(
    r"/(?:oportunidades(?:/nova|/minhas|/[a-f0-9]{24}(?:/propor|/encerrar)?)?"
    r"|negociacoes(?:/[a-f0-9]{24}(?:/revisar|/aceitar)?)?)"
)
CATEGORIES = ("Desenvolvimento", "Design", "Marketing", "Redação", "Outros")
PUBLIC_CONTACT = re.compile(r"(?i)(?:https?://|www[.]|[^\s@]+@[^\s@]+[.][^\s@]+)")
NEGOTIATION = """SELECT n.id, n.opportunity, n.freelancer, o.hirer, o.title, o.closed,
    h.project, h.negotiation AS winner,
    COALESCE(f.name,'Freelancer') AS freelancer_name, COALESCE(c.name,'Contratante') AS hirer_name
    FROM negotiations n JOIN opportunities o ON o.id=n.opportunity
    LEFT JOIN hires h ON h.opportunity=o.id
    LEFT JOIN account_profiles f ON f.account_id=n.freelancer
    LEFT JOIN account_profiles c ON c.account_id=o.hirer"""


def money(cents):
    return "A combinar" if cents is None else f"R$ {cents // 100},{cents % 100:02d}"


def day(value):
    return date.fromisoformat(value).strftime("%d/%m/%Y")


def amount(value):
    parts = re.fullmatch(r"([0-9]{1,8})(?:[,.]([0-9]{1,2}))?", value)
    if parts:
        cents = int(parts[1]) * 100 + int((parts[2] or "").ljust(2, "0"))
        return cents or None
    return None


def new_listing(fields):
    title, summary, category, due, budget = (
        fields.get(key, "").strip() for key in ("title", "summary", "category", "due", "amount")
    )
    cents = amount(budget) if budget else None
    if not (1 <= len(title) <= 100 and 1 <= len(summary) <= 1200 and category in CATEGORIES):
        return None
    if (budget and cents is None) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", due):
        return None
    try:
        date.fromisoformat(due)
    except ValueError:
        return None
    return title, summary, category, due, cents


def latest(db, negotiation):
    return db.execute("""SELECT * FROM negotiation_versions WHERE negotiation=?
        ORDER BY version DESC LIMIT 1""", (negotiation,)).fetchone()


def add_version(db, negotiation, version, author, values, now):
    db.execute("""INSERT INTO negotiation_versions
        (negotiation,version,author,scope,due,cents,terms,posted) VALUES (?,?,?,?,?,?,?,?)""",
        (negotiation, version, author, *values, now))


def accept(db, row, current, account, now):
    # The caller holds the SQLite write lock throughout the decision and project creation.
    column = "hirer_accept" if row["hirer"] == account else "freelancer_accept"
    db.execute(f"""UPDATE negotiation_versions SET {column}=COALESCE({column},?)
        WHERE negotiation=? AND version=?""", (now, row["id"], current["version"]))
    agreed = latest(db, row["id"])
    if agreed["hirer_accept"] is None or agreed["freelancer_accept"] is None:
        return
    client = db.execute("""SELECT a.email, COALESCE(p.name,'Contratante') AS name
        FROM accounts a LEFT JOIN account_profiles p ON a.id=p.account_id WHERE a.id=?""",
        (row["hirer"],)).fetchone()
    pid = token()[:24]
    db.execute("""INSERT INTO projects (id,owner,title,client,invite_seed,expires,created,client_email)
        VALUES (?,?,?,?,?,0,?,?)""", (pid, row["freelancer"], row["title"], client["name"],
                                    token(), now, client["email"]))
    db.execute("INSERT INTO project_clients VALUES (?,?,?)", (pid, row["hirer"], now))
    db.execute("INSERT INTO hires VALUES (?,?,?,?,?)",
               (row["opportunity"], row["id"], agreed["version"], pid, now))
    db.execute("UPDATE opportunities SET closed=? WHERE id=?", (now, row["opportunity"]))


def state(row):
    if row["winner"] == row["id"]:
        return "Acordo concluído"
    if row["closed"] is not None:
        return "Negociação encerrada"
    return "Em negociação"


def handle(db, path, method, fields, account, session, now, *, page, e, hidden, label,
           proposal_values, stamp, respond, redirect, error, mode=None):
    parts = path.strip("/").split("/")
    area, key, operation = (parts + [None, None])[:3]

    def ok(title, body):
        return respond("200 OK", page(title, body, session=session))

    def missing():
        return error("404 Not Found", "Página não encontrada", "Volte ao painel para abrir um item disponível.")

    def conflict(message):
        return error("409 Conflict", "A ação não foi concluída", message)

    def form(path, content, button):
        return f'<form method="post" action="{path}">{hidden(session, path)}{content}<button>{button}</button></form>'

    def fields_for_offer(row=None):
        scope, due, cents, terms = (row[k] for k in ("scope","due","cents","terms")) if row else ("", "", 0, "")
        value = f"{cents // 100},{cents % 100:02d}" if cents else ""
        return f"""<label>O que vai ser entregue<textarea name="scope" maxlength="4000" required>{e(scope)}</textarea></label>
<label>Prazo da entrega<input name="due" type="date" value="{e(due)}" required></label>
<label>Valor em reais<input name="amount" inputmode="decimal" maxlength="11" value="{value}" placeholder="Ex.: 800,00" required></label>
<label>Condições (opcional)<textarea name="terms" maxlength="2000">{e(terms)}</textarea></label>"""

    def negotiation_cards(rows):
        return "".join(f"""<li><a href="/negociacoes/{r['id']}"><div><strong>{e(r['title'])}</strong>
<small>{e(r['freelancer_name'] if r['hirer'] == account else r['hirer_name'])} · {state(r)}</small></div><span aria-hidden="true">›</span></a></li>""" for r in rows)

    if area == "oportunidades":
        if key is None and method == "GET":
            rows = db.execute("""SELECT id,title,summary,category,due,cents FROM opportunities
                WHERE closed IS NULL ORDER BY published DESC, id DESC LIMIT 100""").fetchall()
            cards = "".join(f"""<article class="panel opportunity-card"><p class="eyebrow">{e(r['category'])}</p>
<h2><a href="/oportunidades/{r['id']}">{e(r['title'])}</a></h2>
<p class="pre">{e(r['summary'])}</p><dl class="terms-strip"><div><dt>Orçamento</dt><dd>{money(r['cents'])}</dd></div>
<div><dt>Prazo desejado</dt><dd>{day(r['due'])}</dd></div></dl>
<a class="button-link opportunity-link" href="/oportunidades/{r['id']}" aria-label="Ver detalhes: {e(r['title'])}">Ver detalhes <span aria-hidden="true">→</span></a></article>""" for r in rows)
            return ok("Oportunidades", """<section class="view-intro view-intro-actions"><div><p class="eyebrow">FEED DE TRABALHOS</p>
<h1>Oportunidades</h1><p>Explore trabalhos em aberto. Cada proposta é enviada em privado.</p></div>
<a class="button-link" href="/oportunidades/minhas">Meus anúncios</a></section><div class="opportunity-grid">"""
                      + (cards or '<p class="panel">Ainda não há trabalhos abertos.</p>') + "</div>")

        if key == "minhas" and method == "GET":
            rows = db.execute("""SELECT id,title,closed FROM opportunities WHERE hirer=?
                ORDER BY published DESC, id DESC""", (account,)).fetchall()
            items = "".join(f'<li><a href="/oportunidades/{r["id"]}"><strong>{e(r["title"])}</strong>'
                            f'<span>{"Aberto" if r["closed"] is None else "Encerrado"}</span></a></li>' for r in rows)
            content = f'<ul class="project-list">{items}</ul>' if items else "<p>Você ainda não publicou um trabalho.</p>"
            return ok("Meus anúncios", f"""<section class="hero compact"><h1>Meus anúncios</h1>
<p><a class="button-link" href="/criar">Criar novo</a></p></section>
<section class="panel"><h2>Trabalhos publicados</h2>{content}</section>""")

        if key == "nova":
            action = "/oportunidades/nova"
            if method == "GET":
                options = "".join(f"<option>{e(c)}</option>" for c in CATEGORIES)
                controls = (label("Título", "title", 100) + label("Resumo para o feed", "summary", 1200, kind="area")
                            + f'<label>Categoria<select name="category">{options}</select></label>'
                            + label("Prazo desejado", "due", 10, kind="date")
                            + label("Orçamento em reais", "amount", 11, optional=True, placeholder="Em branco: a combinar"))
                return ok("Publicar trabalho", """<p><a class="back" href="/criar">Voltar à escolha</a></p>
<section class="panel form-width"><p class="eyebrow">Etapa 2 de 2 · Anúncio no feed</p><h1>Publicar um trabalho</h1>
<p>O anúncio aparece no feed para contas verificadas. Não inclua e-mails, contatos ou links privados.</p>"""
                          + form(action, controls, "Publicar no feed") + "</section>")
            if method == "POST":
                if any(PUBLIC_CONTACT.search(fields.get(key, "")) for key in ("title", "summary")):
                    return error("400 Bad Request", "Remova e-mails e links", "Deixe informações de contato e arquivos fora do anúncio.")
                values = new_listing(fields)
                if not values:
                    return error("400 Bad Request", "Confira o anúncio", "Preencha título, resumo, categoria e prazo. Use um orçamento positivo ou deixe em branco.")
                key = token()[:24]
                db.execute("""INSERT INTO opportunities (id,hirer,title,summary,category,due,cents,published)
                    VALUES (?,?,?,?,?,?,?,?)""", (key, account, *values, now))
                return redirect(f"/oportunidades/{key}")
            return missing()

        listing = db.execute("SELECT * FROM opportunities WHERE id=?", (key,)).fetchone()
        if listing is None:
            return missing()
        own = listing["hirer"] == account
        opened = listing["closed"] is None
        prior = db.execute("SELECT id FROM negotiations WHERE opportunity=? AND freelancer=?",
                           (key, account)).fetchone()
        if not (opened or own or prior):
            return missing()
        base = f"/oportunidades/{key}"
        if method == "GET" and not operation:
            if own:
                rows = db.execute(NEGOTIATION + " WHERE n.opportunity=? ORDER BY n.rowid DESC", (key,)).fetchall()
                links = "".join(f'<li><a href="/negociacoes/{r["id"]}">{e(r["freelancer_name"])} · {state(r)}</a></li>'
                                for r in rows)
                close = form(base + "/encerrar", "", "Encerrar sem contratar") if opened else ""
                actions = f'<section class="panel"><h2>Propostas recebidas</h2>{("<ol>" + links + "</ol>") if links else "<p>Nenhuma proposta ainda.</p>"}{close}</section>'
            elif prior:
                actions = f'<p><a class="button-link" href="/negociacoes/{prior["id"]}">Ver minha proposta</a></p>'
            elif opened:
                actions = '<section class="panel"><h2>Enviar proposta</h2><p>Só você e o contratante verão estes termos.</p>' + form(base + "/propor", fields_for_offer(), "Enviar proposta") + "</section>"
            else:
                actions = ""
            status = "Recebendo propostas" if opened else "Anúncio encerrado"
            return ok(listing["title"], f"""<p><a href="/oportunidades">Voltar às oportunidades</a></p>
<section class="hero compact"><p class="eyebrow">{e(listing['category'])} · {status}</p><h1>{e(listing['title'])}</h1>
<p class="pre">{e(listing['summary'])}</p><p><strong>Orçamento:</strong> {money(listing['cents'])}
· <strong>Prazo desejado:</strong> {day(listing['due'])}</p></section>{actions}""")
        if method == "POST" and operation == "encerrar" and own:
            db.execute("UPDATE opportunities SET closed=? WHERE id=? AND closed IS NULL", (now, key))
            return redirect(base)
        if method == "POST" and operation == "propor":
            if own or not opened or prior:
                return conflict("Não é possível enviar uma nova proposta para este anúncio.")
            values = proposal_values(fields)
            if not values:
                return error("400 Bad Request", "Confira a proposta", "Preencha o escopo, o prazo e um valor positivo.")
            nid = token()[:24]
            db.execute("INSERT INTO negotiations VALUES (?,?,?)", (nid, key, account))
            add_version(db, nid, 1, account, values, now)
            notifications.add(db, listing["hirer"], "proposal", "negotiation", nid, now)
            return redirect(f"/negociacoes/{nid}")
        return missing()

    if key is None and method == "GET":
        rows = db.execute(NEGOTIATION + " WHERE o.hirer=? OR n.freelancer=? ORDER BY n.rowid DESC",
                          (account, account)).fetchall()
        received = negotiation_cards(r for r in rows if r["hirer"] == account)
        sent = negotiation_cards(r for r in rows if r["freelancer"] == account)
        sections = (
            ("Propostas recebidas", received, "Nenhuma proposta recebida."),
            ("Propostas enviadas", sent, "Nenhuma proposta enviada."),
        )
        if mode == "freelance":
            sections = sections[::-1]
        cards = "".join(
            f'<section class="panel"><h2>{title}</h2>'
            + (f'<ul class="project-list">{items}</ul>' if items else f"<p>{empty}</p>")
            + "</section>"
            for title, items, empty in sections
        )
        return ok("Negociações", f"""<section class="view-intro"><p class="eyebrow">PROPOSTAS</p><h1>Negociações</h1>
<p>Acompanhe o que você enviou ou recebeu. As propostas só aparecem para as duas partes.</p></section>
<div class="choice-grid negotiation-lists">{cards}</div>""")

    row = db.execute(NEGOTIATION + " WHERE n.id=? AND (o.hirer=? OR n.freelancer=?)",
                     (key, account, account)).fetchone()
    if row is None or row["hirer"] == row["freelancer"]:
        return missing()
    current = latest(db, key)
    base = f"/negociacoes/{key}"
    hirer = row["hirer"] == account
    if method == "POST" and operation in {"revisar", "aceitar"}:
        if row["closed"] is not None:
            if operation == "aceitar" and row["winner"] == key and fields.get("version") == str(current["version"]):
                return redirect(base)
            return conflict("Esta negociação está encerrada. Consulte o histórico.")
        if fields.get("version") != str(current["version"]):
            return conflict("A proposta mudou. Volte à negociação e confira a versão atual.")
        counterpart = row["freelancer"] if hirer else row["hirer"]
        if operation == "revisar":
            values = proposal_values(fields)
            if not values:
                return error("400 Bad Request", "Confira a contraproposta", "Preencha o escopo, o prazo e um valor positivo.")
            if values == tuple(current[k] for k in ("scope", "due", "cents", "terms")):
                return conflict("Altere pelo menos um campo para enviar uma contraproposta.")
            add_version(db, key, current["version"] + 1, account, values, now)
            notifications.add(db, counterpart, "counter", "negotiation", key, now)
        else:
            already = current["hirer_accept" if hirer else "freelancer_accept"] is not None
            accept(db, row, current, account, now)
            if not already:
                hired = db.execute("SELECT project FROM hires WHERE negotiation=?", (key,)).fetchone()
                if hired:
                    notifications.add(db, counterpart, "agreement", "owner" if hirer else "client",
                                      hired["project"], now)
                else:
                    notifications.add(db, counterpart, "negotiation_accept", "negotiation", key, now)
        return redirect(base)

    if method != "GET" or operation:
        return missing()

    def version_summary(version):
        def accepted(column):
            return "Aceitou em " + stamp(version[column]) if version[column] is not None else "Pendente"
        author = "Contratante" if version["author"] == row["hirer"] else "Freelancer"
        return f"""<h3>Versão {version['version']}</h3>
<p>Enviada por {author.lower()} em {stamp(version['posted'])}.</p>
<dl class="terms-strip"><div><dt>Valor</dt><dd>{money(version['cents'])}</dd></div>
<div><dt>Prazo</dt><dd>{day(version['due'])}</dd></div></dl>
<p class="pre"><strong>Escopo:</strong> {e(version['scope'])}</p>
<p class="pre"><strong>Condições:</strong> {e(version['terms'] or 'Não informadas')}</p>
<p>Contratante: {accepted('hirer_accept')}<br>Freelancer: {accepted('freelancer_accept')}</p>"""

    status = state(row)
    next_title = "Próximo passo"
    if row["winner"] == key:
        url = f'/contratacoes/{row["project"]}' if hirer else f'/projetos/{row["project"]}'
        actions = f'<p>As duas partes aceitaram. O trabalho já tem um projeto.</p><p><a class="button-link" href="{url}">Abrir projeto</a></p>'
    elif row["closed"] is not None:
        next_title = "O que aconteceu"
        actions = "<p>O anúncio foi encerrado. Este histórico continua privado.</p>"
    else:
        own_accept = current["hirer_accept"] if hirer else current["freelancer_accept"]
        other_accept = current["freelancer_accept"] if hirer else current["hirer_accept"]
        if own_accept is not None:
            next_title = "Aguardando a outra parte"
        elif other_accept is not None:
            next_title = "Falta o seu aceite"
        else:
            next_title = "Revise os termos para decidir"
        version = f'<input type="hidden" name="version" value="{current["version"]}">'
        accept_form = (form(base + "/aceitar", version, "Aceitar esta versão") if own_accept is None
                       else "<p><strong>Você aceitou.</strong> Agora falta o aceite da outra parte.</p>")
        actions = f"""<p>Se ambos aceitarem esta versão, o sistema cria o projeto. Isso não aprova uma entrega nem é assinatura de contrato.</p>
{accept_form}<details><summary>Fazer contraproposta</summary>
<p>Se enviar novas condições, os dois terão de aceitar a nova versão.</p>
{form(base + "/revisar", version + fields_for_offer(current), "Enviar contraproposta")}</details>"""
    old = db.execute("SELECT * FROM negotiation_versions WHERE negotiation=? AND version<? ORDER BY version DESC",
                     (key, current["version"])).fetchall()
    history = "".join(f"<section>{version_summary(v)}</section>" for v in old)
    archived = f'<details class="panel"><summary>Versões anteriores</summary>{history}</details>' if history else ""
    return ok(row["title"], f"""<p><a href="/negociacoes">Voltar às negociações</a></p>
<section class="hero compact"><p class="eyebrow">{status} · {'Contratante' if hirer else 'Freelancer'}</p>
<h1>{e(row['title'])}</h1><p>{"Freelancer" if hirer else "Contratante"}: {e(row['freelancer_name'] if hirer else row['hirer_name'])}</p></section><div class="grid deal-grid"><div class="stack"><section class="panel"><h2>Proposta atual</h2>
{version_summary(current)}</section>{archived}</div>
<section class="panel next-panel"><p class="eyebrow">Negociação privada</p><h2>{next_title}</h2>{actions}</section></div>""")
