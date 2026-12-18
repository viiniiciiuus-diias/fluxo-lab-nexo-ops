"""(24/11: virou uma aba da página Cotações, src/pages/1_Cotacoes.py.) Tela: gerar a mensagem de cotação a partir do pedido e da mensagem do grupo."""
import io
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))


from cotacao import config, historico, leitor_pedido, mensagem, mensagem_grupo, ocorrencias, registro, separacao_faturamento, sugestoes, tabelas  # noqa: E402
from utils.formato import brl  # noqa: E402
from utils.acesso import REGISTRAR_COTACOES, esta_maquina, pode_gravar  # noqa: E402

def lembrete_descontos(transportadoras):
    """Desconto prometido por transportadora (ocorrências): lembrar ao cotar (10/11)."""
    with ocorrencias.conectar() as conn_oc:
        pendentes = [d for d in ocorrencias.descontos_pendentes(conn_oc) if d["transportadora"] in transportadoras]
    for d in pendentes:
        quanto = " · ".join(x for x in [brl(d["credito_valor"]) if d["credito_valor"] else "",
                                        d["credito_descricao"] or ""] if x)
        st.info(f"**{registro.NOME_NA_PLANILHA.get(d['transportadora'], d['transportadora'].title())}** prometeu "
                f"desconto: {quanto} (ocorrência nº {d['id']}, {d['tipo'].lower()}). Marque como usado na página "
                "Ocorrencias quando aplicar.", icon="🎟️")


st.caption(
    "Use o botão \"🚚 Cotar\" do Faturar (caixas e volumes vêm da separação) ou cole a mensagem do grupo de "
    "expedição. O sistema localiza o PDF do pedido, "
    "monta a mensagem de cotação e mostra as transportadoras que atendem o estado. "
    "Nada é enviado: você confere e copia. Depois de enviar, registre para quem pediu "
    "(e anote as respostas na página Cotacoes em aberto)."
)


@st.cache_data(show_spinner=False)
def carregar_tabelas(caminho, modificado):
    return tabelas.caixas_e_cobertura(caminho)


@st.cache_data(show_spinner=False)
def carregar_historico(caminho, modificado, uf):
    return historico.resumo_por_uf(caminho, uf)


@st.cache_data(show_spinner=False)
def carregar_base_cotacoes(caminho, modificado):
    return historico.base_cotacoes(caminho)


# 13/11 (velocidade): o PDF do pedido levava 0,7 s para ser lido e era relido a
# cada clique. Agora só relê se o arquivo mudou (data de modificação na chave).
@st.cache_data(show_spinner=False, max_entries=50)
def ler_pedido_salvo(caminho, modificado):
    return leitor_pedido.ler_pedido(caminho)


@st.cache_data(show_spinner=False, max_entries=10)
def ler_pedido_enviado(dados):
    return leitor_pedido.ler_pedido(io.BytesIO(dados))


def mtime(caminho):
    try:
        return Path(caminho).stat().st_mtime
    except OSError:
        return None


# ---------------------------------------------------------------- tabelas
caminho_tabela, origem_tabela = config.tabela_transportadoras()
if caminho_tabela is None or not caminho_tabela.exists():
    st.error(
        "Tabela de estados x transportadoras não encontrada na pasta ITENS PARA CONSULTA "
        f"({config.pasta_consulta()}) nem em cópia local."
    )
    st.stop()
if origem_tabela == "cópia local":
    st.warning(
        "Pasta ITENS PARA CONSULTA inacessível: usando a cópia automática da tabela de transportadoras, "
        "que pode estar desatualizada."
    )
medidas, cobertura = carregar_tabelas(str(caminho_tabela), mtime(caminho_tabela))

# ---------------------------------------------------------------- entrada
# 17/11 (usuário): depois de lida, a mensagem sai do quadro, que fica pronto para colar a
# próxima. A última mensagem lida fica guardada na sessão e a página continua mostrando o
# resultado dela até colar outra (ou clicar em "Limpar").
def _ler_mensagem_colada():
    colado = st.session_state.get("msg_grupo", "")
    if colado.strip():
        st.session_state["grupo_texto"] = colado
        st.session_state["grupo_lido_em"] = datetime.now()
    st.session_state["msg_grupo"] = ""          # o quadro fica vazio para a próxima


col_msg, col_pdf = st.columns([3, 2])
with col_msg:
    st.text_area(
        "Mensagem do grupo de expedição",
        height=200, key="msg_grupo", on_change=_ler_mensagem_colada,
        placeholder="Pedido:342981/Ordem:004933\nTransportadora\n2 cx n2\n6 cx n4r\n8 vol.",
        help="Cole e clique fora do quadro (ou Ctrl+Enter). A mensagem é lida e o quadro fica vazio "
             "para a próxima.",
    )
    texto_grupo = st.session_state.get("grupo_texto", "")
    if texto_grupo:
        c_lida, c_limpar = st.columns([4, 1])
        primeira = texto_grupo.strip().splitlines()[0][:60]
        c_lida.caption(f"Mensagem lida às {st.session_state['grupo_lido_em']:%H:%M}: \"{primeira}\"")
        if c_limpar.button("Limpar", help="Esquece a mensagem lida."):
            st.session_state.pop("grupo_texto", None)
            st.rerun()

