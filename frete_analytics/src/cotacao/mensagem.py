"""Montagem do texto da cotação, no mesmo formato do modelo usado no WhatsApp."""
from decimal import Decimal

from . import config


def _metro(valor):
    return f"{valor:.2f}".replace(".", ",")


def _moeda(valor):
    v = f"{Decimal(valor):,.2f}"
    return v.replace(",", "X").replace(".", ",").replace("X", ".")


def _cnpj(doc):
    if len(doc) == 14:
        return f"{doc[:2]}.{doc[2:5]}.{doc[5:8]}/{doc[8:12]}-{doc[12:]}"
    if len(doc) == 11:
        return f"{doc[:3]}.{doc[3:6]}.{doc[6:9]}-{doc[9:]}"
    return doc


def linhas_volumes(caixas_msg, medidas):
    """Uma linha por tipo de caixa. Retorna (linhas, avisos)."""
    linhas, avisos = [], []
    agrupado = {}
    for c in caixas_msg:
        agrupado[c["codigo"]] = agrupado.get(c["codigo"], 0) + c["quantidade"]
    for codigo, qtd in agrupado.items():
        m = medidas.get(codigo or "")
        if not m:
            avisos.append(f"Medidas não encontradas para '{codigo or 'caixa sem tipo'}' ({qtd} volume(s)).")
            linhas.append(f"{qtd} VOL - A - ? - L - ? - C - ?")
            continue
        linhas.append(
            f"{qtd} VOL - A - {_metro(m['altura'])} - L - {_metro(m['largura'])} - C - {_metro(m['comprimento'])}"
        )
    return linhas, avisos


def montar(pedido, grupo, medidas):
    """Retorna (texto, avisos)."""
    linhas_vol, avisos = linhas_volumes(grupo["caixas"], medidas)
    total = grupo["total_volumes"]
    sem_tipo = total - sum(c["quantidade"] for c in grupo["caixas"])
    if sem_tipo > 0:
        linhas_vol.append(f"{sem_tipo} VOL - A - ? - L - ? - C - ?")
        avisos.append(f"{sem_tipo} volume(s) sem tipo de caixa: preencha as medidas antes de enviar.")
    kg = total * config.KG_POR_CAIXA
    valor = pedido.get("valor_total") or pedido.get("valor_produtos") or 0

    texto = "\n".join([
        f"Remetente: {config.REMETENTE_NOME}  CNPJ: {config.REMETENTE_CNPJ} CEP: {config.REMETENTE_CEP}",
        f"Cliente: {pedido['nome_cliente']}",
        f"CNPJ: {_cnpj(pedido['cnpj'])}",
        f"Cidade: {pedido['cidade']} - Estado: {pedido['uf']} - CEP: {pedido['cep']}",
        "",
        *linhas_vol,
        "",
        f"{kg} KG - R$ {_moeda(valor)}",
        "FRETE PAGO PELO REMETENTE.",
    ])
    return texto, avisos
