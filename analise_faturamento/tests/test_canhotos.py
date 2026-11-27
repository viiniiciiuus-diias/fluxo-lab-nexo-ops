"""Canhotos na pasta da rede (27/11, usuário: arquivo colado direto com "NF 281476" no nome)."""
import os
import time

from dashboard.utils import canhotos


def test_nome_livre_colado_na_pasta(tmp_path):
    assert canhotos.nf_do_arquivo("CTE- NOSSO CARRO-CLIENTE EXEMPLO LTDA - NF 281476.pdf") == 281476
    assert canhotos.nf_do_arquivo("CANHOTO 000281234_v2.jpg") == 281234
    assert canhotos.nf_do_arquivo("NF Nº 281302.pdf") == 281302
    for nome in ("Thumbs.db", "CNPJ 12345678.pdf", "PEDIDO 402870.pdf", "NF 281476.txt", "INFO 281476.pdf"):
        assert canhotos.nf_do_arquivo(nome) is None
    (tmp_path / "CANHOTO 000281476.pdf").write_bytes(b"%PDF antigo")
    novo = tmp_path / "CTE- NOSSO CARRO- CLIENTE - NF 281476.pdf"
    novo.write_bytes(b"%PDF novo")
    os.utime(novo, (time.time() + 60, time.time() + 60))                   # o mais recente vale
    (tmp_path / "CTE- NOSSO CARRO- OUTRO - NF 281455.jpg").write_bytes(b"\xff\xd8\xff")
    (tmp_path / "Thumbs.db").write_bytes(b"x")
    achados = canhotos.na_pasta(tmp_path, segundos=0)
    assert set(achados) == {281476, 281455} and achados[281476].endswith("NF 281476.pdf")
