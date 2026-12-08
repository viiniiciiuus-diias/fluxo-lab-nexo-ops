"""Relatório da Fitora, a filial 0002 (03/12, pedido do usuário: "relatórios à parte para a Fitora, com informações
das lojas, influencer e tudo que faturamos").

Fonte: `data/fitora.db` (DANFEs em PDF da pasta NOTAS FITORA, lidas por `scripts/ler_danfe_fitora.py`), pelas
mesmas contas do painel Fitora (`utils/fitora.py`):
- faturamento = valor COBRADO das notas de venda (venda menos a bonificação que vem dentro dela), como na matriz;
- loja = um CNPJ (cada loja da RFL é um cliente); empresa = raiz do CNPJ;
- marketing/influencer, transferência e "a classificar" vêm da classificação do painel (aba Classificar notas);
  venda marcada como marketing/influencer ou transferência não conta como loja/cliente, e o faturamento não muda.

Devolve um `relatorios.Relatorio` (prefixo "Fitora"): a página Relatórios mostra e o mesmo motor gera Excel e PDF.
"""
from __future__ import annotations

from datetime import timedelta

import pandas as pd

from . import fitora as N
from . import relatorios as rel

PREFIXO = "Fitora"
TABELAS = ["Por tipo de nota", "Evolução mensal", "Top lojas", "Por empresa", "Por UF", "Marketing e influencers",
           "Top produtos", "Transferências", "Notas"]
DETALHE = {"Notas"}
RESUMIDO = ["Por tipo de nota", "Evolução mensal", "Top lojas", "Marketing e influencers"]

ROTULO_CLASSE = {N.MKT: "Marketing/Influencer", "cliente": "Venda (loja/cliente)", N.TRANSF: "Transferência",
                 N.A_CLASSIFICAR: "A classificar"}


def registrar():
    """Põe as seções do relatório nas listas do motor de relatórios (uma vez; idempotente)."""
    rel.TABELAS_DISPONIVEIS.setdefault(PREFIXO, TABELAS)
    rel.RESUMIDO_TABELAS.setdefault(PREFIXO, RESUMIDO)
    rel.TABELAS_DETALHE.update(DETALHE)


registrar()


def _moeda(v):
    return rel.moeda(v)


def _tipo_da_nota(notas):
    """Venda, Bonificação, Marketing/Influencer, Transferência, A classificar (uma por nota, para a visão "tudo")."""
    tipo = pd.Series("Outras", index=notas.index, dtype=object)
    tipo[notas["tipo"].eq("venda")] = "Venda"
    tipo[notas["tipo"].eq("bonificação")] = "Bonificação"
    tipo[notas["classe"].eq(N.MKT)] = "Marketing/Influencer"
    tipo[notas["classe"].eq(N.TRANSF) | notas["tipo"].eq("transferência")] = "Transferência"
    tipo[notas["classe"].eq(N.A_CLASSIFICAR) & ~notas["tipo"].eq("venda")] = "A classificar"
    return tipo


