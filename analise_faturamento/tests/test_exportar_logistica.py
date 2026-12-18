"""Exportar separação e romaneios para Excel e cópia diária na rede (25/11). Dados sintéticos."""
import io
import sqlite3
from datetime import datetime

from openpyxl import load_workbook

from dashboard.utils import exportar_logistica as exl
from dashboard.utils import separacao as sep
from dashboard.utils.db import get_connection
from tests.test_separacao import _dados


def _frete(caminho):
    with sqlite3.connect(caminho) as c:
        c.executescript("""
            CREATE TABLE romaneios (id INTEGER PRIMARY KEY, transportadora TEXT, codigo TEXT, dia TEXT, arquivo TEXT,
                destino TEXT, total_volumes INTEGER, criado_em TEXT, criado_por TEXT, cancelado_em TEXT,
                motivo_cancelamento TEXT, veiculo_id INTEGER, motorista_id INTEGER);
            CREATE TABLE romaneio_notas (romaneio_id INTEGER, nf INTEGER, pedido INTEGER, volumes INTEGER,
                nao_entregue_em TEXT, motivo_nao_entregue TEXT);
            CREATE TABLE veiculos (id INTEGER PRIMARY KEY, nome TEXT, placa TEXT);
            CREATE TABLE motoristas (id INTEGER PRIMARY KEY, nome TEXT);
            INSERT INTO veiculos VALUES (1, 'FIORINO', 'ABC1D23');
            INSERT INTO motoristas VALUES (1, 'MOTORISTA FICTICIO');
            INSERT INTO romaneios VALUES
                (1, 'NOSSO CARRO', '', '2026-11-20', 'X:\\ROMANEIO NOSSO CARRO.docx', 'rede', 5, '2026-11-20T08:00:00',
                 'logistica.demo', NULL, NULL, 1, 1),
                (2, 'KRONOS', 'ARU 1', '2026-11-20', 'X:\\ROMANEIO KRONOS.docx', 'rede', 3, '2026-11-20T09:00:00',
                 'faturamento', '2026-11-20T10:00:00', 'errado', NULL, NULL);
            INSERT INTO romaneio_notas VALUES (1, 281001, 101, 5, NULL, NULL), (2, 281004, NULL, 3, NULL, NULL);
        """)
    return caminho


def test_exporta_separacao_e_romaneios(banco, tmp_path):
    with get_connection(banco) as conn:
        _dados(conn)
        conn.execute("UPDATE notas SET destinatario = 'CLIENTE FICTICIO' WHERE numero = '281001'")
        sep.registrar_separacao(conn, [102], datetime(2026, 11, 20, 8, 0), datetime(2026, 11, 20, 8, 30),
                                por="logistica.demo", obs="faltou 1 caixa", agora=datetime(2026, 11, 20, 9, 0))
        sep.registrar_caixas(conn, 102, [(2, "CX 3")], 3, "logistica.demo")
        pedidos, anot, caixas = exl.separacao(conn, datetime(2026, 11, 20).date())
        linha = pedidos.set_index("Pedido").loc[102]
        assert (linha["Situação"], linha["Caixas"], linha["Volumes"], linha["Observação"]) == (
            sep.SEPARADO, "2 CX 3", 3, "faltou 1 caixa")
        assert set(anot["Etapa"]) == {"Início da separação", "Separado e conferido"}
        assert 106 not in set(pedidos["Pedido"])                      # ignorado na fila não entra
        frete = _frete(tmp_path / "cotacoes.db")
        with exl.conectar_frete(frete) as cf:
            rom, notas = exl.romaneios(cf, conn)
        assert list(rom["Situação"]) == ["ativo", "cancelado"]
        assert rom.loc[0, "Veículo"] == "FIORINO (ABC1D23)" and rom.loc[0, "Arquivo"] == "ROMANEIO NOSSO CARRO.docx"
        assert notas.loc[0, "Destinatário"] == "CLIENTE FICTICIO"
        with exl.conectar_frete(frete) as cf:
            dados = exl.planilha_completa(conn, cf)
    wb = load_workbook(io.BytesIO(dados))
    assert wb.sheetnames == ["Sobre", "Liberações", "Separação - pedidos", "Separação - anotações", "Separação - caixas",
                             "Romaneios", "Romaneios - notas"]
    ws = wb["Separação - pedidos"]
    assert ws["A1"].value == "Pedido" and ws.freeze_panes == "A2"
    assert exl.conectar_frete(tmp_path / "nao_existe.db") is None


def test_copia_diaria_uma_por_dia_sem_sobrescrever(banco, tmp_path):
    pasta = tmp_path / "SISTEMA (EXCEL)"
    with get_connection(banco) as conn:
        _dados(conn)
        assert exl.copia_diaria(conn, datetime(2026, 11, 25, 15, 59), pasta, tmp_path / "x.db") is None   # cedo
        assert not pasta.exists()
        gravada = exl.copia_diaria(conn, datetime(2026, 11, 25, 16, 5), pasta, tmp_path / "x.db")
        assert gravada.name == "SEPARACAO E ROMANEIOS 2026-11-25.xlsx"
        antes = gravada.read_bytes()
        assert exl.copia_diaria(conn, datetime(2026, 11, 25, 17, 0), pasta, tmp_path / "x.db") is None   # já tem
        assert gravada.read_bytes() == antes
        assert exl.copia_diaria(conn, datetime(2026, 11, 26, 16, 1), pasta, tmp_path / "x.db").name.endswith(
            "2026-11-26.xlsx")
    arq, _ = exl.ultima_copia(pasta)
    assert arq.name == "SEPARACAO E ROMANEIOS 2026-11-26.xlsx"
    assert load_workbook(arq).sheetnames[0] == "Sobre"
    assert exl.ultima_copia(tmp_path / "vazia") == (None, None)
