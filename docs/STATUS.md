# Entrega Clara | Situação do projeto

**29/11/2026 · Protótipo local · Ainda não liberado para dados reais**

## 1. O que funciona
- Um login com e-mail verificado dá acesso a “Meus serviços” e “Minhas contratações”. Pessoa física ou empresa descreve o cadastro, não muda permissões.
- A área “Oportunidades” exibe anúncios abertos para contas verificadas. A área “Negociações” separa propostas recebidas e enviadas. Cada candidatura tem versões e aceites privados.
- Dois aceites da mesma versão vigente geram um único projeto, encerram o anúncio e preservam o histórico das demais propostas em privado. O contratante revisa pela própria conta.
- Criação de projetos, registro de entregas por link externo e histórico de versões.
- Convite direto verificado por código. O cliente pode revisar sem criar conta ou vincular o projeto à conta verificada com o e-mail convidado.
- Proposta compartilhada em versões, com escopo, prazo, valor e aceite separado por parte. Aceitar a proposta não aprova a entrega e não é assinatura de contrato.
- Backup e restauração local testados com dados fictícios. A restauração preserva os dados, mas invalida as sessões e os convites antigos.

## 2. O que foi validado
- 44 testes automatizados passaram em HTTP e em HTTPS locais, incluindo preservação do histórico, isolamento entre candidatos, versão antiga, cópia da base e aceites simultâneos.
- No Edge em HTTPS local, duas contas fictícias passaram pelo fluxo de anúncio, proposta, aceite e entrega aprovada. Verificamos cookie seguro e largura do feed no celular simulado.
- Cadastro, aceite da proposta e recuperação de senha testados pelo navegador. No reteste real, o Gmail aceitou os três envios; a confirmação na caixa de entrada foi feita em um teste anterior de envio. A gravação mais recente simulou os códigos e não enviou novos e-mails.
- O GitHub contém a primeira versão do protótipo. As melhorias acima ainda estão no computador, sem publicação.

## 3. Próximas etapas
1. Validar a compreensão do fluxo com pessoas de diferentes necessidades cognitivas. Usar o roteiro em [ROTEIRO-PILOTO.md](ROTEIRO-PILOTO.md).
2. Se for hospedar, fazer piloto privado com dados fictícios e validar a configuração do servidor e do proxy, limites de uso e armazenamento protegido e restauração dos backups. Ver SEGURANCA.md.
3. Tratar contrato formal, assinatura eletrônica e pagamentos como etapas separadas. Nenhum dos três integra o protótipo atual.

## 4. Como ver a versão local
Na pasta do projeto, execute `py -3 app.py --demo-email --db entrega-clara-demo.sqlite3` e acesse `http://127.0.0.1:8063`. Use dados fictícios. Para rodar os testes: `py -3 -m unittest discover -v`.

## 5. Ajustes após o primeiro teste com uma pessoa
- O painel inicial mostra os projetos e separa os atalhos para oportunidades, propostas, contratações e anúncios próprios. Em “Criar novo”, a escolha de visibilidade vem antes do formulário: oportunidade no feed ou projeto privado por convite.
- A negociação destaca valor, prazo e o próximo passo. O tema Claro, Escuro ou do dispositivo é uma preferência do navegador.
- No Edge, a prévia foi conferida em desktop e celular simulado, incluindo os temas claro e escuro, a navegação do feed aos detalhes e os dois formulários de criação. A próxima rodada com pessoas ainda precisa confirmar se a escolha de visibilidade ficou clara sem instruções.


## 6. Modos de trabalho
- O cadastro separa tipo de perfil (pessoa física ou empresa) de intenção de uso (contratar, prestar serviços ou ambos).
- Com os dois modos, a primeira entrada no painel pede a escolha. A conta guarda o último modo no SQLite e oferece um seletor no topo.
- Contratante vê seus anúncios e acessos às propostas recebidas e às entregas a revisar. Freelancer vê oportunidades, projetos próprios e propostas enviadas.
- É possível mudar a intenção em Minha conta. O modo é uma preferência de interface, não muda quem pode ver ou editar projetos, anúncios e propostas.
- Contas anteriores sem preferência entram como Ambos e escolhem um modo sem precisar se cadastrar de novo.
