"""Tela: baixa de saída dos romaneios (Fase 1b, 12/11).

Feita para a logística: um botão por romaneio. É a única gravação liberada
também para outros PCs da rede, e só para quem tem a permissão
"registrar_saida" no portal. Fica registrado quem confirmou (login do portal),
quando e de qual computador. Desfazer não apaga: marca como desfeita.
"""
import sys
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from utils.recarga import recarregar_modulos_alterados  # noqa: E402
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o Frete Analytics
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from cotacao import atualizador, registro, romaneio  # noqa: E402
from utils.portal import ip_do_cliente, login_ligado, pode, usuario  # noqa: E402

st.set_page_config(page_title="Saídas do dia", page_icon="🚚", layout="wide")
from utils.visual import cabecalho  # noqa: E402  (14/12: cabeçalho comum dos dois painéis)
cabecalho("Saídas do dia", "Saída e retorno dos romaneios e canhotos")

pode_registrar = pode("registrar_saida")
pode_canhoto = pode_registrar or pode("romaneio_nosso_carro")
quem = (usuario() or {}).get("login", "") if login_ligado() else "esta máquina"
if not pode_registrar:
    st.info("Seu perfil só consulta. Para dar a baixa de saída, peça a permissão "
            "\"Registrar saída dos romaneios\" ao administrador do portal.")

# 27/11 (usuário): canhoto numa linha só (NF · arquivo · Salvar), para NF sem romaneio e na consulta
@st.fragment
def linha_canhoto(nf, texto, chave, romaneio_id=None, situacao=None):
    c1, c2, c3 = st.columns([3, 4, 1], vertical_alignment="center")
    marca = {"tem": " · ✅ tem canhoto", "sem canhoto": " · ⚠️ marcada sem canhoto"}.get(situacao, "")
    c1.markdown(f"**NF {nf}**{marca}  \n{texto}")
    arq = c2.file_uploader(f"Canhoto da NF {nf}", type=["jpg", "jpeg", "png", "pdf"], key=f"cl_{chave}",
                           label_visibility="collapsed",
                           help="Arraste a foto ou o PDF do canhoto para cá (ou clique para escolher).")
    if c3.button("Salvar", key=f"cls_{chave}", disabled=arq is None, type="primary"):
        try:
            with romaneio.conectar() as cc:
                destino = romaneio.salvar_canhoto(cc, int(nf), arq.getvalue(), quem, romaneio_id)
            st.success(f"NF {nf}: salvo como {destino.name}.")
        except (ValueError, OSError) as erro:
            st.error(str(erro))


# 25/11 (item 10): canhoto do nosso carro que não voltou (transportadoras ficam fora, decisão do usuário)
with romaneio.conectar() as cc:
    atrasados = romaneio.canhotos_atrasados(cc)
if not atrasados.empty:
    st.warning(f"**Canhoto atrasado** (nosso carro, {romaneio.DIAS_CANHOTO}+ dias úteis desde a entrega): "
               + ", ".join(f"NF {r.NF} (romaneio nº {r.Romaneio}, {r.Dias} dias)" for r in atrasados.itertuples())
               + ". Mande a foto no romaneio dela (abaixo) ou marque \"sem canhoto\".")

# =========================================================
# 26/11 (usuário): achar o romaneio pelo número do pedido (ou da NF) e abrir na tela, como a ficha do pedido no
# Faturar: transportadora, data, veículo e motorista, saída/retorno e as notas com os pedidos. Só leitura.
# =========================================================
def _quando(texto):
    return datetime.fromisoformat(texto).strftime("%d/%m/%Y %H:%M") if romaneio.preenchido(texto) else "—"


