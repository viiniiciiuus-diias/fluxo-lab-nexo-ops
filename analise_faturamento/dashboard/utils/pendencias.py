"""Pendências da Saúde dos dados: um cálculo só para a página e para o aviso.

A página "Saúde dos dados" mostra o detalhe; o aviso no menu lateral de todas
as páginas (e na página principal) mostra quantas pendências há e onde
(pedido do usuário, 10/11). Os dois usam `carregar` + `contagens`, assim o
número do aviso é o mesmo das bolinhas nas abas.

Só conta o que é para FAZER: erros da importação (sem as falhas já resolvidas
por uma importação ok depois), buracos na numeração, boletos que faltam na
pasta, atualização atrasada, vendas fora da aba Fretes e problemas na última
remessa CNAB. Notas de hoje, canceladas e vendas sem transportadora são
informativas.
"""

import os
import sqlite3
from contextlib import closing
from datetime import date

import streamlit as st
from pathlib import Path

from . import cnab, saude
from .rede_cache import em_segundo_plano
from .paths import DB_PATH, PROJECT_ROOT, pasta_boletos, pasta_cnab, pasta_temp_bkp

ARQUIVO_CONDICOES = PROJECT_ROOT / "config" / "condicoes_sem_boleto.txt"
PAGINA_SAUDE = "pages/10_Saude_dos_Dados.py"
# 03/12 (usuário): sub-liberação por aba. Chave = parte da permissão "faturamento/Saude_dos_Dados#<chave>" (lista igual
# em portal/servidor/config.py, ABAS_DAS_PAGINAS: MUDAR NOS DOIS); nome = o da aba e o de `contagens`.
ABAS_SAUDE = [("hoje", "Notas de hoje"), ("canceladas", "Canceladas"), ("erros", "Erros da importação"),
              ("buracos", "Buracos na numeração"), ("sem_transp", "Vendas sem transportadora"),
              ("boletos", "Boletos pendentes"), ("atualizacoes", "Atualizações"), ("fora_fretes", "Fora da aba Fretes"),
              ("cnab", "CNAB x boletos"), ("pedido_nf", "Pedido x NF")]
PAGINA_SEPARACAO = "pages/15_Separacao_de_Pedidos.py"
PAGINA_FATURAR = "pages/17_Faturar.py"


def conectar():
    """Conexão só de leitura."""
    return closing(sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True, timeout=30))


# 15/12 (rede lenta travava o portal): as leituras de pasta da rede rodam em segundo plano (utils/rede_cache.py).
# A página usa a última lista guardada e nunca espera a rede mais que alguns segundos.
@em_segundo_plano(validade=600, espera=1)
def nomes_temp_bkp():
    """Nomes dos arquivos da TEMP BKP (só a lista; nada é aberto). None se a rede não responder."""
    try:
        return [e.name for e in os.scandir(pasta_temp_bkp())]
    except OSError:
        return None


@em_segundo_plano(validade=300, espera=1)
def nomes_boletos():
    """Nomes dos PDFs da pasta de boletos (em janeiro, também a do ano anterior). None se falhar."""
    hoje = date.today()
    anos = [hoje.year] + ([hoje.year - 1] if hoje.month == 1 else [])
    nomes = []
    try:
        for ano in anos:
            for raiz, _, arquivos in os.walk(pasta_boletos(ano)):
                nomes.extend(arquivos)
    except OSError:
        return None
    return nomes if nomes or os.path.isdir(pasta_boletos(hoje.year)) else None


@em_segundo_plano(validade=120, espera=1, padrao=[])
def remessas_cnab():
    return cnab.ler_pasta(pasta_cnab())


