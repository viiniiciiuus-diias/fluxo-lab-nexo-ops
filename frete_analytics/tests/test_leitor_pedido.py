"""Leitor do PDF do pedido: pedido de duas páginas (11/11, pedido 353694).

Página falsa que imita o pdfplumber (palavras com posição), com as posições
reais do pedido 353694 e textos sintéticos:
- página 1 sem o rodapé "Valor" (os totais só vêm na última página);
- página 2 com o título "Qtd.UM" grudado e o UM fora do lugar.
"""
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import leitor_pedido as lp  # noqa: E402


def w(texto, x0, top, largura=None):
    largura = largura or 5.5 * len(texto)
    return {"text": texto, "x0": x0, "x1": x0 + largura, "top": top, "bottom": top + 8}


class Pagina:
    def __init__(self, palavras, altura=841.9):
        self.palavras, self.height, self.width = palavras, altura, 595.0

    def extract_words(self, **_):
        return self.palavras

    def crop(self, caixa):
        x0, y0, x1, y1 = caixa
        return Pagina([p for p in self.palavras if y0 <= p["top"] < y1 and x0 <= p["x0"] < x1], self.height)


def cabecalho(top, separado=True):
    linha = [w("Item", 31.1, top), w("Produto", 51.6, top), w("Descrição", 124.1, top)]
    if separado:
        linha += [w("UM", 295.0, top, 12.4), w("Qtd.", 313.5, top)]
    else:                                         # página 2: "Qtd.UM" numa palavra só
        linha += [w("Qtd.UM", 313.5, top, 26.0)]
    return linha + [w("Preço", 386.5, top), w("Total", 453.1, top), w("%", 507.4, top), w("%", 541.6, top)]


def item(n, top, codigo, desc, qtd, preco, total):
    return [w(f"{n:02d}", 31.1, top, 9), w(codigo, 51.6, top), w(desc, 124.1, top), w("UN", 295.0, top, 11),
            w(qtd, 331.3, top), w(preco, 386.5, top), w(total, 453.1, top), w("0,0", 507.4, top),
            w("0,0", 541.6, top)]


def test_pedido_de_duas_paginas():
    p1 = Pagina(cabecalho(177.3) + item(1, 190, "PA17LUMA.0002", "CREATINA EXEMPLO", "40", "63,9600", "2.558,40")
                + item(2, 210, "PA16LUMA.0002", "COLAGENO EXEMPLO", "1", "80,7075", "80,71")
                + [w("Obs", 20.0, 722.0, 14), w(".:", 34.0, 723.0, 6), w("Local", 60.0, 723.0),
                   w("Página:", 20.0, 746.0), w("1", 60.0, 746.0, 5)])
    p2 = Pagina(cabecalho(111.7, separado=False)
                + item(3, 125, "PA14ORLV.0023", "WHEY EXEMPLO", "1", "25,4575", "25,46")
                + [w("Valor", 156.2, 136.0), w("Frete", 177.8, 136.0), w("0,00", 300.1, 136.0)])
    itens1, colunas = lp._itens(p1)
    itens2, _ = lp._itens(p2, colunas)
    assert [(i["item"], i["codigo_produto"], i["quantidade"], i["total"]) for i in itens1 + itens2] == [
        (1, "PA17LUMA.0002", Decimal("40"), Decimal("2558.40")),
        (2, "PA16LUMA.0002", Decimal("1"), Decimal("80.71")),
        (3, "PA14ORLV.0023", Decimal("1"), Decimal("25.46")),
    ]
    assert all(i["um"] == "UN" for i in itens1 + itens2)


def test_pagina_sem_tabela_de_itens():
    assert lp._itens(Pagina([w("Observações", 20, 100)]), (1, 2)) == ([], (1, 2))


def test_localizar_pdf_pela_lista_guardada_da_pasta(tmp_path):
    """15/12: a lista da pasta PEDIDOS é guardada (rede lenta); vale a maior versão; PDF salvo depois da lista também é achado."""
    from cotacao import leitor_pedido as lp
    (tmp_path / "pedido_123.pdf").write_bytes(b"%PDF")
    (tmp_path / "pedido_123_v3.pdf").write_bytes(b"%PDF")
    (tmp_path / "pedido_123_v2.pdf").write_bytes(b"%PDF")
    (tmp_path / "pedido_1234.pdf").write_bytes(b"%PDF")
    assert lp.localizar_pdf(tmp_path, 123).name == "pedido_123_v3.pdf"
    assert lp.localizar_pdf(tmp_path, 1234).name == "pedido_1234.pdf"
    assert lp.localizar_pdf(tmp_path, 999) is None
    (tmp_path / "pedido_999.pdf").write_bytes(b"%PDF")      # salvo depois: ainda não está na lista guardada
    assert lp.localizar_pdf(tmp_path, 999).name == "pedido_999.pdf"
    assert lp.localizar_pdf(tmp_path / "nao_existe", 123) is None
