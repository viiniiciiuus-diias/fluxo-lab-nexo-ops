"""Tela: rateio de um frete entre várias notas (juntado do projeto rateio_frete)."""
import re
import sys
from decimal import Decimal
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

from cotacao import atualizador, config, rateio, registro  # noqa: E402
from utils.acesso import esta_maquina  # noqa: E402

st.set_page_config(page_title="Rateio de frete", page_icon="➗", layout="wide")
from utils.visual import cabecalho  # noqa: E402  (14/12: cabeçalho comum dos dois painéis)
cabecalho("Rateio de frete")
st.caption(
    "Para quando uma cotação vale para mais de uma nota: o frete é dividido na proporção do valor de cada NF "
    "(os centavos que sobram vão para a última, para a soma fechar). Salve o rateio e o atualizador da "
    "planilha usa o valor rateado no VALOR DO FRETE de cada NF."
)


def moeda(v):
    return f"R$ {Decimal(str(v)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


c1, c2 = st.columns([1, 1])
valor_frete = c1.number_input("Valor total do frete (R$)", min_value=0.0, step=0.01, format="%.2f")
transportadora = c2.selectbox("Transportadora", [""] + list(config.TRANSPORTADORAS_ATIVAS))
texto_nfs = st.text_input("Números das NFs", placeholder="ex.: 281287, 281288 281289",
                          help="Separe por vírgula ou espaço. Os valores vêm do banco do faturamento.")
observacao = st.text_input("Observação (opcional)", placeholder="ex.: mesma viagem, pedido 358531 + 353374")

numeros = sorted({int(n) for n in re.findall(r"\d{4,9}", texto_nfs)})
if not numeros:
    st.info("Informe o valor do frete e os números das notas.")
else:
    with atualizador.conectar_faturamento() as cf:
        achadas = pd.read_sql_query(
            f"SELECT numero AS nf, valor_total AS valor_nf, destinatario, uf_dest AS uf, transportadora "
            f"FROM v_frete_nf WHERE numero IN ({','.join('?' * len(numeros))}) AND status = 'AUTORIZADA'",
            cf, params=numeros,
        )
    faltam = [n for n in numeros if n not in set(achadas["nf"])]
    tabela = pd.concat([achadas, pd.DataFrame({"nf": faltam, "valor_nf": [None] * len(faltam)})], ignore_index=True)
    if faltam:
        st.warning(f"NF(s) não encontrada(s) no banco do faturamento (digite o valor): {', '.join(map(str, faltam))}")
    editado = st.data_editor(
        tabela.sort_values("nf"), hide_index=True, width="stretch", key="rateio_notas",
        disabled=["nf", "destinatario", "uf", "transportadora"],
        column_config={"nf": st.column_config.NumberColumn("NF", format="%d"),
                       "valor_nf": st.column_config.NumberColumn("Valor da NF (R$)", format="%.2f", min_value=0.0),
                       "destinatario": "Cliente", "uf": "UF", "transportadora": "Transportadora no XML"},
    )
    notas = [(int(r.nf), r.valor_nf) for r in editado.itertuples() if pd.notna(r.valor_nf)]
    try:
        valores = rateio.calcular_rateio(valor_frete, [v for _, v in notas])
        total = sum(Decimal(str(v)) for _, v in notas)
        resultado = pd.DataFrame({
            "NF": [nf for nf, _ in notas],
            "Valor da NF": [moeda(v) for _, v in notas],
            "Participação": [f"{Decimal(str(v)) / total * 100:.2f}%".replace(".", ",") for _, v in notas],
            "Frete rateado": [moeda(r) for r in valores],
        })
        st.subheader("Resultado")
        st.dataframe(resultado, hide_index=True, width="stretch")
        st.caption(f"Conferência: soma do rateio {moeda(sum(valores))} = frete {moeda(valor_frete)}.")
        if esta_maquina():
            if st.button("Salvar rateio", type="primary"):
                with registro.conectar() as conn:
                    rid = rateio.salvar(conn, valor_frete, notas, transportadora, observacao)
                st.success(f"Rateio nº {rid} salvo: o atualizador da planilha vai usar estes valores.")
        else:
            st.info("Pela rede é só consulta: salve o rateio no computador do faturamento.")
    except ValueError as erro:
        st.warning(str(erro))

st.divider()
st.subheader("Rateios salvos")
with registro.conectar() as conn:
    salvos = rateio.listar(conn)
if not salvos:
    st.caption("Nenhum rateio salvo.")
else:
    df = pd.DataFrame(salvos)
    df["valor_frete"] = df["valor_frete"].map(moeda)
    st.dataframe(df.rename(columns={"id": "Nº", "criado_em": "Criado em", "transportadora": "Transportadora",
                                    "valor_frete": "Frete", "observacao": "Observação", "nfs": "NFs",
                                    "notas": "Notas"}), hide_index=True, width="stretch")
    if esta_maquina():
        with st.form("cancelar_rateio"):
            alvo = st.selectbox("Desfazer um rateio (não apaga: marca como cancelado)", [None] + [s["id"] for s in salvos])
            if st.form_submit_button("Desfazer") and alvo:
                with registro.conectar() as conn:
                    rateio.cancelar(conn, alvo)
                st.rerun()
