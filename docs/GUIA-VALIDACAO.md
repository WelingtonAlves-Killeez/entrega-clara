# Entrega Clara v2: guia técnico e validação

Versão revisada: 5a98323. Teste local com dados fictícios.

## O que o Entrega Clara faz

Um espaço para contratar, prestar serviços e acompanhar o que foi combinado e entregue.

### Contratante

Publica uma oportunidade para contas verificadas, compara propostas em privado e acompanha os projetos contratados. Pode pedir ajustes ou aprovar a versão mais recente.

### Freelancer

Encontra oportunidades, envia e revisa propostas e registra entregas por link. Também pode criar um projeto privado para um cliente que já conhece, sem aparecer no feed.

### Uma conta, dois modos

O cadastro separa pessoa física/empresa de contratar/prestar serviços/ambos. Com Ambos, a primeira entrada pede uma escolha; depois, a preferência é lembrada. O seletor muda a interface, não as permissões.

### Do aceite à entrega

No marketplace, as duas partes precisam aceitar a mesma versão vigente. O sistema cria um projeto e encerra o anúncio. Aceitar a proposta não aprova a entrega e não é assinatura de contrato.

### Escopo da v2

Inclui login, verificação por e-mail, recuperação, tema claro/escuro, anúncios, negociações, entregas, convites assinados e cópia/restauração. Não inclui pagamentos, assinatura eletrônica nem hospedagem de produção.

## Os dois caminhos do projeto

Escolha primeiro quem pode ver o trabalho. O que fica privado em um caminho não vira anúncio no outro.

### 1. Conta e painel

Crie a conta, escolha como pretende usar o sistema e confirme o e-mail. Quando ambos os modos estiverem ativos, escolha o painel e alterne pelo seletor no topo. Sol e lua mudam o tema.

### 2. Anunciar e negociar

No painel do contratante, abra Criar novo > Publicar oportunidade. Informe título, descrição, categoria, prazo e orçamento opcional. Não inclua contatos nem arquivos privados no anúncio.

### 3. Enviar proposta e confirmar

O freelancer abre a oportunidade, indica escopo, valor, prazo e condições. Uma contraproposta cria outra versão, e os aceites anteriores não valem para ela. Cada parte confirma sua decisão.

### 4. Entregar, corrigir e aprovar

Depois dos aceites, o freelancer registra um link HTTPS e uma nota. O contratante revisa em Minhas contratações. Um pedido de ajuste libera a próxima versão; a aprovação encerra aquela revisão e o histórico permanece.

### 5. Caminho alternativo: convite direto

Abra Criar novo > Criar projeto privado, informe o e-mail autorizado e compartilhe o convite. O cliente solicita o código no mesmo navegador. Se precisar invalidar o URL anterior, use Trocar link. O serviço que guarda o arquivo controla o acesso a ele.

## Como o sistema foi construído

Uma aplicação web renderizada no servidor, sem React, sem JavaScript de interface e sem acesso direto do navegador ao banco.

### Camadas

Navegador → requisições HTTP(S) → Python/WSGI → SQLite. O servidor valida sessão, permissão e dados, executa a operação e devolve HTML. O CSS oferece temas, adaptação a telas menores e movimentos discretos.

### app.py e style.css

Rotas, formulários, renderização, controle de sessão na requisição, CSS e servidor de desenvolvimento. O servidor atual fica restrito à interface local.

### auth.py e identity.py

Contas, senhas com hash e sal, sessões, limite de login, verificação de e-mail, recuperação, perfil e preferências de trabalho. mail_delivery.py é o adaptador SMTP opcional.

### marketplace.py, review.py e invites.py

Marketplace: anúncios, versões de propostas, aceites e criação do projeto em uma transação. Revisão: código, limites, validade e autorização de visitante. Convites: assinatura com uma chave separada do SQLite.

### backup.py e testes

backup.py cria cópias consistentes e restaura em arquivo novo, sem reativar sessões ou convites. test_portal.py e test_mail_delivery.py cobrem fluxos, privacidade, migração, restauração e envio. GitHub guarda o código; não hospeda a aplicação.

## Quem pode acessar o quê

O servidor decide o acesso em cada operação. Um botão, um modo de trabalho ou um link visível no navegador não concede permissão por si só.

### Identidade e sessão

Contas, perfis, modos e confirmações são separados de sessões e códigos. Senhas usam hash e sal. Recuperação invalida sessões anteriores. Cookies de sessão são HttpOnly e recebem Secure quando a aplicação reconhece HTTPS; os formulários verificam origem e CSRF.