def conferir_remessa(remessa, remessas, boletos_pasta, condicoes_sem_boleto):
    """Conferência de uma remessa CNAB: (dias das notas, tabela). 27/11: todos os dias de emissão da remessa (uma
    remessa pode levar os boletos de dois dias), cada um com os boletos esperados daquele dia."""
    import pandas as pd

    dias = cnab.dias_de_emissao(remessa)
    with conectar() as conn:
        partes = [saude.boletos_pendentes(conn, boletos_pasta or [], condicoes_sem_boleto, dia, dia,
                                          hoje=dia, incluir_hoje=True) for dia in dias]
        partes = [x for x in partes if x is not None and not x.empty]
        esperadas = pd.concat(partes, ignore_index=True) if partes else saude.boletos_pendentes(
            conn, boletos_pasta or [], condicoes_sem_boleto, dias[0], dias[0], hoje=dias[0], incluir_hoje=True) \
            if dias else pd.DataFrame(columns=["numero", "valor_total", "qtd_parcelas", "situacao", "condicao"])
        nfs = {t["nf"] for t in remessa["titulos"] if t["nf"]} | {int(x) for x in esperadas["numero"]}
        dups = cnab.duplicatas_xml(conn, nfs)
        marcadas = saude.conferidos(conn, "cnab")
    return dias, cnab.conferir(remessa, remessas, esperadas, saude.boletos_por_nf(boletos_pasta or []), dups, marcadas)


DIAS_BACKUP_ALERTA = 3           # 09/12: backup diário (era 7, semanal); 3 cobre o fim de semana


def ultimo_backup():
    """(nome, data) do backup .rar mais novo em FATURAMENTO/SISTEMA (BACKUP) (24/11: backup semanal automático do
    portal, `portal/backup_semanal.py`); (None, None) se não houver; None se a pasta da rede não responder."""
    import os
    from datetime import datetime

    from .paths import pasta_pedidos

    pasta = Path(os.environ.get("FATURAMENTO_BACKUP") or (pasta_pedidos().parent / "SISTEMA (BACKUP)"))
    if not pasta.exists():
        return (None, None) if pasta.parent.is_dir() else None   # rede ok e pasta ainda não criada = nenhum backup
    try:
        achados = [(e.stat().st_mtime, e.name) for e in os.scandir(pasta)
                   if e.name.lower().endswith(".rar") and e.name.startswith(("backup_semanal_", "dados_sistema_"))]
    except OSError:
        return None
    if not achados:
        return None, None
    quando, nome = max(achados)
    return nome, datetime.fromtimestamp(quando)


@em_segundo_plano(validade=120, espera=1)
def _nfs_planilha():
    """NFs lançadas na aba Fretes (15/12: lida em segundo plano; None enquanto a rede não responde)."""
    from .data_loader import carregar_fretes
    return saude.numeros_nf_planilha(carregar_fretes())


def carregar(inicio, fim, hoje):
    """Tudo o que a Saúde dos dados mostra, para o período escolhido."""
    from .data_loader import carregar_fretes

    d = {"inicio": inicio, "fim": fim, "hoje": hoje}
    d["nomes"] = nomes_temp_bkp()
    d["boletos_pasta"] = nomes_boletos()
    d["condicoes_sem_boleto"] = saude.ler_condicoes_sem_boleto(ARQUIVO_CONDICOES)
    d["backup"] = _ultimo_backup_bg()
    with conectar() as conn:
        d["atualizacao"] = saude.situacao_atualizacao(conn)
        d["emitidas_hoje"], d["importadas_hoje"] = saude.notas_do_dia(conn, hoje)
        d["canceladas"] = saude.canceladas(conn, inicio, fim)
        d["erros_arquivos"], d["execucoes_problema"], d["ignorados"] = saude.erros_importacao(conn)
        d["buracos"] = saude.buracos_numeracao(conn, d["nomes"])
        d["desconsiderados"] = saude.numeros_desconsiderados(conn)
        d["sem_transp"] = saude.vendas_sem_transportadora(conn, inicio, fim)
        try:
            nfs_planilha = _nfs_planilha()
            if nfs_planilha is None:   # 15/12: rede lenta, a planilha ainda está sendo lida
                raise TimeoutError("planilha FRETES MENSAIS ainda sendo lida da rede")
            d["planilha_ok"] = True
        except Exception:  # planilha indisponível: o indicador avisa em vez de acusar tudo
            nfs_planilha, d["planilha_ok"] = set(), False
        fora = saude.vendas_fora_da_aba_fretes(conn, nfs_planilha, inicio, fim)
        d["fora_fretes"] = fora if d["planilha_ok"] else fora.iloc[0:0]
        d["boletos"] = saude.boletos_pendentes(conn, d["boletos_pasta"] or [], d["condicoes_sem_boleto"],
                                               inicio, fim, hoje)
        d["boletos_hoje"] = saude.boletos_pendentes(conn, d["boletos_pasta"] or [], d["condicoes_sem_boleto"],
                                                    hoje, hoje, hoje, incluir_hoje=True)
        # 13/11: NF que não bate com o pedido baixado (validador de pedidos)
        rebaixando = [r[0] for r in conn.execute("SELECT numero FROM fila_pedidos WHERE rebaixar_em IS NOT NULL")]             if saude._tabela_existe(conn, "fila_pedidos") and "rebaixar_em" in {
                c[1] for c in conn.execute("PRAGMA table_info(fila_pedidos)")} else []
        d["pedidos_nf"] = saude.pedidos_x_nf(conn, inicio, fim, rebaixando)
        d["ultima_ok"] = conn.execute(
            "SELECT MAX(inicio) FROM execucoes_importacao WHERE situacao = 'ok'").fetchone()[0] or ""
    d["remessas"] = remessas_cnab()
    try:
        d["problemas_cnab"] = int((conferir_remessa(d["remessas"][0], d["remessas"], d["boletos_pasta"],
                                                    d["condicoes_sem_boleto"])[1]["situacao"] == "conferir").sum()) \
            if d["remessas"] else 0
    except Exception:   # a contagem não pode derrubar a página: a aba mostra o erro
        d["problemas_cnab"] = 0
    # 17/11: nota com boleto que não entrou em NENHUMA remessa (CNAB do dia não gerado)
    try:
        if d["remessas"]:
            desde = cnab.inicio_das_remessas(d["remessas"], hoje)
            with conectar() as conn:
                esperadas = saude.boletos_pendentes(conn, d["boletos_pasta"] or [], d["condicoes_sem_boleto"],
                                                    desde, hoje, hoje)
                marcadas = set(saude.conferidos(conn, "cnab"))
            d["faltando_cnab"] = cnab.faltando_no_cnab(esperadas, d["remessas"], marcadas)
        else:
            d["faltando_cnab"] = None
    except Exception:
        d["faltando_cnab"] = None
    return d


