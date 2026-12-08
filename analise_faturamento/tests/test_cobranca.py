"""Cobrança do dia (07/12). Dados fictícios."""

import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dashboard.utils import cobranca as C  # noqa: E402
from dashboard.utils import financeiro as F  # noqa: E402
from dashboard.utils import financeiro_db as FDB  # noqa: E402

HOJE = date(2026, 12, 7)    # segunda-feira: "ontem" = sexta 04/12 a domingo 06/12


def html_vencidos(linhas):
    cab = ("<tr><td>Pagador</td><td>Vencimento</td><td>Valor(R$)</td><td>Carteira</td><td>Nosso N&uacute;mero</td>"
           "<td>Seu&nbsp;N&uacute;mero</td><td>Observa&ccedil;&atilde;o</td><td>DDA</td></tr>")
    corpo = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in l) + "</tr>" for l in linhas)
    return f'<!DOCTYPE html PUBLIC "x" "y"><html><table>{cab}{corpo}<tr><td></td></tr></table></html>'.encode("cp1252")


BANCO = [
    ["FULANO FICTICIO LTDA", "20/11/2026", "1.000,00", "109", "1", "0002900010", "VENCIDO", "SIM"],
    ["FULANO FICTICIO LTDA", "25/11/2026", "500,00", "109", "2", "0002900020", "VENCIDO", "SIM"],
    ["LOJA EXEMPLO", "04/12/2026", "300,00", "109", "3", "0002900030", "VENCIDO", "N&Atilde;O"],
    ["CLIENTE TESTE ME", "10/11/2026", "800,00", "157", "4", "000290004", "TIT CARTORIO", "SIM"],
    ["OUTRO TESTE", "01/11/2026", "200,00", "109", "5", "0002900050", "VENCIDO", "SIM"],
    ["PROMETEU HOJE", "02/11/2026", "250,00", "109", "6", "0002900060", "VENCIDO", "SIM"],
]


def ler(tmp_path):
    arq = tmp_path / "VENCIDOS BANCO.xls"
    arq.write_bytes(html_vencidos(BANCO))
    return arq, C.ler_vencidos_banco(arq)


def test_le_o_arquivo_do_banco(tmp_path):
    arq, df = ler(tmp_path)
    assert C.e_vencidos_banco(arq)
    assert len(df) == 6
    assert df.iloc[0]["nf"] == 290001 and df.iloc[0]["valor"] == 1000.0 and df.iloc[0]["conta"] == "72"
    assert df.iloc[3]["observacao"] == "TIT CARTORIO" and df.iloc[3]["nf"] == 290004
    assert bool(df.iloc[2]["dda"]) is False and bool(df.iloc[0]["dda"]) is True


def test_liquidados_nao_e_vencidos(tmp_path):
    arq = tmp_path / "TitulosBaixadosLiquidados.xls"
    arq.write_bytes(b"<!DOCTYPE html><html><table><tr><td>Pagador</td><td>Vencimento</td>"
                    b"<td>Data de Baixa/Liquida\xe7\xe3o</td></tr></table></html>")
    assert not C.e_vencidos_banco(arq)


def test_localiza_o_mais_novo_pelo_conteudo(tmp_path, monkeypatch):
    monkeypatch.setattr(F, "PASTA_CACHE_FIN", tmp_path / "cache")
    pasta = tmp_path / "COBRANCA"
    pasta.mkdir()
    (pasta / "qualquer nome.xls").write_bytes(html_vencidos(BANCO))
    (pasta / "outra coisa.xls").write_bytes(b"<!DOCTYPE html><html></html>")
    cam, origem, _mod, nome = C.localizar_vencidos_banco(HOJE, pastas=[pasta])
    assert nome == "qualquer nome.xls" and origem == "rede" and cam.exists()


def planilha():
    return pd.DataFrame([
        {"cliente": "FULANO FICTICIO LTDA", "vencimento": date(2026, 11, 20), "valor": 1000.0, "seu_numero": "0002900010",
         "nf": 290001, "observacao": "VENCIDO", "representante": "VENDEDOR A", "situacao": "AGUARDANDO RETORNO",
         "conta": "72"},
        {"cliente": "OUTRO TESTE", "vencimento": date(2026, 11, 1), "valor": 200.0, "seu_numero": "0002900050",
         "nf": 290005, "observacao": "VENCIDO", "representante": "VENDEDOR B", "situacao": "PAGA COM ATRASO",
         "conta": "72"},
        {"cliente": "PROMETEU HOJE", "vencimento": date(2026, 11, 2), "valor": 250.0, "seu_numero": "0002900060",
         "nf": 290006, "observacao": "VENCIDO", "representante": "VENDEDOR B", "situacao": "CLIENTE DIZ PAGAR ATE 07/12",
         "conta": "72"},
    ], columns=F.COLS_COBRANCA)


