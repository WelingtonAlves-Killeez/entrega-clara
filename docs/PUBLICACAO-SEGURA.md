# Publicação segura do Entrega Clara

O repositório é público. Trate commits, anexos em PR e vídeos como cópias que qualquer pessoa pode baixar ou replicar. A visibilidade pública do código não dá acesso às contas, negociações ou entregas do serviço.

| Pode publicar | Não publicar |
| --- | --- |
| Código e configuração genérica, sem valores de produção. | Segredos, tokens do bot, credenciais SMTP e Git, chaves de convite, certificados privados, cookies e URLs assinadas válidas. |
| Testes, exemplos com `example.com`, arquitetura e instruções com campos em branco. | Bancos SQLite, arquivos WAL, backups, exportações, registros de acesso e listas de e-mails dos convidados. |
| Vídeos e imagens gravados em ambiente isolado, identificados como fictícios. | Gravações de sessões reais, e-mails, nomes, mensagens, notificações ou negociações de clientes. Nem se o projeto tiver sido encerrado. |
| Minutas genéricas e documentação pública de operação. | Contratos assinados, documentos de identificação, anexos, comprovantes reais, endereços de rede do piloto ou painéis administrativos. |

Antes de enviar, confira os arquivos preparados e os commits que entrarão na branch. Revise cada gravação para procurar abas, notificações, conteúdo de downloads, endereços e metadados inesperados. As duas demonstrações no diretório de mídia foram gravadas com dados fictícios, códigos simulados sem validade no serviço e links de exemplo. O que aparece como negociação ou contrato é apenas simulação.

Se um segredo real for exposto, revogue ou rotacione primeiro e avalie o acesso aos dados. Apagar o arquivo em um novo commit não o remove de commits anteriores ou cópias públicas. [Orientações do GitHub para remover dados sensíveis](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
