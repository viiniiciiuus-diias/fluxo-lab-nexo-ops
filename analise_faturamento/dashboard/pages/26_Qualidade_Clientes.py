"""Qualidade de clientes, 1ª versão (15/12, usuário: "Sim, começar"; plano https://claude.ai/artifact/HFkqJhGqTJvFFdhCDUG7ja).

Só LÊ a foto do dia (data/qualidade_clientes.db) e o modelo validado (data/qualidade_modelo.json): abrir a página não
treina nada. A recomendação é uma sugestão explicada: nada aqui bloqueia cliente nem muda a liberação de pedidos.
Cálculo em utils/qualidade_clientes.py; leitura das fontes em utils/qualidade_fontes.py; fotos em utils/qualidade_db.py.
"""
from contextlib import closing

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui
st.set_page_config(page_title="Qualidade de clientes", page_icon="🧭", layout="wide")

from utils import qualidade_clientes as Q, qualidade_db as QD, qualidade_fontes as QF  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.operation_pages import dataframe_brl, moeda  # noqa: E402
from utils.portal import abas_da_pagina, pode  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

inject_card_css()
page_header("Qualidade de clientes", "Nota de 0 a 100 por cliente (financeiro, risco, comercial) e uma recomendação "
            "explicada para liberar pedidos. É só sugestão: nada é bloqueado.", "Financeiro")

ICONE = {Q.RECOMENDADA: "🟢", Q.ATENCAO: "🟡", Q.CONDICIONADA: "🟠", Q.MANUAL: "🔵", Q.NAO: "🔴"}
PODE_RECALCULAR = esta_maquina() or pode("conferir_pagamentos")


@st.cache_data(show_spinner=False, ttl=300)
def ler_foto(_chave):
    with closing(QD.conectar(somente_leitura=True)) as conn:
        ex = QD.ultima_execucao(conn)
        if not ex:
            return None, pd.DataFrame()
        return ex, QD.fotos(conn, ex["id"])


def chave_foto():
    c = QD.caminho()
    return c.stat().st_mtime if c.exists() else 0


def recalcular():
    if not QD.pegar_trava():      # 16/12: um cálculo por vez (a foto automática pode estar rodando em segundo plano)
        st.info("A foto do dia está sendo calculada agora em segundo plano. Recarregue a página em 1 ou 2 minutos.")
        return
    try:
        with st.spinner("Lendo as planilhas do financeiro e calculando (cerca de 1 min)..."):
            df, info = QF.calcular_hoje()
            with closing(QD.conectar()) as conn:
                QD.gravar(conn, info["calculado_em"][:10], df, info["versao"], "pagina", info["modelo_em_uso"],
                          info["fontes"])
    finally:
        QD.soltar_trava()
    st.cache_data.clear()
    st.toast(f"Recalculado: {len(df)} clientes.")


topo = st.columns([4, 1])
if PODE_RECALCULAR and topo[1].button("🔄 Recalcular agora", width="stretch",
                                      help="Lê de novo as planilhas e o banco e grava uma foto nova (não apaga as anteriores)."):
    try:
        recalcular()
    except Exception as exc:  # noqa: BLE001
        st.error(f"Não foi possível recalcular: {type(exc).__name__}: {exc}")

ex, df = ler_foto(chave_foto()) if QD.caminho().exists() else (None, pd.DataFrame())
modelo = QF.ler_modelo()
if ex is None or df.empty:
    st.info("Ainda não há cálculo. A foto é gravada sozinha uma vez por dia útil (a partir das 10h, pela importação "
            "automática)" + (" ou pelo botão Recalcular agora." if PODE_RECALCULAR else "."))
    st.stop()
topo[0].caption(f"Foto de {pd.Timestamp(ex['feita_em']):%d/%m/%Y %H:%M} · {ex['clientes']} clientes ativos · versão "
                f"{ex['versao']} · modelo em uso: {', '.join(ex['modelo_em_uso']) or 'nenhum (sem validação)'}")

