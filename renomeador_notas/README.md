# Renomeador de notas

Vigia a pasta de downloads (`watchdog`) e organiza o que o ERP baixa: DANFE, XML, boleto, CC-e, cancelamento,
inutilização e pedido. Identifica pelo **conteúdo** (não pelo nome) e nunca sobrescreve; tem `DRY_RUN`.
Não faz parte da demonstração web (é um programa de fundo do Windows), mas os testes rodam:
`python -m pytest -q` (nesta pasta).
