"""Faturar (24/11, pedido do usuário): a mesa de trabalho do faturamento, agora que os pedidos não chegam mais em papel.

1. (26/11: saiu; a logística lança direto na página Separação de pedidos) Colar a mensagem do grupo.
2. Lista por etapa: separados -> "Liberado para faturamento" -> faturados (a NF liga sozinha).
3. Ficha do pedido: dados do PDF, a própria página do pedido, cotação, separação e NF numa tela só.
4. Aba Fila de pedidos (25/11): era a página Fila de pedidos (robô, conferência dos downloads, colar, influencer).
"""

import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import consulta, separacao as sep, tela_controle as tc, tela_fila  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402
from utils.db import get_connection  # noqa: E402
from utils.mensagem_separacao import caixas_texto, ler_mensagens  # noqa: E402
from utils.operation_pages import moeda  # noqa: E402
from utils.paths import DB_PATH  # noqa: E402
from utils.pendencias import ARQUIVO_CONDICOES  # noqa: E402
from utils.saude import ler_condicoes_sem_boleto  # noqa: E402
from utils.portal import pode, usuario  # noqa: E402
from utils.ui import inject_card_css, metric_card, page_header  # noqa: E402

st.set_page_config(page_title="Faturar", page_icon="🧾", layout="wide")
inject_card_css()
page_header("Faturar", "Pedidos liberados pela logística para faturar, fila de download e o pedido inteiro "
            "(PDF, separação, cotação e NF) sem trocar de página.", "Análise Faturamento")

pode_gravar = pode("separar_pedidos") or esta_maquina()
quem = (usuario() or {}).get("login", "") or "este computador"
hoje = date.today()

for k in ("fat_msg", "fat_erro"):
    if st.session_state.get(k):
        (st.success if k == "fat_msg" else st.error)(st.session_state.pop(k))


def conectar_leitura():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


# 25/11 (usuário: "eles podem liberar e não aparecer pra mim"): as listas de pedidos se atualizam sozinhas a cada
# ATUALIZAR_S segundos (st.fragment: só esse pedaço da página roda de novo; a mensagem que está sendo colada e a
# ficha não são interrompidas) e o botão "Atualizar agora" refaz a página inteira. Leitura ~0,25 s.
ATUALIZAR_S = 30


def ler_dados():
    with conectar_leitura() as conn:
        return (sep._tem_tabela(conn, "separacao_mensagens"), sep.quadro(conn, hoje, tc.provaveis(conn, hoje)),
                sep.mensagens(conn), sep.condicoes_dos_pedidos(conn, ler_condicoes_sem_boleto(ARQUIVO_CONDICOES)),
                sep.eventos(conn))


def montar_etapas(quadro, msgs, condicoes, ev):
    """(q, separados, prontos, aguardando, faturados_hoje) com tipo, envio, caixas, condição e quem separou."""
    info = pd.DataFrame([{"pedido": p, "tipo_msg": m["tipo"], "envio": m["envio"], "caixas": m["caixas"],
                          "volumes": m["volumes"], "separador": m["separador"]} for p, m in msgs.items()],
                        columns=["pedido", "tipo_msg", "envio", "caixas", "volumes", "separador"])
    q = quadro.merge(info, on="pedido", how="left")
    q["tipo"] = q["tipo_msg"].fillna(q["tipo_envio"]).fillna("—")
    q["envio"] = q["envio"].fillna(q["tipo_envio"].where(q["tipo_envio"].isin(["NOSSO CARRO", "TRANSPORTADORA"])))
    q["data_nf"] = pd.to_datetime(q["data_nf"], errors="coerce")
    # 24/11: condição de pagamento e se gera boleto (regra da Saúde dos dados)
    q["condicao"] = q["pedido"].map(lambda p: condicoes.get(int(p), ("", None))[0] or "não lida")
    q["boleto"] = q["pedido"].map(lambda p: {True: "gera boleto", False: "sem boleto", None: "?"}[
        condicoes.get(int(p), ("", None))[1]])
    # separação anotada na página Separação de pedidos (sem mensagem colada): mostra quem anotou
    # 26/11 (usuário): coluna CNPJ (do PDF do pedido) no lugar de Tipo, formatado 00.000.000/0000-00
    q["cnpj_fmt"] = q["cnpj"].fillna("").astype(str).map(
        lambda c: f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 and c.isdigit() else c)
    q["envio"] = q["envio"].fillna("A DEFINIR")
    q["caixas"] = q["caixas"].fillna("")                                # sem caixas: vazio, não "None"
    q["volumes"] = pd.to_numeric(q["volumes"], errors="coerce").astype("Int64")
    q["separador"] = q["separador"].fillna(q["pedido"].map(
        lambda p: (ev.get(int(p), {}).get(sep.FIM) or {}).get("por") or None))
    return (q, q[q["situacao"].isin([sep.SEPARADO, sep.EM_SEPARACAO])], q[q["situacao"] == sep.NO_FATURAMENTO],
            q[q["situacao"] == sep.AGUARDANDO], q[(q["situacao"] == sep.FATURADO) & (q["data_nf"].dt.date == hoje)])