# 30/11 (usuário): vindo do Faturar (/fretes/Cotacoes?aba=nova&pedido=N), sem mensagem colada, as caixas e os volumes
# vêm da separação lançada pela logística (banco do faturamento, só leitura). Colar uma mensagem continua valendo e manda.
pedido_link = str(st.query_params.get("pedido", "")) if st.query_params.get("aba") == "nova" else ""
grupo_colado = mensagem_grupo.interpretar(texto_grupo) if texto_grupo.strip() else None

with col_pdf:
    numero = st.number_input(
        "Número do pedido",
        min_value=0, step=1,
        value=int(grupo_colado["pedido"]) if grupo_colado and grupo_colado["pedido"]
        else (int(pedido_link) if pedido_link.isdigit() else 0),
        help="Pedido já liberado pela logística: só o número basta (caixas e volumes vêm da separação).",
    )
    upload = st.file_uploader("Ou envie o PDF do pedido", type=["pdf"])

# 07/12 (usuário): só digitar o número do pedido também monta a mensagem, se a separação já foi lançada (sem colar).
grupo, veio_da_separacao = separacao_faturamento.escolher_grupo(grupo_colado, numero)
grupo_sep = grupo if veio_da_separacao else None

if not grupo:
    if numero:
        st.info(f"O pedido {int(numero)} ainda não tem separação lançada (caixas e volumes). Cole a mensagem do grupo "
                "ou peça para a logística lançar na página Separação de pedidos.")
    else:
        st.info("Digite o número do pedido (se a separação já foi lançada) ou cole a mensagem do grupo para começar.")
    st.stop()
if grupo_sep is not None:
    st.success(f"Pedido {grupo_sep['pedido']}: caixas e volumes da separação"
               + (f" (conferido por {grupo_sep['separador']})" if grupo_sep.get("separador") else "")
               + ". A mensagem abaixo já está pronta para copiar.")

# ---------------------------------------------------------------- pedido
arquivo = upload
origem = "arquivo enviado"
if arquivo is None and numero:
    pasta = config.pasta_pedidos()
    caminho = leitor_pedido.localizar_pdf(pasta, numero) if pasta.exists() else None
    if caminho is None:
        st.warning(f"PDF do pedido {numero} não encontrado em {pasta}. Envie o arquivo ao lado.")
        st.stop()
    arquivo, origem = str(caminho), caminho.name

try:
    pedido = ler_pedido_enviado(arquivo.getvalue()) if upload is not None \
        else ler_pedido_salvo(arquivo, mtime(arquivo))
except Exception as erro:
    st.error(f"Não foi possível ler o pedido ({type(erro).__name__}): {erro or 'formato do PDF não reconhecido'}")
    st.stop()

if grupo["pedido"] and pedido["numero_pedido"] != grupo["pedido"]:
    st.error(
        f"A mensagem do grupo é do pedido {grupo['pedido']}, mas o PDF é do pedido "
        f"{pedido['numero_pedido']}. Confira antes de continuar."
    )

tipos = {
    "NOSSO_CARRO": "Nosso Carro", "TRANSPORTADORA": "Transportadora",
    "MARKETING": "Marketing", "FUNCIONARIO": "Funcionário", None: "não identificado",
}
c1, c2, c3, c4 = st.columns(4)
c1.metric("Pedido", pedido["numero_pedido"])
c1.caption(origem)
c2.metric("Destino", f"{pedido['cidade']}/{pedido['uf']}")
c3.metric("Volumes", grupo["total_volumes"])
c3.caption(f"Envio: {tipos[grupo['tipo']]}")
c4.metric("Valor do pedido", f"R$ {mensagem._moeda(pedido['valor_total'] or 0)}")

if grupo["tipo"] and grupo["tipo"] != "TRANSPORTADORA":
    st.info(f"A mensagem indica envio por **{tipos[grupo['tipo']]}**: normalmente não precisa de cotação.")
if pedido["transportadora"]:
    st.caption(f"Transportadora já informada no pedido: {pedido['transportadora']}")

for aviso in grupo["avisos"] + pedido["problemas"]:
    st.warning(aviso)

# ---------------------------------------------------------------- mensagem
texto, avisos_msg = mensagem.montar(pedido, grupo, medidas)
for aviso in avisos_msg:
    st.warning(aviso)

st.subheader("Mensagem para as transportadoras")
st.caption("Use o ícone de copiar no canto do quadro. Se precisar ajustar, edite no WhatsApp antes de enviar.")
st.code(texto, language=None)

# ---------------------------------------------------------------- transportadoras
st.subheader(f"Transportadoras para {pedido['uf']}")
caminho_fretes, _ = config.planilha_fretes(para_ler=True)
resumo = carregar_historico(str(caminho_fretes), mtime(caminho_fretes), pedido["uf"]) \
    if caminho_fretes else pd.DataFrame()