def mostrar_ficha(rid):
    try:
        with romaneio.conectar() as cc, atualizador.conectar_faturamento() as cf:
            cab, notas = romaneio.ficha(cc, rid, cf)
    except Exception:   # banco do faturamento fora: sem destinatário
        with romaneio.conectar() as cc:
            cab, notas = romaneio.ficha(cc, rid)
    if cab is None:
        st.error(f"Romaneio nº {rid} não encontrado.")
        return
    with st.container(border=True):
        dia = date.fromisoformat(cab["dia"])
        titulo = f"### Romaneio nº {cab['id']} · {cab['transportadora']}"
        if romaneio.preenchido(cab["codigo"]):
            titulo += f" · ordem {cab['codigo']}"
        st.markdown(titulo)
        if romaneio.preenchido(cab["cancelado_em"]):
            st.error(f"**Cancelado** em {_quando(cab['cancelado_em'])}: {cab['motivo_cancelamento'] or 'sem motivo'}")
        if cab["destino"] == "teste":
            st.caption(":orange-badge[romaneio de teste]")
        k = st.columns([1.1, 0.85, 0.9, 1.4, 1.8])          # motorista e saída com mais espaço (nomes longos)
        k[0].metric("Data do romaneio", f"{dia:%d/%m/%Y}")
        k[1].metric("Notas", len(notas))
        k[2].metric("Volumes", int(cab["total_volumes"] or 0))
        k[3].metric("Saída", _quando(cab["saiu_em"])[:16] if cab["saiu_em"] else "aguardando")
        # 26/11 (usuário: "não tem o nome do motorista"): nosso carro pelo cadastro; transportadora lido do documento
        k[4].metric("Motorista", cab["motorista"] or "—",
                    help="Nosso carro: do cadastro. Transportadora: o que foi escrito no documento do romaneio (não "
                         "fica guardado no sistema).")
        detalhes = [f"**{'Veículo' if cab['transportadora'] == romaneio.NOSSO_CARRO else 'Placa'}:** "
                    f"{cab['veiculo'] or '—'}"]
        if cab["transportadora"] == romaneio.NOSSO_CARRO:
            detalhes.append(f"**Retorno:** {_quando(cab['retornou_em'])}")
        st.markdown(" · ".join(detalhes))
        st.caption(f"Gerado por {cab['criado_por'] or '—'} em {_quando(cab['criado_em'])}"
                   + (f" · saída registrada por {cab['saida_por']}" if cab["saida_por"] else ""))
        tabela = notas.assign(pedido=notas["pedido"].astype("Int64"))
        st.dataframe(tabela[["nf", "pedido", "destinatario", "cidade", "volumes", "entrega", "canhoto"]],
                     hide_index=True, width="stretch",
                     column_config={"nf": st.column_config.NumberColumn("NF", format="%d"),
                                    "pedido": st.column_config.NumberColumn("Pedido", format="%d"),
                                    "destinatario": "Destinatário", "cidade": "Cidade", "volumes": "Volumes",
                                    "entrega": "Entrega", "canhoto": "Canhoto"})
        # 27/11 (usuário): canhoto também na consulta, uma linha por NF
        if pode_canhoto and not notas.empty:
            with st.expander(f"Canhotos ({int((notas['canhoto'] == 'tem').sum())} de {len(notas)})",
                             expanded=bool((notas["canhoto"] != "tem").any())):
                for n in notas.itertuples():
                    linha_canhoto(int(n.nf), f"{n.destinatario or ''} · {n.cidade or ''}", f"fi_{rid}_{int(n.nf)}",
                                  rid, n.canhoto)
        # 26/11 (usuário): o documento aparece aqui mesmo, como o pedido no Faturar. O PDF já existe quase sempre
        # (fica ao lado do .docx desde que alguém baixou); se não, é feito uma vez agora (Word desta máquina).
        st.markdown("**Documento do romaneio**")
        try:
            pdf = romaneio.caminho_pdf(cab["arquivo"])
            if not pdf.exists():
                with st.spinner("Abrindo o documento (alguns segundos na primeira vez)..."):
                    pdf = romaneio.gerar_pdf(cab["arquivo"])
            dados = pdf.read_bytes()
            from utils.imprimir import pdf_na_tela
            pdf_na_tela(dados, f"rom_{rid}")
            st.download_button("⬇️ Baixar o PDF", dados, file_name=pdf.name, mime="application/pdf", key=f"fbx_{rid}")
        except Exception as erro:   # sem Word, documento fora da rede
            st.warning(f"Não consegui abrir o documento ({type(erro).__name__}: {erro}).")


