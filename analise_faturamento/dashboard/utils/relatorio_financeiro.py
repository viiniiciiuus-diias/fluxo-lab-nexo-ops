"""Relatório Financeiro (02/12, pedido do usuário: "os boletos que estão para vencer também no relatório de financeiro").

Para o período escolhido na página Relatórios:
- boletos A VENCER entre hoje (ou o início, se for depois) e o fim do período, no mínimo até o fim do mês corrente
  (o "Mês atual" da página termina hoje): por dia, por cliente, por vendedor e a
  lista (só no Excel). Mesma regra da aba "A vencer" da página Financeiro (`financeiro.boletos_a_vencer`);
- títulos VENCIDOS: a lista mais atualizada de hoje (COBRANÇA DIÁRIA ou aba BANCO ATIVO), por faixa e por vendedor;
  é a situação de hoje, não depende do período;
- RECEBIDO no período (baixas da TÍTULOS LIQUIDADOS) por mês e conta;
- à vista / LINK PGTO a conferir (NF sem pagamento lançado);
- VENCIDOS ONTEM (03/12, usuário: "aba de vencidos ontem para acompanhamento"): boletos que venceram do último dia útil
  até ontem, com a situação (pago, na lista de cobrança, sem baixa). Relativo a hoje, não depende do período.

- PROTESTOS E JURÍDICO (fase 2, 03/12): aba PROTESTADO por etapa (gráfico) e a lista (só no Excel), e as PROMESSAS
  de pagamento escritas no Status das duas listas (vencidas primeiro). Situação de hoje, não depende do período.

No Excel, "Boletos a vencer", "Títulos vencidos" e "Vencidos ontem" vêm logo depois do Resumo (usuário, 03/12).

Planilhas do financeiro só LIDAS (cópia local, como na página). Devolve um `relatorios.Relatorio` (prefixo "Financeiro");
as seções são registradas aqui (`registrar`), sem mexer nas listas de `relatorios.py` (combinado com a sessão que
mexe no relatório de Vendas em 02/12). Na página Relatórios basta acrescentar o tipo "Financeiro".
"""
from __future__ import annotations

import calendar
from datetime import date

import pandas as pd

from . import consulta, financeiro as F, financeiro_db as FDB, saude
from . import relatorios as rel
from . import vendedores as V
from .paths import PROJECT_ROOT

PREFIXO = "Financeiro"
TITULO = "Relatório Financeiro"
TABELAS = ["Vencidos ontem", "A vencer por dia", "A vencer por cliente", "A vencer por vendedor", "Vencidos por faixa",
           "Vencidos por vendedor", "Recebido por mês", "À vista e link a conferir", "Boletos a vencer",
           "Títulos vencidos", "Protestos por etapa", "Promessas de pagamento", "Protestos e jurídico"]
DETALHE = {"Boletos a vencer", "Títulos vencidos", "Protestos e jurídico"}
RESUMIDO = ["Vencidos ontem", "Protestos por etapa", "Promessas de pagamento", "A vencer por dia", "Vencidos por faixa", "Recebido por mês", "À vista e link a conferir"]


def registrar():
    """Põe as seções do relatório nas listas do motor de relatórios (uma vez; idempotente)."""
    rel.TABELAS_DISPONIVEIS.setdefault(PREFIXO, TABELAS)
    rel.RESUMIDO_TABELAS.setdefault(PREFIXO, RESUMIDO)
    rel.TABELAS_DETALHE.update(DETALHE)
    for nome in ["Boletos a vencer", "Títulos vencidos", "Vencidos ontem"]:
        if nome not in rel.ABAS_LOGO_APOS_RESUMO:
            rel.ABAS_LOGO_APOS_RESUMO.append(nome)


registrar()


