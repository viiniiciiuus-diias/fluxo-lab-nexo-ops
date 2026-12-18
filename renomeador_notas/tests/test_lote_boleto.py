"""Lote de boletos num PDF só (10/12/2026). PDFs FICTÍCIOS, gerados no teste.

O texto imita o layout atual do Banco visto nos boletos reais (sem dado real):
"RECIBO DO PAGADOR", "Pagador: <nome> - CNPJ ...", "01 000<NF><parcela>" + "DM"
e a linha digitável.

Rodar com:  venv\\Scripts\\python -m pytest tests
"""
import os
import shutil
import sys
from pathlib import Path

import fitz
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lote_boleto  # noqa: E402
import renomear_notas as rn  # noqa: E402

CLIENTES = {
    281234: "CLIENTE FICTICIO ALFA LTDA",
    281235: "CLIENTE FICTICIO BETA LTDA",
    281236: "CLIENTE FICTICIO GAMA LTDA",
}


def texto_boleto(nf, parcela, cliente=None, linha=None):
    cliente = cliente or CLIENTES.get(nf, "CLIENTE FICTICIO LTDA")
    linha = linha or (
        f"34191.09008  00{nf % 1000:03d}.{parcela:02d}2773  70729.310006  6  "
        f"171400004065{parcela:02d}"
    )
    return (
        "RECIBO DO PAGADOR\n"
        f"Pagador: {cliente} - CNPJ 11.222.333/0001-81\n"
        "Numero do Documento Especie Doc.\n"
        f"01 000{nf}{parcela:02d}\nDM\n"
        f"{linha}\n"
    )


def boletos(*especificacao):
    """boletos((281234, 3), (281235, 1)) -> textos das páginas (uma por parcela)."""
    textos = []
    for nf, parcelas in especificacao:
        textos += [texto_boleto(nf, p) for p in range(1, parcelas + 1)]
    return textos


def gerar_pdf(caminho, paginas):
    with fitz.open() as pdf:
        for texto in paginas:
            pagina = pdf.new_page()
            pagina.insert_text((40, 60), texto, fontsize=9)
        pdf.save(caminho)
    return str(caminho)


def analisar(textos):
    return rn.analisar_lote_boleto(textos)


def paginas_de(caminho):
    with fitz.open(caminho) as pdf:
        return len(pdf)


@pytest.fixture
def pastas(tmp_path, monkeypatch):
    temp, boletos_rede = tmp_path / "TEMP", tmp_path / "BOLETOS"
    for p in (temp, boletos_rede):
        p.mkdir()
    monkeypatch.setattr(rn, "PASTA", str(temp))
    monkeypatch.setattr(rn, "PASTA_LOTES", str(temp / "LOTES DANFE"))
    monkeypatch.setattr(rn, "REGISTRO_LOTES", str(temp / "LOTES DANFE" / "lotes_danfe.csv"))
    monkeypatch.setattr(rn, "PASTA_LOTES_BOLETO", str(temp / "LOTES BOLETO"))
    monkeypatch.setattr(rn, "REGISTRO_LOTES_BOLETO", str(temp / "LOTES BOLETO" / "lotes_boleto.csv"))
    monkeypatch.setattr(rn, "HISTORICO", str(temp / "historico_boletos.csv"))
    monkeypatch.setattr(rn, "LOG", str(tmp_path / "log.txt"))
    monkeypatch.setattr(rn, "DRY_RUN", False)
    monkeypatch.setattr(rn, "DRY_RUN_LOTE_BOLETO", False)
    monkeypatch.setattr(rn, "arquivo_estavel", lambda caminho: True)
    monkeypatch.setitem(rn.DESTINOS, "BOLETOS", str(boletos_rede))
    return temp, boletos_rede, tmp_path / "log.txt"


# ---------- análise (sem gravar nada) ----------