@st.dialog("Romaneio", width="large")
def ficha_em_janela(rid):
    mostrar_ficha(rid)


with st.container(border=True):
    st.markdown("**Procurar romaneio pelo pedido ou pela NF**")
    numero_busca = st.text_input("Número do pedido ou da NF", key="sai_busca", max_chars=12,
                                 placeholder="Ex.: 402870 ou 281491", label_visibility="collapsed")
    if numero_busca.strip():
        try:
            with romaneio.conectar() as cc, atualizador.conectar_faturamento() as cf:
                achados = romaneio.buscar_romaneios(cc, numero_busca, cf)
        except Exception:
            with romaneio.conectar() as cc:
                achados = romaneio.buscar_romaneios(cc, numero_busca)
        # 08/12 (usuário): "procurar um para identificar o outro": NF digitada mostra o pedido, pedido mostra a NF
        if numero_busca.strip().isdigit():
            try:
                with atualizador.conectar_faturamento() as cf, registro.conectar() as cr:
                    ident = atualizador.texto_identificacao(
                        atualizador.identificar_numero(cf, cr, int(numero_busca.strip())))
            except Exception:      # banco do faturamento fora: segue só com a busca no romaneio
                ident = []
            for linha_id in ident:
                st.markdown(f"🔎 {linha_id}")
        if not numero_busca.strip().isdigit():
            st.warning("Digite só o número.")
        elif not achados:
            st.info(f"Nenhum romaneio com o pedido ou a NF {numero_busca.strip()}.")
            # 27/11 (usuário): NF sem romaneio (retirada, saiu sem romaneio...) também recebe o canhoto aqui
            try:
                with atualizador.conectar_faturamento() as cf:
                    linha_nf = cf.execute("SELECT destinatario, cidade_dest, uf_dest, substr(data, 1, 10) FROM v_frete_nf "
                                          "WHERE CAST(numero AS INTEGER) = ? AND status = 'AUTORIZADA'",
                                          (int(numero_busca.strip()),)).fetchone()
            except Exception:
                linha_nf = None
            if linha_nf and pode_canhoto:
                with romaneio.conectar() as cc:
                    nfb = int(numero_busca.strip())
                    sit = "tem" if nfb in romaneio.canhotos(cc) else ("sem canhoto" if nfb in romaneio.sem_canhoto(cc)
                                                                      else "falta")
                st.caption("Essa NF não está em romaneio. O canhoto pode ser salvo aqui:")
                linha_canhoto(nfb, f"{linha_nf[0] or ''} · {linha_nf[1] or ''}/{linha_nf[2] or ''} · "
                                   f"{linha_nf[3][8:10]}/{linha_nf[3][5:7]}", f"bu_{nfb}", None, sit)
        else:
            if len(achados) > 1:
                st.caption(f"{len(achados)} romaneios com esse número (o mais novo primeiro; cancelados no fim).")
            escolhido = achados[0] if len(achados) == 1 else st.selectbox(
                "Romaneio", achados, format_func=lambda i: f"nº {i}", key="sai_busca_rom")
            mostrar_ficha(escolhido)

# 24/11 (usuário): mesmo filtro das outras páginas (começa no mês; Hoje e Todos)
from utils.periodo import filtro_periodo  # noqa: E402
desde, ate = filtro_periodo("saidas", primeira=date(2026, 11, 1), rotulos=("Romaneios de", "até"))
f1, f2, f3 = st.columns(3)
# 30/11 (usuário): abre só com os pendentes; transportadora sai da lista com a saída, nosso carro com o retorno
situacao = f1.radio("Situação", ["pendentes", "concluídos", "todos"], horizontal=True, key="sai_situacao",
                    help="Pendente: aguardando saída, ou nosso carro que saiu e ainda não voltou. Concluído: "
                         "transportadora/Correios com a saída registrada (entregue à transportadora) e nosso carro "
                         "com o retorno registrado.")
