# Entrega Clara

Portal local para anunciar trabalhos, negociar propostas privadas e acompanhar entregas. Consulte `docs/ESCOPO.md` e `docs/PLANEJAMENTO.md` antes de ampliar o produto.


## Demonstrações em vídeo

- [Freelancer (2min19s)](docs/demos/entrega-clara-freelancer.mp4): proposta, contraproposta, alteração de escopo, envio e histórico.
- [Contratante (2min31s)](docs/demos/entrega-clara-contratante.mp4): anúncio, negociação, revisão, aprovação e recuperação de acesso.

As gravações usam dados fictícios. Elas mostram recursos da homologação local, inclusive anexos e minuta experimental, **desativados na beta fechada**. Veja [o que pode ser publicado](docs/PUBLICACAO-SEGURA.md).

## O que já funciona

- Um login com e-mail verificado para contratar e prestar serviços. O cadastro como pessoa física ou empresa não muda permissões. A recuperação de senha encerra sessões anteriores.
- Painéis de Contratante e Freelancer com seleção no topo para quem usa os dois modos. O tema claro ou escuro também pode ser alternado no topo.
- Feed de oportunidades abertas e painel de propostas enviadas e recebidas. Cada candidatura tem histórico privado; o aceite da mesma versão pelas duas partes cria um único projeto e encerra o anúncio.
- Rascunho privado de proposta com escopo, prazo, valor e condições de revisão. O responsável pode compartilhar uma versão com o cliente verificado. Cada versão exige aceite separado das duas partes; isso ainda não é assinatura de contrato.
- Painel do freelancer com estado de cada projeto e histórico de entregas.
- Portal do cliente com a versão mais recente em destaque e decisões registradas por versão.
- Convite direto sem cadastro, válido por sete dias e protegido por código. Se o destinatário entrar com a conta verificada do mesmo e-mail, pode vincular o projeto a Minhas contratações.

## Rodar no Windows

Na pasta do projeto, execute `py -3 app.py` e abra http://127.0.0.1:8063 no navegador. O protótipo usa apenas a biblioteca padrão do Python e cria o banco SQLite automaticamente. Para parar, use Ctrl+C no terminal.

## Roteiro de demo

Para testar sem mexer no seu banco principal, rode `py -3 app.py --demo-email --db entrega-clara-demo.sqlite3` (simulação sem envio externo).

**Da oportunidade à entrega:** em dois perfis de navegador, crie duas contas de exemplo. Uma publica em **Oportunidades**; a outra envia uma proposta. Em **Negociações**, aceite a mesma versão em ambas as contas. O projeto aparece em **Meus projetos** para quem entrega e em **Minhas contratações** para quem revisa. O [roteiro do piloto](docs/ROTEIRO-PILOTO.md) detalha o teste.

**Convite direto:**

1. Clique em **Criar conta**, use um e-mail fictício (como freelancer@example.com), escolha o perfil e uma senha de pelo menos 12 caracteres. Em Minha conta, solicite e confirme o código que aparece no terminal.
2. Crie o projeto **Site do Ateliê Sol** para o cliente fictício **Ateliê Sol**, com o e-mail cliente@example.com.
3. Envie a versão 1 usando `https://example.com/` como link fictício.
4. Abra o convite, solicite o código e consulte a caixa fictícia no terminal. Digite o código no mesmo navegador e peça um ajuste. Volte ao projeto e atualize a página.
5. Registre a versão 2 e aprove pelo mesmo link depois de atualizar a visão do cliente.
6. Confira que o histórico mantém as duas decisões em suas versões.

## Projetos da versão anterior

Para continuar um projeto criado antes do login, use o mesmo banco SQLite e entre pela mesma origem e pelo navegador que criou o projeto. Clique em **Importar projetos deste navegador** no painel. A importação troca o dono dos projetos para a sua conta sem apagar versões nem respostas. Na migração para os convites assinados, os links antigos expiram. Abra o projeto e clique em **Trocar link** para gerar outro, sem perder o histórico. Projetos antigos sem destinatário ficam bloqueados para o cliente até o freelancer cadastrar seu e-mail e gerar o novo convite. Sem o cookie antigo, a importação não aparece; os registros continuam no banco.

## Como o projeto foi montado

