# Homologação privada do Entrega Clara

## 1. Ponto de partida
- Usar a revisão `5a98323` como referência: fluxo completo e 54 testes passaram localmente. Não tratar isso como validação remota.
- Criar instância separada, em porta diferente, com banco novo e dados fictícios. Não abrir ou migrar o banco do piloto.
- Não fazer merge, deploy público, abrir portas no roteador nem usar Tailscale Funnel.

## 2. Antes de liberar acesso
- Manter a aplicação ouvindo apenas em loopback. Confirmar como o proxy informa esquema e host. Configurar uma origem HTTPS exata para a homologação: não aceitar hosts arbitrários nem confiar em cabeçalhos de encaminhamento enviados pelo navegador.
- Verificar, através do proxy, formulários, login, cookies seguros, links e proteção de origem. Repetir testes locais para confirmar que o modo atual continua funcionando.
- Se for usar Tailscale Serve no Windows, instalar e configurar apenas após autorização. Usar nome neutro de teste: o nome do certificado pode ser público embora o acesso ao serviço fique privado. Limitar o acesso de rede à porta HTTPS e às identidades previstas. Primeiro validar com dispositivos próprios; não compartilhar a máquina ou enviar convite a terceiros sem permissão.
- Validar entrega de e-mail somente em caixas de teste autorizadas. Usar remetente e credenciais fora do Git, da gravação e dos logs. Preparar backup e verificar restauração em outra cópia.

## 3. Sessão de teste
- Com um dispositivo fora da rede local e autenticado na rede privada, abrir pelo HTTPS. Confirmar à parte que um dispositivo não autorizado não abre o serviço.
- No ambiente de teste, usar três contas distintas: contratante, freelancer e observador. O contratante publica; o freelancer encontra a oportunidade, propõe e negocia; ambos aceitam; freelancer entrega; contratante pede ajuste e aprova a nova versão. O observador não deve ver negociação, projeto ou entrega privados.
- Checar convite atual e revogado, recuperação de senha e encerramento da sessão anterior. Na primeira rodada humana, anotar o que a pessoa não encontra sem instrução. Não registrar códigos ou dados pessoais numa gravação.
- Corrigir bloqueios e repetir os cenários afetados. Só depois propor beta fechado. Desativar o serviço e revogar acessos de teste ao encerrar.

Referências: [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve) · [Certificados HTTPS](https://tailscale.com/docs/how-to/set-up-https-certificates).
