"""Resumo do dia: o que aconteceu e o que falta fazer, numa tela e num texto para copiar (10/11)."""

from datetime import date

import streamlit as st

from utils.recarga import recarregar_modulos_alterados
recarregar_modulos_alterados()  # usa o código novo sem precisar reabrir o dashboard
from utils.portal import exigir_acesso  # noqa: E402
exigir_acesso(__file__)  # login do portal: sem sessão ou sem permissão, para aqui

from utils import fitora, pendencias, resumo_dia
from utils.portal import pode
from utils.auth import require_login
from utils.data_loader import carregar_dados
from utils.operation_pages import moeda
from utils.ui import inject_card_css, metric_card, page_header

st.set_page_config(page_title="Resumo do dia", page_icon="🗓️", layout="wide")
require_login()
inject_card_css()
# 12/11 (usuário): quem não vê o faturamento (ex.: logística) vê só quantidades e cidades
VALORES = pode("faturamento/inicio")
page_header("Resumo do dia",
            "Faturamento, notas, pendências, pedidos, Fitora e fretes, numa tela só." if VALORES
            else "Notas do dia e cidades de entrega em SP.", "Análise Faturamento")

dia = st.date_input("Dia", value=resumo_dia.dia_padrao(), format="DD/MM/YYYY", max_value=date.today(),
                    help="Antes das 10h abre no dia útil anterior.")

notas, itens, _, _ = carregar_dados()
try:
    cont = pendencias.contar_agora(date.today().isoformat())
except Exception:
    cont = {}
@st.cache_data(max_entries=2, show_spinner=False)
def _fitora(versao):
    return fitora.carregar()


# 24/11 (velocidade): o banco da Fitora só é relido quando muda (antes, ~0,7 s a cada clique)
notas_nf, _ = _fitora(fitora.DB_FITORA.stat().st_mtime if fitora.DB_FITORA.exists() else 0)
r = resumo_dia.montar(dia, notas, itens, pendencias_cont=cont, nomes_pedidos=resumo_dia.nomes_da_pasta_pedidos(),
                      notas_fitora=notas_nf)


def _operacao(r):
    """25/11 (itens 8 e 10): separados ainda não liberados, canhotos do nosso carro e agendamentos (situação de agora)."""
    from utils import avisos_frete
    s, c, a = r["separacao"], r["canhotos"], r["agendamentos"]
    if s["separados"]:
        st.markdown(f"- Separados e ainda **não liberados** para faturamento: :orange-badge[{len(s['separados'])}] "
                    f"({', '.join(map(str, s['separados']))})")
    if s["em_separacao"]:
        st.markdown(f"- Em separação agora: **{s['em_separacao']}**")
    if c is None:
        st.caption("Não consegui ler a pasta CANHOTOS ASSINADOS (rede?) ou o banco do Frete Analytics.")
    elif c:
        st.markdown(f"- Canhotos do nosso carro atrasados ({avisos_frete.DIAS_CANHOTO}+ dias úteis desde a entrega): "
                    f":orange-badge[:material/warning: {len(c)}] " + ", ".join(f"NF {x['nf']} ({x['dias']} dias)" for x in c))
    else:
        st.markdown(f"- Canhotos do nosso carro: nenhum atrasado ({avisos_frete.DIAS_CANHOTO}+ dias úteis).")
    if a:
        st.markdown(f"- NFs de cliente que agenda **sem agendamento** ({avisos_frete.DIAS_SEM_AGENDAMENTO}+ dia útil "
                    f"desde a emissão): :orange-badge[:material/warning: {len(a)}] "
                    + ", ".join(f"NF {x['nf']} ({x['cliente'].split()[0]} {x['cidade'].title()})" for x in a))
    elif a is not None:
        st.markdown("- Agendamentos: nenhuma NF esperando agendamento.")


