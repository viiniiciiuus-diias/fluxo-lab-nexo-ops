"""Tela: prévia e gravação das linhas novas na FRETES MENSAIS (Etapa 4, Fase 3)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import date, timedelta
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

from cotacao import atualizador, config, registro  # noqa: E402
from utils.acesso import ATUALIZAR_PLANILHA, esta_maquina, pode_gravar  # noqa: E402
PODE = pode_gravar(ATUALIZAR_PLANILHA)   # 24/11: também de outro PC, com a permissão

st.set_page_config(page_title="Atualizar planilha", page_icon="🧾", layout="wide")
from utils.visual import cabecalho  # noqa: E402  (14/12: cabeçalho comum dos dois painéis)
cabecalho("Atualizar planilha", "Linhas novas da planilha FRETES MENSAIS")
st.caption(
    "Monta as linhas novas das abas Fretes (NFs de venda com transportadora terceira que ainda não estão "
    "na planilha) e historico_cotacoes (cotações fechadas, só quem respondeu). Confira, ajuste o valor do "
    "frete se precisar e grave. A gravação usa o próprio Excel e faz backup antes. Só acrescenta linhas, com "
    "duas exceções, que você confirma uma a uma: a transportadora de NF já lançada que foi trocada por carta de "
    "correção (seção \"Correções\") e a linha de NF que foi cancelada depois de lançada (seção \"NFs canceladas\")."
)

caminho, origem = config.planilha_fretes()
if caminho is None:
    st.error("Planilha FRETES MENSAIS não encontrada.")
    st.stop()
na_rede = origem not in ("cópia local",)
if not na_rede:
    st.warning("Pasta da rede inacessível: a prévia usa a cópia automática e a gravação fica bloqueada.")

@st.cache_data(show_spinner="Lendo a planilha...", max_entries=3)
def _ler_planilha(caminho, modificado):
    """13/11 (velocidade): a planilha levava 0,8 s e era relida a cada clique. Só
    relê quando o arquivo muda (a data de modificação faz parte da chave)."""
    return atualizador.ler_planilha(caminho)


fretes, hist = _ler_planilha(str(caminho), Path(caminho).stat().st_mtime)
ultima = pd.to_datetime(fretes["DATA"], errors="coerce").max()
padrao_desde = (ultima.date() if pd.notna(ultima) else date.today()) - timedelta(days=7)
# 24/11 (usuário): mesmo filtro das outras páginas (começa no mês; Hoje e Todos). As NFs já lançadas na aba
# Fretes nunca voltam para a prévia, então o mês inteiro não repete nada.
from utils.periodo import filtro_periodo  # noqa: E402
desde, ate = filtro_periodo("planilha", primeira=date(2026, 1, 1), rotulos=("NFs emitidas de", "até"))
st.caption(f"Última data na aba Fretes: {ultima:%d/%m/%Y}. Planilha lida de: {origem}.")

with atualizador.conectar_faturamento() as cf, registro.conectar() as cc:
    lf, lh, divergencias = atualizador.montar_previa(fretes, hist, cf, cc, desde=desde, ate=ate)
    correcoes = atualizador.correcoes_por_cce(fretes, cf, cc)
    # 25/11 (usuário): NF cancelada e refaturada continuava na aba Fretes (frete em dobro)
    canceladas = atualizador.canceladas_na_planilha(fretes, cf, lf["NF"] if not lf.empty else ())
    # 14/12 (usuário): NF recusada com substituta registrada: a linha recebe o número novo (mesmo frete)
    substituidas = atualizador.substituidas_na_planilha(fretes, cf)
if not lf.empty:   # número inteiro ou vazio (antes aparecia "None" e a célula não aceitava número)
    lf["Pedido"] = pd.to_numeric(lf["Pedido"], errors="coerce").astype("Int64")

def _guardar_pedidos_digitados(nfs_da_tabela):
    """Pedido digitado na prévia (12/11): guarda o vínculo NF -> pedido no banco do
    sistema, e a prévia é refeita com a cotação desse pedido (frete sugerido)."""
    if not PODE:
        return
    mudancas = st.session_state.get("ed_fretes", {}).get("edited_rows", {})
    with registro.conectar() as cc:
        for linha, campos in mudancas.items():
            pedido = campos.get("Pedido")
            if pedido and int(linha) < len(nfs_da_tabela) and int(pedido) > 0:
                nf = int(nfs_da_tabela[int(linha)])
                if registro.vinculos_manuais(cc).get(nf) != int(pedido):
                    registro.vincular_pedido(cc, nf, int(pedido))


# ---------------------------------------------------------------- prévia: Fretes
st.subheader(f"Aba Fretes: {len(lf)} linha(s) nova(s)")
if lf.empty:
    st.success("Nenhuma NF nova com transportadora terceira no período.")
    editado_f = lf
else:
    if divergencias:
        st.warning(f"{len(divergencias)} linha(s) com aviso: confira a coluna Avisos antes de gravar.")
    editado_f = st.data_editor(
        lf[["incluir", "NF", "DATA", "Pedido", "CLIENTE", "CIDADE", "UF", "CEP", "VALOR DA NF", "QTDE VOLUME",
            "VALOR DO FRETE", "TRANSPORTADORA", "TIPO FRETE", "avisos"]],
        key="ed_fretes", hide_index=True, width="stretch",
        on_change=_guardar_pedidos_digitados, args=(list(lf["NF"]),),
        disabled=["NF", "DATA", "CLIENTE", "CIDADE", "UF", "CEP", "VALOR DA NF", "avisos"]
        + ([] if PODE else ["Pedido"]),
        column_config={
            "incluir": st.column_config.CheckboxColumn("Gravar?"),
            "NF": st.column_config.NumberColumn(format="%d"),
            "DATA": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
            "Pedido": st.column_config.NumberColumn("Pedido (editável)", format="%d", min_value=1, step=1,
                                                    help="NF sem pedido? Digite o número: a cotação dele entra na hora."),
            "CEP": st.column_config.NumberColumn(format="%d"),
            "VALOR DA NF": st.column_config.NumberColumn(format="R$ %.2f"),
            "QTDE VOLUME": st.column_config.NumberColumn(format="%d", min_value=0),
            "VALOR DO FRETE": st.column_config.NumberColumn("VALOR DO FRETE (editável)", format="R$ %.2f", min_value=0.0),
            "TRANSPORTADORA": st.column_config.TextColumn("TRANSPORTADORA (editável)"),
            "avisos": st.column_config.TextColumn("Avisos", width="large"),
        },
    )

# ---------------------------------------------------------------- prévia: historico
st.subheader(f"Aba historico_cotacoes: {len(lh)} linha(s) nova(s)")
if lh.empty:
    st.caption("Nenhuma cotação fechada que ainda não esteja na planilha (registre e escolha na página "
               "Cotacoes em aberto).")
    editado_h = lh
else:
    editado_h = st.data_editor(
        lh, key="ed_hist", hide_index=True, width="stretch",
        disabled=["NF", "Pedido", "Transportadora", "Valor Frete", "Prazo", "Escolhida"],
        column_config={"incluir": st.column_config.CheckboxColumn("Gravar?"),
                       "Pedido": st.column_config.NumberColumn(format="%d"),
                       "Valor Frete": st.column_config.NumberColumn(format="R$ %.2f")},
    )

# ---------------------------------------------------------------- correções por CC-e
st.subheader(f"Correções por carta de correção: {len(correcoes)}")
st.caption("NFs que já estão na aba Fretes, mas a carta de correção trocou a transportadora (ex.: a logística "
           "mandou por outra). Ao gravar, a coluna TRANSPORTADORA da linha é trocada. Se a transportadora que "
           "levou cobrou outro valor, preencha Novo frete. O historico_cotacoes não muda: a cotação escolhida "
           "continua a contratada.")
if correcoes.empty:
    st.success("Nenhuma NF da planilha com transportadora diferente da carta de correção.")
    editado_c = correcoes
else:
    editado_c = st.data_editor(
        correcoes, key="ed_correcoes", hide_index=True, width="stretch",
        disabled=["NF", "DATA", "CLIENTE", "de", "para", "cce_sequencia", "frete_atual", "aviso"],
        column_config={
            "incluir": st.column_config.CheckboxColumn("Corrigir?"),
            "NF": st.column_config.NumberColumn(format="%d"),
            "DATA": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
            "de": "Na planilha", "para": "Pela CC-e",
            "cce_sequencia": st.column_config.NumberColumn("Seq. CC-e", format="%d"),
            "frete_atual": st.column_config.NumberColumn("Frete na planilha", format="R$ %.2f"),
            "novo_frete": st.column_config.NumberColumn("Novo frete (opcional)", format="R$ %.2f", min_value=0.0),
            "aviso": st.column_config.TextColumn("Aviso", width="large"),
        },
    )
    if PODE:
        with st.expander("A planilha está certa e a CC-e não? Parar de propor uma correção", key="exp_ap_cce_certa", on_change="rerun"):
            ignorar = st.multiselect("NFs", list(correcoes["NF"]),
                                     format_func=lambda n: f"NF {n} → {correcoes.set_index('NF').loc[n, 'para']}")
            if st.button("Não propor mais") and ignorar:
                with registro.conectar() as cc:
                    for nf in ignorar:
                        registro.ignorar_correcao(cc, nf, correcoes.set_index("NF").loc[nf, "para"])
                st.rerun()

# ---------------------------------------------------------------- NFs canceladas já na planilha (25/11)
st.subheader(f"NFs canceladas na planilha: {len(canceladas)}")
st.caption("Linhas da aba Fretes cuja NF foi cancelada depois de lançada (por exemplo, cancelada e faturada de novo "
           "com outro número). O frete dela conta em dobro nos totais. Marque Apagar? e, ao gravar, a linha inteira "
           "sai da aba Fretes (com backup antes e registro do que foi apagado). NF nova = a primeira NF autorizada "
           "depois dela para o mesmo cliente e o mesmo valor. O historico_cotacoes não muda: ele é por pedido, não "
           "por NF.")
if canceladas.empty:
    st.success("Nenhuma NF cancelada na aba Fretes.")
    editado_x = canceladas
else:
    editado_x = st.data_editor(
        canceladas, key="ed_canceladas", hide_index=True, width="stretch",
        disabled=[c for c in canceladas.columns if c != "incluir"],
        column_config={
            "incluir": st.column_config.CheckboxColumn("Apagar?"),
            "linha": st.column_config.NumberColumn("Linha no Excel", format="%d"),
            "NF": st.column_config.NumberColumn("NF cancelada", format="%d"),
            "DATA": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
            "Pedido": st.column_config.NumberColumn(format="%d"),
            "VALOR DO FRETE": st.column_config.NumberColumn("Frete na linha", format="R$ %.2f"),
            "nf_nova": st.column_config.NumberColumn("NF nova", format="%d"),
            "situacao_nova": "NF nova está",
            "aviso": st.column_config.TextColumn("Aviso", width="large"),
        },
    )

# ---------------------------------------------------------------- NFs substituídas (14/12)
st.subheader(f"NFs substituídas na planilha: {len(substituidas)}")
st.caption("NF recusada pelo cliente que já tem linha na aba Fretes e foi refeita com outro número (registrado na página "
           "Devoluções do faturamento). O frete é o mesmo: ao gravar, só o número da NF da linha muda (data, pedido, "
           "transportadora e frete ficam), e a célula da NF ganha um comentário \"era a NF ...\" para o financeiro "
           "rastrear. A substituta não entra como linha nova. Tudo fica também no registro do sistema.")
if substituidas.empty:
    st.success("Nenhuma NF recusada com substituta na aba Fretes.")
    editado_s = substituidas
else:
    editado_s = st.data_editor(
        substituidas, key="ed_substituidas", hide_index=True, width="stretch",
        disabled=[c for c in substituidas.columns if c != "incluir"],
        column_config={
            "incluir": st.column_config.CheckboxColumn("Trocar?"),
            "linha": st.column_config.NumberColumn("Linha no Excel", format="%d"),
            "NF": st.column_config.NumberColumn("NF recusada", format="%d"),
            "nf_nova": st.column_config.NumberColumn("NF substituta", format="%d"),
            "DATA": st.column_config.DatetimeColumn(format="DD/MM/YYYY"),
            "Pedido": st.column_config.NumberColumn(format="%d"),
            "VALOR DO FRETE": st.column_config.NumberColumn("Frete (fica)", format="R$ %.2f"),
            "VALOR DA NF": st.column_config.NumberColumn(format="R$ %.2f"),
            "valor_nf_nova": st.column_config.NumberColumn("Valor da substituta", format="R$ %.2f"),
            "situacao": "Situação",
            "aviso": st.column_config.TextColumn("Aviso", width="large"),
        },
    )

# ---------------------------------------------------------------- gravação
st.divider()
if not PODE:
    st.info("Só consulta: atualizar a planilha precisa da permissão \"Atualizar a planilha de fretes\" no portal "
            "(ou usar o computador do faturamento).")
    st.stop()

sel_f = editado_f[editado_f["incluir"]] if not editado_f.empty else editado_f
sel_h = editado_h[editado_h["incluir"]] if not editado_h.empty else editado_h
sel_c = editado_c[editado_c["incluir"]] if not editado_c.empty else editado_c
sel_x = editado_x[editado_x["incluir"]] if not editado_x.empty else editado_x
sel_s = editado_s[editado_s["incluir"]] if not editado_s.empty else editado_s
sem_frete = sel_f[(sel_f["TIPO FRETE"] == "CIF") & sel_f["VALOR DO FRETE"].isna()] if not sel_f.empty else sel_f
if not sem_frete.empty:
    st.warning(f"{len(sem_frete)} NF(s) CIF sem valor do frete: a célula ficaria vazia na planilha "
               f"(NFs {', '.join(str(int(n)) for n in sem_frete['NF'])}).")

# Portfólio: gravar usa o próprio Excel (xlwings, só Windows com Excel instalado). Sem ele, fica só a prévia.
try:
    import xlwings  # noqa: F401
    TEM_EXCEL = True
except ImportError:
    TEM_EXCEL = False
if not TEM_EXCEL:
    st.info("Demonstração: gravar na planilha usa o próprio Microsoft Excel (xlwings), para não estragar as "
            "tabelas dinâmicas. Sem Excel aqui, a prévia acima mostra exatamente o que seria gravado.")
destino_opcao = st.radio(
    "Gravar em",
    ["Cópia de teste (data\\teste_planilha)", "Planilha oficial da rede"],
    help="Use a cópia de teste para conferir no Excel antes de gravar na oficial.",
    index=0 if os.environ.get("CR_DEMO") == "1" else 1,  # 18/11 (usuário): padrão = planilha oficial
)
conferi = st.checkbox("Conferi a prévia")
gravar = st.button(f"Gravar {len(sel_f)} linha(s) em Fretes, {len(sel_h)} em historico_cotacoes, "
                   f"{len(sel_c)} correção(ões)" + (f" e apagar {len(sel_x)} NF(s) cancelada(s)" if len(sel_x) else "")
                   + (f", trocar {len(sel_s)} NF(s) substituída(s)" if len(sel_s) else ""),
                   type="primary", disabled=not conferi
                   or (len(sel_f) + len(sel_h) + len(sel_c) + len(sel_x) + len(sel_s) == 0)
                   or (destino_opcao.startswith("Planilha") and not na_rede) or not TEM_EXCEL)

if gravar:
    if destino_opcao.startswith("Cópia"):
        pasta_teste = config.PROJECT_ROOT / "data" / "teste_planilha"
        pasta_teste.mkdir(parents=True, exist_ok=True)
        destino = Path(shutil.copy2(caminho, pasta_teste / f"{Path(caminho).stem} - TESTE.xlsx"))
    else:
        destino = Path(caminho)
    linhas = {
        "fretes": json.loads(sel_f.drop(columns=["incluir", "avisos"]).to_json(orient="records", date_format="iso"))
        if not sel_f.empty else [],
        "historico": json.loads(sel_h.drop(columns=["incluir"]).to_json(orient="records")) if not sel_h.empty else [],
        "correcoes": json.loads(sel_c[["NF", "de", "para", "frete_atual", "novo_frete"]].to_json(orient="records"))
        if not sel_c.empty else [],
        "apagar": json.loads(sel_x[["NF", "Pedido", "TRANSPORTADORA", "VALOR DO FRETE", "nf_nova"]].to_json(
            orient="records")) if not sel_x.empty else [],
        "trocar": json.loads(sel_s[["NF", "nf_nova", "Pedido", "TRANSPORTADORA", "VALOR DO FRETE", "VALOR DA NF",
                                    "valor_nf_nova"]].to_json(orient="records")) if not sel_s.empty else [],
    }
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tmp:
        json.dump(linhas, tmp, ensure_ascii=False)
    with st.spinner("Gravando pelo Excel (fica invisível; leva alguns segundos)..."):
        proc = subprocess.run(
            [sys.executable, "-m", "cotacao.gravar_planilha", "--planilha", str(destino), "--linhas", tmp.name],
            cwd=str(SRC), capture_output=True, text=True, encoding="utf-8", timeout=300,
        )
    Path(tmp.name).unlink(missing_ok=True)
    try:
        resultado = json.loads(proc.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        resultado = {"ok": False, "erro": (proc.stderr or proc.stdout or "sem resposta")[-500:]}
    if resultado.get("ok"):
        g = resultado["gravadas"]
        if not sel_f.empty:                      # de onde veio cada frete (indicadores de cotação)
            sugestao = lf.set_index("NF")[["frete_sugerido", "origem_sugerida"]]
            registros = []
            for linha in linhas["fretes"]:
                s = sugestao.loc[int(linha["NF"])]
                registros.append({**linha, "origem_frete": atualizador.origem_do_frete(
                    linha.get("VALOR DO FRETE"), s["frete_sugerido"], s["origem_sugerida"])})
            with registro.conectar() as cc:
                registro.registrar_gravacoes(cc, registros, "teste" if destino_opcao.startswith("Cópia") else "oficial")
        st.success(f"Gravado em {destino.name}: {g.get('fretes', 0)} linha(s) em Fretes, "
                   f"{g.get('historico', 0)} em historico_cotacoes, {g.get('correcoes', 0)} correção(ões)"
                   + (f" e {g['apagadas']} linha(s) de NF cancelada apagada(s)" if g.get("apagadas") else "")
                   + (f", {g['substituidas']} NF(s) substituída(s) na aba Fretes" if g.get("substituidas") else "") + ". "
                   f"Backup: {resultado.get('backup')}.")
        st.caption(f"Estrutura conferida depois de salvar: {resultado.get('estrutura')}"
                   + (" · tabelas dinâmicas e modelo de dados atualizados (Atualizar tudo)."
                      if g.get("tabelas_atualizadas") else ""))
        if destino_opcao.startswith("Cópia"):
            st.info(f"Abra a cópia para conferir: {destino}")
    else:
        st.error(f"Nada foi gravado: {resultado.get('erro')}")
