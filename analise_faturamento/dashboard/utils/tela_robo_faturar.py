"""Aba "Funcionário e influencer" do Faturar (10/12): Etapa 1 do robô de faturamento, fases 1a e 1b.

- 1a: lista dos pedidos de funcionário/influencer sem NF, com o que o robô preencheria (série 01, espécie CX, volume 1,
  transportadora vazia ou 000019) ou o motivo de ficar de fora.
- 1b: botão "Ensaiar no Protheus": o robô de pedidos (mesmo Chrome, mesma aba) pesquisa o pedido, confere que não tem
  NF, abre o Prep. Doc. Saída e CANCELA na 1ª tela. Se aparecer o erro da ordem de separação, guarda o print e mostra
  a legenda "Pedido N" para mandar no grupo da logística (quem manda é a pessoa).
Nenhuma nota é gerada aqui. Só este computador pede ensaios (o robô e o Chrome dele estão aqui).
"""
import sqlite3
from contextlib import closing
from pathlib import Path

import pandas as pd
import streamlit as st

from . import fila_pedidos as fila
from . import robo_faturar as rf
from .acesso import esta_maquina
from .db import get_connection
from .paths import DATA_DIR, DB_PATH

SINAL_TAREFA = DATA_DIR / "robo_tarefa.flag"


def conectar_leitura():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def mostrar(quem):
    if st.session_state.get("rf_msg"):
        st.success(st.session_state.pop("rf_msg"))
    st.caption("Etapa 1 do robô de faturamento, **fase de ensaio**: o robô só abre o Prep. Doc. Saída e cancela na "
               "1ª tela. **Nenhuma nota é gerada.** Regras: funcionário = RETIRADA, influencer = CORREIOS (000019); "
               "série 01, espécie CX, 1 volume.")
    with conectar_leitura() as conn:
        df = rf.lote(conn)
        ultimo = rf.ultimo_por_pedido(conn)
        hist = rf.historico(conn, 30)
        pend = rf.pendentes(conn)
    robo = fila.status_robo(DATA_DIR / "robo_status.json")

    aptos = df[df["apto"]]
    c = st.columns(3)
    c[0].metric("Prontos para o robô", len(aptos))
    c[1].metric("Fora das regras", int((~df["apto"]).sum()))
    c[2].metric("Na fila do robô", len(pend))
    if df.empty:
        st.info("Nenhum pedido de funcionário ou influencer sem NF na fila.")
    else:
        vis = df.assign(
            situacao_robo=df["pedido"].map(lambda p: rf.TEXTO_RESULTADO.get((ultimo.get(int(p)) or {}).get("resultado", "-"), "")),
            apto_txt=df["apto"].map({True: "✅ pronto", False: "⛔ fora"}),
            transportadora=df["transportadora"].replace("", "(vazia)").where(df["apto"], ""))
        st.dataframe(vis[["pedido", "cliente", "tipo", "envio", "volumes", "apto_txt", "motivo", "serie", "especie",
                          "volume", "transportadora", "situacao_robo"]], hide_index=True, width="stretch",
                     column_config={"pedido": st.column_config.NumberColumn("Pedido", format="%d"), "cliente": "Cliente",
                                    "tipo": "Tipo", "envio": "Transporte", "volumes": st.column_config.NumberColumn("Vol", format="%d"),
                                    "apto_txt": "Robô", "motivo": "Por que ficou de fora", "serie": "Série",
                                    "especie": "Espécie", "volume": st.column_config.NumberColumn("Volume", format="%d"),
                                    "transportadora": "Transp.", "situacao_robo": "Último ensaio"})
        st.caption("Fora das regras? Corrija o transporte ou os volumes na página Separação de pedidos (ou fature à mão).")

    if not esta_maquina():
        st.caption("Os ensaios só são pedidos no computador do faturamento (o robô e o Chrome dele estão lá).")
    elif not aptos.empty:
        if robo["estado"] in ("parado", "sem_chrome"):
            st.warning("O robô de pedidos não está rodando: ligue na aba Fila de pedidos. O pedido fica na fila até ele "
                       "ligar.")
        nomes = {int(p): (c_ if isinstance(c_, str) else "") for p, c_ in zip(aptos["pedido"], aptos["cliente"])}
        e1, e2 = st.columns([4, 1.4], vertical_alignment="bottom")
        sel = e1.multiselect("Ensaiar no Protheus (não gera nota)", list(nomes), placeholder="escolha os pedidos",
                             format_func=lambda p: f"{p} · {nomes.get(int(p), '')}", key="rf_sel")
        if e2.button("🧪 Ensaiar (sem gerar nota)", type="primary", disabled=not sel, key="rf_ensaiar"):
            with closing(get_connection()) as conn_rw:
                novos = rf.pedir(conn_rw, sel, "ensaio", quem)
            try:
                SINAL_TAREFA.touch()
            except OSError:
                pass
            st.session_state["rf_msg"] = (f"Na fila do robô: {', '.join(map(str, novos))}. Ele começa em até 1 minuto "
                                          "(com a tela do Protheus em Pedidos de Venda)." if novos
                                          else "Esses pedidos já estavam na fila do robô.")
            st.rerun()
    if pend and esta_maquina():
        nomes_p = [t["pedido"] for t in pend if not t["iniciado_em"]]
        if nomes_p:
            d1, d2 = st.columns([4, 1.4], vertical_alignment="bottom")
            tirar = d1.multiselect("Tirar da fila do robô", nomes_p, key="rf_tirar", placeholder="pedidos que ainda não rodaram")
            if d2.button("Tirar da fila", disabled=not tirar, key="rf_tirar_bt"):
                with closing(get_connection()) as conn_rw:
                    n = rf.desistir(conn_rw, tirar)
                st.session_state["rf_msg"] = f"{n} pedido(s) tirado(s) da fila do robô."
                st.rerun()

    # erro da ordem de separação: print + legenda para o grupo (a pessoa manda)
    estorno = [t for t in ultimo.values() if t["resultado"] == rf.AGUARDANDO_ESTORNO]
    if estorno:
        st.markdown(f"**⛔ {len(estorno)} pedido(s) com a ordem de separação não concluída:** mande o print com a "
                    "legenda no grupo da logística. Depois do estorno, peça o ensaio de novo.")
        for t in sorted(estorno, key=lambda x: x["pedido"]):
            with st.expander(f"Pedido {t['pedido']} · {(t['terminado_em'] or '')[:16].replace('T', ' ')}"):
                st.code(f"Pedido {t['pedido']}", language=None)
                arq = Path(t["arquivo_print"] or "")
                if arq.is_file():
                    st.image(str(arq))
                    st.download_button("Baixar o print", arq.read_bytes(), file_name=arq.name, mime="image/png",
                                       key=f"rf_print_{t['id']}")
                st.caption(t["detalhe"])

    if hist:
        with st.expander(f"Últimas tarefas do robô ({len(hist)})"):
            h = pd.DataFrame(hist)
            h["resultado"] = h["resultado"].map(lambda r: rf.TEXTO_RESULTADO.get(r, r))
            st.dataframe(h[["pedido", "tarefa", "pedido_em", "pedido_por", "terminado_em", "resultado", "detalhe", "nf"]],
                         hide_index=True, width="stretch",
                         column_config={"pedido": st.column_config.NumberColumn("Pedido", format="%d"),
                                        "nf": st.column_config.NumberColumn("NF", format="%d")})