def titulos(tmp_path):
    _arq, banco = ler(tmp_path)
    base = C.juntar_retornos(banco, planilha())
    t = F.atrasos(base, HOJE)
    t = F.aplicar_vendedores(t, {})
    return F.com_cliente(t, {})


def test_retorno_e_vendedor_vem_da_planilha(tmp_path):
    t = titulos(tmp_path)
    f = t.set_index("nf")
    assert f.loc[290001, "situacao"] == "AGUARDANDO RETORNO" and f.loc[290001, "vendedor"] == "VENDEDOR A"
    assert f.loc[290002, "situacao"] == "" and not f.loc[290002, "na_planilha"]


def test_fila_por_cliente_na_ordem_de_prioridade(tmp_path):
    t = titulos(tmp_path)
    t = t[~t["em_cartorio"]]
    fila = C.fila_do_dia(t, None, HOJE)
    p = dict(zip(fila["cliente"], fila["prioridade"]))
    assert p["PROMETEU HOJE"] == C.P_PROMESSA_HOJE
    assert p["LOJA EXEMPLO"] == C.P_NOVO                 # venceu sexta (último dia útil), ninguém falou com ele
    assert p["FULANO FICTICIO LTDA"] == C.P_AGUARDANDO   # 2 títulos numa linha só
    assert p["OUTRO TESTE"] == C.P_PAGO
    assert fila["cliente"].tolist()[0] == "PROMETEU HOJE" and fila["cliente"].tolist()[-1] == "OUTRO TESTE"
    assert fila.set_index("cliente").loc["FULANO FICTICIO LTDA", "titulos"] == 2
    assert fila.set_index("cliente").loc["FULANO FICTICIO LTDA", "valor"] == 1500.0


def test_retorno_do_portal_com_promessa_vencida(tmp_path):
    t = titulos(tmp_path)
    loja = t[t["cliente"] == "LOJA EXEMPLO"]["cli"].iloc[0]
    ret = pd.DataFrame([{"cli": loja, "texto": "vai pagar via PIX", "data_promessa": "2026-12-02",
                         "registrado_em": "2026-12-01T10:00:00", "registrado_por": "x"}])
    fila = C.fila_do_dia(t[~t["em_cartorio"]], ret, HOJE)
    linha = fila.set_index("cliente").loc["LOJA EXEMPLO"]
    assert linha["prioridade"] == C.P_PROMESSA_VENCIDA and linha["retorno_portal"] == "vai pagar via PIX"


def test_retornos_no_banco_ultimo_e_desfazer(tmp_path):
    conn = FDB.conectar(tmp_path / "fin.db")
    assert conn.execute("PRAGMA user_version").fetchone()[0] == FDB.VERSAO == 5
    FDB.registrar_retorno(conn, "RAIZ:11222333", "FULANO", "não atendeu", None, "teste")
    FDB.registrar_retorno(conn, "RAIZ:11222333", "FULANO", "pagará dia 10", date(2026, 12, 10), "teste")
    u = FDB.ultimos_retornos(conn)
    assert u.iloc[0]["texto"] == "pagará dia 10" and u.iloc[0]["data_promessa"] == "2026-12-10"
    ultimo = int(FDB.retornos_do_cliente(conn, "RAIZ:11222333").iloc[0]["id"])
    FDB.desfazer_retorno(conn, ultimo, "teste")
    assert FDB.ultimos_retornos(conn).iloc[0]["texto"] == "não atendeu"
    assert len(FDB.retornos_do_cliente(conn, "RAIZ:11222333")) == 2       # nada é apagado
    conn.close()


def test_resumo_por_vendedor(tmp_path):
    rv = C.resumo_por_vendedor(titulos(tmp_path))
    assert set(rv["Vendedor"]) >= {"VENDEDOR A", "VENDEDOR B", "(sem vendedor)"}