df["Classe"] = [f"{ICONE.get(c, '')} {c}" for c in df["classe"]]
df["ordem_classe"] = df["classe"].map({c: i for i, c in enumerate(Q.CLASSES)})
abas = abas_da_pagina("Qualidade_Clientes", [("geral", "Visão geral"), ("ranking", "Ranking"),
                                               ("ficha", "Ficha do cliente"), ("validacao", "Validação do modelo")])
COLS_REAIS = ["vencido", "juridico", "a_vencer", "pedidos", "exposicao", "faturamento_12m"]
REAIS = {"Valor", "Vencido", "Jurídico", "A vencer", "Pedidos sem NF", "Exposição", "Faturamento 12m"}


def tabela(dados, column_config=None, **kw):
    """st.dataframe com as colunas de dinheiro em R$ 1.234,56 (dataframe_brl) e o resto como veio."""
    cfg = dict(column_config or {})
    for c in dados.columns:
        if c in REAIS:
            cfg[c] = st.column_config.NumberColumn(format="R$ %.2f")
    kw.setdefault("hide_index", True)
    kw.setdefault("width", "stretch")
    return dataframe_brl(dados, column_config=cfg, **kw)


def aba_geral():
    r = Q.resumo(df)
    c = st.columns(5)
    for i, cl in enumerate(Q.CLASSES):
        with c[i]:
            metric_card(f"{ICONE[cl]} {cl}", f"{r['por_classe'][cl]}", f"exposição {moeda(r['exposicao'][cl])}",
                        ajuda="Clientes nesta recomendação e o total em aberto deles (vencido + jurídico + a vencer + "
                              "pedidos liberados sem NF).")
    st.caption(f"{r['sem_historico']} cliente(s) sem nenhum boleto pago na planilha · {r['piora']} com piora recente · "
               f"{r['nomes_sem_cnpj']} reconhecido(s) só pelo nome (sem NF desde fev/26).")
    st.markdown("##### O que pede ação")
    acao = df[df["classe"].isin([Q.NAO, Q.MANUAL, Q.CONDICIONADA]) & (df["pedidos"] > 0)].sort_values("pedidos", ascending=False)
    if acao.empty:
        st.success("Nenhum pedido liberado sem NF de cliente condicionado, em análise manual ou não recomendado.")
    else:
        st.warning(f"{len(acao)} cliente(s) com pedido em aberto e recomendação de cuidado:")
        mostrar = acao[["Classe", "nome", "pedidos", "vencido", "juridico", "a_vencer"]].rename(columns={
            "nome": "Cliente", "pedidos": "Pedidos sem NF", "vencido": "Vencido", "juridico": "Jurídico", "a_vencer": "A vencer"})
        tabela(mostrar)
    g1, g2 = st.columns(2)
    with g1:
        cont = df["classe"].value_counts().reindex(Q.CLASSES).fillna(0).reset_index()
        cont.columns = ["Classe", "Clientes"]
        st.plotly_chart(px.bar(cont, x="Classe", y="Clientes", title="Clientes por recomendação"), width="stretch")
    with g2:
        st.plotly_chart(px.histogram(df.dropna(subset=["nota"]), x="nota", nbins=20, title="Distribuição da nota geral"),
                        width="stretch")
    with st.expander("Como a nota e a recomendação são calculadas"):
        st.markdown(f"""
- **Nota geral** = média ponderada dos eixos que existem: financeiro {Q.PESOS['financeiro']}%, risco {Q.PESOS['risco']}%,
  comercial {Q.PESOS['comercial']}%. O operacional ({Q.PESOS['operacional']}%) é **só informativo** nesta versão: o sistema
  não registra se uma recusa ou troca foi culpa do cliente, da transportadora ou nossa, e a regra é não penalizar o cliente
  por erro interno.
- **Financeiro**: pontualidade dos boletos pagos nos últimos {Q.MESES_PONTUALIDADE} meses (em dia 100, 1-7 dias 85, 8-15 55,
  16-30 25, mais de 30 0; pesado pelo valor), 30% para os 3 últimos, menos 10 por título pago em cartório.
- **Risco**: começa em 100; perde pelo vencido em aberto (mais de 0/7/15/30 dias: 10/25/45/70), jurídico em andamento (no
  máximo 10), acordo (no máximo 40) e exposição acima de {Q.EXPOSICAO_ATENCAO:.0f}x o maior mês que o cliente já pagou em dia.
- **Comercial**: faturamento dos últimos 12 meses (posição entre os clientes, 50%), meses com compra (30%), tempo de casa (20%).
  **Volume sozinho não define a classe**: a recomendação vem das regras abaixo.
- **Recomendação** (nesta ordem): não recomendada = jurídico em andamento ou vencido há mais de 30 dias · análise manual = acordo,
  ou sem histórico com pedido/boleto em aberto · condicionada = vencido de 8 a 30 dias ou chance de atrasar mais de 15 dias
  ≥ {Q.LIMITE_PROB15:.0%} · com atenção = vencido até 7 dias, piora, exposição alta, pouco histórico, cartório ou chance de
  atrasar mais de 7 dias ≥ {Q.LIMITE_PROB7:.0%} · recomendada = o resto.
- **Atraso não é inadimplência**: título pago com atraso entra na pontualidade; vencido em aberto entra no risco; a vencer
  nunca é atraso.""")