### Dados do marketplace

O feed exibe o resumo publicado para contas verificadas. Anúncios, negociações e versões estão separados no SQLite. Depois do acordo, o relacionamento de contratação vincula quem entrega e quem revisa. Propostas e entregas são privadas.

### Convites, arquivos e revogação

Convite válido por até sete dias. O código tem oito dígitos, expira em até dez minutos e tem cinco tentativas; o acesso confirmado dura até uma hora, limitado pela validade do convite. A migração e a troca de link invalidam convites anteriores. Os arquivos externos precisam de permissões próprias.

### Segredos e cópias

A chave de convites fica fora do SQLite e do Git. Não envie banco, chaves, arquivos de ambiente nem códigos ao GitHub. A cópia preserva histórico e revoga sessões e convites. O app não criptografa banco nem backups: armazenamento protegido ainda é requisito.

### Limites da validação

CodeQL passou no PR #1 sem novos alertas no código alterado. Isso e os testes locais não certificam o ambiente de produção. A homologação remota deve validar HTTPS, isolamento, e-mail, proteção de arquivos e registros sem dados privados.

## O que foi verificado

Evidência do teste executado no navegador, não uma simulação de telas. E-mails foram simulados e o banco de teste era descartável.

### Mercado e negociação

Três contas fictícias cadastradas e confirmadas. Anúncio aberto publicado após escolha explícita. Freelancer encontrou o anúncio e enviou uma proposta privada. Proposta de R$ 950,00 revisada para R$ 1.050,00; dois aceites criaram o projeto. Versão 1 recebeu pedido de ajuste; versão 2 aprovada pelo contratante.

### Privacidade, conta e recuperação

Terceira conta não viu a negociação nem as duas áreas privadas do projeto. Convite direto exigiu código; link trocado deixou de abrir. Seletor trocou tema e modo usando a mesma conta. Recuperação simulada encerrou a sessão antiga; login novo funcionou.

### Restauração e limites

Cópia restaurada preservou dados e não reativou sessões nem convites. Foram verificados três usuários de teste, dois projetos, três entregas e nenhuma sessão ou autorização de convidado restaurada. O teste de interface foi em HTTP em loopback; a suíte separada de 54 testes também passou em HTTPS local. Não houve teste remoto neste relatório.

### Ajuste de legibilidade

Na contraproposta, o valor acima de mil aparece sem separador de milhar. O valor foi salvo corretamente.

### Capítulos do vídeo

- 00:03 | 01 · Cadastro e confirmação
- 00:14 | 02 · Escolha do modo e publicação
- 00:17 | 03 · Feed e primeira proposta
- 00:23 | 04 · Contraproposta e dois aceites
- 00:33 | 05 · Entrega, ajuste e aprovação
- 00:43 | 06 · Conta sem participação
- 00:49 | 07 · Convite direto e revogação
- 00:59 | 08 · Aparência e alternância de modo
- 01:02 | 09 · Recuperação e sessão anterior

## Como reproduzir e o que falta

Use uma base nova e dados fictícios até concluir a homologação remota.

### Reproduzir no Windows

Na pasta do projeto, execute py -3 app.py --demo-email --db entrega-clara-demo.sqlite3 e abra o endereço local exibido no terminal. Use perfis separados de navegador para contratante, freelancer e observador. Os códigos de exemplo são simulados. Não use e-mails reais no modo de demonstração.

### Repetir os testes

Execute py -3 -m unittest discover -q. A opção de homologação HTTPS local aceita um certificado de teste e sua chave; consulte docs/SEGURANCA.md e README.md sem instalar ou desativar a validação TLS do computador.

### Cópia e restauração

Use backup.py criar com origem e destino diferentes. Para restaurar, use backup.py restaurar com um novo destino e abra esse banco com --db. Confirme histórico e permissões, entre novamente e regenere convites. Mantenha cópias em armazenamento protegido.

### Antes de hospedar

Faça o teste remoto privado com três contas fictícias em dispositivos distintos. Valide envio real de e-mail no ambiente, acesso negado fora do grupo, HTTPS/cookies/proxy, retenção e restauração protegida. Faça o teste de usabilidade sem indicar os botões.

### Decisão de lançamento

Mantenha o uso real bloqueado até resolver os achados de privacidade e operação. Abra para um grupo pequeno depois da homologação. Para portfólio, pagamentos e contratos formais podem ficar fora da primeira versão.