# 27/11 (usuário): só nosso carro ou só transportadoras, e ver em lista
tipo = f2.radio("Tipo", ["todos", "nosso carro", "transportadoras"], horizontal=True, key="sai_tipo")
ver = f3.radio("Mostrar", ["lista", "cartões"], horizontal=True, key="sai_ver",
               help="Lista: uma linha por romaneio; clique na linha para abrir as ações (saída, retorno, canhotos).")
with romaneio.conectar() as cc:
    lista = romaneio.romaneios_para_saida(
        cc, desde, ate, {"todos": "todos", "pendentes": "pendentes", "concluídos": "concluidos"}[situacao])
if tipo != "todos" and not lista.empty:
    nc = lista["transportadora"].map(romaneio.eh_nosso_carro)
    lista = lista[nc if tipo == "nosso carro" else ~nc].reset_index(drop=True)

# 27/11: sem romaneio no período a página continua (a seção das notas sem romaneio fica embaixo)
if lista.empty:
    st.success(("Nada pendente" if situacao == "pendentes" else "Nenhum romaneio") + " nesse período"
               + ("" if tipo == "todos" else f" ({tipo})") + ".")
else:
    faltam = lista[lista["saiu_em"].isna()]
    rodando = lista[lista["saiu_em"].notna() & lista["retornou_em"].isna()
                    & lista["transportadora"].map(romaneio.eh_nosso_carro)]
    st.caption(f"{len(faltam)} aguardando saída · {len(rodando)} nosso carro na rua (falta o retorno)"
               + ("" if situacao == "pendentes" else f" · {len(lista) - len(faltam) - len(rodando)} concluídos"))
# 11/12 (usuário): confirmação da saída gravada (a linha some/fecha; sem isto parecia que o botão não funcionou)
_aviso_saida = st.session_state.pop("sai_aviso", None)
if _aviso_saida:
    st.success(_aviso_saida)
    st.toast(_aviso_saida)

