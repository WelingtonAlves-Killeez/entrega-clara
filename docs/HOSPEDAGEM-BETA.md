# Hospedagem do Entrega Clara | decisão para o piloto

Opção preferida: usar um VPS Linux já controlado pelo operador. Sem servidor existente, a opção de custo zero a verificar é uma instância **Always Free** da Oracle com volume persistente. O cadastro exige cartão para verificação e a capacidade não é garantida. Não autorizar upgrade ou serviço pago por padrão. Não usar crédito de teste como se fosse serviço gratuito permanente. [Oracle: elegibilidade e verificação](https://www.oracle.com/cloud/free/faq/) · [Limites dos recursos](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm).

- **Render grátis:** serve para demonstração descartável, não para esta beta. Sem disco persistente, o SQLite se perde em reinícios/redeploys; envio SMTP nas portas usuais também é bloqueado. [Render](https://render.com/docs/free).
- **DigitalOcean Droplet:** não é substituição direta do fluxo atual. A configuração padrão bloqueia SMTP 25/465/587. Só considerar com transporte de e-mail por API HTTPS ou rota permitida e validada. [DigitalOcean](https://docs.digitalocean.com/support/why-is-smtp-blocked/).
- **E-mail:** usar caixa/remetente dedicado ao domínio do piloto. O Brevo é uma opção a verificar; informa 300 envios diários no plano gratuito. Antes de convidar usuários, validar remetente, entregabilidade, retenção e acesso ao serviço em três caixas controladas. [Brevo](https://help.brevo.com/hc/en-us/articles/208589409-About-Brevo-s-pricing-plans).

Para implantar faltam confirmar acesso ao VPS, domínio ou subdomínio sob controle do operador e remetente autorizado. Não colocar dados do notebook, segredos de e-mail nem senhas de acesso na branch. Não publicar nem enviar convites até checar as condições em [LIBERACAO-BETA.md](LIBERACAO-BETA.md).
