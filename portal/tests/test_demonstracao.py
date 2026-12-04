"""Portfólio: modo demonstração (botão de visitante) e a demo publicada protegida contra visitantes."""
from conftest import HOST, entrar, get, post
from servidor import banco, config, contas


def _demo(app, monkeypatch, publico=False):
    monkeypatch.setattr(config, "DEMO", True)
    monkeypatch.setattr(config, "DEMO_PUBLICO", publico)
    app.jinja_env.globals.update(demo=True, demo_senha=config.DEMO_SENHA)
    conn = banco.conectar(app.config["CAMINHO_BANCO"])
    admin = conn.execute("SELECT id FROM perfis WHERE nome = 'Administrador'").fetchone()[0]
    contas.criar_usuario(conn, "admin.demo", "Administradora Demo", admin, config.DEMO_SENHA, "teste",
                         trocar_senha=False)
    conn.close()


def test_entrar_como_visitante(app, cliente, monkeypatch):
    _demo(app, monkeypatch)
    pagina = get(cliente, "/entrar").get_data(as_text=True)
    assert "Entrar como visitante" in pagina and 'value="admin.demo"' in pagina
    r = entrar(cliente, "admin.demo", config.DEMO_SENHA)
    assert r.status_code == 302 and r.headers["Location"].endswith("/")
    assert "Administradora Demo" in get(cliente, "/").get_data(as_text=True)


def test_sem_demo_nao_mostra_o_botao(cliente):
    assert "Entrar como visitante" not in get(cliente, "/entrar").get_data(as_text=True)


def test_demo_publicada_nao_deixa_trancar(app, cliente, monkeypatch):
    _demo(app, monkeypatch, publico=True)
    entrar(cliente, "admin.demo", config.DEMO_SENHA)
    assert get(cliente, "/admin/usuarios").status_code == 200                      # ver continua liberado
    r = post(cliente, "/trocar-senha", {"atual": config.DEMO_SENHA, "nova": "outra senha bem longa 123",
                                        "confirma": "outra senha bem longa 123"})
    assert r.status_code == 403 and "Bloqueado na demonstração" in r.get_data(as_text=True)
    r = post(cliente, "/admin/usuarios/novo", {"login": "intruso", "nome": "X", "perfil": "1"},
             pagina="/trocar-senha")
    assert r.status_code == 403
    outro_visitante = app.test_client()
    assert entrar(outro_visitante, "admin.demo", config.DEMO_SENHA).status_code == 302   # a senha não mudou
    assert HOST
