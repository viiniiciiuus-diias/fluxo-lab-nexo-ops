"""Testes da renomeação de pedidos. Rodar com:  venv\\Scripts\\python -m pytest tests"""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pedidos  # noqa: E402

NOME_TOTVS = "TOTVS Manufatura (TOTVS) 02.9.0005.pdf"


def texto_pedido(numero):
    # Texto sintético no formato do PDF do Protheus (sem dados reais)
    return (
        "NEXO OPS DISTRIBUIDORA LTDA\n"
        f"Pedido N° {numero}\nData: 30/10/2026\nCliente : 12345678 - CLIENTE EXEMPLO\n"
    )


def criar(pasta, nome, conteudo, idade=60):
    caminho = Path(pasta) / nome
    caminho.write_text(conteudo, encoding="utf-8")
    antigo = time.time() - idade
    os.utime(caminho, (antigo, antigo))
    return caminho


def ler_texto(caminho):
    return Path(caminho).read_text(encoding="utf-8")


def novo_renomeador(dry_run=False):
    mensagens = []
    r = pedidos.RenomeadorPedidos(ler_texto, mensagens.append, dry_run=dry_run)
    return r, mensagens


def test_numero_do_pedido():
    assert pedidos.numero_do_pedido(texto_pedido(343164)) == "343164"
    assert pedidos.numero_do_pedido("Pedido Nº 340485 Nexo Ops") == "340485"
    assert pedidos.numero_do_pedido("DANFE N. 281236 NEXO OPS") is None
    assert pedidos.numero_do_pedido("Pedido N° 343164") is None  # não é da Nexo Ops
    assert pedidos.numero_do_pedido("NEXO OPS Pedido N° 1111 Pedido N° 2222") is None


def test_renomeia_pedido(tmp_path):
    criar(tmp_path, NOME_TOTVS, texto_pedido(343164))
    r, log = novo_renomeador()
    assert r.varrer(str(tmp_path)) == [(NOME_TOTVS, "pedido_343164.pdf")]
    assert (tmp_path / "pedido_343164.pdf").exists()
    assert not (tmp_path / NOME_TOTVS).exists()


def test_pedido_repetido_vira_v2_e_nada_e_sobrescrito(tmp_path):
    criar(tmp_path, "pedido_343164.pdf", "versao antiga NEXO OPS Pedido N° 343164")
    criar(tmp_path, NOME_TOTVS, texto_pedido(343164))
    r, _ = novo_renomeador()
    r.varrer(str(tmp_path))
    assert (tmp_path / "pedido_343164.pdf").read_text(encoding="utf-8").startswith("versao antiga")
    assert (tmp_path / "pedido_343164_v2.pdf").exists()


def test_simulacao_nao_altera_nada(tmp_path):
    criar(tmp_path, NOME_TOTVS, texto_pedido(343164))
    criar(tmp_path, "TOTVS Manufatura (TOTVS) 02.9.0005 (1).pdf", texto_pedido(343164))
    r, log = novo_renomeador(dry_run=True)
    novos = [n for _, n in r.varrer(str(tmp_path))]
    assert sorted(novos) == ["pedido_343164.pdf", "pedido_343164_v2.pdf"]
    assert sorted(os.listdir(tmp_path)) == sorted(
        [NOME_TOTVS, "TOTVS Manufatura (TOTVS) 02.9.0005 (1).pdf"]
    )
    assert all(m.startswith("[TESTE]") for m in log)
    # segunda varredura não repete o log
    assert r.varrer(str(tmp_path)) == []


def test_arquivo_ainda_gravando_espera(tmp_path):
    criar(tmp_path, NOME_TOTVS, texto_pedido(343164), idade=0)
    r, _ = novo_renomeador()
    assert r.varrer(str(tmp_path)) == []
    assert (tmp_path / NOME_TOTVS).exists()


def test_pdf_que_nao_e_pedido_fica_e_loga_uma_vez(tmp_path):
    criar(tmp_path, "outro.pdf", "qualquer documento")
    r, log = novo_renomeador()
    r.varrer(str(tmp_path))
    r.varrer(str(tmp_path))
    assert (tmp_path / "outro.pdf").exists()
    assert len(log) == 1


def test_ignora_ja_renomeados_e_outros_tipos(tmp_path):
    criar(tmp_path, "pedido_1234.pdf", texto_pedido(1234))
    criar(tmp_path, "planilha.xlsx", "x")
    r, log = novo_renomeador()
    assert r.varrer(str(tmp_path)) == []
    assert log == []


def test_pasta_inacessivel_loga_uma_vez(tmp_path):
    r, log = novo_renomeador()
    inexistente = str(tmp_path / "nao_existe")
    r.varrer(inexistente)
    r.varrer(inexistente)
    assert len(log) == 1
    os.mkdir(inexistente)
    r.varrer(inexistente)
    assert "acessível novamente" in log[-1]


def test_pasta_do_ano():
    from datetime import datetime
    assert Path(pedidos.pasta_pedidos(datetime(2027, 1, 2))).parts[-3:] == ("2027", "FATURAMENTO", "PEDIDOS")


def test_pdf_ainda_ilegivel_tenta_de_novo(tmp_path):
    criar(tmp_path, NOME_TOTVS, texto_pedido(343164))
    textos = iter(["", texto_pedido(343164)])
    r = pedidos.RenomeadorPedidos(lambda c: next(textos), lambda m: None, dry_run=False)
    assert r.varrer(str(tmp_path)) == []
    assert r.varrer(str(tmp_path)) == [(NOME_TOTVS, "pedido_343164.pdf")]