def montar(notas_todas, itens_todos, inicio, fim):
    """Relatório do período [inicio, fim] (datas). `notas_todas`/`itens_todos` = `fitora.carregar()`."""
    r = rel.Relatorio(prefixo=PREFIXO, titulo="Fitora (filial 0002)")
    if notas_todas is None or notas_todas.empty:
        r.vazio = True
        r.avisos.append("O banco da Fitora ainda não foi lido (DANFEs da pasta NOTAS FITORA).")
        return r
    fim_dia = pd.Timestamp(fim) + pd.Timedelta(hours=23, minutes=59, seconds=59)
    notas, itens = N.filtrar(notas_todas, itens_todos, pd.Timestamp(inicio), fim_dia)
    if notas.empty:
        r.vazio = True
        return r
    res = N.resumo(notas)
    # mesmo número de dias logo antes, para comparar
    dias = (pd.Timestamp(fim) - pd.Timestamp(inicio)).days + 1
    ant_fim = pd.Timestamp(inicio) - timedelta(days=1)
    ant_ini = ant_fim - timedelta(days=dias - 1)
    n_ant, _ = N.filtrar(notas_todas, itens_todos, ant_ini, ant_fim + pd.Timedelta(hours=23, minutes=59, seconds=59))
    fat_ant = N.resumo(n_ant)["faturamento"] if not n_ant.empty else 0.0
    var = rel._variacao(res["faturamento"], fat_ant)

    r.kpis = [
        ("Faturamento (valor cobrado)", res["faturamento"], "moeda",
         f"{var:+.1f}% vs período anterior".replace(".", ",") if var is not None else "sem período anterior"),
        ("Notas de venda", res["notas_venda"], "int", f"{res['notas']} nota(s) no total"),
        ("Lojas atendidas", res["clientes"], "int", f"{res['empresas']} empresa(s)"),
        ("Ticket médio", res["ticket_medio"], "moeda", "por nota de venda"),
        ("Bonificações", res["bonificacoes"], "moeda", "notas de bonificação + bonificado dentro das vendas"),
        ("Marketing/Influencer", res["valor_mkt"], "moeda",
         f"{res['notas_mkt']} nota(s), {res['destinatarios_mkt']} destinatário(s)"),
    ]
    if res.get("notas_transf"):
        r.kpis.append(("Transferências", res["valor_transf"], "moeda", f"{res['notas_transf']} nota(s), fora do faturamento"))
    if res["a_classificar"]:
        r.avisos.append(f"{res['a_classificar']} nota(s) fora da RFL ainda a classificar (painel Fitora, aba Classificar "
                        "notas): entram como estão até serem marcadas.")
    if res["itens_incompletos"]:
        r.avisos.append(f"{res['itens_incompletos']} nota(s) com itens incompletos na DANFE (o total da nota está certo).")

    # ---- tabelas ----
    f_m = {"Faturamento": "moeda", "Valor": "moeda", "Ticket médio": "moeda", "% do total": "pct", "% acumulado": "pct",
           "Notas": "int", "Lojas": "int", "Quantidade": "num", "Produtos enviados": "num", "Última compra": "data",
           "Primeira": "data", "Última": "data", "Emissão": "data", "Valor da NF": "moeda", "Valor cobrado": "moeda"}

    tipo = _tipo_da_nota(notas)
    valor_tipo = notas["valor_cobrado"].where(tipo.eq("Venda"), notas["valor_total"])
    por_tipo = (pd.DataFrame({"Tipo de nota": tipo, "Notas": 1, "Valor": valor_tipo})
                .groupby("Tipo de nota", as_index=False).sum().sort_values("Valor", ascending=False))
    tot = float(por_tipo["Valor"].sum()) or 1.0
    por_tipo["% do total"] = por_tipo["Valor"] / tot * 100
    r.tabelas.append(rel.Tabela("Por tipo de nota", por_tipo.reset_index(drop=True), f_m,
                                grafico=("rosca", "Tipo de nota", "Valor"), pdf_linhas=None))

    mensal = N.por_mes(notas)
    if not mensal.empty:
        mensal = mensal.rename(columns={"mes": "Mês", "faturamento": "Faturamento", "notas": "Notas",
                                        "clientes": "Lojas"})
        mensal["Mês"] = mensal["Mês"].map(lambda m: f"{m[5:7]}/{m[:4]}" if isinstance(m, str) and len(m) >= 7 else m)
        mensal["Ticket médio"] = mensal["Faturamento"] / mensal["Notas"].where(mensal["Notas"] > 0)
        r.tabelas.append(rel.Tabela("Evolução mensal", mensal[["Mês", "Notas", "Lojas", "Faturamento", "Ticket médio"]]
                                    .reset_index(drop=True), f_m, grafico=("coluna", "Mês", "Faturamento"),
                                    pdf_linhas=None))

    cli = N.clientes(notas)
    if not cli.empty:
        rank = N.ranking_lojas(cli).rename(columns={
            "posicao": "Posição", "loja": "Loja", "empresa": "Empresa", "faturamento": "Faturamento", "pct": "% do total",
            "pct_acum": "% acumulado", "notas": "Notas", "ticket": "Ticket médio", "ultima": "Última compra",
            "cnpj": "CNPJ"})
        rank["UF"] = rank["CNPJ"].map(dict(zip(cli["cnpj"], cli["uf"])))
        r.tabelas.append(rel.Tabela("Top lojas", rank[["Posição", "Loja", "UF", "Notas", "Faturamento", "% do total",
                                                       "% acumulado", "Ticket médio", "Última compra", "CNPJ"]],
                                    {**f_m, "Posição": "int"}, grafico=("barra", "Loja", "Faturamento"), pdf_linhas=15))
        emp = (cli.assign(raiz=cli["cnpj"].astype(str).str[:8])
               .groupby("empresa", as_index=False).agg(Lojas=("cnpj", "nunique"), Notas=("notas", "sum"),
                                                       Faturamento=("faturamento", "sum"))
               .rename(columns={"empresa": "Empresa"}).sort_values("Faturamento", ascending=False))
        emp["% do total"] = emp["Faturamento"] / (float(emp["Faturamento"].sum()) or 1.0) * 100
        r.tabelas.append(rel.Tabela("Por empresa", emp.reset_index(drop=True), f_m, pdf_linhas=10))
        uf = (cli.groupby("uf", as_index=False).agg(Lojas=("cnpj", "nunique"), Notas=("notas", "sum"),
                                                    Faturamento=("faturamento", "sum"))
              .rename(columns={"uf": "UF"}).sort_values("Faturamento", ascending=False))
        uf["% do total"] = uf["Faturamento"] / (float(uf["Faturamento"].sum()) or 1.0) * 100
        r.tabelas.append(rel.Tabela("Por UF", uf.reset_index(drop=True), f_m, grafico=("barra", "UF", "Faturamento"),
                                    pdf_linhas=15))

    inf = N.influencers(notas[notas["classe"].eq(N.MKT)], itens)
    if not inf.empty:
        inf = inf.rename(columns={"influencer": "Destinatário", "notas": "Notas", "valor": "Valor",
                                  "primeira": "Primeira", "ultima": "Última", "produtos": "Produtos enviados"})
        r.tabelas.append(rel.Tabela("Marketing e influencers", inf[["Destinatário", "Notas", "Produtos enviados", "Valor",
                                                                    "Primeira", "Última"]].reset_index(drop=True),
                                    f_m, grafico=("barra", "Destinatário", "Valor"), pdf_linhas=15))

    prod = N.produtos(itens)
    if not prod.empty:
        prod = prod.rename(columns={"codigo": "Código", "descricao": "Produto", "quantidade": "Quantidade",
                                    "valor": "Faturamento", "notas": "Notas"})
        prod["% do total"] = prod["Faturamento"] / (float(prod["Faturamento"].sum()) or 1.0) * 100
        r.tabelas.append(rel.Tabela("Top produtos", prod[["Código", "Produto", "Quantidade", "Faturamento", "Notas",
                                                          "% do total"]].reset_index(drop=True), f_m, pdf_linhas=15))

    transf = notas[tipo.eq("Transferência")]
    if not transf.empty:
        t = transf[["numero", "data", "destinatario", "natureza", "valor_total"]].rename(columns={
            "numero": "NF", "data": "Emissão", "destinatario": "Destinatário", "natureza": "Natureza",
            "valor_total": "Valor da NF"}).sort_values("Emissão")
        r.tabelas.append(rel.Tabela("Transferências", t.reset_index(drop=True), f_m, pdf_linhas=15))

    det = notas.assign(_tipo=tipo, _classe=notas["classe"].map(ROTULO_CLASSE).fillna(notas["classe"]))
    det = det[["numero", "data", "_tipo", "_classe", "destinatario", "documento", "uf", "valor_total",
               "valor_cobrado"]].rename(columns={
                   "numero": "NF", "data": "Emissão", "_tipo": "Tipo", "_classe": "Classificação",
                   "destinatario": "Destinatário", "documento": "CNPJ/CPF", "uf": "UF", "valor_total": "Valor da NF",
                   "valor_cobrado": "Valor cobrado"}).sort_values(["Emissão", "NF"])
    r.tabelas.append(rel.Tabela("Notas", det.reset_index(drop=True), f_m, detalhe=True))

    # ---- destaques ----
    d = r.destaques
    d.append(f"Faturamento de {_moeda(res['faturamento'])} em {res['notas_venda']} nota(s) de venda para "
             f"{res['clientes']} loja(s) (ticket médio de {_moeda(res['ticket_medio'])}).")
    if var is not None:
        d.append(f"{rel._p(abs(var))}% {'acima' if var >= 0 else 'abaixo'} do período anterior de mesmo tamanho "
                 f"({_moeda(fat_ant)}).")
    if not cli.empty:
        top = rank.iloc[0]
        d.append(f"Maior loja: {top['Loja']} com {_moeda(top['Faturamento'])} "
                 f"({rel._p(top['% do total'])}% do faturamento).")
        top5 = float(rank.head(5)["% do total"].sum())
        d.append(f"As 5 maiores lojas somam {rel._p(top5)}% do faturamento.")
    if res["notas_mkt"]:
        d.append(f"Marketing/influencer: {res['notas_mkt']} nota(s) para {res['destinatarios_mkt']} destinatário(s), "
                 f"{_moeda(res['valor_mkt'])} em produtos.")
    if res.get("notas_transf"):
        d.append(f"Transferências: {res['notas_transf']} nota(s), {_moeda(res['valor_transf'])} (fora do faturamento).")
    if not prod.empty:
        p0 = prod.iloc[0]
        d.append(f"Produto com maior faturamento: {p0['Produto']} ({_moeda(p0['Faturamento'])}, "
                 f"{rel._p(p0['% do total'])}%).")
    return r
