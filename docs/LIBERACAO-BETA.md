# Entrega Clara | versão candidata à beta fechada

## O que entra

Cadastro por lista de convidados sobre HTTPS, feed e propostas, contratação, entrega por link de site ou vídeo, pedidos de ajuste e aprovação em duas etapas. Anexos e minutas experimentais ficam desligados. A beta não recebe pagamentos nem oferece assinatura eletrônica. Começar com contas e projetos fictícios.

A lista é aplicada a cadastro, login, sessão já aberta, destinatários de novos projetos, convites e envio de códigos. Remover um endereço e reiniciar o serviço bloqueia o acesso desse endereço enquanto ele estiver fora da lista. Para reinseri-lo sem reutilizar sessões antigas, revogue a sessão na operação de recuperação/rotação antes de reabrir o acesso.

## 1. Preparar ambiente e testar sem publicar

1. Crie um ambiente separado, com usuário próprio sem privilégios administrativos. Use uma pasta de dados com acesso restrito, volume persistente e disco protegido. Não reutilize o SQLite do Windows de teste, nem copie a chave de convite do piloto.
2. Em um ambiente virtual, instale o servidor com `python -m pip install --require-hashes --only-binary=:all: -r requirements-beta.txt`. Verifique alertas de dependência e fixe o commit implantado.
3. Configure no serviço, fora do Git: `EC_BETA_HOST`, `EC_BETA_INVITE_EMAILS` (e-mails separados por vírgula) e as variáveis SMTP documentadas no README. Comece com três caixas controladas e teste cadastro, convite, recuperação e falha de entrega SMTP. Nunca registre códigos ou links de convite.
4. Inicie `python serve_beta.py --db /srv/entrega-clara-beta/dados/beta.sqlite3 --port 8064`. Não exponha 8064. Coloque na frente um proxy HTTPS na mesma máquina com autenticação na borda para o piloto, host exato preservado, limitação por origem/IP para login, cadastro e e-mail e limite de corpo de 96.000 bytes. Descarte cabeçalhos encaminhados pelo cliente. Encaminhe somente do listener TLS. O redirecionamento HTTP deve ocorrer no proxy. Não habilite registro de URL com caminho completo de convites.
5. Teste no próprio navegador e em viewport móvel emulado. Em HTTPS, confirme a cadeia de certificados, cookies Secure, origem exata, ausência de acesso direto à porta, acesso das duas partes, bloqueio da terceira, cadastro externo recusado e anexos ausentes.
6. Faça uma cópia lógica com `python backup.py criar ORIGEM ARQUIVO-NOVO`, armazene-a cifrada e com acesso limitado e restaure em outra pasta com `python backup.py restaurar COPIA RESTAURADO`. Verifique integridade, conteúdo visível com um novo login e rejeição de sessões/convites antigos. O banco principal não é usado para ensaiar a restauração. Registre horário, tempo real de recuperação e onde está a cópia protegida; não salve os bancos no Git.

## 2. Condições antes de aceitar clientes reais

- Aprovar operador do serviço, domínio, orçamento (se houver), remetente e destinatários do piloto. Não escolher esses valores por suposição e não abrir simultaneamente a aplicação do notebook.
- Validar termos e aviso de privacidade com o operador, incluindo os serviços efetivamente usados, bases aplicáveis, retenção por categoria, canal de atendimento ao titular, reclamações, cancelamento e incidentes. Ver [LGPD](https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm) e [análise jurídica preliminar](ANALISE-JURIDICA-BR.md).
- Executar a checagem no host definitivo: autenticação na borda, limites, logs sem dados sensíveis, alerta de indisponibilidade e disco, backup protegido e restauração testada. Revisar dependências e análise de segurança da versão exata.
- Manter anexos desligados até existir quarentena e análise isolada. Não habilitar contrato de demonstração para usuários reais. Não incluir pagamentos na primeira beta.
- Autorizar abertura a um grupo pequeno, confirmar a coleta de feedback com participantes e preservar uma forma de fechar o acesso rapidamente. Em caso de incidente, bloqueie a borda e preserve os dados; não sobrescreva o banco ativo com uma cópia mais antiga sem avaliar perdas.

Referências técnicas: [Waitress: opções do servidor](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html) · [Caddy: proxy reverso](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) · [SQLite: backup online](https://sqlite.org/backup.html).