def aba_ranking():
    f = st.columns([2, 2, 1, 2])
    classes = f[0].multiselect("Recomendação", Q.CLASSES, key="qc_classes")
    conf = f[1].multiselect("Confiança", [Q.CONF_ALTA, Q.CONF_BAIXA, Q.CONF_SEM], key="qc_conf")
    so_ped = f[2].toggle("Só com pedido", key="qc_ped")
    busca = f[3].text_input("Cliente (nome ou CNPJ)", key="qc_busca")
    v = df
    if classes:
        v = v[v["classe"].isin(classes)]
    if conf:
        v = v[v["confianca"].isin(conf)]
    if so_ped:
        v = v[v["pedidos"] > 0]
    if busca.strip():
        b = busca.strip().upper()
        v = v[v["nome"].fillna("").str.upper().str.contains(b, regex=False) |
              v["raiz"].fillna("").str.contains("".join(ch for ch in b if ch.isdigit()) or "§", regex=False)]
    v = v.sort_values(["ordem_classe", "exposicao"], ascending=[False, False])     # mais grave e maior exposição primeiro
    t = v[["Classe", "nome", "nota", "financeiro", "risco", "comercial", "confianca", "n_pagos", "pct_ate7", "prob15",
           "vencido", "juridico", "a_vencer", "pedidos", "exposicao", "faturamento_12m"]].rename(columns={
        "nome": "Cliente", "nota": "Nota", "financeiro": "Financeiro", "risco": "Risco", "comercial": "Comercial",
        "confianca": "Confiança", "n_pagos": "Boletos pagos", "pct_ate7": "Pagos até 7 dias", "prob15": "Chance de >15 dias",
        "vencido": "Vencido", "juridico": "Jurídico", "a_vencer": "A vencer", "pedidos": "Pedidos sem NF",
        "exposicao": "Exposição", "faturamento_12m": "Faturamento 12m"})
    st.caption(f"{len(t)} cliente(s). Escolha um na aba Ficha do cliente para ver os motivos.")
    tabela(t, height=560, column_config={
        "Nota": st.column_config.ProgressColumn(min_value=0, max_value=100, format="%.0f"),
        "Pagos até 7 dias": st.column_config.NumberColumn(format="percent"),
        "Chance de >15 dias": st.column_config.NumberColumn(format="percent")})


def sem_formula(txt):
    """O markdown do Streamlit lê o trecho entre dois "$" como fórmula: "R$ 1 ... R$ 2" virava LaTeX."""
    return str(txt).replace("$", "\\$")


def _lista(titulo, linhas, colunas):
    if linhas:
        st.markdown(f"**{titulo}**")
        tabela(pd.DataFrame(linhas, columns=colunas))


