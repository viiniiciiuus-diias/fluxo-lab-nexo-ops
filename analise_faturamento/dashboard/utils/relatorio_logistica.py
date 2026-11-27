"""Relatório de logística (26/11, pedido do usuário; liberado para o Líder da logística).

Junta, para o período escolhido na página Relatórios:
- separação e liberação (banco do faturamento: fila, `separacao_eventos`, `separacao_mensagens`): liberados por dia,
  tempo de separação, tempo da liberação até a NF, por conferente, por transporte, pedidos parados;
- faturados: NFs de venda da matriz (quantidade e volumes);
- romaneios, entregas do nosso carro por motorista e por veículo, não entregues e canhotos (banco do Frete Analytics,
  `cotacoes.db`, SÓ LEITURA, como o Resumo do dia já faz);
- fretes por transportadora (planilha FRETES MENSAIS, a mesma do relatório de Fretes).

Devolve um `relatorios.Relatorio` (prefixo "Logística"): a página mostra e o mesmo motor gera Excel e PDF.
Sem nome de cliente nas tabelas de resumo; o detalhe pedido a pedido (só no Excel) traz o cliente, como a tela.
"""
from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from . import analise_relatorio, avisos_frete
from . import relatorios as rel
from . import separacao as sep

PREFIXO = "Logística"
TABELAS = ["Por dia", "Por conferente", "Por transporte", "Romaneios por transportadora", "Saídas por dia",
           "Nosso carro por motorista", "Nosso carro por veículo", "Canhotos do nosso carro",
           "Fretes por transportadora", "Pedidos parados", "Pedidos", "Entregas"]
DETALHE = {"Pedidos", "Entregas"}
RESUMIDO = ["Por dia", "Por conferente", "Nosso carro por motorista", "Fretes por transportadora"]


def _entre(serie, inicio, fim):
    d = pd.to_datetime(serie, errors="coerce").dt.date
    return (d >= inicio) & (d <= fim)


def _horas(a, b):
    """Horas entre dois instantes (None se faltar algum ou se b < a)."""
    a, b = pd.to_datetime(a, errors="coerce"), pd.to_datetime(b, errors="coerce")
    # a NF vem com fuso ("...-03:00") e a separação não: as duas no horário local, sem fuso
    a, b = (x.tz_localize(None) if pd.notna(x) and x.tzinfo else x for x in (a, b))
    if pd.isna(a) or pd.isna(b) or b < a:
        return None
    return (b - a).total_seconds() / 3600


def dados_separacao(conn, inicio, fim, hoje=None):
    """DataFrame dos pedidos LIBERADOS no período (etapa 'entregue'), com conferente, transporte, caixas, NF e tempos."""
    q = sep.quadro(conn, hoje or date.today())
    if q.empty:
        return q
    q = q[_entre(q["entregue"], inicio, fim)].copy()
    msgs = sep.mensagens(conn)
    q["conferiu"] = q["pedido"].map(lambda p: (msgs.get(int(p)) or {}).get("separador") or "(sem nome)")
    q["transporte"] = q["pedido"].map(lambda p: (msgs.get(int(p)) or {}).get("envio") or "A DEFINIR")
    q["caixas"] = q["pedido"].map(lambda p: (msgs.get(int(p)) or {}).get("caixas") or "")
    q["volumes"] = pd.to_numeric(q["pedido"].map(lambda p: (msgs.get(int(p)) or {}).get("volumes")), errors="coerce")
    # hora da NF (o quadro só traz o dia): da tabela notas
    nfs = {int(r[0]): r[1] for r in conn.execute(
        "SELECT CAST(numero AS INTEGER), data FROM notas WHERE status = 'AUTORIZADA'")}
    q["nf_em"] = q["nf"].map(lambda n: nfs.get(int(n)) if pd.notna(n) else None)
    q["horas_ate_nf"] = [_horas(e, n) for e, n in zip(q["entregue"], q["nf_em"])]
    q["dia"] = pd.to_datetime(q["entregue"], errors="coerce").dt.date
    return q


