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
