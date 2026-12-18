"""Tela: romaneio de entrega das transportadoras (Fase 1, 12/11).

Escolhe a transportadora e as notas, confere a prévia e gera o .docx no mesmo
formato do Word da logística. Primeiro uso: pasta de teste (data\\teste_romaneio).
"""
import sys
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

from cotacao import atualizador, config, registro, romaneio  # noqa: E402
from utils.acesso import ROMANEIO_TRANSPORTADORA, esta_maquina, pode_gravar  # noqa: E402
from utils.portal import pode  # noqa: E402

# Quem pode gerar (12/11): transportadoras só neste computador (alterar dados);
# nosso carro e Correios também a logística, de qualquer PC (permissão própria).
TUDO = pode_gravar(ROMANEIO_TRANSPORTADORA)   # 24/11: também de outro PC, com a permissão
LOGISTICA = pode("romaneio_nosso_carro")


def pode_gerar(transportadora):
    return TUDO or (LOGISTICA and transportadora in romaneio.DA_LOGISTICA)


def arquivos_do_romaneio(caminho, chave):
    """25/11 (usuário, sugestão da TI): baixar o romaneio em PDF para a pasta de quem usa e imprimir direto.
    O PDF é gerado uma vez (Word desta máquina) e fica ao lado do .docx; o .docx continua disponível."""
    from utils.imprimir import botao_imprimir

    docx = Path(caminho)
    try:
        with st.spinner("Preparando o PDF (alguns segundos na primeira vez)..."):
            pdf = romaneio.gerar_pdf(docx)
        dados = pdf.read_bytes()
    except Exception as erro:   # sem Word, rede fora: o .docx continua valendo
        st.warning(f"Não consegui preparar o PDF ({type(erro).__name__}: {erro}). Baixe o .docx.")
        pdf = dados = None
    b1, b2, b3 = st.columns([1, 1, 1], vertical_alignment="center")
    if dados:
        b1.download_button("⬇️ Baixar o PDF", dados, file_name=pdf.name, mime="application/pdf",
                           key=f"{chave}_pdf", type="primary",
                           help="Salva no computador de quem clicou (pasta Downloads ou a que o navegador perguntar).")
        with b2:
            botao_imprimir(dados, chave, "Imprimir")
    try:
        b3.download_button("Baixar o .docx (Word)", docx.read_bytes(), file_name=docx.name, key=f"{chave}_docx",
                           mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    except OSError:
        b3.caption("O .docx não está acessível agora (rede?).")
from utils.portal import usuario  # noqa: E402

st.set_page_config(page_title="Romaneio de entrega", page_icon="📦", layout="wide")
from utils.visual import cabecalho  # noqa: E402  (14/12: cabeçalho comum dos dois painéis)
cabecalho("Romaneio de entrega")
st.caption(
    "Escolha a transportadora e as notas: o sistema monta o romaneio no mesmo modelo do Word e guarda quais "
    "NFs foram nele. Uma NF só entra em um romaneio; para mudar, cancele e gere outro. O arquivo nunca é "
    "sobrescrito (nome repetido vira _v2)."
)

if not romaneio.MODELO.exists():
    st.error(f"Modelo do romaneio não encontrado ({romaneio.MODELO}).")
    st.stop()


@st.cache_data(ttl=3600, show_spinner=False)
def _mapa_nomes(caminho, modificado):
    """Nome da transportadora no XML -> nome curto da planilha (KRONOS, TEX...).
    13/11: relê só quando a planilha muda (data de modificação na chave)."""
    if caminho is None:
        return {}
    fretes, _ = atualizador.ler_planilha(caminho)
    with atualizador.conectar_faturamento() as cf:
        return atualizador.mapa_nomes(fretes, atualizador.ler_frete_nf(cf))


from utils.periodo import filtro_periodo  # noqa: E402   (24/11: começa no mês; Hoje e Todos)
desde, ate = filtro_periodo("romaneio", primeira=date(2026, 1, 1), rotulos=("NFs emitidas de", "até"))
c3 = st.columns([4, 1])[1]
# 18/11 (usuário: "sempre fica faltando alguma nota"): a NF só aparece depois que a importação
# do faturamento lê o XML (sozinha a cada 5 min). O botão roda a importação na hora.
if c3.button("🔄 Atualizar", width="stretch", disabled=not (TUDO or LOGISTICA),
             help="Lê agora os XMLs novos (a importação automática roda a cada 5 min)."):
    from utils.importacao import importar_agora

    with st.spinner("Lendo os XMLs novos..."):
        st.session_state["romaneio_importacao"] = importar_agora()
    st.cache_data.clear()
    st.rerun()
_imp = st.session_state.pop("romaneio_importacao", None)
if _imp:
    if _imp["situacao"] == "ok":
        n = _imp.get("notas_novas", 0)
        st.success(f"Atualizado: {n} nota(s) nova(s)." if n else "Atualizado: nenhuma nota nova desde a última leitura.")
    elif _imp["situacao"] == "em andamento":
        st.info("A importação automática está rodando agora. Espere alguns segundos e clique de novo.")
    else:
        st.warning(f"A atualização não terminou: {_imp.get('mensagem') or _imp['situacao']}")

with atualizador.conectar_faturamento() as cf, romaneio.conectar() as cc:
    _planilha, _ = config.planilha_fretes(para_ler=True)
    livres = romaneio.notas_disponiveis(
        cf, cc, desde, ate,
        _mapa_nomes(str(_planilha) if _planilha else None, _planilha.stat().st_mtime if _planilha else None))

st.subheader("Novo romaneio")
if livres.empty:
    st.info("Nenhuma NF de venda sem romaneio nesse período.")
else:
    contagem = livres["TRANSPORTADORA"].value_counts()
    opcoes = [t for t in contagem.index if TUDO or not LOGISTICA or t in romaneio.DA_LOGISTICA]
    transp = st.selectbox("Transportadora", opcoes or [romaneio.NOSSO_CARRO],
                          format_func=lambda t: f"{t} ({contagem.get(t, 0)} NF)")
    notas = livres[livres["TRANSPORTADORA"] == transp].copy()
    if transp == romaneio.CORREIOS:
        with romaneio.conectar() as cc:
            ja = romaneio.rastreios(cc)
            manuais = romaneio.nfs_por_correios(cc)
        notas["RASTREIO"] = [ja.get(int(n), "") for n in notas["NF"]]
        voltar = [int(n) for n in notas["NF"] if int(n) in manuais]
        if voltar and pode_gerar(transp):
            with st.expander("Passou para Correios por engano? Voltar para NOSSO CARRO", key="exp_rom_voltar_nc", on_change="rerun"):
                v = st.selectbox("NF", [None] + voltar, key="rom_correio_voltar")
                if v and st.button("Voltar para NOSSO CARRO"):
                    with romaneio.conectar() as cc:
                        romaneio.tirar_dos_correios(cc, v)
                    st.rerun()
    notas.insert(0, "incluir", True)
    if transp == romaneio.NOSSO_CARRO:
        notas["incluir"] = False      # sem transportadora no XML pode ser retirada ou cotação pendente
        st.caption("NOSSO CARRO = NFs sem transportadora no XML (ou carro próprio). Pode haver retirada ou "
                   "cotação pendente no meio: marque só as que vão no nosso carro.")
    if notas["CCE"].any():
        st.caption("NFs marcadas em CC-e: transportadora/volumes vieram da carta de correção.")
    conferir = notas[notas["CONFERIR_PEDIDO"]]
    if not conferir.empty:      # 13/11: valor da NF diferente do pedido; achado pelos itens
        st.caption("🔎 Pedido achado pelos itens (o valor da NF é diferente do pedido, ex.: faturamento parcial): "
                   f"NF {', '.join(str(int(n)) for n in conferir['NF'])}. Se estiver errado, corrija na coluna Pedido.")
    editado = st.data_editor(
        notas[["incluir", "NF", "DATA", "DESTINATARIO", "VOLUMES", "PEDIDO", "CONFERIR_PEDIDO"]
              + (["RASTREIO"] if transp == romaneio.CORREIOS else []) + ["FRETE", "CCE"]],
        hide_index=True, width="stretch", key=f"rom_{transp}",
        disabled=["NF", "DATA", "FRETE", "CCE", "CONFERIR_PEDIDO"],
        column_config={
            "incluir": st.column_config.CheckboxColumn("Vai?"),
            "NF": st.column_config.NumberColumn(format="%d"),
            "DATA": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
            "DESTINATARIO": st.column_config.TextColumn("Destinatário (editável)", width="medium"),
            "VOLUMES": st.column_config.NumberColumn("Caixas (editável)", format="%d", min_value=0, step=1),
            "PEDIDO": st.column_config.NumberColumn("Pedido (editável)", format="%d", min_value=1, step=1),
            "RASTREIO": st.column_config.TextColumn("Rastreio (editável)", max_chars=20,
                                                    help="Código dos Correios, ex.: AA123456789BR"),
            "FRETE": st.column_config.TextColumn("Frete (XML)", help="Modalidade do frete na NF (CIF, FOB, sem frete...)"),
            "CCE": st.column_config.CheckboxColumn("CC-e"),
            "CONFERIR_PEDIDO": st.column_config.CheckboxColumn(
                "🔎", help="Pedido achado pelos itens (valor da NF diferente do pedido): confira"),
        },
    )
    # 01/12 (usuário: NF 281170 da Kronos ia no nosso carro e não aparecia lá): a NF vai por outro transporte
    if pode_gerar(transp) and not notas.empty:
        with st.expander("A NF vai por outro transporte? Passar para outra lista (ex.: da Kronos para o Nosso Carro)"):
            st.caption("Só muda em qual romaneio a NF aparece. A NF e a planilha de fretes continuam com a "
                       "transportadora do XML/CC-e. Dá para desfazer.")
            destinos = sorted((set(contagem.index) | {romaneio.NOSSO_CARRO, romaneio.CORREIOS}
                               | set(config.TRANSPORTADORAS_ATIVAS)) - {transp})
            t1, t2 = st.columns([3, 2])
            trocar = t1.multiselect("NFs", list(notas["NF"]), key=f"rom_trocar_{transp}",
                                    format_func=lambda n: f"{n} · {notas.set_index('NF').loc[n, 'DESTINATARIO']}")
            destino_t = t2.selectbox("Vai por", destinos, key=f"rom_trocar_dest_{transp}",
                                     index=destinos.index(romaneio.NOSSO_CARRO) if romaneio.NOSSO_CARRO in destinos else 0)
            if st.button("Passar para a outra lista", disabled=not trocar, key=f"rom_trocar_btn_{transp}"):
                with romaneio.conectar() as cc:
                    romaneio.trocar_transporte(cc, trocar, destino_t, (usuario() or {}).get("login", ""))
                st.session_state["rom_msg"] = (f"NF {', '.join(map(str, trocar))} agora na lista {destino_t}.", None)
                st.rerun()
        with romaneio.conectar() as cc:
            trocadas = romaneio.transporte_trocado(cc)
        aqui = [int(n) for n in notas["NF"] if trocadas.get(int(n)) == transp]
        if aqui:
            with st.expander(f"Passadas para {transp} à mão ({len(aqui)}): voltar para o transporte do XML", key="exp_rom_trocadas", on_change="rerun"):
                volta = st.selectbox("NF", [None] + aqui, key=f"rom_trocar_volta_{transp}")
                if volta and st.button("Voltar para o transporte do XML", key=f"rom_trocar_volta_btn_{transp}"):
                    with romaneio.conectar() as cc:
                        romaneio.desfazer_troca_de_transporte(cc, volta)
                    st.rerun()
    if transp == romaneio.NOSSO_CARRO and pode_gerar(transp):
        with st.expander("Cliente retira aqui? Tirar a NF da lista (não vai em romaneio)", key="exp_rom_retira", on_change="rerun"):
            retirar = st.multiselect("NFs retiradas aqui", list(notas["NF"]), key="rom_retirar",
                                     format_func=lambda n: f"{n} · {notas.set_index('NF').loc[n, 'DESTINATARIO']}")
            if st.button("Marcar como retirada", disabled=not retirar):
                with romaneio.conectar() as cc:
                    romaneio.marcar_retirada(cc, retirar)
                st.rerun()
        with st.expander("Vai pelos Correios? Passar a NF para CORREIOS", key="exp_rom_correios", on_change="rerun"):
            st.caption("Para NF sem transportadora no XML que vai pelos Correios: ela sai daqui e aparece na "
                       "opção CORREIOS, com o campo de rastreio.")
            correio = st.multiselect("NFs que vão pelos Correios", list(notas["NF"]), key="rom_correio",
                                     format_func=lambda n: f"{n} · {notas.set_index('NF').loc[n, 'DESTINATARIO']}")
            if st.button("Passar para CORREIOS", disabled=not correio):
                with romaneio.conectar() as cc:
                    romaneio.mandar_pelos_correios(cc, correio, (usuario() or {}).get("login", ""))
                st.rerun()
    sel = editado[editado["incluir"]]
    c1, c2, c3 = st.columns([1, 1, 2])
    dia = c1.date_input("Data do romaneio", date.today(), format="DD/MM/YYYY")
    codigo = c2.text_input(
        "Nº da ordem de coleta", "", max_chars=30,
        disabled=transp in romaneio.SEM_ORDEM_DE_COLETA,
        help="Kronos manda por e-mail, TEX pelo WhatsApp (ex.: ARU 099997). Em branco, sai a linha para "
             "escrever à mão. Gaivota e nosso carro não usam.")
    c3.metric("Total", f"{int(sel['VOLUMES'].fillna(0).sum())} volumes em {len(sel)} NF(s)")
    encurtados = [(n.DESTINATARIO, romaneio.nome_que_cabe(n._asdict())) for n in sel.itertuples()]
    encurtados = [(a, b) for a, b in encurtados if " ".join(str(a).split()) != b]
    if encurtados:
        st.caption("Para cada nota caber em uma linha, sai assim: "
                   + " · ".join(f"{a} → **{b}**" for a, b in encurtados))
    sem_pedido = sel[sel["PEDIDO"].isna()]
    if not sem_pedido.empty:
        st.warning(f"Sem pedido: NF {', '.join(str(int(n)) for n in sem_pedido['NF'])}. Digite na coluna Pedido "
                   "ou o romaneio sai com o pedido em branco.")
    veiculo_id = motorista_id = None
    if transp == romaneio.NOSSO_CARRO:
        with romaneio.conectar() as cc:
            veiculos = romaneio.listar_cadastro(cc, "veiculos", so_ativos=True)
            motoristas = romaneio.listar_cadastro(cc, "motoristas", so_ativos=True)
        m1, m2, m3 = st.columns(3)
        veiculo_id = m1.selectbox("Veículo", [None] + list(veiculos["id"]),
                                  format_func=lambda i: "escolha..." if i is None else
                                  " · ".join(x for x in veiculos.set_index("id").loc[i, ["nome", "placa"]] if x))
        motorista_id = m2.selectbox("Motorista", [None] + list(motoristas["id"]),
                                    format_func=lambda i: "escolha..." if i is None else
                                    motoristas.set_index("id").loc[i, "nome"])
        cpf = m3.text_input("CPF (opcional)", max_chars=14, help="Vai só no documento; não fica guardado.")
        v = veiculos.set_index("id").loc[veiculo_id] if veiculo_id is not None else None
        placa = "" if v is None else romaneio.texto_veiculo(v["nome"], v["placa"])   # sai em "Veículo:" (25/11)
        motorista = "" if motorista_id is None else motoristas.set_index("id").loc[motorista_id, "nome"]
        st.caption("Veículo ou motorista novo? Cadastre em \"Veículos e motoristas\", no fim da página.")
    else:
        with st.expander("Placa, motorista e CPF (opcional)", key="exp_rom_placa", on_change="rerun"):
            st.caption("Dados pessoais do motorista da transportadora: vão só no documento e NÃO ficam guardados "
                       "no sistema. Em branco, o romaneio sai com a linha para preencher à mão.")
            m1, m2, m3 = st.columns(3)
            placa = m1.text_input("Placa", max_chars=10)
            motorista = "" if transp in romaneio.NOSSO_CARRO_ATE_A_TRANSPORTADORA else m2.text_input("Motorista", max_chars=60)
            cpf = m3.text_input("CPF", max_chars=14)
            if transp in romaneio.NOSSO_CARRO_ATE_A_TRANSPORTADORA:
                m2.caption("Gaivota: o nosso carro leva, o rodapé sai com \"Responsável pela coleta\".")

    if transp == romaneio.CORREIOS and "RASTREIO" in sel:
        invalidos = [f"{int(n.NF)} ({n.RASTREIO})" for n in sel.itertuples()
                     if isinstance(n.RASTREIO, str) and n.RASTREIO.strip() and not romaneio.rastreio_valido(n.RASTREIO)]
        if invalidos:
            st.warning("Rastreio fora do padrão dos Correios (AA123456789BR): " + ", ".join(invalidos))
    if not pode_gerar(transp):
        st.info("Somente consulta: o romaneio é gerado no computador do faturamento.")
    else:
        destino_op = st.radio("Salvar em", ["Pasta de teste (data\\teste_romaneio)",
                                            "Pasta da rede ROMANEIO DE ENTREGA"], horizontal=True,
                              index=1)  # 18/11 (usuário): padrão = pasta da rede
        pasta = romaneio.PASTA_TESTE if destino_op.startswith("Pasta de teste") else romaneio.pasta_rede()
        arquivo = romaneio.nome_arquivo(pasta, transp, dia)
        st.caption(f"Arquivo: {arquivo}")
        if st.button(f"Gerar romaneio {transp} com {len(sel)} NF(s)", type="primary", disabled=sel.empty):
            try:
                if not pasta.exists() and not destino_op.startswith("Pasta de teste"):
                    raise FileNotFoundError(f"Pasta da rede inacessível: {pasta}")
                romaneio.gerar_docx(romaneio.MODELO, arquivo, transp, codigo.strip(), dia, sel,
                                    placa.strip().upper(), motorista.strip().upper(), cpf.strip())
                with romaneio.conectar() as cc:
                    if "RASTREIO" in sel:
                        for n in sel.itertuples():
                            romaneio.registrar_rastreio(cc, n.NF, n.RASTREIO, (usuario() or {}).get("login", ""))
                    for n in sel.itertuples():   # pedido digitado aqui vale também no Atualizar planilha
                        if pd.notna(n.PEDIDO) and int(n.PEDIDO) != (notas.set_index("NF").loc[n.NF, "PEDIDO"]
                                                                   if pd.notna(notas.set_index("NF").loc[n.NF, "PEDIDO"]) else None):
                            registro.vincular_pedido(cc, int(n.NF), int(n.PEDIDO))
                    rid = romaneio.registrar(cc, transp, codigo.strip(), dia, arquivo,
                                             "teste" if destino_op.startswith("Pasta de teste") else "rede",
                                             sel, (usuario() or {}).get("login", ""),
                                             veiculo_id=None if veiculo_id is None else int(veiculo_id),
                                             motorista_id=None if motorista_id is None else int(motorista_id))
                st.session_state["rom_msg"] = (f"Romaneio nº {rid} gerado: {arquivo}", str(arquivo))
                st.rerun()
            except Exception as erro:
                st.error(f"Não gerado: {type(erro).__name__}: {erro}")

if st.session_state.get("rom_msg"):
    texto, caminho = st.session_state["rom_msg"]
    st.success(texto)
    if caminho:                     # 01/12: aviso sem documento (troca de lista, tirar a última NF)
        arquivos_do_romaneio(caminho, "rom_novo")
    if st.button("Fechar este aviso", key="rom_msg_fechar"):
        st.session_state.pop("rom_msg", None)
        st.rerun()

st.divider()
st.subheader("Romaneios gerados")
with romaneio.conectar() as cc:
    lista = romaneio.listar(cc)
if not TUDO:   # logística: só os romaneios dela (nosso carro e Correios)
    lista = lista[lista["transportadora"].isin(romaneio.DA_LOGISTICA)].reset_index(drop=True)
if lista.empty:
    st.caption("Nenhum ainda.")
else:
    # 18/11: pandas 3 lê o vazio do banco como NaN (e NaN é "verdadeiro"), então "if c" marcava todos como
    # cancelados assim que existiu o 1º cancelado, e os quadros de incluir/cancelar sumiam.
    lista["situação"] = lista["cancelado_em"].map(lambda c: "cancelado" if romaneio.preenchido(c) else "ativo")
    caminhos = dict(zip(lista["id"].astype(int), lista["arquivo"]))
    lista["arquivo"] = lista["arquivo"].map(lambda a: Path(a).name)
    st.dataframe(lista[["id", "dia", "transportadora", "codigo", "notas", "total_volumes", "nfs",
                        "nao_entregues", "destino", "arquivo", "criado_por", "situação", "motivo_cancelamento"]],
                 hide_index=True, width="stretch",
                 column_config={"nao_entregues": "Não entregues (voltaram)"})
    ativos = lista[lista["situação"] == "ativo"]
    if not TUDO:
        ativos = ativos[ativos["transportadora"].isin(romaneio.DA_LOGISTICA)]
    # 25/11: exportar para Excel (relatório; a cópia diária na rede é gravada pela importação do analise_faturamento)
    if st.button("Preparar o Excel dos romaneios", key="rom_exportar"):
        try:
            with romaneio.conectar() as cc, atualizador.conectar_faturamento() as cf:
                st.session_state["rom_xlsx"] = romaneio.planilha_excel(cc, cf, None if TUDO else romaneio.DA_LOGISTICA)
        except Exception:   # banco do faturamento fora: sai sem o destinatário
            with romaneio.conectar() as cc:
                st.session_state["rom_xlsx"] = romaneio.planilha_excel(cc, None, None if TUDO else romaneio.DA_LOGISTICA)
    if st.session_state.get("rom_xlsx"):
        st.download_button("⬇️ Baixar o Excel dos romaneios", st.session_state["rom_xlsx"], type="primary",
                           key="rom_baixar_xlsx", file_name=f"Relatorio Romaneios {datetime.now():%d-%m-%Y}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           help="Todos os romaneios (inclusive cancelados) e as notas de cada um.")
    # 25/11: baixar (PDF ou .docx) e imprimir qualquer romaneio da lista, de qualquer PC
    with st.expander("Baixar ou imprimir um romaneio (PDF)", expanded=True, key="exp_rom_baixar", on_change="rerun"):
        opcoes = list(ativos["id"]) or list(lista["id"])
        rid_arq = st.selectbox("Romaneio", opcoes, key="rom_arq", index=None, placeholder="escolha o romaneio",
                               format_func=lambda i: f"nº {i} · {lista.set_index('id').loc[i, 'transportadora']} · "
                                                     f"{lista.set_index('id').loc[i, 'dia']} · "
                                                     f"{lista.set_index('id').loc[i, 'notas']} NF")
        if rid_arq is not None:
            arquivos_do_romaneio(caminhos[int(rid_arq)], f"rom_arq_{rid_arq}")
    if (TUDO or LOGISTICA) and not ativos.empty:
        with st.expander("Notas não entregues (a carga voltou): liberar para o próximo romaneio", key="exp_rom_nao_entregues", on_change="rerun"):
            st.caption("O romaneio continua valendo para as outras notas. As marcadas aparecem de novo na "
                       "lista do Novo romaneio.")
            rid_ne = st.selectbox("Romaneio ", list(ativos["id"]), key="rom_ne",
                                  format_func=lambda i: f"nº {i} · {ativos.set_index('id').loc[i, 'transportadora']} "
                                                        f"· {ativos.set_index('id').loc[i, 'dia']}")
            with romaneio.conectar() as cc:
                do_rom = romaneio.notas_do_romaneio(cc, rid_ne)
            pendentes = do_rom[do_rom["nao_entregue_em"].isna()]
            voltaram = do_rom[do_rom["nao_entregue_em"].notna()]
            escolha = st.multiselect("Notas que voltaram", list(pendentes["nf"]), key="rom_ne_nfs")
            motivo_ne = st.text_input("Motivo (opcional)", key="rom_ne_motivo",
                                      placeholder="Ex.: cliente fechado, endereço não encontrado")
            if st.button("Marcar como não entregues", disabled=not escolha):
                with romaneio.conectar() as cc:
                    romaneio.marcar_nao_entregue(cc, rid_ne, escolha, motivo_ne)
                st.rerun()
            if not voltaram.empty:
                st.caption("Já marcadas neste romaneio: " + ", ".join(
                    f"{int(r.nf)} ({r.motivo_nao_entregue or 'sem motivo'})" for r in voltaram.itertuples()))
                desfazer = st.selectbox("Marquei errado: desfazer a NF", [None] + list(voltaram["nf"]),
                                        key="rom_ne_desf")
                if desfazer and st.button("Desfazer"):
                    try:
                        with romaneio.conectar() as cc:
                            romaneio.desfazer_nao_entregue(cc, rid_ne, desfazer)
                        st.rerun()
                    except ValueError as erro:
                        st.error(str(erro))
        # 17/11 (usuário): incluir notas num romaneio já gerado, antes da saída
        with romaneio.conectar() as cc:
            sem_saida = set(romaneio.romaneios_para_saida(cc, situacao="aguardando")["id"].astype(int))
        abertos = ativos[ativos["id"].astype(int).isin(sem_saida)
                         & ativos["transportadora"].map(pode_gerar)]
        with st.expander("Incluir notas em um romaneio já gerado (antes da saída)"):
            if abertos.empty:
                st.caption("Nenhum romaneio ativo aguardando saída.")
            else:
                st.caption("O documento sai de novo com todas as notas, como nova versão (_v2) na mesma pasta. "
                           "O arquivo anterior fica como está. As NFs vêm da lista do período escolhido no "
                           "topo da página.")
                rid_inc = st.selectbox("Romaneio  ", list(abertos["id"]), key="rom_inc",
                                       format_func=lambda i: f"nº {i} · {abertos.set_index('id').loc[i, 'transportadora']}"
                                                             f" · {abertos.set_index('id').loc[i, 'dia']} · "
                                                             f"{abertos.set_index('id').loc[i, 'notas']} NF")
                transp_inc = abertos.set_index("id").loc[rid_inc, "transportadora"]
                livres_inc = livres[livres["TRANSPORTADORA"] == transp_inc] if not livres.empty else livres
                if livres_inc.empty:
                    st.info(f"Nenhuma NF de {transp_inc} livre no período escolhido no topo da página.")
                else:
                    nfs_inc = st.multiselect(
                        "NFs para incluir", list(livres_inc["NF"]), key="rom_inc_nfs",
                        format_func=lambda n: f"{n} · {livres_inc.set_index('NF').loc[n, 'DESTINATARIO']} · "
                                              f"{livres_inc.set_index('NF').loc[n, 'VOLUMES']} cx")
                    placa_i = motorista_i = cpf_i = ""
                    codigo_i = None
                    if transp_inc not in romaneio.SEM_ORDEM_DE_COLETA:
                        # 01/12 (usuário): o nº da ordem de coleta (cotação da transportadora) também ao incluir notas
                        atual = abertos.set_index("id").loc[rid_inc, "codigo"]
                        atual = atual if romaneio.preenchido(atual) else ""
                        codigo_i = st.text_input(
                            "Nº da ordem de coleta / cotação", atual, max_chars=30, key=f"rom_inc_cod_{rid_inc}",
                            help="Já vem com o número guardado no romaneio. Trocou ou chegou agora (Kronos por e-mail, "
                                 "TEX pelo WhatsApp)? Digite aqui: o romaneio passa a guardar o novo e o documento sai "
                                 "com ele. Em branco, fica o que já estava.")
                    if transp_inc != romaneio.NOSSO_CARRO:
                        st.caption("Placa, motorista e CPF da transportadora não ficam guardados: digite de novo "
                                   "se quiser no documento (em branco sai a linha para preencher à mão).")
                        i1, i2, i3 = st.columns(3)
                        placa_i = i1.text_input("Placa", max_chars=10, key="rom_inc_placa")
                        motorista_i = i2.text_input("Motorista", max_chars=60, key="rom_inc_mot")
                        cpf_i = i3.text_input("CPF", max_chars=14, key="rom_inc_cpf")
                    if st.button("Incluir e gerar a nova versão do documento", type="primary",
                                 disabled=not nfs_inc, key="rom_inc_btn"):
                        try:
                            novas = livres_inc[livres_inc["NF"].isin(nfs_inc)]
                            with atualizador.conectar_faturamento() as cf, romaneio.conectar() as cc:
                                novo = romaneio.incluir_notas(cc, cf, rid_inc, novas,
                                                              (usuario() or {}).get("login", ""),
                                                              placa_i, motorista_i, cpf_i, codigo=codigo_i)
                            st.session_state["rom_msg"] = (
                                f"Romaneio nº {rid_inc}: {len(nfs_inc)} NF(s) incluída(s). Documento novo: {novo}",
                                str(novo))
                            st.rerun()
                        except Exception as erro:
                            st.error(f"Não incluído: {type(erro).__name__}: {erro}")
        # 01/12 (usuário): tirar NF de um romaneio sem ser "não entregue" (ex.: não coube no caminhão), antes da saída
        with st.expander("Tirar notas de um romaneio já gerado (antes da saída): voltam a ficar disponíveis"):
            if abertos.empty:
                st.caption("Nenhum romaneio ativo aguardando saída.")
            else:
                st.caption("A NF sai do romaneio e volta para a lista de disponíveis (não conta como \"não entregue\"; "
                           "serve também para NF marcada \"não entregue\" por engano). O documento sai de novo sem "
                           "ela, como nova versão (_v2); o anterior fica. Depois da saída, use \"não entregue\".")
                rid_t = st.selectbox("Romaneio   ", list(abertos["id"]), key="rom_tirar",
                                     format_func=lambda i: f"nº {i} · {abertos.set_index('id').loc[i, 'transportadora']}"
                                                           f" · {abertos.set_index('id').loc[i, 'dia']}")
                with romaneio.conectar() as cc:
                    do_rom = romaneio.notas_do_romaneio(cc, rid_t)
                nfs_t = st.multiselect(
                    "NFs para tirar", list(do_rom["nf"].astype(int)), key=f"rom_tirar_nfs_{rid_t}",
                    format_func=lambda n: f"{n}" + (" (marcada não entregue)" if pd.notna(
                        do_rom.set_index("nf").loc[n, "nao_entregue_em"]) else ""))
                motivo_t = st.text_input("Motivo (opcional)", key=f"rom_tirar_mot_{rid_t}",
                                         placeholder="Ex.: não coube no caminhão, vai no nosso carro")
                if st.button("Tirar do romaneio", type="primary", disabled=not nfs_t, key="rom_tirar_btn"):
                    try:
                        with atualizador.conectar_faturamento() as cf, romaneio.conectar() as cc:
                            novo_t = romaneio.tirar_do_romaneio(cc, cf, rid_t, nfs_t, (usuario() or {}).get("login", ""),
                                                                motivo_t)
                        st.session_state["rom_msg"] = (
                            f"Romaneio nº {rid_t}: NF {', '.join(map(str, nfs_t))} tirada(s), disponíveis de novo."
                            + (f" Documento novo: {novo_t}" if novo_t else " Não sobrou nota: cancele o romaneio."),
                            str(novo_t) if novo_t else None)
                        st.rerun()
                    except Exception as erro:
                        st.error(f"Não tirado: {type(erro).__name__}: {erro}")
        with st.expander("Cancelar um romaneio (as NFs voltam a ficar livres; o arquivo não é apagado)", key="exp_rom_cancelar", on_change="rerun"):
            rid = st.selectbox("Romaneio", list(ativos["id"]),
                               format_func=lambda i: f"nº {i} · {ativos.set_index('id').loc[i, 'transportadora']} "
                                                     f"· {ativos.set_index('id').loc[i, 'dia']}")
            motivo = st.text_input("Motivo")
            if st.button("Cancelar romaneio"):
                try:
                    with romaneio.conectar() as cc:
                        romaneio.cancelar(cc, rid, motivo)
                    st.rerun()
                except ValueError as erro:
                    st.error(str(erro))

st.divider()
with st.expander("Veículos e motoristas (nosso carro)"):
    st.caption("Para tirar alguém da lista, desmarque \"Ativo\" (nada é apagado). Linha nova: preencha no fim "
               "da tabela.")
    with romaneio.conectar() as cc:
        cad_v = romaneio.listar_cadastro(cc, "veiculos")
        cad_m = romaneio.listar_cadastro(cc, "motoristas")
    pode = TUDO or LOGISTICA
    col_v, col_m = st.columns([3, 2])
    ed_v = col_v.data_editor(
        cad_v[["id", "nome", "placa", "modelo", "ativo"]].astype({"ativo": bool}), key="cad_veiculos",
        hide_index=True, width="stretch", num_rows="dynamic" if pode else "fixed", disabled=not pode,
        column_config={"id": None, "nome": "Veículo", "placa": "Placa", "modelo": "Modelo",
                       "ativo": st.column_config.CheckboxColumn("Ativo", default=True)})
    ed_m = col_m.data_editor(
        cad_m[["id", "nome", "ativo"]].astype({"ativo": bool}), key="cad_motoristas",
        hide_index=True, width="stretch", num_rows="dynamic" if pode else "fixed", disabled=not pode,
        column_config={"id": None, "nome": "Motorista",
                       "ativo": st.column_config.CheckboxColumn("Ativo", default=True)})
    if pode and st.button("Salvar veículos e motoristas"):
        with romaneio.conectar() as cc:
            nv, av = romaneio.salvar_cadastro(cc, "veiculos", ed_v.to_dict("records"))
            nm, am = romaneio.salvar_cadastro(cc, "motoristas", ed_m.to_dict("records"))
        st.success(f"Salvo: {nv + nm} novo(s), {av + am} alterado(s). Linha apagada na tabela não apaga nada: "
                   "use \"Ativo\".")
    if pode:
        with romaneio.conectar() as cc:
            retiradas = pd.read_sql_query("SELECT nf, marcada_em FROM nfs_retiradas WHERE desfeita_em IS NULL "
                                          "ORDER BY marcada_em DESC LIMIT 30", cc)
        if not retiradas.empty:
            st.markdown("**NFs marcadas como retirada** (fora dos romaneios)")
            desf = st.selectbox("Marcou errado? Voltar a NF para a lista", [None] + list(retiradas["nf"]),
                                key="rom_desf_ret")
            if desf and st.button("Voltar para a lista"):
                with romaneio.conectar() as cc:
                    romaneio.desfazer_retirada(cc, desf)
                st.rerun()

