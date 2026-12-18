"""Tela da Consulta de pedido (16/12). Mesma tela na página "Consultar pedido" e na janela aberta pelo botão
"🔎 Consultar pedido" do menu lateral (todas as páginas do painel). Dados em utils/consulta_pedido.py (só leitura);
as observações são as do Faturar (utils/tela_observacoes.py, mesma tabela).
"""
from __future__ import annotations

import sqlite3
from contextlib import closing, nullcontext
from datetime import date

import pandas as pd
import streamlit as st

from . import consulta, consulta_pedido as CP, tela_observacoes
from .paths import DB_PATH

COR_BADGE = {"green": "green", "red": "red", "orange": "orange", "blue": "blue", "gray": "gray"}


def _ro():
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


def _moeda(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _data(v, hora=True):
    if not v:
        return "—"
    try:
        t = pd.Timestamp(v)
        return t.strftime("%d/%m/%Y %H:%M") if hora and (t.hour or t.minute) else t.strftime("%d/%m/%Y")
    except (ValueError, TypeError):
        return str(v)


def _tabela(pares):
    st.dataframe(pd.DataFrame([(a, "—" if b in (None, "") else str(b)) for a, b in pares], columns=["Campo", "Valor"]),
                 hide_index=True, width="stretch")


def _pode(nome):
    from .portal import pode
    try:
        return pode(nome)
    except Exception:
        return False


def ve_valores():
    """16/12 (usuário): a Logística vê a consulta, mas não as questões financeiras; Faturamento e Financeiro veem tudo.
    Regra: página Vendas (Administrador, Faturamento, Financeiro), página Financeiro ou conferir_pagamentos. Não usa o
    Faturar nem a Visão geral: o Líder da logística tem as duas."""
    return _pode("faturamento/Vendas") or _pode("faturamento/Financeiro") or _pode("conferir_pagamentos")


def _rastreio(f, cnpj):
    """16/12 (usuário): NF com transportadora que tem site de rastreio -> botão que abre o site + o que digitar lá."""
    vistos = set()
    for nf in f["nfs"]:
        if nf["status"] != "AUTORIZADA" or not nf["transportadora"]:
            continue
        r = consulta.rastreio(nf["transportadora"])
        if not r:
            st.caption(f"🚚 NF {nf['numero']}: {nf['transportadora']} (sem site de rastreio cadastrado).")
            continue
        if (nf["numero"], r[0]) in vistos:
            continue
        vistos.add((nf["numero"], r[0]))
        st.link_button(f"📦 Rastrear a NF {nf['numero']} no site da {r[0]}", r[1], width="content",
                       help="Abre o site da transportadora numa aba nova. Nada é consultado pelo sistema.")
        from .copiar import bloco_valores
        bloco_valores([("NF (9 dígitos)", f"{int(nf['numero']):09d}"), ("CNPJ remetente (Nexo Ops)", consulta.CNPJ_MATRIZ),
                       ("CNPJ destinatário", cnpj)])


def mostrar(chave="cons", quem="", pode_editar=False, numero_inicial=""):
    """Campo de busca + ficha. `chave`: prefixo das chaves (página e janela usam chaves diferentes)."""
    texto = st.text_input("Número do pedido ou da NF", value=numero_inicial, key=f"{chave}_busca",
                          placeholder="ex.: 900549, NF 281458 ou 000281458",
                          help="Procura como pedido e como NF. \"NF\" na frente ou zeros na frente = só NF; \"pedido\" na "
                               "frente = só pedido. Se o número existir como os dois, você escolhe.")
    if not texto.strip():
        st.caption("Digite o número e aperte Enter. Vale para pedidos antigos e pedidos ainda sem NF.")
        return
    with _ro() as conn:
        cand = CP.identificar(conn, texto)
    if not cand:
        st.warning(f"Não achei pedido nem NF com o número {texto.strip()}.")
        return
    escolha = cand[0]
    if len(cand) > 1:
        rotulo = st.radio("Esse número existe como pedido e como NF. Qual você quer ver?", [c["rotulo"] for c in cand],
                          key=f"{chave}_qual", index=None)
        if not rotulo:
            return
        escolha = next(c for c in cand if c["rotulo"] == rotulo)
    fr = CP.conectar_frete()
    with _ro() as conn, (fr or nullcontext()) as cf:
        f = CP.ficha(conn, escolha["tipo"], escolha["numero"], conn_frete=cf)
    _ficha(f, chave, quem, pode_editar)


def _ficha(f, chave, quem, pode_editar):
    ped, nfs = f["pedido"] or {}, f["nfs"]
    n = f["pedido_numero"]
    sit, cor = f["situacao"]
    valores = ve_valores()
    # ---- identificação
    titulo = f"Pedido {n}" if n else f"NF {f['numero']} (sem pedido ligado)"
    st.markdown(f"### {titulo}  :{COR_BADGE.get(cor, 'gray')}-badge[{sit}]")
    if f["tipo"] == "nf" and n:
        st.caption(f"Você procurou a NF {f['numero']}; o pedido ligado a ela é o {n} ({f['vinculo'] or 'vínculo'}).")
    if n and not nfs:
        st.info("📄 **Pedido sem nota fiscal** até agora." + (
            f" O Protheus mostrou a NF {f['nf_protheus']['nf']} (lida em {_data(f['nf_protheus']['lido_em'])}), que ainda "
            "não está no banco." if f["nf_protheus"] and f["nf_protheus"]["nf"] else ""))
    cnpj = consulta.so_digitos(ped.get("cnpj") or (nfs[0]["cnpj"] if nfs else ""))
    from .copiar import bloco_valores
    bloco_valores([("Pedido", n), ("NF", ", ".join(str(x["numero"]) for x in nfs)), ("CNPJ", cnpj)])
    _rastreio(f, cnpj)

    # ---- observações (mesma tabela do Faturar)
    if n:
        tela_observacoes.painel(n, quem, pode_editar, chave=f"{chave}_obs_{n}", chave_msg=f"{chave}_msg",
                                liberado=(f.get("quadro") or {}).get("situacao") == "aguardando faturamento",
                                ocultar_financeiras=not valores)
        for k in (f"{chave}_msg", f"{chave}_erro"):
            if st.session_state.get(k):
                (st.success if k.endswith("msg") else st.error)(st.session_state.pop(k))

    q = f.get("quadro") or {}
    lib = [l for l in f["liberacoes"] if not l.get("desfeito_em")]
    a, b = st.columns(2)
    with a:
        st.markdown("**Identificação**")
        _tabela([
            ("Pedido", n), ("Nota(s) fiscal(is)", ", ".join(f"{x['numero']} ({x['status'].lower()})" for x in nfs)),
            ("Vínculo pedido → NF", f["vinculo"] or ("—" if not nfs else "")),
            ("Cliente", ped.get("cliente") or (nfs[0]["cliente"] if nfs else None)),
            ("CNPJ", cnpj), ("Cidade/UF", f"{ped.get('cidade') or (nfs[0]['cidade'] if nfs else '') or '—'}/"
                                          f"{ped.get('uf') or (nfs[0]['uf'] if nfs else '') or ''}"),
            ("Data do pedido (PDF)", _data(ped.get("data"), hora=False)),
            ("Entrou na fila", _data(ped.get("liberado_em"))),
            ("Última atualização", _data(f["linha_do_tempo"][-1][0]) if f["linha_do_tempo"] else "—"),
            ("Liberado por", ", ".join(f"{l['liberado_por'] or '?'} em {_data(l['liberado_em'])}" for l in lib) or None),
            ("Vendedor", ped.get("vendedor")),
        ])
    with b:
        st.markdown("**Situação**")
        sep_ = q.get("situacao")
        _tabela([
            ("Situação atual", sit),
            ("Aguardando separação", "sim" if sep_ == "aguardando separação" else "não"),
            ("Separado", _data(q.get("fim")) if q.get("fim") is not None and pd.notna(q.get("fim")) else "não"),
            ("Liberado para faturar", _data(q.get("entregue")) if q.get("entregue") is not None and pd.notna(q.get("entregue")) else "não"),
            ("Faturado", ", ".join(f"NF {x['numero']} em {_data(x['data'], hora=False)}" for x in nfs) or "não"),
            ("Cancelado/encerrado", next((f"{e['motivo']} ({_data(e['marcado_em'])})" for e in f["encerramentos"]
                                          if not e["desfeito_em"]), "não")),
            ("Recusa/devolução", "sim" if f["recusas"] else ("troca" if f["trocas"] else "não")),
            ("Urgente", "sim" if any(l["urgente"] for l in lib) else "não"),
            ("Dias úteis em aberto", int(q["dias_uteis"]) if q.get("dias_uteis") is not None and pd.notna(q.get("dias_uteis"))
             and not nfs else "—"),
        ])
    if n and pode_editar:
        _cancelar(f, n, nfs, chave, quem)
    pend = _pendencias(f)
    if pend:
        st.warning("**Pendências**  \n" + "  \n".join(f"• {p}" for p in pend))

    abas = st.tabs(["Comercial", "Financeiro", "Fiscal", "Separação e expedição", "Linha do tempo"])
    with abas[0]:
        _comercial(f, ped, valores)
    with abas[1]:
        if valores:
            _financeiro(f, ped, cnpj)
        else:
            st.caption("🔒 Valores, parcelas, boletos e pagamentos: só Faturamento e Financeiro veem.")
    with abas[2]:
        _fiscal(f, valores)
    with abas[3]:
        _expedicao(f)
    with abas[4]:
        if f["linha_do_tempo"]:
            st.dataframe(pd.DataFrame([(_data(q_), o, d if valores else _sem_valor(d)) for q_, o, d in f["linha_do_tempo"]],
                                      columns=["Quando", "O que aconteceu", "Detalhe"]),
                         hide_index=True, width="stretch")
            st.caption("Só eventos com data registrada no sistema (fila, liberação, separação, observações, NF, SEFAZ, "
                       "romaneio, ocorrências). O que acontece só no Protheus e não chega aqui não aparece.")
        else:
            st.caption("Nenhum evento com data registrado.")


def _cancelar(f, n, nfs, chave, quem):
    """17/12 (usuário: "um botão em consultar pedido para marcar ele como cancelado"). Mesma regra e mesma função do
    "Cancelar este pedido" da ficha do Faturar (`separacao.cancelar_pedido`): o pedido sai do aviso e das listas, nada é
    apagado e "Reabrir" desfaz. Só no computador do faturamento, como no Faturar. A NF (se houver) é cancelada no Protheus."""
    from .acesso import esta_maquina
    from . import separacao as sep
    from .db import get_connection

    if not esta_maquina():
        st.caption("❌ Cancelar o pedido: só no computador do faturamento.")
        return
    ativo = next((e for e in f["encerramentos"] if not e["desfeito_em"]), None)
    if ativo:
        if ativo.get("nf"):
            return                      # marcado como faturado à mão: desfazer é no Faturar > Controle
        if st.button(f"↩️ Reabrir o pedido {n} (desfazer o cancelamento)", key=f"{chave}_reabrir_{n}"):
            with closing(get_connection()) as conn_rw:
                sep.reabrir(conn_rw, n)
            st.session_state[f"{chave}_msg"] = f"Pedido {n} reaberto: voltou para as listas."
            st.rerun()
        return
    autorizadas = [x["numero"] for x in nfs if str(x.get("status", "")).upper() == "AUTORIZADA"]
    with st.expander(f"❌ Cancelar o pedido {n}", key=f"{chave}_exp_cancelar_{n}", on_change="rerun"):
        if autorizadas:
            st.warning(f"Este pedido tem NF autorizada ({', '.join(map(str, autorizadas))}). Aqui o pedido só sai das listas "
                       "e dos avisos; a NF continua no faturamento até ser cancelada no Protheus.")
        with st.form(f"{chave}_form_cancelar_{n}", enter_to_submit=False):
            motivo = st.text_input("Motivo", placeholder="ex.: cliente desistiu, pedido duplicado")
            subst = st.text_input("Substituído pelos pedidos (opcional)", placeholder="ex.: 403774, 403779",
                                  help="Os pedidos novos entram na Fila de pedidos e o robô baixa o PDF.")
            certeza = st.checkbox(f"Confirmo o cancelamento do pedido {n}")
            if st.form_submit_button("Cancelar o pedido", type="primary"):
                if not certeza:
                    st.error("Marque a confirmação para cancelar.")
                else:
                    with closing(get_connection()) as conn_rw:
                        novos = sep.cancelar_pedido(conn_rw, n, motivo, subst, quem)
                    st.session_state[f"{chave}_msg"] = (
                        f"Pedido {n} cancelado" + (f"; {', '.join(map(str, novos))} na Fila de pedidos para o robô "
                                                   "baixar" if novos else "") + ". \"Reabrir\" desfaz.")
                    st.rerun()


def _pendencias(f):
    p = []
    ped, nfs, q = f["pedido"] or {}, f["nfs"], f.get("quadro") or {}
    if f["pedido_numero"] and not f["pdfs"]:
        p.append("PDF do pedido ainda não baixado (Fila de pedidos).")
    if ped.get("ie_situacao") == consulta.IE_VAZIO:
        p.append("Pedido sem I.E.")
    abertas = [o for o in f["observacoes"] if o["aberta"] and o["atencao"]]
    if abertas:
        p.append(f"{len(abertas)} observação(ões) que exigem atenção.")
    if q.get("situacao") in ("aguardando separação", "em separação", "separado e conferido") and not nfs:
        p.append(f"Pedido {q['situacao']}.")
    if nfs and any(n["status"] == "CANCELADA" for n in nfs):
        p.append("NF cancelada: confira se o pedido foi refaturado.")
    for o in f["ocorrencias"]:
        if o["situacao"] not in ("encerrada", "anulada"):
            p.append(f"Ocorrência aberta com a {o['transportadora']}: {o['tipo']}.")
    return p


def _sem_valor(texto):
    """Tira o "· R$ ..." do detalhe da linha do tempo (quem não vê valores)."""
    import re
    return re.sub(r"\s*·?\s*R\$\s*[\d.,]+", "", str(texto or "")).strip(" ·")


def _comercial(f, ped, valores=True):
    nfs = f["nfs"]
    linhas = [
        ("Valor do pedido", _moeda(ped.get("valor"))),
        ("Valor da(s) NF(s)", " + ".join(_moeda(n["valor"]) for n in nfs) or "—"),
        ("Condição de pagamento", ped.get("cond_descricao") and f"{ped.get('cond_codigo') or ''} - {ped['cond_descricao']}"),
        ("Transportadora no pedido", ped.get("transportadora_pedido")),
        ("Tipo de envio", ped.get("tipo_envio")),
        ("Frete (NF)", ", ".join(f"{n['frete'] or '—'} · {n['transportadora'] or 'sem transportadora'}" for n in nfs) or "—"),
        ("Influencer", ped.get("influencer")),
    ]
    _tabela(linhas if valores else linhas[3:])
    itens = f["itens_pedido"]
    if itens and not valores:
        itens = [{k: v for k, v in i.items() if k not in ("Preço", "Total")} for i in itens]
    st.markdown("**Itens do pedido (PDF)**")
    if itens:
        st.dataframe(pd.DataFrame(itens), hide_index=True, width="stretch",
                     column_config={"Preço": st.column_config.NumberColumn(format="R$ %.2f"),
                                    "Total": st.column_config.NumberColumn(format="R$ %.2f")})
    else:
        st.caption("Itens não disponíveis (PDF do pedido fora da pasta PEDIDOS ou não lido).")
    if f["itens_nf"]:
        st.markdown("**Itens da(s) NF(s)**")
        st.dataframe(pd.DataFrame(f["itens_nf"]).drop(columns=[] if valores else ["valor_liquido"], errors="ignore").rename(columns={
            "nf": "NF", "codigo": "Código", "produto": "Produto", "qtd": "Qtd", "unidade": "Un", "valor_liquido": "Valor",
            "cfop": "CFOP", "tipo_operacao": "Operação"}), hide_index=True, width="stretch",
            column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
    if f["propostas"]:
        st.markdown("**Cotação de frete**")
        st.dataframe(pd.DataFrame([{"Escolhida": "✅" if p.get("escolhida") else "", "Transportadora": p["transportadora"],
                                    "Situação": p["situacao"], **({"Valor": p["valor"]} if valores else {}),
                                    "Prazo (dias)": p["prazo"]}
                                   for p in f["propostas"]]), hide_index=True, width="stretch",
                     column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})


def _financeiro(f, ped, cnpj):
    if f["parcelas"]:
        st.markdown("**Parcelas da NF (XML)**")
        st.dataframe(pd.DataFrame([{"NF": p["nf"], "Parcela": p["n_dup"] or p["posicao"], "Vencimento": _data(p["vencimento"], False),
                                    "Valor": p["valor"]} for p in f["parcelas"]]), hide_index=True, width="stretch",
                     column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
    elif f["nfs"]:
        st.caption("A NF não tem parcelas no XML (condição sem boleto, à vista ou link).")
    else:
        st.caption("Sem NF: ainda não há parcelas nem boletos.")
    # 16/12 (usuário): Faturamento e Financeiro veem tudo (esta aba só abre para quem ve_valores())
    if f["nfs"] and st.toggle("Ver boletos, pagos e pendentes (lê o CNAB e as planilhas do financeiro)",
                              key=f"cons_fin_{f['numero']}"):
        try:
            from . import cnab_arquivos as CA, financeiro_db as FDB, recusas_cadeia as RC, tela_rastreio
            liq, ativo, prot, avisos = tela_rastreio._planilhas()
            for a in avisos:
                st.caption(f"⚠️ {a}")
            cf = FDB.conectar()
            nfs = [n["numero"] for n in f["nfs"]]
            try:
                tit, trat = CA.titulos_da_nf(cf, nfs), FDB.ultima_tratativa_por_boleto(cf, nfs)
            finally:
                cf.close()
            with _ro() as conn:
                bol = pd.concat([RC.boletos_da_nf(conn, nf, tit, liq, ativo, prot, trat) for nf in nfs])
            vis = bol[[c for c in bol.columns if not c.startswith("_")]]
            st.dataframe(vis, hide_index=True, width="stretch",
                         column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
            pago = bol.loc[bol["_pago"], "Valor"].sum()
            aberto = bol.loc[bol["_aberto"], "Valor"].sum()
            vencido = bol.loc[bol["_aberto"] & bol["_vencido"], "Valor"].sum()
            st.caption(f"Pago {_moeda(pago)} · em aberto {_moeda(aberto)} · vencido sem baixa {_moeda(vencido)}")
        except Exception as erro:          # rede/planilha aberta: a ficha continua
            st.warning(f"Não consegui ler a situação dos boletos agora ({type(erro).__name__}: {erro}).")
    if cnpj:
        try:
            from . import qualidade_db as QDB
            c = QDB.conectar(somente_leitura=True)
            if c is not None:
                with closing(c):
                    ex = QDB.ultima_execucao(c)
                    r = c.execute("SELECT classe, nota, confianca, vencido, dias_vencido FROM fotos WHERE execucao_id = ? "
                                  "AND raiz = ?", (ex["id"], cnpj[:8])).fetchone() if ex else None
                if r:
                    st.markdown(f"**Qualidade do cliente** (foto de {_data(ex['dia'], False)}): {r[0]} · nota "
                                f"{r[1]:.0f} · confiança {r[2]} · vencido {_moeda(r[3])}")
                    st.caption("Classificação sugerida pelo sistema (não é limite de crédito: o sistema não tem limite de crédito).")
        except Exception:
            pass


def _fiscal(f, valores=True):
    if f["nfs"]:
        st.dataframe(pd.DataFrame([{"NF": n["numero"], "Emissão": _data(n["data"], False), "Situação": n["status"],
                                    **({"Valor": n["valor"]} if valores else {}),
                                    "Transportadora": n["transportadora"], "Frete": n["frete"],
                                    "Volumes": n["volumes"], "CC-e": n["cce_sequencia"] or "",
                                    **({"Pagamento": n["forma_pagamento"]} if valores else {})} for n in f["nfs"]]),
                     hide_index=True, width="stretch", column_config={"Valor": st.column_config.NumberColumn(format="R$ %.2f")})
    else:
        st.caption("Sem nota fiscal no banco.")
    if f["eventos_nf"]:
        st.markdown("**Eventos na SEFAZ** (cancelamento, carta de correção)")
        st.dataframe(pd.DataFrame([{"NF": e["nf"], "Quando": _data(e["data_evento"]), "Evento": e["descricao"] or e["tp_evento"],
                                    "Seq.": e["n_seq_evento"], "Texto": e["justificativa"] or e["correcao"] or ""}
                                   for e in f["eventos_nf"]]), hide_index=True, width="stretch")
    if f["recusas"]:
        st.markdown("**Recusa / NF substituta**")
        st.dataframe(pd.DataFrame([{"NF recusada": r["nf_venda"], "NF de entrada": r["nf_devolucao"],
                                    "NF substituta": r.get("nf_substituta"), "Somente recusa": "sim" if r.get("somente_recusa") else "",
                                    "Motivo": r["motivo"], "Registrada em": _data(r["registrada_em"])} for r in f["recusas"]]),
                     hide_index=True, width="stretch")
        st.caption("A cadeia completa (boletos de cada NF) está em Devoluções > Rastrear documento.")
    if f["trocas"]:
        st.markdown("**Troca / devolução**")
        st.dataframe(pd.DataFrame([{"NF": t["nf"], "Troca da NF": t["nf_original"], "Motivo": t["motivo"],
                                    **({"Boleto": t["boleto"]} if valores else {}),
                                    "Marcada em": _data(t["marcado_em"])} for t in f["trocas"]]),
                     hide_index=True, width="stretch")


def _expedicao(f):
    msgs = [m for m in f["mensagens"] if not m["desfeito_em"]]
    if msgs:
        m = msgs[-1]
        _tabela([("Conferiu", m["separador"]), ("Dia", _data(m["dia"], False)),
                 ("Horário", f"{m['inicio']}-{m['fim']}" if m["inicio"] else None), ("Caixas", m["caixas"]),
                 ("Volumes", m["volumes"]), ("Transporte", m["envio"]), ("Ordem", m["ordem"])])
    else:
        st.caption("Separação ainda não lançada.")
    ag = [a for a in f["aguardando_agendamento"] if not a["desfeito_em"]] + f["agendamentos"]
    if ag:
        st.markdown("**Agendamento**")
        st.dataframe(pd.DataFrame(ag), hide_index=True, width="stretch")
    if f["romaneios"]:
        st.markdown("**Romaneio e saída**")
        st.dataframe(pd.DataFrame([{"Romaneio": r["romaneio"], "Transportadora": r["transportadora"], "NF": r["nf"],
                                    "Dia": _data(r["dia"], False), "Saiu em": _data(r["saiu_em"]),
                                    "Retornou em": _data(r["retornou_em"]),
                                    "Não entregue": f"{_data(r['nao_entregue_em'])} {r['motivo_nao_entregue'] or ''}"
                                    if r["nao_entregue_em"] else "",
                                    "Cancelado": _data(r["cancelado_em"]) if r["cancelado_em"] else ""} for r in f["romaneios"]]),
                     hide_index=True, width="stretch")
    if f["ocorrencias"]:
        st.markdown("**Ocorrências com a transportadora**")
        st.dataframe(pd.DataFrame(f["ocorrencias"]), hide_index=True, width="stretch")


@st.dialog("🔎 Consultar pedido", width="large")
def janela(quem=""):
    """Na janela as observações são só de leitura (gravar fecharia a janela); para registrar, a página ou o Faturar."""
    st.markdown('<a href="/faturamento/Consultar_Pedido" target="_blank">Abrir em página própria (para registrar '
                'observação) ↗</a>', unsafe_allow_html=True)
    mostrar("cons_jan", quem, False)
