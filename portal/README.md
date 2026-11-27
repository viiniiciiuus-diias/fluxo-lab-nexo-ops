# Portal

Flask + waitress. Login, perfis e permissões por página, registro de acesso assinado (HMAC em corrente),
2 etapas (TOTP), tema claro/escuro e o mapa 3D do estoque (`/estoque`, three.js).

- `servidor/app.py`: rotas, CSRF, cabeçalhos de segurança (CSP), `/interno/autorizar` usado pelo Caddy.
- `servidor/contas.py`, `senhas.py`: sessões, bloqueio por tentativas, scrypt.
- `servidor/registro.py`: registro de acesso; `admin_local.py verificar-registro` confere a corrente.
- `servidor/estoque.py`: lê a planilha do estoque (nunca altera) e guarda as edições num banco próprio.
- `iniciar_portal.pyw`: inicializador da empresa (Caddy HTTPS + painéis); na demonstração use o
  `iniciar_demo.py` da raiz.

Testes: `python -m pytest -q` (nesta pasta).
