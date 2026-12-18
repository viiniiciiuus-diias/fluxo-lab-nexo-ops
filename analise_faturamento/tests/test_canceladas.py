"""Página Canceladas (10/12): canceladas pela data do cancelamento, com o pedido e o que aconteceu com ele."""
from datetime import date

from dashboard.utils import canceladas as C
from dashboard.utils import nf_protheus as nfp
from dashboard.utils.db import get_connection
from tests.test_recusas import _importar

CLI = "11222333000144"


def test_cancelada_ontem_aparece_hoje_com_pedido(banco, pasta_xml, tmp_path):
    _importar(banco, pasta_xml, tmp_path,
              (4001, 700.0, "6101", "2026-12-09T10:00:00-03:00", CLI),
              (4002, 90.0, "6101", "2026-12-09T11:00:00-03:00", CLI))
    with get_connection(banco) as conn:
        chave = conn.execute("SELECT chave_nfe FROM notas WHERE CAST(numero AS INTEGER) = 4001").fetchone()[0]
        conn.execute("UPDATE notas SET status = 'CANCELADA' WHERE CAST(numero AS INTEGER) = 4001")
        conn.execute("INSERT INTO eventos_nfe (chave_nfe, tp_evento, descricao, n_seq_evento, data_evento, cstat, "
                     "protocolo, justificativa, correcao, arquivo, importado_em) VALUES (?, '110111', 'Cancelamento', 1, "
                     "'2026-12-10T11:55:44-03:00', '135', '999', 'emissao indevida', '', 'CANC.xml', '2026-12-10')",
                     (chave,))
        conn.execute("INSERT INTO inutilizacoes (cnpj, modelo, serie, ano, n_ini, n_fin, data, cstat, arquivo, "
                     "importado_em) VALUES ('11444777000161', '55', '1', '26', 4003, 4003, '2026-12-10T12:00:00-03:00', "
                     "'102', 'INUT.xml', '2026-12-10')")
        nfp.registrar(conn, 555123, 4001, "1")
        nfp.registrar(conn, 555124, 4003, "1")
        conn.commit()
        hoje = C.lista(conn, date(2026, 12, 10), date(2026, 12, 10), set(), {4001: 2})
        ontem = C.lista(conn, date(2026, 12, 9), date(2026, 12, 9), set(), None)
        inut = C.inutilizadas(conn, date(2026, 12, 10), date(2026, 12, 10))
    assert list(hoje["NF"]) == [4001] and ontem.empty           # vale a data do cancelamento, não a da emissão
    linha = hoje.iloc[0]
    assert int(linha["Pedido"]) == 555123 and linha["Origem do pedido"] == "lido do Protheus"
    assert linha["Justificativa"] == "emissao indevida" and linha["Boletos na pasta"] == "2 boleto(s)"
    assert list(inut["NF"]) == [4003] and int(inut.iloc[0]["Pedido (Protheus)"]) == 555124
    assert inut.iloc[0]["Provável cancelamento"].startswith("sim")