tem_tabela, quadro, msgs, condicoes, ev = ler_dados()

# 26/11 (usuário, item 6): o quadro "Colar a mensagem do grupo" saiu. A logística lança a separação direto na página
# Separação de pedidos (quem conferiu, caixas, volumes, transporte), então colar a mensagem não é mais preciso.
# O leitor (utils/mensagem_separacao.py) e o registro (sep.registrar_mensagem) continuam no código (histórico, testes).

st.button("🔄 Atualizar agora", key="fat_atualizar",
          help=f"Relê tudo agora. As listas de pedidos também se atualizam sozinhas a cada {ATUALIZAR_S} s.")
aba_pedidos, aba_fila, aba_controle = st.tabs(["Pedidos", "Fila de pedidos", "Controle"])

with aba_pedidos:
    @st.fragment(run_every=ATUALIZAR_S)
    def etapas():
        # =========================================================
        # 2. PEDIDOS POR ETAPA (relido a cada ATUALIZAR_S segundos)
        # =========================================================
        _, quadro_f, msgs_f, cond_f, ev_f = ler_dados()
        q, separados, prontos, aguardando, faturados_hoje = montar_etapas(quadro_f, msgs_f, cond_f, ev_f)
        st.caption(f"Listas atualizadas às {datetime.now():%H:%M:%S} · atualizam sozinhas a cada {ATUALIZAR_S} s.")
        c = st.columns(4)
        with c[0]:
            metric_card("Separados", len(separados), "aguardando liberar para faturar")
        with c[1]:
            metric_card("Prontos para faturar", len(prontos), "liberados, esperando a NF")
        with c[2]:
            metric_card("Faturados hoje", len(faturados_hoje), "NF emitida hoje")
        with c[3]:
            metric_card("Aguardando separação", len(aguardando), "liberados, separação não lançada")

        tipos = sorted(t for t in q["tipo"].dropna().unique() if t != "—")
        filtro = st.multiselect("Tipo", tipos, placeholder="todos os tipos", key="fat_tipos")


        def _filtrar(df):
            return df[df["tipo"].isin(filtro)] if filtro else df


        COLS = {
            "pedido": st.column_config.NumberColumn("Pedido", format="%d"), "cliente": "Cliente", "tipo": "Tipo",
            "cnpj_fmt": "CNPJ", "envio": "Transporte", "caixas": "Caixas",
            "volumes": st.column_config.NumberColumn("Vol", format="%d"), "separador": "Conferiu", "fim": st.column_config.DatetimeColumn("Separado em", format="DD/MM HH:mm"),
            "entregue": st.column_config.DatetimeColumn("Liberado em", format="DD/MM HH:mm"),
            "liberado_em": st.column_config.DatetimeColumn("Na fila desde", format="DD/MM HH:mm"),
            "dias_uteis": st.column_config.NumberColumn("Dias úteis", format="%d"),
            "nf": st.column_config.NumberColumn("NF", format="%d"),
            "valor_pedido": st.column_config.NumberColumn("Valor", format="R$ %.2f"),
            "condicao": "Condição de pagamento", "boleto": "Boleto",
        }
        # 25/11: nomes fixos + chave, para a aba aberta continuar aberta quando a lista se atualiza (os números
        # ficam nos cards acima)
        abas = st.tabs(["Separados", "Prontos para faturar", "Faturados hoje", "Aguardando separação"],
                       key="fat_abas_etapas")

        with abas[0]:
            df = _filtrar(separados).sort_values("fim")
            if df.empty:
                st.caption("Nenhum pedido separado esperando liberação.")
            else:
                st.dataframe(df[["pedido", "cliente", "cnpj_fmt", "envio", "caixas", "volumes", "separador", "fim", "valor_pedido",
                                 "condicao", "boleto", "dias_uteis"]], hide_index=True, width="stretch", column_config=COLS)
                if pode_gravar and tem_tabela:
                    l1, l2 = st.columns([4, 1], vertical_alignment="bottom")
                    nomes = {int(p): (c if isinstance(c, str) else "") for p, c in zip(df["pedido"], df["cliente"])}
                    liberar = l1.multiselect("Liberar para faturar", list(nomes), placeholder="escolha os pedidos",
                                             format_func=lambda p: f"{p} · {nomes.get(int(p), '')}", key="fat_liberar")
                    if l2.button("Liberado para faturamento", type="primary", disabled=not liberar):
                        try:
                            with closing(get_connection()) as conn_rw:
                                sep.entregar_agora(conn_rw, liberar, quem)
                            st.session_state["fat_msg"] = "Liberado para faturamento: " + ", ".join(map(str, liberar)) + "."
                        except ValueError as erro:
                            st.session_state["fat_erro"] = str(erro)
                        st.rerun()
        with abas[1]:
            df = _filtrar(prontos).sort_values("entregue")
            if df.empty:
                st.caption("Nenhum pedido liberado esperando a NF.")
            else:
                st.dataframe(df[["pedido", "cliente", "cnpj_fmt", "envio", "caixas", "volumes", "separador", "entregue",
                                 "valor_pedido",
                                 "condicao", "boleto"]],
                             hide_index=True, width="stretch", column_config=COLS)
                st.caption("Sai daqui sozinho quando a NF for importada (a cada 5 minutos). Liberou por engano? Use "
                           "\"Cancelar\" na página Separação de pedidos.")
        with abas[2]:
            df = _filtrar(faturados_hoje)
            if df.empty:
                st.caption("Nenhum pedido da fila faturado hoje.")
            else:
                st.dataframe(df[["pedido", "cliente", "cnpj_fmt", "envio", "nf", "valor_pedido"]], hide_index=True, width="stretch",
                             column_config=COLS)
        with abas[3]:
            df = _filtrar(aguardando).sort_values("liberado_em")
            if df.empty:
                st.caption("Todos os pedidos da fila já têm separação ou NF.")
            else:
                st.dataframe(df[["pedido", "cliente", "cnpj_fmt", "liberado_em", "dias_uteis", "valor_pedido", "condicao"]],
                             hide_index=True,
                             width="stretch", column_config=COLS)

    etapas()
    q, separados, prontos, aguardando, faturados_hoje = montar_etapas(quadro, msgs, condicoes, ev)   # para a ficha

    # =========================================================
    # 3. FICHA DO PEDIDO
    # =========================================================
    st.subheader("Ficha do pedido")
    abertos = pd.concat([separados, prontos, aguardando, faturados_hoje])
    opcoes = list(dict.fromkeys(int(p) for p in abertos["pedido"]))
    f1, f2 = st.columns([3, 2])
    nomes_ficha = {int(p): (c if isinstance(c, str) else "") for p, c in zip(abertos["pedido"], abertos["cliente"])}
    escolha = f1.selectbox("Pedido da lista", opcoes, index=None, placeholder="escolha um pedido", key="fat_ficha_lista",
                           format_func=lambda p: f"{p} · {nomes_ficha.get(int(p), '')}")
    if "fat_ficha_num" not in st.session_state and str(st.query_params.get("numero", "")).isdigit():
        st.session_state["fat_ficha_num"] = str(st.query_params["numero"])   # Faturar?numero=396626
    digitado = f2.text_input("ou digite o número do pedido/NF", key="fat_ficha_num")
    numero = digitado.strip() or (str(escolha) if escolha else "")

    if numero:
        with conectar_leitura() as conn:
            r = consulta.buscar(conn, numero)
        ped, nfs = r["pedido"], r["nfs"]
        if not r["como_achou"]:
            st.warning(f"Não achei pedido nem NF com o número {numero}.")
        else:
            n = ped["numero"] if ped else None
            m = msgs.get(n) if n else None
            linha = q[q["pedido"] == n].iloc[0] if n is not None and (q["pedido"] == n).any() else None
            situacao = linha["situacao"] if linha is not None else ("faturado" if nfs else "—")
            c = st.columns(4)
            with c[0]:
                metric_card("Pedido", n or "—", (ped or {}).get("cliente") or "")
            with c[1]:
                metric_card("Situação", situacao, f"NF {', '.join(str(x['numero']) for x in nfs)}" if nfs else "sem NF")
            with c[2]:
                cond, gera = condicoes.get(int(n), ("", None)) if n else ("", None)
                metric_card("Valor do pedido", moeda(ped["valor"]) if ped and ped.get("valor") is not None else "—",
                            (cond or "condição não lida") + {True: " · gera boleto", False: " · sem boleto", None: ""}[gera])
            with c[3]:
                transp = (nfs[0]["transportadora"] if nfs else None) or (ped or {}).get("transportadora_pedido")
                curto = consulta.rastreio(transp)
                metric_card("Transportadora", curto[0] if curto else (transp or "—"),
                            (m or {}).get("envio") or ("da NF" if nfs else "do pedido" if transp else ""))

            e, d = st.columns([3, 2])
            with e:
                imagens = consulta.imagem_do_pedido((ped or {}).get("arquivo"))
                if imagens:
                    for img in imagens:
                        st.image(img, width="stretch")
                else:
                    st.caption("PDF do pedido não está na pasta PEDIDOS (a aba Fila de pedidos baixa pelo robô).")
            with d:
                st.markdown("**Pedido**")
                st.dataframe(pd.DataFrame([
                    ("Cliente", (ped or {}).get("cliente") or "—"), ("Cidade", f"{(ped or {}).get('cidade') or '—'}/"
                                                                              f"{(ped or {}).get('uf') or ''}"),
                    ("Vendedor", (ped or {}).get("vendedor") or "—"),
                    ("Transportadora no pedido", (ped or {}).get("transportadora_pedido") or "—"),
                    ("Tipo", (m or {}).get("tipo") or (ped or {}).get("tipo_envio") or "—"),
                ], columns=["Campo", "Valor"]).astype({"Valor": str}), hide_index=True, width="stretch")
                st.markdown("**Separação**")
                if m:
                    st.dataframe(pd.DataFrame([
                        ("Conferiu", m["separador"] or "—"), ("Dia", pd.Timestamp(m["dia"]).strftime("%d/%m/%Y")),
                        ("Horário", f"{m['inicio']}-{m['fim']}" if m["inicio"] else "—"), ("Ordem", m["ordem"] or "—"),
                        ("Caixas", m["caixas"] or "—"), ("Volumes", m["volumes"] if m["volumes"] is not None else "—"),
                        ("Liberado para faturamento", pd.Timestamp(linha["entregue"]).strftime("%d/%m %H:%M")
                         if linha is not None and pd.notna(linha["entregue"]) else "não"),
                    ], columns=["Campo", "Valor"]).astype({"Valor": str}), hide_index=True, width="stretch")
                    if nfs and m["volumes"] and nfs[0].get("volumes") and int(nfs[0]["volumes"]) != int(m["volumes"]):
                        st.warning(f"Volumes: mensagem do grupo {m['volumes']} x NF {int(nfs[0]['volumes'])}.")
                else:
                    st.caption("Separação ainda não lançada.")
                # 26/11 (usuário, item 9): trocar o transporte aqui mesmo, antes ou depois da NF
                if n is not None and pode_gravar and tem_tabela:
                    from utils import tela_transporte
                    with st.expander(f"🚚 Trocar o transporte (agora: {((m or {}).get('envio') or 'A DEFINIR').lower()})"):
                        tela_transporte.trocar(f"fat_troca_{n}", quem, numero=n, atual=(m or {}).get("envio"),
                                               chave_msg="fat_msg")
                props = consulta.propostas_do_pedido(n) if n else []
                resp = [p for p in props if p["situacao"] == "respondeu"]
                st.markdown("**Cotação**")
                if resp:
                    st.dataframe(pd.DataFrame([{"Transportadora": p["transportadora"], "Valor": p["valor"],
                                                "Prazo (dias)": p["prazo"]} for p in resp]), hide_index=True,
                                 width="stretch", column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
                else:
                    st.caption("Sem cotação respondida." if props else "Sem cotação registrada.")
                cot = consulta.cotacao_do_pedido(n) if n else None
                if cot or (n and consulta.vai_por_transportadora(r)):
                    destino = (f"/fretes/Cotacoes?aba=aberto&pedido={n}" if cot else "/fretes/Cotacoes")
                    texto = (f"🚚 Abrir a cotação ({cot['situacao']}, {cot['responderam']} de {cot['pedidas']} "
                             f"responderam)" if cot else "🚚 Sem cotação registrada: abrir Cotações")
                    if pode("fretes/Cotacoes"):
                        st.markdown(f'<a href="{destino}" target="_self">{texto}</a>', unsafe_allow_html=True)
                if nfs:
                    nf = nfs[0]
                    st.markdown("**Nota fiscal**")
                    st.dataframe(pd.DataFrame([
                        ("NF", nf["numero"]), ("Situação", nf["status"]), ("Data", pd.Timestamp(nf["data"][:10]).strftime("%d/%m/%Y")),
                        ("Valor", moeda(nf["valor"]) if nf["valor"] is not None else "—"),
                        ("Transportadora", nf["transportadora"] or "—"), ("Frete", nf["frete"] or "—"),
                        ("Volumes", int(nf["volumes"]) if nf["volumes"] is not None and pd.notna(nf["volumes"]) else "—"),
                    ], columns=["Campo", "Valor"]).astype({"Valor": str}), hide_index=True, width="stretch")
                    if curto:
                        st.link_button(f"📦 Rastrear no site da {curto[0]}", curto[1], width="stretch")
                # 26/11 (usuário: 401393 substituído pelos 403774 e 403779): cancelar o pedido aqui mesmo, e os
                # substitutos já entram na Fila de pedidos (o robô baixa). Só neste computador, como "Encerrar".
                if n is not None and situacao == sep.ENCERRADO and linha is not None:
                    st.info(f"Pedido cancelado/encerrado: {linha['motivo_encerrado']}. Para desfazer: aba Controle > "
                            "Pedidos sem NF > Encerrar ou reabrir.")
                elif n is not None and situacao not in (sep.FATURADO, sep.ENCERRADO, "faturado") and esta_maquina():
                    with st.expander("❌ Cancelar este pedido (cancelado ou substituído por outro)"):
                        with st.form(f"fat_cancelar_{n}", enter_to_submit=False):
                            subst = st.text_input("Substituído pelos pedidos (opcional)",
                                                  placeholder="ex.: 403774, 403779",
                                                  help="Os pedidos novos entram na Fila de pedidos e o robô baixa o PDF.")
                            motivo_c = st.text_input("Motivo (opcional)", placeholder="ex.: cliente dividiu o pedido")
                            if st.form_submit_button("Cancelar o pedido", type="primary"):
                                with closing(get_connection()) as conn_rw:
                                    novos = sep.cancelar_pedido(conn_rw, n, motivo_c, subst, quem)
                                st.session_state["fat_msg"] = (
                                    f"Pedido {n} cancelado" + (f"; {', '.join(map(str, novos))} na Fila de pedidos "
                                                               "para o robô baixar" if novos else "") + ".")
                                st.rerun()

with aba_fila:
    # 25/11 (item 4 da lista): a página Fila de pedidos virou esta aba (robô, conferência, colar, influencer)
    tela_fila.mostrar()

with aba_controle:
    sub_sem_nf, sub_canhotos = st.tabs(["Pedidos sem NF", "Canhotos"])
    with sub_sem_nf:
        # 24/11 (usuário): o controle que ficava na Separação de pedidos (lá ficou só a parte da logística)
        aberto_c, _, _ = tc.parados(quadro, hoje, "fat")
        if esta_maquina():
            tc.marcar_faturado(aberto_c, quem, "fat")
            tc.encerrar(quadro, aberto_c, quem, "fat")
        tc.clientes_fora_do_aviso(aberto_c, quem, "fat", esta_maquina())
        tc.por_dia(quadro, hoje)
        tc.historico(quadro)
    with sub_canhotos:
        # 24/11 (usuário): todas as NFs com um campo para mandar o canhoto; a pasta da rede é a mesma do Saídas do dia
        from utils import canhotos
        from utils.periodo import filtro_periodo

        de, ate = filtro_periodo("fat_canhotos", primeira=date(2026, 1, 1), rotulos=("NFs emitidas de", "até"))
        with conectar_leitura() as conn:
            nfs_c = pd.read_sql_query(
                """SELECT CAST(numero AS INTEGER) AS nf, substr(data, 1, 10) AS data, destinatario FROM v_frete_nf
                   WHERE status = 'AUTORIZADA' AND venda = 1 AND substr(chave_nfe, 7, 14) = ?
                     AND substr(data, 1, 10) BETWEEN ? AND ? ORDER BY numero DESC""",
                conn, params=(consulta.CNPJ_MATRIZ, de.isoformat(), ate.isoformat()))
            quem_enviou = ({int(r[0]): r[1] for r in conn.execute(
                "SELECT nf, enviado_por FROM canhotos_recebidos WHERE id IN (SELECT MAX(id) FROM canhotos_recebidos "
                "GROUP BY nf)")} if sep._tem_tabela(conn, "canhotos_recebidos") else None)
        na_pasta = canhotos.na_pasta()
        if na_pasta is None:
            st.warning(f"A pasta dos canhotos não respondeu ({canhotos.pasta()}). Tente de novo em instantes.")
            na_pasta = {}
        nfs_c["canhoto"] = nfs_c["nf"].map(lambda n: "✅ tem" if int(n) in na_pasta else "— falta")
        k1, k2 = st.columns(2)
        with k1:
            metric_card("NFs no período", len(nfs_c), "notas de venda da matriz")
        with k2:
            falta = int((nfs_c["canhoto"] == "— falta").sum())
            metric_card("Sem canhoto", falta, f"{len(nfs_c) - falta} com canhoto")
        so_falta = st.toggle("Só as NFs sem canhoto", value=False, key="fat_canh_falta")
        mostrar = nfs_c[nfs_c["canhoto"] == "— falta"] if so_falta else nfs_c
        st.dataframe(mostrar[["nf", "data", "canhoto"]], hide_index=True, width="stretch", height=320,
                     column_config={"nf": st.column_config.NumberColumn("NF", format="%d"),
                                    "data": st.column_config.DateColumn("Emissão", format="DD/MM/YYYY"),
                                    "canhoto": "Canhoto"})
        st.markdown("**Mandar ou ver o canhoto de uma NF**")
        c1, c2 = st.columns([1, 2])
        nf_sel = c1.selectbox("NF", [int(n) for n in nfs_c["nf"]], index=None, placeholder="escolha a NF",
                              key="fat_canh_nf",
                              format_func=lambda n: f"{n} · {'tem canhoto' if n in na_pasta else 'sem canhoto'}")
        if nf_sel and nf_sel in na_pasta:
            arq = Path(na_pasta[nf_sel])
            try:
                c2.download_button(f"Ver o canhoto da NF {nf_sel} ({arq.name})", arq.read_bytes(), file_name=arq.name,
                                   key="fat_canh_ver")
            except OSError:
                c2.caption("Não consegui abrir o arquivo agora.")
        if nf_sel and pode_gravar:
            foto = st.file_uploader("Foto ou PDF do canhoto (JPG, PNG ou PDF, até 15 MB)", type=["jpg", "jpeg", "png", "pdf"],
                                    key=f"fat_canh_foto_{nf_sel}")
            if quem_enviou is None:
                st.caption("A tabela dos canhotos é criada pela próxima importação automática (a cada 5 minutos).")
            elif st.button("Salvar canhoto", type="primary", disabled=foto is None, key="fat_canh_salvar"):
                try:
                    with closing(get_connection()) as conn_rw:
                        destino = canhotos.salvar(conn_rw, nf_sel, foto.getvalue(), quem)
                    st.session_state["fat_msg"] = f"Canhoto da NF {nf_sel} salvo: {destino.name}."
                except (ValueError, OSError) as erro:
                    st.session_state["fat_erro"] = str(erro)
                st.rerun()
        st.caption("Os canhotos ficam na pasta da rede CANHOTOS ASSINADOS: o que é enviado aqui aparece no Saídas do dia e "
                   "o que é enviado lá aparece aqui. Mandar de novo cria uma versão nova (_v2), nunca apaga a anterior.")
