"""Rascunho do e-mail de agendamento (18/11). Modelos inventados aqui (os reais ficam em data/)."""
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from cotacao import email_agendamento as em  # noqa: E402

LOJAS = {"nome": "Loja Teste", "para": "a@exemplo.com;b@exemplo.com", "cc": "",
         "assunto": "Confirmação de Agendamento | Loja Teste {cidade}",
         "corpo": "Prezados, {saudacao}!\n\nentrega agendada para o dia {data}\nNF-e nº: {nf}\n"
                  "Pedido do cliente nº: {oc}\nQuantidade: {quantidade}\nData Agendada: {data}"}
ATACADO = {"nome": "ATACADO S/A", "para": "nfe@exemplo.com",
           "assunto": "Nota Fiscal {nf} | ATACADO S/A",
           "corpo": "agendada para o dia {data_e_hora}\nQuantidade: {quantidade}\nData Agendada: {data_hora}"}
MANHA = datetime(2026, 11, 18, 9, 0)


def test_rascunho_por_loja_com_caixas():
    r = em.montar(LOJAS, 281376, "PCSM056629", "sao paulo", 8, "CXS", "2026-10-21", "", agora=MANHA)
    assert r["assunto"] == "Confirmação de Agendamento | Loja Teste SAO PAULO"
    assert "Prezados, bom dia!" in r["corpo"] and "NF-e nº: 281376" in r["corpo"]
    assert "Pedido do cliente nº: PCSM056629" in r["corpo"] and "Quantidade: 8 caixas" in r["corpo"]
    assert r["corpo"].count("21/10") == 2 and r["faltando"] == [] and r["para"] == LOJAS["para"]


def test_rascunho_com_hora_e_pallets():
    r = em.montar(ATACADO, 281411, "24029599/C", "CAJAMAR", 5, "PALETE", "2026-11-17", "14:00", agora=MANHA)
    assert r["assunto"] == "Nota Fiscal 281411 | ATACADO S/A"
    assert "para o dia 17/11 as 14h00" in r["corpo"] and "Data Agendada: 17/11 - 14h00" in r["corpo"]
    assert "Quantidade: 5 pallets" in r["corpo"]


def test_o_que_falta_fica_marcado():
    r = em.montar(LOJAS, 10, "", "OSASCO", None, "", None, "", agora=datetime(2026, 11, 18, 15, 0))
    assert set(r["faltando"]) == {"data agendada", "OC do cliente", "quantidade"}
    assert "[OC]" in r["corpo"] and "[data]" in r["corpo"] and "boa tarde" in r["corpo"]


def test_quantidade_e_especie():
    assert em.quantidade(1, "CXS") == "1 caixa" and em.quantidade(1, "PALETE") == "1 pallet"
    assert em.quantidade(3, "") == "3 caixas" and em.quantidade(2, "VOLUME") == "2 volume"
    assert em.especie_do_xml("<vol><qVol>5</qVol><esp>PALETE</esp></vol>") == "PALETE"
    assert em.especie_do_xml("<vol><qVol>5</qVol></vol>") == ""


def test_anexos_copiados_sem_mexer_no_original_e_sem_sobrescrever(tmp_path):
    origem, destino = tmp_path / "TEMP BKP", tmp_path / "rascunhos"
    origem.mkdir()
    (origem / "NF 000000010.pdf").write_bytes(b"%PDF danfe")
    (origem / "XML 000000010.xml").write_text("<nfe/>", encoding="utf-8")
    pasta, copiados, faltam = em.preparar_anexos(10, origem, destino)
    assert pasta == destino / "NF 000000010" and len(copiados) == 2 and faltam == []
    assert (origem / "NF 000000010.pdf").exists()                         # original continua lá
    assert em.preparar_anexos(10, origem, destino)[1] == copiados          # igual: não copia de novo
    (origem / "XML 000000010.xml").write_text("<nfe>novo</nfe>", encoding="utf-8")
    em.preparar_anexos(10, origem, destino)
    assert (pasta / "XML 000000010_v2.xml").exists()                       # diferente: _v2, nunca sobrescreve
    assert em.preparar_anexos(11, origem, destino)[2] == ["DANFE", "XML"]  # sem arquivos: avisa

ENVIO = {"nome": "MERCADO TESTE", "agendamento": False, "pallet": True, "para": "nfe@exemplo.com",
         "assunto": "Envio de NF-e nº {nf} – Pedido {oc}",
         "corpo": "Prezados, {saudacao}!\n\nNotas Fiscais nº {nf} e {nf_pallet}.\nA NF-e nº {nf_pallet} é o pallet."}


def test_bairro_no_lugar_da_cidade():
    loja = dict(LOJAS, assunto="Agendamento | Loja Teste {bairro}")
    r = em.montar(loja, 281437, "PCMO112848", "SAO PAULO", 22, "CXS", "2026-11-19", "", agora=MANHA, bairro="mooca")
    assert r["assunto"] == "Agendamento | Loja Teste MOOCA" and r["faltando"] == []
    assert "bairro" in em.montar(loja, 1, "X", "SP", 1, "", "2026-11-19", "", agora=MANHA)["faltando"]


def test_envio_com_nf_dos_pallets_sem_data():
    r = em.montar(ENVIO, 280614, "675180001", "SAO PAULO", 1, "PALETE", None, "", agora=MANHA, nf_pallet=280620)
    assert r["assunto"] == "Envio de NF-e nº 280614 – Pedido 675180001"
    assert "nº 280614 e 280620" in r["corpo"] and "nº 280620 é o pallet" in r["corpo"]
    assert r["faltando"] == []                     # modelo sem {data}: data não falta
    sem = em.montar(ENVIO, 280614, "675180001", "SAO PAULO", 1, "PALETE", None, "", agora=MANHA)
    assert sem["faltando"] == ["NF dos pallets"] and "[NF dos pallets]" in sem["corpo"]


def test_anexos_de_duas_nfs_na_mesma_pasta(tmp_path):
    origem, destino = tmp_path / "TEMP BKP", tmp_path / "rascunhos"
    origem.mkdir()
    for n in (10, 12):
        (origem / f"NF {n:09d}.pdf").write_bytes(b"%PDF")
        (origem / f"XML {n:09d}.xml").write_text("<nfe/>", encoding="utf-8")
    pasta, copiados, faltam = em.preparar_anexos(10, origem, destino, outras_nfs=[12])
    assert pasta == destino / "NF 000000010" and len(copiados) == 4 and faltam == []
    assert em.preparar_anexos(10, origem, destino, outras_nfs=[13])[2] == ["DANFE 13", "XML 13"]