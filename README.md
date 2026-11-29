# Entrega Clara

Portal local para freelancers registrarem versões, receberem pedidos de ajuste e guardarem aprovações. Consulte `docs/ESCOPO.md` e `docs/PLANEJAMENTO.md` antes de ampliar o produto.

## O que já funciona

- Painel do freelancer com estado de cada projeto e histórico de entregas.
- Portal do cliente com a versão mais recente em destaque e decisões registradas por versão.
- Link de revisão sem cadastro, com validade de sete dias e opção de renovação.

## Rodar no Windows

Na pasta do projeto, execute `py -3 app.py` e abra http://127.0.0.1:8063 no navegador. O protótipo usa apenas a biblioteca padrão do Python e cria o banco SQLite automaticamente. Para parar, use Ctrl+C no terminal.

## Roteiro de demo

1. Crie o projeto **Site do Ateliê Sol** para o cliente fictício **Ateliê Sol**.
2. Envie a versão 1 usando `https://example.com/` como link fictício.
3. Abra a visão do cliente e peça um ajuste. Volte ao projeto e atualize a página.
4. Registre a versão 2 e aprove pelo mesmo link depois de atualizar a visão do cliente.
5. Confira que o histórico mantém as duas decisões em suas versões.

## Como o projeto foi montado

- `app.py`: rotas HTTP, regras de revisão e armazenamento em SQLite.
- `style.css`: interface responsiva, sem dependências de frontend.
- `test_portal.py`: testes por HTTP com banco temporário, incluindo o fluxo de aprovação e a expiração de links.

## Testes

`py -3 -m unittest discover -v`

## Limites do protótipo

Servidor só em loopback, sem autenticação de produção ou hospedagem. A sessão do freelancer pertence ao navegador que criou o projeto. O link de revisão é uma credencial de acesso: use somente dados fictícios. O servidor não acessa links de entrega; eles só são abertos pelo navegador quando alguém clica.
