"""NF do boleto (extrair_nf_boleto). Textos sintéticos no formato dos PDFs reais.

Rodar com:  venv\\Scripts\\python -m pytest tests
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import renomear_notas as rn  # noqa: E402


def layout_rotulo(valor):
    """Layout com rótulo 'Núm. do documento' e o valor na linha de baixo."""
    return (
        "Data do documento\n13/11/2026\nNúm. do documento\n"
        f"{valor}\nEspécie Doc.\nDM\nAceite\nN\n"
    )


def layout_valor(campo):
    """Layout em que o número vem depois de '(=) Valor do Documento'."""
    return f"(=) Valor do Documento\n16/11/2026\n{campo}\nDM\nN\n"


@pytest.mark.parametrize("campo, nf", [
    ("01 000281395", "281395"),      # matriz, parcela única (já funcionava)
    ("1  000033167", "033167"),      # filial, parcela única (era SEMNF)
    ("1  00003314701", "033147"),    # filial, várias parcelas (como antes)
])
def test_layout_valor_do_documento(campo, nf):
    assert rn.extrair_nf_boleto(layout_valor(campo)) == nf


@pytest.mark.parametrize("valor, nf", [
    ("281003", "281003"),
    ("000281359", "281359"),
    ("0002813250", "281325"),        # parcela única com 0 no fim (era SEMNF)
    ("29929", "29929"),              # NF da filial com 5 dígitos
    ("280459E", "280459"),           # letra da parcela no fim
])
def test_layout_rotulo(valor, nf):
    assert rn.extrair_nf_boleto(layout_rotulo(valor)) == nf


@pytest.mark.parametrize("valor", ["PD012754", "PDCAIXA", "PEDIDOCX"])
def test_boleto_de_pedido_nao_inventa_nf(valor):
    assert rn.extrair_nf_boleto(layout_rotulo(valor)) is None