- `app.py`: rotas HTTP, regras de revisão e armazenamento em SQLite.
- `auth.py`: contas, senhas com hash e sal, sessões revogáveis e limite de tentativas por e-mail.
- `marketplace.py`: feed, versões de propostas, aceites e criação do projeto em uma transação.
- `invites.py`: assinatura dos links de revisão com chave separada do SQLite.
- `review.py`: verificação do cliente, validade do código e controle do acesso à revisão.
- `style.css`: interface responsiva, sem dependências de frontend.
- `test_portal.py`: testes por HTTP com banco temporário, incluindo o fluxo de aprovação e a expiração de links.

### Entregas em homologação

Por padrão, o freelancer envia um site HTTPS com referência de versão ou um vídeo por link. Anexos e downloads de arquivos históricos só ficam disponíveis ao rodar o servidor local com `--anexos-demo` (PDF, PNG, JPEG ou TXT, até 5 MiB, sem antivírus). O contratante recebe notificações no site, pode registrar problemas de acesso, pedir ajustes e aprovar a versão em duas etapas. A aprovação gera um comprovante de revisão, não um recibo de pagamento.

Use `--contratos-demo` apenas com contas fictícias `@example.com` para testar a minuta e as duas confirmações em separado. Contratos ficam desabilitados por padrão. Veja o [roteiro de segurança](docs/SEGURANCA.md) e a [descrição das notificações e entregas](docs/REVISAO-E-NOTIFICACOES.md).

## Testes

`py -3 -m unittest discover -v`

Consulte [segurança e privacidade](docs/SEGURANCA.md) para ver as condições de liberação.

## E-mail e backup

- O modo SMTP opcional usa TLS desde o início. Configure EC_SMTP_HOST, EC_SMTP_FROM, EC_SMTP_PORT (padrão 465), e EC_SMTP_USER e EC_SMTP_PASSWORD quando exigidos. Use variáveis ou um cofre de segredos, nunca arquivos do repositório. Execute py -3 app.py --smtp-email. O envio foi testado no simulador e com Gmail em uma conta de teste controlada localmente.
- Para criar uma cópia, execute py -3 backup.py criar entrega-clara.sqlite3 copia.sqlite3. Para restaurar para um arquivo novo, execute py -3 backup.py restaurar copia.sqlite3 restaurado.sqlite3. O comando nunca sobrescreve um arquivo existente.
- Abra a restauração apontando --db para restaurado.sqlite3. A cópia preserva contas, anúncios, propostas, vínculos, projetos e entregas. Exige novo login e, quando necessário, novo convite. O arquivo não é criptografado e ainda deve ficar em armazenamento com acesso restrito; não envie para o GitHub.

## Beta fechada, fora do computador de testes

Consulte o [roteiro de liberação](docs/LIBERACAO-BETA.md). O ponto de entrada `serve_beta.py` precisa de um proxy HTTPS na mesma máquina, domínio configurado, lista explícita de convidados e SMTP. Anexos e minutas de teste ficam desligados. O servidor local continua separado.

## Homologação privada com HTTPS

- Para rodar apenas neste computador, forneça um par PEM de teste: py -3 app.py --tls-cert cert.pem --tls-key key.pem --demo-email. O certificado deve identificar 127.0.0.1. O servidor continua escutando só no endereço local.
- Para repetir os testes via HTTPS, aponte EC_TEST_TLS_CERT e EC_TEST_TLS_KEY para esse par antes de rodar py -3 -m unittest discover -q. O cliente de teste valida o certificado explicitamente, sem instalar um certificado no Windows nem desativar a validação TLS.
- Não guarde chave privada nem banco no repositório. O servidor de desenvolvimento não substitui a hospedagem de produção.
- Para validar e-mail real, configure o remetente antes e use uma caixa de teste que você controla. Teste confirmação de conta, código de revisão e recuperação de senha; verifique também destino, validade, bloqueio de reuso e encerramento de sessões antigas.

## Limites do protótipo

Servidor só em loopback. A confirmação de e-mail e a recuperação funcionam em modo local simulado. HTTPS pode ser habilitado para homologação local. Ainda não há hospedagem de produção nem backups automáticos. O cliente revisa sem cadastro, mas precisa verificar o código no navegador que o solicitou. Qualquer ambiente hospedado ainda precisa de sua própria configuração de e-mail e verificação de entrega. Use somente dados fictícios. O servidor não acessa links de entrega; eles só são abertos pelo navegador quando alguém clica.