tabela = sugestoes.montar(
    cobertura["atendimento"].get(pedido["uf"], []), resumo,
    colunas_tabela=cobertura.get("transportadoras"),
)
# 26/11 (usuário, item 11): previsão do valor pelo histórico das respostas
try:
    base_cot = carregar_base_cotacoes(str(caminho_fretes), mtime(caminho_fretes)) if caminho_fretes else None
except Exception:      # planilha fora do ar ou sem a aba: a tabela sai sem a previsão
    base_cot = None
tabela = sugestoes.com_previsao(tabela, base_cot, pedido["uf"], grupo.get("total_volumes"))
fixa = sugestoes.transportadora_fixa(pedido.get("nome_cliente"))
if fixa:        # 03/12 (usuário): Exemplar só cota com a Mistral
    tabela = sugestoes.so_a_transportadora(tabela, fixa)
    st.info(f"Cliente {pedido.get('nome_cliente')}: a cotação é só com a **{fixa.title()}** "
            "(regra do faturamento para este cliente).")
st.dataframe(
    tabela, hide_index=True, width="stretch",
    column_config={
        "Previsão (R$)": st.column_config.NumberColumn(
            format="R$ %.2f", help="Valor provável: R$ por volume típico (mediana) desta transportadora em pedidos "
                                   "parecidos, vezes os volumes deste pedido. É estimativa: vale a resposta dela."),
        "Faixa provável": st.column_config.TextColumn(help="Entre os 25% mais baratos e os 25% mais caros do histórico."),
        "Cotações": st.column_config.NumberColumn(format="%d"),
        "Escolhida": st.column_config.NumberColumn(format="%d"),
        "Prazo médio (dias)": st.column_config.NumberColumn(format="%.1f"),
        "R$ por volume": st.column_config.NumberColumn(format="R$ %.2f", help="Mediana das propostas desta UF"),
    },
)
st.caption(
    f"Só aparecem as transportadoras em uso (lista em src/cotacao/config.py). "
    f"Situação lida da tabela ({origem_tabela}); cotações e escolhas vêm do histórico da planilha "
    f"FRETES MENSAIS para pedidos deste estado. A sugestão não garante disponibilidade: a escolha é sua. "
    f"A previsão usa as respostas já gravadas (de preferência pedidos do mesmo estado com volumes parecidos); "
    f"sem pelo menos {sugestoes.MIN_COTACOES} cotações parecidas, fica em branco."
)

lembrete_descontos(list(tabela["Transportadora"]) if not tabela.empty else list(config.TRANSPORTADORAS_ATIVAS))

# ---------------------------------------------------------------- registro da cotação
st.subheader("Registrar cotação")
with registro.conectar() as conn_reg:
    ja = registro.cotacao(conn_reg, pedido["numero_pedido"])
    ja_pedidas = [p["transportadora"] for p in registro.propostas(conn_reg, pedido["numero_pedido"])]
if ja:
    st.caption(f"Cotação deste pedido registrada em {ja['criada_em'][:16].replace('T', ' ')} para: "
               f"{', '.join(ja_pedidas)}"
               + (f". Escolhida: **{ja['escolhida']}**." if ja["escolhida"] else ". Respostas na página Cotacoes em aberto."))
if not pode_gravar(REGISTRAR_COTACOES):
    st.info("Só consulta: registrar cotação precisa da permissão \"Registrar cotações\" no portal "
            "(ou usar o computador do faturamento).")
else:
    nao_sugeridas = ("não atende", "fora da tabela", "Bloqueada")
    opcoes = list(tabela["Transportadora"]) if not tabela.empty else (
        [fixa] if fixa else list(config.TRANSPORTADORAS_ATIVAS))
    padrao = [t for t, sit in zip(tabela.get("Transportadora", []), tabela.get("Situação na tabela", []))
              if not str(sit).startswith(nao_sugeridas) and t not in ja_pedidas]
    with st.form(f"registrar_{pedido['numero_pedido']}"):
        escolhidas = st.multiselect("Pedi cotação para", opcoes, default=padrao,
                                    help="Marque para quem você mandou a mensagem.")
        if st.form_submit_button("Registrar cotação", type="primary"):
            if not escolhidas:
                st.warning("Escolha ao menos uma transportadora.")
            else:
                with registro.conectar() as conn_reg:
                    novas = registro.registrar_cotacao(
                        conn_reg, pedido["numero_pedido"], escolhidas, ordem=grupo.get("ordem"),
                        tipo_envio=grupo.get("tipo"), cidade=pedido.get("cidade"), uf=pedido.get("uf"),
                        volumes=grupo.get("total_volumes"),
                        peso_kg=(grupo.get("total_volumes") or 0) * config.KG_POR_CAIXA,
                        valor_pedido=float(pedido["valor_total"] or 0),
                    )
                st.success(f"Cotação registrada para: {', '.join(novas)}." if novas
                           else "Essas transportadoras já estavam registradas para este pedido.")

with st.expander("Detalhes lidos do pedido"):
    st.write({k: v for k, v in pedido.items() if k not in ("itens", "problemas")})
    st.dataframe(pd.DataFrame(pedido["itens"]), hide_index=True, width="stretch")
