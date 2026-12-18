"""Visão geral das devoluções (10/12, pedido do usuário: "uma página para devolução, com todas as informações: pedido,
pedido novo caso tenha, nota, valor, se tinha boleto").

Junta numa tabela só, uma linha por devolução:
- **recusas** (`devolucoes_sem_xml`, utils/recusas.py): NF recusada (original), NF de entrada da Nexo Ops, NF substituta;
- **trocas** (`notas_troca`, utils/trocas.py): NF original devolvida e a NF nova (de troca).

Para cada uma: pedido da NF original e pedido da NF nova (NF -> pedido por `consulta.vinculos`: à mão > lido do Protheus >
CNPJ + valor + data; se não achar, o número de pedido escrito no motivo), valores, condição de pagamento do pedido e se ela
gera boleto (mesma regra da Saúde dos dados), parcelas do XML e boletos achados na pasta. Só leitura.
"""
from __future__ import annotations

import re

import pandas as pd

from . import consulta, recusas, trocas
from .separacao import condicoes_dos_pedidos

RE_PEDIDO = re.compile(r"pedido\s*(?:n[ºo°.]*\s*)?(\d{5,})", re.I)

COLUNAS = ["Tipo", "Pedido", "NF original", "Valor", "Boleto", "Pedido novo", "NF nova", "Valor da nova", "Cliente",
           "Situação", "Emissão", "Condição de pagamento", "Parcelas no XML", "Boletos na pasta", "NF de entrada",
           "Emissão da nova", "Boleto da nova", "Motivo", "Origem do pedido"]


def _parcelas(conn):
    """{nf: (quantidade, soma)} das duplicatas do XML (notas autorizadas da matriz)."""
    try:
        rows = conn.execute(
            """SELECT CAST(n.numero AS INTEGER), COUNT(d.id), SUM(d.valor) FROM duplicatas d JOIN notas n ON n.id = d.nota_id
               WHERE substr(n.chave_nfe, 7, 14) = ? GROUP BY CAST(n.numero AS INTEGER)""", (recusas.CNPJ_MATRIZ,))
        return {int(nf): (int(q), float(v or 0)) for nf, q, v in rows}
    except Exception:          # banco antigo, sem a tabela duplicatas
        return {}


def _boleto_txt(gera, tem_parcelas=False):
    """Pela condição do pedido; sem condição lida, as parcelas do XML indicam boleto provável (LINK PGTO também traz
    parcelas, por isso "provável")."""
    if gera is None:
        return "provável (parcelas no XML)" if tem_parcelas else "?"
    return "gera boleto" if gera else "sem boleto"


