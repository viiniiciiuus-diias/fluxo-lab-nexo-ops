"""Gerador da mensagem de cotação de frete.

Junta três fontes:
- o PDF do pedido (cliente, CNPJ, cidade/UF/CEP, valor);
- a mensagem do grupo de expedição (tipo de envio e caixas);
- a tabela FRETES_ESTADOS_X_TRANSP.xlsx (medidas das caixas e
  transportadoras por estado).
"""
