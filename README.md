<h1 align="center">Entrega Clara</h1>
<p align="center"><strong>Da proposta à aprovação, com um histórico que os dois lados podem consultar.</strong></p>
<p align="center">Portal de negociação e entregas para freelancers e contratantes.</p>
<p align="center"><code>Python</code> · <code>SQLite</code> · Interface responsiva · Beta fechada</p>
<p align="center"><a href="#demonstrações">Ver demonstrações</a> · <a href="#rodar-localmente">Rodar localmente</a> · <a href="#documentação">Ler a documentação</a></p>

## Demonstrações

| Perfil | O que você vai ver | Vídeo |
| :--- | :--- | :--- |
| **Freelancer** | Enviar proposta, negociar escopo, registrar uma entrega e consultar o histórico. | [▶ Assistir: Freelancer · 2min19s](docs/demos/entrega-clara-freelancer.mp4) |
| **Contratante** | Publicar anúncio, negociar, pedir revisão, aprovar a entrega e recuperar o acesso. | [▶ Assistir: Contratante · 2min31s](docs/demos/entrega-clara-contratante.mp4) |

> As gravações usam dados fictícios. Anexos e minutas experimentais aparecem nas demonstrações locais, mas ficam desativados na beta fechada. Veja o [guia de publicação segura](docs/PUBLICACAO-SEGURA.md).

## Como funciona

1. **Publicar ou convidar.** O contratante publica no feed de oportunidades. Para um trabalho que já está combinado, o freelancer pode convidar o cliente diretamente.
2. **Negociar em privado.** Cada proposta tem seu próprio histórico. As partes negociam escopo, prazo e valor e precisam aceitar a mesma versão. O aceite cria um único projeto.
3. **Entregar por versão.** O freelancer registra o link HTTPS do site ou do vídeo. O contratante recebe uma notificação e pode reportar problema de acesso, pedir ajuste ou aprovar a versão em duas etapas.
4. **Consultar o histórico.** A decisão fica ligada à versão revisada. O comprovante registra a aprovação; não é recibo de pagamento nem assinatura de contrato.

Uma conta com e-mail verificado pode usar os modos **Contratante** e **Freelancer**. A interface tem tema claro e escuro. O convite de revisão sem cadastro vence em sete dias e exige um código no mesmo navegador que o solicitou.

## Rodar localmente

Com Python 3 instalado, abra esta versão do projeto e execute no PowerShell:

```powershell
py -3 app.py --demo-email --db entrega-clara-demo.sqlite3
```

Acesse [127.0.0.1:8063](http://127.0.0.1:8063). O SQLite é criado automaticamente. No modo de demonstração, os códigos de e-mail aparecem no terminal e nenhum e-mail é enviado. Use endereços fictícios com o domínio `example.com`. Para parar, pressione **Ctrl+C**.

**Experimente os dois perfis:** em dois perfis de navegador, cadastre um contratante e um freelancer. Publique um anúncio, envie uma proposta e aceite a mesma versão nas duas contas. Depois envie uma primeira entrega, peça um ajuste e aprove a segunda versão. O [roteiro do piloto](docs/ROTEIRO-PILOTO.md) detalha esse fluxo e o teste de convite direto.

## Arquitetura e testes

| Parte | Responsabilidade |
| :--- | :--- |
| [app.py](app.py) e [style.css](style.css) | Rotas HTTP, persistência SQLite e interface responsiva. |
| [auth.py](auth.py) e [invites.py](invites.py) | Contas, sessões revogáveis e links de revisão assinados. |
| [marketplace.py](marketplace.py) | Feed, negociação por versões e criação do projeto após o aceite. |
| [review.py](review.py) e [notifications.py](notifications.py) | Controle de acesso à revisão e avisos sobre entregas. |
| [backup.py](backup.py) e [serve_beta.py](serve_beta.py) | Backup/restauração e ponto de entrada da beta fechada. |

```powershell
py -3 -m unittest discover -v
```

A suíte usa banco temporário para cobrir os fluxos locais, incluindo revisão, aprovação e expiração de convites. Consulte o [guia de validação](docs/GUIA-VALIDACAO.md) para os testes manuais.

## Documentação

| Quero entender… | Onde começar |
| :--- | :--- |
| Produto e decisões de escopo | [Escopo](docs/ESCOPO.md) · [Planejamento](docs/PLANEJAMENTO.md) · [Status](docs/STATUS.md) |
| Entregas e revisão | [Fluxo e notificações](docs/REVISAO-E-NOTIFICACOES.md) · [Roteiro do piloto](docs/ROTEIRO-PILOTO.md) |
| Segurança e privacidade | [Controles e limites](docs/SEGURANCA.md) · [Publicação segura](docs/PUBLICACAO-SEGURA.md) |
| Operação da beta | [Liberação](docs/LIBERACAO-BETA.md) · [Hospedagem](docs/HOSPEDAGEM-BETA.md) · [Homologação privada](docs/HOMOLOGACAO-PRIVADA.md) |

<details>
<summary>Operação: e-mail, backup e dados de versões anteriores</summary>

- **E-mail real:** configure `EC_SMTP_HOST`, `EC_SMTP_FROM`, `EC_SMTP_PORT` (padrão 465) e, quando exigidos, `EC_SMTP_USER` e `EC_SMTP_PASSWORD`. Execute `py -3 app.py --smtp-email`. Guarde os segredos fora do repositório e valide com uma caixa de teste controlada.
- **Backup e restauração:** `py -3 backup.py criar entrega-clara.sqlite3 copia.sqlite3` e `py -3 backup.py restaurar copia.sqlite3 restaurado.sqlite3`. Nenhum arquivo existente é sobrescrito. Abra a restauração com `--db restaurado.sqlite3`. A cópia não é criptografada; mantenha-a com acesso restrito e fora do GitHub. A restauração exige novo login e pode exigir novos convites.
- **Projetos anteriores ao login:** use o mesmo banco, origem e navegador e selecione **Importar projetos deste navegador**. Versões e respostas são mantidas. Links antigos precisam ser trocados; para projetos sem destinatário, cadastre o e-mail antes de gerar o convite. Sem o cookie antigo, os registros seguem no banco, mas a opção de importação não aparece.
- **Recursos experimentais:** teste `--anexos-demo` e `--contratos-demo` apenas em ambiente local com dados fictícios. Anexos de demonstração aceitam PDF, PNG, JPEG ou TXT de até 5 MiB e não passam por antivírus. Para HTTPS e validação de certificados de teste, siga a [homologação privada](docs/HOMOLOGACAO-PRIVADA.md).

</details>

> **Status:** o servidor de desenvolvimento é local. Uma beta hospedada precisa de proxy HTTPS, domínio, lista de convidados e SMTP próprios. Este repositório não comprova hospedagem pública, backups automáticos nem processamento de pagamentos. Não inclua bancos, chaves, credenciais ou informações reais em uma demonstração pública.