def visao(conn, codigos_sem_boleto=None, boletos_por_nf=None):
    """DataFrame com as COLUNAS, uma linha por devolução (recusas e trocas ativas), da mais nova para a mais antiga.
    `boletos_por_nf`: {nf: quantidade} da pasta de boletos (saude.boletos_por_nf); None = não conferido."""
    mapa, origem = consulta.vinculos(conn)
    cond = condicoes_dos_pedidos(conn, codigos_sem_boleto or set())
    parc = _parcelas(conn)

    def pedido_de(nf, motivo=""):
        if nf is None or pd.isna(nf):
            return None, ""
        p = mapa.get(int(nf))
        if p is not None:
            return int(p), origem.get(int(nf), "")
        m = RE_PEDIDO.search(motivo or "")
        return (int(m.group(1)), "escrito no motivo") if m else (None, "")

    def condicao(p):
        txt, gera = cond.get(int(p), ("", None)) if p else ("", None)
        return txt, gera

    def parcelas_txt(nf):
        if nf is None or pd.isna(nf) or int(nf) not in parc:
            return "nenhuma"
        q, v = parc[int(nf)]
        return f"{q} (R$ {v:,.2f})".replace(",", "X").replace(".", ",").replace("X", ".")

    def pasta_txt(nf):
        if boletos_por_nf is None:
            return "não conferido"
        if nf is None or pd.isna(nf):
            return ""
        q = boletos_por_nf.get(int(nf))
        return "nenhum" if q is None else (f"{q} boleto(s)" if q else "sim")

    linhas = []
    for _, r in recusas.lista(conn).iterrows():
        nf = r["NF recusada"]
        p, orig = pedido_de(nf, r["Motivo"])
        nova = r["NF substituta"] if pd.notna(r["NF substituta"]) else None
        p_novo, _ = pedido_de(nova)
        if p_novo is None:            # "reenvio com pedido novo 412345" escrito no motivo
            outros = [int(x) for x in RE_PEDIDO.findall(r["Motivo"] or "") if p is None or int(x) != p]
            p_novo = outros[0] if outros and nova is not None else None
        txt, gera = condicao(p)
        txt_n, gera_n = condicao(p_novo)
        linhas.append({
            "Tipo": "Recusa", "Situação": r["Situação"], "Cliente": r["Cliente"], "Pedido": p, "NF original": nf,
            "Emissão": r["Emissão"], "Valor": r["Valor"], "Condição de pagamento": txt,
            "Boleto": _boleto_txt(gera, pd.notna(nf) and int(nf) in parc), "Parcelas no XML": parcelas_txt(nf), "Boletos na pasta": pasta_txt(nf), "NF de entrada": r["NF de entrada"],
            "Pedido novo": p_novo, "NF nova": nova, "Emissão da nova": r["Emissão da substituta"],
            "Valor da nova": r["Valor da substituta"],
            "Boleto da nova": (_boleto_txt(gera_n, int(nova) in parc) + (f" ({txt_n})" if txt_n else ""))
            if nova is not None else "",
            "Motivo": r["Motivo"], "Origem do pedido": orig})
    for _, r in trocas.lista(conn).iterrows():
        nf_orig = r["Substitui a NF"] if pd.notna(r["Substitui a NF"]) else None
        p, orig = pedido_de(nf_orig, r["Observação"])
        p_novo, _ = pedido_de(r["NF"])
        txt, gera = condicao(p)
        txt_n, gera_n = condicao(p_novo)
        boleto_nova = r["Boleto"] or ""                   # "Continua o boleto da nota original" / "Boleto próprio"
        valor_orig = None
        if nf_orig is not None:
            v = conn.execute("SELECT valor_total FROM notas WHERE CAST(numero AS INTEGER) = ? AND status = 'AUTORIZADA'",
                             (int(nf_orig),)).fetchone()
            valor_orig = float(v[0]) if v and v[0] is not None else None
        linhas.append({
            "Tipo": "Troca", "Situação": r["Motivo"], "Cliente": r["Cliente"], "Pedido": p, "NF original": nf_orig,
            "Emissão": r["Emissão da original"], "Valor": valor_orig, "Condição de pagamento": txt,
            "Boleto": _boleto_txt(gera, nf_orig is not None and int(nf_orig) in parc),
            "Parcelas no XML": parcelas_txt(nf_orig), "Boletos na pasta": pasta_txt(nf_orig),
            "NF de entrada": None, "Pedido novo": p_novo, "NF nova": r["NF"], "Emissão da nova": r["Emissão"],
            "Valor da nova": r["Valor"], "Boleto da nova": boleto_nova, "Motivo": r["Observação"] or r["Motivo"],
            "Origem do pedido": orig})
    df = pd.DataFrame(linhas, columns=COLUNAS)
    for c in ("Pedido", "NF original", "NF de entrada", "Pedido novo", "NF nova"):
        df[c] = pd.array(pd.to_numeric(df[c], errors="coerce"), dtype="Int64")
    for c in ("Emissão", "Emissão da nova"):
        df[c] = pd.to_datetime(df[c], errors="coerce")
    for c in ("Valor", "Valor da nova"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    for c in ("Condição de pagamento", "Motivo", "Origem do pedido", "Boleto da nova", "Cliente"):
        df[c] = df[c].fillna("")
    return df.sort_values("Emissão", ascending=False, na_position="last").reset_index(drop=True)