def backup_atrasado(d):
    """Último backup com mais de DIAS_BACKUP_ALERTA dias, ou nenhum (pasta da rede fora do ar não acusa)."""
    from datetime import datetime

    b = d.get("backup")
    if b is None:
        return False
    return b[1] is None or (datetime.now() - b[1]).days > DIAS_BACKUP_ALERTA



def falhas_sem_solucao(d):
    """Execuções da importação que não terminaram ok e AINDA não foram resolvidas por uma importação ok depois delas.
    A importação em andamento agora (< 15 min, 13/11) não conta. 02/12 (usuário): o card de erros mostrava as 8 falhas do
    mês, todas resolvidas 5 minutos depois (banco ocupado, rede fora, PC desligado no meio); agora conta só estas."""
    falhas = d["execucoes_problema"]
    if falhas.empty:
        return falhas
    if "situacao" in falhas:
        from datetime import datetime, timedelta
        recente = (datetime.now() - timedelta(minutes=15)).isoformat(timespec="seconds")
        falhas = falhas[~((falhas["situacao"] == "em andamento") & (falhas["inicio"].astype(str) >= recente))]
    return falhas[falhas["inicio"].astype(str) > (d.get("ultima_ok") or "")]

def contagens(d):
    """{nome da aba: quantidade a resolver}, na ordem das abas."""
    pendentes = d["boletos"][d["boletos"]["situacao"].isin(["sem boleto", "quantidade diferente"])]
    hoje = d["boletos_hoje"]
    boletos = int((hoje["situacao"] == "sem boleto").sum()) + int((pendentes["situacao"] == "sem boleto").sum()) \
        + int((hoje["situacao"] == "quantidade diferente").sum()) \
        + int((pendentes["situacao"] == "quantidade diferente").sum())
    falhas_pendentes = len(falhas_sem_solucao(d))
    return {
        "Erros da importação": len(d["erros_arquivos"]) + falhas_pendentes,
        "Buracos na numeração": int(d["buracos"]["quantidade"].sum()) if not d["buracos"].empty else 0,
        "Boletos pendentes": boletos,
        "Atualizações": (1 if d["atualizacao"]["alerta"] else 0) + (1 if backup_atrasado(d) else 0),
        "Fora da aba Fretes": len(d["fora_fretes"]),
        "CNAB x boletos": d["problemas_cnab"] + (len(d["faltando_cnab"]) if d.get("faltando_cnab") is not None
                                                   else 0),
        "Pedido x NF": int(d["pedidos_nf"]["situacao"].isin(
            [saude.PEDIDO_DIFERENTE, saude.PEDIDO_NAO_BAIXADO]).sum()) if "pedidos_nf" in d else 0,
    }


