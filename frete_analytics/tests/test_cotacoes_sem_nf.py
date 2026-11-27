"""Cotações finalizadas sem NF e liberação de gravação por permissão (24/11). Dados sintéticos."""
from datetime import date

from cotacao import atualizador
from utils import acesso


def test_cotacoes_finalizadas_sem_nf():
    cot = [{"pedido": 1, "criada_em": "2026-11-18T10:00", "aguardando": 0, "responderam": 3, "pedidas": 3},
           {"pedido": 2, "criada_em": "2026-11-18T10:00", "aguardando": 1, "responderam": 1, "pedidas": 2},
           {"pedido": 3, "criada_em": "2026-11-17T10:00", "aguardando": 0, "responderam": 2, "pedidas": 2},
           {"pedido": 4, "criada_em": "2026-11-16T10:00", "aguardando": 0, "cancelada_em": "2026-11-17"}]
    s = atualizador.cotacoes_sem_nf(cot, com_nf={3}, hoje=date(2026, 11, 24))
    assert list(s["pedido"]) == [1] and int(s.loc[0, "dias"]) == 6       # 2 aguardando, 3 com NF, 4 cancelada


def test_pode_gravar_por_permissao(monkeypatch):
    import utils.portal as portal
    monkeypatch.setattr(acesso, "esta_maquina", lambda: False)
    monkeypatch.setattr(portal, "pode", lambda p: p == acesso.REGISTRAR_COTACOES)
    assert acesso.pode_gravar(acesso.REGISTRAR_COTACOES)
    assert not acesso.pode_gravar(acesso.ATUALIZAR_PLANILHA)
    monkeypatch.setattr(acesso, "esta_maquina", lambda: True)
    assert acesso.pode_gravar(acesso.ATUALIZAR_PLANILHA)


def test_canhoto_da_pasta_aparece_no_saidas(tmp_path):
    """24/11: canhoto mandado pela página Faturar (só o arquivo na pasta) conta como "tem canhoto" aqui."""
    from cotacao import registro, romaneio
    pasta = tmp_path / "CANHOTOS"
    pasta.mkdir()
    (pasta / "CANHOTO 000281401.pdf").write_bytes(b"%PDF")
    (pasta / "CANHOTO 000281401_v2.png").write_bytes(b"PNG")
    (pasta / "Thumbs.db").write_bytes(b"x")
    conn = romaneio.conectar(tmp_path / "c.db") if hasattr(romaneio, "conectar") else registro.conectar(tmp_path / "c.db")
    romaneio._CACHE_PASTA["quando"] = 0.0
    r = romaneio.canhotos(conn, pasta)
    assert list(r) == [281401] and r[281401].endswith("_v2.png")
