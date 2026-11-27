"""Avisos do menu lateral (25/11, item 10, pedido do usuário).

- Canhoto do NOSSO CARRO que não voltou há romaneio.DIAS_CANHOTO dias úteis (transportadoras ficam fora).
- NF de cliente que agenda (Bazar Estrela, MEGAMAX) ainda "A agendar"/"Reagendar" há agendamentos.DIAS_SEM_AGENDAMENTO
  dia útil.
Cada aviso só para quem pode abrir a página onde ele se resolve. A contagem fica guardada por 5 min. O painel do
faturamento mostra os mesmos avisos (analise_faturamento/dashboard/utils/avisos_frete.py, regra copiada).
"""
from datetime import date

import streamlit as st

from cotacao import agendamentos, atualizador, romaneio
from utils.portal import pode

PAGINA_SAIDAS = "pages/8_Saidas_do_dia.py"
PAGINA_AGENDAMENTOS = "pages/9_Agendamentos.py"


def nfs_sem_agendamento(cc, hoje=None):
    """Linhas de agendamentos.lista() que precisam de aviso (só NFs desde o início do controle)."""
    with atualizador.conectar_faturamento() as cf:
        df = agendamentos.lista(cc, cf, desde=agendamentos.INICIO_AVISO_AGENDAMENTO)
    return agendamentos.sem_agendamento(df, hoje)


@st.cache_data(ttl=300, show_spinner=False)
def contar(hoje_iso):
    hoje = date.fromisoformat(hoje_iso)
    with romaneio.conectar() as cc:
        return {"canhotos": len(romaneio.canhotos_atrasados(cc, hoje)),
                "agendamentos": len(nfs_sem_agendamento(cc, hoje))}


def lateral():
    """Chamado pelo portal.exigir_acesso em todas as páginas. Nunca derruba a página."""
    ver_canhoto, ver_agenda = pode("fretes/Saidas_do_dia"), pode("fretes/Agendamentos")
    if not (ver_canhoto or ver_agenda):
        return
    try:
        n = contar(date.today().isoformat())
    except Exception as erro:
        st.sidebar.caption(f"Avisos de canhoto e agendamento indisponíveis agora ({type(erro).__name__})")
        return
    itens = ((ver_canhoto, n["canhotos"], f"canhoto(s) do nosso carro atrasado(s) ({romaneio.DIAS_CANHOTO}+ dias úteis)",
              PAGINA_SAIDAS, "Abrir Saídas do dia", "🧾"),
             (ver_agenda, n["agendamentos"], "NF(s) de cliente que agenda ainda sem agendamento",
              PAGINA_AGENDAMENTOS, "Abrir Agendamentos", "📅"))
    for ver, qtd, texto, pagina, rotulo, icone in itens:
        if ver and qtd:
            with st.sidebar.container(border=True):
                st.markdown(f"**:orange-badge[{qtd}] {texto}**")
                try:
                    st.page_link(pagina, label=rotulo, icon=icone)
                except Exception:   # página fora do menu (testes): só o texto
                    pass