@st.cache_data(ttl=300, show_spinner=False)
def contar_agora(hoje_iso):
    """Contagem do período padrão da Saúde dos dados (do dia 1º do mês até hoje)."""
    hoje = date.fromisoformat(hoje_iso)
    return contagens(carregar(hoje.replace(day=1), hoje, hoje))



def _faixa():
    """17/12: avisos que ficavam no menu lateral vão para a faixa abaixo do menu do topo (portal.area)."""
    from .portal import area
    return area("avisos")

def aviso(onde="lateral"):
    """Aviso de pendências: no menu lateral (todas as páginas) ou no topo da principal.

    Só para quem pode abrir a Saúde dos dados (12/11: a logística não vê)."""
    from .portal import abas_liberadas, pode

    if not pode("faturamento/Saude_dos_Dados"):
        return
    try:
        cont = contar_agora(date.today().isoformat())
        # 03/12: só as abas liberadas para a pessoa contam (o financeiro não vê "Buracos", então não soma)
        vistas = {nome for _, nome in abas_liberadas("Saude_dos_Dados", ABAS_SAUDE)}
        cont = {nome: n for nome, n in cont.items() if nome in vistas}
    except Exception as erro:   # o aviso nunca derruba uma página, mas diz que falhou
        if onde == "lateral":
            _faixa().caption(f"Aviso de pendências indisponível agora ({type(erro).__name__}: {erro})")
        return
    total = sum(cont.values())
    if not total:    # 17/12: com o menu no topo, a faixa de avisos só mostra o que há para fazer ("nada pendente" saiu)
        return
    alvo = _faixa() if onde == "lateral" else st
    with alvo.container(border=True):
        if not total:
            st.caption("Saúde dos dados: nada pendente ✓")
            return
        itens = " · ".join(f"{nome} :orange-badge[{n}]" for nome, n in cont.items() if n)   # 08/12: atenção, não erro
        st.markdown(f"**:orange-badge[:material/warning: {total}] pendência(s) na Saúde dos dados**  \n{itens}")
        try:
            st.page_link(PAGINA_SAUDE, label="Abrir Saúde dos dados", icon="🩺")
        except Exception:   # página fora do menu (ex.: testes): só o texto
            pass


@st.cache_data(ttl=300, show_spinner=False)
def pedidos_parados_agora(hoje_iso):
    """Quantos pedidos liberados estão sem NF há DIAS_ALERTA dias úteis ou mais (23/11)."""
    from . import separacao
    with conectar() as conn:
        return len(separacao.parados(separacao.quadro(conn, date.fromisoformat(hoje_iso))))


def aviso_pedidos_parados():
    """Aviso no menu lateral (23/11, pedido do usuário: "evitar deixar pedido esquecido").
    Para quem pode abrir a página Faturar ou a Separação de pedidos."""
    from .portal import pode
    from .separacao import DIAS_ALERTA

    # 24/11: o faturamento usa a página Faturar (aba Controle); a logística, a Separação de pedidos
    pagina = (PAGINA_FATURAR, "Abrir Faturar (aba Controle)") if pode("faturamento/Faturar") else (
        (PAGINA_SEPARACAO, "Abrir Separação de pedidos") if pode("faturamento/Separacao_de_Pedidos") else None)
    if not pagina:
        return
    try:
        n = pedidos_parados_agora(date.today().isoformat())
    except Exception as erro:   # o aviso nunca derruba uma página
        _faixa().caption(f"Aviso de pedidos parados indisponível agora ({type(erro).__name__})")
        return
    if not n:
        return
    with _faixa().container(border=True):
        st.markdown(f"**:orange-badge[{n}] pedido(s) sem NF há {DIAS_ALERTA}+ dias úteis**")
        try:
            st.page_link(pagina[0], label=pagina[1], icon="⏰")
        except Exception:
            pass


# 15/12: o backup é olhado em segundo plano no aviso (a função continua direta para os testes e scripts)
_ultimo_backup_bg = em_segundo_plano(validade=600, espera=1)(ultimo_backup)
