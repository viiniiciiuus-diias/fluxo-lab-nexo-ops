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
        [1, 1, 2, 10, "POTE", None, "WHEY TESTE 900G", "BAUNILHA", datetime(2028, 8, 1), "L1", "MARCA A", 112, "PA01.0001"],
        [1, 1, 2, 5, "POTE", None, "CREATINA TESTE", "NATURAL", None, None, "MARCA B", 112, "PA02.0001"],
        [1, 2, 2, 1, None, None, None, None, None, None, None, 122, None],          # posição vazia
        [2, 3, 4, 7, "REFIL", None, "WHEY TESTE 900G", "MORANGO", "06./28", None, "MARCA A", 234, "PA01.0002"],
        [3, 1, 2, None, "POTE", None, "SEM QTDE", "NATURAL", datetime(2020, 1, 1), None, "MARCA C", 312, "PA03.0001"],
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
    item = itens_em(ce, base, 1, 1, 2)[0]
    estoque.editar(ce, base, "ana", "1.1.1.1", {"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 2,
                                                 "chave": item["chave"], "qtde": 99})
    estoque.exportar_excel(ce, planilha)
    assert planilha.read_bytes() == antes


# ------------------------------------------------------------------ edições
def test_quantidade_tirar_e_encerrar(planilha, ce):
    base = estoque.planilha(planilha)
    whey = next(i for i in itens_em(ce, base, 1, 1, 2) if i["produto"].startswith("WHEY"))
    estoque.editar(ce, base, "ana", "", {"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 2,
                                         "chave": whey["chave"], "qtde": 12})
    assert next(i for i in itens_em(ce, base, 1, 1, 2) if i["chave"] == whey["chave"])["qtde"] == 12
    estoque.editar(ce, base, "ana", "", {"tipo": "tirar", "rua": 1, "predio": 1, "nivel": 2, "chave": whey["chave"]})
    assert [i["produto"] for i in itens_em(ce, base, 1, 1, 2)] == ["CREATINA TESTE"]
    linhas = ce.execute("SELECT tipo, qtde_antes, qtde_depois FROM ajustes ORDER BY id").fetchall()
    assert [tuple(l) for l in linhas] == [("quantidade", 10, 12), ("tirar", 12, None)]
    assert estoque.encerrar_ajustes(ce, "chefe") == 2
    assert len(itens_em(ce, base, 1, 1, 2)) == 2                  # volta a valer só a planilha


def test_mover_parte_e_tudo(planilha, ce):
    base = estoque.planilha(planilha)
    whey = next(i for i in itens_em(ce, base, 1, 1, 2) if i["produto"].startswith("WHEY"))
    estoque.editar(ce, base, "ana", "", {"tipo": "mover", "rua": 1, "predio": 1, "nivel": 2, "chave": whey["chave"],
                                         "qtde": 4, "d_rua": 1, "d_predio": 2, "d_nivel": 2})
    assert next(i for i in itens_em(ce, base, 1, 1, 2) if i["chave"] == whey["chave"])["qtde"] == 6
    destino = itens_em(ce, base, 1, 2, 2)
    assert len(destino) == 1 and destino[0]["qtde"] == 4 and destino[0]["lote"] == "L1"
    # move o resto para o mesmo destino: soma lá e some da origem
    estoque.editar(ce, base, "ana", "", {"tipo": "mover", "rua": 1, "predio": 1, "nivel": 2, "chave": whey["chave"],
                                         "d_rua": 1, "d_predio": 2, "d_nivel": 2})
    assert not any(i["chave"] == whey["chave"] for i in itens_em(ce, base, 1, 1, 2))
    assert itens_em(ce, base, 1, 2, 2)[0]["qtde"] == 10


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
    ({"tipo": "quantidade", "rua": 7, "predio": 1, "nivel": 2, "chave": "x", "qtde": 1}, "inexistente"),
    ({"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 2, "chave": "nao|existe||", "qtde": 1}, "não está mais"),
    ({"tipo": "colocar", "rua": 1, "predio": 1, "nivel": 2, "id_produto": "INVENTADO", "qtde": 1}, "catálogo"),
    ({"tipo": "colocar", "rua": 1, "predio": 1, "nivel": 2, "id_produto": "PA09.0001", "qtde": -2}, "Quantidade inválida"),
    ({"tipo": "colocar", "rua": 1, "predio": 1, "nivel": 2, "id_produto": "PA09.0001", "qtde": "abc"}, "Quantidade inválida"),
    ({"tipo": "apagar_tudo", "rua": 1, "predio": 1, "nivel": 2, "chave": "x"}, "desconhecido"),
])
def test_pedidos_invalidos_nao_gravam(planilha, ce, dados, trecho):
    base = estoque.planilha(planilha)
    if dados.get("chave") == "x":
        dados = {**dados, "chave": itens_em(ce, base, 1, 1, 2)[0]["chave"]}
    with pytest.raises(estoque.ErroEstoque, match=trecho):
        estoque.editar(ce, base, "ana", "", dados)
    assert ce.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 0


