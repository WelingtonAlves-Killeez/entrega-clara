# Segurança e privacidade do Entrega Clara

**Decisão atual: não abrir para uso real.** As verificações usam banco temporário com dados fictícios. A beta fechada tem um ponto de entrada separado, atrás de proxy HTTPS, e ainda precisa ser verificada no host escolhido. Veja o [roteiro de liberação](LIBERACAO-BETA.md).

## O que verificamos localmente

- Uma conta não pode ver, enviar versões nem renovar links em projetos de outra.
- Sair encerra a sessão no servidor. O banco não guarda o valor reutilizável do cookie de sessão e senhas iguais recebem hashes diferentes.
- Repetir falhas de login aciona um limite temporário por e-mail. Os formulários recusam origens externas e a aplicação rejeita nomes de host não locais.
- Links expirados ou trocados não abrem a revisão nem aceitam respostas antigas.
- O convite não verificado só mostra a tela de confirmação. Nomes, links, versões, respostas e histórico permanecem ocultos. O endereço destinatário é escolhido pelo freelancer e não é mostrado ao convidado.
- Código de 8 dígitos, uso único, válido por até 10 minutos e ligado ao navegador. O sistema limita tentativas e reenvios. O acesso verificado dura até uma hora, limitado pela validade do convite; trocar o link ou o destinatário revoga o acesso.
- As páginas pedem ao navegador para não armazenar respostas no cache, proíbem incorporação em outros sites e não enviam o endereço de revisão como referência a sites externos.
- Campos de texto de entrega são exibidos como texto, não interpretados como HTML.
- O rascunho comercial permanece privado. Só a versão que o responsável compartilha é mostrada ao cliente verificado; o aceite de cada parte é registrado por versão. O destinatário pode ser corrigido apenas antes de um vínculo, da primeira proposta compartilhada ou da primeira entrega. Após isso, crie outro projeto para outro cliente. A regra também preserva o sigilo de projetos históricos sem destinatário cadastrado.
- A restauração de um banco fictício preservou dados e não reativou sessões, códigos ou convites. O arquivo de backup ainda precisa de armazenamento protegido.

- O feed só mostra os campos publicados do anúncio para contas verificadas. Uma validação bloqueia e-mails e URLs em formatos comuns, mas o resumo deve ser revisado antes de ser publicado.
- Cada negociação é restrita às duas contas participantes. O sistema confere a versão vigente, impede autoaceite e registra uma única contratação por anúncio em transação. O acesso ao projeto do contratante é separado do acesso do freelancer.
- Um projeto por convite direto só passa ao painel do cliente depois da confirmação do convite e de uma ação explícita da conta verificada que corresponde ao destinatário. Trocar o link invalida o convite anterior e não remove um vínculo já confirmado. Para outro cliente, crie outro projeto.

- Somente quando habilitados explicitamente no servidor local de demonstração, anexos novos aceitam PDF, PNG, JPEG ou TXT até 5 MiB, somente do proprietário verificado. O limite acumulado é de 25 MiB por projeto, 100 MiB por freelancer e 1 GiB de dados de anexos na instalação. Até duas leituras e validações multipart simultâneas por processo; não é limite do total de conexões. ZIP já armazenado só pode ser baixado pelas partes autorizadas nesse modo explícito, sem permitir novos envios desse tipo. Fora desse modo, downloads e novos envios ficam bloqueados.
- Anexos não são descompactados, interpretados ou executados no servidor. O download força o salvamento; a verificação do formato e o SHA-256 não detectam malware. Links externos não são buscados pela aplicação e ainda exigem cuidado do usuário.

## O que bloqueia o uso real

1. **Identidade:** verificar no ambiente de homologação como os códigos chegam e como os erros de envio são tratados. O Gmail aceitou envios locais de cadastro, convite e recuperação no teste com SMTP real; no piloto HTTPS local o e-mail foi simulado.
2. **Acesso:** manter o isolamento por conta, checar permissões em cada ação e revogar convites e sessões. A expiração do convite não deve apagar o histórico.
3. **Dados:** proteger banco e backups, restringir acesso, definir o prazo de retenção e testar uma restauração. Os links de revisão continuam sendo credenciais. O SQLite guarda uma semente por projeto, não o link válido. A assinatura usa uma chave separada, que deve ficar fora de repositórios e backups do banco. Banco e backups não são criptografados pelo aplicativo. Links externos também precisam de permissões no serviço de origem.
4. **Hospedagem:** validar HTTPS, cookies seguros, limites de tentativas e ausência de tokens nos registros do servidor e do proxy.
5. **Anexos e abuso:** deixar a beta com links externos autorizados até definir retenção, cotas operacionais e isolamentos; só liberar upload real com quarentena e análise de conteúdo isolada. Medir limites de conexões, disco, cabeçalhos e cadência no proxy e revisar proteção contra abuso de autenticação e e-mail. O servidor WSGI local não é adequado para exposição pública.
6. **Liberação:** repetir o teste pelo proxy HTTPS privado com freelancer, contratante e observador, executar análise de segurança sobre o commit candidato e obter revisão independente antes do lançamento. Validar o aviso de privacidade, os termos, os canais de suporte e a minuta fora do ambiente de demonstração.

Referências de engenharia: [OWASP File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html) · [OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html).

## Rodar as verificações

No Windows, na pasta do projeto: `py -3 -m unittest discover -v`.

A bateria local não substitui uma revisão independente da hospedagem e da aplicação.


## Verificação de transporte local

A suíte também pode ser executada contra uma instância TLS na interface local. As verificações cobrem a marca Secure nos cookies de formulário, sessão e revisão. O e-mail continua simulado até testar com um remetente real. Não confundir esse ensaio com configuração e auditoria da hospedagem final.


## Migração dos convites

A primeira abertura de um banco antigo pela versão nova expira os links antigos e revoga os códigos e as autorizações de convidados. Projetos, propostas, entregas e vínculos de contas ficam intactos. Para convidar de novo, abra o projeto e use **Trocar link**. Não volte a abrir esse banco com a versão anterior.

A prévia local salva a chave persistente em um arquivo separado com sufixo `.invite-key`. Não compartilhe nem faça commit desse arquivo. A cópia feita por `backup.py` não inclui a chave e invalida convites e sessões de propósito. Cópias antigas do banco devem continuar protegidas, mesmo depois da migração.
