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
from cotacao.rede_cache import em_segundo_plano
from utils.portal import pode

PAGINA_SAIDAS = "pages/8_Saidas_do_dia.py"
PAGINA_AGENDAMENTOS = "pages/9_Agendamentos.py"


def nfs_sem_agendamento(cc, hoje=None):
    """Linhas de agendamentos.lista() que precisam de aviso (só NFs desde o início do controle)."""
    with atualizador.conectar_faturamento() as cf:
        df = agendamentos.lista(cc, cf, desde=agendamentos.INICIO_AVISO_AGENDAMENTO)
    return agendamentos.sem_agendamento(df, hoje)


# 15/12 (rede lenta travava o portal): a contagem lê XMLs/PDFs da rede (OC das NFs) e roda em TODA página. Agora é
# feita em segundo plano (cotacao/rede_cache.py): a página usa a última contagem; None = ainda contando.
@em_segundo_plano(validade=300, espera=2)
def contar(hoje_iso):
    hoje = date.fromisoformat(hoje_iso)
    with romaneio.conectar() as cc:
        return {"canhotos": len(romaneio.canhotos_atrasados(cc, hoje)),
                "agendamentos": len(nfs_sem_agendamento(cc, hoje)),
                "emails": len(nfs_sem_email(cc))}


def nfs_sem_email(cc):
    """15/12 (usuário): NFs da Bazar Estrela com o e-mail de agendamento ainda não marcado como enviado."""
    with atualizador.conectar_faturamento() as cf:
        df = agendamentos.lista(cc, cf, desde=agendamentos.INICIO_AVISO_EMAIL, clientes=agendamentos.CLIENTES_EMAIL)
    return agendamentos.emails_pendentes(cc, df)


def lateral():
    """Chamado pelo portal.exigir_acesso em todas as páginas. Nunca derruba a página.
    17/12: os avisos vão para a faixa abaixo do menu do topo (portal.area); antes, menu lateral."""
    from utils.portal import area
    lado = area("avisos")
    ver_canhoto, ver_agenda = pode("fretes/Saidas_do_dia"), pode("fretes/Agendamentos")
    ver_email = ver_agenda and pode("email_agendamento")
    if not (ver_canhoto or ver_agenda):
        return
    try:
        n = contar(date.today().isoformat())
    except Exception as erro:
        lado.caption(f"Avisos de canhoto e agendamento indisponíveis agora ({type(erro).__name__})")
        return
    if n is None:
        lado.caption("Avisos de canhoto e agendamento: contando (rede lenta)...")
        return
    itens = ((ver_email, n.get("emails", 0), "NF(s) da Bazar Estrela com o e-mail NÃO ENVIADO", PAGINA_AGENDAMENTOS,
              "Abrir Agendamentos", "✉️"),
             (ver_canhoto, n["canhotos"], f"canhoto(s) do nosso carro atrasado(s) ({romaneio.DIAS_CANHOTO}+ dias úteis)",
              PAGINA_SAIDAS, "Abrir Saídas do dia", "🧾"),
             (ver_agenda, n["agendamentos"], "NF(s) de cliente que agenda ainda sem agendamento",
              PAGINA_AGENDAMENTOS, "Abrir Agendamentos", "📅"))
    for ver, qtd, texto, pagina, rotulo, icone in itens:
        if ver and qtd:
            with lado.container(border=True):
                cor = "red" if icone == "✉️" else "orange"   # 15/12: e-mail não enviado = problema
                st.markdown(f"**:{cor}-badge[{qtd}] {texto}**")
                try:
                    st.page_link(pagina, label=rotulo, icon=icone)
                except Exception:   # página fora do menu (testes): só o texto
                    pass