def aba_ficha():
    opcoes = df.sort_values("exposicao", ascending=False)
    rot = {c: f"{ICONE.get(cl, '')} {n}" + (f" · {r[:2]}.{r[2:5]}.{r[5:8]}" if r else "")
           for c, cl, n, r in zip(opcoes["cli"], opcoes["classe"], opcoes["nome"], opcoes["raiz"].fillna(""))}
    cli = st.selectbox("Cliente", list(rot), format_func=rot.get, key="qc_cli", index=None,
                       placeholder="Digite o nome ou escolha (ordem: maior exposição)")
    if not cli:
        return
    r = df[df["cli"] == cli].iloc[0]
    d = r["detalhes"]
    # 1-2. identificação e recomendação
    st.markdown(f"### {ICONE.get(r['classe'], '')} {r['classe']}  ·  {r['nome']}")
    st.caption(f"{Q.ROTULOS['recomendacao']} · confiança {r['confianca']} ({r['n_pagos']} boleto(s) pago(s)) · "
               + (f"raiz do CNPJ {r['raiz']}" if r["raiz"] else "reconhecido só pelo nome da planilha"))
    st.markdown("**Por quê:** " + sem_formula("; ".join(d.get("motivos", []))))
    if d.get("condicoes"):
        st.markdown("**Para liberar:** " + sem_formula("; ".join(d["condicoes"])))
    # 3. fatores
    f1, f2 = st.columns(2)
    with f1:
        st.markdown("**➕ O que ajuda**")
        for txt, rotulo in d.get("mais", []) or [("nada a destacar", "indicador")]:
            st.markdown(f"- {sem_formula(txt)}  \n  <small>{Q.ROTULOS.get(rotulo, rotulo)}</small>", unsafe_allow_html=True)
    with f2:
        st.markdown("**➖ O que pesa contra**")
        for txt, rotulo in d.get("menos", []) or [("nada a destacar", "indicador")]:
            st.markdown(f"- {sem_formula(txt)}  \n  <small>{Q.ROTULOS.get(rotulo, rotulo)}</small>", unsafe_allow_html=True)
    # 4. notas
    c = st.columns(5)
    for i, (rotulo, col) in enumerate([("Nota geral", "nota"), ("Financeiro", "financeiro"), ("Risco", "risco"),
                                        ("Comercial", "comercial"), ("Operacional", "operacional")]):
        with c[i]:
            val = r[col]
            metric_card(rotulo, "—" if pd.isna(val) else f"{val:.0f}",
                        "só informativo (v1)" if col == "operacional" else Q.ROTULOS["indicador"])
    # 5. comportamento de pagamento
    st.markdown("##### Comportamento de pagamento")
    dist = d.get("distribuicao", {})
    cont = d.get("faixas_contagem", {})
    tab = pd.DataFrame({"Faixa de atraso": Q.FAIXAS, "Boletos pagos (observado)": [cont.get(f, 0) for f in Q.FAIXAS],
                        "Distribuição estimada": [dist.get(f, 0.0) for f in Q.FAIXAS]})
    st.dataframe(tab, hide_index=True, width="stretch", column_config={
        "Distribuição estimada": st.column_config.ProgressColumn(min_value=0, max_value=1, format="percent")})
    st.caption("Distribuição estimada = o histórico do cliente misturado com a média da empresa (peso de "
               f"{Q.SUAVIZACAO} títulos): com pouco histórico, fica perto da média. {Q.ROTULOS['estimativa']}.")
    # 6. últimos pagos
    _lista("Últimos boletos pagos (dado observado)", d.get("ultimos_pagos", [])[::-1],
           ["Vencimento", "Baixa", "Dias de atraso", "Valor", "NF", "Em cartório"])
    # 7-8. em aberto e exposição
    st.markdown("##### Em aberto e exposição")
    c = st.columns(5)
    for i, (rotulo, col) in enumerate([("Vencido", "vencido"), ("Jurídico", "juridico"), ("A vencer", "a_vencer"),
                                        ("Pedidos sem NF", "pedidos"), ("Exposição total", "exposicao")]):
        with c[i]:
            metric_card(rotulo, moeda(r[col]), Q.ROTULOS["observado"])
    _lista("Vencidos em aberto", d.get("vencidos", []), ["NF", "Vencimento", "Valor", "Dias"])
    _lista("Protesto e jurídico", d.get("juridico", []), ["NF", "Vencimento", "Valor", "Etapa"])
    _lista("Boletos a vencer (até 30)", d.get("a_vencer", []), ["NF", "Vencimento", "Valor"])
    _lista("Pedidos liberados sem NF", d.get("pedidos", []), ["Pedido", "Situação", "Valor"])
    # 9. previsões
    st.markdown("##### Previsão do modelo")
    if r["prob7"] is None or pd.isna(r["prob7"]):
        st.info("Sem previsão: o cliente não tem boleto pago (no teste, o modelo não acerta nada sem histórico) ou o "
                "modelo não passou na validação.")
    else:
        p = st.columns(3)
        with p[0]:
            metric_card("Chance de atrasar mais de 7 dias", f"{r['prob7']:.0%}", Q.ROTULOS["previsao"])
        with p[1]:
            metric_card("Chance de atrasar mais de 15 dias", "—" if pd.isna(r["prob15"]) else f"{r['prob15']:.0%}",
                        Q.ROTULOS["previsao"])
        with p[2]:
            v15 = d.get("valor_risco_15")
            metric_card("Valor em risco de atraso > 15 dias", "—" if v15 is None else moeda(v15),
                        "chance x (a vencer + pedidos) · " + Q.ROTULOS["estimativa"])
        st.caption("A chance vale para o PRÓXIMO boleto do cliente, com o que se sabe hoje. Atraso não é inadimplência.")
    # 10. comercial
    st.markdown("##### Comercial")
    c = st.columns(4)
    with c[0]:
        metric_card("Faturamento 12 meses", moeda(r["faturamento_12m"]), "NFs de venda (vNF) · observado")
    with c[1]:
        metric_card("Meses com compra", f"{r['meses_compra_12m']} de 12", Q.ROTULOS["indicador"])
    with c[2]:
        metric_card("Tempo de casa", "—" if pd.isna(r["tempo_casa_meses"]) else f"{r['tempo_casa_meses']:.0f} meses",
                    "desde o 1º boleto ou NF")
    with c[3]:
        metric_card("Última compra", "—" if not r["ultima_compra"] else pd.Timestamp(r["ultima_compra"]).strftime("%d/%m/%Y"),
                    Q.ROTULOS["observado"])
    # 11. operacional
    st.markdown("##### Operacional (só informativo)")
    st.caption(f"Recusas nos últimos 12 meses: {r['recusas_12m']} · trocas/devoluções: {r['trocas_12m']}. Não entram na "
               "nota: o sistema não registra a causa (cliente, transportadora ou erro nosso).")
    # 12. evolução
    st.markdown("##### Evolução")
    with closing(QD.conectar(somente_leitura=True)) as conn:
        h = QD.historico(conn, cli)
    if len(h) < 2:
        st.caption("A evolução aparece a partir da 2ª foto diária.")
    else:
        st.plotly_chart(px.line(h, x="dia", y=["nota", "financeiro", "risco", "comercial"], markers=True,
                                title="Notas por dia"), width="stretch")
    st.caption("Ainda não disponível: limite de crédito (não está no sistema), rentabilidade (sem custo e margem) e "
               "chance de deixar de comprar (fica para a próxima versão, com validação própria).")


