"""Rastreabilidade da recusa (14/12, pedido do usuário): NF recusada -> NF de entrada -> pedido novo -> NF substituta,
com os boletos de cada nota, alertas e linha do tempo. Só LEITURA (faturamento.db, financeiro.db e planilhas do
financeiro já lidas pela página).

Exemplo real: NF 281140 (recusada) -> 281150 (entrada, nota própria sem XML) -> pedido 419753 -> NF 281160 (substituta).

Regras (do pedido do usuário):
- o registro da recusa (`devolucoes_sem_xml`, utils/recusas.py) é a fonte: o sistema NUNCA liga notas pela sequência
  numérica. A "possível substituta" (mesmo CNPJ, mesmo valor, emitida depois) é só SUGESTÃO para a pessoa conferir;
- o pedido de cada NF vem do vínculo que o sistema já usa (`consulta.vinculos`: marcado à mão > lido do Protheus > regra
  CNPJ + valor + data), com a origem escrita ao lado;
- boleto de cada NF = parcela do XML (duplicatas) casada com o título do arquivo CNAB (financeiro.db), a baixa da
  TÍTULOS LIQUIDADOS e as listas de cobrança/protesto; a tratativa (baixa pedida, mantido, ...) é registrada pelo
  financeiro em `boletos_tratativas`. Nada é cancelado nem emitido aqui.
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from . import recusas

PAPEIS = ("Pedido original", "NF recusada", "NF de entrada", "Pedido novo", "NF substituta")
COR = {"ok": "🟢", "atencao": "🟡", "risco": "🔴", "info": "⚪"}


def _nota(conn, nf):
    if not nf:
        return None
    r = conn.execute(
        """SELECT id, CAST(numero AS INTEGER), status, data, destinatario, valor_total, documento_destinatario
           FROM notas WHERE CAST(numero AS INTEGER) = ? AND substr(chave_nfe, 7, 14) = ?
           ORDER BY status = 'AUTORIZADA' DESC LIMIT 1""", (int(nf), recusas.CNPJ_MATRIZ)).fetchone()
    if r is None:
        return None
    return {"id": r[0], "nf": r[1], "status": r[2], "data": r[3], "cliente": r[4], "valor": r[5], "doc": r[6] or ""}


def _pedido(conn, numero):
    if not numero:
        return None
    r = conn.execute("""SELECT numero, data, valor_total, condicao_descricao, vendedor FROM pedidos_pdf
                        WHERE numero = ? AND erro IS NULL ORDER BY versao DESC LIMIT 1""", (int(numero),)).fetchone()
    lib = None
    if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'pedidos_liberados'").fetchone():
        lib = conn.execute("""SELECT liberado_em, liberado_por, tipo, urgente FROM pedidos_liberados
                              WHERE numero = ? AND desfeito_em IS NULL ORDER BY id DESC LIMIT 1""", (int(numero),)).fetchone()
    return {"numero": int(numero), "data": r[1] if r else None, "valor": r[2] if r else None,
            "condicao": r[3] if r else None, "vendedor": r[4] if r else None,
            "liberado_em": lib[0] if lib else None, "liberado_por": lib[1] if lib else None}


def _inutilizado(conn, nf):
    return bool(nf) and conn.execute(
        "SELECT 1 FROM inutilizacoes WHERE ? BETWEEN n_ini AND n_fin AND cnpj = ? LIMIT 1",
        (int(nf), recusas.CNPJ_MATRIZ)).fetchone() is not None


def procurar(conn, numero, mapa):
    """ids das recusas ATIVAS ligadas ao número (NF recusada, substituta, entrada ou pedido de uma delas).
    `mapa` = {nf: pedido} de consulta.vinculos."""
    if not numero or not recusas._existe(conn, recusas.TABELA):
        return []
    n = int(numero)
    cols = recusas._colunas(conn)
    sub = "nf_substituta" if "nf_substituta" in cols else "NULL"
    ids = []
    for id_, venda, s, ent in conn.execute(
            f"SELECT id, nf_venda, {sub}, nf_devolucao FROM {recusas.TABELA} WHERE desfeita_em IS NULL"):
        nfs = [x for x in (venda, s, ent) if x]
        pedidos = {mapa.get(int(x)) for x in (venda, s) if x}
        if n in {int(x) for x in nfs} or n in pedidos:
            ids.append(int(id_))
    return ids


def sugestoes_substituta(conn, nf_recusada, limite_dias=60):
    """NFs que PODEM ser a substituta (mesmo CNPJ, mesmo valor, emitida depois, autorizada, ainda não usada como
    substituta). Só sugestão: quem confirma é a pessoa (nunca pela sequência numérica)."""
    n = _nota(conn, nf_recusada)
    if not n or not n["doc"]:
        return pd.DataFrame(columns=["NF", "Emissão", "Cliente", "Valor"])
    usadas = recusas.nfs_substitutas(conn)
    df = pd.read_sql_query(
        """SELECT CAST(numero AS INTEGER) AS NF, substr(data, 1, 10) AS "Emissão", destinatario AS Cliente,
                  valor_total AS Valor FROM notas
           WHERE status = 'AUTORIZADA' AND substr(chave_nfe, 7, 14) = ? AND documento_destinatario = ?
             AND ABS(valor_total - ?) < 0.01 AND data > ? AND julianday(data) - julianday(?) <= ?
             AND CAST(numero AS INTEGER) <> ? ORDER BY data""",
        conn, params=(recusas.CNPJ_MATRIZ, n["doc"], float(n["valor"] or 0), n["data"], n["data"], limite_dias,
                      int(nf_recusada)))
    return df[~df["NF"].isin(usadas)].reset_index(drop=True)


# ---------------------------------------------------------------- boletos de uma NF

def boletos_da_nf(conn, nf, titulos_cnab=None, liquidados=None, cobranca=None, protestados=None, tratativas=None,
                  hoje=None):
    """Uma linha por parcela do XML: vencimento, valor, nosso número + arquivo CNAB, baixa (liquidados), cobrança/
    protesto, última tratativa e a situação resumida. Título do CNAB sem parcela no XML também entra (linha extra)."""
    hoje = hoje or date.today()
    n = _nota(conn, nf)
    dups = []
    if n:
        dups = conn.execute("SELECT vencimento, valor FROM duplicatas WHERE nota_id = ? ORDER BY posicao",
                            (n["id"],)).fetchall()
    tit = titulos_cnab[titulos_cnab["nf"] == int(nf)] if titulos_cnab is not None and not titulos_cnab.empty else None
    usados = set()
    linhas = []

    def _casa_titulo(venc, valor):
        if tit is None:
            return None
        for i, t in tit.iterrows():
            if i in usados:
                continue
            if str(t["vencimento"])[:10] == venc and abs(float(t["valor"] or 0) - valor) < 0.01:
                usados.add(i)
                return t
        return None

    def _baixa(venc, valor):
        if liquidados is None or liquidados.empty:
            return None
        for _, b in liquidados.iterrows():
            if int(nf) in (b["nfs"] or []) and b["vencimento"] is not None and str(b["vencimento"])[:10] == venc \
                    and abs(float(b["valor"] or 0) - valor) < 0.05:
                return b
        return None

    def _lista(df, venc):
        if df is None or df.empty:
            return None
        for _, c in df.iterrows():
            nfs = recusas_nfs(c)
            if int(nf) in nfs and c["vencimento"] is not None and str(c["vencimento"])[:10] == venc:
                return c
        return None

    for venc, valor in dups:
        venc = str(venc)[:10]
        valor = round(float(valor or 0), 2)
        linhas.append(_linha(nf, venc, valor, _casa_titulo(venc, valor), _baixa(venc, valor), _lista(protestados, venc),
                             _lista(cobranca, venc), tratativas, hoje))
    if tit is not None:
        for i, t in tit.iterrows():
            if i not in usados:
                venc = str(t["vencimento"])[:10]
                valor = round(float(t["valor"] or 0), 2)
                lin = _linha(nf, venc, valor, t, _baixa(venc, valor), _lista(protestados, venc), _lista(cobranca, venc),
                             tratativas, hoje)
                lin["Parcela do XML"] = "não (só no CNAB)"
                linhas.append(lin)
    return pd.DataFrame(linhas, columns=COLUNAS_BOLETO)


COLUNAS_BOLETO = ["NF", "Vencimento", "Valor", "Parcela do XML", "Nosso número", "Arquivo CNAB", "Baixa",
                  "Cobrança/protesto", "Tratativa", "Situação", "_aberto", "_vencido", "_pago", "_registrado",
                  "_tratativa_concluida", "_baixa_em"]


def recusas_nfs(c):
    """NFs de uma linha das listas de cobrança (coluna nf pode ser número, texto ou lista)."""
    from .financeiro import nfs_do_documento
    v = c.get("nf")
    if isinstance(v, (list, tuple)):
        return [int(x) for x in v]
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return nfs_do_documento(c.get("seu_numero") or "")
    try:
        return [int(v)]
    except (TypeError, ValueError):
        return nfs_do_documento(str(v))


def _linha(nf, venc, valor, titulo, baixa, protesto, cobranca, tratativas, hoje):
    from .cnab import ACOES_CONCLUIDAS, ACOES_TRATATIVA
    nn = str(titulo["nosso_numero"]) if titulo is not None else ""
    trat = (tratativas or {}).get(nn) or (tratativas or {}).get(f"{nf}|{venc}")
    pago = baixa is not None and baixa["situacao"] in ("Liquidado", "Liquidado em cartório")
    baixado = baixa is not None and not pago
    vencido = bool(venc) and venc < hoje.isoformat()
    if pago:
        sit = f"🟢 pago em {pd.to_datetime(baixa['baixa']):%d/%m/%Y}"
    elif baixado:
        sit = f"⚪ baixado no banco em {pd.to_datetime(baixa['baixa']):%d/%m/%Y}"
    elif trat and trat[0] in ACOES_CONCLUIDAS:
        sit = f"⚪ {ACOES_TRATATIVA.get(trat[0], trat[0]).lower()}"
    elif protesto is not None:
        sit = "🔴 em cartório / protesto"
    elif titulo is not None and vencido:
        sit = "🔴 registrado no banco, VENCIDO e sem baixa"
    elif titulo is not None:
        sit = "🟡 registrado no banco, em aberto"
    else:
        sit = "⚪ não está em nenhum arquivo CNAB"
    return {"NF": int(nf), "Vencimento": venc, "Valor": valor, "Parcela do XML": "sim",
            "Nosso número": nn, "Arquivo CNAB": (titulo["arquivo"] if titulo is not None else ""),
            "Baixa": (f"{baixa['situacao']} {pd.to_datetime(baixa['baixa']):%d/%m/%Y}" if baixa is not None else ""),
            "Cobrança/protesto": ("protesto/cartório" if protesto is not None else
                                  ("lista de cobrança" if cobranca is not None else "")),
            "Tratativa": trat[1] if trat else "", "Situação": sit,
            "_aberto": not (pago or baixado or (trat and trat[0] in ACOES_CONCLUIDAS)), "_vencido": vencido,
            "_pago": pago, "_registrado": titulo is not None,
            "_tratativa_concluida": bool(trat and trat[0] in ACOES_CONCLUIDAS),
            "_baixa_em": baixa["baixa"] if baixa is not None else None}


# ---------------------------------------------------------------- a cadeia

def cadeia(conn, id_, mapa, origem, titulos_cnab=None, liquidados=None, cobranca=None, protestados=None,
           tratativas=None, hoje=None):
    """Tudo de uma recusa: {'registro', 'situacao', 'documentos' (DataFrame), 'boletos' (DataFrame), 'alertas'
    [(nível, texto)], 'linha_do_tempo' (DataFrame), 'historico' (DataFrame)}. None se o registro não existe."""
    hoje = hoje or date.today()
    reg = recusas.registro(conn, id_)
    if reg is None:
        return None
    r_full = conn.execute(f"SELECT registrada_em FROM {recusas.TABELA} WHERE id = ?", (int(id_),)).fetchone()
    venda, sub, ent = reg.get("nf_venda"), reg.get("nf_substituta"), reg.get("nf_devolucao")
    somente = bool(reg.get("somente_recusa"))
    nv, ns, ne = _nota(conn, venda), _nota(conn, sub), _nota(conn, ent)
    p_orig = mapa.get(int(venda)) if venda else None
    p_novo = mapa.get(int(sub)) if sub else None
    po, pn = _pedido(conn, p_orig), _pedido(conn, p_novo)
    situ = recusas.situacao(sub, somente)

    def _doc(papel, numero, data, valor, situacao, origem_txt):
        return {"Papel": papel, "Número": numero, "Data": data, "Valor": valor, "Situação": situacao,
                "De onde vem": origem_txt}

    docs = [
        _doc("Pedido original", p_orig, po["data"] if po else None, po["valor"] if po else None,
             "ligado à NF recusada" if p_orig else "não encontrado",
             origem.get(int(venda), "") if p_orig else "nenhum pedido baixado bate com a NF"),
        _doc("NF recusada", venda, nv["data"] if nv else None, nv["valor"] if nv else None,
             (f"{nv['status'].lower()} · fora do faturamento" if nv else "sem XML no banco"), "registro da recusa"),
        _doc("NF de entrada", ent, ne["data"] if ne else None, ne["valor"] if ne else None,
             ("XML no banco" if ne else ("inutilizada" if _inutilizado(conn, ent) else "nota própria sem XML"))
             if ent else "não informada (pode não existir)", "registro da recusa" if ent else ""),
        _doc("Pedido novo", p_novo, pn["data"] if pn else None, pn["valor"] if pn else None,
             ("liberado em " + pd.to_datetime(pn["liberado_em"]).strftime("%d/%m/%Y %H:%M")) if pn and pn["liberado_em"]
             else ("ligado à substituta" if p_novo else ("—" if not sub else "não encontrado")),
             origem.get(int(sub), "") if p_novo else ""),
        _doc("NF substituta", sub, ns["data"] if ns else None, ns["valor"] if ns else None,
             (f"{ns['status'].lower()} · soma no faturamento" if ns else "sem XML no banco ainda") if sub
             else ("não teve (somente recusa)" if somente else "PENDENTE: ainda não informada"),
             "registro da recusa" if sub else ""),
    ]
    documentos = pd.DataFrame(docs)

    bol = [boletos_da_nf(conn, x, titulos_cnab, liquidados, cobranca, protestados, tratativas, hoje) for x in (venda, sub)
           if x]
    boletos = pd.concat([b for b in bol if not b.empty], ignore_index=True) if any(not b.empty for b in bol) \
        else pd.DataFrame(columns=COLUNAS_BOLETO)
    alertas = _alertas(venda, sub, somente, ent, nv, ns, boletos)

    eventos = []

    def _ev(quando, texto):
        if quando:
            eventos.append({"Quando": pd.to_datetime(str(quando)[:19], errors="coerce"), "O que aconteceu": texto})

    if po:
        _ev(po["data"], f"Pedido {p_orig} emitido")
    if nv:
        _ev(nv["data"], f"NF {venda} emitida (R$ {float(nv['valor'] or 0):,.2f})".replace(",", "X").replace(".", ",").replace("X", "."))
    if r_full:
        _ev(r_full[0], "Recusa registrada no sistema" + (f": {reg.get('motivo')}" if reg.get("motivo") else ""))
    if ne:
        _ev(ne["data"], f"NF de entrada {ent} emitida")
    if pn:
        _ev(pn["data"], f"Pedido novo {p_novo} emitido")
        _ev(pn["liberado_em"], f"Pedido {p_novo} liberado para separação")
    if ns:
        _ev(ns["data"], f"NF substituta {sub} emitida")
    if titulos_cnab is not None and not titulos_cnab.empty:
        for (nf_t, arq, ger), _ in titulos_cnab[titulos_cnab["nf"].isin([x for x in (venda, sub) if x])].groupby(
                ["nf", "arquivo", "gerado_em"], dropna=False):
            _ev(ger, f"Boletos da NF {nf_t} na remessa {arq}")
    if not boletos.empty:
        for _, b in boletos.iterrows():
            if b["Baixa"]:
                _ev(b["_baixa_em"], f"Boleto da NF {b['NF']} venc. {b['Vencimento']}: {b['Baixa']}")
    hist = recusas.historico(conn, id_)
    for _, h in hist.iterrows():
        if h["Ação"] == "criada":          # a criação já está no evento "Recusa registrada"
            continue
        _ev(h["Quando"], f"Registro {h['Ação']}" + (f": {h['Campo']} {h['Antes']} → {h['Depois']}" if h["Campo"] else "")
            + (f" ({h['Por']})" if h["Por"] else ""))
    linha = pd.DataFrame(eventos, columns=["Quando", "O que aconteceu"])
    if not linha.empty:
        linha = linha.sort_values("Quando", kind="stable").reset_index(drop=True)
    return {"registro": reg, "situacao": situ, "documentos": documentos, "boletos": boletos, "alertas": alertas,
            "linha_do_tempo": linha, "historico": hist, "pedido_original": p_orig, "pedido_novo": p_novo}


def _alertas(venda, sub, somente, ent, nv, ns, boletos):
    al = []
    orig = boletos[boletos["NF"] == int(venda)] if venda and not boletos.empty else boletos.iloc[0:0]
    nova = boletos[boletos["NF"] == int(sub)] if sub and not boletos.empty else boletos.iloc[0:0]
    abertos = orig[orig["_aberto"] & orig["_registrado"]]
    if not abertos.empty and not nova.empty:
        al.append(("risco", f"Risco de cobrança em dobro: {len(abertos)} boleto(s) da NF recusada {venda} seguem abertos "
                            f"no banco e a substituta {sub} tem {len(nova)} parcela(s) própria(s). O financeiro decide: "
                            "pedir a baixa dos antigos ou manter (e não cobrar a nova). Registre a tratativa abaixo."))
    elif not abertos.empty:
        al.append(("atencao", f"{len(abertos)} boleto(s) da NF recusada {venda} seguem abertos no banco, sem tratativa."))
    venc = abertos[abertos["_vencido"]]
    if not venc.empty:
        al.append(("risco", f"{len(venc)} boleto(s) da NF recusada {venda} já VENCERAM sem baixa: o cliente pode estar "
                            "sendo cobrado (lista de cobrança/protesto) por uma nota que ele recusou."))
    if not orig.empty and orig["_pago"].any():
        al.append(("atencao", f"Há boleto da NF recusada {venda} PAGO: conferir com o cliente se vira crédito ou se a "
                              "substituta deve deixar de ser cobrada."))
    if sub and not nova.empty and not nova["_registrado"].any() and not nova["_pago"].any():
        al.append(("info", f"Os boletos da substituta {sub} ainda não estão em nenhuma remessa CNAB."))
    if not sub and not somente:
        al.append(("atencao", "Substituta ainda não informada (aguardando identificação). Se não houver reenvio, marque "
                              "\"Somente recusa\"."))
    if not ent:
        al.append(("info", "NF de entrada não informada: pode não existir (nem toda recusa gera nota própria)."))
    if sub and ns and nv and abs(float(ns["valor"] or 0) - float(nv["valor"] or 0)) >= 0.01:
        al.append(("info", f"Valor da substituta diferente da recusada (R$ {float(ns['valor']):.2f} x "
                           f"R$ {float(nv['valor']):.2f})."))
    if not al:
        al.append(("ok", "Nada pendente nesta recusa."))
    return al
