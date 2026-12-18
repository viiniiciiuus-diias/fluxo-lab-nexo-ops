import re

from conftest import HOST, SENHA_ADMIN, csrf_de, entrar, get, post

from servidor import banco, config, contas, registro, senhas, totp


def _conn(app):
    return banco.conectar(app.config["CAMINHO_BANCO"])


# ----------------------------------------------------------------- senhas
def test_hash_scrypt_confere_e_nao_guarda_a_senha():
    h = senhas.gerar_hash("minha frase secreta")
    assert h.startswith("scrypt$") and "minha" not in h
    assert senhas.conferir("minha frase secreta", h)
    assert not senhas.conferir("minha frase secretA", h)
    assert senhas.gerar_hash("x" * 12) != senhas.gerar_hash("x" * 12)  # sal diferente


def test_politica_de_senha():
    assert senhas.problemas("curta")
    assert senhas.problemas("aaaaaaaaaaaaaa")
    assert senhas.problemas("faturamento123")
    assert senhas.problemas("joaosilva-cafe-da-manha", login="joaosilva")
    assert senhas.problemas("cafe da manha com Maria", nome="Maria Souza")
    assert senhas.problemas("cavalo bateria grampo correto") == []


def test_totp_vetor_da_rfc6238():
    segredo = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890"
    assert totp.codigo(segredo, 59 // 30) == "287082"
    assert totp.codigo(segredo, 1111111109 // 30) == "081804"
    passo = totp.conferir(segredo, "081804", agora=1111111109)
    assert passo == 1111111109 // 30
    assert totp.conferir(segredo, "081804", ultimo_passo_usado=passo, agora=1111111109) is None  # uma vez só


# ------------------------------------------------------------------ login
def test_sem_login_vai_para_entrar(cliente):
    r = get(cliente, "/admin/usuarios")
    assert r.status_code == 302 and r.headers["Location"].startswith("/entrar?volta=/admin/usuarios")


def test_login_certo_cria_cookie_seguro(cliente):
    r = entrar(cliente)
    assert r.status_code == 302 and r.headers["Location"] == "/"
    cookie = r.headers["Set-Cookie"]
    assert config.COOKIE_SESSAO in cookie
    for atributo in ("Secure", "HttpOnly", "SameSite=Strict", "Path=/"):
        assert atributo in cookie
    pagina = get(cliente, "/").get_data(as_text=True)
    assert "Olá, Chefe" in pagina and "Registro de acesso" in pagina


def test_senha_errada_mensagem_generica_e_bloqueio(cliente, app):
    r1 = entrar(cliente, senha="errada errada 1")
    r2 = entrar(cliente, login="ninguem", senha="errada errada 1")
    assert r1.status_code == r2.status_code == 401
    assert "Usuário ou senha incorretos" in r1.get_data(as_text=True)
    assert "Usuário ou senha incorretos" in r2.get_data(as_text=True)  # não revela quem existe
    for _ in range(config.TENTATIVAS_MAX - 1):
        entrar(cliente, senha="errada errada 1")
    r = entrar(cliente)  # agora nem a senha certa entra
    assert r.status_code == 401 and "Muitas tentativas" in r.get_data(as_text=True)
    c = _conn(app)
    assert c.execute("SELECT bloqueado_ate FROM usuarios WHERE login='chefe'").fetchone()[0]
    eventos = [l[0] for l in c.execute("SELECT evento FROM registro")]
    assert "login_falhou" in eventos and "login_bloqueado" in eventos
    assert all(SENHA_ADMIN not in l[0] for l in c.execute("SELECT detalhe FROM registro"))


def test_post_sem_csrf_ou_de_outro_site_e_recusado(cliente):
    r = cliente.post("/entrar", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"},
                     data={"login": "chefe", "senha": SENHA_ADMIN})
    # 27/11: sem o código do formulário o login continua recusado, mas volta para a tela de login (não "Sem permissão")
    assert r.status_code == 400 and "cr_sessao" not in " ".join(r.headers.getlist("Set-Cookie"))
    get(cliente, "/entrar")
    r = cliente.post("/entrar", base_url=f"https://{HOST}", headers={"Origin": "https://malicioso.test"},
                     data={"login": "chefe", "senha": SENHA_ADMIN})
    assert r.status_code == 403


def test_volta_so_para_o_proprio_portal(cliente):
    for ruim in ("https://malicioso.test/", "//malicioso.test", "/\\malicioso.test", "/interno/sessao"):
        r = entrar(cliente, volta=ruim)
        assert r.headers["Location"] == "/"
        post(cliente, "/sair", {})
    r = entrar(cliente, volta="/faturamento/Vendas")
    assert r.headers["Location"] == "/faturamento/Vendas"


def test_cabecalhos_de_seguranca(cliente):
    r = get(cliente, "/entrar")
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["Cache-Control"] == "no-store"


def test_login_com_campo_vazio_e_botao_de_mostrar_a_senha(cliente, app):
    """14/12: campo vazio tem mensagem própria e não conta como tentativa; o login carrega só o script do portal."""
    r = get(cliente, "/entrar")
    csp = r.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "unsafe" not in csp and "connect-src" not in csp
    texto = r.get_data(as_text=True)
    assert 'src="/static/entrar.js"' in texto and 'type="button" class="olho"' in texto
    assert "script-src" not in get(cliente, "/sair").headers.get("Content-Security-Policy", "script-src")
    r = cliente.post("/entrar", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"},
                     data={"csrf": csrf_de(get(cliente, "/entrar")), "login": "chefe", "senha": ""})
    assert r.status_code == 400 and "Preencha o usuário e a senha." in r.get_data(as_text=True)
    c = _conn(app)
    assert c.execute("SELECT COUNT(*) FROM registro WHERE evento LIKE 'login%'").fetchone()[0] == 0
    js = get(cliente, "/static/entrar.js").get_data(as_text=True)
    assert "fetch" not in js and "localStorage" not in js and "cookie" not in js   # a senha não sai do campo


def test_sair_encerra_a_sessao_no_servidor(cliente, app):
    entrar(cliente)
    post(cliente, "/sair", {})
    assert get(cliente, "/").status_code == 302
    c = _conn(app)
    assert c.execute("SELECT motivo_fim FROM sessoes").fetchone()[0] == "saiu"


def test_sair_pede_confirmacao_e_so_o_post_encerra(cliente, app):
    """14/12: o link Sair abre uma confirmação (GET não encerra nada); POST sem o código CSRF é recusado."""
    entrar(cliente)
    r = get(cliente, "/sair", headers={"Referer": f"https://{HOST}/admin/usuarios"})
    texto = r.get_data(as_text=True)
    assert r.status_code == 200 and "Sair do portal?" in texto and 'href="/admin/usuarios"' in texto
    assert get(cliente, "/").status_code == 200          # continua logado
    r = cliente.post("/sair", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"}, data={"csrf": "errado"})
    assert r.status_code == 403
    assert get(cliente, "/").status_code == 200
    assert post(cliente, "/sair", {}).headers["Location"] == "/entrar"
    assert get(cliente, "/").status_code == 302
    assert get(cliente, "/sair").headers["Location"] == "/entrar"   # sem sessão: direto para o login


def test_sessao_parada_expira(cliente, app):
    entrar(cliente)
    c = _conn(app)
    c.execute("UPDATE sessoes SET ultimo_uso = '2020-01-01T00:00:00'")
    assert get(cliente, "/").status_code == 302
    assert c.execute("SELECT motivo_fim FROM sessoes").fetchone()[0] == "tempo parado"


# ------------------------------------------------------- usuários e perfis
def _criar(cliente, login, perfil):
    c_html = get(cliente, "/admin/usuarios/novo").get_data(as_text=True)
    perfil_id = re.search(rf'<option value="(\d+)"[^>]*>{perfil} ', c_html).group(1)
    r = post(cliente, "/admin/usuarios/novo", {"login": login, "nome": f"Pessoa {login}", "perfil_id": perfil_id})
    texto = r.get_data(as_text=True)
    return re.search(r'<p class="senha">([^<]+)</p>', texto).group(1)


def test_admin_cria_usuario_que_troca_a_senha_no_primeiro_acesso(cliente, app):
    entrar(cliente)
    provisoria = _criar(cliente, "ana", "Logística")
    post(cliente, "/sair", {})
    r = entrar(cliente, "ana", provisoria)
    assert r.headers["Location"] == "/trocar-senha"
    assert get(cliente, "/").headers["Location"] == "/trocar-senha"  # nada antes de trocar
    r = post(cliente, "/trocar-senha", {"atual": provisoria, "nova": "girassol azul no telhado",
                                        "confirma": "girassol azul no telhado"})
    assert r.headers["Location"] == "/"
    pagina = get(cliente, "/").get_data(as_text=True)
    assert "Romaneio de entrega" in pagina and "Cotação" not in pagina and "Vendas" not in pagina  # Logística (12/11)
    assert "Registro de acesso" not in pagina
    assert get(cliente, "/admin/usuarios").status_code == 403
    c = _conn(app)
    assert ("acesso_negado",) in [tuple(l) for l in c.execute("SELECT evento FROM registro")]


def test_liberacao_extra_e_desligar_usuario(cliente, app):
    entrar(cliente)
    _criar(cliente, "bia", "Consulta")
    c = _conn(app)
    uid = c.execute("SELECT id, perfil_id FROM usuarios WHERE login='bia'").fetchone()
    assert "faturamento/Vendas" not in banco.permissoes_do_usuario(c, uid[0])
    post(cliente, f"/admin/usuarios/{uid[0]}", {"acao": "salvar", "nome": "Bia", "perfil_id": uid[1],
                                                "ativo": "on", "extra": ["faturamento/Vendas", "inventada"]})
    perms = banco.permissoes_do_usuario(c, uid[0])
    assert "faturamento/Vendas" in perms and "inventada" not in perms
    post(cliente, f"/admin/usuarios/{uid[0]}", {"acao": "salvar", "nome": "Bia", "perfil_id": uid[1]})
    assert c.execute("SELECT ativo FROM usuarios WHERE id=?", (uid[0],)).fetchone()[0] == 0


def test_nao_deixa_ficar_sem_administrador(cliente, app):
    entrar(cliente)
    c = _conn(app)
    eu = c.execute("SELECT id FROM usuarios WHERE login='chefe'").fetchone()[0]
    consulta = c.execute("SELECT id FROM perfis WHERE nome='Consulta'").fetchone()[0]
    r = post(cliente, f"/admin/usuarios/{eu}", {"acao": "salvar", "nome": "Chefe", "perfil_id": consulta, "ativo": "on"})
    assert "pelo menos um administrador" in r.get_data(as_text=True)
    assert c.execute("SELECT perfil_id FROM usuarios WHERE id=?", (eu,)).fetchone()[0] != consulta


def test_perfil_editado_vale_na_hora(cliente, app):
    entrar(cliente)
    c = _conn(app)
    pid = c.execute("SELECT id FROM perfis WHERE nome='Consulta'").fetchone()[0]
    post(cliente, f"/admin/perfis/{pid}", {"descricao": "x", "permissao": ["fretes/Ocorrencias"]})
    assert [l[0] for l in c.execute("SELECT permissao FROM perfil_permissoes WHERE perfil_id=?", (pid,))] == ["fretes/Ocorrencias"]


# --------------------------------------------------- registro de acesso
def test_registro_assinado_detecta_alteracao(app):
    c = _conn(app)
    for i in range(3):
        registro.registrar(c, "pagina", "chefe", "10.0.0.1", f"p{i}")
    total, quebra = registro.verificar(c)
    assert quebra is None and total >= 3
    c.execute("UPDATE registro SET detalhe = 'apagando rastro' WHERE detalhe = 'p1'")
    _total, quebra = registro.verificar(c)
    assert quebra == c.execute("SELECT id FROM registro WHERE detalhe = 'apagando rastro'").fetchone()[0]


# ------------------------------------------------- Caddy e painéis (interno)
def _token(cliente):
    return cliente.get_cookie(config.COOKIE_SESSAO, domain=HOST).value


def test_autorizar_para_o_caddy(cliente):
    r = get(cliente, "/interno/autorizar?app=faturamento", headers={"Accept": "text/html",
                                                                   "X-Forwarded-Uri": "/faturamento/Vendas"})
    assert r.status_code == 302 and "volta=/faturamento/Vendas" in r.headers["Location"]
    assert get(cliente, "/interno/autorizar?app=faturamento").status_code == 401  # websocket/XHR
    entrar(cliente)
    r = get(cliente, "/interno/autorizar?app=faturamento")
    assert r.status_code == 200 and r.headers["X-Cr-Usuario"] == "chefe"


def test_interno_so_pela_propria_maquina(cliente):
    r = get(cliente, "/interno/autorizar?app=faturamento", environ_base={"REMOTE_ADDR": "10.0.1.50"})
    assert r.status_code == 404


def test_sessao_para_os_paineis_e_registro_da_pagina(cliente, app):
    entrar(cliente)
    token = _token(cliente)
    r = cliente.post("/interno/sessao", base_url=f"https://{HOST}", json={"token": token, "app": "faturamento", "pagina": "Vendas", "ip": "10.1.1.1"})
    dados = r.get_json()
    assert dados["permitido"] and dados["login"] == "chefe" and "alterar_dados" in dados["permissoes"]
    # 23/11: menu lateral dos painéis com as páginas dos DOIS painéis, por grupo
    grupos = [g["grupo"] for g in dados["menu"]]
    assert grupos == ["Vendas e análises", "Notas e exceções", "Hoje", "Pedidos", "Filial e estoque", "Expedição e fretes", "Financeiro"]   # 14/12: grupos pelo fluxo (a ordem do menu lateral é a ORGANIZACAO dos painéis)
    urls = [i["url"] for g in dados["menu"] for i in g["itens"]]
    assert "/faturamento/Vendas" in urls and "/fretes/Cotacoes" in urls and "/fretes/" in urls
    cliente.post("/interno/sessao", base_url=f"https://{HOST}", json={"token": token, "app": "faturamento", "pagina": "Vendas"})  # rerun
    c = _conn(app)
    paginas = c.execute("SELECT detalhe, ip FROM registro WHERE evento = 'pagina'").fetchall()
    assert [tuple(p) for p in paginas] == [("faturamento/Vendas", "10.1.1.1")]  # 1 vez, não a cada clique
    assert cliente.post("/interno/sessao", base_url=f"https://{HOST}", json={"token": "falso", "app": "x", "pagina": "y"}).status_code == 401


def test_dois_fatores(cliente, app):
    entrar(cliente)
    pagina = get(cliente, "/seguranca").get_data(as_text=True)
    segredo = re.search(r"<code>([A-Z2-7]{32})</code>", pagina).group(1)
    r = post(cliente, "/seguranca", {"acao": "ligar", "segredo": segredo, "senha": SENHA_ADMIN,
                                     "codigo": totp.codigo(segredo, totp.passo_atual())})
    assert r.status_code == 302
    c = _conn(app)
    guardado = c.execute("SELECT totp_segredo FROM usuarios WHERE login='chefe'").fetchone()[0]
    assert segredo.encode() not in guardado  # cifrado pelo Windows (DPAPI)
    post(cliente, "/sair", {})
    r = entrar(cliente)
    assert r.headers["Location"].startswith("/entrar/codigo")
    assert get(cliente, "/").status_code == 302  # só a senha não basta
    c.execute("UPDATE usuarios SET totp_ultimo_passo = 0")
    r = post(cliente, "/entrar/codigo", {"codigo": totp.codigo(segredo, totp.passo_atual())})
    assert r.status_code == 302 and get(cliente, "/").status_code == 200


def test_administrador_sempre_tem_paginas_novas(app):
    c = _conn(app)
    pid = c.execute("SELECT id FROM perfis WHERE nome='Administrador'").fetchone()[0]
    tem = {l[0] for l in c.execute("SELECT permissao FROM perfil_permissoes WHERE perfil_id=?", (pid,))}
    assert tem == set(config.TODAS_PERMISSOES)


def test_contas_criar_usuario_valida(app):
    c = _conn(app)
    import pytest
    with pytest.raises(ValueError):
        contas.criar_usuario(c, "a b", "Nome", 1, "senha muito boa aqui", "t")
    with pytest.raises(ValueError):
        contas.criar_usuario(c, "chefe", "Nome", 1, "senha muito boa aqui", "t")


def test_tema_claro_e_escuro(cliente):
    """25/11 (usuário): tema escolhido no rodapé; o mesmo cookie dos painéis. Volta só para página deste site."""
    pagina = get(cliente, "/entrar").get_data(as_text=True)
    assert 'data-tema="escuro"' in pagina and 'href="/tema/claro"' in pagina          # padrão escuro (design system)
    resp = cliente.get("/tema/escuro", base_url="https://portal.test",
                       headers={"Referer": "https://portal.test/entrar?volta=/"})
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/entrar")
    cookie = resp.headers["Set-Cookie"]
    assert cookie.startswith("cr_tema=escuro") and "Secure" in cookie and "HttpOnly" not in cookie
    assert 'data-tema="escuro"' in get(cliente, "/entrar").get_data(as_text=True)
    fora = cliente.get("/tema/escuro", base_url="https://portal.test", headers={"Referer": "https://outro.site/x"})
    assert fora.headers["Location"].endswith("/")                                        # nada de outro site
    assert cliente.get("/tema/roxo", base_url="https://portal.test").status_code == 404


def test_versao_muda_com_o_codigo_e_nao_com_dados(cliente, tmp_path):
    """26/11 (usuário): aviso "Portal atualizado" nos painéis; /versao responde sem login e só muda com código."""
    import os
    import time
    from servidor import versao
    r = get(cliente, "/versao")
    assert r.status_code == 200 and len(r.get_json()["versao"]) == 12
    codigo = tmp_path / "codigo"
    (codigo / "data").mkdir(parents=True)
    (codigo / "pagina.py").write_text("x = 1", encoding="utf-8")
    antes = versao.calcular([codigo])
    (codigo / "data" / "banco.py").write_text("dado", encoding="utf-8")        # pasta data/ não conta
    (codigo / "log.txt").write_text("log", encoding="utf-8")                   # .txt não conta
    assert versao.calcular([codigo]) == antes
    novo = time.time() + 5
    os.utime(codigo / "pagina.py", (novo, novo))                              # código mudou
    assert versao.calcular([codigo]) != antes


def test_inicio_mostra_como_abrir_no_celular(cliente, monkeypatch):
    """27/11 (usuário: "pelo celular no Wi-Fi da empresa não foi"): o celular não entende o nome do Windows; o Início
    mostra o endereço pelo IP e um QR code. Na homologação (só localhost) não aparece."""
    monkeypatch.setattr(config, "ips_da_rede", lambda: ["10.0.0.153"])
    monkeypatch.setattr(config, "HOMOLOGACAO", False)
    entrar(cliente)
    pagina = get(cliente, "/").get_data(as_text=True)
    assert "Abrir no celular" in pagina and "https://10.0.0.153/" in pagina and 'src="data:image/png' in pagina
    monkeypatch.setattr(config, "HOMOLOGACAO", True)
    assert "Abrir no celular" not in get(cliente, "/").get_data(as_text=True)
    monkeypatch.setattr(config, "HOMOLOGACAO", False)
    monkeypatch.setattr(config, "ips_da_rede", lambda: [])
    assert "Abrir no celular" not in get(cliente, "/").get_data(as_text=True)


def test_manter_conectado_nao_sai_em_30_min(app):
    """30/11 (usuário): celular do estoque com "Manter conectado" fica logado parado até as 12 h; sem marcar, sai em 30 min."""
    from datetime import datetime, timedelta
    from servidor import banco, contas
    conn = banco.conectar(app.config["CAMINHO_BANCO"])
    _, comum = contas.entrar(conn, "chefe", SENHA_ADMIN, "1.1.1.1")
    _, manter = contas.entrar(conn, "chefe", SENHA_ADMIN, "1.1.1.1", manter=True)
    velho = (datetime.now() - timedelta(minutes=45)).isoformat(timespec="seconds")
    conn.execute("UPDATE sessoes SET ultimo_uso = ?", (velho,))
    assert contas.sessao(conn, comum) is None
    assert contas.sessao(conn, manter) is not None
    muito_velho = (datetime.now() - timedelta(hours=13)).isoformat(timespec="seconds")
    conn.execute("UPDATE sessoes SET criada_em = ? WHERE encerrada_em IS NULL", (muito_velho,))
    assert contas.sessao(conn, manter) is None                       # 12 h no total continua valendo
    conn.close()


def test_login_com_manter_conectado(cliente):
    r = get(cliente, "/entrar")
    assert 'name="manter"' in r.get_data(as_text=True)
    r = cliente.post("/entrar", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"},
                     data={"csrf": csrf_de(r), "login": "chefe", "senha": SENHA_ADMIN, "manter": "1"})
    assert r.status_code == 302


def test_banco_v2_ganha_manter_conectado_com_backup(tmp_path):
    import sqlite3
    from servidor import banco
    caminho = tmp_path / "v2.db"
    conn = banco.conectar(caminho)
    conn.close()
    # banco de antes de 30/11: tabela sessoes sem a coluna manter
    velho = sqlite3.connect(caminho)
    velho.executescript("""ALTER TABLE sessoes RENAME TO s_old;
        CREATE TABLE sessoes AS SELECT id, token_hash, usuario_id, csrf, ip, navegador, etapa, criada_em, ultimo_uso,
        ultima_pagina, encerrada_em, motivo_fim FROM s_old; DROP TABLE s_old; PRAGMA user_version = 2;""")
    velho.close()
    conn = banco.conectar(caminho)
    assert "manter" in {l[1] for l in conn.execute("PRAGMA table_info(sessoes)")}
    assert conn.execute("PRAGMA user_version").fetchone()[0] == banco.VERSAO    # 17/12: v4 (preferências)
    assert list((tmp_path / "backups").glob(f"portal_antes_v{banco.VERSAO}_*.db"))
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'preferencias_usuario'").fetchone()
    conn.close()


# ---------------------------------------------------------------- 17/12: redesign e tema por pessoa
def test_temas_tem_contraste_em_qualquer_cor():
    from servidor import temas
    assert temas.PRESETS["vermelho"][1] == "#C1121F"     # 17/12 (usuário): vermelho escuro, não rosa
    assert temas.PADRAO == "nexo" and temas.PRESETS["nexo"][1] == "#168FA0"     # portfólio: ciano Nexo Ops
    for cor in list(temas.PRESETS) + ["#000000", "#FFFFFF", "#1E3A8A", "#FFFF00", "#808080"]:
        esc = temas.tokens(cor, "escuro")
        assert temas.contraste(esc["--destaque"], esc["--asfalto"]) >= 3, cor          # cor cheia (gráfico, botão)
        assert temas.contraste(esc["--destaque-texto"], esc["--asfalto"]) >= 4.5, cor  # texto em destaque
        assert temas.contraste(esc["--fraco"], esc["--asfalto"]) >= 4.5, cor
        assert temas.contraste(esc["--sobre-destaque"], esc["--destaque"]) >= 4.5, cor
        cla = temas.tokens(cor, "claro")
        assert temas.contraste(cla["--destaque"], "#FFFFFF") >= 4.5, cor
    assert temas.normalizar("azul") == "azul" and temas.normalizar("#a1b2c3") == "#A1B2C3"
    for ruim in ("roxo", "#12345", "red", "#GGGGGG", "url(x)", "</style>"):
        assert temas.normalizar(ruim) is None


def test_tema_de_cada_pessoa_fica_no_banco(cliente, app):
    from servidor import banco, contas
    entrar(cliente)
    assert 'data-destaque="nexo"' in get(cliente, "/").get_data(as_text=True)              # padrão: nunca escolheu
    css = get(cliente, "/tema.css")
    assert css.status_code == 200 and css.headers["Content-Type"].startswith("text/css") and "#0B7383" in css.get_data(as_text=True)
    r = post(cliente, "/aparencia", {"tema": "azul", "efeitos": "1"})
    assert r.status_code == 302
    assert 'data-destaque="azul"' in get(cliente, "/").get_data(as_text=True)
    assert "#22D3EE" in get(cliente, "/tema.css").get_data(as_text=True)
    # prévia não grava
    assert "#34D399" in get(cliente, "/tema.css?previa=verde").get_data(as_text=True)
    assert "#22D3EE" in get(cliente, "/tema.css").get_data(as_text=True)
    # cor personalizada e efeitos desligados
    post(cliente, "/aparencia", {"tema": "personalizado", "cor": "#1e3a8a"})
    pagina = get(cliente, "/").get_data(as_text=True)
    assert 'data-destaque="#1E3A8A"' in pagina and 'data-efeitos="0"' in pagina
    # valor inválido é recusado e não muda nada
    r = post(cliente, "/aparencia", {"tema": "personalizado", "cor": "</style><script>"})
    assert r.status_code == 200 and "cor válida" in r.get_data(as_text=True)
    assert 'data-destaque="#1E3A8A"' in get(cliente, "/").get_data(as_text=True)
    # outra pessoa continua no padrão
    c = _conn(app)
    perfil = c.execute("SELECT id FROM perfis WHERE nome = 'Logística'").fetchone()[0]
    contas.criar_usuario(c, "outra", "Outra Pessoa", perfil, "girafa laranja pulando 78", "teste", trocar_senha=False)
    outra = app.test_client()
    entrar(outra, "outra", "girafa laranja pulando 78")
    assert 'data-destaque="nexo"' in get(outra, "/").get_data(as_text=True)
    # voltar ao padrão
    post(cliente, "/aparencia", {"acao": "padrao"})
    uid = c.execute("SELECT id FROM usuarios WHERE login = 'chefe'").fetchone()[0]
    assert banco.preferencias(c, uid)["destaque"] == "nexo"
    # os painéis recebem o tema junto com a sessão
    token = _token(cliente)
    dados = cliente.post("/interno/sessao", base_url=f"https://{HOST}", json={"token": token, "app": "faturamento", "pagina": "Vendas"}).get_json()
    assert dados["tema"] == {"destaque": "nexo", "efeitos": True}
    # 17/12 (tema global e menu do topo): cores prontas dos dois modos e os módulos já organizados
    assert dados["cores"]["escuro"]["--destaque"] and dados["cores"]["claro"]["--destaque"]
    assert [m["grupo"] for m in dados["modulos"]][0] == "Hoje" and all(m["icone"] for m in dados["modulos"])


def test_barra_do_topo_e_menu_lateral(cliente, app):
    from servidor import contas
    entrar(cliente)
    pagina = get(cliente, "/").get_data(as_text=True)
    # 17/12 (usuário): menu de volta ao topo, sem lateral; módulos que abrem ao clicar (um por vez, sem script)
    assert 'class="lateral"' not in pagina and 'class="topo-app"' in pagina
    assert 'name="modulos"' in pagina and "<span>Vendas e análises</span>" in pagina
    assert 'href="/aparencia"' in pagina and 'href="/sair"' in pagina
    # dentro de um módulo: a 2ª linha mostra as páginas dele, com a atual marcada
    admin = get(cliente, "/admin/usuarios").get_data(as_text=True)
    assert 'class="subnav"' in admin and 'class="atual" href="/admin/usuarios" aria-current="page"' in admin
    assert 'action="/faturamento/Consultar_Pedido"' in pagina and 'name="numero"' in pagina     # busca pela Consulta
    assert "script-src 'self'" in get(cliente, "/").headers["Content-Security-Policy"]          # esfera (tema.js)
    assert "script-src" not in get(cliente, "/admin/usuarios").headers["Content-Security-Policy"]
    # quem não pode abrir a Consulta não vê a busca
    c = _conn(app)
    perfil = c.execute("SELECT id FROM perfis WHERE nome = 'Consulta'").fetchone()[0]
    contas.criar_usuario(c, "leitor", "Leitor", perfil, "girafa laranja pulando 79", "teste", trocar_senha=False)
    outro = app.test_client()
    entrar(outro, "leitor", "girafa laranja pulando 79")
    assert "Consultar_Pedido" not in get(outro, "/").get_data(as_text=True)