def _tabela_metricas(alvo):
    linhas = []
    for nome, m in (("Modelo", alvo["modelo"]), ("Regra simples (% de atraso do cliente)", alvo["regra"]),
                    ("Média da empresa", alvo["geral"])):
        linhas.append({"Quem prevê": nome, "AUC": m["auc"], "PR-AUC": m["pr_auc"], "Brier": m["brier"],
                       "Precisão": m["precisao"], "Recall": m["recall"], "F1": m["f1"]})
    return pd.DataFrame(linhas)


def aba_validacao():
    if not modelo or not modelo.get("alvos"):
        st.info("Modelo ainda não treinado/validado. " + (modelo or {}).get("erro", ""))
        return
    tr, te = modelo["treino"], modelo["teste"]
    st.markdown(f"Treinado em {pd.Timestamp(modelo['treinado_em']):%d/%m/%Y}. **Validação no tempo**: treino com "
                f"vencimentos de {pd.Timestamp(tr[0]):%d/%m/%Y} a {pd.Timestamp(tr[1]):%d/%m/%Y} ({tr[2]} boletos), "
                f"teste com {pd.Timestamp(te[0]):%d/%m/%Y} a {pd.Timestamp(te[1]):%d/%m/%Y} ({te[2]} boletos). Cada "
                f"boleto só \"vê\" os pagamentos de {Q.DIAS_ANTES_DECISAO} dias antes do vencimento: nenhuma "
                "informação do futuro entra.")
    for chave, titulo in (("atraso_7", "Atraso de mais de 7 dias"), ("atraso_15", "Atraso de mais de 15 dias")):
        a = modelo["alvos"].get(chave)
        if not a:
            continue
        st.markdown(f"##### {titulo} · {'✅ em uso' if a['usar'] else '❌ não usado (não ganhou da regra simples)'}")
        st.caption(f"{a['modelo']['positivos']} de {a['modelo']['n']} boletos do teste atrasaram. Precisão/recall/F1 no "
                   f"limite {a['modelo']['limite']:.0%} (2x a taxa do treino). AUC: 0,5 = sorteio, 1 = perfeito.")
        st.dataframe(_tabela_metricas(a), hide_index=True, width="stretch", column_config={
            c: st.column_config.NumberColumn(format="%.3f") for c in ("AUC", "PR-AUC", "Brier", "Precisão", "Recall", "F1")})
        c1, c2, c3 = st.columns(3)
        with c1:
            cal = pd.DataFrame(a["calibracao"])
            st.markdown("**Calibração** (previsto x real, 5 grupos)")
            st.dataframe(cal.rename(columns={"previsto": "Previsto", "real": "Real", "n": "Boletos"}), hide_index=True,
                         width="stretch", column_config={"Previsto": st.column_config.NumberColumn(format="percent"),
                                                         "Real": st.column_config.NumberColumn(format="percent")})
        with c2:
            st.markdown("**Por histórico do cliente**")
            st.dataframe(pd.DataFrame(a["por_historico"]).rename(columns={
                "grupo": "Boletos pagos antes", "n": "Boletos", "auc_modelo": "AUC modelo", "auc_regra": "AUC regra"}),
                hide_index=True, width="stretch", column_config={
                    "AUC modelo": st.column_config.NumberColumn(format="%.2f"),
                    "AUC regra": st.column_config.NumberColumn(format="%.2f")})
        with c3:
            st.markdown("**Estabilidade (AUC por trimestre)**")
            st.dataframe(pd.DataFrame(list(a["por_trimestre"].items()), columns=["Trimestre", "AUC"]), hide_index=True,
                         width="stretch", column_config={"AUC": st.column_config.NumberColumn(format="%.2f")})
    e = modelo.get("erro_dias", {})
    if e:
        st.caption(f"Erro médio em dias (informativo): {e['mediana_geral']:.1f} dias usando a mediana da empresa x "
                   f"{e['media_do_cliente']:.1f} usando a média do cliente. Por isso a página mostra faixas e chances, "
                   "não um número exato de dias.")
    st.caption("Limites conhecidos: só boletos PAGOS entram no treino (o que nunca foi pago não aparece na planilha de "
               "liquidados); antes de 2026 o cliente é ligado pelo nome; \"Baixado\" (B) não é pagamento e fica fora; "
               "sem histórico de boleto o modelo não acerta (AUC perto de 0,5) e por isso não mostra chance.")


for chave, funcao in (("geral", aba_geral), ("ranking", aba_ranking), ("ficha", aba_ficha), ("validacao", aba_validacao)):
    if chave in abas:
        with abas[chave]:
            funcao()