def faturados(conn, inicio, fim):
    """(NFs de venda autorizadas da matriz no período, volumes) pela v_frete_nf."""
    r = conn.execute(
        """SELECT COUNT(*), COALESCE(SUM(volumes), 0) FROM v_frete_nf
           WHERE status = 'AUTORIZADA' AND venda = 1 AND substr(chave_nfe, 7, 14) = ?
             AND substr(data, 1, 10) BETWEEN ? AND ?""",
        (sep.CNPJ_MATRIZ, inicio.isoformat(), fim.isoformat())).fetchone()
    return int(r[0] or 0), int(r[1] or 0)


def dados_entregas(conn_frete, inicio, fim, na_pasta=None):
    """Uma linha por NF de romaneio ATIVO do período (dia do romaneio): transportadora, motorista, veículo, saída,
    retorno, não entregue e canhoto. Vazio se o banco do frete não tiver as tabelas."""
    colunas = ["romaneio", "dia", "transportadora", "motorista", "veiculo", "nf", "volumes", "saiu_em", "retornou_em",
               "nao_entregue", "canhoto"]
    tem = avisos_frete._tem
    if conn_frete is None or not (tem(conn_frete, "romaneios") and tem(conn_frete, "romaneio_notas")):
        return pd.DataFrame(columns=colunas)
    mot = ("(SELECT nome FROM motoristas m WHERE m.id = r.motorista_id)" if tem(conn_frete, "motoristas") else "NULL")
    vei = ("(SELECT nome FROM veiculos v WHERE v.id = r.veiculo_id)" if tem(conn_frete, "veiculos") else "NULL")
    sai = ("(SELECT saiu_em FROM romaneio_saidas s WHERE s.romaneio_id = r.id AND s.desfeita_em IS NULL "
           "ORDER BY s.id DESC LIMIT 1)" if tem(conn_frete, "romaneio_saidas") else "NULL")
    ret = ("(SELECT retornou_em FROM romaneio_retornos t WHERE t.romaneio_id = r.id AND t.desfeita_em IS NULL "
           "ORDER BY t.id DESC LIMIT 1)" if tem(conn_frete, "romaneio_retornos") else "NULL")
    df = pd.read_sql_query(f"""
        SELECT r.id AS romaneio, r.dia, UPPER(r.transportadora) AS transportadora, {mot} AS motorista,
               {vei} AS veiculo, n.nf, n.volumes, {sai} AS saiu_em, {ret} AS retornou_em,
               n.nao_entregue_em IS NOT NULL AS nao_entregue
        FROM romaneio_notas n JOIN romaneios r ON r.id = n.romaneio_id
        WHERE r.cancelado_em IS NULL AND r.dia BETWEEN ? AND ?
        ORDER BY r.id, n.nf""", conn_frete, params=(inicio.isoformat(), fim.isoformat()))
    if df.empty:
        return pd.DataFrame(columns=colunas)
    com = set(na_pasta or {})
    if tem(conn_frete, "canhotos"):
        com |= {int(r[0]) for r in conn_frete.execute("SELECT nf FROM canhotos")}
    sem = ({int(r[0]) for r in conn_frete.execute("SELECT nf FROM canhotos_ausentes WHERE desfeito_em IS NULL")}
           if tem(conn_frete, "canhotos_ausentes") else set())
    df["canhoto"] = df["nf"].map(lambda n: "com canhoto" if int(n) in com else ("sem canhoto" if int(n) in sem
                                                                               else "aguardando"))
    df["nao_entregue"] = df["nao_entregue"].astype(bool)
    return df[colunas]


def _por(df, chave, rotulo):
    g = df.groupby(chave, dropna=False)
    out = pd.DataFrame({
        rotulo: [str(k) for k in g.size().index],
        "Pedidos": g.size().values,
        "Volumes": g["volumes"].sum(min_count=1).fillna(0).astype(int).values,
        # mediana: um lançamento fora da curva (início num dia, término no outro) não puxa o número
        "Separação (mediana, min)": g["minutos_separacao"].median().round(1).values,
        "Liberação até a NF (mediana, h)": g["horas_ate_nf"].median().round(1).values,
    })
    return out.sort_values("Pedidos", ascending=False).reset_index(drop=True)


