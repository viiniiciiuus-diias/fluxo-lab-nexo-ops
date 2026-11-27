import os
import sys
import tempfile
from pathlib import Path

# Dados de teste numa pasta temporária (chaves e banco nunca vão para data/)
os.environ["CR_PORTAL_DADOS"] = tempfile.mkdtemp(prefix="portal_teste_")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from servidor import senhas  # noqa: E402

senhas.N_LOG2 = 10  # hash rápido nos testes (produção: 17)

HOST = "portal.test"
SENHA_ADMIN = "girafa laranja pulando 77"


@pytest.fixture
def app(tmp_path):
    from servidor import banco, contas
    from servidor.app import criar_app
    caminho = tmp_path / "portal.db"
    aplicacao = criar_app(caminho)
    conn = banco.conectar(caminho)
    admin = conn.execute("SELECT id FROM perfis WHERE nome = 'Administrador'").fetchone()[0]
    contas.criar_usuario(conn, "chefe", "Chefe Teste", admin, SENHA_ADMIN, "teste", trocar_senha=False)
    conn.close()
    aplicacao.config["TESTING"] = True
    aplicacao.config["CAMINHO_BANCO"] = caminho
    return aplicacao


@pytest.fixture
def cliente(app):
    return app.test_client()


def csrf_de(resp):
    texto = resp.get_data(as_text=True)
    marcador = 'name="csrf" value="'
    i = texto.index(marcador) + len(marcador)
    return texto[i:texto.index('"', i)]


def entrar(cliente, login="chefe", senha=SENHA_ADMIN, volta="/"):
    r = cliente.get("/entrar", base_url=f"https://{HOST}")
    return cliente.post("/entrar", base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"},
                        data={"csrf": csrf_de(r), "login": login, "senha": senha, "volta": volta})


def post(cliente, caminho, dados, pagina=None):
    """POST com o CSRF da página (ou do próprio caminho)."""
    r = cliente.get(pagina or caminho, base_url=f"https://{HOST}")
    dados = {"csrf": csrf_de(r), **dados}
    return cliente.post(caminho, base_url=f"https://{HOST}", headers={"Origin": f"https://{HOST}"}, data=dados)


def get(cliente, caminho, **k):
    return cliente.get(caminho, base_url=f"https://{HOST}", **k)
