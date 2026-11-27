from decimal import Decimal

import pytest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao.rateio import calcular_rateio  # noqa: E402  (vindo do projeto rateio_frete, testes originais)


@pytest.mark.parametrize(
    "valor_frete, valores_notas, resultado_esperado",
    [
        (
            Decimal("170.00"),
            [
                Decimal("4558.81"),
                Decimal("5737.04"),
            ],
            [
                Decimal("75.27"),
                Decimal("94.73"),
            ],
        ),
        (
            Decimal("360.13"),
            [
                Decimal("2002.59"),
                Decimal("281.44"),
            ],
            [
                Decimal("315.75"),
                Decimal("44.38"),
            ],
        ),
        (
            Decimal("130.00"),
            [
                Decimal("2398.80"),
                Decimal("2277.60"),
            ],
            [
                Decimal("66.68"),
                Decimal("63.32"),
            ],
        ),
    ],
)
def test_rateio(
    valor_frete,
    valores_notas,
    resultado_esperado,
):
    resultado = calcular_rateio(
        valor_frete,
        valores_notas,
    )

    assert resultado == resultado_esperado


def test_nao_pode_ratear_sem_notas():
    with pytest.raises(ValueError):
        calcular_rateio(
            Decimal("100.00"),
            [],
        )


@pytest.mark.parametrize(
    "valor_frete, valores_notas",
    [
        (
            Decimal("0.00"),
            [Decimal("100.00")],
        ),
        (
            Decimal("-10.00"),
            [Decimal("100.00")],
        ),
    ],
)
def test_frete_invalido(
    valor_frete,
    valores_notas,
):
    with pytest.raises(ValueError):
        calcular_rateio(
            valor_frete,
            valores_notas,
        )


@pytest.mark.parametrize(
    "valores_notas",
    [
        [
            Decimal("0.00"),
            Decimal("100.00"),
        ],
        [
            Decimal("-50.00"),
            Decimal("100.00"),
        ],
    ],
)
def test_notas_invalidas(valores_notas):
    with pytest.raises(ValueError):
        calcular_rateio(
            Decimal("100.00"),
            valores_notas,
        )


def test_rateio_fecha_o_total():
    resultado = calcular_rateio(
        Decimal("100.00"),
        [
            Decimal("1.00"),
            Decimal("1.00"),
            Decimal("1.00"),
        ],
    )

    assert resultado == [
        Decimal("33.33"),
        Decimal("33.33"),
        Decimal("33.34"),
    ]

    assert sum(resultado) == Decimal("100.00")


# --- juntado ao frete_analytics (06/11): salvar e usar no atualizador da planilha ---

def test_salvar_listar_cancelar(tmp_path):
    from cotacao import rateio, registro
    conn = registro.conectar(tmp_path / "cot.db")
    rid = rateio.salvar(conn, Decimal("170.00"), [(281287, 4558.81), (281288, 5737.04)], "kronos", "mesma viagem")
    assert rateio.valores_por_nf(conn) == {281287: (75.27, rid, "KRONOS"), 281288: (94.73, rid, "KRONOS")}
    assert rateio.listar(conn)[0]["nfs"] == "281287, 281288"
    with pytest.raises(ValueError):
        rateio.salvar(conn, 100, [(1, 10), (1, 20)])               # NF repetida
    rateio.cancelar(conn, rid)
    assert rateio.valores_por_nf(conn) == {} and rateio.listar(conn) == []
    assert conn.execute("SELECT COUNT(*) FROM rateio_notas").fetchone()[0] == 2   # nada apagado


def test_previa_usa_o_valor_rateado(tmp_path):
    import sqlite3
    from datetime import date

    import pandas as pd

    from cotacao import atualizador, rateio, registro
    fat = sqlite3.connect(tmp_path / "fat.db")
    fat.executescript("""
        CREATE TABLE v_frete_nf (numero INTEGER, data TEXT, status TEXT, venda INTEGER, destinatario TEXT,
            documento_destinatario TEXT, cidade_dest TEXT, uf_dest TEXT, cep TEXT, valor_total REAL,
            transportadora TEXT, transportadora_xml TEXT, mod_frete TEXT, volumes INTEGER, volumes_xml INTEGER,
            cce_sequencia INTEGER, chave_nfe TEXT);
        CREATE TABLE pedidos_pdf (numero INTEGER, versao INTEGER, data TEXT, cnpj_cliente TEXT, valor_total REAL, erro TEXT);
    """)
    ch = "35261111444777000161550010002812871000000000"
    for nf, valor in ((281287, 4558.81), (281288, 5737.04)):
        fat.execute("INSERT INTO v_frete_nf VALUES (?, '2026-11-06', 'AUTORIZADA', 1, 'C', '1', 'X', 'RS', '1', ?, "
                    "'KRONOS TRANSPORTES', '', '0', 1, 1, NULL, ?)", (nf, valor, ch))
    fat.commit()
    cot = registro.conectar(tmp_path / "cot.db")
    rid = rateio.salvar(cot, 170, [(281287, 4558.81), (281288, 5737.04)], "KRONOS")
    lf, _, _ = atualizador.montar_previa(pd.DataFrame({"NF": [], "DATA": [], "TRANSPORTADORA": []}),
                                         pd.DataFrame({"Pedido": []}), fat, cot,
                                         desde=date(2026, 11, 1), ate=date(2026, 11, 30))
    por_nf = lf.set_index("NF")
    assert (por_nf.loc[281287, "VALOR DO FRETE"], por_nf.loc[281288, "VALOR DO FRETE"]) == (75.27, 94.73)
    assert f"frete rateado (rateio nº {rid})" in por_nf.loc[281287, "avisos"]