def montar(conn, inicio, fim, conn_frete=None, fretes_prep=None, canhotos_na_pasta=None, hoje=None):
    """Relatório de logística do período. `fretes_prep`: saída de `relatorios.preparar_fretes` (ou None)."""
    r = rel.Relatorio(prefixo=PREFIXO, titulo="Logística")
    s = dados_separacao(conn, inicio, fim, hoje)
    n_fat, vol_fat = faturados(conn, inicio, fim)
    e = dados_entregas(conn_frete, inicio, fim, canhotos_na_pasta)
    if s.empty and not n_fat and e.empty:
        r.vazio = True
        return r
    if conn_frete is None:
        r.avisos.append("Banco do Frete Analytics não encontrado: romaneios, motoristas e canhotos ficaram de fora.")

    nc = e[e["transportadora"] == avisos_frete.NOSSO_CARRO] if not e.empty else e
    horas_fora = []
    if not nc.empty:
        por_rom = nc.drop_duplicates("romaneio")
        horas_fora = [h for h in (_horas(a, b) for a, b in zip(por_rom["saiu_em"], por_rom["retornou_em"]))
                      if h is not None]
    # 26/11 (usuário, item 5): quantos pedidos estão esperando o faturamento AGORA (liberados, ainda sem NF)
    q_agora = sep.quadro(conn, hoje or date.today())
    para_faturar = int((q_agora["situacao"] == sep.NO_FATURAMENTO).sum()) if not q_agora.empty else 0
    r.kpis = [
        ("Aguardando faturamento", para_faturar, "int", "liberados, ainda sem NF (agora)"),
        ("Pedidos liberados", len(s), "int", "para faturamento no período"),
        ("Tempo de separação", s["minutos_separacao"].median() if not s.empty else None, "num",
         "minutos, mediana (início ao término)"),
        ("Liberação até a NF", pd.Series(s.get("horas_ate_nf", []), dtype="float").median() if not s.empty else None,
         "num", "horas, mediana"),
        ("NFs de venda", n_fat, "int", f"{vol_fat} volume(s)"),
        ("Entregas do nosso carro", int(nc["nf"].nunique()) if not nc.empty else 0, "int",
         f"{int(nc['romaneio'].nunique()) if not nc.empty else 0} romaneio(s)"),
        ("Não entregues", int(e["nao_entregue"].sum()) if not e.empty else 0, "int", "NFs que voltaram"),
    ]
    if horas_fora:
        r.kpis.append(("Tempo médio na rua", sum(horas_fora) / len(horas_fora), "num", "horas (saída ao retorno)"))

    # destaques
    if not s.empty:
        conf = s[s["conferiu"] != "(sem nome)"].groupby("conferiu").size().sort_values(ascending=False)
        if not conf.empty:
            r.destaques.append(f"Quem mais conferiu: {conf.index[0]} ({int(conf.iloc[0])} pedido(s)).")
        sem_nome = int((s["conferiu"] == "(sem nome)").sum())
        if sem_nome:
            r.destaques.append(f"{sem_nome} pedido(s) liberado(s) sem o nome de quem conferiu.")
        a_def = int((s["transporte"] == "A DEFINIR").sum())
        if a_def:
            r.destaques.append(f"{a_def} pedido(s) com transporte \"A DEFINIR\".")
    if not e.empty and int(e["nao_entregue"].sum()):
        r.destaques.append(f"{int(e['nao_entregue'].sum())} NF(s) não entregue(s) nos romaneios do período.")
    # 26/11 (usuário, item 3): dados dos romaneios na análise (quem mais saiu, veículo mais usado...)
    if not e.empty:
        roms_t = e.drop_duplicates("romaneio")
        t_rom = roms_t.groupby("transportadora").size().sort_values(ascending=False)
        r.destaques.append(f"{len(roms_t)} romaneio(s) no período; mais romaneios: {t_rom.index[0]} "
                           f"({int(t_rom.iloc[0])}).")
    if not nc.empty:
        roms_nc = nc.drop_duplicates("romaneio")
        for campo, rotulo in (("motorista", "Motorista com mais saídas"), ("veiculo", "Veículo mais usado")):
            cont = roms_nc[campo].dropna().value_counts()
            if not cont.empty:
                nfs_k = nc[nc[campo] == cont.index[0]]["nf"].nunique()
                r.destaques.append(f"{rotulo}: {cont.index[0]} ({int(cont.iloc[0])} saída(s), {nfs_k} entrega(s)).")

    fmt_sep = {"Pedidos": "int", "Volumes": "int", "Separação (mediana, min)": "num",
               "Liberação até a NF (mediana, h)": "num"}
    if not s.empty:
        por_dia = _por(s, "dia", "Dia").sort_values("Dia").reset_index(drop=True)
        fat_dia = s.dropna(subset=["nf"]).groupby("dia").size()
        por_dia["Já faturados"] = por_dia["Dia"].map(lambda d: int(fat_dia.get(date.fromisoformat(d), 0)))
        por_dia["Dia"] = pd.to_datetime(por_dia["Dia"])
        r.tabelas.append(rel.Tabela("Por dia", por_dia, {**fmt_sep, "Dia": "data", "Já faturados": "int"},
                                    grafico=("coluna", "Dia", "Pedidos"), pdf_linhas=None))
        r.tabelas.append(rel.Tabela("Por conferente", _por(s, "conferiu", "Conferiu"), fmt_sep,
                                    grafico=("barra", "Conferiu", "Pedidos")))
        r.tabelas.append(rel.Tabela("Por transporte", _por(s, "transporte", "Transporte"), fmt_sep, pdf_linhas=None))

    if not e.empty:
        rom = e.groupby("transportadora").agg(Romaneios=("romaneio", "nunique"), NFs=("nf", "nunique"),
                                              Volumes=("volumes", "sum"),
                                              **{"Não entregues": ("nao_entregue", "sum")}).reset_index()
        rom = rom.rename(columns={"transportadora": "Transportadora"}).sort_values("NFs", ascending=False)
        r.tabelas.append(rel.Tabela("Romaneios por transportadora", rom.reset_index(drop=True),
                                    {"Romaneios": "int", "NFs": "int", "Volumes": "int", "Não entregues": "int"},
                                    grafico=("barra", "Transportadora", "NFs")))
        # saídas por dia (dia da saída registrada; sem saída = dia do romaneio)
        dias_s = pd.to_datetime(e["saiu_em"].fillna(e["dia"]), errors="coerce", format="ISO8601").dt.normalize()
        sd = e.assign(_dia=dias_s, _nc=(e["transportadora"] == avisos_frete.NOSSO_CARRO))
        sd = sd.groupby("_dia").agg(Romaneios=("romaneio", "nunique"), NFs=("nf", "nunique"),
                                    Volumes=("volumes", "sum"),
                                    **{"NFs do nosso carro": ("_nc", "sum")}).reset_index()
        sd = sd.rename(columns={"_dia": "Dia"}).sort_values("Dia").reset_index(drop=True)
        r.tabelas.append(rel.Tabela("Saídas por dia", sd, {"Dia": "data", "Romaneios": "int", "NFs": "int",
                                                           "Volumes": "int", "NFs do nosso carro": "int"},
                                    grafico=("coluna", "Dia", "NFs"), pdf_linhas=None))
    if not nc.empty:
        for chave, nome, rot in (("motorista", "Nosso carro por motorista", "Motorista"),
                                 ("veiculo", "Nosso carro por veículo", "Veículo")):
            base = nc.assign(**{chave: nc[chave].fillna("(não informado)")})
            linhas = []
            for k, g in base.groupby(chave):
                roms = g.drop_duplicates("romaneio")
                hs = [h for h in (_horas(a, b) for a, b in zip(roms["saiu_em"], roms["retornou_em"])) if h is not None]
                linhas.append({rot: k, "Romaneios": g["romaneio"].nunique(), "Entregas (NFs)": g["nf"].nunique(),
                               "Volumes": int(pd.to_numeric(g["volumes"], errors="coerce").fillna(0).sum()),
                               "Não entregues": int(g["nao_entregue"].sum()),
                               "Tempo médio na rua (h)": round(sum(hs) / len(hs), 1) if hs else None})
            df = pd.DataFrame(linhas).sort_values("Entregas (NFs)", ascending=False).reset_index(drop=True)
            r.tabelas.append(rel.Tabela(nome, df, {"Romaneios": "int", "Entregas (NFs)": "int", "Volumes": "int",
                                                   "Não entregues": "int", "Tempo médio na rua (h)": "num"},
                                        grafico=("barra", rot, "Entregas (NFs)")))
        can = nc[~nc["nao_entregue"]]["canhoto"].value_counts()
        r.tabelas.append(rel.Tabela("Canhotos do nosso carro", pd.DataFrame(
            {"Situação": can.index, "NFs": can.values}), {"NFs": "int"}, pdf_linhas=None, pdf_grafico=False))

    if fretes_prep is not None:
        f, _ = rel.filtrar_fretes(fretes_prep, inicio, fim)
        if not f.empty:
            g = f.groupby("TRANSPORTADORA").agg(NFs=("_nf", "nunique"), Volumes=("_vol", "sum"),
                                                 Frete=("_valor", "sum")).reset_index()
            g["Frete por NF"] = (g["Frete"] / g["NFs"]).round(2)
            g["Frete por volume"] = (g["Frete"] / g["Volumes"].where(g["Volumes"] > 0)).round(2)
            g = g.rename(columns={"TRANSPORTADORA": "Transportadora"}).sort_values("Frete", ascending=False)
            r.tabelas.append(rel.Tabela("Fretes por transportadora", g.reset_index(drop=True),
                                        {"NFs": "int", "Volumes": "int", "Frete": "moeda", "Frete por NF": "moeda",
                                         "Frete por volume": "moeda"}, grafico=("barra", "Transportadora", "Frete")))

    # pedidos sem NF há DIAS_ALERTA dias úteis ou mais (situação de agora, não do período)
    parados = sep.parados(q_agora, sep.DIAS_ALERTA)
    if not parados.empty:
        r.tabelas.append(rel.Tabela("Pedidos parados", parados[["pedido", "situacao", "dias_uteis"]].rename(
            columns={"pedido": "Pedido", "situacao": "Situação", "dias_uteis": "Dias úteis sem NF"}),
            {"Dias úteis sem NF": "int"}, pdf_linhas=None))

    if not s.empty:
        det = s[["pedido", "cliente", "conferiu", "transporte", "caixas", "volumes", "inicio", "fim", "entregue",
                 "minutos_separacao", "nf", "horas_ate_nf", "situacao", "por"]].rename(columns={
                     "pedido": "Pedido", "cliente": "Cliente", "conferiu": "Conferiu", "transporte": "Transporte",
                     "caixas": "Caixas", "volumes": "Volumes", "inicio": "Início", "fim": "Término",
                     "entregue": "Liberado em", "minutos_separacao": "Separação (min)", "nf": "NF",
                     "horas_ate_nf": "Liberação até a NF (h)", "situacao": "Situação", "por": "Lançado por"})
        r.tabelas.append(rel.Tabela("Pedidos", det.sort_values("Liberado em").reset_index(drop=True),
                                    {"Início": "datahora", "Término": "datahora", "Liberado em": "datahora",
                                     "Separação (min)": "num", "Liberação até a NF (h)": "num", "Volumes": "int"},
                                    detalhe=True))
    if not e.empty:
        ent = e.rename(columns={"romaneio": "Romaneio", "dia": "Dia", "transportadora": "Transportadora",
                                "motorista": "Motorista", "veiculo": "Veículo", "nf": "NF", "volumes": "Volumes",
                                "saiu_em": "Saída", "retornou_em": "Retorno", "nao_entregue": "Não entregue",
                                "canhoto": "Canhoto"})
        ent["Não entregue"] = ent["Não entregue"].map({True: "sim", False: ""})
        r.tabelas.append(rel.Tabela("Entregas", ent, {"Volumes": "int"}, detalhe=True))
    r.analises = analise_relatorio.logistica(r, s, e)     # 26/11 (item 8)
    return r
