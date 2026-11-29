# Planejamento: Entrega Clara

## 1. Desenhar o fluxo
Listar os estados: sem entrega, aguardando revisão, ajustes solicitados e aprovado. Registrar quais ações levam de um estado ao próximo. Um pedido de ajuste abre espaço para uma nova versão; uma aprovação encerra a revisão.

## 2. Montar a base local
Usar Python e SQLite para salvar projetos, versões, comentários e decisões. Isolar projetos por sessão do navegador e validar o link de revisão antes de exibir ou alterar dados.

## 3. Construir as três telas
Fazer o painel do freelancer, o histórico do projeto e a página do cliente. Deixar a ação principal visível no celular, sem depender de biblioteca externa para o protótipo.

## 4. Validar
Rodar o roteiro do escopo pelo HTTP. Cobrir link expirado, link trocado, acesso de outro navegador, formulário inválido e resposta de uma versão antiga. Revisar o código com nomes do domínio, poucos comentários e regras de negócio fáceis de localizar.

## 5. Publicar em duas etapas
Primeiro: escopo e planejamento em um commit de documentação, sem código.
Depois: código testado, README de execução e roteiro da demo em outro commit. Uma versão hospedada será avaliada separadamente; não contratar serviço nesta fase.

Depois do protótipo, avaliar autenticação e hospedagem, testar com freelancers e só então decidir se vale integrar lembretes com o TaskRelay.

## 6. Separar projetos por conta
Adicionar cadastro, login e encerramento de sessão do freelancer. Testar que uma segunda conta não lê, altera nem troca o link dos projetos da primeira. Oferecer importação explícita dos projetos antigos no navegador que os criou.

## 7. Validar a identidade na revisão
Vincular o convite ao e-mail do cliente e confirmar o acesso sem exigir cadastro. Manter expiração e renovação do convite sem apagar o histórico.

## 8. Preparar a hospedagem
Antes de usar dados reais, configurar HTTPS, recuperação de conta e backups, e testar uma restauração.

## 9. Registrar proposta e aceite
Planejar escopo, prazo, preço e aceite das duas partes. Separar o aceite da proposta da aprovação de cada entrega.

## 10. Usar a mesma conta para contratar e prestar serviços

1. **Separar login, perfil e papel.** Um e-mail verificado, um login e uma recuperação de senha. A mesma conta pode ativar os dois perfis. Empresa é um contexto que a pessoa representa, não outro tipo de login; equipes ficam para outra etapa.
2. **Dar acesso por projeto.** Separar “Meus serviços” de “Minhas contratações”. Trocar de área muda a visualização, não as permissões. O servidor confere vínculo e ação em cada solicitação, preservando rascunhos privados.
3. **Preservar convites.** Permitir revisão sem cadastro após confirmar o e-mail convidado. Vincular à conta só com e-mail verificado correspondente e confirmação explícita. Um convite não dá acesso a outros projetos nem revela se o e-mail tem cadastro.
4. **Manter aceites independentes.** A mesma conta não pode ocupar os dois lados da mesma negociação. Verificar isso ao criar, trocar destinatário, vincular convite e aceitar. Registrar a parte, a versão e a data de cada aceite. Sinalizar casos antigos em que as partes não sejam distinguíveis, sem presumir um segundo aceite.
5. **Migrar sem perder histórico.** Preservar contas, projetos, versões e vínculos já confirmados. Não conceder acesso novo só porque um cadastro diz “empresa”. Validar a migração em cópia da base.
6. **Testar antes de publicar.** Cobrir uso dos dois perfis, troca de área, isolamento entre projetos, convite sem cadastro, vínculo e revogação, bloqueio de autoaceite e preservação do histórico. Contas diferentes por si só não comprovam identidades distintas.

## 11. Separar oportunidades e negociação

1. **Feed de oportunidades.** No primeiro piloto, apenas contas com e-mail verificado veem oportunidades abertas. Cada cartão mostra o título, o resumo publicável, a categoria, o orçamento ou “A combinar”, o prazo e a ação “Enviar proposta”. E-mails, arquivos, conversas e propostas não aparecem no feed. O contratante cria, publica e encerra o próprio anúncio; encerrá-lo impede novas propostas, sem apagar as anteriores.
2. **Painel privado de negociação.** Cada candidatura abre uma conversa separada entre contratante e freelancer. Uma proposta ativa por freelancer e oportunidade, com versões para revisar escopo, prazo e valor. Uma alteração cria uma nova versão e não reaproveita aceites anteriores. Os candidatos não veem a identidade, as propostas nem as conversas dos demais.
3. **Da negociação à entrega.** Para o piloto, uma oportunidade admite uma contratação. Só o aceite das duas partes sobre a mesma versão vigente cria o projeto, uma única vez, e encerra a oportunidade para novas propostas. A criação e o encerramento ocorrem juntos no servidor. Negociações não selecionadas ficam com histórico privado e sem possibilidade de novo aceite. Aceitar a proposta não aprova a entrega; o projeto continua no fluxo de revisão existente. Manter também a criação por convite direto, sem anúncio no feed.
4. **Telas e estados fáceis de entender.** Usar “Oportunidades” para encontrar trabalho e “Negociações” para acompanhar propostas. Exibir estado e próximo passo em linguagem simples, sem depender de cor. Antes de confirmar, resumir o que a pessoa está aceitando e o que acontece depois.
5. **Critérios de aprovação.** Testar a visibilidade do feed, anúncio encerrado, separação entre candidaturas, bloqueio de autoaceite, troca de versão e dois aceites finais simultâneos sem criar projetos duplicados nem selecionar dois freelancers. Validar a compreensão do fluxo sem instruções externas antes de publicar.
