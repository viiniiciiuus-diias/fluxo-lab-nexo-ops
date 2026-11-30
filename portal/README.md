# Portal

Flask + waitress. Login, perfis e permissões por página, registro de acesso assinado (HMAC em corrente),
2 etapas (TOTP), tema claro/escuro e o mapa 3D do estoque (`/estoque`, three.js).

- `servidor/app.py`: rotas, CSRF, cabeçalhos de segurança (CSP), `/interno/autorizar` usado pelo Caddy.
- `servidor/contas.py`, `senhas.py`: sessões, bloqueio por tentativas, scrypt.
- `servidor/registro.py`: registro de acesso; `admin_local.py verificar-registro` confere a corrente.
- `servidor/estoque.py`: lê a planilha do estoque (nunca altera) e guarda as edições num banco próprio.
  Etiquetas com QR code (`/estoque/etiquetas`, por produto ou por prateleira): a câmera do celular (ou o botão
  "Ler QR" da página, com o `BarcodeDetector` do navegador) abre o item já com **Mover**, **Subir** e **Sair**.
  O nível 1 é o picking e não é editado. Filtro por rua no mapa e busca pelo código do produto.
- Login com "Manter conectado neste aparelho" (12 h sem sair por tempo parado, para o celular do estoque) e
  link aberto de fora do navegador (QR, WhatsApp) recarregado de dentro do portal, porque os cookies são `SameSite=Strict`.
- `iniciar_portal.pyw`: inicializador da empresa (Caddy HTTPS + painéis); na demonstração use o
  `iniciar_demo.py` da raiz.

Testes: `python -m pytest -q` (nesta pasta).