def test_agrupa_paginas_por_nf_e_parcela():
    r = analisar(boletos((281234, 3), (281235, 1), (281236, 2)))
    assert r["problemas"] == []
    assert [(g["nf"], g["paginas"], g["parcelas"]) for g in r["grupos"]] == [
        ("281234", [1, 2, 3], [1, 2, 3]),
        ("281235", [4], [1]),
        ("281236", [5, 6], [1, 2]),
    ]
    assert r["grupos"][0]["razao"] == CLIENTES[281234]


def test_nao_exige_comecar_na_parcela_1():
    # Visto nos boletos reais: notas com entrada paga à parte (parcelas 2, 3, 4).
    textos = [texto_boleto(281234, p) for p in (2, 3, 4)] + boletos((281235, 1))
    r = analisar(textos)
    assert r["problemas"] == []
    assert r["grupos"][0]["parcelas"] == [2, 3, 4]


def test_nf_que_volta_mais_adiante_e_problema():
    r = analisar(boletos((281234, 1), (281235, 1), (281234, 1)))
    assert any("aparece de novo" in p for p in r["problemas"])


def test_parcela_impressa_duas_vezes_e_problema():
    textos = boletos((281234, 2)) + [texto_boleto(281234, 2)] + boletos((281235, 1))
    r = analisar(textos)
    assert any("linha digitável" in p for p in r["problemas"])
    assert any("parcela 02 repetida" in p for p in r["problemas"])


def test_pagina_que_nao_e_boleto_e_problema():
    textos = boletos((281234, 1)) + ["DANFE\nN. 000281235\n"] + boletos((281235, 1))
    r = analisar(textos)
    assert any("página 2" in p and "não é boleto" in p for p in r["problemas"])


def test_pagador_diferente_na_mesma_nf_e_problema():
    textos = [texto_boleto(281234, 1), texto_boleto(281234, 2, cliente="OUTRO FICTICIO")]
    textos += boletos((281235, 1))
    r = analisar(textos)
    assert any("pagador diferente" in p for p in r["problemas"])


def test_parcelas_texto():
    assert lote_boleto.parcelas_texto([1, 2, 10]) == "01, 02, 10"
    assert lote_boleto.parcelas_texto([None]) == "?"


# ---------- separação de verdade (pastas temporárias) ----------

def test_separa_lote_na_pasta_boletos(pastas):
    temp, rede, _ = pastas
    lote = gerar_pdf(temp / "boletos do dia.pdf", boletos((281234, 3), (281235, 1), (281236, 2)))
    rn.processar_pdf(lote)

    assert paginas_de(rede / f"{CLIENTES[281234]} NF 281234 3B.pdf") == 3
    assert paginas_de(rede / f"{CLIENTES[281235]} NF 281235 1B.pdf") == 1
    assert paginas_de(rede / f"{CLIENTES[281236]} NF 281236 2B.pdf") == 2
    # Nada sobra em C:\TEMP: o lote foi guardado (não apagado) em LOTES BOLETO.
    assert not os.path.exists(lote)
    assert [f for f in os.listdir(temp) if f.endswith(".pdf")] == []
    guardados = os.listdir(temp / "LOTES BOLETO")
    assert any(f.startswith("LOTE ") and f.endswith("boletos do dia.pdf") for f in guardados)
    registro = (temp / "LOTES BOLETO" / "lotes_boleto.csv").read_text(encoding="utf-8")
    assert "281234 281235 281236" in registro
    historico = (temp / "historico_boletos.csv").read_text(encoding="utf-8")
    assert f"{CLIENTES[281234]};281234;3B" in historico
    assert historico.count("\n") == 3


def test_mesmo_lote_nao_e_separado_duas_vezes(pastas):
    temp, rede, log = pastas
    lote = gerar_pdf(temp / "lote.pdf", boletos((281234, 1), (281235, 1)))
    copia = temp.parent / "copia.pdf"
    shutil.copyfile(lote, copia)
    rn.processar_pdf(lote)
    for f in os.listdir(rede):
        os.remove(rede / f)  # mesmo que os boletos tenham saído da pasta
    shutil.copyfile(copia, temp / "lote de novo.pdf")
    rn.processar_pdf(str(temp / "lote de novo.pdf"))

    assert os.listdir(rede) == []
    assert any(f.startswith("REPETIDO ") for f in os.listdir(temp / "LOTES BOLETO"))
    assert "já foi separado" in log.read_text(encoding="utf-8")


