"""Curva ABC (10/12, pedido do usuário: "nos produtos foi solicitado a curva ABC; coloque na página e nos relatórios,
em clientes e vendedores também").

O que é: ordena os itens (produtos, clientes, vendedores...) do maior para o menor valor e soma o % de cada um.
- A = os primeiros, até chegar a 80% do valor (poucos itens que fazem quase tudo);
- B = os seguintes, até 95%;
- C = o resto (muitos itens que somam só 5%).
O item que "atravessa" o limite fica na classe de cima (o 1º item é sempre A, mesmo que sozinho passe de 80%).
Valor zero ou negativo (devolução, desconto) fica em C. Os limites 80/95 são os da literatura (Pareto); a página deixa
trocar.

Usado pela página Produtos, página Vendas (clientes), página Vendedores, Fitora (lojas) e pelos relatórios.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LIMITE_A = 80.0
LIMITE_B = 95.0
CLASSES = ("A", "B", "C")


def classificar(df, valor="valor", limite_a=LIMITE_A, limite_b=LIMITE_B):
    """Cópia de `df` ordenada do maior para o menor `valor`, com `pct_abc` (% do total), `pct_acum` (% acumulado) e
    `classe` (A/B/C)."""
    if df is None or df.empty:
        out = (df if df is not None else pd.DataFrame()).copy()
        for c in ("pct_abc", "pct_acum", "classe"):
            out[c] = pd.Series(dtype=object if c == "classe" else float)
        return out
    d = df.sort_values(valor, ascending=False, kind="mergesort").reset_index(drop=True).copy()
    positivo = pd.to_numeric(d[valor], errors="coerce").fillna(0).clip(lower=0)
    total = float(positivo.sum())
    pct = positivo / total * 100 if total > 0 else positivo * 0.0
    acum = pct.cumsum()
    antes = acum - pct
    classe = np.where(antes < limite_a, "A", np.where(antes < limite_b, "B", "C"))
    classe = np.where(positivo > 0, classe, "C")
    d["pct_abc"] = pct.values
    d["pct_acum"] = acum.values
    d["classe"] = classe
    return d


def resumo(d, valor="valor"):
    """Uma linha por classe (sempre A, B e C): itens, % dos itens, valor, % do valor. `d` = saída de classificar."""
    linhas = []
    n_total = len(d)
    v_total = float(pd.to_numeric(d[valor], errors="coerce").fillna(0).clip(lower=0).sum()) if n_total else 0.0
    for c in CLASSES:
        parte = d[d["classe"] == c] if n_total else d
        v = float(pd.to_numeric(parte[valor], errors="coerce").fillna(0).clip(lower=0).sum()) if len(parte) else 0.0
        linhas.append({"classe": c, "itens": len(parte),
                       "pct_itens": len(parte) / n_total * 100 if n_total else 0.0,
                       "valor": v, "pct_valor": v / v_total * 100 if v_total else 0.0})
    return pd.DataFrame(linhas)


def _p(v):
    return f"{v:.1f}".replace(".", ",")


def frase(res, plural):
    """'A: 25 produtos (12,0% dos produtos) fazem 80,1% do valor; ...'"""
    partes = []
    for r in res.itertuples():
        partes.append(f"{r.classe}: {r.itens} {plural} ({_p(r.pct_itens)}% dos {plural}) = {_p(r.pct_valor)}% do valor")
    return "; ".join(partes) + "."


def destaque(res, plural):
    """Frase curta para os relatórios: 'Curva ABC dos clientes: 18 clientes (12,0%) fazem 80,3% do faturamento.'"""
    a = res[res["classe"] == "A"].iloc[0]
    return (f"Curva ABC dos {plural}: {int(a['itens'])} {plural} ({_p(a['pct_itens'])}% do total) fazem "
            f"{_p(a['pct_valor'])}% do valor (classe A); a classe C tem {int(res.iloc[2]['itens'])} {plural} com "
            f"{_p(res.iloc[2]['pct_valor'])}% do valor.")


def tabela_relatorio(res, plural, rotulo_valor="Faturamento"):
    """Resumo por classe com os nomes de coluna dos relatórios (Excel/PDF)."""
    return pd.DataFrame({
        "Classe": res["classe"],
        plural.capitalize(): res["itens"].astype(int),
        f"% dos {plural}": res["pct_itens"],
        rotulo_valor: res["valor"],
        "% do valor": res["pct_valor"],
    })


def formato_relatorio(plural, rotulo_valor="Faturamento"):
    return {plural.capitalize(): "int", f"% dos {plural}": "pct", rotulo_valor: "moeda", "% do valor": "pct"}


# ---------------------------------------------------------------- tela (Streamlit)
CORES = {"A": "#168FA0", "B": "#8E919B", "C": "#4a4d55"}


def mostrar(d, nome, valor, plural, chave, colunas=None, column_config=None, limites=True):
    """Bloco da curva ABC numa página: limites (opcional), 3 cartões, gráfico de Pareto e a lista com a classe.
    `d` = tabela com uma linha por item (sem classificar); `nome` = coluna do nome; `valor` = coluna do valor."""
    import plotly.graph_objects as go
    import streamlit as st

    from .operation_pages import dataframe_brl, moeda
    from .ui import aplicar_tema, metric_card

    if d is None or d.empty:
        st.info(f"Sem {plural} com valor no período.")
        return None
    lim_a, lim_b = LIMITE_A, LIMITE_B
    if limites:
        with st.popover("⚙️ Limites das classes"):
            lim_a = st.number_input("A até (% acumulado)", 50.0, 95.0, LIMITE_A, 5.0, key=f"{chave}_lim_a")
            lim_b = st.number_input("B até (% acumulado)", lim_a, 99.0, max(LIMITE_B, lim_a), 1.0, key=f"{chave}_lim_b")
            st.caption("Padrão 80% e 95% (regra de Pareto). C é o resto.")
    c = classificar(d, valor, lim_a, lim_b)
    res = resumo(c, valor)
    k = st.columns(3)
    textos = {"A": f"até {lim_a:.0f}% do valor", "B": f"de {lim_a:.0f}% a {lim_b:.0f}%", "C": "o resto"}
    for i, r in enumerate(res.itertuples()):
        with k[i]:
            metric_card(f"classe {r.classe}: {r.itens} {plural}",
                        f"{_p(r.pct_valor)}% do valor",
                        f"{_p(r.pct_itens)}% dos {plural} · {moeda(r.valor)} · {textos[r.classe]}")
    top = c.head(60)
    fig = go.Figure()
    fig.add_bar(x=top[nome].astype(str), y=top[valor], marker_color=[CORES[x] for x in top["classe"]], name="Valor",
                hovertemplate="%{x}<br>R$ %{y:,.2f}<extra></extra>")
    fig.add_scatter(x=top[nome].astype(str), y=top["pct_acum"], yaxis="y2", mode="lines", name="% acumulado",
                    line=dict(color="#F4F7FA", width=2), hovertemplate="%{y:.1f}% acumulado<extra></extra>")
    aplicar_tema(fig, height=380)
    fig.update_layout(yaxis2=dict(overlaying="y", side="right", range=[0, 101], ticksuffix="%", showgrid=False),
                      showlegend=False, margin=dict(l=10, r=40, t=30, b=10),
                      title=f"Pareto: os {len(top)} maiores {plural}" if len(c) > len(top) else "Pareto")
    fig.update_xaxes(showticklabels=False)
    fig.update_layout(yaxis=dict(tickprefix="R$ ", separatethousands=True),     # só o eixo da esquerda
                      yaxis2=dict(tickprefix="", ticksuffix="%"))
    st.plotly_chart(fig, width="stretch")
    st.caption(frase(res, plural) + " Barras: vermelho = A, cinza = B, escuro = C; a linha é o % acumulado.")
    filtro = st.segmented_control("Mostrar", ["Todas", "A", "B", "C"], default="Todas", key=f"{chave}_classe")
    lista = c if filtro in (None, "Todas") else c[c["classe"] == filtro]
    cols = ["classe", nome, valor, "pct_abc", "pct_acum"] + [x for x in (colunas or []) if x not in (nome, valor)]
    cfg = {"classe": st.column_config.TextColumn("Classe", width="small"),
           valor: st.column_config.NumberColumn("Valor", format="R$ %.2f"),
           "pct_abc": st.column_config.NumberColumn("% do total", format="%.2f%%"),
           "pct_acum": st.column_config.NumberColumn("% acumulado", format="%.1f%%")}
    cfg.update(column_config or {})
    dataframe_brl(lista[cols], hide_index=True, width="stretch", height=420, column_config=cfg)
    return c