if not VALORES:
    linha = st.columns(3)
    with linha[0]:
        metric_card("Notas de venda no dia", r["notas_venda_dia"], f"{r['notas_venda_mes']} no mês")
    with linha[1]:
        metric_card("Notas emitidas no dia", r["emitidas"], f"{r['canceladas']} cancelada(s)")
    with linha[2]:
        metric_card("Cidades de SP no dia", len(r["cidades_sp"]), f"{int(r['cidades_sp']['notas'].sum()) if not r['cidades_sp'].empty else 0} notas")
    st.subheader("Cidades de SP (notas de venda do dia)")
    if r["cidades_sp"].empty:
        st.caption("Nenhuma nota de venda para SP neste dia.")
    else:
        from utils.mapas import com_coordenadas, mapa_cidades
        c_mapa, c_lista = st.columns([3, 1])
        fig = mapa_cidades(r["cidades_sp"])
        if fig is not None:
            c_mapa.plotly_chart(fig, width="stretch")
        c_lista.dataframe(r["cidades_sp"].rename(columns={"cidade": "Cidade", "notas": "Notas"}),
                          hide_index=True, width="stretch")
        _, sem_lugar = com_coordenadas(r["cidades_sp"])
        if sem_lugar:
            st.caption("Fora do mapa (nome não encontrado): " + ", ".join(sem_lugar))
    st.subheader("Separação, canhotos e agendamentos")
    _operacao(r)
    st.subheader("Texto para copiar")
    st.code(resumo_dia.texto(r, valores=False), language=None)
    st.stop()

linha = st.columns(4)
with linha[0]:
    metric_card("Faturamento do dia", moeda(r["faturamento_dia"]), f"{r['notas_venda_dia']} notas de venda")
with linha[1]:
    variacao = ""
    if r["faturamento_mes_anterior"]:
        pct = (r["faturamento_mes"] / r["faturamento_mes_anterior"] - 1) * 100
        variacao = f" · {pct:+.0f}% x mesmo período do mês anterior".replace(".", ",")
    metric_card("Faturamento no mês", moeda(r["faturamento_mes"]), f"{r['notas_venda_mes']} notas{variacao}")
with linha[2]:
    metric_card("Notas emitidas no dia", r["emitidas"], f"{r['canceladas']} cancelada(s)")
with linha[3]:
    total_pend = sum(r["pendencias"].values())
    metric_card("Pendências", total_pend, "Saúde dos dados (agora)")

c1, c2 = st.columns(2)
with c1:
    st.subheader("A fazer")
    pend = {k: v for k, v in r["pendencias"].items() if v}
    if pend:
        for nome, n in pend.items():
            st.markdown(f"- **{nome}**: :orange-badge[:material/warning: {n}]")
        try:
            st.page_link(pendencias.PAGINA_SAUDE, label="Abrir Saúde dos dados", icon="🩺")
        except Exception:   # fora do menu de páginas (ex.: testes): só o texto
            pass
    else:
        st.success("Nada pendente na Saúde dos dados.")
    if r["fila_pendentes"] is not None:
        robo = resumo_dia.status_robo()
        st.markdown(f"- Pedidos na fila para baixar: **{len(r['fila_pendentes'])}** · robô: {robo.get('estado')}")
    else:
        st.caption("Não consegui ler a pasta PEDIDOS (rede?).")
    _operacao(r)
with c2:
    st.subheader("Fretes e Fitora")
    f = r["frete"]
    if f["cotacoes_aguardando"] is not None:
        st.markdown(f"- Cotações aguardando resposta: **{f['cotacoes_aguardando']}**")
    if f.get("sem_resposta"):
        st.markdown(f"- Sem resposta há {resumo_dia.HORAS_SEM_RESPOSTA} h ou mais: " + ", ".join(
            f"**{resumo_dia._nome(t)}** :orange-badge[{n}]" for t, n in f["sem_resposta"].items())
            + " (a mensagem de cobrança está em Cotações > Em aberto)")
    if f["ocorrencias_abertas"] is not None:
        st.markdown(f"- Ocorrências com transportadoras em aberto: **{f['ocorrencias_abertas']}**")
    for d in f["descontos"]:
        st.markdown(f"- Desconto prometido pela **{d['transportadora'].title()}**"
                    + (f": {moeda(d['valor'])}" if d["valor"] else "") + (f" ({d['descricao']})" if d["descricao"] else ""))
    if r["fitora"]:
        st.markdown(f"- Fitora no dia: **{r['fitora']['notas']}** notas · {moeda(r['fitora']['faturamento'])}")

if not r["cidades_sp"].empty:
    with st.expander(f"Cidades de SP no dia ({len(r['cidades_sp'])})"):
        from utils.mapas import mapa_cidades
        fig = mapa_cidades(r["cidades_sp"])
        if fig is not None:
            st.plotly_chart(fig, width="stretch")

st.subheader("Texto para copiar")
st.caption("Use o botão de copiar no canto do quadro (WhatsApp, e-mail). Nada é enviado pelo sistema.")
st.code(resumo_dia.texto(r), language=None)
