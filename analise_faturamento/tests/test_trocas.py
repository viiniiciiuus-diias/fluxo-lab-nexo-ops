"""04/12 (usuário): nota de DEVOLUÇÃO/TROCA não soma no faturamento líquido; fora do romaneio sem nova saída."""
import sqlite3

import pandas as pd
import pytest

from dashboard.utils import relatorios as R
from dashboard.utils import trocas as T


def _banco(tmp_path):
    c = sqlite3.connect(tmp_path / "faturamento.db")
    c.executescript("""
        CREATE TABLE notas (id INTEGER PRIMARY KEY, numero TEXT, status TEXT, data TEXT, documento_destinatario TEXT,
                            valor_total REAL, destinatario TEXT);
        CREATE TABLE itens (id INTEGER PRIMARY KEY, nota_id INTEGER, tipo_operacao TEXT);
        INSERT INTO notas VALUES (1, '280120', 'AUTORIZADA', '2026-10-01', '11222333000181', 4321.50, 'CLIENTE EXEMPLO');
        INSERT INTO notas VALUES (2, '281210', 'AUTORIZADA', '2026-12-03', '11222333000181', 4321.50, 'CLIENTE EXEMPLO');
        INSERT INTO notas VALUES (3, '281600', 'CANCELADA', '2026-12-04', '11222333000181', 10.0, 'CLIENTE EXEMPLO');
        INSERT INTO itens VALUES (1, 1, 'VENDA'); INSERT INTO itens VALUES (2, 2, 'VENDA'); INSERT INTO itens VALUES (3, 3, 'VENDA');
    """)
    c.commit()
    return c


def test_marcar_desfazer_e_validacoes(tmp_path):
    c = _banco(tmp_path)
    assert T.ativas(c) == {}
    with pytest.raises(ValueError):
        T.marcar(c, 999999, 280120, "Avaria")                 # NF fora do banco
    with pytest.raises(ValueError):
        T.marcar(c, 281600, 280120, "Avaria")                 # cancelada
    with pytest.raises(ValueError):
        T.marcar(c, 281210, 281210, "Avaria")                 # original = ela mesma
    with pytest.raises(ValueError):
        T.marcar(c, 281210, 280120, "")                       # sem motivo
    T.marcar(c, 281210, 280120, "Correção da nota (desconto/ICMS)", "original", False, "sem descontos", "teste")
    assert list((tmp_path / "backups").glob("faturamento_antes_notas_troca_*.db"))   # backup na 1ª vez
    assert T.nfs_troca(c) == {281210} and T.nfs_sem_saida(c) == {281210} and T.nfs_sem_boleto_proprio(c) == {281210}
    with pytest.raises(ValueError):
        T.marcar(c, 281210, 280120, "Avaria")                 # já marcada
    df = T.lista(c)
    assert list(df["NF"]) == [281210] and list(df["Substitui a NF"]) == [280120] and df["Mercadoria sai?"].iloc[0] == "não"
    assert T.conferir(c, 281210, 280120)["avisos"] == []
    assert T.desfazer(c, 281210) == 1 and T.nfs_troca(c) == set()
    assert c.execute("SELECT COUNT(*) FROM notas_troca").fetchone()[0] == 1          # nada apagado
    T.marcar(c, 281210, 280120, "Avaria", "novo", True)
    assert T.nfs_sem_saida(c) == set() and T.nfs_sem_boleto_proprio(c) == set()


def test_troca_sai_do_faturamento_e_vira_linha_informativa():
    notas = pd.DataFrame({"numero": [281500, 281210], "valor_total": [1000.0, 4321.50]})
    itens = pd.DataFrame({"numero": [281500, 281210], "tipo_operacao": ["VENDA", "VENDA"], "valor_bruto": [1000.0, 4321.50],
                          "desconto_item": [0.0, 0.0], "valor_liquido": [1000.0, 4321.50]})
    itens = T.marcar_itens(itens, {281210})
    assert list(itens["tipo_operacao"]) == ["VENDA", "TROCA"]
    vendas = notas[notas["numero"] == 281500]
    comp = R.composicao_faturamento(vendas, itens, notas=notas)
    assert comp["faturamento"] == 1000.0 and comp["troca"] == 4321.50 and comp["troca_nfs"] == [281210]
    assert any("devolução/troca" in rotulo and v == 4321.50 for rotulo, v in comp["linhas"])
    assert R.NOMES_OPERACAO["TROCA"].startswith("Devolução/Troca")
    sem = R.composicao_faturamento(vendas, itens[itens["numero"] == 281500], notas=notas)
    assert sem["troca"] == 0.0 and not any("devolução/troca" in r for r, _ in sem["linhas"])