def _dados(conn, hoje):
    """Tudo o que o relatório lê: planilhas (cópia local) e banco do faturamento (só leitura)."""
    cam, _, _, nome = F.localizar_cobranca(hoje)
    data_aba, cob_dia = F.ler_cobranca(cam, nome) if cam else (None, pd.DataFrame(columns=F.COLS_COBRANCA))
    c, _, mod, n = F.localizar_protestados(hoje)
    ativo = F.ler_banco_ativo(c) if c else pd.DataFrame(columns=F.COLS_COBRANCA)
    protestados = F.ler_protestados(c) if c else pd.DataFrame(columns=F.COLS_COBRANCA)
    fonte, _, cobranca = F.escolher_lista([(nome, data_aba, cob_dia), (n, mod.date() if mod else None, ativo)])
    c, _, _, _ = F.localizar_contas_receber("T*TULOS LIQUIDADOS*.xlsx", hoje)
    liquidados = F.ler_liquidados(c) if c else pd.DataFrame(columns=F.COLS_LIQUIDADOS)
    pags = []
    for padrao, leitor in [("Entradas a vista*.xlsx", F.ler_entradas_a_vista),
                           ("Pagamentos Via Link Cart*.xlsx", F.ler_link_cartao),
                           ("Pagamentos Via Link Cielo*.xlsx", F.ler_link_cielo)]:
        c, _, _, _ = F.localizar_contas_receber(padrao, hoje)
        if c:
            pags.append(leitor(c))
    corrigidos = {}
    try:
        with FDB.conectar() as conn_fin:
            pags.append(FDB.como_pagamentos(FDB.ativos(conn_fin)))
            corrigidos = FDB.vendedores_corrigidos(conn_fin)
    except Exception:     # banco do financeiro indisponível: o relatório segue só com as planilhas
        pass
    notas = F.notas_da_matriz(conn, consulta.CNPJ_MATRIZ)
    vinc, _ = consulta.vinculos(conn)
    vend = V.atribuir(conn, notas[["numero", "documento_destinatario"]], vinculos=vinc)[["numero", "vendedor"]] \
        if not notas.empty else pd.DataFrame(columns=["numero", "vendedor"])
    vend["vendedor"] = vend["vendedor"].replace(V.SEM_VENDEDOR, "")
    codigos = saude.ler_condicoes_sem_boleto(PROJECT_ROOT / "config" / "condicoes_sem_boleto.txt")
    return {"fonte": fonte, "cobranca": cobranca, "protestados": protestados, "vendedores_corrigidos": corrigidos, "liquidados": liquidados, "pagamentos": F.juntar_pagamentos(*pags),
            "notas": notas, "vinc": vinc, "nfs_info": notas.merge(vend, on="numero", how="left"),
            "duplicatas": F.duplicatas_do_banco(conn, consulta.CNPJ_MATRIZ),
            "cond_nfs": F.condicoes_das_nfs(conn, codigos, vinc), "pedidos": F.pedidos_avista_link(conn, codigos),
            "conferidas": saude.conferidos(conn, "pagamento")}