# 13/11 (velocidade): cada romaneio roda sozinho (fragmento). Abrir canhotos ou
# marcar uma NF de um romaneio não refaz a página toda. Gravou algo: a página
# inteira atualiza (st.rerun), porque a contagem e a lista mudam.
@st.fragment
def cartao(r):
    saiu = isinstance(r.saiu_em, str)
    with st.container(border=True):
        c1, c2, c3 = st.columns([3, 2, 2])
        c1.markdown(f"**{r.transportadora}**" + (f" · ordem {r.codigo}" if isinstance(r.codigo, str) and r.codigo else "")
                    + (" · :orange-badge[romaneio de teste]" if r.destino == "teste" else "")
                    + f"  \nRomaneio nº {r.id} de {r.dia[8:10]}/{r.dia[5:7]} · {r.notas} NF · "
                      f"{r.total_volumes} volumes")
        with romaneio.conectar() as cc:                   # 26/11 (usuário): motorista também na lista
            mot, vei = romaneio.motorista_e_veiculo(cc, r.id)
        c1.caption(f"NFs: {r.nfs or '—'}" + (f" · Motorista: {mot}" if mot else "") + (f" · {vei}" if vei else ""))
        if c1.button("📄 Ver romaneio", key=f"ver_{r.id}", help="Abre o romaneio: notas, pedidos, motorista e canhotos."):
            ficha_em_janela(r.id)
        if saiu:
            quando = datetime.fromisoformat(r.saiu_em)
            c2.success(f"Saiu {quando:%d/%m %H:%M}  \npor {r.registrado_por}")
            if pode_registrar and c3.button("Desfazer", key=f"desf_{r.id}",
                                            help="Registrou errado? A linha fica guardada como desfeita."):
                with romaneio.conectar() as cc:
                    romaneio.desfazer_saida(cc, r.id, quem)
                st.rerun()
            if r.transportadora == romaneio.NOSSO_CARRO:      # 13/11: hora em que o carro voltou
                if isinstance(r.retornou_em, str):
                    volta = datetime.fromisoformat(r.retornou_em)
                    c2.info(f"Voltou {volta:%d/%m %H:%M}")
                    if pode_canhoto and c3.button("Desfazer retorno", key=f"drt_{r.id}"):
                        with romaneio.conectar() as cc:
                            romaneio.desfazer_retorno(cc, r.id, quem)
                        st.rerun()
                elif pode_canhoto:
                    with c3.popover("🔙 Registrar retorno", width="stretch"):
                        dia_v = st.date_input("Dia do retorno", date.today(),
                                              min_value=quando.date(), max_value=date.today(),
                                              format="DD/MM/YYYY", key=f"dv_{r.id}")
                        hora_v = st.time_input("Hora do retorno", datetime.now().time().replace(second=0, microsecond=0),
                                               key=f"hv_{r.id}", step=300)
                        with romaneio.conectar() as cc:
                            notas_rom = romaneio.notas_do_romaneio(cc, r.id)
                        entregaveis = [int(n) for n in notas_rom.loc[notas_rom["nao_entregue_em"].isna(), "nf"]]
                        voltaram = st.multiselect("Alguma NF voltou sem entregar?", entregaveis, key=f"vne_{r.id}",
                                                  help="Fica livre para o próximo romaneio (o mesmo da página "
                                                       "Romaneio de entrega).")
                        motivo_v = st.text_input("Motivo", key=f"mne_{r.id}", disabled=not voltaram,
                                                 placeholder="Ex.: cliente fechado, endereço não encontrado")
                        if st.button("Voltou", key=f"volt_{r.id}", type="primary"):
                            try:
                                with romaneio.conectar() as cc:
                                    romaneio.registrar_retorno(cc, r.id, datetime.combine(dia_v, hora_v), quem)
                                    if voltaram:
                                        romaneio.marcar_nao_entregue(cc, r.id, voltaram, motivo_v)
                                st.rerun()
                            except ValueError as erro:
                                st.error(str(erro))
            if pode_canhoto and r.transportadora == romaneio.CORREIOS:   # 13/11: rastreio depois da postagem
                with romaneio.conectar() as cc:
                    codigos = romaneio.rastreios(cc)
                    notas_c = romaneio.notas_do_romaneio(cc, r.id)
                nfs_c = [int(n) for n in notas_c["nf"]]
                com_cod = [n for n in nfs_c if n in codigos]
                with c1.expander(f"Rastreio dos Correios ({len(com_cod)} de {len(nfs_c)})", key=f"exp_sai_rastreio_{r.id}", on_change="rerun"):
                    for n in nfs_c:
                        if n in codigos:
                            st.markdown(f"NF {n}: `{codigos[n]}`")
                    nf_r = st.selectbox("NF", nfs_c, key=f"rnf_{r.id}",
                                        format_func=lambda n: f"{n}" + (f" ({codigos[n]})" if n in codigos else ""))
                    cod = st.text_input("Código de rastreio", key=f"rcod_{r.id}", max_chars=20,
                                        placeholder="AA123456789BR")
                    if cod and not romaneio.rastreio_valido(cod):
                        st.warning("Fora do padrão dos Correios (AA123456789BR). Confira antes de salvar.")
                    if st.button("Salvar rastreio", key=f"rsv_{r.id}", disabled=not cod):
                        with romaneio.conectar() as cc:
                            romaneio.registrar_rastreio(cc, nf_r, cod, quem)
                        st.rerun()
            if pode_canhoto:                                   # 13/11: não entregues também aqui
                with romaneio.conectar() as cc:
                    notas_rom = romaneio.notas_do_romaneio(cc, r.id)
                voltou = notas_rom[notas_rom["nao_entregue_em"].notna()]
                pendente = [int(n) for n in notas_rom.loc[notas_rom["nao_entregue_em"].isna(), "nf"]]
                rot_ne = "Não entregues" + (f" ({len(voltou)}: {', '.join(str(int(n)) for n in voltou['nf'])})"
                                            if not voltou.empty else "")
                with c1.expander(rot_ne, key=f"exp_sai_nao_entregues_{r.id}", on_change="rerun"):
                    st.caption("A NF marcada volta para a lista do próximo romaneio. Vale também na página "
                               "Romaneio de entrega (é o mesmo registro).")
                    sel_ne = st.multiselect("NFs que voltaram", pendente, key=f"ne_{r.id}")
                    mot_ne = st.text_input("Motivo", key=f"nem_{r.id}",
                                           placeholder="Ex.: cliente fechado, endereço não encontrado")
                    if st.button("Marcar não entregue", key=f"neb_{r.id}", disabled=not sel_ne):
                        with romaneio.conectar() as cc:
                            romaneio.marcar_nao_entregue(cc, r.id, sel_ne, mot_ne)
                        st.rerun()
                    if not voltou.empty:
                        st.caption("Marcadas: " + " · ".join(
                            f"{int(v.nf)} ({v.motivo_nao_entregue or 'sem motivo'})" for v in voltou.itertuples()))
                        desf_ne = st.selectbox("Marcou errado? Voltar para entregue", [None] + list(voltou["nf"]),
                                               key=f"nedf_{r.id}")
                        if desf_ne and st.button("Desfazer", key=f"nedb_{r.id}"):
                            try:
                                with romaneio.conectar() as cc:
                                    romaneio.desfazer_nao_entregue(cc, r.id, desf_ne)
                                st.rerun()
                            except ValueError as erro:
                                st.error(str(erro))
                with romaneio.conectar() as cc:
                    ja = romaneio.canhotos(cc)
                    sem = romaneio.sem_canhoto(cc)
                    do_rom = romaneio.notas_do_romaneio(cc, r.id)
                nfs = [int(n) for n in do_rom.loc[do_rom["nao_entregue_em"].isna(), "nf"]]
                feitos = [n for n in nfs if n in ja]
                faltando = [n for n in nfs if n in sem and n not in ja]
                titulo = f"Canhotos assinados ({len(feitos)} de {len(nfs)})" + (
                    f" · {len(faltando)} sem canhoto" if faltando else "")
                with c1.expander(titulo, key=f"exp_sai_canhotos_{r.id}", on_change="rerun"):
                    nf_c = st.selectbox("NF", nfs, key=f"cnf_{r.id}",
                                        format_func=lambda n: f"{n}" + (" ✅ já tem" if n in ja else
                                                                       (" ⚠️ sem canhoto" if n in sem else "")))
                    foto = st.file_uploader("Foto do canhoto (JPG, PNG ou PDF)", type=["jpg", "jpeg", "png", "pdf"],
                                            key=f"cup_{r.id}")
                    if st.button("Salvar canhoto", key=f"csv_{r.id}", disabled=foto is None):
                        try:
                            with romaneio.conectar() as cc:
                                destino = romaneio.salvar_canhoto(cc, nf_c, foto.getvalue(), quem, r.id)
                            st.success(f"Salvo: {destino.name}")
                        except (ValueError, OSError) as erro:
                            st.error(str(erro))
                    st.divider()
                    st.caption("O canhoto não voltou? Marque para a análise (se a foto chegar depois, a marca sai).")
                    faltam = [n for n in nfs if n not in ja and n not in sem]
                    sel_sem = st.multiselect("NFs sem canhoto", faltam, key=f"sem_{r.id}")
                    motivo_sem = st.text_input("Motivo (opcional)", key=f"msem_{r.id}",
                                               placeholder="Ex.: cliente não assinou, motorista perdeu")
                    if st.button("Marcar sem canhoto", key=f"bsem_{r.id}", disabled=not sel_sem):
                        with romaneio.conectar() as cc:
                            romaneio.marcar_sem_canhoto(cc, sel_sem, motivo_sem, quem, r.id)
                        st.rerun()
                    if faltando:
                        desf = st.selectbox("Marcou errado? Tirar a marca", [None] + faltando, key=f"dsem_{r.id}")
                        if desf and st.button("Tirar marca", key=f"bdsem_{r.id}"):
                            with romaneio.conectar() as cc:
                                romaneio.desfazer_sem_canhoto(cc, desf)
                            st.rerun()
        else:
            c2.warning("Aguardando saída")
            if pode_registrar:
                dia_r = date.fromisoformat(r.dia)
                dia_saida = c3.date_input("Dia da saída", date.today(), min_value=min(dia_r, date.today()),
                                          max_value=date.today(), format="DD/MM/YYYY", key=f"dia_{r.id}")
                hora = c3.time_input("Hora da saída", datetime.now().time().replace(second=0, microsecond=0),
                                     key=f"hora_{r.id}", step=300)
                nc_r = romaneio.eh_nosso_carro(r.transportadora)
                if c3.button("✅ Saiu" if nc_r else "✅ Registrar saída (entregue)", key=f"saiu_{r.id}",
                             type="primary", width="stretch",
                             help=None if nc_r else "A transportadora coletou: o romaneio sai da lista de pendentes."):
                    try:
                        with romaneio.conectar() as cc:
                            romaneio.registrar_saida(cc, r.id, datetime.combine(dia_saida, hora), quem,
                                                     ip_do_cliente())
                        # 11/12 (usuário): depois de gravar, a linha escolhida fecha (a tabela guarda a POSIÇÃO
                        # da linha; o romaneio saía da lista e a mesma posição abria o romaneio seguinte)
                        st.session_state["sai_aviso"] = (f"Saída do romaneio nº {r.id} ({r.transportadora}) "
                                                         f"registrada: {dia_saida:%d/%m} {hora:%H:%M}.")
                        st.session_state["sai_tabela_n"] = st.session_state.get("sai_tabela_n", 0) + 1
                        st.rerun()
                    except ValueError as erro:
                        st.error(str(erro))