def test_mover_mais_do_que_tem(planilha, ce):
    base = estoque.planilha(planilha)
    item = itens_em(ce, base, 2, 3, 4)[0]
    with pytest.raises(estoque.ErroEstoque, match="Só há 7"):
        estoque.editar(ce, base, "ana", "", {"tipo": "mover", "rua": 2, "predio": 3, "nivel": 4, "chave": item["chave"],
                                             "qtde": 8, "d_rua": 1, "d_predio": 1, "d_nivel": 2})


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
    estoque.marcar_recontagem(ce, "ana", 1, 1, 2, "não bate")
    with pytest.raises(estoque.ErroEstoque, match="já está marcada"):
        estoque.marcar_recontagem(ce, "ana", 1, 1, 2, "de novo")
    rid = estoque.recontagens_abertas(ce)[0]["id"]
    estoque.resolver_recontagem(ce, "bia", rid, "ok")
    assert estoque.recontagens_abertas(ce) == []
    with pytest.raises(estoque.ErroEstoque):
        estoque.resolver_recontagem(ce, "bia", rid, "de novo")


def test_excel_tem_todas_as_posicoes_e_as_edicoes(planilha, ce):
    base = estoque.planilha(planilha)
    item = itens_em(ce, base, 1, 1, 2)[0]
    estoque.editar(ce, base, "ana", "", {"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 2,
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
    # 30/11 (usuário): sem o quadro grande "Editar uma posição"; código do produto, câmera e filtro por rua
    html = r.get_data(as_text=True)
    assert 'id="irAbrir"' not in html and 'id="irCodigo"' in html and 'data-lerqr="1"' in html and 'id="filtroRua"' in html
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
    assert post(cli, "/estoque/recontagem", {"acao": "marcar", "rua": "1", "predio": "1", "nivel": "2"},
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
                 data={"tipo": "tirar", "rua": "1", "predio": "1", "nivel": "2"})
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
    assert menu == [{"grupo": "Filial e estoque", "itens": [{"app": "portal", "pagina": "estoque",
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
    assert conn.execute("PRAGMA user_version").fetchone()[0] == banco.VERSAO
    pid = conn.execute("SELECT id FROM perfis WHERE nome = 'Gerenciador do estoque'").fetchone()[0]
    perms = {l[0] for l in conn.execute("SELECT permissao FROM perfil_permissoes WHERE perfil_id = ?", (pid,))}
    assert perms == {"ver_estoque", "editar_estoque"}
    log = conn.execute("SELECT 1 FROM perfil_permissoes pp JOIN perfis p ON p.id = pp.perfil_id "
                       "WHERE p.nome = 'Logística' AND pp.permissao = 'ver_estoque'").fetchone()
    assert log is not None
    backups = list((tmp_path / "backups").glob("portal_antes_v*.db"))
    assert len(backups) == 1
    velho = sqlite3.connect(backups[0])
    assert velho.execute("PRAGMA user_version").fetchone()[0] == 1
    velho.close()
    conn.close()


# ------------------------------------------------------------------ 27/11: etiquetas com QR code
def test_etiquetas_por_produto_e_por_posicao(planilha, ce):
    prods = estoque.etiquetas(ce, planilha, "produto")
    assert len(prods) == 4                                     # os 4 IDs da planilha de teste (a vazia não tem)
    whey = next(e for e in prods if e["codigo"] == "PA01.0001")
    assert whey["posicoes"] == 1 and whey["qtde"] == 10
    assert [e["codigo"] for e in estoque.etiquetas(ce, planilha, "produto", filtro="pa01.0002")] == ["PA01.0002"]
    assert [e["codigo"] for e in estoque.etiquetas(ce, planilha, "produto", rua=2)] == ["PA01.0002"]
    pos = estoque.etiquetas(ce, planilha, "posicao")
    assert len(pos) == estoque.RUAS * estoque.PREDIOS * (estoque.NIVEIS - 1)  # toda posição tem etiqueta, menos o picking
    um = next(e for e in pos if e["codigo"] == "1-1-2")
    assert um["itens"] == 2 and um["cd"] == "112"
    assert len(estoque.etiquetas(ce, planilha, "posicao", rua=3)) == estoque.PREDIOS * (estoque.NIVEIS - 1)


def test_etiqueta_junta_o_mesmo_id_em_minuscula(tmp_path, ce):
    # 27/11: a planilha real tem "PA29LUM.0002" e "pa29lum.0002" (31 IDs assim): uma etiqueta só, com as duas posições
    pl = criar_planilha(tmp_path / "caixa.xlsx", [
        [1, 1, 2, 3, "POTE", None, "WHEY X", "CHOCOLATE", None, None, "M", 112, "PA29LUM.0002"],
        [2, 1, 2, 4, "POTE", None, "WHEY X", "CHOCOLATE", None, None, "M", 212, "pa29lum.0002"],
    ])
    e = estoque.etiquetas(ce, pl, "produto")
    assert len(e) == 1 and e[0]["codigo"] == "PA29LUM.0002" and e[0]["posicoes"] == 2 and e[0]["qtde"] == 7


def test_pagina_de_etiquetas_tem_qr_com_o_codigo(app_estoque):
    cli = app_estoque.test_client()
    usuario_do_perfil(app_estoque, "logis", "Logística")
    entrar(cli, "logis")
    assert "/estoque/etiquetas" in get(cli, "/estoque").get_data(as_text=True)
    r = get(cli, "/estoque/etiquetas?busca=PA01.0001")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "script-src 'self'" in r.headers["Content-Security-Policy"]
    assert html.count('<article class="etq">') == 1 and "PA01.0001" in html and "data:image/svg+xml" in html
    r = get(cli, "/estoque/etiquetas?tipo=posicao&rua=2&busca=234")
    assert r.status_code == 200 and r.get_data(as_text=True).count('<article class="etq">') == 1


def test_qr_sem_login_volta_para_o_item_depois_de_entrar(app_estoque):
    r = get(app_estoque.test_client(), "/estoque?codigo=PA01.0001")
    assert r.status_code == 302 and "volta=/estoque%3Fcodigo%3DPA01.0001" in r.headers["Location"]


# ------------------------------------------------------------------ 27/11: QR lido pela câmera do celular
FORA = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate"}


def test_qr_aberto_de_fora_recarrega_de_dentro_do_portal(app_estoque):
    """Link aberto pela câmera: o navegador não manda os cookies Strict; o portal devolve uma página que recarrega o
    mesmo endereço de dentro (aí os cookies vão e a pessoa logada não cai no login)."""
    cli = app_estoque.test_client()
    usuario_do_perfil(app_estoque, "gerente", "Gerenciador do estoque")
    entrar(cli, "gerente")
    r = get(cli, "/estoque?codigo=PA01.0001", headers=FORA)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and 'http-equiv="refresh"' in html and "/estoque?codigo=PA01.0001" in html
    # de dentro do portal (mesmo site), abre o mapa normalmente
    r = get(cli, "/estoque?codigo=PA01.0001", headers={"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate"})
    assert r.status_code == 200 and 'id="est"' in r.get_data(as_text=True)
    # endereço de outro site nunca entra no recarregar
    r = get(cli, "//outro.site/x", headers=FORA)
    assert "outro.site" not in r.get_data(as_text=True)


def test_login_com_formulario_vencido_volta_para_o_login(app_estoque):
    cli = app_estoque.test_client()
    r = cli.post("/entrar", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"},
                 data={"csrf": "codigo-velho", "login": "chefe", "senha": "x", "volta": "/estoque?pos=1-1-2"})
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and "expirado" in html and "Sem permissão" not in html
    assert "/estoque?pos=1-1-2" in html                      # depois de entrar, continua indo para a etiqueta
    # outro POST com CSRF errado continua recusado
    assert cli.post("/estoque/editar", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"},
                    data={"csrf": "x"}).status_code == 403


def test_camera_liberada_so_no_mapa(app_estoque):
    cli = app_estoque.test_client()
    usuario_do_perfil(app_estoque, "gerente", "Gerenciador do estoque")
    entrar(cli, "gerente")
    assert "camera=(self)" in get(cli, "/estoque").headers["Permissions-Policy"]
    assert 'data-lerqr="1"' in get(cli, "/estoque").get_data(as_text=True)
    assert "camera=()" in get(cli, "/").headers["Permissions-Policy"]
    assert "camera=()" in get(cli, "/estoque/dados").headers["Permissions-Policy"]


# ------------------------------------------------------------------ 30/11: Sair, Subir e nível 1 (picking)
def test_nivel_1_picking_nao_e_editado(planilha, ce):
    base = estoque.planilha(planilha)
    whey = itens_em(ce, base, 1, 1, 2)[0]
    for dados in ({"tipo": "colocar", "rua": 1, "predio": 5, "nivel": 1, "id_produto": "PA09.0001", "qtde": 1},
                  {"tipo": "mover", "rua": 1, "predio": 1, "nivel": 2, "chave": whey["chave"], "qtde": 1,
                   "d_rua": 1, "d_predio": 5, "d_nivel": 1}):
        with pytest.raises(estoque.ErroEstoque, match="picking"):
            estoque.editar(ce, base, "ana", "", dados)
    with pytest.raises(estoque.ErroEstoque, match="picking"):
        estoque.marcar_recontagem(ce, "ana", 2, 2, 1, "x")
    assert ce.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 0


def test_sair_tira_parte_ou_tudo(planilha, ce):
    base = estoque.planilha(planilha)
    whey = next(i for i in itens_em(ce, base, 1, 1, 2) if i["id_produto"] == "PA01.0001")    # 10 unidades
    estoque.editar(ce, base, "ana", "", {"tipo": "sair", "rua": 1, "predio": 1, "nivel": 2, "chave": whey["chave"], "qtde": 4})
    assert next(i for i in itens_em(ce, base, 1, 1, 2) if i["chave"] == whey["chave"])["qtde"] == 6
    with pytest.raises(estoque.ErroEstoque, match="Só há 6"):
        estoque.editar(ce, base, "ana", "", {"tipo": "sair", "rua": 1, "predio": 1, "nivel": 2, "chave": whey["chave"], "qtde": 7})
    estoque.editar(ce, base, "ana", "", {"tipo": "sair", "rua": 1, "predio": 1, "nivel": 2, "chave": whey["chave"], "qtde": 6})
    assert whey["chave"] not in [i["chave"] for i in itens_em(ce, base, 1, 1, 2)]


def test_subir_pelo_codigo_da_etiqueta_sem_diferenciar_maiuscula(planilha, ce):
    base = estoque.planilha(planilha)
    # PA01.0002 não está no catálogo (só no estoque): "Subir" usa os dados do estoque; código em minúscula vale
    estoque.editar(ce, base, "ana", "", {"tipo": "colocar", "rua": 4, "predio": 4, "nivel": 4, "id_produto": "pa01.0002", "qtde": 3})
    novo = itens_em(ce, base, 4, 4, 4)[0]
    assert novo["id_produto"] == "PA01.0002" and novo["sabor"] == "MORANGO" and novo["qtde"] == 3


# ------------------------------------------------------------------ 17/12: entrada por caixas e clique duplo
def _whey(ce, base):
    return next(i for i in itens_em(ce, base, 1, 1, 2) if i["id_produto"] == "PA01.0001")


def _subir(ce, base, **extra):
    dados = {"tipo": "colocar", "rua": 1, "predio": 1, "nivel": 2, "id_produto": "PA01.0001", "lote": "L1",
             "validade": "2028-08-01", **extra}
    return estoque.editar(ce, base, "ana", "", dados)


def test_entrada_por_caixas_soma_caixas_vezes_unidades(planilha, ce):
    """Exemplo do pedido: saldo 100 + 12 caixas x 24 = 388 unidades; o histórico guarda como foi digitado."""
    base = estoque.planilha(planilha)
    estoque.editar(ce, base, "ana", "", {"tipo": "quantidade", "rua": 1, "predio": 1, "nivel": 2,
                                         "chave": _whey(ce, base)["chave"], "qtde": 100})
    msg = _subir(ce, base, caixas="12", unid_caixa="24", qtde="288", envio="formulario-0001")
    assert "(12 cx x 24)" in msg and "saldo 388" in msg
    assert _whey(ce, base)["qtde"] == 388
    linha = ce.execute("SELECT qtde_antes, qtde_depois, caixas, unid_caixa, envio FROM ajustes WHERE tipo = 'colocar'").fetchone()
    assert tuple(linha) == (100, 388, 12, 24, "formulario-0001")
    assert estoque.ultima_caixa(ce) == {"PA01.0001": 24}
    hist = estoque.ajustes_abertos(ce)[0]
    assert hist["caixas"] == 12 and hist["unid_caixa"] == 24


@pytest.mark.parametrize("caixas, unid, trecho", [
    ("", "24", "caixas inválida"), ("12", "", "por caixa inválidas"), ("0", "24", "caixas inválida"),
    ("12", "0", "por caixa inválidas"), ("-3", "24", "caixas inválida"), ("12", "-1", "por caixa inválidas"),
    ("abc", "24", "caixas inválida"), ("12", "2,5", "por caixa inválidas"), ("100000", "100000", "Quantidade inválida"),
])
def test_entrada_por_caixas_invalida_nao_grava(planilha, ce, caixas, unid, trecho):
    base = estoque.planilha(planilha)
    with pytest.raises(estoque.ErroEstoque, match=trecho):
        _subir(ce, base, caixas=caixas, unid_caixa=unid)
    assert ce.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 0
    assert _whey(ce, base)["qtde"] == 10


def test_total_das_caixas_que_nao_confere_e_recusado(planilha, ce):
    base = estoque.planilha(planilha)
    with pytest.raises(estoque.ErroEstoque, match="não confere"):
        _subir(ce, base, caixas="12", unid_caixa="24", qtde="300")
    assert ce.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 0


def test_entrada_avulsa_em_unidades_continua(planilha, ce):
    base = estoque.planilha(planilha)
    _subir(ce, base, qtde="7")
    assert _whey(ce, base)["qtde"] == 17
    assert tuple(ce.execute("SELECT caixas, unid_caixa FROM ajustes").fetchone()) == (None, None)


def test_mesmo_formulario_duas_vezes_lanca_uma_so(planilha, ce):
    """Clique duplo ou nova tentativa depois de a internet cair: o mesmo código de envio não lança de novo."""
    base = estoque.planilha(planilha)
    _subir(ce, base, caixas="12", unid_caixa="24", envio="abc12345-dup")
    msg = _subir(ce, base, caixas="12", unid_caixa="24", envio="abc12345-dup")
    assert "já estava registrado" in msg
    assert _whey(ce, base)["qtde"] == 10 + 288
    assert ce.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 1
    # outro formulário (outro código) lança normalmente
    _subir(ce, base, caixas="1", unid_caixa="24", envio="abc12345-novo")
    assert _whey(ce, base)["qtde"] == 10 + 288 + 24


def test_sair_tambem_nao_repete(planilha, ce):
    base = estoque.planilha(planilha)
    dados = {"tipo": "sair", "rua": 1, "predio": 1, "nivel": 2, "chave": _whey(ce, base)["chave"], "qtde": 4,
             "envio": "sair-000001"}
    estoque.editar(ce, base, "ana", "", dados)
    estoque.editar(ce, base, "ana", "", dados)
    assert _whey(ce, base)["qtde"] == 6


def test_banco_estoque_v1_ganha_as_colunas_com_backup(tmp_path):
    caminho = tmp_path / "estoque.db"
    velho = sqlite3.connect(caminho)
    velho.executescript(estoque.ESQUEMA + "; PRAGMA user_version = 1;")
    velho.execute("INSERT INTO ajustes (operacao, tipo, quando, usuario, rua, predio, nivel, chave, produto, qtde_depois) "
                  "VALUES (1, 'sair', '2026-11-30T08:00:00', 'ana', 2, 2, 2, 'x', 'WHEY', 3)")
    velho.commit()
    velho.close()
    conn = estoque.conectar(caminho)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == estoque.VERSAO == 2
    assert {"caixas", "unid_caixa", "envio"} <= {l[1] for l in conn.execute("PRAGMA table_info(ajustes)")}
    assert conn.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 1          # nada perdido
    copias = list((tmp_path / "backups").glob("estoque_antes_v2_*.db"))
    assert len(copias) == 1
    c = sqlite3.connect(copias[0])
    assert c.execute("PRAGMA user_version").fetchone()[0] == 1 and c.execute("SELECT COUNT(*) FROM ajustes").fetchone()[0] == 1
    c.close()
    conn.close()


def test_rota_entrada_por_caixas_e_clique_duplo(app_estoque):
    cli = app_estoque.test_client()
    usuario_do_perfil(app_estoque, "gerente", "Gerenciador do estoque")
    entrar(cli, "gerente")
    dados = {"tipo": "colocar", "rua": "1", "predio": "1", "nivel": "2", "id_produto": "PA01.0001", "lote": "L1",
             "caixas": "12", "unid_caixa": "24", "qtde": "288", "envio": "rota-000001"}
    r1 = post(cli, "/estoque/editar", dados, pagina="/estoque")
    r2 = post(cli, "/estoque/editar", dados, pagina="/estoque")
    assert r1.get_json()["ok"] and r2.get_json()["ok"] and "já estava" in r2.get_json()["msg"]
    d = get(cli, "/estoque/dados").get_json()
    whey = next(i for i in d["itens"] if i["id_produto"] == "PA01.0001" and i["nivel"] == 2)
    assert whey["qtde"] == 298 and d["ultima_caixa"] == {"PA01.0001": 24}
    r = post(cli, "/estoque/editar", {**dados, "caixas": "0", "envio": "rota-000002"}, pagina="/estoque")
    assert r.status_code == 400 and "caixas" in r.get_json()["erro"]