def montar(conn, inicio, fim, hoje=None, dados=None):
    """Relatório Financeiro do período (conn = faturamento.db em só leitura). `dados`: para testes."""
    hoje = hoje or date.today()
    d = dados or _dados(conn, hoje)
    r = rel.Relatorio(prefixo=PREFIXO, titulo="Financeiro")

    # a vencer: de hoje (ou do início, se for depois) até o fim do período. 03/12: na página Relatórios o "Mês atual"
    # termina HOJE; com o período incluindo hoje, vai pelo menos até o fim do mês (senão mostraria só os de hoje)
    de = max(inicio, hoje)
    ate = max(fim, date(hoje.year, hoje.month, calendar.monthrange(hoje.year, hoje.month)[1])) if fim >= hoje else fim
    av = F.boletos_a_vencer(d["duplicatas"], d["liquidados"], d["cond_nfs"], hoje, ate) if fim >= hoje else \
        pd.DataFrame(columns=F.COLS_A_VENCER)
    if not av.empty:
        av = av[[v >= de for v in av["vencimento"]]]
        info = d["nfs_info"].drop_duplicates("numero").set_index("numero")
        av = av.assign(vendedor=av["numero"].map(info["vendedor"]).fillna(""))
    av_c = av[~av["exemplar"]] if not av.empty else av
    if fim < hoje:
        r.avisos.append("O período termina antes de hoje: não há boletos a vencer nele (os vencidos são os de hoje).")
    sete = F.boletos_a_vencer(d["duplicatas"], d["liquidados"], d["cond_nfs"], hoje)
    sete = sete[(sete["dias"] <= 7) & ~sete["exemplar"]] if not sete.empty else sete

    # vencidos: lista de hoje (sem Exemplar e sem a filial, como na tela)
    atr = F.aplicar_vendedores(F.atrasos(d["cobranca"], hoje, d["nfs_info"]), d.get("vendedores_corrigidos", {}))
    # fase 2, item 1: Status "PAGA COM ATRASO"/"PAGA EM CARTÓRIO" = já pago, só espera a baixa (fora do total)
    pagos_ag = atr[atr["pago_aguardando"] & ~atr["filial"]] if not atr.empty else atr
    atr_c = atr[~atr["exemplar"] & ~atr["filial"] & ~atr["pago_aguardando"]] if not atr.empty else atr
    ra = F.resumo_atrasos(atr_c)
    if d["fonte"]:
        r.avisos.append(f"Títulos vencidos: lista de hoje ({d['fonte']}), não depende do período.")

    # recebido no período
    liq = d["liquidados"]
    liq_p = liq[[b is not None and not pd.isna(b) and inicio <= b <= fim for b in liq["baixa"]]] if not liq.empty else liq
    # à vista / link a conferir (de qualquer data: não pode sumir pelo período)
    avl = F.avista_e_link(d["pedidos"], d["pagamentos"], F.nfs_por_pedido(d["vinc"]), d["notas"], hoje,
                          d["conferidas"])
    conf = avl[avl["situacao"] == F.SIT_SEM_PAGAMENTO] if not avl.empty else avl
    # protestos e jurídico + promessas (fase 2): situação de hoje, sem a filial
    jur = F.aplicar_vendedores(F.juridico(d.get("protestados", pd.DataFrame(columns=F.COLS_COBRANCA)), hoje,
                                          d["nfs_info"]), d.get("vendedores_corrigidos", {}))
    jur = jur[~jur["filial"]] if not jur.empty else jur
    rj = F.resumo_juridico(jur)
    prom = F.promessas([("Lista de cobrança", atr[~atr["filial"]] if not atr.empty else atr),
                        ("Protestos e jurídico", jur)], hoje)
    prom_venc = prom[prom["situacao_promessa"] == F.SIT_PR_VENCIDA] if not prom.empty else prom
    # vencidos ontem (do último dia útil até ontem), sem a filial; Exemplar entra marcada
    vo_de, vo_ate = F.janela_ontem(hoje)
    vo = F.vencidos_no_dia(d["duplicatas"], d["liquidados"], d["cond_nfs"], d["cobranca"], vo_de, vo_ate, hoje)
    vo = vo[~vo["filial"]] if not vo.empty else vo
    vo_aberto = vo[~vo["situacao"].isin([F.SIT_VO_PAGO, F.SIT_VO_PAGO_AGUARDANDO])] if not vo.empty else vo
    janela_txt = f"{vo_ate:%d/%m}" if vo_de == vo_ate else f"{vo_de:%d/%m} a {vo_ate:%d/%m}"

    if av.empty and atr.empty and liq_p.empty and conf.empty and vo.empty and jur.empty:
        r.vazio = True
        return r

    r.kpis = [
        ("A vencer no período", float(av_c["valor"].sum()) if not av_c.empty else 0.0, "moeda",
         f"{len(av_c)} boleto(s), de {de:%d/%m} a {ate:%d/%m}" if fim >= hoje else "período já passou"),
        ("Vence nos próximos 7 dias", float(sete["valor"].sum()) if not sete.empty else 0.0, "moeda",
         f"{len(sete)} boleto(s)"),
        ("Títulos vencidos (hoje)", ra["valor"], "moeda", f"{ra['titulos']} título(s) de {ra['clientes']} cliente(s)"),
        ("Recebido no período", float(liq_p["valor"].fillna(0).sum()) if not liq_p.empty else 0.0, "moeda",
         f"{len(liq_p)} baixa(s) na TÍTULOS LIQUIDADOS"),
        ("À vista/link a conferir", int(len(conf)), "int", "NF sem pagamento lançado"),
        ("Protesto e jurídico", rj["total"][0], "moeda",
         f"{rj['total'][1]} título(s); com o advogado {rel_moeda(rj['advogado'][0])}; confissão de dívida à parte "
         f"({rel_moeda(rj['confissao'][0])})"),
        ("Promessas vencidas", int(len(prom_venc)), "int",
         f"{rel_moeda(prom_venc['valor'].sum())} prometidos e ainda na lista" if not prom_venc.empty else "nenhuma"),
        ("Vencidos ontem sem baixa", float(vo_aberto["valor"].sum()) if not vo_aberto.empty else 0.0, "moeda",
         f"{len(vo_aberto)} de {len(vo)} boleto(s) vencidos em {janela_txt}"),
    ]

    if not av_c.empty:
        dia = F.a_vencer_por(av_c, "vencimento", "Vencimento").sort_values("Valor", ascending=False).iloc[0]
        r.destaques.append(f"Dia com mais a vencer: {dia['Vencimento']:%d/%m} ({rel_moeda(dia['Valor'])}, "
                           f"{int(dia['Títulos'])} boleto(s)).")
        cli = F.a_vencer_por(av_c, "destinatario", "Cliente").sort_values("Valor", ascending=False).iloc[0]
        r.destaques.append(f"Cliente com mais a vencer no período: {cli['Cliente']} ({rel_moeda(cli['Valor'])}).")
    if not atr_c.empty:
        r.destaques.append(f"Maior atraso: {ra['maior_atraso']} dias; mais de 90 dias: {rel_moeda(ra['mais_90'])}.")
    if not conf.empty:
        r.destaques.append(f"{len(conf)} NF(s) à vista/link sem pagamento lançado nas planilhas: conferir.")

    if not prom_venc.empty:
        r.destaques.append(f"{len(prom_venc)} promessa(s) de pagamento vencida(s) sem o título sair da lista: "
                           + "; ".join(f"{c} ({dp:%d/%m})" for c, dp in zip(prom_venc["cliente"].head(5),
                                                                            prom_venc["data_promessa"].head(5))) + ".")
    if not jur.empty:
        r.destaques.append(f"Protesto e jurídico: {rel_moeda(rj['total'][0])} em {rj['total'][1]} título(s), "
                           f"{rel_moeda(rj['advogado'][0])} com o advogado.")
    if not pagos_ag.empty:
        r.destaques.append(f"{len(pagos_ag)} título(s) da lista de cobrança marcados como pagos, aguardando a baixa "
                           f"({rel_moeda(pagos_ag['valor'].sum())}): fora do total vencido.")
    if not vo_aberto.empty:
        r.destaques.append(f"Vencidos ontem ({janela_txt}) ainda sem baixa: {len(vo_aberto)} boleto(s), "
                           f"{rel_moeda(vo_aberto['valor'].sum())}.")
    if not vo.empty:
        ordem = {F.SIT_VO_SEM_BAIXA: 0, F.SIT_VO_COBRANCA: 1, F.SIT_VO_PAGO_AGUARDANDO: 2, F.SIT_VO_PAGO: 3}
        vo = vo.assign(_o=vo["situacao"].map(ordem)).sort_values(["_o", "vencimento", "destinatario"])
        det = vo[["situacao", "vencimento", "numero", "n_dup", "valor", "destinatario", "condicao", "exemplar",
                  "origem"]].rename(columns={"situacao": "Situação", "vencimento": "Vencimento", "numero": "NF",
                                             "n_dup": "Parcela", "valor": "Valor", "destinatario": "Cliente",
                                             "condicao": "Condição", "exemplar": "Exemplar", "origem": "Origem"})
        det["Vencimento"] = pd.to_datetime(det["Vencimento"])
        det["Exemplar"] = det["Exemplar"].map({True: "sim", False: ""})
        r.tabelas.append(rel.Tabela("Vencidos ontem", det.reset_index(drop=True),
                                    {"Valor": "moeda", "Vencimento": "data"}, pdf_linhas=None))
        r.avisos.append(f"Vencidos ontem: boletos vencidos em {janela_txt} (do último dia útil até ontem), situação de hoje.")

    if not jur.empty:
        pe = F.por_etapa(jur).drop(columns=["Grupo"])     # no PDF a coluna estreita quebrava as palavras
        r.tabelas.append(rel.Tabela("Protestos por etapa", pe, {"Valor": "moeda", "Total com encargos": "moeda",
                                                                "Títulos": "int", "Clientes": "int"},
                                    grafico=("barra", "Etapa", "Valor"), pdf_linhas=None))
    if not prom.empty:
        pr = prom[["situacao_promessa", "data_promessa", "cliente", "nf", "valor", "status", "origem"]].rename(columns={
            "situacao_promessa": "Promessa", "data_promessa": "Prometido para", "cliente": "Cliente", "nf": "NF",
            "valor": "Valor", "status": "Status na planilha", "origem": "Lista"})
        pr["Prometido para"] = pd.to_datetime(pr["Prometido para"])
        r.tabelas.append(rel.Tabela("Promessas de pagamento", pr.reset_index(drop=True),
                                    {"Valor": "moeda", "Prometido para": "data"}, pdf_linhas=None))
    if not jur.empty:
        det = jur.sort_values(["ordem_etapa", "vencimento"])[[
            "etapa", "cliente", "nf", "vencimento", "dias", "valor", "total", "observacao", "situacao", "vendedor"]].rename(
            columns={"etapa": "Etapa", "cliente": "Cliente", "nf": "NF", "vencimento": "Vencimento",
                     "dias": "Dias de atraso", "valor": "Valor", "total": "Total com encargos", "observacao": "Cartório",
                     "situacao": "Status na planilha", "vendedor": "Vendedor"})
        det["Vencimento"] = pd.to_datetime(det["Vencimento"])
        r.tabelas.append(rel.Tabela("Protestos e jurídico", det.reset_index(drop=True),
                                    {"Valor": "moeda", "Total com encargos": "moeda", "Vencimento": "data",
                                     "Dias de atraso": "int"}, detalhe=True))

    fmt_v = {"Valor": "moeda", "Títulos": "int", "NFs": "int"}
    if not av_c.empty:
        por_dia = F.a_vencer_por(av_c, "vencimento", "Vencimento").sort_values("Vencimento")
        por_dia["Vencimento"] = pd.to_datetime(por_dia["Vencimento"])
        r.tabelas.append(rel.Tabela("A vencer por dia", por_dia.reset_index(drop=True), {**fmt_v, "Vencimento": "data"},
                                    grafico=("coluna", "Vencimento", "Valor"), pdf_linhas=None))
        r.tabelas.append(rel.Tabela("A vencer por cliente", F.a_vencer_por(av_c, "destinatario", "Cliente")
                                    .sort_values("Valor", ascending=False).reset_index(drop=True), fmt_v,
                                    grafico=("barra", "Cliente", "Valor")))
        r.tabelas.append(rel.Tabela("A vencer por vendedor", F.a_vencer_por(av_c, "vendedor", "Vendedor")
                                    .sort_values("Valor", ascending=False).reset_index(drop=True), fmt_v,
                                    grafico=("barra", "Vendedor", "Valor")))
    if not atr_c.empty:
        fmt_a = {"Valor": "moeda", "Títulos": "int", "Clientes": "int", "Maior atraso (dias)": "int"}
        r.tabelas.append(rel.Tabela("Vencidos por faixa", F.por_faixa(atr_c), fmt_a,
                                    grafico=("coluna", "Faixa de atraso", "Valor"), pdf_linhas=None))
        r.tabelas.append(rel.Tabela("Vencidos por vendedor", F.agrupar(atr_c, "vendedor", "Vendedor"), fmt_a))
    if not liq_p.empty:
        rec = F.recebido_por_mes(liq_p)
        r.tabelas.append(rel.Tabela("Recebido por mês", rec, {"Valor": "moeda", "Títulos": "int"}, pdf_linhas=None))
    if not conf.empty:
        c2 = conf[["pedido", "tipo", "cliente", "condicao", "valor_pedido", "nfs", "emissao", "dias_uteis"]].rename(
            columns={"pedido": "Pedido", "tipo": "Tipo", "cliente": "Cliente", "condicao": "Condição",
                     "valor_pedido": "Valor do pedido", "nfs": "NF", "emissao": "Emissão",
                     "dias_uteis": "Dias úteis desde a NF"})
        c2["Emissão"] = pd.to_datetime(c2["Emissão"])
        r.tabelas.append(rel.Tabela("À vista e link a conferir", c2.reset_index(drop=True),
                                    {"Valor do pedido": "moeda", "Emissão": "data", "Dias úteis desde a NF": "int"},
                                    pdf_linhas=None))
    if not av.empty:
        det = av[["vencimento", "dias", "numero", "n_dup", "valor", "destinatario", "vendedor", "condicao",
                  "exemplar"]].rename(columns={"vencimento": "Vencimento", "dias": "Dias para vencer", "numero": "NF",
                                             "n_dup": "Parcela", "valor": "Valor", "destinatario": "Cliente",
                                             "vendedor": "Vendedor", "condicao": "Condição", "exemplar": "Exemplar"})
        det["Vencimento"] = pd.to_datetime(det["Vencimento"])
        det["Exemplar"] = det["Exemplar"].map({True: "sim", False: ""})
        r.tabelas.append(rel.Tabela("Boletos a vencer", det.reset_index(drop=True),
                                    {"Valor": "moeda", "Vencimento": "data", "Dias para vencer": "int"}, detalhe=True))
    if not atr.empty:
        det = atr.assign(pago_aguardando=atr["pago_aguardando"].map({True: "sim", False: ""}))[[
            "cliente", "nf", "vencimento", "dias", "faixa", "valor", "multa", "juros", "total", "observacao",
            "situacao", "pago_aguardando", "vendedor", "nome_conta"]].rename(columns={"pago_aguardando": "Pago, aguardando baixa",
                       "cliente": "Cliente", "nf": "NF", "vencimento": "Vencimento", "dias": "Dias de atraso",
                       "faixa": "Faixa", "valor": "Valor", "multa": "Multa", "juros": "Juros",
                       "total": "Total com encargos", "observacao": "Observação", "situacao": "Situação",
                       "vendedor": "Vendedor", "nome_conta": "Conta"})
        det["Vencimento"] = pd.to_datetime(det["Vencimento"])
        r.tabelas.append(rel.Tabela("Títulos vencidos", det.reset_index(drop=True),
                                    {"Valor": "moeda", "Multa": "moeda", "Juros": "moeda", "Total com encargos": "moeda",
                                     "Vencimento": "data", "Dias de atraso": "int"}, detalhe=True))
    return r


def rel_moeda(v):
    return f"R$ {float(v or 0):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