if lista.empty:
    pass
elif ver == "cartões":
    for r in lista.itertuples():
        cartao(r)
else:
    # 27/11 (usuário): uma linha por romaneio; a linha escolhida abre embaixo com as ações de sempre
    with romaneio.conectar() as cc:
        canh = romaneio.resumo_canhotos_romaneios(cc, lista["id"])
        mots = {int(r.id): romaneio.motorista_e_veiculo(cc, r.id)[0] for r in lista.itertuples()}
    tabela = pd.DataFrame({
        "Nº": lista["id"].astype(int),
        "Dia": pd.to_datetime(lista["dia"]),
        "Transportadora": [t + (f" · {c}" if romaneio.preenchido(c) else "") for t, c in zip(lista["transportadora"],
                                                                                          lista["codigo"])],
        "Motorista": [mots.get(int(i)) or "" for i in lista["id"]],
        "NFs": lista["notas"].astype(int),
        "Volumes": lista["total_volumes"].astype(int),
        "Saída": pd.to_datetime(lista["saiu_em"], errors="coerce", format="ISO8601").dt.strftime("%d/%m %H:%M").fillna(""),
        "Retorno": pd.to_datetime(lista["retornou_em"], errors="coerce", format="ISO8601").dt.strftime("%d/%m %H:%M")
                   .fillna(""),
        "Canhotos": [f"{canh.get(int(i), (0, 0))[0]} de {canh.get(int(i), (0, 0))[1]}" for i in lista["id"]],
    })
    escolha = st.dataframe(tabela, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                           # 11/12 (usuário): a chave muda quando a lista muda ou uma saída é gravada, e a seleção
                           # antiga (guardada pela posição da linha) não abre outro romaneio
                           key=f"sai_tabela_{st.session_state.get('sai_tabela_n', 0)}_"
                               f"{zlib.crc32(','.join(map(str, lista['id'])).encode()):x}", column_config={
                               "Nº": st.column_config.NumberColumn(format="%d"),
                               "Dia": st.column_config.DateColumn(format="DD/MM/YYYY")})
    linhas_sel = escolha.selection.rows if escolha and escolha.selection else []
    # 04/12 (IndexError visto pelo usuário): a seleção fica guardada; se a lista diminuiu (romaneio concluído saiu dos
    # pendentes), a linha guardada pode não existir mais. Nesse caso a seleção antiga é ignorada.
    linhas_sel = [i for i in linhas_sel if 0 <= i < len(lista)]
    if linhas_sel:
        cartao(next(lista.iloc[[linhas_sel[0]]].itertuples()))
    else:
        st.caption("Clique numa linha para registrar a saída, o retorno, não entregues e canhotos daquele romaneio.")

