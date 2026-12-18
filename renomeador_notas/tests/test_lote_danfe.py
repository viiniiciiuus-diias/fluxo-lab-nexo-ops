"""Lote de DANFEs num PDF só (10/12/2026). PDFs FICTÍCIOS, gerados no teste.

Rodar com:  venv\\Scripts\\python -m pytest tests
"""
import os
import sys
from pathlib import Path

import fitz
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import lote_danfe  # noqa: E402
import renomear_notas as rn  # noqa: E402

MATRIZ = "11.444.777/0001-61"
FILIAL = "11.444.777/0002-42"
CLIENTE = "11.222.333/0001-81"  # fictício


def chave(nf, cnpj=MATRIZ):
    digitos = f"3526{12}{cnpj.replace('.', '').replace('/', '').replace('-', '')}55001{nf:09d}1123456789"
    assert len(digitos) == 44
    return " ".join(digitos[i:i + 4] for i in range(0, 44, 4))


def texto_pagina(nf, folha, total, cnpj=MATRIZ, nf_na_chave=None):
    return (
        f"DANFE\nN. {nf:09d}\nSERIE 1\nFOLHA {folha:02d}/{total:02d}\n"
        f"{chave(nf_na_chave or nf, cnpj)}\nEMITENTE TESTE LTDA\n{cnpj}\n"
        f"DESTINATARIO FICTICIO\n{CLIENTE}\n"
    )


def gerar_pdf(caminho, paginas):
    """paginas = lista de textos, um por página."""
    with fitz.open() as pdf:
        for texto in paginas:
            pagina = pdf.new_page()
            pagina.insert_text((40, 60), texto, fontsize=9)
        pdf.save(caminho)
    return str(caminho)


def notas(*especificacao, cnpj=MATRIZ):
    """notas((281234, 2), (281235, 1)) -> textos das páginas, em ordem."""
    textos = []
    for nf, total in especificacao:
        textos += [texto_pagina(nf, i, total, cnpj) for i in range(1, total + 1)]
    return textos


@pytest.fixture
def pastas(tmp_path, monkeypatch):
    temp, bkp, nut = tmp_path / "TEMP", tmp_path / "BKP", tmp_path / "NUT"
    for p in (temp, bkp, nut):
        p.mkdir()
    monkeypatch.setattr(rn, "PASTA", str(temp))
    monkeypatch.setattr(rn, "PASTA_LOTES", str(temp / "LOTES DANFE"))
    monkeypatch.setattr(rn, "REGISTRO_LOTES", str(temp / "LOTES DANFE" / "lotes_danfe.csv"))
    monkeypatch.setattr(rn, "LOG", str(tmp_path / "log.txt"))
    monkeypatch.setattr(rn, "DRY_RUN", False)
    monkeypatch.setattr(rn, "DRY_RUN_LOTE", False)
    monkeypatch.setattr(rn, "arquivo_estavel", lambda caminho: True)
    monkeypatch.setitem(rn.DESTINOS, "TEMP_BKP", str(bkp))
    monkeypatch.setitem(rn.DESTINOS, "NOTAS_FITORA", str(nut))
    return temp, bkp, nut, tmp_path / "log.txt"


def paginas_de(caminho):
    with fitz.open(caminho) as pdf:
        return [p.get_text() for p in pdf]


# ---------- análise (sem gravar nada) ----------

def test_agrupa_paginas_por_nf():
    r = lote_danfe.analisar(notas((281234, 2), (281235, 1), (281236, 3)))
    assert r["problemas"] == []
    assert [(g["nf"], g["paginas"]) for g in r["grupos"]] == [
        ("000281234", [1, 2]), ("000281235", [3]), ("000281236", [4, 5, 6])]
    assert {g["emitente"] for g in r["grupos"]} == {MATRIZ}


def test_pagina_sem_numero_e_problema():
    textos = notas((281234, 1)) + ["pagina em branco"] + notas((281235, 1))
    r = lote_danfe.analisar(textos)
    assert any("página 2" in p for p in r["problemas"])


def test_nf_repetida_fora_de_ordem_e_problema():
    textos = notas((281234, 1), (281235, 1)) + [texto_pagina(281234, 1, 1)]
    assert any("aparece de novo" in p for p in lote_danfe.analisar(textos)["problemas"])


def test_folha_faltando_e_problema():
    # NF de 3 folhas com a folha 02 faltando.
    textos = [texto_pagina(281234, 1, 3), texto_pagina(281234, 3, 3)] + notas((281235, 1))
    assert any("não fecham" in p for p in lote_danfe.analisar(textos)["problemas"])


def test_numero_diferente_da_chave_e_problema():
    textos = [texto_pagina(281234, 1, 1, nf_na_chave=281299)] + notas((281235, 1))
    assert any("chave" in p for p in lote_danfe.analisar(textos)["problemas"])


def test_faixa():
    assert lote_danfe.faixa([4]) == "4"
    assert lote_danfe.faixa([1, 2, 3]) == "1-3"


# ---------- separação de verdade (em pastas temporárias) ----------

