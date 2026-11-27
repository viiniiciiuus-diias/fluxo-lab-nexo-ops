import pytest
import os

os.environ.setdefault("CR_SEM_LOGIN", "1")  # testes sem o portal de login
# 18/11: a OC dos agendamentos é lida dos XMLs da TEMP BKP e dos PDFs da pasta PEDIDOS.
# Nos testes as duas apontam para uma pasta que não existe: nada é lido da rede.
os.environ.setdefault("FRETE_PASTA_TEMP_BKP", os.path.join(os.path.dirname(__file__), "_sem_rede", "TEMP BKP"))
os.environ.setdefault("FRETE_PASTA_PEDIDOS", os.path.join(os.path.dirname(__file__), "_sem_rede", "PEDIDOS"))


@pytest.fixture(autouse=True)
def _sem_modo_demonstracao(monkeypatch):
    """Portfólio: os testes rodam como na empresa (o modo demonstração muda robô e importação)."""
    monkeypatch.delenv("CR_DEMO", raising=False)
