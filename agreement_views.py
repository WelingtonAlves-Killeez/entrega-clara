"""Render and compose the private contract prototype, with no payment or signature."""
from html import escape

PLATFORM = (
    "O Entrega Clara é um intermediador: facilita o contato e o registro da negociação e das entregas. "
    "Não é parte do contrato de prestação de serviços, não executa os serviços, não guarda nem libera valores "
    "e não é fiador nem garantidor do cumprimento. O contratante e o freelancer respondem por suas próprias "
    "obrigações. A falta de uma parte não gera, por si só, responsabilidade da plataforma, sem afastar "
    "as responsabilidades legais do Entrega Clara pelo próprio serviço conforme sua atuação efetiva."
)
SAFEGUARDS = (
    "O aceite desta versão não é aprovação de entrega, comprovante de pagamento, quitação nem renúncia "
    "a direitos. Nesta homologação, as confirmações são demonstrações e não constituem assinatura formal. "
    "Não inclua documentos pessoais, senhas ou dados bancários. O acesso e o uso de dados do projeto devem "
    "ser limitados às finalidades combinadas, com sigilo, permissões mínimas e devolução ou descarte conforme "
    "o acordo e as obrigações aplicáveis."
)
SECTIONS = (
    ("object", "Escopo e itens excluídos", "O que será feito, em qual formato e o que fica fora.", 1500),
    ("milestones", "Etapas, critérios de aceite e prazos", "Informe o que comprova cada etapa e quais insumos ou acessos são necessários.", 1800),
    ("review", "Revisão e mudanças no combinado", "Defina prazo de revisão após acesso, rodadas incluídas e como registrar trabalho extra.", 1400),
    ("payment", "Preço e pagamento entre as partes", "Informe valor, moeda, parcelas, datas ou marcos. Não informe dados bancários.", 1400),
    ("handover", "Código, licenças, acessos e suporte", "Defina titularidade, materiais de terceiros, domínio, repositório e suporte incluído.", 1600),
    ("disputes", "Atrasos, cancelamento e divergências", "Defina avisos, correção, acerto proporcional e canal para tratar divergências.", 1600),
)


def e(value):
    return escape(str(value), quote=True)


def one_line(value):
    return " ".join(str(value).split())


def compose(title, parties, fields):
    pieces = []
    for key, label, _, limit in SECTIONS:
        value = fields.get(key, "").strip()
        if not value or len(value) > limit:
            raise ValueError(f"Preencha «{label}» com até {limit} caracteres.")
        pieces.append((label, value))
    sections = pieces + [("Papel da plataforma", PLATFORM), ("Registro, sigilo e direitos", SAFEGUARDS)]
    lead = (f"CONTRATO DO PROJETO | MINUTA DE HOMOLOGAÇÃO\nProjeto: {one_line(title)}\n"
            f"Freelancer: {one_line(parties['owner_name'])} <{one_line(parties['owner_email'])}>\n"
            f"Contratante: {one_line(parties['client_name'])} <{one_line(parties['client_email'])}>")
    return lead + "\n\n" + "\n\n".join(
        f"{index}. {label.upper()}\n{value}" for index,(label,value) in enumerate(sections,1))


def draft_fields(original, money, day):
    if not original:
        return {}
    return {
        "object": original["scope"],
        "milestones": f"Prazo previsto: {day(original['due'])}.",
        "review": original["terms"],
        "payment": f"Valor negociado: {money(original['cents'])}.",
    }


def is_final(row):
    return bool(row and row["owner_accepted"] is not None and row["client_accepted"] is not None)


def status(row, latest):
    if row["version"] != latest["version"]:
        return "Arquivada"
    return "Confirmada pelas duas partes" if is_final(row) else "Aguardando confirmação"


def download(row, latest, stamp):
    def signed(value):
        return stamp(value) if value is not None else "Pendente"
    return (f"Versão: {row['version']} | {status(row, latest)}\nCriada: {stamp(row['created'])}\n"
            f"SHA-256 do texto abaixo: {row['sha256']}\n"
            f"Confirmação do freelancer: {signed(row['owner_accepted'])}\n"
            f"Confirmação do contratante: {signed(row['client_accepted'])}\n\n{row['body']}")


def render(base, session, rows, row, owner_view, original, *, page, hidden, stamp, money, day):
    path = base + "/contrato"
    latest = rows[0] if rows else None
    document = ""
    if row:
        fid = row["version"]
        main_status = status(row, latest)
        owner_state = stamp(row["owner_accepted"]) if row["owner_accepted"] is not None else "Pendente"
        client_state = stamp(row["client_accepted"]) if row["client_accepted"] is not None else "Pendente"
        own = row["owner_accepted"] if owner_view else row["client_accepted"]
        confirm = ""
        if row["version"] == latest["version"] and own is None:
            action = base + "/contrato-confirmar"
            confirm = f"""<form method="post" action="{action}">{hidden(session,action)}
<input type="hidden" name="version" value="{fid}"><input type="hidden" name="sha256" value="{row["sha256"]}">
<label class="contract-check"><input name="ack" type="checkbox" value="sim" required>
<span>Li esta versão e confirmo os termos para o teste.</span></label>
<button>Confirmar termos da versão {fid}</button></form>"""
        document = f"""<section class="panel"><p class="eyebrow">{main_status}</p>
<h2>Versão {fid}</h2><p>Freelancer: {owner_state}<br>Contratante: {client_state}</p>
<details open><summary>Ler os termos desta versão</summary><p class="pre">{e(row["body"])}</p></details>
<p><a class="file-link" href="{base}/contrato-baixar?v={fid}">Baixar cópia da versão {fid}</a></p>{confirm}</section>"""
    else:
        document = "<section class=\"panel\"><p>O freelancer ainda não disponibilizou uma minuta para este projeto.</p></section>"
    archive = "".join(f'<li><a href="{path}?v={v["version"]}">Versão {v["version"]}</a> · {status(v,latest)}</li>'
                      for v in rows)
    history = f'<details class="panel"><summary>Histórico de versões ({len(rows)})</summary><ul>{archive}</ul></details>' if archive else ""
    form = ""
    if owner_view and not is_final(latest):
        action = base + "/contrato-publicar"
        sample = draft_fields(original, money, day)
        fields = "".join(f'<label>{label}<textarea name="{key}" maxlength="{limit}" required>'
                         f'{e(sample.get(key,""))}</textarea></label><small>{hint}</small>'
                         for key,label,hint,limit in SECTIONS)
        control = "Substituir a minuta pendente" if latest else "Preparar minuta"
        form = f"""<details class="panel" {"open" if not latest else ""}><summary>{control}</summary>
<p>As duas contas deverão confirmar a mesma versão. Se enviar outra minuta antes das duas confirmações,
a anterior fica no histórico e não pode mais ser confirmada. Após o aceite dos dois, use o combinado do projeto para tratar alterações.</p>
<form method="post" action="{action}">{hidden(session, action)}{fields}<button>Disponibilizar versão para revisão</button></form></details>"""
    return page("Contrato do projeto", f"""<p><a href="{base}">Voltar ao projeto</a></p>
<section class="hero compact"><p class="eyebrow">Somente homologação</p><h1>Contrato do projeto</h1>
<p>As duas partes podem ler, baixar e confirmar os mesmos termos. Não é uma assinatura nem libera dinheiro.</p></section>
<section class="panel"><h2>Papel do Entrega Clara</h2><p>{e(PLATFORM)}</p></section>
{document}{history}{form}""", session=session)
