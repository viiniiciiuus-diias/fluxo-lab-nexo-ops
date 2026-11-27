"""Mapa do estoque (26/11): leitura da planilha, edições, recontagem, Excel e as rotas do portal."""
import io
import sqlite3
from datetime import datetime

import openpyxl
import pytest

from conftest import HOST, entrar, get, post
from servidor import banco, config, contas, estoque


def criar_planilha(caminho, linhas=None):
    """Planilha no formato da real: título na linha 1, cabeçalho na 2 (dados fictícios)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Base"
    ws.append(["BASE"])
    ws.append(list(estoque.COLUNAS))
    padrao = [
        [1, 1, 1, 10, "POTE", None, "WHEY TESTE 900G", "BAUNILHA", datetime(2028, 8, 1), "L1", "MARCA A", 111, "PA01.0001"],
        [1, 1, 1, 5, "POTE", None, "CREATINA TESTE", "NATURAL", None, None, "MARCA B", 111, "PA02.0001"],
        [1, 2, 1, 1, None, None, None, None, None, None, None, 121, None],          # posição vazia
        [2, 3, 4, 7, "REFIL", None, "WHEY TESTE 900G", "MORANGO", "06./28", None, "MARCA A", 234, "PA01.0002"],
        [3, 1, 1, None, "POTE", None, "SEM QTDE", "NATURAL", datetime(2020, 1, 1), None, "MARCA C", 311, "PA03.0001"],
        [None] * 13,                                                                  # linha em branco
    ]
    for l in (linhas if linhas is not None else padrao):
        ws.append(l)
    cat = wb.create_sheet("PRODUTOS 2.0")
    cat.append(["PRODUTOS"])
    cat.append(["ID NOVO", "ID ANTIGO", "CODIGO DE BARRAS", "DESCRIÇÃO", "SABOR/COR", "FABRICANTE", "CATEGORIA"])
    cat.append(["PA01.0001", "1", "", "WHEY TESTE 900G", "BAUNILHA", "MARCA A", "POTE"])
    cat.append(["PA09.0001", "9", "", "BARRA NOVA", "CHOCOLATE", "MARCA Z", "CAIXA"])
    wb.save(caminho)
    return caminho


@pytest.fixture
def planilha(tmp_path):
    return criar_planilha(tmp_path / "estoque.xlsx")


@pytest.fixture
def ce(tmp_path):
    c = estoque.conectar(tmp_path / "estoque.db")
    yield c
    c.close()


def itens_em(conn, base, rua, predio, nivel):
    return [i for i in estoque.estado(conn, base)["itens"] if (i["rua"], i["predio"], i["nivel"]) == (rua, predio, nivel)]


# ------------------------------------------------------------------ leitura
def test_le_planilha_e_avisa_problemas(planilha):
    d = estoque.ler_planilha(planilha)
    assert len(d["itens"]) == 4                                   # vazia e em branco não viram item
    assert d["linhas_em_branco"] == 1
    morango = next(i for i in d["itens"] if i["sabor"] == "MORANGO")
    assert morango["validade"] == "2028-06-01"                    # '06./28' lida como junho/2028
    msgs = " | ".join(a["msg"] for a in d["avisos"])
    assert "06./28" in msgs and "quantidade vazia" in msgs and "ano 2020" not in msgs
    assert len(d["catalogo"]) == 2


def test_validade_antiga_vira_aviso():
    assert estoque._validade(datetime(1, 6, 28)) == (None, "validade com ano 1")


def test_planilha_nunca_e_alterada(planilha, ce):
    antes = planilha.read_bytes()
    base = estoque.planilha(planilha)
    item = itens_em(ce, base, 1, 1, 1)[0]
    estoque.editar(ce, base, "ana", "1.1.1.1", {"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 1,
                                                 "chave": item["chave"], "qtde": 99})
    estoque.exportar_excel(ce, planilha)
    assert planilha.read_bytes() == antes


# ------------------------------------------------------------------ edições
def test_quantidade_tirar_e_encerrar(planilha, ce):
    base = estoque.planilha(planilha)
    whey = next(i for i in itens_em(ce, base, 1, 1, 1) if i["produto"].startswith("WHEY"))
    estoque.editar(ce, base, "ana", "", {"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 1,
                                         "chave": whey["chave"], "qtde": 12})
    assert next(i for i in itens_em(ce, base, 1, 1, 1) if i["chave"] == whey["chave"])["qtde"] == 12
    estoque.editar(ce, base, "ana", "", {"tipo": "tirar", "rua": 1, "predio": 1, "nivel": 1, "chave": whey["chave"]})
    assert [i["produto"] for i in itens_em(ce, base, 1, 1, 1)] == ["CREATINA TESTE"]
    linhas = ce.execute("SELECT tipo, qtde_antes, qtde_depois FROM ajustes ORDER BY id").fetchall()
    assert [tuple(l) for l in linhas] == [("quantidade", 10, 12), ("tirar", 12, None)]
    assert estoque.encerrar_ajustes(ce, "chefe") == 2
    assert len(itens_em(ce, base, 1, 1, 1)) == 2                  # volta a valer só a planilha


def test_mover_parte_e_tudo(planilha, ce):
    base = estoque.planilha(planilha)
    whey = next(i for i in itens_em(ce, base, 1, 1, 1) if i["produto"].startswith("WHEY"))
    estoque.editar(ce, base, "ana", "", {"tipo": "mover", "rua": 1, "predio": 1, "nivel": 1, "chave": whey["chave"],
                                         "qtde": 4, "d_rua": 1, "d_predio": 2, "d_nivel": 1})
    assert next(i for i in itens_em(ce, base, 1, 1, 1) if i["chave"] == whey["chave"])["qtde"] == 6
    destino = itens_em(ce, base, 1, 2, 1)
    assert len(destino) == 1 and destino[0]["qtde"] == 4 and destino[0]["lote"] == "L1"
    # move o resto para o mesmo destino: soma lá e some da origem
    estoque.editar(ce, base, "ana", "", {"tipo": "mover", "rua": 1, "predio": 1, "nivel": 1, "chave": whey["chave"],
                                         "d_rua": 1, "d_predio": 2, "d_nivel": 1})
    assert not any(i["chave"] == whey["chave"] for i in itens_em(ce, base, 1, 1, 1))
    assert itens_em(ce, base, 1, 2, 1)[0]["qtde"] == 10


def test_colocar_do_catalogo(planilha, ce):
    base = estoque.planilha(planilha)
    estoque.editar(ce, base, "ana", "", {"tipo": "colocar", "rua": 6, "predio": 32, "nivel": 5, "id_produto": "PA09.0001",
                                         "qtde": 3, "lote": "X9", "validade": "2027-02-01"})
    novo = itens_em(ce, base, 6, 32, 5)
    assert novo[0]["produto"] == "BARRA NOVA" and novo[0]["qtde"] == 3 and novo[0]["validade"] == "2027-02-01"
    # colocar de novo o mesmo item soma
    estoque.editar(ce, base, "ana", "", {"tipo": "colocar", "rua": 6, "predio": 32, "nivel": 5, "id_produto": "PA09.0001",
                                         "qtde": 2, "lote": "X9", "validade": "2027-02-01"})
    assert itens_em(ce, base, 6, 32, 5)[0]["qtde"] == 5


@pytest.mark.parametrize("dados, trecho", [
    ({"tipo": "quantidade", "rua": 7, "predio": 1, "nivel": 1, "chave": "x", "qtde": 1}, "inexistente"),
    ({"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 1, "chave": "nao|existe||", "qtde": 1}, "não está mais"),
    ({"tipo": "colocar", "rua": 1, "predio": 1, "nivel": 1, "id_produto": "INVENTADO", "qtde": 1}, "catálogo"),
    ({"tipo": "colocar", "rua": 1, "predio": 1, "nivel": 1, "id_produto": "PA09.0001", "qtde": -2}, "Quantidade inválida"),
    ({"tipo": "colocar", "rua": 1, "predio": 1, "nivel": 1, "id_produto": "PA09.0001", "qtde": "abc"}, "Quantidade inválida"),
    ({"tipo": "apagar_tudo", "rua": 1, "predio": 1, "nivel": 1, "chave": "x"}, "desconhecido"),
])
def test_pedidos_invalidos_nao_gravam(planilha, ce, dados, trecho):
    base = estoque.planilha(planilha)
    if dados.get("chave") == "x":
        dados = {**dados, "chave": itens_em(ce, base, 1, 1, 1)[0]["chave"]}
    with pytest.raises(estoque.ErroEstoque, match=trecho):
        estoque.editar(ce, base, "ana", "", dados)
    assert ce.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 0


def test_mover_mais_do_que_tem(planilha, ce):
    base = estoque.planilha(planilha)
    item = itens_em(ce, base, 2, 3, 4)[0]
    with pytest.raises(estoque.ErroEstoque, match="Só há 7"):
        estoque.editar(ce, base, "ana", "", {"tipo": "mover", "rua": 2, "predio": 3, "nivel": 4, "chave": item["chave"],
                                             "qtde": 8, "d_rua": 1, "d_predio": 1, "d_nivel": 1})


def test_planilha_mudou_depois_da_edicao_pede_conferencia(tmp_path, ce):
    caminho = criar_planilha(tmp_path / "p.xlsx")
    base = estoque.planilha(caminho)
    item = itens_em(ce, base, 2, 3, 4)[0]
    estoque.editar(ce, base, "ana", "", {"tipo": "quantidade", "rua": 2, "predio": 3, "nivel": 4,
                                         "chave": item["chave"], "qtde": 1})
    assert estoque.estado(ce, base)["conferir"] == {}
    # alguém atualizou a planilha à mão para 50
    linhas = [[2, 3, 4, 50, "REFIL", None, "WHEY TESTE 900G", "MORANGO", "06./28", None, "MARCA A", 234, "PA01.0002"]]
    criar_planilha(caminho, linhas)
    base2 = estoque.planilha(caminho)
    est = estoque.estado(ce, base2)
    assert "2-3-4" in est["conferir"] and "50" in est["conferir"]["2-3-4"]
    assert itens_em(ce, base2, 2, 3, 4)[0]["qtde"] == 1           # a edição continua valendo até encerrar


def test_recontagem(ce):
    estoque.marcar_recontagem(ce, "ana", 1, 1, 1, "não bate")
    with pytest.raises(estoque.ErroEstoque, match="já está marcada"):
        estoque.marcar_recontagem(ce, "ana", 1, 1, 1, "de novo")
    rid = estoque.recontagens_abertas(ce)[0]["id"]
    estoque.resolver_recontagem(ce, "bia", rid, "ok")
    assert estoque.recontagens_abertas(ce) == []
    with pytest.raises(estoque.ErroEstoque):
        estoque.resolver_recontagem(ce, "bia", rid, "de novo")


def test_excel_tem_todas_as_posicoes_e_as_edicoes(planilha, ce):
    base = estoque.planilha(planilha)
    item = itens_em(ce, base, 1, 1, 1)[0]
    estoque.editar(ce, base, "ana", "", {"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 1,
                                         "chave": item["chave"], "qtde": 3})
    wb = openpyxl.load_workbook(io.BytesIO(estoque.exportar_excel(ce, planilha)))
    base_x = list(wb["Base"].iter_rows(values_only=True))
    assert base_x[0][:4] == ("Rua", "Prédio", "Nível", "Qtde")
    # 960 posições; a 1-1-1 tem 2 itens (uma linha a mais)
    assert len(base_x) - 1 == 960 + 1
    assert len(list(wb["Edições abertas"].iter_rows())) == 2


# ------------------------------------------------------------------ rotas do portal
@pytest.fixture
def app_estoque(app, tmp_path):
    app.config["ESTOQUE_PLANILHA"] = criar_planilha(tmp_path / "rota.xlsx")
    app.config["ESTOQUE_BANCO"] = tmp_path / "estoque_rota.db"
    return app


def usuario_do_perfil(app, login, perfil):
    from conftest import SENHA_ADMIN
    conn = banco.conectar(app.config["CAMINHO_BANCO"])
    pid = conn.execute("SELECT id FROM perfis WHERE nome = ?", (perfil,)).fetchone()[0]
    contas.criar_usuario(conn, login, login.title(), pid, SENHA_ADMIN, "teste", trocar_senha=False)
    conn.close()
    return login


def test_pagina_e_dados_para_quem_pode_editar(app_estoque):
    cli = app_estoque.test_client()
    usuario_do_perfil(app_estoque, "gerente", "Gerenciador do estoque")
    entrar(cli, "gerente")
    r = get(cli, "/estoque")
    assert r.status_code == 200
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe" not in csp and "connect-src 'self'" in csp
    assert 'data-editar="1"' in r.get_data(as_text=True)
    # 27/11 (usuário): quadro "Editar uma posição" (endereço) em todas as abas
    assert 'id="irAbrir"' in r.get_data(as_text=True) and "Editar uma posição" in r.get_data(as_text=True)
    d = get(cli, "/estoque/dados").get_json()
    assert d["pode_editar"] and len(d["itens"]) == 4 and d["dimensoes"]["ruas"] == 6
    item = next(i for i in d["itens"] if (i["rua"], i["predio"], i["nivel"]) == (2, 3, 4))
    r = post(cli, "/estoque/editar", {"tipo": "quantidade", "rua": "2", "predio": "3", "nivel": "4",
                                      "chave": item["chave"], "qtde": "9"}, pagina="/estoque")
    assert r.status_code == 200 and r.get_json()["ok"]
    d = get(cli, "/estoque/dados").get_json()
    assert next(i for i in d["itens"] if i["chave"] == item["chave"])["qtde"] == 9
    assert d["editadas"] == ["2-3-4"]
    # erro de validação volta como 400 com a mensagem
    r = post(cli, "/estoque/editar", {"tipo": "quantidade", "rua": "9", "predio": "3", "nivel": "4",
                                      "chave": item["chave"], "qtde": "9"}, pagina="/estoque")
    assert r.status_code == 400 and "inexistente" in r.get_json()["erro"]
    # ficou no registro de acesso
    conn = banco.conectar(app_estoque.config["CAMINHO_BANCO"])
    eventos = [l[0] for l in conn.execute("SELECT evento FROM registro WHERE usuario = 'gerente'")]
    assert "estoque_ajuste" in eventos
    # o gerenciador não encerra edições (só administrador)
    assert post(cli, "/estoque/encerrar", {}, pagina="/estoque").status_code == 403


def test_logistica_ve_mas_nao_edita(app_estoque):
    cli = app_estoque.test_client()
    usuario_do_perfil(app_estoque, "logis", "Logística")
    entrar(cli, "logis")
    assert "Mapa do estoque" in get(cli, "/").get_data(as_text=True)
    r = get(cli, "/estoque")
    assert r.status_code == 200 and 'data-editar=""' in r.get_data(as_text=True)
    assert post(cli, "/estoque/recontagem", {"acao": "marcar", "rua": "1", "predio": "1", "nivel": "1"},
                pagina="/estoque").status_code == 403


def test_sem_permissao_nao_ve(app_estoque):
    cli = app_estoque.test_client()
    usuario_do_perfil(app_estoque, "consulta", "Consulta")
    entrar(cli, "consulta")
    assert get(cli, "/estoque").status_code == 403
    assert get(cli, "/estoque/dados").status_code == 403
    assert get(cli, "/estoque/excel").status_code == 403
    assert "Mapa do estoque" not in get(cli, "/").get_data(as_text=True)


def test_sem_login_vai_para_entrar(app_estoque):
    r = get(app_estoque.test_client(), "/estoque")
    assert r.status_code == 302 and r.headers["Location"].startswith("/entrar")


def test_post_sem_csrf_e_recusado(app_estoque):
    cli = app_estoque.test_client()
    entrar(cli)
    r = cli.post("/estoque/editar", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"},
                 data={"tipo": "tirar", "rua": "1", "predio": "1", "nivel": "1"})
    assert r.status_code == 403


def test_admin_baixa_excel_e_encerra(app_estoque):
    cli = app_estoque.test_client()
    entrar(cli)
    r = get(cli, "/estoque/excel")
    assert r.status_code == 200 and "attachment" in r.headers["Content-Disposition"]
    assert openpyxl.load_workbook(io.BytesIO(r.data))["Base"].max_row > 960
    r = post(cli, "/estoque/encerrar", {}, pagina="/estoque")
    assert r.status_code == 200 and r.get_json()["ok"]


def test_planilha_ausente_responde_503(app_estoque, tmp_path):
    app_estoque.config["ESTOQUE_PLANILHA"] = tmp_path / "nao_existe.xlsm"
    cli = app_estoque.test_client()
    entrar(cli)
    r = get(cli, "/estoque/dados")
    assert r.status_code == 503 and "não encontrada" in r.get_json()["erro"]


def test_menu_dos_paineis_tem_o_mapa():
    menu = config.menu_do_usuario([config.VER_ESTOQUE])
    assert menu == [{"grupo": "Estoque", "itens": [{"app": "portal", "pagina": "estoque",
                                                     "titulo": "Mapa do estoque", "url": "/estoque"}]}]


# ------------------------------------------------------------------ migração do portal.db
def test_banco_v1_ganha_o_perfil_novo_com_backup(tmp_path):
    caminho = tmp_path / "antigo.db"
    conn = banco.conectar(caminho)
    # simula um banco de antes de 26/11: sem o perfil novo e sem ver_estoque na Logística
    conn.execute("DELETE FROM perfil_permissoes WHERE permissao IN ('ver_estoque', 'editar_estoque')")
    conn.execute("DELETE FROM perfis WHERE nome = 'Gerenciador do estoque'")
    conn.execute("PRAGMA user_version = 1")
    conn.close()
    conn = banco.conectar(caminho)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
    pid = conn.execute("SELECT id FROM perfis WHERE nome = 'Gerenciador do estoque'").fetchone()[0]
    perms = {l[0] for l in conn.execute("SELECT permissao FROM perfil_permissoes WHERE perfil_id = ?", (pid,))}
    assert perms == {"ver_estoque", "editar_estoque"}
    log = conn.execute("SELECT 1 FROM perfil_permissoes pp JOIN perfis p ON p.id = pp.perfil_id "
                       "WHERE p.nome = 'Logística' AND pp.permissao = 'ver_estoque'").fetchone()
    assert log is not None
    backups = list((tmp_path / "backups").glob("portal_antes_v2_*.db"))
    assert len(backups) == 1
    velho = sqlite3.connect(backups[0])
    assert velho.execute("PRAGMA user_version").fetchone()[0] == 1
    velho.close()
    conn.close()