def test_separa_lote_da_matriz(pastas):
    temp, bkp, _, _ = pastas
    lote = gerar_pdf(temp / "danfe.pdf", notas((281234, 2), (281235, 1)))
    rn.processar_pdf(lote)

    for nome, total in (("NF 000281234.pdf", 2), ("NF 000281235.pdf", 1)):
        assert (temp / nome).exists() and (bkp / nome).exists()
        assert len(paginas_de(temp / nome)) == total
    assert all("000281234" in t for t in paginas_de(temp / "NF 000281234.pdf"))

    # original guardado, não apagado; hash registrado
    assert not (temp / "danfe.pdf").exists()
    guardados = os.listdir(temp / "LOTES DANFE")
    assert any(n.startswith("LOTE ") and n.endswith("danfe.pdf") for n in guardados)
    registro = (temp / "LOTES DANFE" / "lotes_danfe.csv").read_text(encoding="utf-8")
    assert lote_danfe.hash_arquivo(temp / "LOTES DANFE" / [n for n in guardados if n.endswith(".pdf")][0]) in registro


def test_lote_da_filial_vai_para_fitora(pastas):
    temp, _, nut, _ = pastas
    lote = gerar_pdf(temp / "lote.pdf", notas((29929, 1), (29930, 2), cnpj=FILIAL))
    rn.processar_pdf(lote)
    assert sorted(os.listdir(nut)) == ["NF 29929.pdf", "NF 29930.pdf"]
    assert not (temp / "NF 29929.pdf").exists()


def test_mesmo_lote_nao_e_separado_duas_vezes(pastas):
    temp, bkp, _, log = pastas
    conteudo = Path(gerar_pdf(temp.parent / "original.pdf", notas((281234, 1), (281235, 1)))).read_bytes()
    (temp / "lote.pdf").write_bytes(conteudo)
    rn.processar_pdf(str(temp / "lote.pdf"))
    # o mesmo arquivo cai de novo na pasta (copiado de volta), já sem as notas
    for nome in ("NF 000281234.pdf", "NF 000281235.pdf"):
        (temp / nome).unlink()
    (temp / "lote.pdf").write_bytes(conteudo)
    rn.processar_pdf(str(temp / "lote.pdf"))

    assert not (temp / "NF 000281234.pdf").exists()  # não separou de novo
    assert any(n.startswith("REPETIDO ") for n in os.listdir(temp / "LOTES DANFE"))
    assert "já foi separado" in log.read_text(encoding="utf-8")


def test_dry_run_so_mostra_previa(pastas, monkeypatch):
    temp, bkp, _, log = pastas
    monkeypatch.setattr(rn, "DRY_RUN_LOTE", True)
    lote = gerar_pdf(temp / "lote.pdf", notas((281234, 2), (281235, 1)))
    rn.processar_pdf(lote)

    assert sorted(os.listdir(temp)) == ["lote.pdf"]  # nada criado, nada renomeado
    assert os.listdir(bkp) == []
    texto = log.read_text(encoding="utf-8")
    assert "páginas 1-2 -> NF 000281234 -> NF 000281234.pdf" in texto
    assert "páginas 3 -> NF 000281235" in texto
    assert "[TESTE]" in texto


def test_lote_com_problema_fica_como_esta(pastas):
    temp, bkp, _, log = pastas
    textos = notas((281234, 1)) + ["pagina sem numero"] + notas((281235, 1))
    rn.processar_pdf(gerar_pdf(temp / "lote.pdf", textos))
    assert sorted(os.listdir(temp)) == ["lote.pdf"]
    assert "NÃO foi separado" in log.read_text(encoding="utf-8")


def test_nota_que_ja_existe_nao_e_sobrescrita(pastas):
    temp, _, _, log = pastas
    gerar_pdf(temp / "NF 000281234.pdf", ["salva antes, sozinha"])
    rn.processar_pdf(gerar_pdf(temp / "lote.pdf", notas((281234, 1), (281235, 1))))
    assert paginas_de(temp / "NF 000281234.pdf")[0].startswith("salva antes")
    assert (temp / "NF 000281235.pdf").exists()
    assert "já existe NF 000281234.pdf" in log.read_text(encoding="utf-8")


def test_danfe_de_varias_folhas_continua_como_antes(pastas):
    temp, bkp, _, _ = pastas
    rn.processar_pdf(gerar_pdf(temp / "uma.pdf", notas((281234, 3))))
    assert (temp / "NF 000281234.pdf").exists() and (bkp / "NF 000281234.pdf").exists()
    assert len(paginas_de(temp / "NF 000281234.pdf")) == 3
    assert not (temp / "LOTES DANFE").exists()


def test_danfe_de_uma_pagina_continua_como_antes(pastas):
    temp, bkp, _, _ = pastas
    rn.processar_pdf(gerar_pdf(temp / "uma.pdf", notas((281234, 1))))
    assert (temp / "NF 000281234.pdf").exists() and (bkp / "NF 000281234.pdf").exists()


def test_arquivo_na_pasta_de_lotes_e_ignorado(pastas):
    temp, _, _, _ = pastas
    (temp / "LOTES DANFE").mkdir()
    lote = gerar_pdf(temp / "LOTES DANFE" / "LOTE x.pdf", notas((281234, 1), (281235, 1)))
    rn.processar_pdf(lote)
    assert os.path.exists(lote)
    assert not (temp / "NF 000281234.pdf").exists()
