# Análise de faturamento

Painel Streamlit (`dashboard/`) e importação dos XMLs de NF-e (`scripts/importar_incremental.py`).

- `scripts/processar_xml.py`: lê NF-e, cancelamento, inutilização (com `defusedxml`) e grava no SQLite.
- `scripts/importar_incremental.py`: importa só o que é novo (nome + tamanho + data + SHA-256), com trava,
  modo simulação (`--simular`) e registro de cada execução.
- `scripts/ler_pedidos.py`, `scripts/ler_cce.py`, `scripts/ler_danfe_fitora.py`: pedidos, cartas de correção
  e DANFEs da filial em PDF.
- `scripts/robo_pedidos.py`: robô (Playwright) que baixa os pedidos do ERP; desligado na demonstração.
- `dashboard/utils/db.py`: esquema e migrações do banco (`PRAGMA user_version`).

Testes: `python -m pytest -q` (nesta pasta). Rodar sozinho: `streamlit run dashboard/app.py` (com
`CR_SEM_LOGIN=1`), ou tudo junto pelo `iniciar_demo.py` da raiz.