def test_modo_teste_so_mostra_a_previa(pastas, monkeypatch):
    temp, rede, log = pastas
    monkeypatch.setattr(rn, "DRY_RUN_LOTE_BOLETO", True)
    lote = gerar_pdf(temp / "lote.pdf", boletos((281234, 2), (281235, 1)))
    rn.processar_pdf(lote)

    assert os.path.exists(lote)
    assert os.listdir(rede) == []
    texto = log.read_text(encoding="utf-8")
    assert "páginas 1-2 -> NF 281234 (parcelas 01, 02)" in texto
    assert "[TESTE] LOTE DE BOLETOS" in texto


def test_lote_com_problema_fica_como_esta(pastas):
    temp, rede, log = pastas
    lote = gerar_pdf(temp / "lote.pdf", boletos((281234, 1), (281235, 1), (281234, 1)))
    rn.processar_pdf(lote)

    assert os.path.exists(lote)
    assert os.listdir(rede) == []
    assert "NÃO foi separado" in log.read_text(encoding="utf-8")


def test_boleto_que_ja_existe_nao_e_sobrescrito(pastas):
    temp, rede, log = pastas
    existente = rede / f"{CLIENTES[281234]} NF 281234 2B.pdf"
    existente.write_bytes(b"boleto salvo antes")
    lote = gerar_pdf(temp / "lote.pdf", boletos((281234, 2), (281235, 1)))
    rn.processar_pdf(lote)

    assert existente.read_bytes() == b"boleto salvo antes"
    assert paginas_de(rede / f"{CLIENTES[281235]} NF 281235 1B.pdf") == 1
    assert "já existe" in log.read_text(encoding="utf-8")
    assert not os.path.exists(lote)


def test_rede_fora_lote_fica_e_nova_tentativa_completa(pastas, monkeypatch):
    temp, rede, log = pastas
    fora = temp.parent / "REDE FORA"
    monkeypatch.setitem(rn.DESTINOS, "BOLETOS", str(fora))
    lote = gerar_pdf(temp / "lote.pdf", boletos((281234, 2), (281235, 1)))
    rn.processar_pdf(lote)
    assert os.path.exists(lote)  # fica para nova tentativa
    assert "nova tentativa" in log.read_text(encoding="utf-8")

    monkeypatch.setitem(rn.DESTINOS, "BOLETOS", str(rede))
    rn.processar_pdf(lote)
    assert paginas_de(rede / f"{CLIENTES[281234]} NF 281234 2B.pdf") == 2
    assert paginas_de(rede / f"{CLIENTES[281235]} NF 281235 1B.pdf") == 1
    assert not os.path.exists(lote)
    # O histórico não registra o mesmo boleto duas vezes.
    assert (temp / "historico_boletos.csv").read_text(encoding="utf-8").count("\n") == 2


def test_boleto_avulso_de_varias_parcelas_continua_igual(pastas):
    temp, rede, _ = pastas
    avulso = gerar_pdf(temp / "boleto.pdf", boletos((281234, 3)))
    rn.processar_pdf(avulso)

    assert paginas_de(rede / f"{CLIENTES[281234]} NF 281234 3B.pdf") == 3
    assert not (temp / "LOTES BOLETO").exists()


def test_arquivo_na_pasta_de_lotes_de_boleto_e_ignorado(pastas):
    temp, rede, _ = pastas
    (temp / "LOTES BOLETO").mkdir()
    lote = gerar_pdf(temp / "LOTES BOLETO" / "lote.pdf", boletos((281234, 1), (281235, 1)))
    rn.processar_pdf(lote)

    assert os.path.exists(lote)
    assert os.listdir(rede) == []
