# Frete Analytics

Painel Streamlit (`src/`) de fretes: cotações, análise, planilha de fretes, romaneios, saídas, canhotos,
agendamentos e ocorrências. Lê o banco do faturamento **só para leitura** (view `v_frete_nf`).

- `src/cotacao/registro.py`: cotações e respostas das transportadoras.
- `src/cotacao/atualizador.py` + `gravar_planilha.py`: linhas novas da planilha de fretes; grava pelo Excel
  (xlwings), só em célula vazia, depois da prévia.
- `src/cotacao/romaneio.py`: romaneio em Word, saída, retorno, canhotos e rastreio.
- `src/cotacao/leitor_pedido.py`: lê o PDF do pedido pela posição das palavras.

Testes: `python -m pytest -q` (nesta pasta).