# 27/11 (usuário): NFs sem romaneio que precisam do canhoto (retirada, saiu sem romaneio...), uma linha por NF
if pode_canhoto:
    st.divider()
    st.subheader("Notas sem romaneio: canhoto")
    try:
        with atualizador.conectar_faturamento() as cf, romaneio.conectar() as cc:
            soltas = romaneio.nfs_sem_romaneio(cf, cc, desde, ate)
    except Exception as erro:   # banco do faturamento fora
        soltas = None
        st.warning(f"Não consegui ler as notas ({type(erro).__name__}).")
    if soltas is not None:
        if tipo != "todos" and not soltas.empty:
            nc = soltas["TRANSPORTADORA"].map(romaneio.eh_nosso_carro)
            soltas = soltas[nc if tipo == "nosso carro" else ~nc]
        pend = soltas[soltas["CANHOTO"] == "falta"].sort_values(["DATA", "NF"], ascending=False) if not soltas.empty             else soltas
        nomes = {int(n.NF): f"{int(n.NF)} · {n.DESTINATARIO[:40]} · {n.TRANSPORTADORA} · {n.DATA:%d/%m}"
                 for n in pend.itertuples()}
        st.caption(f"{len(pend)} NF(s) de {desde:%d/%m} a {ate:%d/%m} fora de romaneio e ainda sem canhoto. Escolha a NF "
                   "(ou digite o número), arraste o arquivo e clique em Salvar.")
        # uma linha só: NF · arquivo · Salvar
        c1, c2, c3 = st.columns([3, 4, 1], vertical_alignment="bottom")
        nf_sel = c1.selectbox("NF", list(nomes), index=None, placeholder="escolha ou digite a NF",
                              format_func=lambda n: nomes.get(int(n), str(n)), accept_new_options=True, key="sai_nf_solta")
        arq_solta = c2.file_uploader("Canhoto (foto ou PDF)", type=["jpg", "jpeg", "png", "pdf"], key="sai_arq_solta")
        if c3.button("Salvar", key="sai_salvar_solta", type="primary", disabled=nf_sel is None or arq_solta is None):
            try:
                if not str(nf_sel).strip().isdigit():
                    raise ValueError("Digite só o número da NF.")
                with romaneio.conectar() as cc:
                    destino = romaneio.salvar_canhoto(cc, int(str(nf_sel).strip()), arq_solta.getvalue(), quem, None)
                st.success(f"NF {nf_sel}: salvo como {destino.name}.")
            except (ValueError, OSError) as erro:
                st.error(str(erro))
        if not pend.empty:
            with st.expander(f"Ver as {len(pend)} NF(s) sem canhoto"):
                st.dataframe(pend[["NF", "DATA", "DESTINATARIO", "TRANSPORTADORA", "VOLUMES"]], hide_index=True,
                             width="stretch", column_config={"NF": st.column_config.NumberColumn(format="%d"),
                                                             "DATA": st.column_config.DateColumn("Emissão",
                                                                                                 format="DD/MM/YYYY"),
                                                             "DESTINATARIO": "Destinatário",
                                                             "TRANSPORTADORA": "Transporte", "VOLUMES": "Volumes"})

st.divider()
with st.expander("Análise de canhotos (romaneios do período escolhido)"):
    with romaneio.conectar() as cc:
        rc = romaneio.resumo_canhotos(cc, desde, ate)
    if rc.empty:
        st.caption("Nenhuma NF em romaneio no período.")
    else:
        contagem = rc["situacao"].value_counts()
        k1, k2, k3 = st.columns(3)
        k1.metric("Com canhoto", int(contagem.get("com canhoto", 0)))
        k2.metric("Sem canhoto", int(contagem.get("sem canhoto", 0)))
        k2.caption(f"{contagem.get('sem canhoto', 0) / len(rc):.0%} das {len(rc)} NFs do período")
        k3.metric("Aguardando canhoto", int(contagem.get("aguardando", 0)))
        sem_df = rc[rc["situacao"] == "sem canhoto"]
        if not sem_df.empty:
            st.dataframe(sem_df.rename(columns={"nf": "NF", "romaneio": "Romaneio", "dia": "Dia",
                                                "transportadora": "Transportadora", "motivo": "Motivo"})
                         .drop(columns="situacao"), hide_index=True, width="stretch")

